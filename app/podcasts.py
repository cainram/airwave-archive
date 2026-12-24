"""Podcasts: shows the owner subscribes to by their feed address.

The app fetches a show's feed (an RSS file: the show's details and its
list of episodes, with each episode's audio address) when the owner adds
the show or presses "Check for new episodes", and by itself on a schedule
(app/podcast_schedule.py, step 3), and keeps what it says in the database.
Downloading is app/podcast_downloads.py.

The owner may paste the feed's address, an Apple Podcasts page's address
(the app asks Apple's lookup for the feed's address), or the show's web
site (whose page usually names its feed). Or they search for the show by
name: ``search_directory`` asks Apple's podcast directory, only when they
press Search, and each show found carries its feed's address.

**Feeds that move:** a feed that says it has moved (``<itunes:new-feed-url>``)
or whose address sends the app on for good (a "permanent redirect", 301 or
308) is followed: the show keeps the new address, and its page says so.
**Feeds that stop working** are counted (``check_failures``, since
``failing_since``); the page says how long, and the episodes stay.

Episodes that drop out of a show's feed are kept: the archive remembers
everything it has seen.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import artwork
from app.db import PodcastEpisode, PodcastShow, utcnow

log = logging.getLogger(__name__)

FETCH_TIMEOUT = 30          # seconds
MAX_FEED_BYTES = 60_000_000  # some long-running shows' feeds are tens of MB
PAGE_BYTES = 2_000_000
# A plain name for the app (no personal details): some hosts turn away
# requests that don't say who's asking.
USER_AGENT = "AirwaveArchive/1.0 (self-hosted podcast archiver)"

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}"
ATOM = "{http://www.w3.org/2005/Atom}"


class CantFetch(Exception):
    """A feed couldn't be fetched or read; the message says why, plainly.
    ``code`` is the site's error number, when it gave one."""
    code: int | None = None


# ------------------------------------------------------------------ reading a feed

@dataclass
class FoundEpisode:
    guid: str
    title: str
    published_at: datetime | None = None   # UTC, as the feed says
    description: str | None = None         # plain text
    audio_url: str | None = None
    audio_type: str | None = None
    audio_bytes: int | None = None
    duration_seconds: float | None = None
    season: int | None = None
    episode_number: int | None = None
    episode_type: str | None = None        # "full", "trailer", "bonus"
    link: str | None = None


@dataclass
class FoundShow:
    title: str
    author: str | None = None
    description: str | None = None
    link: str | None = None
    image_url: str | None = None
    new_feed_url: str | None = None         # <itunes:new-feed-url>: the show has moved
    episodes: list[FoundEpisode] = field(default_factory=list)
    skipped: int = 0                         # items with no audio


class _Text(HTMLParser):
    """HTML (as shows write their descriptions) to plain text, keeping
    paragraphs and line breaks."""

    BREAKS = {"br"}
    BLOCKS = {"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BREAKS:
            self.parts.append("\n")
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")
        if tag == "li":
            self.parts.append("• ")

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        self.parts.append(data)


def plain_text(html: str | None) -> str | None:
    """A description as plain text: tags out, spaces tidied, at most one
    empty line between paragraphs. None if nothing's left."""
    if not html or not html.strip():
        return None
    if "<" in html:
        parser = _Text()
        parser.feed(html)
        parser.close()
        text = "".join(parser.parts)
    else:
        text = unescape(html)
    lines = [" ".join(line.split()) for line in text.replace("\r", "").split("\n")]
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return text or None


def _text(element, *names) -> str | None:
    """The first of ``names`` under ``element`` that has text, stripped."""
    for name in names:
        found = element.find(name)
        if found is not None and found.text and found.text.strip():
            return found.text.strip()
    return None


def parse_duration(text: str | None) -> float | None:
    """<itunes:duration>: "1:02:03", "62:03", "3723" or "3723.5"."""
    if not text:
        return None
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    if not parts or len(parts) > 3 or any(p < 0 for p in parts):
        return None
    seconds = 0.0
    for p in parts:
        seconds = seconds * 60 + p
    return seconds or None


def parse_date(text: str | None) -> datetime | None:
    """<pubDate> (as in email: "Tue, 20 Dec 2026 05:00:00 GMT"), in UTC.
    None if missing or unreadable: never a made-up date."""
    if not text:
        return None
    try:
        when = parsedate_to_datetime(text.strip())
    except (TypeError, ValueError, IndexError):
        try:   # some feeds write ISO dates instead
            when = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone(timezone.utc).replace(tzinfo=None)


def _whole(text: str | None) -> int | None:
    try:
        return int(text.strip()) if text and text.strip() else None
    except ValueError:
        return None


def parse_feed(data: bytes) -> FoundShow:
    """Read an RSS feed. Raises CantFetch if it isn't one."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise CantFetch("That address didn't give a podcast feed the app can read.") from None
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise CantFetch("That address didn't give a podcast feed (an RSS feed).")
    image = channel.find(f"{ITUNES}image")
    image_url = (image.get("href") or "").strip() if image is not None else ""
    show = FoundShow(
        title=_text(channel, "title") or "Untitled show",
        author=_text(channel, f"{ITUNES}author", "managingEditor"),
        description=plain_text(_text(channel, "description", f"{ITUNES}summary")),
        link=_text(channel, "link"),
        image_url=image_url or _text(channel, "image/url"),
        new_feed_url=_text(channel, f"{ITUNES}new-feed-url"),
    )
    seen = set()
    for item in channel.findall("item"):
        enclosure = item.find("enclosure")
        audio_url = (enclosure.get("url") or "").strip() if enclosure is not None else ""
        if not audio_url:
            show.skipped += 1
            continue
        title = _text(item, "title", f"{ITUNES}title") or "Untitled episode"
        guid = _text(item, "guid") or audio_url
        if guid in seen:
            continue   # (a feed listing an episode twice)
        seen.add(guid)
        show.episodes.append(FoundEpisode(
            guid=guid, title=title,
            published_at=parse_date(_text(item, "pubDate")),
            description=plain_text(_text(item, f"{CONTENT}encoded", "description", f"{ITUNES}summary")),
            audio_url=audio_url,
            audio_type=(enclosure.get("type") or "").strip() or None,
            audio_bytes=_whole(enclosure.get("length")) or None,
            duration_seconds=parse_duration(_text(item, f"{ITUNES}duration")),
            season=_whole(_text(item, f"{ITUNES}season")),
            episode_number=_whole(_text(item, f"{ITUNES}episode")),
            episode_type=(_text(item, f"{ITUNES}episodeType") or "").lower() or None,
            link=_text(item, "link"),
        ))
    return show


# ------------------------------------------------------------------ fetching

class _Redirects(urllib.request.HTTPRedirectHandler):
    """Notes whether every redirect on the way was permanent (301, 308)."""

    def __init__(self):
        self.hops, self.all_permanent = 0, True

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops += 1
        self.all_permanent = self.all_permanent and code in (301, 308)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str, headers: dict | None = None):
    """(Tests replace this.) The response's ``permanent`` is True when it
    came from another address for good (only permanent redirects).
    ``headers`` are extra ones (Podcast Index's key)."""
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/xml;q=0.9, text/xml;q=0.9, */*;q=0.5",
        **(headers or {})})
    redirects = _Redirects()
    response = urllib.request.build_opener(redirects).open(request, timeout=FETCH_TIMEOUT)
    response.permanent = redirects.hops > 0 and redirects.all_permanent
    return response


def _get(url: str, limit: int, headers: dict | None = None) -> tuple[bytes, str, str]:
    """(the body, its content type, the address it came from after any
    redirects). Raises CantFetch with a plain reason."""
    data, kind, final, _moved = _get_moved(url, limit, headers)
    return data, kind, final


def _said_no(message: str, code: int) -> CantFetch:
    error = CantFetch(message)
    error.code = code
    return error


def _get_moved(url: str, limit: int, headers: dict | None = None) -> tuple[bytes, str, str, bool]:
    """``_get``, and whether it moved there for good."""
    try:
        with (_open(url, headers) if headers else _open(url)) as response:
            data = response.read(limit + 1)
            kind = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            final = response.geturl() or url
            moved = bool(getattr(response, "permanent", False)) and final != url
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise _said_no("Nothing was found at that address (error 404). Check it's the whole address.", 404) from None
        if error.code == 410:
            raise _said_no("That show's feed is gone: its host says it was removed (error 410).", 410) from None
        raise _said_no(f"The site said no (error {error.code}).", error.code) from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = getattr(error, "reason", None) or error
        if "timed out" in str(reason):
            raise CantFetch("The site took too long to answer.") from None
        raise CantFetch(f"The app couldn't reach that address ({reason}).") from None
    if len(data) > limit:
        raise CantFetch("That feed is too big for the app to read.")
    return data, kind, final, moved


_APPLE_ID = re.compile(r"(?:podcasts|itunes)\.apple\.com/.*?\bid(\d+)", re.I)


class _FeedLink(HTMLParser):
    """A web page's <link rel="alternate" type="application/rss+xml">."""

    def __init__(self):
        super().__init__()
        self.found: str | None = None

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "link" and self.found is None and "alternate" in a.get("rel", "").lower() \
                and a.get("type", "").lower() in ("application/rss+xml", "application/atom+xml") and a.get("href"):
            self.found = a["href"].strip()


def _just_secure(old: str, new: str) -> bool:
    """The same address, only made secure (http:// -> https://)."""
    return old.lower().startswith("http://") and new.lower().startswith("https://") and old[7:] == new[8:]


def find_feed(address: str) -> tuple[str, FoundShow]:
    """(the feed's address, what it says) for what the owner pasted: a
    feed's address, an Apple Podcasts page, or a web page naming its feed.
    Raises CantFetch with a plain reason."""
    address = address.strip()
    if address.lower().startswith(("feed://", "pcast://", "itpc://", "podcast://")):
        address = "https://" + address.split("://", 1)[1]
    if "://" not in address and "." in address:
        address = "https://" + address
    parts = urlsplit(address)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise CantFetch("That isn't a web address: paste the show's feed address (it starts with https://).")
    apple = _APPLE_ID.search(address)
    if apple:
        data, _kind, _final = _get(f"https://itunes.apple.com/lookup?id={apple[1]}&entity=podcast", PAGE_BYTES)
        try:
            results = json.loads(data).get("results") or []
        except (ValueError, AttributeError):
            results = []
        feed = next((r.get("feedUrl") for r in results if r.get("feedUrl")), None)
        if not feed:
            raise CantFetch("Apple didn't say where that show's feed is. Try the show's own web site, "
                            "or its feed address.")
        address = feed
    data, kind, final, moved = _get_moved(address, MAX_FEED_BYTES)
    if kind in ("text/html", "application/xhtml+xml") or data.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        finder = _FeedLink()
        finder.feed(data[:PAGE_BYTES].decode("utf-8", "replace"))
        if not finder.found:
            raise CantFetch("That's a web page, and it doesn't say where its podcast feed is. "
                            "Look on the show's site for “RSS” and paste that address.")
        address = urljoin(final, finder.found)
        data, kind, final, moved = _get_moved(address, MAX_FEED_BYTES)
    return (final if moved else address), parse_feed(data)


DIRECTORY_LIMIT = 25    # shows a directory search lists at most


@dataclass
class DirectoryShow:
    """A show a podcast directory found: enough to choose it and subscribe."""
    name: str
    feed_url: str
    host: str | None = None
    episodes: int | None = None
    latest: datetime | None = None          # its newest episode, as the directory says
    genre: str | None = None
    picture_url: str | None = None          # the directory's small picture (the browser loads it)
    page_url: str | None = None             # the show's page in the directory
    directory: str = "Apple Podcasts"
    apple_id: int | None = None             # its Apple Podcasts number (both directories know it)


def _directory_date(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")) if text else None
    except ValueError:
        return None


def search_directory(typed: str, limit: int = DIRECTORY_LIMIT) -> list[DirectoryShow]:
    """Shows whose name (or host) matches what was typed, from Apple's
    podcast directory: free, with no account or key. Only shows with a feed
    address are listed (Apple-only shows have none). Raises CantFetch with
    a plain reason."""
    typed = " ".join(typed.split())
    if not typed:
        return []
    query = urlencode({"media": "podcast", "entity": "podcast", "limit": limit, "term": typed})
    try:
        data, _kind, _final = _get(f"https://itunes.apple.com/search?{query}", PAGE_BYTES)
    except CantFetch as error:
        raise CantFetch(f"Apple's podcast directory couldn't be searched. {error}") from None
    try:
        results = json.loads(data).get("results") or []
    except (ValueError, AttributeError):
        raise CantFetch("Apple's podcast directory gave an answer the app couldn't read. "
                        "Try again in a moment.") from None
    found, seen = [], set()
    for r in results:
        if not isinstance(r, dict):
            continue
        feed, name = (r.get("feedUrl") or "").strip(), (r.get("collectionName") or "").strip()
        if not feed or not name or feed in seen:
            continue
        seen.add(feed)
        count = r.get("trackCount")
        host = (r.get("artistName") or "").strip() or None
        found.append(DirectoryShow(
            name=name, feed_url=feed,
            host=None if host == name else host,
            episodes=count if isinstance(count, int) and count > 0 else None,
            latest=_directory_date(r.get("releaseDate")),
            genre=(r.get("primaryGenreName") or "").strip() or None,
            picture_url=r.get("artworkUrl100") or r.get("artworkUrl60"),
            page_url=r.get("collectionViewUrl"),
            apple_id=r.get("collectionId") if isinstance(r.get("collectionId"), int) else None))
    return found


# Podcast Index (podcastindex.org): an open directory, which also lists
# independent and older shows Apple doesn't. Searching it needs a free
# account's key and secret, which the owner enters in Settings (they're
# never in the code, which is public).
INDEX_KEY, INDEX_SECRET = "podcast_index_key", "podcast_index_secret"
INDEX_API = "https://api.podcastindex.org/api/1.0"


class BadIndexKey(CantFetch):
    """Podcast Index turned the key down."""


def _index_headers(key: str, secret: str, now: float | None = None) -> dict:
    """Podcast Index's sign-in for one request: the key, the time, and a
    fingerprint of key + secret + time (so the secret itself isn't sent)."""
    date = str(int(time.time() if now is None else now))
    return {"X-Auth-Key": key, "X-Auth-Date": date,
            "Authorization": hashlib.sha1((key + secret + date).encode()).hexdigest()}


def _url_key(url: str) -> str:
    """A feed address, ignoring http/https, "www." and a final "/"."""
    rest = url.strip().lower().split("://", 1)[-1]
    return rest.removeprefix("www.").rstrip("/")


def search_index(typed: str, key: str, secret: str, limit: int = DIRECTORY_LIMIT) -> list[DirectoryShow]:
    """Shows matching what was typed, from Podcast Index. Feeds it marks
    dead are left out (they can't be subscribed to). Raises BadIndexKey
    when the key is turned down, CantFetch for other problems."""
    typed = " ".join(typed.split())
    if not typed:
        return []
    url = f"{INDEX_API}/search/byterm?" + urlencode({"q": typed, "max": limit})
    try:
        data, _kind, _final = _get(url, PAGE_BYTES, _index_headers(key, secret))
    except CantFetch as error:
        if error.code in (401, 403):
            raise BadIndexKey("Podcast Index turned down the key and secret in Settings. "
                              "Check them on api.podcastindex.org, and enter them again.") from None
        raise CantFetch(f"Podcast Index couldn't be searched. {error}") from None
    try:
        answer = json.loads(data)
        results = answer.get("feeds") or []
    except (ValueError, AttributeError):
        raise CantFetch("Podcast Index gave an answer the app couldn't read. Try again in a moment.") from None
    if str(answer.get("status", "true")).lower() == "false":
        raise BadIndexKey("Podcast Index turned down the key and secret in Settings. "
                          "Check them on api.podcastindex.org, and enter them again.")
    found, seen = [], set()
    for r in results:
        if not isinstance(r, dict) or r.get("dead"):
            continue
        feed, name = (r.get("url") or "").strip(), (r.get("title") or "").strip()
        if not feed.lower().startswith(("http://", "https://")) or not name or _url_key(feed) in seen:
            continue
        seen.add(_url_key(feed))
        host = (r.get("author") or r.get("ownerName") or "").strip() or None
        newest, count = r.get("newestItemPubdate"), r.get("episodeCount")
        genres = r.get("categories") if isinstance(r.get("categories"), dict) else {}
        found.append(DirectoryShow(
            name=name, feed_url=feed,
            host=None if host == name else host,
            episodes=count if isinstance(count, int) and count > 0 else None,
            latest=datetime.fromtimestamp(newest, timezone.utc) if isinstance(newest, int) and newest > 0 else None,
            genre=next((str(g) for g in genres.values() if g), None),
            picture_url=(r.get("artwork") or r.get("image") or "").strip() or None,
            page_url=f"https://podcastindex.org/podcast/{r['id']}" if r.get("id") else None,
            directory="Podcast Index",
            apple_id=r.get("itunesId") if isinstance(r.get("itunesId"), int) else None))
    return found


@dataclass
class DirectoryAnswer:
    shows: list[DirectoryShow]
    asked: list[str]                        # the directories searched, by name
    problems: list[str]                     # what went wrong (the other's shows are still listed)


def find_shows(typed: str, index_key: str | None = None, index_secret: str | None = None) -> DirectoryAnswer:
    """Search Apple's directory, and Podcast Index too when there's a key,
    both at once. One list: Apple's shows first, then the ones only Podcast
    Index has (the same show is listed once: by feed address or its Apple
    number)."""
    jobs = {"Apple Podcasts": lambda: search_directory(typed)}
    if index_key and index_secret:
        jobs["Podcast Index"] = lambda: search_index(typed, index_key, index_secret)
    results: dict[str, list[DirectoryShow]] = {}
    errors: dict[str, str] = {}

    def run(name, job):
        try:
            results[name] = job()
        except CantFetch as error:
            errors[name] = str(error)

    threads = [threading.Thread(target=run, args=item, daemon=True) for item in jobs.items()]
    for t in threads:
        t.start()
    for t in threads:
        t.join(FETCH_TIMEOUT + 5)
    shows, urls, apple_ids = [], set(), set()
    for name in jobs:
        for d in results.get(name, []):
            if _url_key(d.feed_url) in urls or (d.apple_id and d.apple_id in apple_ids):
                continue
            urls.add(_url_key(d.feed_url))
            if d.apple_id:
                apple_ids.add(d.apple_id)
            shows.append(d)
    problems = [errors[name] for name in jobs if name in errors]
    for name in jobs:
        if name not in results and name not in errors:
            problems.append(f"{name} took too long to answer.")
    return DirectoryAnswer(shows, list(jobs), problems)


# ------------------------------------------------------------------ the database

def show_by_feed(session: Session, feed_url: str) -> PodcastShow | None:
    return session.scalar(select(PodcastShow).where(PodcastShow.feed_url == feed_url))


def _picture(url: str | None, art_dir: Path) -> str | None:
    """The show's picture, kept in the app's own pictures (None if it
    can't be had: a show without its picture is still a show)."""
    if not url:
        return None
    try:
        return artwork.save_picture(artwork.fetch_picture(url, follow_page=False), art_dir)
    except Exception:   # (a picture is never worth failing for)
        log.info("Couldn't fetch a show's picture from %s", url, exc_info=True)
        return None


def save_show(session: Session, feed_url: str, found: FoundShow, art_dir: Path,
              show: PodcastShow | None = None) -> tuple[PodcastShow, list[PodcastEpisode]]:
    """Keep what a feed says: a new show, or ``show`` updated. Episodes are
    matched by their id in the feed (guid); new ones are added, known ones
    updated; ones no longer in the feed are kept. Returns (the show, the
    new episodes)."""
    now = utcnow()
    if show is None:
        show = PodcastShow(feed_url=feed_url, added_at=now)
        session.add(show)
    old_image = show.image_url
    show.title, show.author, show.description = found.title, found.author, found.description
    show.link, show.image_url = found.link, found.image_url
    show.new_feed_url = found.new_feed_url if found.new_feed_url and found.new_feed_url != feed_url else None
    show.checked_at, show.check_error = now, None
    if found.image_url and (found.image_url != old_image or not show.art_hash):
        show.art_hash = _picture(found.image_url, art_dir) or show.art_hash
    session.flush()
    known = {e.guid: e for e in session.scalars(
        select(PodcastEpisode).where(PodcastEpisode.show_id == show.id))}
    new = []
    for e in found.episodes:
        episode = known.get(e.guid)
        if episode is None:
            episode = PodcastEpisode(show_id=show.id, guid=e.guid, first_seen_at=now)
            session.add(episode)
            new.append(episode)
        for name in ("title", "published_at", "description", "audio_url", "audio_type", "audio_bytes",
                     "duration_seconds", "season", "episode_number", "episode_type", "link"):
            setattr(episode, name, getattr(e, name))
        episode.in_feed = True
    found_ids = {e.guid for e in found.episodes}
    for guid, episode in known.items():
        if guid not in found_ids:
            episode.in_feed = False
    session.flush()
    return show, new


def subscribe(session: Session, address: str, art_dir: Path) -> tuple[PodcastShow, bool]:
    """Add a show from what the owner pasted. Returns (the show, (whether
    it's new: False if it was already here, in which case it's checked
    again; the episodes that are new)). Raises CantFetch."""
    feed_url, found = find_feed(address)
    show = show_by_feed(session, feed_url)
    is_new = show is None
    show, new = save_show(session, feed_url, found, art_dir, show)
    return show, (is_new, new)


def check(session: Session, show: PodcastShow, art_dir: Path) -> list[PodcastEpisode]:
    """Fetch a show's feed again (following it if it has moved). Returns
    the new episodes. A failure is kept on the show (``check_error``, and
    counted), and raised."""
    try:
        data, _kind, final, moved = _get_moved(show.feed_url, MAX_FEED_BYTES)
        found = parse_feed(data)
    except CantFetch as error:
        show.check_error = str(error)
        show.checked_at = utcnow()
        show.check_failures = (show.check_failures or 0) + 1
        show.failing_since = show.failing_since or show.checked_at
        raise
    new_address = final if moved else None
    # The feed says where it's gone: follow it if that works.
    if found.new_feed_url and found.new_feed_url != show.feed_url:
        try:
            data, _kind, final, _moved = _get_moved(found.new_feed_url, MAX_FEED_BYTES)
            found = parse_feed(data)
            new_address = final
        except CantFetch:
            pass   # (stay put: the page shows where it says it's gone)
    if new_address and new_address != show.feed_url:
        taken = show_by_feed(session, new_address)
        if taken is None or taken.id == show.id:
            if not _just_secure(show.feed_url, new_address):   # (http -> https isn't worth a notice)
                show.moved_from, show.moved_at = show.feed_url, utcnow()
            show.feed_url = new_address
    show.check_failures, show.failing_since = 0, None
    _show, new = save_show(session, show.feed_url, found, art_dir, show)
    return new


def episodes_of(session: Session, show: PodcastShow) -> list[PodcastEpisode]:
    """A show's episodes, newest first (those without a date last)."""
    return list(session.scalars(
        select(PodcastEpisode).where(PodcastEpisode.show_id == show.id)
        .order_by(PodcastEpisode.published_at.is_(None), PodcastEpisode.published_at.desc(),
                  PodcastEpisode.id.desc())))


def shows(session: Session) -> list[tuple[PodcastShow, int]]:
    """Every show, A–Z (ignoring "The"), with how many episodes it has."""
    from sqlalchemy import func
    counts = dict(session.execute(
        select(PodcastEpisode.show_id, func.count()).group_by(PodcastEpisode.show_id)).all())
    rows = [(s, counts.get(s.id, 0)) for s in session.scalars(select(PodcastShow))]
    return sorted(rows, key=lambda r: re.sub(r"^the\s+", "", r[0].title.casefold()))


def remove(session: Session, show: PodcastShow) -> None:
    """Unsubscribe: the show and what the app knows of its episodes go.
    (Its downloaded files are deleted first: podcast_downloads.delete_files,
    after the confirmation page.) Its private feed goes too: its files
    are gone."""
    from app.podcastfeeds import the_feed
    feed = the_feed(session, show)
    if feed is not None:
        session.delete(feed)
    session.delete(show)


def listened_at(episode: PodcastEpisode) -> int | None:
    """When the episode was last listened to, in milliseconds since 1970
    (UTC), for the player (as radio's ``listening.listened_at``)."""
    row = episode.listening
    if row is None:
        return None
    return int(row.updated_at.replace(tzinfo=timezone.utc).timestamp() * 1000)


def save_place(session: Session, episode: PodcastEpisode, seconds: float, finished: bool) -> None:
    """Where listening is in an episode (or that it reached the end)."""
    from app.db import PodcastListening
    row = episode.listening
    if row is None:
        row = PodcastListening(episode_id=episode.id)
        session.add(row)
        episode.listening = row
    if row.dismissed and (finished or abs((row.position or 0) - seconds) > 1):
        row.dismissed = False      # playing it again puts it back on the home page
    row.position = 0.0 if finished else max(0.0, seconds)
    if finished:
        row.finished = True
    elif seconds > 0:
        row.finished = False
    row.updated_at = utcnow()


def mark_played(session: Session, episode: PodcastEpisode, played: bool) -> None:
    save_place(session, episode, 0.0, played)
    if not played:
        episode.listening.finished = False


# ------------------------------------------------- the home page's two rows

CONTINUE_CARDS = 4      # "Continue listening": the last few started, not finished
NEW_CARDS = 8           # "New episodes": the newest not yet played
NEW_PER_SHOW = 3        # so one daily show can't fill the row
NEW_DAYS = 30           # out in the last month (older ones aren't "new")


def progress(episode: PodcastEpisode):
    """How far into an episode listening got (as radio's
    ``listening.progress``), or None if it isn't started or is finished."""
    from app.listening import STARTED, Progress
    row = episode.listening
    if row is None or row.finished or row.position < STARTED:
        return None
    length = episode.duration_seconds
    if not length:
        return Progress(row.position, None, None)
    return Progress(row.position, max(0.0, length - row.position),
                    min(99, int(row.position / length * 100)))


def continue_listening(session: Session, limit: int = CONTINUE_CARDS) -> list[tuple[PodcastEpisode, object]]:
    """Downloaded episodes started and not finished, the most recently
    played first: (episode, progress)."""
    from app.db import PodcastListening
    from app.listening import STARTED
    rows = session.scalars(
        select(PodcastEpisode).join(PodcastListening)
        .where(PodcastListening.finished.is_(False), PodcastListening.dismissed.is_(False),
               PodcastListening.position >= STARTED, PodcastEpisode.download_status == "done")
        .order_by(PodcastListening.updated_at.desc()).limit(limit)).all()
    return [(e, progress(e)) for e in rows]


def new_episodes(session: Session, limit: int = NEW_CARDS, per_show: int = NEW_PER_SHOW,
                 days: int | None = None) -> list[PodcastEpisode]:
    """The newest downloaded episodes not yet played (nor started, nor
    taken off with ×), out in the last month, newest first: at most a few
    from each show. Episodes without a date aren't counted as new."""
    from app.db import PodcastListening
    from app.listening import STARTED
    since = utcnow() - timedelta(days=NEW_DAYS if days is None else days)
    rows = session.scalars(
        select(PodcastEpisode).outerjoin(PodcastListening)
        .where(PodcastEpisode.download_status == "done", PodcastEpisode.published_at >= since,
               (PodcastListening.episode_id.is_(None))
               | ((PodcastListening.finished.is_(False)) & (PodcastListening.dismissed.is_(False))
                  & (PodcastListening.position < STARTED)))
        .order_by(PodcastEpisode.published_at.desc(), PodcastEpisode.id.desc())).all()
    found, per = [], {}
    for e in rows:
        if per.get(e.show_id, 0) < per_show:
            per[e.show_id] = per.get(e.show_id, 0) + 1
            found.append(e)
            if len(found) == limit:
                break
    return found


def dismiss(session: Session, episode: PodcastEpisode) -> None:
    """Take an episode off the home page's rows (its place is kept)."""
    from app.db import PodcastListening
    row = episode.listening
    if row is None:
        row = PodcastListening(episode_id=episode.id, updated_at=utcnow())
        session.add(row)
        episode.listening = row
    row.dismissed = True


# ------------------------------------------------------------- searching

SEARCH_LIMIT = 100      # episodes shown at most (the newest that match)


@dataclass
class Found:
    shows: list[PodcastShow]
    episodes: list[PodcastEpisode]   # the newest that match, at most SEARCH_LIMIT
    total: int                       # how many episodes match in all

    def __bool__(self) -> bool:
        return bool(self.shows or self.episodes)


def search(session: Session, typed: str, limit: int = SEARCH_LIMIT) -> Found:
    """Podcasts' own search (as audiobooks' is theirs): shows whose name,
    host or description match, and episodes whose title or show notes do
    (with their show's name, so "why files dragons" finds it). Every word
    must match, in any order, and a word can be cut short. A show's name
    alone finds the show, not all its episodes."""
    from app.audiobooks import _folded, search_words
    words = search_words(typed)
    if not words:
        return Found([], [], 0)
    every_show = {s.id: s for s in session.scalars(select(PodcastShow))}
    show_text = {i: _folded(" ".join(t for t in (s.title, s.author) if t)) for i, s in every_show.items()}

    def matches(*texts) -> bool:
        found = " ".join(texts)
        return all(w in found for w in words)

    def episode_matches(show_id, title, notes) -> bool:
        # Every word in the show's name or the episode, but not all of them
        # in the show's name (that finds the show itself; its episodes
        # often name it in their notes, and would all come along).
        name = show_text.get(show_id, "")
        if matches(name):
            return False
        return matches(name, _folded(title or "") + " " + _folded(notes or ""))

    found_shows = [s for i, s in every_show.items()
                   if matches(show_text[i], _folded(s.description or ""))]
    found_shows.sort(key=lambda s: re.sub(r"^the\s+", "", s.title.casefold()))
    ids = [i for i, show_id, title, notes in session.execute(
               select(PodcastEpisode.id, PodcastEpisode.show_id, PodcastEpisode.title,
                      PodcastEpisode.description)
               .order_by(PodcastEpisode.published_at.is_(None), PodcastEpisode.published_at.desc(),
                         PodcastEpisode.id.desc()))
           if episode_matches(show_id, title, notes)]
    shown = ids[:limit]
    rows = {e.id: e for e in session.scalars(select(PodcastEpisode).where(PodcastEpisode.id.in_(shown)))}
    return Found(found_shows, [rows[i] for i in shown if i in rows], len(ids))
