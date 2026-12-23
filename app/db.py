"""The database: where Airwave Archive remembers what it found.

The database is a single SQLite file (``airwave.db``) in the data folder.
It holds information *about* the recordings, never the audio itself, so it
stays small even for very large libraries.

Tables:

- ``episodes``: one row per broadcast, with its radio details (series,
  title, air date, cast...). Like an index card for each broadcast.
- ``audio_files``: one row per audio file in the library. Each file belongs
  to an episode. One episode can have several files ("parts"), such as
  a long show saved as Hour 1, Hour 2, Hour 3.
- ``folder_art``: picture files found in library folders (cover.jpg...).
- ``series_art``: pictures the owner uploaded for a series.
- ``inbox_items``: uploaded files waiting in the inbox, with their details.
- ``feeds``: podcast feeds (RSS) the owner made, for podcast apps.
- ``feed_items``: the episodes in each hand-picked feed.
- ``scan_runs``: one row per scan, recording what changed.
- ``books``, ``book_files``, ``book_chapters``: audiobooks (in their own
  folder, separate from the radio library; see app/audiobooks.py).
- ``book_listening``: where you are in each audiobook, and which you've
  finished (the listener's own, like ``listening``).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Engine, ForeignKey, Index, UniqueConstraint, create_engine, event, or_
from sqlalchemy.orm import (
    DeclarativeBase, Mapped, joinedload, mapped_column, relationship, selectinload,
)

log = logging.getLogger(__name__)

DB_FILENAME = "airwave.db"

# Bumped whenever the table layout changes, so the app can tell an older
# database apart and update it (see ``_migrate``).
#   1: Phase 2, audio files and scans
#   2: Phase 4a, episodes, and files can be marked missing
#   3: Phase 4b, episode details filled in from tags (no layout change)
#   4: Phase 4e, files can be parts of one episode (part_number)
#   5: Phase 4e, a group's notes gather all parts' descriptions (no layout change)
#   6: Phase 5b, pictures (art_hash on files, folder_art table)
#   7: Phase 5c, uploaded series pictures (series_art table)
#   8: Phase 6b, search index (episode_search, a full-text search table)
#   9: Phase 7a, the upload inbox (inbox_items table)
#  10: Phase 8, where you stopped listening, and what's played (listening table)
#  11: Phase 11, a permanent ID for each episode (episodes.uid), for exports
#  12: Phase 11b, inbox files from an export zip keep its details (inbox_items.extra_json)
#  13: an episode can be taken off "Continue listening" (listening.dismissed)
#  14: Phase 12a, podcast feeds (feeds table)
#  15: Phase 12b, hand-picked feeds (feed_items table)
#  16: Phase 12c, a feed's author, own picture and order (feeds.author, art_hash, newest_first)
#  17: suggested groups the owner dismissed (group_dismissals table)
#  18: suggested groups the owner has seen, for the Library's notice (group_seen table)
#  19: Phase 13a, what converting an inbox file will do (inbox_items.convert_json)
#  20: Phase 13b, converting inbox files (inbox_items.convert_status, _progress, _error)
#  21: Phase 13d, converting library files (audio_files.convert_json, library_conversions table)
#  22: Phase 10b, renaming and organizing files (rename_batches, renamed tables)
#  23: genres for each series (series_genres table)
#  30: skipping a rolling feed's first episodes (feeds.roll_skip, feed_skips table)
#  31: audiobooks (books, book_files, book_chapters tables; inbox_items.tags_json)
#  32: where you are in each audiobook (book_listening table)
#  33: a cover uploaded for an audiobook (books.cover_hash)
#  34: "No, it's radio" for inbox files guessed to be a book (inbox_items.kind)
#  35: pictures uploaded for audiobook authors (author_pictures table)
#  36: an inbox for each kind (inbox_items.kind: which one; files in inbox/<kind>)
#  37: feeds of audiobooks (feeds.book_id)
#  38: feeds of a book series, and of chosen books (feed_books table)
#  39: the year a book was first published (books.year)
#  40: a few lines about each audiobook author (author_about table)
#  41: a description of each audiobook series (book_series_about table)
#  42: genres for audiobooks (book_genres table)
#  43: chapters marked inside a book's file, an M4B's (book_chapters.own_title)
#  44: an audiobook feed published by itself once its files are made (feeds.publish_when_ready)
#  45: podcasts: shows subscribed to and their episodes (podcast_shows, podcast_episodes tables)
#  46: downloading podcasts (podcast_shows.keep, .folder; podcast_episodes.download_*, file_*,
#      original_name; podcast_listening table)
#  47: podcasts keeping up by themselves (podcast_shows.check_failures, failing_since, moved_from,
#      moved_at; podcast_episodes.download_attempts, retry_at)
#  48: the podcast download queue's order (podcast_episodes.queued_at, front)
#  49: podcasts' Continue listening and New episodes (podcast_listening.dismissed)
#  50: private feeds of podcasts (feeds.podcast_show_id)
#  51: rolling podcast feeds (podcast_feed_releases, podcast_feed_skips)
SCHEMA_VERSION = 51

# Where a value came from. Manual edits always win over automatic ones.
MANUAL = "manual"
TAGS = "tags"   # read from the file's own tags
STANDIN = "standin"   # a title the app made up because none is known (app/episodes.py)


class Base(DeclarativeBase):
    pass


class Episode(Base):
    """One broadcast and its radio details. Every detail is optional."""

    __tablename__ = "episodes"

    id: Mapped[int] = mapped_column(primary_key=True)
    series: Mapped[str | None]
    episode_number: Mapped[str | None]   # text, since some are like "A-12"
    title: Mapped[str | None]
    network: Mapped[str | None]          # station or network, e.g. "CBS"
    host: Mapped[str | None]
    cast: Mapped[str | None]
    notes: Mapped[str | None]

    # The original air date, stored in parts so a partly known date is never
    # filled in with made-up parts. A day needs a month; a month needs a year.
    air_year: Mapped[int | None]
    air_month: Mapped[int | None]
    air_day: Mapped[int | None]
    air_time: Mapped[str | None]       # "20:00" (24-hour clock); needs a full date
    air_timezone: Mapped[str | None]   # e.g. "America/New_York"; None = not known

    # Where each detail came from, as JSON: {"cast": "manual", ...}.
    sources_json: Mapped[str | None]

    # A permanent ID that stays the same on any Airwave server (given the
    # first time the episode is exported; kept when it's imported), so a
    # server can tell it already has an episode.
    uid: Mapped[str | None]   # (unique: see ix_episodes_uid in _migrate)

    created_at: Mapped[datetime]   # UTC
    updated_at: Mapped[datetime]   # UTC

    files: Mapped[list[AudioFile]] = relationship(back_populates="episode")
    # Where listening stopped, and whether it's been played (None: never started).
    listening: Mapped[Listening | None] = relationship(
        lazy="selectin", cascade="all, delete-orphan", passive_deletes=True)

    __table_args__ = (
        Index("ix_episodes_series", "series"),
        Index("ix_episodes_air_date", "air_year", "air_month", "air_day"),
    )

    @property
    def sources(self) -> dict[str, str]:
        return json.loads(self.sources_json) if self.sources_json else {}

    @sources.setter
    def sources(self, value: dict[str, str]) -> None:
        self.sources_json = json.dumps(value, sort_keys=True) if value else None

    @property
    def has_manual_edits(self) -> bool:
        return MANUAL in self.sources.values()

    @property
    def parts(self) -> list[AudioFile]:
        """This episode's files in playing order (just one for most)."""
        return sorted(self.files, key=lambda f: (f.part_number or 0, natural_key(f.name)))

    @property
    def length(self) -> float | None:
        """Total length of all parts, in seconds; None if any is unknown."""
        lengths = [f.duration_seconds for f in self.files]
        return None if None in lengths or not lengths else sum(lengths)


def natural_key(name: str) -> list:
    """Sort file names the way people expect: 'Hour 2' before 'Hour 10'."""
    return [int(piece) if piece.isdigit() else piece.lower()
            for piece in re.split(r"(\d+)", name)]


class AudioFile(Base):
    """One audio file in the library, as last seen by a scan."""

    __tablename__ = "audio_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Where the file is. ``folder`` is relative to the library root, with
    # "/" between folder names ("" means the top level).
    folder: Mapped[str]
    name: Mapped[str]

    # Size and last-modified time let a re-scan tell whether the file changed
    # without opening it.
    size_bytes: Mapped[int]
    mtime_ns: Mapped[int]

    duration_seconds: Mapped[float | None]   # None if the length couldn't be read
    bitrate: Mapped[int | None]              # bits per second, e.g. 64000

    # Common tags, read from the file's own labels (ID3 and similar).
    tag_title: Mapped[str | None]
    tag_artist: Mapped[str | None]
    tag_album: Mapped[str | None]
    tag_date: Mapped[str | None]
    tag_genre: Mapped[str | None]
    tag_track: Mapped[str | None]
    tag_comment: Mapped[str | None]
    # Every readable text tag, as a JSON list of [name, value] pairs.
    tags_json: Mapped[str | None]

    first_seen: Mapped[datetime]   # UTC
    last_read: Mapped[datetime]    # UTC: when the file's contents were last read

    # The episode this file belongs to.
    episode_id: Mapped[int | None] = mapped_column(ForeignKey("episodes.id"), index=True)
    episode: Mapped[Episode | None] = relationship(back_populates="files", lazy="joined")
    # For an episode made of several files: 1, 2, 3... in playing order.
    # None for a file that is a whole episode by itself.
    part_number: Mapped[int | None]

    # The picture stored inside the file, if any: the fingerprint of the
    # app's copy in the data folder (see app/artwork.py).
    art_hash: Mapped[str | None]

    # For a file in a format that doesn't play well (video, RealAudio,
    # WMA, Ogg, Opus): what converting it would do (app/convert.py Plan).
    convert_json: Mapped[str | None]

    # True if the file wasn't found by the last scan but is kept because its
    # episode has edits.
    missing: Mapped[bool] = mapped_column(default=False)
    missing_since: Mapped[datetime | None]   # UTC

    # Each path appears once. This also creates an index (fast lookup by path).
    __table_args__ = (UniqueConstraint("folder", "name", name="uq_audio_files_path"),)


class FolderArt(Base):
    """A picture file in a library folder (cover.jpg, folder.png...), as
    last seen by a scan. Only the best one in each folder is kept."""

    __tablename__ = "folder_art"

    folder: Mapped[str] = mapped_column(primary_key=True)   # "" = the top level
    name: Mapped[str]
    size_bytes: Mapped[int]
    mtime_ns: Mapped[int]
    art_hash: Mapped[str | None]   # None if it couldn't be read as a picture


class SeriesArt(Base):
    """A picture the owner uploaded for a series. It's kept (in the data
    folder) under the series name; renaming every episode of the series
    moves it to the new name."""

    __tablename__ = "series_art"

    series: Mapped[str] = mapped_column(primary_key=True)
    art_hash: Mapped[str]
    uploaded_at: Mapped[datetime]   # UTC


class SeriesGenre(Base):
    """One genre the owner gave a series ("Western", "Comedy"). A series
    can have several, or none. Kept under the series name, like its
    uploaded picture; renaming the series moves its genres too."""

    __tablename__ = "series_genres"

    series: Mapped[str] = mapped_column(primary_key=True)
    genre: Mapped[str] = mapped_column(primary_key=True, index=True)


class SeriesAbout(Base):
    """A few sentences about a series ("About this series"), written by
    the owner. Kept under the series name, like its genres; renaming the
    series moves it too. (Version 24; the source, version 25.)"""

    __tablename__ = "series_about"

    series: Mapped[str] = mapped_column(primary_key=True)
    text: Mapped[str]
    source: Mapped[str | None]     # where the text came from: a web address
    updated_at: Mapped[datetime]   # UTC


class Listening(Base):
    """Where the owner stopped listening to an episode, and whether it's
    been played to the end. Removed along with its episode."""

    __tablename__ = "listening"

    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), primary_key=True)
    # The part playing when listening stopped, and how far into it (seconds).
    file_id: Mapped[int | None]
    position: Mapped[float] = mapped_column(default=0.0)
    played: Mapped[bool] = mapped_column(default=False)
    played_at: Mapped[datetime | None]   # UTC
    updated_at: Mapped[datetime] = mapped_column(index=True)   # UTC
    # Taken off the home page's "Continue listening" row (the place is
    # kept). Listening again puts it back.
    dismissed: Mapped[bool] = mapped_column(default=False)


class InboxItem(Base):
    """A file waiting in the inbox (uploaded, or copied there), with the
    details worked out for it and any fixes the owner made. It goes into
    the library only when the owner approves it."""

    __tablename__ = "inbox_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)   # the file's name in the inbox
    size_bytes: Mapped[int]
    duration_seconds: Mapped[float | None]
    added_at: Mapped[datetime]   # UTC
    series: Mapped[str | None]
    episode_number: Mapped[str | None]
    title: Mapped[str | None]
    air_year: Mapped[int | None]
    air_month: Mapped[int | None]
    air_day: Mapped[int | None]
    # More details that came with the file (from an export zip or Airwave
    # tags): ID, part, air time, station, cast, notes... as JSON. Saved on
    # its episode when it's added.
    extra_json: Mapped[str | None]
    # For a file that needs converting (video, RealAudio, WMA, Ogg, Opus):
    # what's inside it and what converting will do (app/convert.py Plan).
    convert_json: Mapped[str | None]
    # Where it is in the queue: "waiting", "converting", "failed",
    # "cancelled" (None: not queued). See app/converting.py.
    convert_status: Mapped[str | None]
    convert_progress: Mapped[float | None]   # 0 to 1, while converting
    convert_error: Mapped[str | None]
    # The file's own main tags (title, artist, album, track...), as JSON:
    # files of one audiobook share an album (app/audiobooks.py).
    tags_json: Mapped[str | None]
    # Which kind's inbox it's in: "radio" or "audiobooks" (its file is in
    # that folder inside the inbox folder). Before version 36 there was
    # one inbox, and "radio" here meant "the owner said it's radio".
    kind: Mapped[str | None]

    @property
    def tags(self) -> dict:
        return json.loads(self.tags_json) if self.tags_json else {}

    @property
    def extra(self) -> dict:
        return json.loads(self.extra_json) if self.extra_json else {}

    @extra.setter
    def extra(self, value: dict) -> None:
        self.extra_json = json.dumps(value, sort_keys=True) if value else None


class Book(Base):
    """An audiobook: one folder in the audiobooks folder, holding its audio
    files. Its details come from the folder's place (Author/Title, or
    Author/Series/N - Title) or were typed when it was filed."""

    __tablename__ = "books"

    id: Mapped[int] = mapped_column(primary_key=True)
    folder: Mapped[str] = mapped_column(unique=True)   # relative to the audiobooks folder
    title: Mapped[str]
    author: Mapped[str | None]
    narrator: Mapped[str | None]
    series: Mapped[str | None]
    series_number: Mapped[str | None]   # text: "2", "2.5"
    year: Mapped[int | None]            # first published (not the recording's)
    description: Mapped[str | None]
    art_hash: Mapped[str | None]        # its cover (from the folder or the files)
    cover_hash: Mapped[str | None]      # a cover the owner uploaded (used instead)
    created_at: Mapped[datetime]   # UTC
    updated_at: Mapped[datetime]   # UTC

    files: Mapped[list[BookFile]] = relationship(
        back_populates="book", cascade="all, delete-orphan", order_by="BookFile.name")
    chapters: Mapped[list[BookChapter]] = relationship(
        back_populates="book", cascade="all, delete-orphan", order_by="BookChapter.position")
    listening: Mapped[BookListening | None] = relationship(
        cascade="all, delete-orphan", uselist=False, lazy="joined")
    genre_rows: Mapped[list[BookGenre]] = relationship(
        cascade="all, delete-orphan", lazy="selectin")

    @property
    def genres(self) -> list[str]:
        """Its genres, A–Z (ignoring capitals)."""
        return sorted((g.genre for g in self.genre_rows), key=str.casefold)

    @property
    def cover(self) -> str | None:
        """The picture to show: one the owner uploaded, else the book's own."""
        return self.cover_hash or self.art_hash


class AuthorPicture(Base):
    """A picture the owner uploaded for an audiobook author (kept in the
    data folder), under the author's name in lower case: a name matches
    whatever its capitals."""

    __tablename__ = "author_pictures"

    name: Mapped[str] = mapped_column(primary_key=True)   # casefolded
    art_hash: Mapped[str]
    uploaded_at: Mapped[datetime]   # UTC


class AuthorAbout(Base):
    """A short biography of an audiobook author, written (or pasted) by
    the owner, and where it came from. Under the author's name in lower
    case, like their picture. (Version 40.)"""

    __tablename__ = "author_about"

    name: Mapped[str] = mapped_column(primary_key=True)   # casefolded
    text: Mapped[str]
    source: Mapped[str | None]     # a web address
    updated_at: Mapped[datetime]   # UTC


class BookGenre(Base):
    """One genre the owner gave an audiobook ("Science Fiction"). A book
    can have several, or none. Audiobooks' genres are their own list,
    apart from radio's (SeriesGenre). (Version 42.)"""

    __tablename__ = "book_genres"

    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    genre: Mapped[str] = mapped_column(primary_key=True, index=True)


class BookSeriesAbout(Base):
    """A description of an audiobook series, written (or pasted) by the
    owner, and where it came from. Under the series' name in lower case.
    (Version 41.) Radio series have their own (SeriesAbout)."""

    __tablename__ = "book_series_about"

    name: Mapped[str] = mapped_column(primary_key=True)   # casefolded
    text: Mapped[str]
    source: Mapped[str | None]     # a web address
    updated_at: Mapped[datetime]   # UTC


class BookFile(Base):
    """One audio file of an audiobook (in the book's folder)."""

    __tablename__ = "book_files"
    __table_args__ = (UniqueConstraint("book_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]
    size_bytes: Mapped[int]
    mtime_ns: Mapped[int]
    duration_seconds: Mapped[float | None]
    bitrate: Mapped[int | None]
    tag_title: Mapped[str | None]
    tag_artist: Mapped[str | None]
    tag_album: Mapped[str | None]
    tag_track: Mapped[str | None]
    art_hash: Mapped[str | None]
    missing: Mapped[bool] = mapped_column(default=False)

    book: Mapped[Book] = relationship(back_populates="files")


class BookChapter(Base):
    """A chapter: a whole file (LibriVox: one file per chapter), or a
    stretch of one (an M4B file with chapters marked inside)."""

    __tablename__ = "book_chapters"

    id: Mapped[int] = mapped_column(primary_key=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]                # 1, 2, 3... in listening order
    title: Mapped[str]
    file_id: Mapped[int] = mapped_column(ForeignKey("book_files.id", ondelete="CASCADE"), index=True)
    start_seconds: Mapped[float] = mapped_column(default=0.0)
    end_seconds: Mapped[float | None]    # None: to the end of the file
    own_title: Mapped[str | None]        # a marked chapter's title in the file (an empty title goes back to it)

    book: Mapped[Book] = relationship(back_populates="chapters")
    file: Mapped[BookFile] = relationship(lazy="joined")

    @property
    def marked(self) -> bool:
        """A stretch of its file (one of the chapters marked inside it)."""
        return self.own_title is not None

    @property
    def seconds(self) -> float:
        """How long the chapter is."""
        end = self.end_seconds if self.end_seconds is not None else (self.file.duration_seconds or 0)
        return max(0.0, end - (self.start_seconds or 0))


class BookListening(Base):
    """Where you are in a book (a file and a time in it), and whether
    you've finished it. Kept apart from the book's own details, as
    ``listening`` is for radio (so each listener could have their own)."""

    __tablename__ = "book_listening"

    book_id: Mapped[int] = mapped_column(ForeignKey("books.id", ondelete="CASCADE"), primary_key=True)
    file_id: Mapped[int | None] = mapped_column(ForeignKey("book_files.id", ondelete="SET NULL"))
    position: Mapped[float] = mapped_column(default=0.0)
    finished: Mapped[bool] = mapped_column(default=False)
    finished_at: Mapped[datetime | None]   # UTC
    updated_at: Mapped[datetime] = mapped_column(index=True)   # UTC
    # Taken off "Continue listening" (the place is kept).
    dismissed: Mapped[bool] = mapped_column(default=False)


class PodcastShow(Base):
    """A podcast the owner subscribed to, by its feed's address, with what
    its feed said when last checked (app/podcasts.py). (Version 45.)"""

    __tablename__ = "podcast_shows"

    id: Mapped[int] = mapped_column(primary_key=True)
    feed_url: Mapped[str] = mapped_column(unique=True)
    title: Mapped[str]
    author: Mapped[str | None]
    description: Mapped[str | None]      # plain text
    link: Mapped[str | None]             # the show's web site
    image_url: Mapped[str | None]        # its picture's address
    art_hash: Mapped[str | None]         # the app's copy of that picture
    new_feed_url: Mapped[str | None]     # where the feed says it has moved to
    added_at: Mapped[datetime]           # UTC
    checked_at: Mapped[datetime | None]  # UTC: when its feed was last fetched
    check_error: Mapped[str | None]      # why the last check failed, if it did
    # What to download (version 46): None until the owner chooses, "all"
    # (everything, back episodes too) or "new" (only episodes that come out
    # from now on). New episodes are downloaded either way.
    keep: Mapped[str | None]
    folder: Mapped[str | None]           # its folder in the podcasts folder, once it has one
    # Keeping up by itself (version 47): checks that failed in a row, and
    # since when; and the feed's old address, if it moved.
    check_failures: Mapped[int] = mapped_column(default=0)
    failing_since: Mapped[datetime | None]   # UTC
    moved_from: Mapped[str | None]
    moved_at: Mapped[datetime | None]        # UTC

    episodes: Mapped[list[PodcastEpisode]] = relationship(
        back_populates="show", cascade="all, delete-orphan", passive_deletes=True)


class PodcastEpisode(Base):
    """One episode of a podcast, as its feed listed it. Kept when it drops
    out of the feed (``in_feed`` is then False). (Version 45.)"""

    __tablename__ = "podcast_episodes"
    __table_args__ = (UniqueConstraint("show_id", "guid"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    show_id: Mapped[int] = mapped_column(ForeignKey("podcast_shows.id", ondelete="CASCADE"), index=True)
    guid: Mapped[str]                    # its id in the feed
    title: Mapped[str]
    published_at: Mapped[datetime | None]   # UTC, as the feed says (never guessed)
    description: Mapped[str | None]      # plain text
    audio_url: Mapped[str | None]
    audio_type: Mapped[str | None]
    audio_bytes: Mapped[int | None]      # as the feed says (often wrong)
    duration_seconds: Mapped[float | None]
    season: Mapped[int | None]
    episode_number: Mapped[int | None]
    episode_type: Mapped[str | None]     # "full", "trailer" or "bonus"
    link: Mapped[str | None]
    in_feed: Mapped[bool] = mapped_column(default=True)
    first_seen_at: Mapped[datetime]      # UTC
    # Downloading (version 46): None (not asked for), "waiting",
    # "downloading", "done" or "failed" (with the reason).
    download_status: Mapped[str | None] = mapped_column(index=True)
    download_error: Mapped[str | None]
    download_progress: Mapped[float | None]   # 0–1 while downloading, if the size is known
    file_path: Mapped[str | None]        # relative to the podcasts folder
    file_bytes: Mapped[int | None]
    original_name: Mapped[str | None]    # the file's name on the show's server
    downloaded_at: Mapped[datetime | None]   # UTC
    # Failed downloads are tried again by themselves (version 47).
    download_attempts: Mapped[int] = mapped_column(default=0)
    retry_at: Mapped[datetime | None]        # UTC: when it'll be tried again
    # The queue's order (version 48): episodes asked for one by one, and new
    # ones found by a check, go to the front; whole back catalogues follow,
    # one show at a time in the order chosen, newest first.
    queued_at: Mapped[datetime | None]       # UTC
    front: Mapped[bool] = mapped_column(default=False)

    show: Mapped[PodcastShow] = relationship(back_populates="episodes")
    listening: Mapped[PodcastListening | None] = relationship(
        cascade="all, delete-orphan", uselist=False, lazy="joined", passive_deletes=True)


class PodcastListening(Base):
    """Where you are in a podcast episode, and whether you've finished it
    (kept apart from the episode, as radio's and books' are). (Version 46.)"""

    __tablename__ = "podcast_listening"

    episode_id: Mapped[int] = mapped_column(
        ForeignKey("podcast_episodes.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[float] = mapped_column(default=0.0)
    finished: Mapped[bool] = mapped_column(default=False)
    updated_at: Mapped[datetime] = mapped_column(index=True)   # UTC
    # Taken off the Podcasts home page's rows with × (version 49); playing
    # it again puts it back.
    dismissed: Mapped[bool] = mapped_column(default=False)


class Feed(Base):
    """A podcast feed (RSS) for podcast apps: a series' episodes, or
    hand-picked ones, at a private address. Feeds start as drafts; the address only works once
    the feed is published. Deleting a feed never touches the recordings."""

    __tablename__ = "feeds"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The secret part of the feed's address (long and unguessable, since
    # podcast apps can't log in).
    token: Mapped[str] = mapped_column(unique=True)
    title: Mapped[str]                   # the podcast's name in the app
    description: Mapped[str | None]
    author: Mapped[str | None]           # None: "Airwave Archive"
    # A picture uploaded for this feed (kept with the series pictures);
    # None: its series' picture.
    art_hash: Mapped[str | None]
    # Podcast apps list it newest first (an "episodic" show) instead of
    # oldest first (a "serial" one, the default).
    newest_first: Mapped[bool] = mapped_column(default=False)
    series: Mapped[str | None]           # a series feed: every episode of it
    #                                      (None: hand-picked, see FeedItem)
    published: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime]   # UTC; episodes already there count as added then
    updated_at: Mapped[datetime]   # UTC
    published_at: Mapped[datetime | None]   # UTC
    # An audiobook feed waiting for its files: published by itself once
    # they're made ("Publish when ready", app/bookfeeds.py).
    publish_when_ready: Mapped[bool] = mapped_column(default=False)
    # Rolling feeds (app/rolling.py): episodes come out on a schedule
    # instead of all at once. Each release is written down (FeedRelease).
    rolling: Mapped[bool] = mapped_column(default=False)
    roll_every: Mapped[str | None]       # "demand", "day", "weekdays", "weekend", "week" or "days"
    roll_time: Mapped[str | None]        # "06:00", in roll_zone
    roll_zone: Mapped[str | None]        # like "America/New_York"
    roll_start: Mapped[int | None]       # how many come out when it's published
    # How many of the first episodes it skips (as typed; FeedSkip says which).
    roll_skip: Mapped[int | None]
    roll_days: Mapped[int | None]        # "every N days"
    roll_weekday: Mapped[int | None]     # "weekly": 0 Monday ... 6 Sunday
    roll_paused: Mapped[bool] = mapped_column(default=False)
    # UTC: releases due up to this moment are out (None: not started yet).
    roll_checked_at: Mapped[datetime | None]
    # UTC: when it was first published ("every N days" counts from that day).
    roll_since: Mapped[datetime | None]
    # A feed the app makes itself: "on_this_day" (app/onthisday.py: the
    # anniversaries of the ticked series, FeedSeries), or an audiobook feed
    # (app/bookfeeds.py): "book" (one book, book_id), "book_series" (every
    # book of the series named in `series`) or "book_picks" (the books
    # chosen for it, FeedBook), or a podcast's: "podcast_show". None: an
    # ordinary radio one.
    kind: Mapped[str | None]
    # A book feed's book (None if the book has gone).
    book_id: Mapped[int | None] = mapped_column(ForeignKey("books.id", ondelete="SET NULL"))
    # A podcast's feed ("podcast_show", app/podcastfeeds.py): its show
    # (version 50; the feed goes when the show is unsubscribed).
    podcast_show_id: Mapped[int | None] = mapped_column(ForeignKey("podcast_shows.id", ondelete="SET NULL"))

    picks: Mapped[list[FeedItem]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True)


class FeedItem(Base):
    """An episode in a hand-picked feed. Removed along with its feed or its
    episode (so episodes deleted from the library drop out of feeds)."""

    __tablename__ = "feed_items"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), primary_key=True, index=True)
    added_at: Mapped[datetime]   # UTC: its date in podcast apps (never an air date)


class FeedBook(Base):
    """A book chosen for a feed of chosen books (app/bookfeeds.py). Removed
    along with its feed or its book."""

    __tablename__ = "feed_books"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    book_id: Mapped[int] = mapped_column(
        ForeignKey("books.id", ondelete="CASCADE"), primary_key=True, index=True)
    added_at: Mapped[datetime]   # UTC: its date in podcast apps


class FeedRelease(Base):
    """An episode that has come out in a rolling feed, and when. Written
    once and never changed, so what podcast apps have stays put. Removed
    along with its feed or its episode."""

    __tablename__ = "feed_releases"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), primary_key=True, index=True)
    released_at: Mapped[datetime]   # UTC: its date in podcast apps


class FeedSkip(Base):
    """An episode a rolling feed skips: one of the first few, already heard
    somewhere else. It never comes out in this feed. Removed along with its
    feed or its episode."""

    __tablename__ = "feed_skips"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("episodes.id", ondelete="CASCADE"), primary_key=True, index=True)


class PodcastFeedRelease(Base):
    """A podcast episode that has come out in a rolling podcast feed, and
    when (as FeedRelease, for radio's episodes). (Version 51.)"""

    __tablename__ = "podcast_feed_releases"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("podcast_episodes.id", ondelete="CASCADE"), primary_key=True, index=True)
    released_at: Mapped[datetime]   # UTC: its date in podcast apps


class PodcastFeedSkip(Base):
    """A podcast episode a rolling podcast feed skips (as FeedSkip).
    (Version 51.)"""

    __tablename__ = "podcast_feed_skips"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    episode_id: Mapped[int] = mapped_column(
        ForeignKey("podcast_episodes.id", ondelete="CASCADE"), primary_key=True, index=True)


class FeedSeries(Base):
    """A series ticked for the "On this day" feed, and since when (its
    anniversaries come out from that day on). Unticking removes it."""

    __tablename__ = "feed_series"

    feed_id: Mapped[int] = mapped_column(
        ForeignKey("feeds.id", ondelete="CASCADE"), primary_key=True)
    series: Mapped[str] = mapped_column(primary_key=True)
    added_at: Mapped[datetime]   # UTC


class Setting(Base):
    """One of the owner's settings (the Settings page), by name: "time_zone"."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str | None]


# Load a file's episode and all that episode's parts along with it.
WITH_PARTS = joinedload(AudioFile.episode).selectinload(Episode.files)
# Files shown in lists: whole episodes, and the first part of grouped ones.
FIRST_PARTS = or_(AudioFile.part_number.is_(None), AudioFile.part_number == 1)


class LibraryConversion(Base):
    """A library file the owner asked to convert (Phase 13d): its place in
    the queue. Removed once it's converted (or with its file)."""

    __tablename__ = "library_conversions"

    file_id: Mapped[int] = mapped_column(
        ForeignKey("audio_files.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str]                    # "waiting", "converting", "failed", "cancelled"
    progress: Mapped[float | None]         # 0 to 1, while converting
    error: Mapped[str | None]
    queued_at: Mapped[datetime]            # UTC


class RenameBatch(Base):
    """One go of renaming and organizing files (Phase 10b), kept so it can
    be put back."""

    __tablename__ = "rename_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str]                      # what was renamed, e.g. "Gunsmoke"
    made_at: Mapped[datetime]               # UTC
    undone_at: Mapped[datetime | None]      # UTC: when it was put back

    moves: Mapped[list[Renamed]] = relationship(
        back_populates="batch", order_by="Renamed.id", cascade="all, delete-orphan",
        passive_deletes=True)


class Renamed(Base):
    """One file a rename batch moved: its old and new place. A recording
    (``file_id``), or a folder picture that moved along with them (no
    ``file_id``). ``done`` is set once the file has really moved, so a
    restart halfway can be tidied up (see ``app/renaming.py``)."""

    __tablename__ = "renamed"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(
        ForeignKey("rename_batches.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("audio_files.id", ondelete="SET NULL"))
    old_folder: Mapped[str]
    old_name: Mapped[str]
    new_folder: Mapped[str]
    new_name: Mapped[str]
    done: Mapped[bool] = mapped_column(default=False)
    undone: Mapped[bool] = mapped_column(default=False)

    batch: Mapped[RenameBatch] = relationship(back_populates="moves")


class GroupDismissal(Base):
    """A suggested group (files that looked like parts of one broadcast)
    that the owner dismissed, so it isn't suggested again. Kept by a
    fingerprint of the folder and file names (see ``app/grouping.py``)."""

    __tablename__ = "group_dismissals"

    signature: Mapped[str] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(default="")   # what it was called, for reference
    dismissed_at: Mapped[datetime]   # UTC


class GroupSeen(Base):
    """A suggested group the owner has seen on the Suggested groups page,
    so the Library page only mentions new ones."""

    __tablename__ = "group_seen"

    signature: Mapped[str] = mapped_column(primary_key=True)
    seen_at: Mapped[datetime]   # UTC


class ScanRun(Base):
    """A record of one scan: when it ran and what it found."""

    __tablename__ = "scan_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime]   # UTC
    seconds: Mapped[float]
    added: Mapped[int] = mapped_column(default=0)
    changed: Mapped[int] = mapped_column(default=0)
    removed: Mapped[int] = mapped_column(default=0)
    unchanged: Mapped[int] = mapped_column(default=0)
    # True if the library folder couldn't be found. Nothing is removed then.
    library_missing: Mapped[bool] = mapped_column(default=False)


def utcnow() -> datetime:
    """The current time in UTC, without time-zone info (how SQLite stores it)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _columns(conn, table: str) -> set[str]:
    return {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}


def _migrate(conn) -> None:
    """Bring an older database up to the current layout. Each step checks
    first, so it's safe to run more than once."""
    columns = _columns(conn, "audio_files")
    # Version 2: files belong to episodes, and can be marked missing.
    if "episode_id" not in columns:
        conn.exec_driver_sql(
            "ALTER TABLE audio_files ADD COLUMN episode_id INTEGER REFERENCES episodes(id)")
    if "missing" not in columns:
        conn.exec_driver_sql(
            "ALTER TABLE audio_files ADD COLUMN missing BOOLEAN NOT NULL DEFAULT 0")
    if "missing_since" not in columns:
        conn.exec_driver_sql("ALTER TABLE audio_files ADD COLUMN missing_since DATETIME")
    conn.exec_driver_sql(
        "CREATE INDEX IF NOT EXISTS ix_audio_files_episode_id ON audio_files (episode_id)")
    # (Files without an episode get one at the end of the next scan.)
    # Version 4: files can be parts of one episode.
    if "part_number" not in columns:
        conn.exec_driver_sql("ALTER TABLE audio_files ADD COLUMN part_number INTEGER")
    # Version 6: pictures.
    if "art_hash" not in columns:
        conn.exec_driver_sql("ALTER TABLE audio_files ADD COLUMN art_hash VARCHAR")
        # Files were read before pictures were looked for: the next scan
        # reads every file again, once.
        conn.exec_driver_sql("UPDATE audio_files SET mtime_ns = 0")
    # Version 11: a permanent ID for each episode.
    if "uid" not in _columns(conn, "episodes"):
        conn.exec_driver_sql("ALTER TABLE episodes ADD COLUMN uid VARCHAR")
    conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_episodes_uid ON episodes (uid)")
    # Version 12: inbox files can bring more details with them.
    if "extra_json" not in _columns(conn, "inbox_items"):
        conn.exec_driver_sql("ALTER TABLE inbox_items ADD COLUMN extra_json VARCHAR")
    # Version 13: episodes can be taken off "Continue listening".
    if "dismissed" not in _columns(conn, "listening"):
        conn.exec_driver_sql(
            "ALTER TABLE listening ADD COLUMN dismissed BOOLEAN NOT NULL DEFAULT 0")
    # Version 16: a feed's author, own picture and order.
    feed_columns = _columns(conn, "feeds")
    if "author" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN author VARCHAR")
    if "art_hash" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN art_hash VARCHAR")
    if "newest_first" not in feed_columns:
        conn.exec_driver_sql(
            "ALTER TABLE feeds ADD COLUMN newest_first BOOLEAN NOT NULL DEFAULT 0")
    # Version 26: rolling feeds.
    for column, kind in (("rolling", "BOOLEAN NOT NULL DEFAULT 0"), ("roll_every", "VARCHAR"),
                         ("roll_time", "VARCHAR"), ("roll_zone", "VARCHAR"),
                         ("roll_start", "INTEGER"), ("roll_days", "INTEGER"),
                         ("roll_weekday", "INTEGER"),
                         ("roll_paused", "BOOLEAN NOT NULL DEFAULT 0"),
                         ("roll_checked_at", "DATETIME")):
        if column not in feed_columns:
            conn.exec_driver_sql(f"ALTER TABLE feeds ADD COLUMN {column} {kind}")
    # Version 27: when a rolling feed's schedule started.
    if "roll_since" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN roll_since DATETIME")
        conn.exec_driver_sql("UPDATE feeds SET roll_since = published_at"
                             " WHERE rolling AND roll_checked_at IS NOT NULL")
    # Version 28: feeds the app makes itself ("On this day").
    if "kind" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN kind VARCHAR")
    # Version 44: publishing an audiobook feed once its files are made.
    if "publish_when_ready" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN publish_when_ready BOOLEAN NOT NULL DEFAULT 0")
    # Version 37: feeds of audiobooks.
    if "book_id" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN book_id INTEGER"
                             " REFERENCES books(id) ON DELETE SET NULL")
    # Version 30: skipping a rolling feed's first episodes (and the
    # feed_skips table, made by create_all).
    if "roll_skip" not in feed_columns:
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN roll_skip INTEGER")
    # Version 19: what converting an inbox file will do.
    if "convert_json" not in _columns(conn, "inbox_items"):
        conn.exec_driver_sql("ALTER TABLE inbox_items ADD COLUMN convert_json VARCHAR")
    # Version 21: converting library files.
    if "convert_json" not in _columns(conn, "audio_files"):
        conn.exec_driver_sql("ALTER TABLE audio_files ADD COLUMN convert_json VARCHAR")
    # Version 25: where a series' "About" text came from.
    if "source" not in _columns(conn, "series_about"):
        conn.exec_driver_sql("ALTER TABLE series_about ADD COLUMN source VARCHAR")
    # Version 31: an inbox file's own tags (the books tables are made by
    # create_all). Files already waiting are read again by the next look
    # at the inbox.
    if "tags_json" not in _columns(conn, "inbox_items"):
        conn.exec_driver_sql("ALTER TABLE inbox_items ADD COLUMN tags_json VARCHAR")
    # Version 34: what the owner said an inbox file is.
    if "kind" not in _columns(conn, "inbox_items"):
        conn.exec_driver_sql("ALTER TABLE inbox_items ADD COLUMN kind VARCHAR")
    # Version 36: an inbox for each kind. Files waiting then were all in
    # the one inbox, now radio's (their files move at start-up).
    if conn.exec_driver_sql("PRAGMA user_version").scalar() < 36:
        conn.exec_driver_sql("UPDATE inbox_items SET kind = 'radio'")
    # Version 33: a cover uploaded for a book.
    if "cover_hash" not in _columns(conn, "books"):
        conn.exec_driver_sql("ALTER TABLE books ADD COLUMN cover_hash VARCHAR")
    # Version 43: chapters marked inside a book's file.
    if "own_title" not in _columns(conn, "book_chapters"):
        conn.exec_driver_sql("ALTER TABLE book_chapters ADD COLUMN own_title VARCHAR")
    # Version 39: the year a book was first published.
    if "year" not in _columns(conn, "books"):
        conn.exec_driver_sql("ALTER TABLE books ADD COLUMN year INTEGER")
    # Version 46: downloading podcasts.
    show_columns = _columns(conn, "podcast_shows")
    for column in ("keep", "folder"):
        if column not in show_columns:
            conn.exec_driver_sql(f"ALTER TABLE podcast_shows ADD COLUMN {column} VARCHAR")
    episode_columns = _columns(conn, "podcast_episodes")
    for column, kind in (("download_status", "VARCHAR"), ("download_error", "VARCHAR"),
                         ("download_progress", "FLOAT"), ("file_path", "VARCHAR"),
                         ("file_bytes", "INTEGER"), ("original_name", "VARCHAR"),
                         ("downloaded_at", "DATETIME")):
        if column not in episode_columns:
            conn.exec_driver_sql(f"ALTER TABLE podcast_episodes ADD COLUMN {column} {kind}")
    conn.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_podcast_episodes_download_status "
                         "ON podcast_episodes (download_status)")
    # Version 47: podcasts keeping up by themselves.
    show_columns = _columns(conn, "podcast_shows")
    for column, kind in (("check_failures", "INTEGER NOT NULL DEFAULT 0"), ("failing_since", "DATETIME"),
                         ("moved_from", "VARCHAR"), ("moved_at", "DATETIME")):
        if column not in show_columns:
            conn.exec_driver_sql(f"ALTER TABLE podcast_shows ADD COLUMN {column} {kind}")
    episode_columns = _columns(conn, "podcast_episodes")
    for column, kind in (("download_attempts", "INTEGER NOT NULL DEFAULT 0"), ("retry_at", "DATETIME")):
        if column not in episode_columns:
            conn.exec_driver_sql(f"ALTER TABLE podcast_episodes ADD COLUMN {column} {kind}")
    # Version 48: the download queue's order. Episodes already waiting take
    # their turn by when their show was added.
    if "queued_at" not in episode_columns:
        conn.exec_driver_sql("ALTER TABLE podcast_episodes ADD COLUMN queued_at DATETIME")
        conn.exec_driver_sql("ALTER TABLE podcast_episodes ADD COLUMN front BOOLEAN NOT NULL DEFAULT 0")
        conn.exec_driver_sql(
            "UPDATE podcast_episodes SET queued_at = (SELECT added_at FROM podcast_shows "
            "WHERE podcast_shows.id = podcast_episodes.show_id) WHERE download_status IN ('waiting', 'downloading')")
    # Version 50: private feeds of podcasts.
    if "podcast_show_id" not in _columns(conn, "feeds"):
        conn.exec_driver_sql("ALTER TABLE feeds ADD COLUMN podcast_show_id INTEGER "
                             "REFERENCES podcast_shows(id) ON DELETE SET NULL")
    # Version 49: × on the Podcasts home page's rows.
    if "dismissed" not in _columns(conn, "podcast_listening"):
        conn.exec_driver_sql("ALTER TABLE podcast_listening ADD COLUMN dismissed BOOLEAN NOT NULL DEFAULT 0")
    # Version 20: converting inbox files.
    inbox_columns = _columns(conn, "inbox_items")
    for column, kind in (("convert_status", "VARCHAR"), ("convert_progress", "FLOAT"),
                         ("convert_error", "VARCHAR")):
        if column not in inbox_columns:
            conn.exec_driver_sql(f"ALTER TABLE inbox_items ADD COLUMN {column} {kind}")


def make_engine(db_path: Path) -> Engine:
    """Open (or create) the database file and make sure it's up to date."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _sqlite_settings(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        # WAL mode: pages can keep reading while a scan is saving changes.
        cursor.execute("PRAGMA journal_mode=WAL")
        # Safe with WAL, and much faster than the default for big scans.
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    with engine.connect() as conn:
        version = conn.exec_driver_sql("PRAGMA user_version").scalar()
        if 0 < version < SCHEMA_VERSION:
            # Keep a copy of the old database before changing its layout.
            backup = db_path.with_name(f"{db_path.name}.before-v{SCHEMA_VERSION}")
            if not backup.exists():
                conn.exec_driver_sql("VACUUM INTO ?", (str(backup),))
                log.warning("Updating database to version %s; backup saved as %s",
                            SCHEMA_VERSION, backup)

    from app import episodes, search   # here, to avoid a circular import
    search.keep_index_up_to_date()
    episodes.keep_titles_filled()

    Base.metadata.create_all(engine)   # creates any tables that don't exist yet
    with engine.begin() as conn:
        _migrate(conn)
        conn.exec_driver_sql(search.CREATE)
        if version < 8:
            search.rebuild_index(conn)   # version 8: index what's there already
    if 0 < version < 5:
        _fill_all_from_tags(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"PRAGMA user_version={SCHEMA_VERSION}")
    return engine


def _fill_all_from_tags(engine: Engine) -> None:
    """Fill in details from tags for files already in the database, when
    the way that's done has changed (versions 3 and 5). New and changed
    files are filled in as they're scanned. Typed details are never
    touched."""
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.episodes import fill_from_tags   # here, to avoid a circular import

    with Session(engine) as session:
        for f in session.scalars(select(AudioFile).where(AudioFile.episode_id.is_not(None))):
            fill_from_tags(f.episode, f)
        session.commit()
