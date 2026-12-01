"""Podcast feeds of audiobooks: one book, one feed (step 4 in docs/PLAN.md).

A book feed is a Feed with ``kind == "book"`` and the book's id. It's the
first try at books in Apple's Podcasts app, so it's kept simple:

- One podcast episode per file, in chapter order (a LibriVox book has a
  file per chapter). The episode is called after the file's first
  chapter; a file holding several chapters is still one episode.
- Apple's episode numbers are sent (1, 2, 3…): every chapter has one, and
  a "serial" show lists and plays them in that order.
- The book's own details are used as they are now (its title, author,
  reader, description and cover), so editing the book changes the feed.
- Dates: podcast apps need one for every episode. They're the time the
  feed was made, a second apart in chapter order, so the apps keep that
  order too.
- The rest is like the radio feeds (app/feeds.py): a private address,
  a draft until published, the files sent as they are.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Book, BookFile, Feed, utcnow
from app.feeds import APPLE_PLAYS, AUDIO_TYPES, ITUNES, _add, _html, _when, new_token

KIND = "book"


def is_it(feed: Feed | None) -> bool:
    return feed is not None and feed.kind == KIND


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


def all_feeds(session: Session) -> list[Feed]:
    """Every book feed, newest first."""
    return list(session.scalars(select(Feed).where(Feed.kind == KIND).order_by(Feed.created_at.desc())))


@dataclass
class Item:
    """One episode of a book feed: a file of the book."""
    file: BookFile
    number: int
    title: str
    added: datetime     # UTC

    @property
    def suffix(self) -> str:
        return PurePosixPath(self.file.name).suffix.lower()


def items(feed: Feed, book: Book | None) -> list[Item]:
    """The feed's episodes, in chapter order (missing files left out)."""
    if book is None:
        return []
    found: list[Item] = []
    seen: set[int] = set()
    for chapter in book.chapters:
        f = chapter.file
        if f is None or f.id in seen or f.missing:
            continue
        seen.add(f.id)
        found.append(Item(f, len(found) + 1, chapter.title or PurePosixPath(f.name).stem,
                          feed.created_at + timedelta(seconds=len(found))))
    return found


def picture(book: Book | None) -> str | None:
    return (book.cover_hash or book.art_hash) if book else None


def odd_formats(found: list[Item]) -> dict[str, int]:
    """File types Apple's Podcasts app may not play: how many of each."""
    counts: dict[str, int] = {}
    for item in found:
        if item.suffix not in APPLE_PLAYS:
            kind = item.suffix.lstrip(".").upper() or "no extension"
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def description(book: Book) -> str:
    if book.description:
        return book.description
    by = f", by {book.author}" if book.author else ""
    return f"{book.title}{by}. From Airwave Archive."


def item_lines(book: Book, item: Item, total: int) -> list[str]:
    lines = [f"Chapter {item.number} of {total}: {book.title}"]
    if book.author:
        lines.append(f"By {book.author}")
    if book.narrator:
        lines.append(f"Read by {book.narrator}")
    if book.series:
        lines.append(f"{book.series}{', book ' + book.series_number if book.series_number else ''}")
    return lines


def rss(session: Session, feed: Feed, base: str) -> bytes:
    """The book's feed, as RSS (XML), like app/feeds.py's."""
    book = session.get(Book, feed.book_id) if feed.book_id else None
    found = items(feed, book)
    art = picture(book)
    it = f"{{{ITUNES}}}"
    title = book.title if book else feed.title
    about = description(book) if book else "This book is no longer in the library."

    root = ET.Element("rss", {"version": "2.0"})
    channel = _add(root, "channel")
    _add(channel, "title", title)
    _add(channel, "link", f"{base}/audiobooks/feeds/{feed.id}")
    _add(channel, "description", about)
    _add(channel, "language", "en-us")
    _add(channel, "generator", "Airwave Archive")
    _add(channel, "lastBuildDate", _when(utcnow()))
    _add(channel, it + "author", (book.author if book else None) or "Airwave Archive")
    _add(channel, it + "summary", about)
    _add(channel, it + "explicit", "false")
    _add(channel, it + "type", "serial")     # listed and played in chapter order
    _add(channel, it + "block", "Yes")      # never listed in Apple's directory
    if art:
        url = f"{base}/art/{art}.jpg"
        _add(channel, it + "image", href=url)
        image = _add(channel, "image")
        _add(image, "url", url)
        _add(image, "title", title)
        _add(image, "link", f"{base}/audiobooks/feeds/{feed.id}")

    for item in found:
        f = item.file
        entry = _add(channel, "item")
        _add(entry, "title", item.title)
        lines = item_lines(book, item, len(found))
        _add(entry, "description", _html(lines))
        _add(entry, it + "summary", "\n".join(lines))
        _add(entry, "enclosure", url=f"{base}/feeds/{feed.token}/audio/{f.id}{item.suffix}",
             length=str(f.size_bytes or 0),
             type=AUDIO_TYPES.get(item.suffix, "application/octet-stream"))
        _add(entry, "guid", f"airwave-book-file-{f.id}", isPermaLink="false")
        _add(entry, "pubDate", _when(item.added))
        _add(entry, it + "episode", str(item.number))
        _add(entry, it + "episodeType", "full")
        if f.duration_seconds:
            _add(entry, it + "duration", str(round(f.duration_seconds)))
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def in_feed(session: Session, feed: Feed, file_id: int) -> BookFile | None:
    """The book file, if it belongs to this feed's book."""
    f = session.get(BookFile, file_id)
    if f is None or feed.book_id is None or f.book_id != feed.book_id or f.missing:
        return None
    return f
