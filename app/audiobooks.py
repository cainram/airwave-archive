"""Audiobooks: books in their own folder, separate from the radio library.

The audiobooks folder is laid out the usual way (AudioBookshelf's too):

    Author/Title/                 a book (no series: the usual case)
    Author/Series/N - Title/      a book in a series, with its number

A folder that directly holds audio files is a book. Its details come from
where it sits; a book filed from the inbox keeps the details typed for it
(the folders are only tidy). Each audio file is a chapter (as LibriVox
books come), in the order of their track numbers, else the numbers their
titles start with, else their names. Later, a chapter can also be a
stretch of one file (an M4B book with chapters inside).

Where you are in each book is kept too (``book_listening``; see
"listening" at the end).

Books can be browsed by author, series and reader, and their details,
chapter titles and cover changed. Those live only in the app: the files
and folders stay as they are.

Scanning reads only what's new or changed, so it's quick to repeat: the
books pages scan at most every half a minute, and after a book is filed.

In the inbox, waiting files that share an album tag are offered as a book
(LibriVox: the album is the book, the artist the author, each title a
chapter). The owner checks the details, then the files move into the
book's folder.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import diskspace
from app import convert, genres as radio_genres
from app.artwork import save_picture
from app.db import AuthorAbout, AuthorPicture, Book, BookGenre, BookSeriesAbout, BookChapter, BookFile, BookListening, InboxItem, utcnow
from app.inbox import UNSAFE, item_path, move_into
from app.scanner import AUDIO_EXTENSIONS, find_audio_files, read_audio

UNKNOWN_AUTHOR = "Unknown author"
MAX_DETAIL = 200
MAX_DESCRIPTION = 4000
MAX_FOLDER_NAME = 120
# "1 - Title", "Book 2 - Title", "2.5. Title": a book's place in its series.
SERIES_NUMBER = re.compile(r"^(?:book\s*)?(\d+(?:\.\d+)?)\s*[-–—.:]\s*(\S.*)$", re.IGNORECASE)
NUMBER = re.compile(r"^\d+(?:\.\d+)?$")
LEADING_NUMBER = re.compile(r"^\s*(\d+)")
# A chapter number at the start of a title: "01 - Kidnapped", "1. Kidnapped",
# "Chapter 1: Kidnapped", "01 Kidnapped" (the rest is the title).
CHAPTER_WORD = re.compile(r"^\s*(?:chapter|chap\.?|ch\.?)\s*\d+\s*(?:[-–—.:_)]+\s*|\s)(\S.*)$", re.IGNORECASE)
NUMBERED_TITLE = re.compile(
    r"^\s*(?:(?:chapter|chap\.?|ch\.?|part|track)\s*)?\d+\s*(?:[-–—.:_)]+\s*|\s)(\S.*)$", re.IGNORECASE)
# A genre tag saying "this is an audiobook" (a sign of one in the inbox).
BOOK_GENRES = ("audiobook", "audio book", "audiobooks", "spoken word", "speech")
SCAN_EVERY = 30          # seconds between automatic scans
LOCK = threading.RLock()
_last_scan = 0.0


# --------------------------------------------------------- folders and names

def from_folder(folder: str) -> dict:
    """What a book folder's place says: author, series and its number,
    title. ``Author/Title``, ``Author/Series/N - Title``; a book right at
    the top has only its title."""
    parts = [p for p in folder.split("/") if p]
    details = {"author": None, "series": None, "series_number": None, "title": parts[-1]}
    if len(parts) >= 2:
        details["author"] = parts[-2] if len(parts) == 2 else parts[-3]
    if len(parts) >= 3:
        details["series"] = parts[-2]
        found = SERIES_NUMBER.match(parts[-1])
        if found:
            details["series_number"], details["title"] = found.group(1), found.group(2).strip()
    return details


def safe_folder_name(text: str | None, fallback: str) -> str:
    name = UNSAFE.sub("_", text or "").strip().strip(".").strip()
    return name[:MAX_FOLDER_NAME].strip() or fallback


def folder_for(author: str | None, title: str, series: str | None = None,
               series_number: str | None = None) -> str:
    """Where a book goes: ``Author/Title``, or ``Author/Series/N - Title``."""
    parts = [safe_folder_name(author, UNKNOWN_AUTHOR)]
    book = safe_folder_name(title, "Untitled")
    if series:
        parts.append(safe_folder_name(series, "Series"))
        if series_number:
            book = safe_folder_name(f"{series_number} - {title}", book)
    return "/".join([*parts, book])


def _natural(name: str) -> list:
    """'Chapter 10' after 'Chapter 9'."""
    return [int(piece) if piece.isdigit() else piece.lower() for piece in re.split(r"(\d+)", name)]


def _track(text: str | None) -> int | None:
    found = LEADING_NUMBER.match(text or "")
    return int(found.group(1)) if found else None


def in_order(files: list) -> list:
    """A book's files in listening order: by track number if every file has
    one, else by the number every title starts with ("01 - ..."), else by
    name (numbers in names counted as numbers)."""
    def name_key(f):
        return _natural(f.name)
    if files and all(_track(f.tag_track) is not None for f in files):
        return sorted(files, key=lambda f: (_track(f.tag_track), name_key(f)))
    if files and all(_track(f.tag_title) is not None for f in files):
        return sorted(files, key=lambda f: (_track(f.tag_title), name_key(f)))
    return sorted(files, key=name_key)


def chapter_title(f) -> str:
    """A chapter's title: the file's title tag, else its name."""
    if f.tag_title:
        return f.tag_title[:MAX_DETAIL]
    return " ".join(Path(f.name).stem.replace("_", " ").split())[:MAX_DETAIL] or f.name


def without_numbers(titles: list[str]) -> list[str]:
    """Titles without the chapter numbers they start with ("01 - Kidnapped"
    -> "Kidnapped"): the app numbers chapters itself. Only when every title
    has one, so a title that just starts with a number ("1984") is kept.
    Then "Chapter 6:" comes off any title that still has it (as in LibriVox's
    "07 - Chapter 6: The Island of Love", after "01 - Prologue")."""
    found = [NUMBERED_TITLE.match(t) for t in titles]
    if titles and all(found):
        titles = [m.group(1).strip() for m in found]
    return [m.group(1).strip() if (m := CHAPTER_WORD.match(t)) else t for t in titles]


def own_titles(files: list) -> dict:
    """Each file's title as a chapter (file id -> title): its tag or
    name, without chapter numbers if they all have them."""
    files = in_order(files)
    return dict(zip([f.id for f in files], without_numbers([chapter_title(f) for f in files])))


# Files that may have chapters marked inside (an M4B, mostly). MP3s can
# too, but LibriVox's never do: looking inside each would slow filing.
MARKED_KINDS = (".m4b", ".m4a", ".mp4")
MARKS_SECONDS = 60


@dataclass
class Mark:
    """A chapter marked inside a file."""
    start: float
    end: float | None
    title: str


def read_marks(path: Path | None) -> list[Mark]:
    """The chapters marked inside a file (an M4B's), with their titles
    tidied as chapter titles are ("01 - A Scandal in Bohemia" -> "A Scandal
    in Bohemia"). Empty unless there are at least two: one mark is just the
    whole file."""
    if path is None or path.suffix.lower() not in MARKED_KINDS:
        return []
    marks = []
    for n, c in enumerate(_marks_inside(path), start=1):
        try:
            start, end = float(c.get("start_time") or 0), float(c.get("end_time") or 0) or None
        except (TypeError, ValueError):
            continue
        title = " ".join(str((c.get("tags") or {}).get("title") or "").split())[:MAX_DETAIL]
        marks.append(Mark(start, end, title or f"Chapter {n}"))
    marks.sort(key=lambda m: m.start)
    if len(marks) < 2:
        return []
    for mark, title in zip(marks, without_numbers([m.title for m in marks])):
        mark.title = title or mark.title
    return marks


def _marks_inside(path: Path) -> list[dict]:
    """ffprobe's list of the chapters marked inside a file (empty if it
    can't say)."""
    ffprobe = convert.ffprobe_path()
    if ffprobe is None:
        return []
    try:
        done = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_chapters", str(path)],
                              capture_output=True, timeout=MARKS_SECONDS, check=False)
        return json.loads(done.stdout or b"{}").get("chapters") or []
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []


def marked_chapters(f: BookFile, marks: list[Mark]) -> list[BookChapter]:
    """A chapter for each mark inside the file (the last runs to its end)."""
    return [BookChapter(title=m.title, own_title=m.title, file_id=f.id, position=0,
                        start_seconds=m.start, end_seconds=None if i == len(marks) - 1 else m.end)
            for i, m in enumerate(marks)]


def own_title(chapter: BookChapter, own: dict) -> str:
    """What an empty chapter title goes back to: a marked chapter's title in
    the file, else the file's own (``own``: from ``own_titles``)."""
    return chapter.own_title if chapter.marked else own.get(chapter.file_id, chapter.title)


def is_book_file(name: str) -> bool:
    """Audio a browser can play (files that need converting are left out
    for now)."""
    return Path(name).suffix.lower() in AUDIO_EXTENSIONS


# ------------------------------------------------------------------ scanning

@dataclass
class ScanResult:
    books: int = 0        # books found new
    files: int = 0        # files read (new or changed)
    gone: int = 0         # files no longer there


def _read_file(row: BookFile, path: Path, stat, art_dir: Path | None) -> None:
    info = read_audio(path)
    row.size_bytes, row.mtime_ns = stat.st_size, stat.st_mtime_ns
    row.duration_seconds, row.bitrate = info.duration_seconds, info.bitrate
    row.tag_title = info.tags.get("title")
    row.tag_artist = info.tags.get("artist")
    row.tag_album = info.tags.get("album")
    row.tag_track = info.tags.get("track")
    row.art_hash = save_picture(info.picture, art_dir) if art_dir is not None else None
    row.missing = False


def _sync_book(session: Session, book: Book, root: Path, entries: list, picture,
               art_dir: Path | None, result: ScanResult, full: bool = False) -> None:
    """Bring one book's files and chapters in step with its folder."""
    rows = {f.name: f for f in book.files}
    seen = set()
    read = set()          # (the files read this time, by id once saved)
    changed = False
    for path, stat in entries:
        seen.add(path.name)
        row = rows.get(path.name)
        if row is None:
            row = BookFile(name=path.name, size_bytes=0, mtime_ns=0)
            book.files.append(row)
        elif (row.size_bytes, row.mtime_ns) == (stat.st_size, stat.st_mtime_ns) \
                and not row.missing and not full:
            continue
        _read_file(row, path, stat, art_dir)
        result.files += 1
        changed = True
        read.add(row)
    for name, row in rows.items():
        if name not in seen and not row.missing:
            row.missing = True
            result.gone += 1
            changed = True
    if not changed and book.chapters:
        return
    session.flush()
    read = {row.id for row in read}
    # Chapters: one per file, or one per chapter marked inside it (an
    # M4B's). Chapters already there keep their order and titles (they may
    # have been typed); new files go after them, in listening order. A file
    # read again that's still one chapter, untouched, gets its marks (so
    # Rescan finds them in books filed before the app read them).
    paths = {path.name: path for path, _ in entries}
    by_file = defaultdict(list)
    for c in book.chapters:
        by_file[c.file_id].append(c)
    chapters = sorted(book.chapters, key=lambda c: c.position)
    titles = own_titles(list(book.files))
    for f in in_order(list(book.files)):
        if f.id not in by_file:
            marks = read_marks(paths.get(f.name))
            new = marked_chapters(f, marks) if marks else [BookChapter(title=titles[f.id], file_id=f.id, position=0)]
            book.chapters.extend(new)
            chapters.extend(new)
        elif f.id in read and len(by_file[f.id]) == 1 and not by_file[f.id][0].marked \
                and by_file[f.id][0].title in (titles[f.id], chapter_title(f)):
            marks = read_marks(paths.get(f.name))
            if marks:
                old = by_file[f.id][0]
                new = marked_chapters(f, marks)
                at = chapters.index(old)
                chapters[at:at + 1] = new
                book.chapters.remove(old)
                book.chapters.extend(new)
    for position, chapter in enumerate(chapters, start=1):
        chapter.position = position
    # The cover: a picture file in the folder (cover.jpg...), else one
    # inside the first chapter's file.
    cover = None
    if picture is not None and art_dir is not None:
        try:
            cover = save_picture(picture[0].read_bytes(), art_dir)
        except OSError:
            cover = None
    if cover is None:
        first = next((f for f in in_order(list(book.files)) if f.art_hash and not f.missing), None)
        cover = first.art_hash if first else None
    book.art_hash = cover
    book.updated_at = utcnow()


def scan(session: Session, root: Path, art_dir: Path | None = None, full: bool = False,
         only: str | None = None) -> ScanResult:
    """Look through the audiobooks folder (or just the book folder
    ``only``): new books get a row, new and changed files are read, files
    no longer there are marked missing. ``full`` reads every file again."""
    with LOCK:
        result = ScanResult()
        if not root.is_dir():
            return result
        start = root / only if only else root
        pictures: dict = {}
        found: dict[str, list] = defaultdict(list)
        if start.is_dir():
            for path, folder, stat in find_audio_files(start, pictures):
                if is_book_file(path.name):
                    found[_relative(only, folder)].append((path, stat))
        pictures = {_relative(only, folder): picture for folder, picture in pictures.items()}
        books = {b.folder: b for b in session.scalars(
            select(Book).where(Book.folder == only) if only else select(Book))}
        for folder, entries in sorted(found.items()):
            if not folder:
                continue            # loose files at the very top aren't a book
            book = books.get(folder)
            if book is None:
                book = new_book(folder, entries)
                session.add(book)
                result.books += 1
            _sync_book(session, book, root, entries, pictures.get(folder), art_dir, result, full)
        for folder, book in books.items():
            if folder not in found:
                _sync_book(session, book, root, [], None, art_dir, result)
        session.commit()
        return result


def _relative(only: str | None, folder: str) -> str:
    if not only:
        return folder
    return f"{only}/{folder}" if folder else only


def new_book(folder: str, entries: list) -> Book:
    """A book found in the folder (not filed by the app): details from its
    place, with the files' tags filling in an author it doesn't say."""
    details = from_folder(folder)
    if not details["author"] and entries:
        tags = read_audio(entries[0][0]).tags
        details["author"] = tags.get("artist")
    now = utcnow()
    return Book(folder=folder, title=details["title"][:MAX_DETAIL],
                author=(details["author"] or UNKNOWN_AUTHOR)[:MAX_DETAIL],
                series=details["series"], series_number=details["series_number"],
                created_at=now, updated_at=now)


def scan_if_due(session: Session, root: Path, art_dir: Path | None) -> None:
    """Scan, unless the last scan was in the last half a minute."""
    global _last_scan
    if time.monotonic() - _last_scan < SCAN_EVERY:
        return
    _last_scan = time.monotonic()
    scan(session, root, art_dir)


def scan_soon() -> None:
    """Let the next look scan straight away."""
    global _last_scan
    _last_scan = 0.0


# --------------------------------------------------------- reading the books

def length(book: Book) -> float:
    return sum(f.duration_seconds or 0 for f in book.files if not f.missing)


def playable(book: Book) -> list[BookChapter]:
    """The chapters whose file is there, in order."""
    return [c for c in book.chapters if not c.file.missing]


def all_books(session: Session) -> list[Book]:
    """Every book with something to play, by title."""
    books = session.scalars(select(Book)).unique().all()
    return sorted((b for b in books if any(not f.missing for f in b.files)),
                  key=lambda b: (_sort_title(b.title), b.author or ""))


def recently_added(session: Session, limit: int | None = 12) -> list[Book]:
    books = [b for b in session.scalars(select(Book).order_by(Book.created_at.desc(), Book.id.desc()))
             if any(not f.missing for f in b.files)]
    return books[:limit]


def recently_added_by_genre(session: Session, rows: int = 3, limit: int = 12) -> list[tuple[str, list[Book]]]:
    """The home page's "Recently added in [genre]" rows: the genres with
    the books added most recently (up to ``rows`` of them), each with its
    books newest first, like "Recently added"."""
    by_genre: dict[str, list[Book]] = {}
    for book in recently_added(session, limit=None):
        for genre in book.genres:
            by_genre.setdefault(genre, []).append(book)
    return [(genre, books[:limit]) for genre, books in list(by_genre.items())[:rows]]


def _sort_title(title: str) -> list:
    """Titles sort without "The", "A" or "An" at the start."""
    words = title.split(" ", 1)
    if len(words) == 2 and words[0].lower() in ("the", "a", "an"):
        title = words[1]
    return _natural(title)


# ------------------------------------------- by author, series and reader

@dataclass
class Group:
    """Books that share an author, a series or a reader."""
    name: str
    books: list[Book]
    seconds: float
    author: str | None = None      # a series' author (the most usual one)
    picture: str | None = None     # an author's own picture (uploaded)

    @property
    def cover(self) -> str | None:
        """Its picture: an author's own, else its first book's cover."""
        return self.picture or next((b.cover for b in self.books if b.cover), None)


def _same(a: str | None, b: str | None) -> bool:
    return (a or "").casefold() == (b or "").casefold()


def series_order(books: list[Book]) -> list[Book]:
    """A series' books by their number (books without one last), then title."""
    def key(b):
        try:
            number = float(b.series_number)
        except (TypeError, ValueError):
            number = float("inf")
        return (number, _sort_title(b.title))
    return sorted(books, key=key)


def _groups(books: list[Book], name_of) -> list[Group]:
    found: dict[str, list[Book]] = defaultdict(list)
    for b in books:
        name = name_of(b)
        if name:
            found[name.casefold()].append(b)
    groups = []
    for members in found.values():
        spelled = Counter(name_of(b) for b in members).most_common(1)[0][0]
        authors = Counter(b.author for b in members if b.author)
        groups.append(Group(spelled, members, sum(length(b) for b in members),
                            authors.most_common(1)[0][0] if authors else None))
    return sorted(groups, key=lambda g: _natural(g.name))


def authors(session: Session) -> list[Group]:
    """Every author, with their books (by title) and picture."""
    groups = _groups(all_books(session), lambda b: b.author)
    pictures = {row.name: row.art_hash for row in session.scalars(select(AuthorPicture))}
    for g in groups:
        g.picture = pictures.get(g.name.casefold())
    return groups


def set_author_picture(session: Session, name: str, art_hash: str | None) -> None:
    """Use an uploaded picture for an author, or (None) stop using one."""
    row = session.get(AuthorPicture, name.casefold())
    if art_hash is None:
        if row is not None:
            session.delete(row)
        return
    if row is None:
        row = AuthorPicture(name=name.casefold())
        session.add(row)
    row.art_hash, row.uploaded_at = art_hash, utcnow()


def rename_author(session: Session, old: str, new: str) -> int:
    """Give every book by ``old`` (whatever its capitals) the author
    ``new``, in the app only (folders and files stay as they are).
    Returns how many books changed. If ``new`` is another author's
    name, the two become one: that author's picture and biography are
    kept, and ``old``'s are used only where they have none."""
    books = [b for b in all_books(session) if _same(b.author, old)]
    now = utcnow()
    for b in books:
        b.author, b.updated_at = new, now
    if old.casefold() != new.casefold():
        for table in (AuthorPicture, AuthorAbout):
            row = session.get(table, old.casefold())
            if row is None:
                continue
            if session.get(table, new.casefold()) is None:
                kept = {c.name: getattr(row, c.name) for c in table.__table__.columns}
                session.delete(row)
                session.flush()
                session.add(table(**{**kept, "name": new.casefold()}))
            else:
                session.delete(row)
    return len(books)


ABOUT = {"authors": AuthorAbout, "series": BookSeriesAbout}


def about(session: Session, what: str, name: str) -> AuthorAbout | BookSeriesAbout | None:
    """An author's biography or a series' description (``what``: "authors"
    or "series") and its source; None if there's none."""
    return session.get(ABOUT[what], name.casefold())


def set_about(session: Session, what: str, name: str, text: str, source: str | None = None) -> None:
    """Save an author's biography or a series' description (tidied like a
    radio series' "About" text) and its source; no text takes both off.
    ``source`` should be checked first (series.read_source)."""
    from app.series import MAX_ABOUT, MAX_SOURCE, tidy_about
    text = tidy_about(text)[:MAX_ABOUT].strip()
    source = (source or "").strip()[:MAX_SOURCE] or None
    row = about(session, what, name)
    if not text:
        if row is not None:
            session.delete(row)
    elif row is None:
        session.add(ABOUT[what](name=name.casefold(), text=text, source=source, updated_at=utcnow()))
    elif (row.text, row.source) != (text, source):
        row.text, row.source, row.updated_at = text, source, utcnow()


# ------------------------------------------------------------------- genres
#
# Each book can have genres from the owner's own list, apart from radio's
# (the same tidying, from app/genres.py). A genre is in use while a book
# with something to play has it.

def genres_in_use(session: Session) -> list[str]:
    """Every audiobook genre in use, A–Z (ignoring capitals)."""
    return [g for g, _ in genre_counts(session)]


def genre_counts(session: Session) -> list[tuple[str, int]]:
    """Every genre in use, with how many books have it, A–Z."""
    found: Counter = Counter()
    for book in all_books(session):
        found.update(book.genres)
    return sorted(found.items(), key=lambda row: row[0].casefold())


def spelled_genre(session: Session, typed: str) -> str | None:
    """The genre in use that matches what was typed, apart from capitals."""
    key = radio_genres.tidy(typed).casefold()
    return next((g for g in genres_in_use(session) if g.casefold() == key), None) if key else None


def books_in_genre(session: Session, genre: str) -> list[Book]:
    """The books with this genre, by title."""
    return [b for b in all_books(session) if genre in b.genres]


def series_genres(books: list[Book]) -> list[str]:
    """The genres of a series (or any books): every one its books have."""
    return sorted({g for b in books for g in b.genres}, key=str.casefold)


def series_genre_map(session: Session) -> dict[str, list[str]]:
    """Each series' genres, under its name in lower case (for the inbox
    form: a book filed in a series starts with them ticked)."""
    return {g.name.casefold(): found for g in series_list(session)
            if (found := series_genres(g.books))}


def read_genres(form) -> list[str]:
    """The genres ticked and typed on a book's form (tidied, no doubles)."""
    wanted = [str(g) for g in form.getlist("genre")] if hasattr(form, "getlist") else []
    wanted += radio_genres.parse_typed(str(form.get("new_genres", "")))
    found: dict[str, str] = {}
    for genre in wanted:
        if genre := radio_genres.tidy(genre):
            found.setdefault(genre.casefold(), genre)
    return list(found.values())


def set_book_genres(session: Session, book: Book, wanted: list[str]) -> None:
    """Give a book exactly these genres. One that matches a genre in use
    apart from capitals takes its spelling ("sci-fi" -> "Sci-Fi")."""
    spelling = {g.casefold(): g for g in genres_in_use(session)}
    chosen: dict[str, str] = {}
    for genre in wanted:
        if genre := radio_genres.tidy(genre):
            chosen.setdefault(genre.casefold(), spelling.get(genre.casefold(), genre))
    book.genre_rows = [r for r in book.genre_rows if chosen.get(r.genre.casefold()) == r.genre]
    have = {r.genre for r in book.genre_rows}
    book.genre_rows += [BookGenre(genre=g) for g in chosen.values() if g not in have]


# ------------------------------------------------------------------ search
#
# Audiobooks' own search (radio's is app/search.py): few enough books to
# look through directly. Every word typed must match, in any order, and
# capitals and accents don't matter.

def _folded(text: str) -> str:
    import unicodedata
    plain = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in plain if not unicodedata.combining(c)).casefold()


def search_words(typed: str) -> list[str]:
    return re.findall(r"\w+", _folded(typed))


def _matches(words: list[str], *texts) -> bool:
    found = _folded(" ".join(str(t) for t in texts if t))
    return bool(words) and all(w in found for w in words)


@dataclass
class Found:
    authors: list[Group]
    series: list[Group]
    genres: list[tuple[str, int]]
    books: list[Book]

    def __bool__(self) -> bool:
        return bool(self.authors or self.series or self.genres or self.books)


def search(session: Session, typed: str) -> Found:
    """Authors, series and genres whose names match, and books whose
    title, author, reader, series, year, genres, description or chapter
    titles do."""
    words = search_words(typed)
    books = [b for b in all_books(session)
             if _matches(words, b.title, b.author, b.narrator, b.series, b.year, b.description,
                         *b.genres, *(c.title for c in b.chapters))]
    return Found(authors=[g for g in authors(session) if _matches(words, g.name)],
                 series=[g for g in series_list(session) if _matches(words, g.name)],
                 genres=[(g, n) for g, n in genre_counts(session) if _matches(words, g)],
                 books=books)


# Genre tags that only say "this is an audiobook" (or nothing useful):
# never offered as a book's genre.
NOT_GENRES = set(BOOK_GENRES) | {
    "books & spoken", "books and spoken", "spoken", "spoken & audio", "books", "book", "other",
    "unknown", "genre", "podcast", "audio", "librivox", "general"}


def tag_genres(items: list[InboxItem]) -> list[str]:
    """Genres named in waiting files' genre tags, worth offering (unticked)
    on the filing form: not "Audiobook", "Speech" and the like. A tag can
    name several ("Science Fiction; Adventure")."""
    found: dict[str, str] = {}
    for item in items:
        for part in re.split(r"[;/,]", item.tags.get("genre") or ""):
            genre = radio_genres.tidy(part)
            if genre and genre.casefold() not in NOT_GENRES and not genre.isdigit():
                found.setdefault(genre.casefold(), genre)
    return sorted(found.values(), key=str.casefold)


def series_list(session: Session) -> list[Group]:
    """Every series, with its books in order."""
    groups = _groups(all_books(session), lambda b: b.series)
    for g in groups:
        g.books = series_order(g.books)
    return groups


def readers(session: Session) -> list[Group]:
    """Everyone who reads a book (as typed)."""
    return _groups(all_books(session), lambda b: b.narrator)


def by_author(session: Session, name: str) -> tuple[Group, list[Group], list[Book]] | None:
    """One author: their series (each in order), then their other books."""
    group = next((g for g in authors(session) if _same(g.name, name)), None)
    if group is None:
        return None
    series = _groups(group.books, lambda b: b.series)
    for g in series:
        g.books = series_order(g.books)
    return group, series, [b for b in group.books if not b.series]


def in_series(session: Session, name: str) -> Group | None:
    return next((g for g in series_list(session) if _same(g.name, name)), None)


def read_by(session: Session, name: str) -> Group | None:
    return next((g for g in readers(session) if _same(g.name, name)), None)


# ------------------------------------------------------------------ editing

def edit_details(book: Book, values: dict) -> None:
    """Save a book's details (checked by ``read_form``). Only the app's
    record changes: the folder and files stay as they are."""
    book.title = values["title"]
    book.author = values["author"] or UNKNOWN_AUTHOR
    book.narrator = values["narrator"]
    book.series = values["series"]
    book.series_number = values["series_number"] if values["series"] else None
    book.year = int(values["year"]) if values["year"] else None
    book.description = values["description"]
    book.updated_at = utcnow()


def set_chapters(book: Book, wanted: list[tuple[int, str]]) -> None:
    """Put a book's chapters in this order (chapter id, title), with these
    titles; an empty title goes back to its own (``own_title``). Chapters not
    listed keep their order, after these. The chapters marked inside one
    file always stay together, in their order in it (where its first is
    put): the file plays straight through."""
    by_id = {c.id: c for c in book.chapters}
    own = own_titles(list({c.file_id: c.file for c in book.chapters}.values()))
    listed = [i for i, _ in wanted if i in by_id]
    rest = [c for c in sorted(book.chapters, key=lambda c: c.position) if c.id not in listed]
    for chapter_id, title in wanted:
        chapter = by_id.get(chapter_id)
        if chapter is not None:
            chapter.title = " ".join(title.split())[:MAX_DETAIL] or own_title(chapter, own)
    ordered, placed = [], set()
    for chapter in [by_id[i] for i in dict.fromkeys(listed)] + rest:
        if chapter.file_id in placed:
            continue
        if chapter.marked:
            placed.add(chapter.file_id)
            ordered += sorted((c for c in book.chapters if c.file_id == chapter.file_id),
                              key=lambda c: c.start_seconds or 0)
        else:
            ordered.append(chapter)
    for position, chapter in enumerate(ordered, start=1):
        chapter.position = position
    book.updated_at = utcnow()


def typed_chapters(form, ids: list[int]) -> tuple[list[tuple[int, str, str]], dict]:
    """The chapters as typed on a form (``number-<id>``, ``title-<id>``
    for each id, numbered 1, 2, 3... on the form): (id, number, title) in
    their new order, and numbers that aren't numbers (by field name).

    A number that was changed says where the chapter goes: typing 1 into
    the second chapter makes it the first, and the old first becomes the
    second (2.5 goes between 2 and 3). Chapters left alone keep their
    order around the moved ones."""
    rows, errors = [], {}
    for i in dict.fromkeys(ids):
        number = str(form.get(f"number-{i}", "")).strip()
        title = " ".join(str(form.get(f"title-{i}", "")).split())[:MAX_DETAIL]
        if not NUMBER.match(number):
            errors[f"number-{i}"] = "A number."
        rows.append((i, number, title))
    staying, moving = [], []
    for place, row in enumerate(rows, start=1):
        if NUMBER.match(row[1]) and float(row[1]) != place:
            moving.append(row)
        else:
            staying.append(row)
    for row in sorted(moving, key=lambda r: float(r[1])):
        at = math.ceil(float(row[1])) - 1
        staying.insert(min(max(at, 0), len(staying)), row)
    return staying, errors


def tidy_chapter_titles(session: Session) -> int:
    """Once, for books filed before titles lost their numbers: take the
    numbers off, in books whose chapter titles are all still as they came
    from the files (never ones typed). Returns how many books changed."""
    changed = 0
    for book in session.scalars(select(Book)).unique():
        chapters = list(book.chapters)
        if not chapters or any(c.marked or c.title != chapter_title(c.file) for c in chapters):
            continue
        own = own_titles([c.file for c in chapters])
        if any(c.title != own[c.file_id] for c in chapters):
            for c in chapters:
                c.title = own[c.file_id]
            changed += 1
    return changed


def set_cover(book: Book, art_hash: str | None) -> None:
    """Use an uploaded picture as the book's cover (None: back to its own)."""
    book.cover_hash = art_hash
    book.updated_at = utcnow()


# ---------------------------------------------------------- from the inbox

@dataclass
class Waiting:
    """Files in the inbox that look like one book, and why."""
    album: str                 # the book's name (its album tag, mostly)
    author: str | None
    ids: list[int]
    seconds: float
    reasons: list[str]


# LibriVox's file names: "beastsoftarzan_01_burroughs_64kb.mp3".
LIBRIVOX_NAME = re.compile(r"^[a-z0-9]+_\d+_[a-z0-9]+_\d+kb\.\w+$", re.IGNORECASE)


def _book_genre(item: InboxItem) -> bool:
    return (item.tags.get("genre") or "").strip().casefold() in BOOK_GENRES


def _book_name(item: InboxItem) -> str:
    """The book a waiting file belongs to: its album, or (for a book in
    one file, an M4B or one marked "Audiobook") its title or name."""
    album = " ".join((item.tags.get("album") or "").split())
    if not album and (item.name.lower().endswith(".m4b") or _book_genre(item)):
        album = " ".join((item.tags.get("title") or Path(item.name).stem).split())
    return album


def _strong_book_sign(item: InboxItem) -> bool:
    return (item.name.lower().endswith(".m4b") or _book_genre(item)
            or bool(LIBRIVOX_NAME.match(item.name)))


def _waiting(members: list[InboxItem], reasons: list[str]) -> Waiting:
    first = members[0]
    album = _book_name(first)
    artists = Counter(m.tags.get("artist") for m in members if m.tags.get("artist"))
    return Waiting(album=album, author=artists.most_common(1)[0][0] if artists else None,
                   ids=[m.id for m in members],
                   seconds=sum(m.duration_seconds or 0 for m in members), reasons=reasons)


def waiting_books(items: list[InboxItem]) -> list[Waiting]:
    """Files in radio's inbox that look like an audiobook (for the nudge
    to move them to the Audiobooks inbox): files sharing an album tag, or
    a book on its own (an M4B file, or a genre of "Audiobook"). Only a
    guess: nothing moves without the owner's click.

    Signs of a book: M4B files, a genre of "Audiobook", LibriVox's file
    names, chapters sharing an album. Signs of radio: air dates (worked
    out from the files), which outweigh a shared album; an album that's
    just their series; files from an Airwave export. Files that need
    converting aren't guessed."""
    groups: dict[str, list[InboxItem]] = defaultdict(list)
    for item in items:
        if "uid" in item.extra or convert.needs_converting(item.name):
            continue
        album = _book_name(item)
        if album:
            groups[album.casefold()].append(item)
    found = []
    for members in groups.values():
        album = _book_name(members[0])
        m4b = all(m.name.lower().endswith(".m4b") for m in members)
        genre = all(_book_genre(m) for m in members)
        librivox = len(members) > 1 and all(LIBRIVOX_NAME.match(m.name) for m in members)
        strong = m4b or genre or librivox
        if len(members) == 1 and not (m4b or genre):
            continue
        if not strong:
            if all((m.series or "").casefold() == album.casefold() for m in members):
                continue
            if sum(1 for m in members if m.air_year) * 2 >= len(members):
                continue                # dated, like radio
        reasons = []
        if len(members) > 1:
            reasons.append("the files share an album")
        if librivox:
            reasons.append("their names are like LibriVox's")
        if m4b:
            reasons.append("M4B is an audiobook format")
        if genre:
            reasons.append(f"the genre is “{members[0].tags['genre'].strip()}”")
        found.append(_waiting(members, reasons))
    return sorted(found, key=lambda w: w.album.casefold())


def inbox_books(items: list[InboxItem]) -> tuple[list[Waiting], list[InboxItem]]:
    """The Audiobooks inbox's files as books: files sharing an album are
    one book (and an M4B, or a file marked "Audiobook", is one on its
    own). The rest (no album, or still converting) are listed on their
    own, for "File some as an audiobook…"."""
    groups: dict[str, list[InboxItem]] = defaultdict(list)
    loose = []
    for item in items:
        album = "" if convert.needs_converting(item.name) else _book_name(item)
        if album:
            groups[album.casefold()].append(item)
        else:
            loose.append(item)
    books = sorted((_waiting(members, []) for members in groups.values()),
                   key=lambda w: w.album.casefold())
    return books, loose


def looks_like_radio(items: list[InboxItem]) -> list[InboxItem]:
    """Files in the Audiobooks inbox that look like radio recordings (for
    the nudge to move them to radio's inbox): ones with an air date, or
    from an Airwave export, with nothing saying "book"."""
    return [i for i in items if (i.air_year or "uid" in i.extra) and not _strong_book_sign(i)]


def read_form(form) -> tuple[dict, dict]:
    """The details typed for a book being filed, and what's wrong with them."""
    def text(name, limit=MAX_DETAIL):
        return " ".join(str(form.get(name, "")).split())[:limit] or None
    values = {"title": text("title"), "author": text("author"), "narrator": text("narrator"),
              "series": text("series"), "series_number": text("series_number"),
              "year": text("year", 10),
              "genres": read_genres(form),
              "description": (str(form.get("description", "")).strip()[:MAX_DESCRIPTION] or None)}
    errors = {}
    if not values["title"]:
        errors["title"] = "Give the book a title."
    if values["series_number"] and not NUMBER.match(values["series_number"]):
        errors["series_number"] = "A number, like 2 or 2.5."
    elif values["series_number"] and not values["series"]:
        errors["series_number"] = "Give the series' name too, or leave this empty."
    if values["year"] and not (values["year"].isdigit() and len(values["year"]) <= 4
                               and int(values["year"]) <= utcnow().year):
        errors["year"] = "A year, like 1912."
    return values, errors


class BookFolderTaken(Exception):
    """A book is already in the folder this one would go into."""


class CantFile(Exception):
    """A file can't go into a book (it needs converting first)."""


def file_from_inbox(session: Session, inbox_folder: Path, root: Path, items: list[InboxItem],
                    values: dict, art_dir: Path | None = None,
                    chapters: list[tuple[int, str]] | None = None,
                    marked: dict[int, list[str]] | None = None) -> Book:
    """Move waiting files into a new book's folder and add the book, with
    the details the owner checked, and its chapters in the order and with
    the titles typed (inbox file id, title). A file with chapters marked
    inside gets a chapter for each, titled as typed (``marked``: inbox file
    id -> titles, in order). Never replaces anything: a folder that
    already has a book (or audio) in it is refused."""
    author = values["author"] or UNKNOWN_AUTHOR
    folder = folder_for(author, values["title"], values["series"], values["series_number"])
    target = root / folder
    if root.resolve() not in target.resolve().parents:
        raise ValueError("That folder isn't inside the audiobooks folder")
    if session.scalar(select(Book.id).where(Book.folder == folder)) is not None or (
            target.is_dir() and any(is_book_file(p.name) for p in target.iterdir())):
        raise BookFolderTaken(folder)
    for item in items:
        if convert.needs_converting(item.name) or not is_book_file(item.name):
            raise CantFile(item.name)
    names = {item.id: item.name for item in items}
    sources = [(item, item_path(inbox_folder, item)) for item in items]
    target.mkdir(parents=True, exist_ok=True)
    copying = [s for _item, s in sources if s is not None and s.stat().st_dev != target.stat().st_dev]
    if copying:   # (the audiobooks are on another disk: the files are copied, so need room)
        diskspace.check(target, sum(s.stat().st_size for s in copying), "copies of the book's files")
    for item, source in sources:
        if source is not None:
            move_into(source, target)
        session.delete(item)
    now = utcnow()
    book = Book(folder=folder, title=values["title"], author=author,
                narrator=values["narrator"], series=values["series"],
                series_number=values["series_number"] if values["series"] else None,
                year=int(values["year"]) if values.get("year") else None,
                description=values["description"], created_at=now, updated_at=now)
    session.add(book)
    set_book_genres(session, book, values.get("genres") or [])
    session.flush()
    scan(session, root, art_dir, only=folder)
    if chapters:
        by_name = defaultdict(list)
        for c in sorted(book.chapters, key=lambda c: c.start_seconds or 0):
            by_name[c.file.name].append(c)
        wanted = []
        for i, title in chapters:
            found = by_name.get(names.get(i), [])
            if len(found) == 1 and not found[0].marked:
                wanted.append((found[0].id, title))
            else:
                typed = (marked or {}).get(i, [])
                wanted += [(c.id, typed[n] if n < len(typed) else "") for n, c in enumerate(found)]
        set_chapters(book, wanted)
        session.flush()
    return book


# ----------------------------------------------------------------- listening
#
# The player bar reports where it is in a book every few seconds (a file,
# and a time in it), as it does for radio. Play picks up from there;
# hearing the last chapter to its end finishes the book.

STARTED = 10.0     # less than this, at the very start, isn't "started"
REWIND = 3.0       # resume a little before where it stopped
CONTINUE_CARDS = 4


@dataclass
class Progress:
    heard: float               # seconds heard, across the book
    left: float | None         # seconds still to go
    percent: int | None
    chapter: BookChapter       # the chapter you're in
    at: float                  # seconds into that chapter's file


def _record(session: Session, book: Book) -> BookListening:
    if book.listening is None:
        book.listening = BookListening(book_id=book.id, updated_at=utcnow())
        session.add(book.listening)
    return book.listening


def save_place(session: Session, book: Book, file_id: int | None, seconds: float,
               finished: bool = False) -> None:
    """Remember where listening stopped, or that the book reached its end."""
    row = _record(session, book)
    row.updated_at = utcnow()
    if finished:
        row.finished, row.finished_at = True, utcnow()
        row.file_id, row.position, row.dismissed = None, 0.0, False
        return
    if file_id not in {f.id for f in book.files}:
        return
    seconds = max(0.0, float(seconds))
    if row.dismissed and (row.file_id != file_id or abs((row.position or 0) - seconds) > 1):
        row.dismissed = False      # listening again brings it back
    first = playable(book)[0].file_id if playable(book) else None
    if row.finished and (seconds >= STARTED or file_id != first):
        row.finished, row.finished_at = False, None     # listening again
    row.file_id, row.position = file_id, seconds


def mark_finished(session: Session, book: Book, finished: bool) -> None:
    """Mark a book finished, or not (which also starts it from the
    beginning again)."""
    row = _record(session, book)
    row.finished, row.finished_at = finished, utcnow() if finished else None
    row.file_id, row.position, row.dismissed = None, 0.0, False
    row.updated_at = utcnow()


def dismiss(session: Session, book: Book) -> None:
    """Take a book off "Continue listening", keeping its place."""
    if book.listening is not None:
        book.listening.dismissed = True


def finished(book: Book) -> bool:
    return bool(book.listening and book.listening.finished)


def progress(book: Book) -> Progress | None:
    """How far into the book you are (None if it isn't started, or is
    finished)."""
    row = book.listening
    if row is None or row.finished or row.file_id is None:
        return None
    chapters = playable(book)
    # The chapter you're in: the last of the file's that starts by then.
    mine = [c for c in chapters if c.file_id == row.file_id]
    here = next((c for c in reversed(mine) if (c.start_seconds or 0) <= row.position + 0.5),
                mine[0] if mine else None)
    heard = 0.0
    for chapter in chapters:
        if chapter is here:
            heard += max(0.0, row.position - (chapter.start_seconds or 0))
            break
        heard += chapter.seconds
    if here is None or (heard < STARTED and here is chapters[0]):
        return None
    total = length(book)
    left = max(0.0, total - heard) if total else None
    return Progress(heard, left, min(99, int(heard / total * 100)) if total else None, here, row.position)


def resume(book: Book) -> tuple[int, float] | None:
    """Where the book's Play button starts: (file id, seconds), or None for
    the beginning."""
    done = progress(book)
    if done is None:
        return None
    return done.chapter.file_id, max(0.0, done.at - REWIND)


def listened_at(book: Book) -> int | None:
    """When the book was last listened to or marked, in milliseconds since
    1970 (for the player to tell whether the page or its memory is newer)."""
    if book.listening is None:
        return None
    return int(book.listening.updated_at.replace(tzinfo=timezone.utc).timestamp() * 1000)


def continue_listening(session: Session, limit: int = CONTINUE_CARDS) -> list[tuple[Book, Progress]]:
    """Books you're partway through, most recently played first."""
    found = []
    for book in session.scalars(
            select(Book).join(BookListening)
            .where(BookListening.finished.is_(False), BookListening.dismissed.is_(False))
            .order_by(BookListening.updated_at.desc())).unique():
        done = progress(book)
        if done is not None:
            found.append((book, done))
        if len(found) == limit:
            break
    return found


def finished_books(session: Session, limit: int = 12) -> list[Book]:
    """Books you've finished, most recently first."""
    return [b for b in session.scalars(
        select(Book).join(BookListening).where(BookListening.finished.is_(True))
        .order_by(BookListening.finished_at.desc())).unique()
        if any(not f.missing for f in b.files)][:limit]


# ------------------------------------------------------------------ deleting
#
# Deleting a whole book (owner's choice, 2026-12-02): only after a page
# listing every file that will go. Everything directly in the book's
# folder is deleted (its audio, cover and any other files); folders inside
# it are left alone (they may be other books). The emptied folder goes,
# and so do the author's and series' folders above it if that leaves them
# empty. Then the book is removed from the app, with its own podcast feed.

@dataclass
class DeletePlan:
    book: Book
    folder: Path | None               # None: not inside the audiobooks folder
    files: list[tuple[str, int]]      # (name, size): everything to delete
    kept: list[str]                   # folders inside it, left alone

    @property
    def size(self) -> int:
        return sum(size for _, size in self.files)


def book_folder(root: Path, book: Book) -> Path | None:
    """The book's folder, or None if that wouldn't be inside the
    audiobooks folder (so it's never touched)."""
    top = root.resolve()
    folder = (root / book.folder).resolve()
    return folder if top in folder.parents else None


def delete_plan(book: Book, root: Path) -> DeletePlan:
    folder = book_folder(root, book)
    files, kept = [], []
    if folder is not None and folder.is_dir():
        for path in sorted(folder.iterdir(), key=lambda p: _natural(p.name)):
            if path.is_dir() and not path.is_symlink():
                kept.append(path.name)
            else:
                files.append((path.name, path.lstat().st_size))
    return DeletePlan(book, folder, files, kept)


def delete_book(session: Session, book: Book, root: Path) -> list[str]:
    """Delete the book's files (as ``delete_plan`` lists them now) and the
    book. A file that can't be deleted is named, and the book is kept."""
    with LOCK:
        p = delete_plan(book, root)
        if p.folder is None:
            return [f"The folder {book.folder} isn't inside the audiobooks folder, so it was left alone."]
        problems = []
        for name, _ in p.files:
            try:
                (p.folder / name).unlink(missing_ok=True)
            except OSError as error:
                problems.append(f"{name}: {error.strerror or error}.")
        if problems:
            return problems
        top, folder = root.resolve(), p.folder
        while folder != top and top in folder.parents:
            try:
                folder.rmdir()                # (only when empty)
            except OSError:
                break
            folder = folder.parent
        from app import bookfeeds              # here, to avoid a circular import
        if (feed := bookfeeds.the_feed(session, book)) is not None:
            session.delete(feed)
        session.delete(book)
        session.flush()
        return []
