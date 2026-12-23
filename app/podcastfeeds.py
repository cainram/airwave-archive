"""Private podcast feeds of podcasts (owner, 2026-12-23): a feed of one
show for podcast apps, of the episodes the app has downloaded, so a phone
plays your own copies from your server, including episodes the show has
since taken out of its own feed.

It's an ordinary feed (``feeds`` table, ``kind = "podcast_show"``,
``podcast_show_id``) with all of radio's choices (owner, 2026-12-23):
a draft until published, a private address, a new link, the QR code,
Delete, its own name, description, author and picture (else the show's),
the order (oldest first unless changed), and how episodes come out: all
at once (each dated as the show released it), or rolling on a schedule
(app/rolling.py; each dated when it came out, the show's date in its
notes), working through the archive from the chosen end. Brand-new
episodes wait their turn at the end of the line: these feeds are for
reliving a show's archive, not keeping up with it (owner). Episodes keep
the show's own ids (guids); new downloads join by themselves."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Feed, PodcastEpisode, PodcastFeedRelease, PodcastShow, utcnow
from app.feeds import AUDIO_TYPES, ITUNES, _add, _html, _when, new_token

KIND = "podcast_show"


def is_it(feed: Feed | None) -> bool:
    """Whether it's a podcast's feed."""
    return feed is not None and feed.kind == KIND


def the_feed(session: Session, show: PodcastShow) -> Feed | None:
    """The show's feed, if it has one."""
    return session.scalar(select(Feed).where(Feed.kind == KIND, Feed.podcast_show_id == show.id).limit(1))


def make(session: Session, show: PodcastShow, title: str | None = None) -> Feed:
    """The show's feed: a new draft (oldest first, all at once until the
    form says otherwise), unless it has one already."""
    feed = the_feed(session, show)
    if feed is None:
        now = utcnow()
        feed = Feed(kind=KIND, podcast_show_id=show.id, token=new_token(), title=title or show.title,
                    newest_first=False, created_at=now, updated_at=now)
        session.add(feed)
        session.flush()
    return feed


def all_feeds(session: Session) -> list[Feed]:
    """Every podcast feed, newest first."""
    return list(session.scalars(select(Feed).where(Feed.kind == KIND).order_by(Feed.created_at.desc())))


def show_of(session: Session, feed: Feed) -> PodcastShow | None:
    return session.get(PodcastShow, feed.podcast_show_id) if feed.podcast_show_id else None


def title(session: Session, feed: Feed) -> str:
    """Its own name (the show's, unless changed)."""
    show = show_of(session, feed)
    return feed.title or (show.title if show else "Podcast")


def description(session: Session, feed: Feed) -> str:
    """Its own description, else the show's."""
    show = show_of(session, feed)
    return feed.description or (show.description if show else None) or \
        f"Your copies of {title(session, feed)}, from Airwave Archive."


def author(session: Session, feed: Feed) -> str:
    """Its own author, else the show's host."""
    show = show_of(session, feed)
    return feed.author or (show.author if show and show.author else "Airwave Archive")


def picture(session: Session, feed: Feed) -> str | None:
    """Its own picture, else the show's."""
    show = show_of(session, feed)
    return feed.art_hash or (show.art_hash if show else None)


def episodes(session: Session, feed: Feed, folder: Path) -> list[PodcastEpisode]:
    """The show's downloaded episodes whose files are there, in the feed's
    order: oldest first (as they come out of a rolling feed), or newest
    first if chosen."""
    if not feed.podcast_show_id:
        return []
    rows = session.scalars(
        select(PodcastEpisode)
        .where(PodcastEpisode.show_id == feed.podcast_show_id, PodcastEpisode.download_status == "done",
               PodcastEpisode.file_path.is_not(None))).all()
    found = sorted((e for e in rows if (folder / e.file_path).is_file()), key=order_key)
    return found[::-1] if feed.newest_first else found


def order_key(e: PodcastEpisode):
    """Oldest first: by date; episodes out the same day by the show's own
    numbers, then as the show's feed lists them (newest first there, so a
    later row is older)."""
    return when(e), e.episode_number or 0, -e.id


def out(session: Session, feed: Feed) -> dict[int, object]:
    """A rolling feed's episodes that are out: episode id -> when."""
    return dict(session.execute(select(PodcastFeedRelease.episode_id, PodcastFeedRelease.released_at)
                                .where(PodcastFeedRelease.feed_id == feed.id)).all())


def in_the_feed(session: Session, feed: Feed, folder: Path) -> list[tuple[PodcastEpisode, object]]:
    """What podcast apps see: (episode, its date there). All at once: every
    downloaded episode, dated as the show released it. Rolling: those out,
    dated when they came out."""
    found = episodes(session, feed, folder)
    released = out(session, feed)
    if not feed.rolling:
        # (After "Let everything out", what came out keeps its date; later
        # downloads come with the show's.)
        return [(e, released.get(e.id) or when(e)) for e in found]
    return [(e, released[e.id]) for e in found if e.id in released]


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
    if feed.rolling and e.id not in out(session, feed):
        return None               # (not out yet)
    path = (folder / e.file_path).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        return None
    return path


def rss(session: Session, feed: Feed, base: str, folder: Path) -> bytes:
    """The feed, as RSS (XML), like app/feeds.py's: its name, picture and
    description (else the show's), and one item per episode it holds."""
    found = in_the_feed(session, feed, folder)
    found.sort(key=lambda pair: (pair[1], *order_key(pair[0])[1:]), reverse=feed.newest_first)
    it = f"{{{ITUNES}}}"
    name = title(session, feed)
    about = description(session, feed)
    page = f"{base}/podcasts/feeds/{feed.id}"

    root = ET.Element("rss", {"version": "2.0"})
    channel = _add(root, "channel")
    _add(channel, "title", name)
    _add(channel, "link", page)
    _add(channel, "description", about)
    _add(channel, "language", "en-us")
    _add(channel, "generator", "Airwave Archive")
    _add(channel, "lastBuildDate", _when(utcnow()))
    _add(channel, it + "author", author(session, feed))
    _add(channel, it + "summary", about)
    _add(channel, it + "explicit", "false")
    # Oldest first: a "serial" show, listed and played in order.
    _add(channel, it + "type", "episodic" if feed.newest_first else "serial")
    _add(channel, it + "block", "Yes")      # never listed in Apple's directory
    art = picture(session, feed)
    if art:
        url = f"{base}/art/{art}.jpg"
        _add(channel, it + "image", href=url)
        image = _add(channel, "image")
        _add(image, "url", url)
        _add(image, "title", name)
        _add(image, "link", page)

    for e, dated in found:
        suffix = Path(e.file_path).suffix.lower() or ".mp3"
        entry = _add(channel, "item")
        _add(entry, "title", e.title)
        lines = [p.strip() for p in (e.description or "").split("\n\n") if p.strip()]
        if dated != when(e) and e.published_at:
            # Dated when it came out here: the show's own date goes in its notes.
            lines.insert(0, f"First released {e.published_at:%B} {e.published_at.day}, {e.published_at.year}.")
        if lines:
            _add(entry, "description", _html(lines))
            _add(entry, it + "summary", "\n\n".join(lines))
        _add(entry, "enclosure", url=f"{base}/feeds/{feed.token}/podcast/{e.id}{suffix}",
             length=str(e.file_bytes or (folder / e.file_path).stat().st_size),
             type=AUDIO_TYPES.get(suffix, e.audio_type or "audio/mpeg"))
        # Its id in the show's own feed, so it's the same episode to apps.
        _add(entry, "guid", e.guid, isPermaLink="false")
        _add(entry, "pubDate", _when(dated))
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
