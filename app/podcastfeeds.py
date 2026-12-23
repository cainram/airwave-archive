"""Private podcast feeds of podcasts (owner, 2026-12-23): a feed of one
show for podcast apps, of the episodes the app has downloaded, so a phone
plays your own copies from your server, including episodes the show has
since taken out of its own feed.

It's an ordinary feed (``feeds`` table, ``kind = "podcast_show"``,
``podcast_show_id``): a draft until published, a private address with a
long random token, a new link, the QR code and Delete are radio's own.
The show's name, picture and description are read live. Episodes keep
their real release dates and their own ids (guids), newest first, as the
show itself lists them; new downloads join by themselves."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Feed, PodcastEpisode, PodcastShow, utcnow
from app.feeds import AUDIO_TYPES, ITUNES, _add, _html, _when, new_token

KIND = "podcast_show"


def is_it(feed: Feed | None) -> bool:
    """Whether it's a podcast's feed."""
    return feed is not None and feed.kind == KIND


def the_feed(session: Session, show: PodcastShow) -> Feed | None:
    """The show's feed, if it has one."""
    return session.scalar(select(Feed).where(Feed.kind == KIND, Feed.podcast_show_id == show.id).limit(1))


def make(session: Session, show: PodcastShow) -> Feed:
    """The show's feed: a new draft, unless it has one already."""
    feed = the_feed(session, show)
    if feed is None:
        now = utcnow()
        feed = Feed(kind=KIND, podcast_show_id=show.id, token=new_token(), title=show.title,
                    newest_first=True, created_at=now, updated_at=now)
        session.add(feed)
        session.flush()
    return feed


def all_feeds(session: Session) -> list[Feed]:
    """Every podcast feed, newest first."""
    return list(session.scalars(select(Feed).where(Feed.kind == KIND).order_by(Feed.created_at.desc())))


def show_of(session: Session, feed: Feed) -> PodcastShow | None:
    return session.get(PodcastShow, feed.podcast_show_id) if feed.podcast_show_id else None


def title(session: Session, feed: Feed) -> str:
    """Called after its show (as it's called now)."""
    show = show_of(session, feed)
    return show.title if show else feed.title


def episodes(session: Session, feed: Feed, folder: Path) -> list[PodcastEpisode]:
    """The show's downloaded episodes whose files are there, newest first
    (those without a date last)."""
    if not feed.podcast_show_id:
        return []
    rows = session.scalars(
        select(PodcastEpisode)
        .where(PodcastEpisode.show_id == feed.podcast_show_id, PodcastEpisode.download_status == "done",
               PodcastEpisode.file_path.is_not(None))
        .order_by(PodcastEpisode.published_at.is_(None), PodcastEpisode.published_at.desc(),
                  PodcastEpisode.id.desc())).all()
    return [e for e in rows if (folder / e.file_path).is_file()]


def when(e: PodcastEpisode):
    """Its date in podcast apps: when the show released it; for the odd
    episode whose feed gave no date, when the app downloaded it (never a
    made-up release date)."""
    return e.published_at or e.downloaded_at or e.first_seen_at


def file_of(session: Session, feed: Feed, name: str, folder: Path) -> Path | None:
    """The downloaded file at this address (``<episode id>.<ext>``), if
    it's one of this feed's."""
    stem = name.split(".", 1)[0]
    if not stem.isdigit():
        return None
    e = session.get(PodcastEpisode, int(stem))
    if (e is None or e.show_id != feed.podcast_show_id or e.download_status != "done"
            or not e.file_path):
        return None
    path = (folder / e.file_path).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        return None
    return path


def rss(session: Session, feed: Feed, base: str, folder: Path) -> bytes:
    """The feed, as RSS (XML), like app/feeds.py's: the show's name,
    picture and description, and one item per downloaded episode."""
    show = show_of(session, feed)
    found = episodes(session, feed, folder)
    it = f"{{{ITUNES}}}"
    name = title(session, feed)
    about = (show.description if show else None) or f"Your copies of {name}, from Airwave Archive."
    page = f"{base}/podcasts/feeds/{feed.id}"

    root = ET.Element("rss", {"version": "2.0"})
    channel = _add(root, "channel")
    _add(channel, "title", name)
    _add(channel, "link", page)
    _add(channel, "description", about)
    _add(channel, "language", "en-us")
    _add(channel, "generator", "Airwave Archive")
    _add(channel, "lastBuildDate", _when(utcnow()))
    _add(channel, it + "author", feed.author or (show.author if show and show.author else "Airwave Archive"))
    _add(channel, it + "summary", about)
    _add(channel, it + "explicit", "false")
    _add(channel, it + "type", "episodic")  # newest first, as the show lists them
    _add(channel, it + "block", "Yes")      # never listed in Apple's directory
    art = feed.art_hash or (show.art_hash if show else None)
    if art:
        url = f"{base}/art/{art}.jpg"
        _add(channel, it + "image", href=url)
        image = _add(channel, "image")
        _add(image, "url", url)
        _add(image, "title", name)
        _add(image, "link", page)

    for e in found:
        suffix = Path(e.file_path).suffix.lower() or ".mp3"
        entry = _add(channel, "item")
        _add(entry, "title", e.title)
        if e.description:
            lines = [p.strip() for p in e.description.split("\n\n") if p.strip()]
            _add(entry, "description", _html(lines))
            _add(entry, it + "summary", e.description)
        _add(entry, "enclosure", url=f"{base}/feeds/{feed.token}/podcast/{e.id}{suffix}",
             length=str(e.file_bytes or (folder / e.file_path).stat().st_size),
             type=AUDIO_TYPES.get(suffix, e.audio_type or "audio/mpeg"))
        # Its id in the show's own feed, so it's the same episode to apps.
        _add(entry, "guid", e.guid, isPermaLink="false")
        _add(entry, "pubDate", _when(when(e)))
        if e.duration_seconds:
            _add(entry, it + "duration", str(round(e.duration_seconds)))
        if e.season:
            _add(entry, it + "season", str(e.season))
        if e.episode_number:
            _add(entry, it + "episode", str(e.episode_number))
        _add(entry, it + "episodeType", e.episode_type if e.episode_type in ("trailer", "bonus") else "full")
        if e.link:
            _add(entry, "link", e.link)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
