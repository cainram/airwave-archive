"""Podcast feeds of audiobooks (step 4 in docs/PLAN.md).

Three kinds, each a Feed with its own ``kind``:

- ``"book"``: one book (``book_id``);
- ``"book_series"``: every book of a series (named in ``series``), in
  series order: books added to the series later appear too;
- ``"book_picks"``: the books chosen for it (FeedBook), like "On this
  day" chooses its series (owner, 2026-12-01).

Each book is one episode: the whole book, a single MP3 file with the
chapters marked inside (owner's choice, 2026-12-01: one episode per chapter filled the
Podcasts app's "latest" list, and it played chapters in odd orders).

- **The book's file** is made by ffmpeg from the book's files, in chapter
  order, with the book's details, cover and chapter titles. It's an MP3
  with ID3 chapter tags: tried on the owner's iPhone (2026-12-01), Apple's
  Podcasts app showed those chapters in its player for a private feed,
  but not an M4A's chapter marks nor a Podcasting 2.0 chapters list.
  MP3 files that match (same sample rate and channels: a LibriVox book's
  do) are joined as they are, nothing re-encoded, in seconds; anything
  else is encoded to MP3 once.
  It's kept in the app's data folder (``book-feeds/``), never in the
  book's folder, and is never shown in the app: the book's own files
  stay as they are, for playing in the app. It can always be made again.
- **Keeping it up to date:** the file's name holds a fingerprint of what
  went into it (the files, chapter titles and order, details, cover).
  When that changes, a new file is made in the background; the old one
  is sent until the new one is ready, then deleted. The episode keeps
  the same id, so podcast apps see the same episode, not a new one.
- **One builder** (a background thread) makes the files, one at a time,
  so the server stays quick. It's woken when a feed is made, a book is
  edited, a feed is read, and at start-up; it looks at every book feed.
- **Chapters in the feed too,** for other podcast apps: Podcasting 2.0's
  ``podcast:chapters`` (a small JSON list linked from the episode, read
  from the file's own marks, so the two always agree), and the chapter
  times in the episode's notes.
- The rest is like the radio feeds (app/feeds.py): a private address,
  a draft until published, Apple's "serial" show type.
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable
from xml.etree import ElementTree as ET

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app import convert, diskspace
from datetime import datetime, timedelta

from app.db import Book, Feed, FeedBook, utcnow
from app.feeds import ITUNES, _add, _html, _when, new_token
from app.joining import chapters_text

log = logging.getLogger(__name__)

PODCAST = "https://podcastindex.org/namespace/1.0"     # Podcasting 2.0
ET.register_namespace("podcast", PODCAST)

KIND, SERIES_KIND, PICKS_KIND = "book", "book_series", "book_picks"
KINDS = (KIND, SERIES_KIND, PICKS_KIND)
PICKS_TITLE = "My audiobooks"


def is_it(feed: Feed | None) -> bool:
    """Whether it's an audiobook feed (of any kind)."""
    return feed is not None and feed.kind in KINDS


def the_feed(session: Session, book: Book) -> Feed | None:
    """The book's feed, if it has one."""
    return session.scalar(select(Feed).where(Feed.kind == KIND, Feed.book_id == book.id).limit(1))


def make(session: Session, book: Book) -> Feed:
    """The book's feed: a new draft, unless it has one already."""
    feed = the_feed(session, book)
    if feed is None:
        now = utcnow()
        feed = Feed(kind=KIND, book_id=book.id, token=new_token(), title=book.title,
                    created_at=now, updated_at=now)
        session.add(feed)
        session.flush()
    return feed


def the_series_feed(session: Session, series: str) -> Feed | None:
    """The series' feed, if it has one."""
    return next((f for f in session.scalars(select(Feed).where(Feed.kind == SERIES_KIND))
                 if (f.series or "").casefold() == series.casefold()), None)


def make_series(session: Session, series: str) -> Feed:
    """The series' feed: a new draft, unless it has one already."""
    feed = the_series_feed(session, series)
    if feed is None:
        now = utcnow()
        feed = Feed(kind=SERIES_KIND, series=series, token=new_token(), title=series,
                    created_at=now, updated_at=now)
        session.add(feed)
        session.flush()
    return feed


def make_picks(session: Session, title: str, book_ids: list[int]) -> Feed:
    """A new feed of chosen books (a draft)."""
    now = utcnow()
    feed = Feed(kind=PICKS_KIND, token=new_token(), title=title or PICKS_TITLE,
                created_at=now, updated_at=now)
    session.add(feed)
    session.flush()
    set_picks(session, feed, book_ids, now)
    return feed


def set_picks(session: Session, feed: Feed, book_ids: list[int], now: datetime | None = None) -> None:
    """The books chosen for the feed. Books already in it keep their date;
    new ones are dated now (a second apart, in library order), so podcast
    apps show them as new."""
    now = now or utcnow()
    have = {row.book_id: row for row in session.scalars(select(FeedBook).where(FeedBook.feed_id == feed.id))}
    wanted = [b for b in library_order(session) if b.id in set(book_ids)]
    for book_id, row in have.items():
        if book_id not in {b.id for b in wanted}:
            session.delete(row)
    for n, book in enumerate(b for b in wanted if b.id not in have):
        session.add(FeedBook(feed_id=feed.id, book_id=book.id, added_at=now + timedelta(seconds=n)))
    feed.updated_at = now
    session.flush()


def library_order(session: Session) -> list[Book]:
    """Every book: by author, then series (in order), then title."""
    from app.audiobooks import series_order
    books = list(session.scalars(select(Book)))
    groups: dict[tuple, list[Book]] = {}
    for b in books:
        groups.setdefault(((b.author or "").casefold(), (b.series or "").casefold()), []).append(b)
    found = []
    for key in sorted(groups):
        found += series_order(groups[key]) if key[1] else sorted(groups[key], key=lambda b: b.title.casefold())
    return found


@dataclass
class Episode:
    """One book in a feed."""
    book: Book
    number: int          # its place: Apple's episode number
    added: datetime      # UTC: its date in podcast apps


def episodes(session: Session, feed: Feed) -> list[Episode]:
    """The feed's books, in order. Dates: books there when the feed was
    made count as added then (a second apart, in order); later ones, when
    they arrived (a series') or were chosen."""
    if feed.kind == KIND:
        book = session.get(Book, feed.book_id) if feed.book_id else None
        books, dates = ([book] if book else []), {}
    elif feed.kind == SERIES_KIND:
        from app.audiobooks import in_series
        group = in_series(session, feed.series or "")
        books, dates = (group.books if group else []), {}
        dates = {b.id: b.created_at for b in books if b.created_at > feed.created_at}
    else:
        rows = {r.book_id: r.added_at for r in session.scalars(select(FeedBook).where(FeedBook.feed_id == feed.id))}
        books = [b for b in library_order(session) if b.id in rows]
        dates = rows
    return [Episode(b, n, dates.get(b.id) or feed.created_at + timedelta(seconds=n - 1))
            for n, b in enumerate(books, start=1)]


def all_feeds(session: Session) -> list[Feed]:
    """Every audiobook feed, newest first."""
    return list(session.scalars(select(Feed).where(Feed.kind.in_(KINDS)).order_by(Feed.created_at.desc())))


def feed_title(session: Session, feed: Feed) -> str:
    """A one-book feed is called after its book (as it is now)."""
    if feed.kind == KIND and feed.book_id:
        book = session.get(Book, feed.book_id)
        if book:
            return book.title
    return feed.title


def books_wanted(session: Session) -> set[int]:
    """Every book some feed holds (their files are made and kept)."""
    found: set[int] = set()
    for feed in all_feeds(session):
        found |= {e.book.id for e in episodes(session, feed)}
    return found


# Set by app/main.py: where the books' files are, where the made files go,
# and where a picture is kept (by its hash).
books_folder: Callable[[], Path] = lambda: Path("audiobooks")
made_folder: Callable[[], Path] = lambda: Path("data") / "book-feeds"
picture_path: Callable[[str], Path | None] = lambda art_hash: None

KBPS_MONO, KBPS_STEREO = 64, 128    # when encoding to MP3: plenty for speech
FORMAT = "mp3-id3-chapters"         # (part of the fingerprint: a new way makes new files)
TEMPORARY = ".making-"              # start of a half-made file's name


@dataclass
class Chapter:
    title: str
    start: float        # seconds into the book's file
    end: float


@dataclass
class Plan:
    """What the book's file is made of."""
    book_id: int
    paths: list[Path]           # the book's files, in order
    lengths: list[float]        # their lengths (seconds)
    chapters: list[Chapter]
    tags: dict[str, str]
    cover: Path | None
    fingerprint: str

    @property
    def seconds(self) -> float:
        return sum(self.lengths)

    @property
    def name(self) -> str:
        return f"book-{self.book_id}-{self.fingerprint}.mp3"


def plan(book: Book) -> Plan | None:
    """What the book's file would be made of (None if it has no chapters
    whose files are there). Lengths are the scan's; chapters inside a file
    (an M4B's) keep their place in it."""
    files, offsets, lengths = [], {}, []
    for chapter in book.chapters:
        f = chapter.file
        if f is None or f.missing or f.id in offsets:
            continue
        offsets[f.id] = sum(lengths)
        files.append(f)
        lengths.append(f.duration_seconds or 0.0)
    if not files or not all(lengths):
        return None
    starts = [(offsets[c.file.id] + (c.start_seconds or 0), c.title or "") for c in book.chapters
              if c.file is not None and c.file.id in offsets]
    starts.sort(key=lambda s: s[0])
    total = sum(lengths)
    chapters = [Chapter(title or f"Chapter {n}", start, starts[n][0] if n < len(starts) else total)
                for n, (start, title) in enumerate(starts, start=1)]
    tags = {"title": book.title, "album": book.title, "artist": book.author or "",
            "album_artist": book.author or "", "composer": book.narrator or "",
            "genre": "Audiobook", "comment": book.description or ""}
    art = book.cover_hash or book.art_hash
    cover = picture_path(art) if art else None
    print_ = hashlib.sha256(repr((
        [(f.name, f.size_bytes, f.mtime_ns) for f in files],
        [(c.title, round(c.start, 2)) for c in chapters], sorted(tags.items()), art,
        KBPS_MONO, KBPS_STEREO, FORMAT)).encode()).hexdigest()[:12]
    return Plan(book.id, [books_folder() / book.folder / f.name for f in files], lengths,
                chapters, tags, cover, print_)


def made_files(book_id: int) -> list[Path]:
    """The book's made files, newest first."""
    folder = made_folder()
    if not folder.is_dir():
        return []
    return sorted(folder.glob(f"book-{book_id}-*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)


def ready_file(book: Book | None) -> Path | None:
    """The book's file to send: the one for the book as it is now, else
    the last one made (while a new one is being made)."""
    if book is None:
        return None
    wanted = plan(book)
    if wanted is not None and (made_folder() / wanted.name).is_file():
        return made_folder() / wanted.name
    found = made_files(book.id)
    return found[0] if found else None


def up_to_date(book: Book) -> bool:
    wanted = plan(book)
    return wanted is not None and (made_folder() / wanted.name).is_file()


# --------------------------------------------------------------- making it

@dataclass
class Status:
    """How making a book's file is going (kept in memory only)."""
    fingerprint: str
    progress: float = 0.0
    error: str | None = None
    busy: bool = True


STATUS: dict[int, Status] = {}
REMAKE: set[int] = set()   # books whose file is to be made again (Advanced page)
_WAKE = threading.Event()
_started = False


def status(book: Book | None) -> Status | None:
    """How making this book's file is going, if it's being made or failed
    (for the book as it is now)."""
    if book is None:
        return None
    wanted = plan(book)
    found = STATUS.get(book.id)
    if found is None or wanted is None or found.fingerprint != wanted.fingerprint:
        return None
    return found


def retry(book_id: int) -> None:
    STATUS.pop(book_id, None)
    wake()


def wake() -> None:
    """Have the builder look at every book feed again."""
    _WAKE.set()


def command(p: Plan, listing: Path, chapters: Path, target: Path, sound: tuple | None) -> list[str]:
    """ffmpeg: the book's files one after another as one MP3, with the
    chapters (ID3 chapter tags), details and cover. ``sound``: (sample
    rate, channels) when they're all MP3s alike (joined as they are), else
    None (encoded)."""
    cmd = [convert.ffmpeg_path() or "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y",
           "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(chapters)]
    if p.cover is not None:
        cmd += ["-i", str(p.cover), "-map", "0:a", "-map", "2:0", "-c:v", "copy",
                "-disposition:v", "attached_pic", "-metadata:s:v", "title=Cover",
                "-metadata:s:v", "comment=Cover (front)"]
    else:
        cmd += ["-map", "0:a"]
    cmd += ["-map_metadata", "1", "-map_chapters", "1", "-sn", "-dn"]
    if sound is not None:
        cmd += ["-c:a", "copy"]
    else:
        mono = _all_mono(p.paths)
        cmd += ["-c:a", "libmp3lame", "-b:a", f"{KBPS_MONO if mono else KBPS_STEREO}k",
                "-ac", "1" if mono else "2", "-ar", "44100"]
    for key, value in p.tags.items():
        if value:
            cmd += ["-metadata", f"{key}={value}"]
    return [*cmd, "-progress", "pipe:1", "-nostats", "-f", "mp3", "-id3v2_version", "3",
            "-write_id3v1", "0", str(target)]


def _sound(path: Path) -> tuple | None:
    """(codec, sample rate, channels) of a file's sound."""
    found = convert.probe(path)
    sounds = [s for s in (found or {}).get("streams") or [] if s.get("codec_type") == "audio"]
    if not sounds:
        return None
    return sounds[0].get("codec_name"), sounds[0].get("sample_rate"), sounds[0].get("channels")


def _alike_mp3s(paths: list[Path]) -> tuple | None:
    """(sample rate, channels) if every file is an MP3 with the same ones
    (so they can be joined as they are), else None."""
    found = {_sound(path) for path in paths}
    if len(found) != 1:
        return None
    codec, rate, channels = next(iter(found)) or (None, None, None)
    return (rate, channels) if codec == "mp3" else None


def _all_mono(paths: list[Path]) -> bool:
    return all((_sound(path) or (None, None, 2))[2] == 1 for path in paths)


def make_file(p: Plan, progress: Callable[[float], None] | None = None) -> Path:
    """Make the book's file (raises RuntimeError with what went wrong).
    It's made under a hidden name, checked, then given its real name; older
    files of the book are deleted."""
    folder = made_folder()
    folder.mkdir(parents=True, exist_ok=True)
    for path in p.paths:
        if not path.is_file():
            raise RuntimeError(f"The file “{path.name}” is missing.")
    diskspace.check(folder, sum(path.stat().st_size for path in p.paths), "the book's file for podcast apps")
    stem = f"{TEMPORARY}{secrets.token_hex(4)}"
    listing, chapters, made = folder / f"{stem}.txt", folder / f"{stem}.meta", folder / f"{stem}.mp3"
    try:
        listing.write_text("ffconcat version 1.0\n" + "".join(
            "file '" + str(path).replace("'", "'\\''") + "'\n" for path in p.paths), encoding="utf-8")
        chapters.write_text(chapters_text([c.title for c in p.chapters],
                                          [c.end - c.start for c in p.chapters]), encoding="utf-8")
        convert.run_command(command(p, listing, chapters, made, _alike_mp3s(p.paths)), p.seconds, progress)
        length = convert.sound_length(convert.probe(made))
        if length is None or abs(length - p.seconds) > max(5.0, p.seconds * 0.01):
            raise RuntimeError("The new file isn't as long as the book: something went wrong.")
        final = folder / p.name
        made.replace(final)
    finally:
        for leftover in (listing, chapters, made):
            leftover.unlink(missing_ok=True)
    for old in made_files(p.book_id):
        if old != final:
            old.unlink(missing_ok=True)
    return final


def tidy(session: Session) -> None:
    """Delete made files no book feed needs (a feed or book deleted), and
    half-made ones a restart stopped."""
    folder = made_folder()
    if not folder.is_dir():
        return
    wanted = books_wanted(session)
    for path in folder.iterdir():
        if path.name.startswith(TEMPORARY):
            path.unlink(missing_ok=True)
            continue
        parts = path.name.split("-")
        if path.suffix != ".mp3" or len(parts) != 3 or not parts[1].isdigit() or int(parts[1]) not in wanted:
            path.unlink(missing_ok=True)     # (an older kind of file, or no feed wants it)


def build_waiting(engine: Engine) -> bool:
    """Make one book's file that's missing or out of date. True if one was
    made (or tried), False if there's nothing to do."""
    with Session(engine) as session:
        todo = None
        for book_id in sorted(books_wanted(session)):
            book = session.get(Book, book_id)
            p = plan(book) if book else None
            if p is None or ((made_folder() / p.name).is_file() and book_id not in REMAKE):
                continue
            if (found := STATUS.get(p.book_id)) and found.fingerprint == p.fingerprint and not found.busy:
                continue        # failed: waits for "Try again"
            todo = p
            break
    if todo is None:
        return False
    state = STATUS[todo.book_id] = Status(todo.fingerprint)

    def progress(fraction: float) -> None:
        state.progress = fraction

    try:
        make_file(todo, progress)
        publish_ready(engine)     # (before the feed's page sees the file done)
        STATUS.pop(todo.book_id, None)
    except Exception as error:   # noqa: BLE001 (any failure is shown on the feed's page)
        log.exception("Couldn't make the file of book %s", todo.book_id)
        state.error, state.busy = str(error) or "Something went wrong.", False
    finally:
        REMAKE.discard(todo.book_id)
    return True


def files_ready(session: Session, feed: Feed) -> bool:
    """Whether every book in the feed has its file made (and up to date):
    at least one, and none still to make (one that failed waits for "Try
    again", so it doesn't hold the others up)."""
    made = False
    for e in episodes(session, feed):
        p = plan(e.book)
        if p is None:
            continue
        if not up_to_date(e.book):
            found = STATUS.get(e.book.id)
            if not (found and found.fingerprint == p.fingerprint and found.error):
                return False
        made |= ready_file(e.book) is not None
    return made


def publish(feed: Feed) -> None:
    """Switch the feed's address on."""
    if not feed.published:
        feed.published_at = utcnow()
    feed.published, feed.publish_when_ready = True, False
    feed.updated_at = utcnow()


def publish_ready(engine: Engine) -> None:
    """Publish the feeds waiting to be published ("Publish when ready")
    whose files are all made now."""
    with Session(engine) as session:
        for feed in session.scalars(select(Feed).where(Feed.publish_when_ready.is_(True))):
            if feed.published:
                feed.publish_when_ready = False
            elif files_ready(session, feed):
                publish(feed)
        session.commit()


# ------------------------------------------------- the Advanced page's view

@dataclass
class FilesSummary:
    """The made files, for audiobooks' Advanced page."""
    books: int                 # books some feed holds
    files: int                 # their files made
    size: int                  # bytes, all made files
    waiting: int               # still to make (or make again)
    failed: int
    making: tuple[str, float] | None   # (book title, progress) being made now


def files_summary(session: Session) -> FilesSummary:
    folder = made_folder()
    made = [p for p in folder.glob("*.mp3") if not p.name.startswith(TEMPORARY)] if folder.is_dir() else []
    wanted = books_wanted(session)
    waiting = failed = 0
    making = None
    for book_id in wanted:
        book = session.get(Book, book_id)
        found = status(book)
        if found and found.busy:
            making = (book.title, found.progress)
        elif found and found.error:
            failed += 1
        elif book_id in REMAKE or (plan(book) is not None and not up_to_date(book)):
            waiting += 1
    return FilesSummary(books=len(wanted), files=len(made), size=sum(p.stat().st_size for p in made),
                        waiting=waiting, failed=failed, making=making)


def making_now(session: Session) -> tuple[str, float] | None:
    """The book whose file is being made right now (title, progress), for
    a page waiting its turn: one file is made at a time."""
    for book_id, found in list(STATUS.items()):
        if found.busy and (book := session.get(Book, book_id)) is not None:
            return book.title, found.progress
    return None


def remake_all(session: Session) -> int:
    """Make every feed's book files again (one at a time, in the
    background). Each old file is sent until its new one is ready."""
    wanted = books_wanted(session)
    for book_id in wanted:
        STATUS.pop(book_id, None)
    REMAKE.update(wanted)
    wake()
    return len(wanted)


def start(get_engine: Callable[[], Engine]) -> None:
    """Start the builder (once; not without ffmpeg)."""
    global _started
    if _started or not convert.available():
        return
    _started = True

    def work() -> None:
        while True:
            _WAKE.wait(timeout=600)
            _WAKE.clear()
            try:
                with Session(get_engine()) as session:
                    tidy(session)
                while build_waiting(get_engine()):
                    pass
            except Exception:   # noqa: BLE001 (keep the builder going)
                log.exception("The book feeds' builder stumbled")

    threading.Thread(target=work, name="book-feeds", daemon=True).start()
    wake()


def picture(book: Book | None) -> str | None:
    return (book.cover_hash or book.art_hash) if book else None


def description(book: Book) -> str:
    if book.description:
        return book.description
    by = f", by {book.author}" if book.author else ""
    return f"{book.title}{by}. From Airwave Archive."


def episode_lines(book: Book) -> list[str]:
    lines = []
    if book.author:
        lines.append(f"By {book.author}")
    if book.narrator:
        lines.append(f"Read by {book.narrator}")
    if book.series:
        lines.append(f"{book.series}{', book ' + book.series_number if book.series_number else ''}")
    if book.year:
        lines.append(f"First published {book.year}")
    if book.description:
        lines.append(book.description)
    p = plan(book)
    if p is not None and len(p.chapters) > 1:
        lines.append("Chapters:\n" + "\n".join(f"{_clock(c.start)} {c.title}" for c in p.chapters))
    return lines


def _clock(seconds: float) -> str:
    """5:43, or 1:02:09."""
    s = int(seconds)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def feed_picture(session: Session, feed: Feed, found: list[Episode]) -> str | None:
    """The podcast's picture: an uploaded one, else its first book's cover."""
    if feed.art_hash:
        return feed.art_hash
    return next((art for e in found if (art := picture(e.book))), None)


def feed_description(session: Session, feed: Feed, found: list[Episode]) -> str:
    if feed.description:
        return feed.description
    if feed.kind == KIND:
        return description(found[0].book) if found else "This book is no longer in the library."
    if feed.kind == SERIES_KIND:
        from app.audiobooks import about     # here, to avoid a circular import
        if (written := about(session, "series", feed.series or "")) is not None:
            return written.text
        authors = list(dict.fromkeys(e.book.author for e in found if e.book.author))
        by = f", by {' and '.join(authors)}" if authors else ""
        return f"The {feed.series} series{by}: one book per episode, in order. From Airwave Archive."
    return "Audiobooks from Airwave Archive: one book per episode."


def rss(session: Session, feed: Feed, base: str) -> bytes:
    """The feed, as RSS (XML), like app/feeds.py's: one episode per book
    (once its file is made), each with its chapters inside."""
    found = episodes(session, feed)
    art = feed_picture(session, feed, found)
    it = f"{{{ITUNES}}}"
    title = feed_title(session, feed)
    about = feed_description(session, feed, found)
    authors = list(dict.fromkeys(e.book.author for e in found if e.book.author))

    root = ET.Element("rss", {"version": "2.0"})
    channel = _add(root, "channel")
    _add(channel, "title", title)
    _add(channel, "link", f"{base}/audiobooks/feeds/{feed.id}")
    _add(channel, "description", about)
    _add(channel, "language", "en-us")
    _add(channel, "generator", "Airwave Archive")
    _add(channel, "lastBuildDate", _when(utcnow()))
    _add(channel, it + "author", feed.author or (authors[0] if len(authors) == 1 else "Airwave Archive"))
    _add(channel, it + "summary", about)
    _add(channel, it + "explicit", "false")
    _add(channel, it + "type", "serial")    # listed and played in order
    _add(channel, it + "block", "Yes")      # never listed in Apple's directory
    if art:
        url = f"{base}/art/{art}.jpg"
        _add(channel, it + "image", href=url)
        image = _add(channel, "image")
        _add(image, "url", url)
        _add(image, "title", title)
        _add(image, "link", f"{base}/audiobooks/feeds/{feed.id}")

    for e in found:
        book, made = e.book, ready_file(e.book)
        if made is None:
            continue        # (not made yet: it appears once it is)
        entry = _add(channel, "item")
        _add(entry, "title", book.title)
        lines = episode_lines(book)
        _add(entry, "description", _html(lines))
        _add(entry, it + "summary", "\n".join(lines))
        # (The address changes with each new file, so apps fetch the new one.)
        _add(entry, "enclosure", url=f"{base}/feeds/{feed.token}/book/{made.stem}.mp3",
             length=str(made.stat().st_size), type="audio/mpeg")
        _add(entry, "guid", f"airwave-book-{book.id}", isPermaLink="false")
        _add(entry, "pubDate", _when(e.added))
        _add(entry, f"{{{PODCAST}}}chapters", url=f"{base}/feeds/{feed.token}/book/{made.stem}.json",
             type="application/json+chapters")
        _add(entry, it + "episode", str(e.number))
        _add(entry, it + "episodeType", "full")
        if (cover := picture(book)) and cover != art:
            _add(entry, it + "image", href=f"{base}/art/{cover}.jpg")
        p = plan(book)
        if p is not None:
            _add(entry, it + "duration", str(round(p.seconds)))
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def feed_file(session: Session, feed: Feed, stem: str) -> Path | None:
    """The made file at this name, if it's one of this feed's books'."""
    parts = stem.split("-")
    if len(parts) != 3 or parts[0] != "book" or not parts[1].isdigit() or "/" in stem:
        return None
    if int(parts[1]) not in {e.book.id for e in episodes(session, feed)}:
        return None
    path = made_folder() / f"{stem}.mp3"
    return path if path.is_file() else None


_CHAPTERS: dict[tuple[str, float], dict] = {}


def chapters_json(path: Path) -> dict:
    """The made file's own chapter marks as Podcasting 2.0's chapters
    list: {"version": "1.2.0", "chapters": [{"startTime": 0, "title": ...}]}."""
    key = (str(path), path.stat().st_mtime)
    if key not in _CHAPTERS:
        found = []
        ffprobe = convert.ffprobe_path()
        if ffprobe:
            done = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_chapters",
                                   str(path)], capture_output=True, timeout=60, check=False)
            try:
                found = json.loads(done.stdout or b"{}").get("chapters") or []
            except ValueError:
                found = []
        _CHAPTERS[key] = {"version": "1.2.0", "chapters": [
            {"startTime": round(float(c.get("start_time") or 0), 3),
             "title": (c.get("tags") or {}).get("title") or f"Chapter {n}"}
            for n, c in enumerate(found, start=1)]}
    return _CHAPTERS[key]
