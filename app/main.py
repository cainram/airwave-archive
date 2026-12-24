"""Airwave Archive web app — Phase 7a: the library, episode details, series, artwork, bulk editing, search,
importing episode logs, and the upload inbox.

Run locally with:   uvicorn app.main:app --reload
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
from collections import Counter
from urllib.parse import quote, urlencode
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePath

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import (
    DB_FILENAME, InboxItem, FIRST_PARTS, MANUAL, WITH_PARTS, AudioFile, Book, BookFile, Episode, Feed,
    LibraryConversion, PodcastEpisode, PodcastShow, RenameBatch, ScanRun, make_engine, utcnow,
)
from app.episodes import (
    LONG_FIELDS, _clean, MONTHS, TEXT_FIELDS, TIME_PATTERN, TIME_ZONES, apply_confirmed, apply_edits,
    day_heading, format_air_date, format_air_span, format_air_time, format_time, has_standin_title,
    ordinal, read_date_text, read_form, standin_title,
)
from app.filenames import date_text, parse_filename
from app.parts import nearby_files, renumber, set_parts
from app import (airdates, audiobooks, bookfeeds, convert, converting, csvimport, deleting, export, feeds, genres, grouping,
                 joining, kinds, onthisday, rolling, settings, storage,
                 diskspace, inbox, inbox_checks, listening, podcast_downloads, podcast_schedule, podcastfeeds, podcasts, renaming,
                 tagwriting, zipimport)
from app.search import search, words_of
from app.bulk import BULK_FIELDS, apply_bulk, read_bulk_form, rename_series
from app.artwork import HASH_PATTERN, MAX_PICTURE_BYTES, CantFetch, art_path, fetch_picture, save_picture
from app.series import (
    LIBRARY_SORTS, MAX_ABOUT, SERIES_SORTS, about_of, about_row, all_series, episode_art,
    follow_rename, in_genre, library_order, most_played, one_series, read_source,
    recently_added, recently_added_by_genre, series_files, set_about, set_uploaded_picture,
    sort_key, source_name, wikipedia_search,
)
from app.scanner import format_bitrate, format_duration, format_size, forget_files, sync_library

APP_DIR = Path(__file__).parent

# Where the recordings live. Inside Docker this is /library (see compose.yaml).
LIBRARY_DIR = Path(os.environ.get("AIRWAVE_LIBRARY", "/library"))
# Where the app keeps its database. Inside Docker this is /data.
DATA_DIR = Path(os.environ.get("AIRWAVE_DATA", "data"))
# Where uploads wait before being added to the library. Inside Docker: /inbox.
INBOX_DIR = Path(os.environ.get("AIRWAVE_INBOX", "inbox"))
# Where audiobooks live, apart from the radio library. Inside Docker: /audiobooks.
AUDIOBOOKS_DIR = Path(os.environ.get("AIRWAVE_AUDIOBOOKS", "/audiobooks"))
# Downloaded podcast episodes, one folder per show. Inside Docker: /podcasts.
PODCASTS_DIR = Path(os.environ.get("AIRWAVE_PODCASTS", "/podcasts"))

PAGE_SIZE = 200  # files shown per page
REVIEW_LIMIT = 100  # file-name guesses shown at a time

# What kind of audio each file ending holds, so the browser knows how to play it.
AUDIO_TYPES = {
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".m4b": "audio/mp4",
    ".aac": "audio/aac", ".flac": "audio/flac", ".ogg": "audio/ogg",
    ".oga": "audio/ogg", ".opus": "audio/ogg", ".wav": "audio/wav",
    ".wma": "audio/x-ms-wma", ".aiff": "audio/aiff", ".aif": "audio/aiff",
}

app = FastAPI(title="Airwave Archive")
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


def time_ago(when: datetime | None) -> str:
    """A UTC time -> 'just now', '5 minutes ago', '2 days ago'."""
    if when is None:
        return "never"
    seconds = int((utcnow() - when).total_seconds())
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = seconds // size
            return f"{n} {unit}{'' if n == 1 else 's'} ago"
    return "just now"


def from_now(when: datetime | None) -> str:
    """A UTC time to come -> 'in about 10 minutes', 'in 4 hours', 'soon'."""
    if when is None:
        return ""
    seconds = int((when - utcnow()).total_seconds())
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = round(seconds / size)
            return f"in about {n} {unit}{'' if n == 1 else 's'}"
    return "soon"


def added_date(when: datetime | None) -> str:
    """A UTC time -> the day it was in the server's time zone, short and
    the American way: 'Nov 19, 2026'."""
    if when is None:
        return ""
    day = when.replace(tzinfo=timezone.utc).astimezone()
    return f"{day:%b} {day.day}, {day.year}"


# Plain names for tag codes. MP3 tags use short codes ("TIT2" = title);
# FLAC, Ogg, M4A, and WMA use their own names.
TAG_NAMES = {
    "TIT2": "Title", "TPE1": "Artist", "TPE2": "Album artist", "TALB": "Album",
    "TDRC": "Date", "TYER": "Year", "TCON": "Genre", "TRCK": "Track",
    "TPOS": "Disc", "TCOM": "Composer", "TENC": "Encoded by", "TSSE": "Encoder",
    "TCOP": "Copyright", "TPUB": "Publisher", "TLEN": "Length", "TIT1": "Grouping",
    "TIT3": "Subtitle", "COMM": "Comment", "USLT": "Lyrics", "TXXX": "Custom",
    "WXXX": "Web link", "WOAF": "Web link", "WOAR": "Web link", "WCOM": "Web link",
    "\xa9nam": "Title", "\xa9ART": "Artist", "aART": "Album artist",
    "\xa9alb": "Album", "\xa9day": "Date", "\xa9gen": "Genre", "trkn": "Track",
    "\xa9cmt": "Comment", "\xa9too": "Encoder", "desc": "Description",
    "title": "Title", "artist": "Artist", "album": "Album", "date": "Date",
    "genre": "Genre", "tracknumber": "Track", "comment": "Comment",
    "description": "Description", "encoder": "Encoder", "albumartist": "Album artist",
    "Author": "Artist", "WM/AlbumTitle": "Album", "WM/Year": "Date",
    "WM/Genre": "Genre", "WM/TrackNumber": "Track",
}


def tag_label(key: str) -> tuple[str, str]:
    """'TIT2' -> ('Title', 'TIT2'); 'COMM:ID3v1 Comment:eng' -> ('Comment', 'ID3v1 Comment')."""
    code, _, extra = key.partition(":")
    name = TAG_NAMES.get(code) or TAG_NAMES.get(code.lower())
    if name is None:
        return key, ""
    extra = extra.rsplit(":", 1)[0] if code == "COMM" else extra   # drop the language
    return name, extra or (code if code != name else "")


log = logging.getLogger(__name__)
templates = Jinja2Templates(directory=APP_DIR / "templates")


def _version() -> str:
    """A fingerprint of the files a browser keeps while you click around
    (stylesheet, scripts, and the page frame). It changes with every update
    that changes them."""
    digest = hashlib.sha1()
    for path in sorted([*(APP_DIR / "static").rglob("*"), APP_DIR / "templates" / "base.html"]):
        if path.is_file():
            digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()[:10]


VERSION = _version()
templates.env.globals["version"] = VERSION


def static_url(path: str) -> str:
    """The address of a stylesheet or script, with the version added, so a
    browser never uses a copy saved before an update."""
    return f"/static/{path}?v={VERSION}"


templates.env.globals["static_url"] = static_url
templates.env.filters["size"] = format_size
templates.env.filters["room"] = diskspace.size_text
templates.env.filters["duration"] = format_duration
templates.env.filters["bitrate"] = format_bitrate
templates.env.filters["ago"] = time_ago
templates.env.filters["from_now"] = from_now
templates.env.filters["added_date"] = added_date
templates.env.filters["feed_url"] = lambda feed: (
    f"/audiobooks/feeds/{feed.id}" if bookfeeds.is_it(feed)
    else f"/podcasts/feeds/{feed.id}" if podcastfeeds.is_it(feed) else f"/feeds/{feed.id}")
templates.env.filters["tag_label"] = tag_label
templates.env.filters["air_date"] = format_air_date


def display_title(f: AudioFile) -> str:
    """The best title we have: the episode's, then the file's tag, then its name."""
    return (f.episode and f.episode.title) or f.tag_title or f.name


templates.env.filters["display_title"] = display_title


def series_url(name: str | None) -> str:
    """The page of a series (no name: episodes without a series)."""
    return "/series/episodes" + (f"?name={quote(name, safe='')}" if name else "")


templates.env.filters["series_url"] = series_url


def book_list_url(start: str):
    """The page of one audiobook author, series or reader, by name."""
    return lambda name: f"/audiobooks/{start}?name={quote(name or '', safe='')}"


templates.env.filters["author_url"] = book_list_url("authors")
templates.env.filters["book_series_url"] = book_list_url("series")
templates.env.filters["reader_url"] = book_list_url("readers")


def genre_url(genre: str) -> str:
    """The page of a genre: its series as tiles."""
    return f"/genre?name={quote(genre, safe='')}"


templates.env.filters["genre_url"] = genre_url
templates.env.filters["book_genre_url"] = lambda genre: f"/audiobooks/genres?name={quote(genre, safe='')}"
templates.env.filters["progress"] = listening.progress
templates.env.filters["resume_point"] = listening.resume_point
templates.env.filters["listened_at"] = listening.listened_at
templates.env.filters["podcast_listened_at"] = podcasts.listened_at
templates.env.filters["time_left"] = listening.time_left
templates.env.filters["air_time"] = format_air_time
templates.env.filters["air_span"] = format_air_span
templates.env.filters["clock"] = format_time
templates.env.filters["ordinal"] = ordinal
templates.env.globals["day_heading"] = day_heading


def initials(name: str | None) -> str:
    """'The Campbell Playhouse' -> 'CP' (for a series without a picture)."""
    words = [w for w in (name or "?").split() if w.lower() not in ("the", "a", "an")]
    return "".join(w[0] for w in words[:2] if w[0].isalnum()).upper() or "?"


templates.env.filters["initials"] = initials
# A colour (hue on the colour wheel) that's always the same for a name.
templates.env.filters["hue"] = lambda name: sum(map(ord, name or "")) * 47 % 360
templates.env.filters["fromjson"] = lambda text: json.loads(text) if text else []

_engine: Engine | None = None


def _sync_inbox_folder(engine: Engine, folder: Path) -> None:
    with Session(engine) as session:
        for kind in inbox.INBOX_KINDS:
            inbox.sync_inbox(session, folder, kind)


@app.on_event("startup")
def settle_old_inbox() -> None:
    """Once there was one inbox: files left right in the inbox folder go
    into radio's (each kind has its own now)."""
    try:
        inbox.settle_old_inbox(INBOX_DIR)
    except OSError:
        log.exception("Couldn't move the old inbox's files into radio's")


@app.on_event("startup")
def clear_tag_leftovers() -> None:
    """Hidden copies left by tag writing that a restart stopped (in the
    background: it looks through every library folder)."""
    threading.Thread(target=tagwriting.clear_leftovers, args=(LIBRARY_DIR,), daemon=True).start()


@app.on_event("startup")
def clear_join_leftovers() -> None:
    """Half-made joined files that a restart stopped (in the background)."""
    threading.Thread(target=joining.clear_leftovers, args=(LIBRARY_DIR,), daemon=True).start()


@app.on_event("startup")
def finish_renaming() -> None:
    """A rename that a restart interrupted: bring the app's records in
    line with where the files really are, before anything scans."""
    if LIBRARY_DIR.is_dir():
        with Session(get_engine()) as session:
            renaming.finish_interrupted(session, LIBRARY_DIR)


@app.on_event("startup")
def tidy_chapter_titles() -> None:
    """Once: chapter titles of books filed before titles lost their
    numbers ("01 - Kidnapped" -> "Kidnapped")."""
    with Session(get_engine()) as session:
        if settings.get(session, "chapter_titles_tidied"):
            return
        audiobooks.tidy_chapter_titles(session)
        settings.put(session, "chapter_titles_tidied", "1")
        session.commit()


@app.on_event("startup")
def start_book_feeds() -> None:
    """Start making the files of book feeds in the background
    (app/bookfeeds.py; not without ffmpeg)."""
    bookfeeds.start(get_engine)


@app.on_event("startup")
def make_folders() -> None:
    """Make any of the app's folders that are missing (in Docker they're all
    inside one folder, /srv/airwave, so new ones like podcasts/ need no
    step by hand), and hold uploads that are arriving on the same disk
    (TMPDIR in compose.yaml), not the system disk."""
    for folder in (LIBRARY_DIR, DATA_DIR, INBOX_DIR, AUDIOBOOKS_DIR, PODCASTS_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.warning("Couldn't make the folder %s", folder)
    try:
        with Session(get_engine()) as session:
            diskspace.spare_bytes(session)    # (the background helpers' copy of "Keep free")
    except Exception:   # noqa: BLE001
        log.exception("Couldn't read the Keep free setting")
    holding = os.environ.get("TMPDIR")
    if holding:
        try:
            Path(holding).mkdir(parents=True, exist_ok=True)
            tempfile.tempdir = holding   # (in case the system's was looked up already)
        except OSError:
            log.warning("Couldn't make %s: uploads are held in the system's temporary folder", holding)


@app.on_event("startup")
def start_podcast_downloads() -> None:
    """Start the helper that downloads podcast episodes, one at a time
    (app/podcast_downloads.py)."""
    podcast_downloads.start(get_engine, lambda: PODCASTS_DIR)
    podcast_schedule.start(get_engine, art_dir)


@app.on_event("startup")
def start_converting() -> None:
    """Start the helpers that convert files in the background, several at
    once on a machine with several cores (app/converting.py). They aren't
    started when there's no ffmpeg."""
    if convert.available():
        converting.start(get_engine, lambda: INBOX_DIR, _sync_inbox_folder,
                         get_library=lambda: LIBRARY_DIR, get_art_dir=art_dir)


def get_engine() -> Engine:
    """Open the database the first time it's needed."""
    global _engine
    if _engine is None:
        _engine = make_engine(DATA_DIR / DB_FILENAME)
    return _engine


def inbox_waiting(kind: str = "radio") -> int:
    """How many files are waiting in a kind's inbox (for the red number on
    the menu's Inbox link)."""
    if kind not in inbox.INBOX_KINDS:
        return 0
    try:
        with Session(get_engine()) as session:
            return len(inbox.waiting(session, kind))
    except Exception:          # never let the menu stop a page from showing
        log.exception("Couldn't count the inbox")
        return 0


def kind_order() -> tuple[list[str], list[str]]:
    """The kinds of media in the order set in Settings: all of them, and
    the ones ticked to show."""
    try:
        with Session(get_engine()) as session:
            return kinds.order(session), kinds.shown(session)
    except Exception:          # never let the top bar stop a page from showing
        log.exception("Couldn't read the order of the kinds")
        return list(kinds.DEFAULT_ORDER), list(kinds.DEFAULT_ORDER)


def landing_kind(request: Request) -> str:
    """The kind "/" opens on: the one this browser used last, else the
    first shown in the Settings order."""
    return kinds.landing(kind_order()[1], request.cookies.get(kinds.KIND_COOKIE))


# Mobile version (owner's choice, 2026-11-15): on a phone the app is for
# listening, not for managing the library, so the tools that change the
# library aren't shown. A phone is recognised by how its browser describes
# itself ("Mobi" is in every phone browser's description, and not in an
# iPad's, which gets the desktop version). The footer's "Desktop version" /
# "Mobile version" link overrides that, remembered in a cookie.
VIEW_COOKIE = "airwave-view"


# Pages for managing the library: the mobile version shows a note instead
# ("use a computer"). Nothing on a phone leads to them; this covers old
# bookmarks and the like.
MANAGING_PAGES = {
    "inbox.html", "library.html", "advanced.html", "settings.html", "advanced_export.html", "advanced_join.html", "advanced_join_preview.html", "joining.html", "feed_on_this_day_form.html", "import.html", "import_preview.html",
    "review.html", "groups_suggested.html", "edit.html", "bulk_edit.html", "export.html",
    "delete.html", "deleted.html", "write_tags.html", "tags_writing.html", "tags_written.html",
    "organize.html", "organized.html", "organize_history.html", "renaming.html",
    "library_convert.html", "rename.html", "series_picture.html", "series_genres.html",
    "series_about.html",
    "parts.html", "feed_form.html", "feed_picture.html", "feed_new_link.html",
    "feed_delete.html", "feed_add.html", "feed_all_at_once.html",
    "podcast_add.html", "podcast_remove.html",
    "book_inbox.html", "book_edit.html", "book_cover.html", "author_picture.html", "author_rename.html",
    "book_delete.html", "book_feed_picks.html", "book_about.html", "books_advanced.html",
    "podcasts_advanced.html",
    "help.html", "help_podcasts.html",
}


def is_mobile(request: Request) -> bool:
    chosen = request.cookies.get(VIEW_COOKIE)
    if chosen in ("mobile", "desktop"):
        return chosen == "mobile"
    return "Mobi" in request.headers.get("user-agent", "")


def disk_warning():
    """The disk-space warning for the top of the page, if there is one."""
    try:
        with Session(get_engine()) as session:
            return diskspace.warning(session, [LIBRARY_DIR, AUDIOBOOKS_DIR, PODCASTS_DIR, INBOX_DIR, DATA_DIR])
    except Exception:   # noqa: BLE001 (never let this stop a page)
        log.exception("Couldn't look at the disk")
        return None


@app.post("/disk-warning/dismiss", response_class=HTMLResponse)
def dismiss_disk_warning(request: Request, step: int = Form(0)):
    """Hide the disk-space warning until the disk gets fuller still."""
    with Session(get_engine()) as session:
        diskspace.dismiss(session, step)
        session.commit()
    if "HX-Request" in request.headers:
        return HTMLResponse("")
    from urllib.parse import urlsplit
    came_from = urlsplit(request.headers.get("referer", ""))
    back = came_from.path + (f"?{came_from.query}" if came_from.query else "")
    return RedirectResponse(safe_back(back) if came_from.path else "/", status_code=303)


@app.exception_handler(diskspace.NoRoom)
def no_room(request: Request, error: diskspace.NoRoom):
    """Not enough room for something: say so plainly (400, so the page
    shows it, as htmx shows forms with a mistake)."""
    return disk_full_page(request, str(error))


@app.exception_handler(OSError)
@app.exception_handler(OperationalError)
def maybe_disk_full(request: Request, error: Exception):
    """The disk filled up while something was being saved (another
    program may have written to it): say what happened, not "Internal
    Server Error". Any other error is left as it was."""
    if not diskspace.is_disk_full(error):
        raise error
    log.warning("The disk is full: %s", error)
    return disk_full_page(request, "The disk filled up while this was being saved, so it wasn't saved. "
                                   "Free up some space and try again.")


def disk_full_page(request: Request, message: str):
    from urllib.parse import urlsplit
    came_from = urlsplit(request.headers.get("referer", ""))
    back = safe_back(came_from.path + (f"?{came_from.query}" if came_from.query else "")) if came_from.path else "/"
    return render(request, "disk_full.html", {"message": message, "back": back, "disk_warning": None},
                  status_code=400)


def render(request: Request, template: str, context: dict, status_code: int = 200):
    """Send a page. When htmx asks (a click inside the app), send only the
    title and the middle of the page, so the player bar isn't replaced."""
    from_htmx = ("HX-Request" in request.headers
                 or "HX-History-Restore-Request" in request.headers)
    if from_htmx and request.headers.get("X-Airwave-Version", VERSION) != VERSION:
        # The tab was opened before the app was updated: it still has the
        # old stylesheet and scripts. Ask it to load the whole page it was
        # going to afresh (or, after sending a form, the page it's on).
        if request.method == "GET":
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return Response(headers={"HX-Redirect": target, "Vary": "HX-Request"})
        return Response(headers={"HX-Refresh": "true", "Vary": "HX-Request"})
    context["layout"] = "_partial.html" if from_htmx else "base.html"
    context.setdefault("mobile", is_mobile(request))
    # Which kind of media this page is in (radio, audiobooks, podcasts):
    # it picks the menu and what the drop-down shows. A shared page (feeds,
    # the inbox, Settings…) stays in the kind this browser used last.
    order, shown = kind_order()
    remembered = request.cookies.get(kinds.KIND_COOKIE)
    page_kind = context.get("kind") or kinds.for_path(request.url.path)
    context["kind"] = page_kind or kinds.landing(shown, remembered)
    context["kind_list"] = [kinds.KINDS[name] for name in order]
    context["kinds_shown"] = shown
    context["switch_list"] = [kinds.KINDS[name] for name in kinds.switch_list(shown, context["kind"])]
    context.setdefault("inbox_waiting", inbox_waiting(context["kind"]))
    if "disk_warning" not in context:
        context["disk_warning"] = None if context["mobile"] else disk_warning()
    if context["mobile"] and template in MANAGING_PAGES:
        template, status_code = "desktop_only.html", 200
        from urllib.parse import urlsplit
        came_from = urlsplit(request.headers.get("referer", ""))
        back = safe_back(came_from.path + (f"?{came_from.query}" if came_from.query else ""))
        context["back"] = back if came_from.path and came_from.path != request.url.path else "/"
    response = templates.TemplateResponse(request, template, context, status_code=status_code)
    if page_kind and page_kind != remembered:
        response.set_cookie(kinds.KIND_COOKIE, page_kind, max_age=kinds.COOKIE_YEARS * 365 * 24 * 3600,
                            samesite="lax", httponly=True)
    # Tell browsers the full and partial versions are different pages (and
    # the mobile and desktop versions).
    response.headers["Vary"] = "HX-Request, HX-History-Restore-Request, User-Agent, Cookie"
    return response


def get_file(file_id: int) -> AudioFile:
    with Session(get_engine()) as session:
        row = session.get(AudioFile, file_id, options=[WITH_PARTS])
    if row is None:
        raise HTTPException(status_code=404, detail="No such file in the library")
    return row


# Pages such as the inbox have a few boxes per file, so a big batch sends
# thousands of fields (700 inbox files = 2,800). The web framework's own
# limit is 1,000 fields and 1,000 files, meant for public sites; this app
# runs in one household, so the limits are far higher.
FORM_LIMIT = 1_000_000


async def read_request_form(request: Request):
    """What a page sent (its boxes and uploaded files), without the
    framework's low limits on how many there may be."""
    return await request.form(max_fields=FORM_LIMIT, max_files=FORM_LIMIT)


@app.get("/view")
def choose_view(request: Request, to: str = ""):
    """The footer's "Desktop version" / "Mobile version" link: remember the
    choice in this browser and show the same page again, whole."""
    from urllib.parse import urlsplit
    came_from = urlsplit(request.headers.get("referer", ""))
    back = safe_back(came_from.path + (f"?{came_from.query}" if came_from.query else ""))
    response = RedirectResponse(back if back != "/view" else "/", status_code=303)
    if to in ("mobile", "desktop"):
        response.set_cookie(VIEW_COOKIE, to, max_age=10 * 365 * 24 * 3600, samesite="lax")
    return response


def go_to(request: Request, path: str) -> Response:
    """Send the browser to another page. For htmx, load just the middle of
    that page so the player bar keeps playing."""
    if "HX-Request" in request.headers:
        return Response(headers={"HX-Location": f'{{"path": "{path}", "target": "#content"}}'})
    # "303" means "go look at this page now".
    return RedirectResponse(path, status_code=303)


def art_dir() -> Path:
    """Where the app keeps its copies of pictures: next to the database."""
    return Path(get_engine().url.database).parent / "artwork"


def upload_dir() -> Path:
    """Where pictures uploaded by the owner are kept. Unlike ``artwork``,
    a scan can't make these again, so they belong in backups."""
    return Path(get_engine().url.database).parent / "uploaded-artwork"


onthisday.picture_folder = upload_dir    # the "On this day" feed's own picture is kept there
# A book feed's file is made from the book's files, kept in the data folder.
bookfeeds.books_folder = lambda: AUDIOBOOKS_DIR
bookfeeds.made_folder = lambda: Path(get_engine().url.database).parent / "book-feeds"
bookfeeds.picture_path = lambda art_hash: next(
    (p for p in (art_path(art_dir(), art_hash), art_path(upload_dir(), art_hash)) if p.is_file()), None)


def run_scan() -> ScanRun:
    return sync_library(get_engine(), LIBRARY_DIR, art_dir())   # one at a time (LIBRARY_LOCK)


def last_scan_or_scan() -> ScanRun:
    """The latest scan. On the very first visit there's none yet: scan
    straight away, so the first page you open isn't empty."""
    with Session(get_engine()) as session:
        last_scan = session.scalars(select(ScanRun).order_by(ScanRun.id.desc()).limit(1)).first()
    return last_scan or run_scan()


def read_sort(path: str, sorts: dict[str, bool], sort: str, direction: str) -> dict:
    """The order a table is in, from the address (?sort=added&dir=asc), and
    the links of its column headings. The first of `sorts` is the default
    (every fresh visit starts there); each sort starts in its own direction
    (sorts[name]: True = Z to A, or newest first), and clicking the column
    in use turns it around."""
    by = sort if sort in sorts else next(iter(sorts))
    reverse = {"asc": False, "desc": True}.get(direction, sorts[by])

    def link(name: str) -> str:
        flip = not reverse if name == by else sorts[name]
        query = [*([("sort", name)] if name != next(iter(sorts)) else []),
                 *([("dir", "desc" if flip else "asc")] if flip != sorts[name] else [])]
        return path + (("&" if "?" in path else "?") + urlencode(query) if query else "")

    query = urlencode([*([("sort", by)] if by != next(iter(sorts)) else []),
                       *([("dir", "desc" if reverse else "asc")] if reverse != sorts[by] else [])])
    return {"by": by, "reverse": reverse, "links": {name: link(name) for name in sorts},
            "query": query}


@app.get("/library", response_class=HTMLResponse)
def library_page(request: Request, page: int = 1, sort: str = "", dir: str = ""):
    """Every file, series by series (or by title, or newest added first)."""
    sorting = read_sort("/library", LIBRARY_SORTS, sort, dir)
    here = "/library" + ("?" + sorting["query"] if sorting["query"] else "")
    engine = get_engine()
    last_scan = last_scan_or_scan()

    with Session(engine) as session:
        present = AudioFile.missing.is_(False)
        count, total_bytes, total_seconds, unreadable, missing = session.execute(select(
            func.count(AudioFile.id),
            func.sum(AudioFile.size_bytes).filter(present),
            func.sum(AudioFile.duration_seconds).filter(present),
            func.count(AudioFile.id).filter(present, AudioFile.duration_seconds.is_(None)),
            func.count(AudioFile.id).filter(AudioFile.missing.is_(True)),
        )).one()
        # Episodes made of several files take one row.
        rows = session.scalar(select(func.count(AudioFile.id)).where(FIRST_PARTS))
        pages = max(1, -(-rows // PAGE_SIZE))   # round up
        page = min(max(1, page), pages)
        files = session.scalars(
            select(AudioFile)
            .outerjoin(Episode, AudioFile.episode_id == Episode.id)
            .where(FIRST_PARTS)
            .options(WITH_PARTS)
            .order_by(*library_order(sorting["by"], sorting["reverse"]))
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        ).unique().all()
        new_groups = grouping.unseen(session)
        convert_info = library_convert_info(session)

    return render(request, "library.html", {
        "files": files,
        "new_groups": new_groups,
        **convert_info,
        "count": count,
        "rows": rows,
        "sorting": sorting,
        "pager_url": here + ("&" if "?" in here else "?") + "page=",
        "missing": missing,
        "total_bytes": total_bytes or 0,
        "total_seconds": total_seconds or 0,
        "unreadable": unreadable,
        "page": page,
        "pages": pages,
        "first_index": (page - 1) * PAGE_SIZE + 1,
        "scan": last_scan,
        "library_dir": LIBRARY_DIR,
        "library_exists": LIBRARY_DIR.is_dir(),
    })


def library_convert_info(session: Session) -> dict:
    """For the Library page: library files in formats that need converting
    (not yet asked for), and the ones converting now or that failed."""
    jobs = {job.file_id: job for job in session.scalars(select(LibraryConversion))}
    odd = converting.odd_library_files(session)
    return {
        "to_convert": sum(1 for f in odd if f.id not in jobs or jobs[f.id].status == converting.CANCELLED),
        "convert_busy": [(f, jobs[f.id]) for f in odd if f.id in jobs and jobs[f.id].status in converting.BUSY],
        "convert_failed": sum(1 for job in jobs.values() if job.status == converting.FAILED),
        "can_convert": convert.available(),
    }


@app.get("/library/converting", response_class=HTMLResponse)
def library_converting(request: Request):
    """The converting box on the Library page, asked for every few seconds
    while library files are converting."""
    with Session(get_engine()) as session:
        info = library_convert_info(session)
        session.expunge_all()
    return templates.TemplateResponse(request, "_library_converting.html", {**info, "finished": True})


@app.get("/library/convert", response_class=HTMLResponse)
def library_convert_page(request: Request):
    """Advanced: the confirmation page for converting library files in
    formats that don't play well. Each original is deleted once its new
    file is checked (owner's choice, 2026-11-08)."""
    with Session(get_engine(), expire_on_commit=False) as session:
        jobs = {job.file_id: job for job in session.scalars(select(LibraryConversion))}
        rows = []
        for f in converting.odd_library_files(session):
            plan = converting.plan_library_file(f, LIBRARY_DIR)
            job = jobs.get(f.id)
            rows.append({"f": f, "plan": plan, "job": job,
                         "becomes": f.name[:-len(PurePath(f.name).suffix)] + plan.extension
                         if plan and plan.ok else None})
        session.commit()      # keep any plans just worked out
        for row in rows:
            row["title"] = display_title(row["f"])
        session.expunge_all()
    return render(request, "library_convert.html", {
        "rows": rows, "can_convert": convert.available(),
        "ready": sum(1 for r in rows if r["plan"] and r["plan"].ok
                     and not (r["job"] and r["job"].status in converting.BUSY)),
    })


@app.post("/library/convert")
async def library_convert_start(request: Request):
    """Queue the ticked library files for converting."""
    form = await read_request_form(request)
    ids = [int(value) for value in form.getlist("ids") if str(value).isdigit()]
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the page first")
    with Session(get_engine()) as session:
        files = session.scalars(select(AudioFile).where(AudioFile.id.in_(ids))).all() if ids else []
        queued = converting.queue_library(session, list(files))
        session.commit()
    return go_to(request, f"/series?convert_queued={queued}")


@app.post("/library/convert/cancel")
def library_convert_cancel(request: Request):
    with Session(get_engine()) as session:
        stopped = converting.cancel_library(session)
        session.commit()
    return go_to(request, f"/series?convert_cancelled={stopped}")


@app.post("/rescan")
async def rescan(request: Request):
    """Scan the library now, then back to the page it was asked from."""
    form = await read_request_form(request)
    run_scan()
    return go_to(request, safe_back(form.get("back") or "/series"))


@app.get("/files/{file_id}", response_class=HTMLResponse)
def file_page(request: Request, file_id: int):
    f = get_file(file_id)
    with Session(get_engine()) as session:
        art = episode_art(session, f)
    return render(request, "file.html", {"f": f, "art": art})


def _typed_date(values: dict) -> tuple:
    """The (year, month, day) in an edit form's values (numbers, or what was
    typed), with None for anything unknown or unreadable."""
    def number(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return tuple(number(values.get(part)) for part in ("air_year", "air_month", "air_day"))


def render_edit_form(request: Request, f: AudioFile, values: dict, errors: dict | None = None):
    return render(request, "edit.html", {
        "f": f, "v": values, "errors": errors or {},
        "sources": f.episode.sources if f.episode else {},
        "title_hint": standin_title(values.get("episode_number"), *_typed_date(values)),
        "text_fields": TEXT_FIELDS, "long_fields": LONG_FIELDS,
        "months": MONTHS, "time_zones": TIME_ZONES,
    })


@app.get("/files/{file_id}/edit", response_class=HTMLResponse)
def edit_page(request: Request, file_id: int):
    f = get_file(file_id)
    ep = f.episode
    values = {name: getattr(ep, name) if ep else None
              for name in [*TEXT_FIELDS, "air_year", "air_month", "air_day",
                           "air_time", "air_timezone"]}
    if ep is not None and has_standin_title(ep):
        values["title"] = None   # shown as a hint, so saving doesn't make it a real title
    return render_edit_form(request, f, values)


@app.post("/files/{file_id}/edit", response_class=HTMLResponse)
async def save_edit(request: Request, file_id: int):
    f = get_file(file_id)
    values, errors = read_form(await read_request_form(request))
    if errors:
        # Show the form again with what was typed, and what needs fixing.
        form = await read_request_form(request)
        typed = {name: form.get(name, "") for name in values}
        return render_edit_form(request, f, typed, errors)
    with Session(get_engine()) as session:
        row = session.get(AudioFile, file_id)
        if row.episode is None:
            now = utcnow()
            row.episode = Episode(created_at=now, updated_at=now)
        old_series = row.episode.series
        apply_edits(row.episode, values)
        follow_rename(session, old_series, row.episode.series)
        session.commit()
    return go_to(request, f"/files/{file_id}")


@app.post("/files/{file_id}/forget")
def forget(request: Request, file_id: int):
    """Remove a *missing* file and its details from the database. Files that
    are still in the library can't be forgotten (they'd come back next scan)."""
    f = get_file(file_id)
    if not f.missing:
        raise HTTPException(status_code=400, detail="Only missing files can be forgotten")
    with Session(get_engine()) as session:
        episode_id = session.get(AudioFile, file_id).episode_id
        forget_files(session, [file_id])
        session.expire_all()
        if episode_id is not None and (episode := session.get(Episode, episode_id)):
            renumber(episode)   # the other parts, if it was one of several
        session.commit()
    return go_to(request, "/library")


# ------------------------------------------------------------------ series


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    """The front page: the home page of the kind of media this browser
    used last (or, in a new browser, the first in the Settings order)."""
    kind = landing_kind(request)
    if kind == "audiobooks":
        return audiobooks_home(request)
    if kind == "podcasts":
        return podcasts_home(request)
    return radio_home(request)


# ------------------------------------------------------------------ podcasts


@app.get("/podcasts", response_class=HTMLResponse)
def podcasts_home(request: Request):
    """Podcasts' home page: Continue listening, New episodes and what's
    downloading (the shows themselves are on Shows)."""
    with Session(get_engine()) as session:
        any_shows = session.scalar(select(PodcastShow.id).limit(1)) is not None
        everything = podcast_downloads.overall(session)
        listening_rows = podcast_rows(session)
        session.expunge_all()
    return render(request, "podcasts_home.html", {"kind": "podcasts", "any_shows": any_shows, "page": "home",
                                                  **everything, **listening_rows})


@app.get("/podcasts/shows", response_class=HTMLResponse)
def podcasts_shows(request: Request, removed: str = ""):
    """Podcasts' Shows page: the shows subscribed to, and "Add a show"."""
    with Session(get_engine()) as session:
        rows = podcasts.shows(session)
        everything = podcast_downloads.overall(session)
        session.expunge_all()
    return render(request, "podcasts_shows.html", {"kind": "podcasts", "rows": rows, "removed": removed,
                                                   "page": "shows", **everything})


def podcast_rows(session: Session) -> dict:
    """The Podcasts home page's Continue listening and New episodes, and a
    short signature of what they hold (so the downloads box knows when a
    finished download changes them)."""
    unfinished = podcasts.continue_listening(session)
    fresh = podcasts.new_episodes(session)
    for e in [e for e, _ in unfinished] + fresh:
        e.show, e.listening      # loaded before the session closes
    signature = (",".join(str(e.id) for e, _ in unfinished) + "|"
                 + ",".join(str(e.id) for e in fresh))
    return {"unfinished": unfinished, "fresh": fresh, "rows_signature": signature}


@app.post("/podcasts/downloads/{action}", response_class=HTMLResponse)
def podcasts_pause(request: Request, action: str, back: str = Form("/podcasts")):
    """Pause all downloading (the line stays; nothing downloads until
    Resume), or resume it."""
    if action not in ("pause", "resume"):
        raise HTTPException(status_code=404, detail="No such action")
    with Session(get_engine()) as session:
        (podcast_downloads.pause if action == "pause" else podcast_downloads.resume)(session)
        session.commit()
    podcast_downloads.wake()
    return go_to(request, safe_back(back))


@app.get("/podcasts/downloads", response_class=HTMLResponse)
def podcasts_downloads_box(request: Request, rows: str | None = None, page: str = "home"):
    """The downloads box of Podcasts' Home and Shows pages (every 2 seconds
    while anything's on its way), with the Shows page's tiles' tags, or the
    home page's Continue listening and New episodes rows when a finished
    download changed them (``rows`` is what the page has)."""
    with Session(get_engine()) as session:
        everything = podcast_downloads.overall(session)
        show_ids = list(session.scalars(select(PodcastShow.id)))
        listening_rows = podcast_rows(session)
        session.expunge_all()
    return templates.TemplateResponse(request, "_podcasts_overall.html", {
        **everything, **listening_rows, "show_ids": show_ids if page == "shows" else [], "polled": True,
        "page": "shows" if page == "shows" else "home",
        "rows_changed": rows is not None and rows != listening_rows["rows_signature"],
        "mobile": is_mobile(request)})


@app.get("/podcasts/add", response_class=HTMLResponse)
def podcast_add_form(request: Request, find: str = ""):
    """Add a show: search the podcast directories by name (``find``: the
    app goes online only when Search is pressed): Apple's, and Podcast
    Index's too when Settings has its key. Or paste a feed's address."""
    find = " ".join(find.split())
    found, problems, subscribed, asked = None, [], {}, []
    with Session(get_engine()) as session:
        key, secret = settings.get(session, podcasts.INDEX_KEY), settings.get(session, podcasts.INDEX_SECRET)
    if find:
        answer = podcasts.find_shows(find, key, secret)
        found, problems, asked = answer.shows, answer.problems, answer.asked
        if found:
            with Session(get_engine()) as session:
                feeds = [d.feed_url for d in found]
                subscribed = dict(session.execute(
                    select(PodcastShow.feed_url, PodcastShow.id).where(PodcastShow.feed_url.in_(feeds))).all())
    return render(request, "podcast_add.html", {"kind": "podcasts", "address": "", "problem": None,
                                                "problems": problems, "asked": asked, "find": find,
                                                "found": found, "subscribed": subscribed,
                                                "has_index": bool(key and secret)})


@app.post("/podcasts/add", response_class=HTMLResponse)
def podcast_add(request: Request, address: str = Form(""), find: str = Form("")):
    """Subscribe: fetch the show's feed (the app goes to the internet only
    now) and keep what it says. Nothing is downloaded yet."""
    if not address.strip():
        problem = "Paste the show's feed address first."
    else:
        try:
            with Session(get_engine()) as session:
                show, (is_new, new) = podcasts.subscribe(session, address, art_dir())
                session.flush()
                podcast_downloads.queue_new(session, show, [e.id for e in new])
                session.commit()
                podcast_downloads.wake()
                show_id = show.id
            return go_to(request, f"/podcasts/shows/{show_id}?{'added' if is_new else 'already'}=1")
        except podcasts.CantFetch as error:
            problem = str(error)
    return render(request, "podcast_add.html", {"kind": "podcasts", "address": address, "problem": problem,
                                                "find": find.strip(), "found": None, "subscribed": {},
                                                "problems": [], "asked": [], "has_index": False},
                  status_code=400)


def get_show(session: Session, show_id: int) -> PodcastShow:
    show = session.get(PodcastShow, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="No such show")
    return show


def podcast_downloads_status(session: Session, show: PodcastShow) -> dict:
    """What the show page's downloads box shows."""
    return {"show": show, **podcast_downloads.show_situation(session, show),
            "counts": podcast_counts(podcasts.episodes_of(session, show))}


def podcast_counts(episodes) -> dict:
    """How many of a show's episodes are downloaded, for its details line:
    of those the feed lists now (with audio), plus any downloaded before
    the feed dropped them, and any that couldn't be downloaded."""
    done = [e for e in episodes if e.download_status == podcast_downloads.DONE]
    return {"listed": sum(1 for e in episodes if e.in_feed and e.audio_url),
            "done": sum(1 for e in done if e.in_feed),
            "gone_done": sum(1 for e in done if not e.in_feed),
            "failed": sum(1 for e in episodes if e.download_status == podcast_downloads.FAILED),
            "bytes": sum(e.file_bytes or 0 for e in done)}


@app.get("/podcasts/shows/{show_id}", response_class=HTMLResponse)
def podcast_show(request: Request, show_id: int, added: int = 0, already: int = 0,
                 checked: int | None = None, queued: int | None = None):
    """A show: its picture and description, then every episode its feed
    has listed, newest first, with Download or Play."""
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        episodes = podcasts.episodes_of(session, show)
        status = podcast_downloads_status(session, show)
        next_check = podcast_schedule.next_check(session, show)
        feed = podcastfeeds.the_feed(session, show)
        session.expunge_all()
    dated = [e.published_at for e in episodes if e.published_at]
    not_yet = [e for e in episodes if e.audio_url and not podcast_downloads.wanted(e)]
    done = [e for e in episodes if e.download_status == podcast_downloads.DONE]
    return render(request, "podcast_show.html", {
        "kind": "podcasts", "show": show, "episodes": episodes, "feed": feed,
        "first": min(dated) if dated else None, "last": max(dated) if dated else None,
        "seconds": sum(e.duration_seconds or 0 for e in episodes),
        "gone": sum(1 for e in episodes if not e.in_feed),
        "not_yet": len(not_yet), "not_yet_bytes": sum(podcast_downloads.guessed_bytes(e) for e in not_yet),
        "done": len(done), "done_bytes": sum(e.file_bytes or 0 for e in done),
        "all_bytes": sum(podcast_downloads.guessed_bytes(e) for e in episodes if e.audio_url),
        "free": podcast_downloads.room(PODCASTS_DIR),
        "folder_problem": podcast_downloads.folder_problem(PODCASTS_DIR), "podcasts_dir": PODCASTS_DIR,
        "next_check": next_check,
        "moved_recently": show.moved_at is not None and utcnow() - show.moved_at < timedelta(days=30),
        "added": added, "already": already, "checked": checked, "queued": queued, **status})


@app.get("/podcasts/shows/{show_id}/downloads", response_class=HTMLResponse)
def podcast_show_downloads(request: Request, show_id: int, watch: str = ""):
    """The show page's downloads box, asked for every 2 seconds while
    episodes are waiting or downloading (htmx swaps it in place). It
    brings along the rows of the episodes it was watching that have
    changed (done, failed, stopped), and the one downloading (its
    progress), so the list keeps up by itself."""
    watched = {int(i) for i in watch.split(",") if i.strip().isdigit()}
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        status = podcast_downloads_status(session, show)
        busy_ids = {e.id for e in status["busy"]}
        changed = [e for e in podcasts.episodes_of(session, show)
                   if (e.id in watched and e.id not in busy_ids) or e is status["now"]]
        session.expunge_all()
    return templates.TemplateResponse(request, "_podcast_downloads.html", {
        **status, "changed": changed, "mobile": False, "send_counts": True,
        "finished": len(watched) if watched and not status["busy"] else 0})


@app.post("/podcasts/shows/{show_id}/keep", response_class=HTMLResponse)
def podcast_keep(request: Request, show_id: int, keep: str = Form("")):
    """The owner's choice for a show: keep everything (download every
    episode), or only new episodes from now on."""
    if keep not in ("all", "new"):
        raise HTTPException(status_code=400, detail="Keep what?")
    with Session(get_engine()) as session:
        n = podcast_downloads.choose(session, get_show(session, show_id), keep)
        session.commit()
    podcast_downloads.wake()
    return go_to(request, f"/podcasts/shows/{show_id}?queued={n}")


@app.post("/podcasts/shows/{show_id}/download-all", response_class=HTMLResponse)
def podcast_download_all(request: Request, show_id: int):
    """Download every episode not downloaded yet (the back episodes of a
    show kept from "now on", say)."""
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        n = podcast_downloads.queue(podcasts.episodes_of(session, show))
        session.commit()
    podcast_downloads.wake()
    return go_to(request, f"/podcasts/shows/{show_id}?queued={n}")


@app.post("/podcasts/shows/{show_id}/stop-downloads", response_class=HTMLResponse)
def podcast_stop_downloads(request: Request, show_id: int):
    """Stop: episodes waiting to download (and the one downloading) don't."""
    with Session(get_engine()) as session:
        podcast_downloads.cancel(podcasts.episodes_of(session, get_show(session, show_id)))
        session.commit()
    return go_to(request, f"/podcasts/shows/{show_id}")


def get_podcast_episode(session: Session, episode_id: int) -> PodcastEpisode:
    episode = session.get(PodcastEpisode, episode_id)
    if episode is None:
        raise HTTPException(status_code=404, detail="No such episode")
    return episode


@app.post("/podcasts/episodes/{episode_id}/{action}", response_class=HTMLResponse)
def podcast_episode_action(request: Request, episode_id: int, action: str, where: str = Form("")):
    """One episode's Download, Cancel, Try again, or Played / Not played.
    From the page (htmx), the answer is just that episode's row, and the
    downloads box, so nothing else moves (from search results, just the
    row, as search shows it)."""
    with Session(get_engine()) as session:
        episode = get_podcast_episode(session, episode_id)
        show_id = episode.show_id
        if action == "download":
            podcast_downloads.queue([episode], front=True)
        elif action == "cancel":
            podcast_downloads.cancel([episode])
        elif action == "retry":
            podcast_downloads.retry([episode])
        elif action in ("played", "not-played"):
            podcasts.mark_played(session, episode, action == "played")
        else:
            raise HTTPException(status_code=404, detail="No such action")
        session.commit()
    podcast_downloads.wake()
    if "HX-Request" not in request.headers:
        return go_to(request, f"/podcasts/shows/{show_id}#episode-{episode_id}")
    if where == "search":
        return podcast_search_row(request, episode_id)
    with Session(get_engine()) as session:
        episode = get_podcast_episode(session, episode_id)
        show = episode.show
        status = podcast_downloads_status(session, show)
        session.expunge_all()
    row = templates.get_template("_podcast_episode.html").render(
        {"e": episode, "show": show, "mobile": False, "request": request})
    box = templates.get_template("_podcast_downloads.html").render(
        {**status, "oob": True, "finished": 0, "send_counts": True, "request": request})
    return HTMLResponse(row + box)


@app.get("/podcasts/episodes/{episode_id}/row", response_class=HTMLResponse)
def podcast_search_row(request: Request, episode_id: int):
    """One episode's row as search results show it (asked for again every
    2 seconds while it's waiting or downloading)."""
    with Session(get_engine()) as session:
        episode = get_podcast_episode(session, episode_id)
        episode.show, episode.listening
        session.expunge_all()
    return templates.TemplateResponse(request, "_podcast_episode.html", {
        "e": episode, "show": episode.show, "searching": True, "mobile": is_mobile(request)})


@app.get("/podcasts/search", response_class=HTMLResponse)
def podcast_search_page(request: Request, q: str = ""):
    """Podcasts' search: shows, and episodes by their titles and show
    notes (never radio's or audiobooks')."""
    q = q.strip()[:200]
    with Session(get_engine()) as session:
        found = podcasts.search(session, q) if q else None
        for e in found.episodes if found else []:
            e.show, e.listening
        session.expunge_all()
    return render(request, "podcast_search.html", {"q": q, "found": found, "kind": "podcasts"})


@app.get("/podcasts/episodes/{episode_id}/audio")
def podcast_audio(episode_id: int):
    """Play a downloaded episode (only files the app downloaded, inside
    the podcasts folder)."""
    with Session(get_engine()) as session:
        episode = get_podcast_episode(session, episode_id)
        relative = episode.file_path
    if not relative:
        raise HTTPException(status_code=404, detail="Not downloaded")
    path = (PODCASTS_DIR / relative).resolve()
    if PODCASTS_DIR.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="The file is missing")
    return FileResponse(path, media_type=AUDIO_TYPES.get(path.suffix.lower(), "application/octet-stream"))


@app.post("/podcasts/listening/{episode_id}/dismiss")
def dismiss_podcast_episode(request: Request, episode_id: int):
    """Take an episode off the Podcasts home page's Continue listening or
    New episodes (its place is kept; playing it again puts it back)."""
    with Session(get_engine()) as session:
        podcasts.dismiss(session, get_podcast_episode(session, episode_id))
        session.commit()
    return go_to(request, "/podcasts")


@app.post("/podcasts/listening/{episode_id}", status_code=204)
async def save_podcast_place(request: Request, episode_id: int):
    """The player bar reporting where it is in an episode (or that it
    reached the end)."""
    form = await read_request_form(request)
    try:
        seconds = float(form.get("at", 0))
    except ValueError:
        raise HTTPException(status_code=400, detail="Where?")
    with Session(get_engine()) as session:
        podcasts.save_place(session, get_podcast_episode(session, episode_id), seconds,
                            form.get("finished") == "1")
        session.commit()
    return Response(status_code=204)


@app.post("/podcasts/shows/{show_id}/check", response_class=HTMLResponse)
def podcast_check(request: Request, show_id: int):
    """Fetch the show's feed again, for new episodes (downloaded if the
    owner chose to keep the show)."""
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        try:
            new = podcasts.check(session, show, art_dir())
            session.flush()
            podcast_downloads.queue_new(session, show, [e.id for e in new])
        except podcasts.CantFetch:
            new = None   # (the reason is kept on the show, and shown)
        session.commit()
    podcast_downloads.wake()
    return go_to(request, f"/podcasts/shows/{show_id}" + ("" if new is None else f"?checked={len(new)}"))


@app.get("/podcasts/shows/{show_id}/remove", response_class=HTMLResponse)
def podcast_remove_page(request: Request, show_id: int):
    """Unsubscribe's confirmation page: every downloaded file that will be
    deleted."""
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        files = [e for e in podcasts.episodes_of(session, show) if e.file_path]
        feed = podcastfeeds.the_feed(session, show)
        session.expunge_all()
    return render(request, "podcast_remove.html", {
        "kind": "podcasts", "show": show, "files": files, "total": sum(e.file_bytes or 0 for e in files),
        "feed": feed})


@app.post("/podcasts/shows/{show_id}/remove", response_class=HTMLResponse)
def podcast_remove(request: Request, show_id: int):
    """Unsubscribe from a show: its downloaded files are deleted (listed on
    the confirmation page), then the show."""
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        title, folder = show.title, show.folder
        episodes = podcasts.episodes_of(session, show)
        podcast_downloads.cancel(episodes)
        podcast_downloads.delete_files(PODCASTS_DIR, episodes)
        podcasts.remove(session, show)
        session.commit()
    podcast_downloads.remove_empty_folder(PODCASTS_DIR, folder)
    return go_to(request, "/podcasts/shows?" + urlencode({"removed": title}))


@app.get("/radio", response_class=HTMLResponse)
def radio_home(request: Request):
    """Radio's home page: Continue listening, then rows of series (recently
    added, most played, then recently added in up to three genres). A
    row with nothing in it isn't shown."""
    last_scan_or_scan()
    with Session(get_engine()) as session:
        unfinished = [(f, done, episode_art(session, f))
                      for f, done in listening.continue_listening(session)]
        recent = recently_added(session)
        played = most_played(session)
        by_genre = recently_added_by_genre(session)
        anything = recent or session.scalar(select(Episode.id).limit(1)) is not None
        session.expunge_all()
    return render(request, "home.html", {"unfinished": unfinished, "recent": recent,
                                         "played": played, "by_genre": by_genre,
                                         "anything": anything, "kind": "radio"})


@app.get("/series", response_class=HTMLResponse)
def series_list(request: Request, view: str = "tiles", sort: str = "", dir: str = ""):
    """All series, as picture tiles or (view=list) as a table, which can be
    sorted by name or by when each series last had a recording added."""
    last_scan_or_scan()
    view = "list" if view == "list" else "tiles"
    sorting = read_sort("/series?view=list", SERIES_SORTS, sort if view == "list" else "", dir)
    with Session(get_engine()) as session:
        found = all_series(session, sorting["by"], sorting["reverse"])
        genre_list = genres.with_counts(session)
        new_groups = grouping.unseen(session)
        convert_info = library_convert_info(session)
        session.expunge_all()
    return render(request, "series.html",
                  {"series": found, "view": view, "sorting": sorting,
                   "genre_list": genre_list,
                   "new_groups": new_groups, **convert_info})


@app.get("/calendar", response_class=HTMLResponse)
def calendar_month(request: Request, year: int | None = None, month: int | None = None):
    """A month of broadcasts: a calendar grid, and the episodes day by day.
    Without a month: the most recent month anything aired in."""
    with Session(get_engine()) as session:
        if year is None or month is None or not (1 <= month <= 12 and 1 <= year <= 9999):
            year, month = airdates.latest_month(session) or (date.today().year, date.today().month)
        view = airdates.month_view(session, year, month)
        earlier = airdates.nearest_month(session, year, month, later=False)
        later = airdates.nearest_month(session, year, month, later=True)
        years = airdates.years_with_episodes(session)
        session.expunge_all()
    return render(request, "calendar_month.html", {
        "view": view, "earlier": earlier, "later": later, "years": years,
        "before": airdates.next_month(year, month, -1), "after": airdates.next_month(year, month, 1),
        "day_names": airdates.DAY_NAMES, "month_names": MONTHS,
    })


def typed_day(session: Session, text: str) -> tuple[date, str | None]:
    """The day typed in a calendar's "Go to date" box (any common way; a
    year and month means the 1st), or the most recent broadcast if none
    was typed. Returns (day, what's wrong with what was typed)."""
    error = None
    found, problem = csvimport.read_date(text) if text.strip() else (None, None)
    if problem or (found and found[1] is None):
        error = problem or "Type a date with at least a month, like 1938-10-30."
        found = None
    try:
        day = date(found[0], found[1], found[2] or 1) if found else None
    except ValueError:
        day, error = None, "That day doesn't exist."
    return day or airdates.latest_day(session) or date.today(), error


@app.get("/calendar/week", response_class=HTMLResponse)
def calendar_week(request: Request, date_text: str = Query("", alias="date")):
    """A week of broadcasts, Sunday to Saturday, holding the given date
    (typed any common way). Without one: the week of the most recent
    broadcast. A date with only a year and month goes to that month's
    first week."""
    with Session(get_engine()) as session:
        day, error = typed_day(session, date_text)
        week = airdates.week_view(session, day)
        earlier = airdates.nearest_week(session, week.start, later=False)
        later = airdates.nearest_week(session, week.start, later=True)
        session.expunge_all()
    middle = week.start + timedelta(days=3)
    return render(request, "calendar_week.html", {
        "week": week, "earlier": earlier, "later": later, "error": error, "typed": date_text,
        "before": week.start - timedelta(days=7), "after": week.start + timedelta(days=7),
        "month": (middle.year, middle.month), "month_names": MONTHS,
    }, status_code=400 if error else 200)


@app.get("/calendar/day", response_class=HTMLResponse)
def calendar_day(request: Request, date_text: str = Query("", alias="date")):
    """One day's broadcasts, hour by hour. Without a date: the most recent
    day with a broadcast."""
    with Session(get_engine()) as session:
        day, error = typed_day(session, date_text)
        view = airdates.day_view(session, day)
        earlier = airdates.nearest_day(session, day, later=False)
        later = airdates.nearest_day(session, day, later=True)
        session.expunge_all()
    return render(request, "calendar_day.html", {
        "view": view, "earlier": earlier, "later": later, "error": error, "typed": date_text,
        "before": day - timedelta(days=1), "after": day + timedelta(days=1),
        "hour_label": airdates.hour_label,
    }, status_code=400 if error else 200)


@app.get("/series/episodes", response_class=HTMLResponse)
def series_page(request: Request, name: str | None = None, page: int = 1):
    """One series' episodes in air-date order. Without a name: the
    episodes that have no series yet."""
    name = name or None
    with Session(get_engine()) as session:
        totals = one_series(session, name)
        if totals is None:
            raise HTTPException(status_code=404, detail="No episodes in that series")
        pages = max(1, -(-totals["episodes"] // PAGE_SIZE))   # round up
        page = min(max(1, page), pages)
        files, rows = series_files(session, name, page, PAGE_SIZE)
        about = about_row(session, name)
        session.expunge_all()
    return render(request, "series_page.html", {
        "name": name, "totals": totals, "files": files, "rows": rows, "about": about,
        "about_credit": source_name(about.source) if about and about.source else None,
        "page": page, "pages": pages, "first_index": (page - 1) * PAGE_SIZE + 1,
        "pager_url": series_url(name) + ("&" if name else "?") + "page=",
    })


# ------------------------------------------------------------------ audiobooks


def books_scan(session: Session) -> None:
    audiobooks.scan_if_due(session, AUDIOBOOKS_DIR, art_dir())


def book_row(b: Book) -> dict:
    """What pages show of a book (worked out while its rows can be read)."""
    chapters = audiobooks.playable(b)
    return {"book": b, "seconds": audiobooks.length(b), "chapters": chapters,
            "progress": audiobooks.progress(b), "resume": audiobooks.resume(b),
            "listened": audiobooks.listened_at(b), "finished": audiobooks.finished(b)}


def book_rows(books: list[Book]) -> list[dict]:
    return [book_row(b) for b in books]


@app.get("/audiobooks", response_class=HTMLResponse)
def audiobooks_home(request: Request):
    """Audiobooks' home page: Continue listening, the books added most
    recently, then the ones finished."""
    with Session(get_engine()) as session:
        books_scan(session)
        unfinished = book_rows([b for b, _ in audiobooks.continue_listening(session)])
        recent = book_rows(audiobooks.recently_added(session))
        by_genre = [(genre, book_rows(books)) for genre, books in audiobooks.recently_added_by_genre(session)]
        done = book_rows(audiobooks.finished_books(session))
        session.expunge_all()
    return render(request, "books_home.html", {"kind": "audiobooks", "unfinished": unfinished,
                                               "recent": recent, "by_genre": by_genre, "done": done,
                                               "folder_ready": AUDIOBOOKS_DIR.is_dir()})


@app.post("/audiobooks/listening/{book_id}", status_code=204)
async def save_book_place(request: Request, book_id: int):
    """The player bar reporting where it is in a book (or that it reached
    the end)."""
    form = await read_request_form(request)
    try:
        file_id, seconds = int(form.get("file", "")), float(form.get("at", 0))
    except ValueError:
        raise HTTPException(status_code=400, detail="Which file, and where?")
    with Session(get_engine()) as session:
        book = session.get(Book, book_id)
        if book is None:
            raise HTTPException(status_code=404, detail="No such book")
        audiobooks.save_place(session, book, file_id, seconds, form.get("finished") == "1")
        session.commit()
    return Response(status_code=204)


@app.post("/audiobooks/listening/{book_id}/dismiss", response_class=HTMLResponse)
def dismiss_book(request: Request, book_id: int):
    """Take a book off "Continue listening" (its place is kept)."""
    with Session(get_engine()) as session:
        book = session.get(Book, book_id)
        if book is not None:
            audiobooks.dismiss(session, book)
            session.commit()
    return go_to(request, "/audiobooks")


@app.post("/audiobooks/books/{book_id}/finished", response_class=HTMLResponse)
async def mark_book(request: Request, book_id: int):
    """Mark a book finished, or not finished (to start it again)."""
    form = await read_request_form(request)
    with Session(get_engine()) as session:
        book = session.get(Book, book_id)
        if book is None:
            raise HTTPException(status_code=404, detail="No such book")
        audiobooks.mark_finished(session, book, form.get("finished") == "1")
        session.commit()
    return go_to(request, f"/audiobooks/books/{book_id}")


@app.get("/audiobooks/books", response_class=HTMLResponse)
def books_page(request: Request, scanned: int | None = None, deleted: str | None = None):
    """Every book, as cover tiles."""
    with Session(get_engine()) as session:
        books_scan(session)
        books = book_rows(audiobooks.all_books(session))
        genre_list = audiobooks.genre_counts(session)
        session.expunge_all()
    return render(request, "books.html", {"books": books, "scanned": scanned, "deleted": deleted,
                                          "genre_list": genre_list,
                                          "folder_ready": AUDIOBOOKS_DIR.is_dir()})


@app.get("/audiobooks/genres", response_class=HTMLResponse)
def book_genre_page(request: Request, name: str = ""):
    """One audiobook genre: its books, as tiles (every genre: the Books page)."""
    with Session(get_engine()) as session:
        books_scan(session)
        genre = audiobooks.spelled_genre(session, name)
        if genre is None:
            raise HTTPException(status_code=404, detail="No books have that genre")
        rows = book_rows(audiobooks.books_in_genre(session, genre))
        session.expunge_all()
    if genre != name:
        return RedirectResponse(templates.env.filters["book_genre_url"](genre), status_code=303)
    return render(request, "book_genre.html", {"genre": genre, "books": rows})


@app.get("/audiobooks/search", response_class=HTMLResponse)
def book_search_page(request: Request, q: str = ""):
    """Audiobooks' search: authors, series, genres and books (never radio)."""
    q = q.strip()[:200]
    with Session(get_engine()) as session:
        found = audiobooks.search(session, q) if q else None
        context = {"q": q, "found": found}
        if found:
            context.update(authors=found.authors, series=found.series, genre_list=found.genres,
                           books=book_rows(found.books))
        session.expunge_all()
    return render(request, "book_search.html", context)


@app.post("/audiobooks/rescan", response_class=HTMLResponse)
def books_rescan(request: Request):
    """Look through the whole audiobooks folder again, reading every file."""
    with Session(get_engine()) as session:
        found = audiobooks.scan(session, AUDIOBOOKS_DIR, art_dir(), full=True)
    return go_to(request, f"/audiobooks/books?scanned={found.books}")


@app.get("/audiobooks/books/{book_id}", response_class=HTMLResponse)
def book_page(request: Request, book_id: int, added: int | None = None, saved: int | None = None):
    """One book: its details and chapters."""
    with Session(get_engine()) as session:
        book = session.get(Book, book_id)
        if book is None:
            raise HTTPException(status_code=404, detail="No such book")
        row = book_row(book)
        missing = len(book.chapters) - len(row["chapters"])
        feed = bookfeeds.the_feed(session, book)
        session.expunge_all()
    return render(request, "book.html", {**row, "missing": missing, "added": added, "saved": saved,
                                         "feed": feed})


@app.post("/audiobooks/books/{book_id}/feed")
def make_book_feed(request: Request, book_id: int):
    """Make the book's podcast feed (a draft), or go to the one it has."""
    with Session(get_engine()) as session:
        book = session.get(Book, book_id)
        if book is None:
            raise HTTPException(status_code=404, detail="No such book")
        made = bookfeeds.the_feed(session, book) is None
        feed = bookfeeds.make(session, book)
        session.commit()
        feed_id = feed.id
    bookfeeds.wake()
    return go_to(request, f"/audiobooks/feeds/{feed_id}" + ("?made=1" if made else ""))


def render_book_delete(request: Request, book_id: int, problems: list[str] | None = None):
    """The page before deleting a book: every file that will go, and the
    feeds it leaves."""
    with Session(get_engine()) as session:
        book = book_or_404(session, book_id)
        plan = audiobooks.delete_plan(book, AUDIOBOOKS_DIR)
        own = bookfeeds.the_feed(session, book)
        others = [(f.id, bookfeeds.feed_title(session, f)) for f in bookfeeds.all_feeds(session)
                  if f is not own and any(e.book.id == book.id for e in bookfeeds.episodes(session, f))]
        session.expunge_all()
    return render(request, "book_delete.html", {"book": book, "plan": plan, "own_feed": own,
                                                "other_feeds": others, "problems": problems or []},
                  status_code=400 if problems else 200)


@app.get("/audiobooks/books/{book_id}/delete", response_class=HTMLResponse)
def book_delete_page(request: Request, book_id: int):
    return render_book_delete(request, book_id)


@app.post("/audiobooks/books/{book_id}/delete", response_class=HTMLResponse)
async def book_delete(request: Request, book_id: int):
    """Delete a whole book: its files from the audiobooks folder, for good,
    and the book from the app (only after the page above)."""
    if str((await read_request_form(request)).get("confirm", "")) != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the delete page first")
    with Session(get_engine()) as session:
        book = book_or_404(session, book_id)
        title = book.title
        problems = audiobooks.delete_book(session, book, AUDIOBOOKS_DIR)
        session.commit()
    if problems:
        return render_book_delete(request, book_id, problems)
    bookfeeds.wake()      # (its feed's file is deleted)
    return go_to(request, with_query("/audiobooks/books", deleted=quote(title, safe="")))


@app.get("/audiobooks/files/{file_id}/audio")
def book_audio(file_id: int):
    """Stream one of a book's files (only ones the scan recorded, so
    nothing outside the audiobooks folder is ever sent)."""
    with Session(get_engine()) as session:
        row = session.get(BookFile, file_id)
        folder = row.book.folder if row else None
        session.expunge_all()
    if row is None:
        raise HTTPException(status_code=404, detail="No such file")
    path = AUDIOBOOKS_DIR / folder / row.name
    if row.missing or not path.is_file():
        raise HTTPException(status_code=404, detail="File is missing; try a rescan")
    return FileResponse(path, media_type=AUDIO_TYPES.get(path.suffix.lower(), "application/octet-stream"))


def books_by(request: Request, what: str, name: str | None):
    """Every author, series or reader (``what``), or one of them by name."""
    with Session(get_engine()) as session:
        books_scan(session)
        if not name:
            groups = {"authors": audiobooks.authors, "series": audiobooks.series_list,
                      "readers": audiobooks.readers}[what](session)
            session.expunge_all()
            return render(request, "book_groups.html", {"what": what, "groups": groups})
        context = {"what": what}
        if what == "authors":
            found = audiobooks.by_author(session, name)
            if found:
                group, series, others = found
                context.update(group=group, others=book_rows(others),
                               series=[{"name": s.name, "rows": book_rows(s.books)} for s in series])

        else:
            group = (audiobooks.in_series if what == "series" else audiobooks.read_by)(session, name)
            if group:
                context.update(group=group, rows=book_rows(group.books))
                if what == "series":
                    context["feed"] = bookfeeds.the_series_feed(session, group.name)
                    context["genres"] = audiobooks.series_genres(group.books)
        if "group" in context and what in audiobooks.ABOUT:
            about = audiobooks.about(session, what, context["group"].name)
            context.update(about=about,
                           about_credit=source_name(about.source) if about and about.source else None)
        session.expunge_all()
    if "group" not in context:
        raise HTTPException(status_code=404, detail="No books by that name")
    return render(request, "book_group.html", context)


@app.get("/audiobooks/authors", response_class=HTMLResponse)
def book_authors(request: Request, name: str = ""):
    return books_by(request, "authors", name)


@app.get("/audiobooks/series", response_class=HTMLResponse)
def book_series(request: Request, name: str = ""):
    return books_by(request, "series", name)


@app.get("/audiobooks/readers", response_class=HTMLResponse)
def book_readers(request: Request, name: str = ""):
    return books_by(request, "readers", name)


def author_or_404(session: Session, name: str) -> audiobooks.Group:
    found = next((g for g in audiobooks.authors(session) if g.name.casefold() == name.casefold()), None)
    if found is None:
        raise HTTPException(status_code=404, detail="No books by that name")
    return found


def author_url(name: str) -> str:
    return book_list_url("authors")(name)


def book_series_url(name: str) -> str:
    return book_list_url("series")(name)


async def picture_from_form(request: Request) -> tuple[str | None, str | None]:
    """The picture sent from a picture page (``_picture_form.html``): a
    file chosen or pasted ("Upload"), or one fetched from its web address
    ("Fetch"). Saved in the data folder: (its hash, None), else (None, what
    went wrong). The address typed is kept for the page shown again."""
    form = await read_request_form(request)
    upload, url = form.get("picture"), str(form.get("url", "")).strip()
    chosen = hasattr(upload, "read") and bool(getattr(upload, "filename", ""))
    via = "url" if form.get("via") == "url" or (url and not chosen) else "file"
    request.state.picture_url = url
    if via == "url":
        if not url:
            return None, "Paste a picture's web address first."
        try:
            data = await run_in_threadpool(fetch_picture, url)
        except CantFetch as error:
            return None, str(error)
        unreadable = "What's at that address isn't a picture the app can read."
    else:
        data = await upload.read(MAX_PICTURE_BYTES + 1) if hasattr(upload, "read") else b""
        if not data:
            return None, "Please choose a picture first."
        unreadable = "That file isn't a picture the app can read. Try a JPEG, PNG or WebP picture."
    if len(data) > MAX_PICTURE_BYTES:
        return None, f"That picture is too big (the limit is {MAX_PICTURE_BYTES // 1_000_000} MB)."
    art_hash = save_picture(data, upload_dir())
    return (art_hash, None) if art_hash else (None, unreadable)


@app.get("/audiobooks/authors/picture", response_class=HTMLResponse)
def author_picture_page(request: Request, name: str = "", error: str | None = None):
    """Upload a picture for an author, or remove one."""
    with Session(get_engine()) as session:
        group = author_or_404(session, name)
        session.expunge_all()
    return render(request, "author_picture.html", {"group": group, "error": error},
                  status_code=400 if error else 200)


@app.post("/audiobooks/authors/picture", response_class=HTMLResponse)
async def upload_author_picture(request: Request, name: str = ""):
    with Session(get_engine()) as session:
        spelled = author_or_404(session, name).name
    art_hash, error = await picture_from_form(request)
    if art_hash:
        with Session(get_engine()) as session:
            audiobooks.set_author_picture(session, spelled, art_hash)
            session.commit()
        return go_to(request, author_url(spelled))
    return author_picture_page(request, name, error)


def book_series_or_404(session: Session, name: str) -> audiobooks.Group:
    found = audiobooks.in_series(session, name) if name else None
    if found is None:
        raise HTTPException(status_code=404, detail="No such series")
    return found


def render_book_about(request: Request, what: str, name: str, text: str, source: str,
                      error: str | None = None):
    """The page for an author's biography or a series' description."""
    return render(request, "book_about.html", {
        "what": what, "name": name, "text": text, "source": source, "error": error,
        "max_about": MAX_ABOUT, "back": author_url(name) if what == "authors" else book_series_url(name),
        # (opened by the browser: the app never contacts Wikipedia itself)
        "search": "https://en.wikipedia.org/w/index.php?" + urlencode({"search": name}),
    }, status_code=400 if error else 200)


def book_about_page(request: Request, what: str, name: str):
    """Write (or paste) an author's biography or a series' description."""
    with Session(get_engine()) as session:
        spelled = (author_or_404 if what == "authors" else book_series_or_404)(session, name).name
        row = audiobooks.about(session, what, spelled)
        text, source = (row.text, row.source or "") if row else ("", "")
    return render_book_about(request, what, spelled, text, source)


async def save_book_about(request: Request, what: str, name: str):
    form = await read_request_form(request)
    text, typed_source = str(form.get("about", "")), str(form.get("source", ""))
    source, error = read_source(typed_source)
    with Session(get_engine()) as session:
        spelled = (author_or_404 if what == "authors" else book_series_or_404)(session, name).name
        if error:
            return render_book_about(request, what, spelled, text, typed_source, error)
        audiobooks.set_about(session, what, spelled, text, source)
        session.commit()
    return go_to(request, author_url(spelled) if what == "authors" else book_series_url(spelled))


@app.get("/audiobooks/authors/about", response_class=HTMLResponse)
def author_about_page(request: Request, name: str = ""):
    return book_about_page(request, "authors", name)


@app.post("/audiobooks/authors/about", response_class=HTMLResponse)
async def save_author_about(request: Request, name: str = ""):
    return await save_book_about(request, "authors", name)


@app.get("/audiobooks/series/about", response_class=HTMLResponse)
def book_series_about_page(request: Request, name: str = ""):
    return book_about_page(request, "series", name)


@app.post("/audiobooks/series/about", response_class=HTMLResponse)
async def save_book_series_about(request: Request, name: str = ""):
    return await save_book_about(request, "series", name)


@app.post("/audiobooks/authors/picture/remove")
def remove_author_picture(request: Request, name: str = ""):
    with Session(get_engine()) as session:
        spelled = author_or_404(session, name).name
        audiobooks.set_author_picture(session, spelled, None)
        session.commit()
    return go_to(request, author_url(spelled))


@app.get("/audiobooks/authors/rename", response_class=HTMLResponse)
def author_rename_page(request: Request, name: str = "", error: str | None = None, typed: str = ""):
    """Change an author's name on all their books (or join two authors)."""
    with Session(get_engine()) as session:
        group = author_or_404(session, name)
        others = [g.name for g in audiobooks.authors(session) if g.name.casefold() != group.name.casefold()]
        session.expunge_all()
    return render(request, "author_rename.html", {"group": group, "others": others, "error": error,
                                                  "typed": typed or group.name},
                  status_code=400 if error else 200)


@app.post("/audiobooks/authors/rename", response_class=HTMLResponse)
async def author_rename_save(request: Request, name: str = ""):
    new = " ".join(str((await read_request_form(request)).get("new_name", "")).split())
    if not new:
        return author_rename_page(request, name, "Please type the new name.", new)
    if len(new) > audiobooks.MAX_DETAIL:
        return author_rename_page(request, name,
                                  f"Keep the name under {audiobooks.MAX_DETAIL} characters.", new)
    with Session(get_engine()) as session:
        old = author_or_404(session, name).name
        # Joining another author: use their spelling, whatever was typed.
        new = next((g.name for g in audiobooks.authors(session)
                    if g.name.casefold() == new.casefold() and g.name.casefold() != old.casefold()), new)
        if new != old:
            audiobooks.rename_author(session, old, new)
            session.commit()
    return go_to(request, author_url(new))


def book_or_404(session: Session, book_id: int) -> Book:
    book = session.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="No such book")
    return book


def render_book_edit(request: Request, book_id: int, values: dict | None = None,
                     errors: dict | None = None, chapters: dict | None = None):
    """The form for a book's details and chapter titles."""
    with Session(get_engine()) as session:
        book = book_or_404(session, book_id)
        for chapter in book.chapters:
            chapter.file   # (read now, for the page)
        if values is None:
            values = {name: str(getattr(book, name) or "") for name in
                      ("title", "author", "narrator", "series", "series_number", "year", "description")}
            values["genres"] = book.genres
        known = audiobooks.genres_in_use(session)
        session.expunge_all()
    return render(request, "book_edit.html", {"book": book, "values": values, "errors": errors or {},
                                              "chapters": chapters or {}, "known": known},
                  status_code=400 if errors else 200)


@app.get("/audiobooks/books/{book_id}/edit", response_class=HTMLResponse)
def book_edit_page(request: Request, book_id: int):
    return render_book_edit(request, book_id)


@app.post("/audiobooks/books/{book_id}/edit", response_class=HTMLResponse)
async def book_edit(request: Request, book_id: int):
    """Save a book's details and chapter titles (only in the app)."""
    form = await read_request_form(request)
    values, errors = audiobooks.read_form(form)
    rows, chapter_errors = audiobooks.typed_chapters(form, form_ids(form, "chapters"))
    errors.update(chapter_errors)
    if errors:
        return render_book_edit(request, book_id, values, errors,
                                {i: (number, title) for i, number, title in rows})
    with Session(get_engine()) as session:
        book = book_or_404(session, book_id)
        audiobooks.edit_details(book, values)
        audiobooks.set_book_genres(session, book, values["genres"])
        audiobooks.set_chapters(book, [(i, title) for i, _, title in rows])
        session.commit()
    bookfeeds.wake()      # (its feed's file is made again)
    return go_to(request, f"/audiobooks/books/{book_id}?saved=1")


@app.get("/audiobooks/books/{book_id}/cover", response_class=HTMLResponse)
def book_cover_page(request: Request, book_id: int, error: str | None = None):
    """Upload a cover for a book, or remove one."""
    with Session(get_engine()) as session:
        book = book_or_404(session, book_id)
        session.expunge_all()
    return render(request, "book_cover.html", {"book": book, "error": error},
                  status_code=400 if error else 200)


@app.post("/audiobooks/books/{book_id}/cover", response_class=HTMLResponse)
async def upload_book_cover(request: Request, book_id: int):
    with Session(get_engine()) as session:
        book_or_404(session, book_id)
    art_hash, error = await picture_from_form(request)
    if art_hash:
        with Session(get_engine()) as session:
            audiobooks.set_cover(book_or_404(session, book_id), art_hash)
            session.commit()
        bookfeeds.wake()
        return go_to(request, f"/audiobooks/books/{book_id}")
    return book_cover_page(request, book_id, error)


@app.post("/audiobooks/books/{book_id}/cover/remove")
def remove_book_cover(request: Request, book_id: int):
    with Session(get_engine()) as session:
        audiobooks.set_cover(book_or_404(session, book_id), None)
        session.commit()
    bookfeeds.wake()
    return go_to(request, f"/audiobooks/books/{book_id}")


def render_book_inbox(request: Request, album: str | None = None, rows: list[tuple[int, str, str]] | None = None,
                      values: dict | None = None, errors: dict | None = None, problem: str | None = None,
                      problems=(), typed_marks: dict[int, list[str]] | None = None, **notices):
    """The Audiobooks inbox. One waiting book is open as the filing form
    (``album``, else the first): its details (from the files' tags until
    typed), then a card for each chapter (its number and title, as typed:
    ``rows`` of (file id, number, title)), like radio's inbox cards; a
    file with chapters marked inside (an M4B) has a title box for each
    (``typed_marks``: file id -> titles as typed). Other
    books waiting are listed to switch to; other files can be added to the
    book. Files that look like radio recordings get a quiet line."""
    errors = errors or {}
    with Session(get_engine()) as session:
        items = inbox.sync_inbox(session, INBOX_DIR, "audiobooks")
        books, loose = audiobooks.inbox_books(items)
        radio_like = audiobooks.looks_like_radio(items)
        offer = next((w for w in books if album and w.album.casefold() == album.casefold()), None)
        if offer is None and rows is None and books:
            offer = books[0]
        files = {i.id: _InboxFile(i) for i in items}
        if rows is None:
            first = [files[i] for i in (offer.ids if offer else []) if i in files]
            titles = audiobooks.own_titles(first)     # (in order, without "01 - ")
            rows = [(i, "", title) for i, title in titles.items()]
        rows = [r for r in rows if r[0] in files]
        if not any(key.startswith("number-") for key in errors):
            rows = [(i, str(n), title) for n, (i, _, title) in enumerate(rows, start=1)]
        if values is None:
            values = {"title": offer.album if offer else "", "author": (offer.author if offer else "") or "",
                      "narrator": "", "series": "", "series_number": "", "year": "",
                      "description": "", "genres": []}
        chosen = [(files[i], number, title) for i, number, title in rows]
        rest = [f for i, f in files.items() if i not in {r[0] for r in rows}]
        own = audiobooks.own_titles([f for f, _, _ in chosen])   # what an empty title becomes
        for f, _, _ in chosen:       # (chapters marked inside a file: an M4B's)
            f.marks = audiobooks.read_marks(inbox.item_path(INBOX_DIR, f.item))
        known = audiobooks.genres_in_use(session)
        suggested = audiobooks.tag_genres([f.item for f, _, _ in chosen])
        series_genres = audiobooks.series_genre_map(session)
        session.expunge_all()
    folder = audiobooks.folder_for(values.get("author") or audiobooks.UNKNOWN_AUTHOR,
                                   values.get("title") or "Untitled", values.get("series"),
                                   values.get("series_number"))
    album = offer.album if offer else (album or "")
    return render(request, "book_inbox.html", {
        "items": items, "books": books, "loose": loose, "radio_like": radio_like,
        "others": [b for b in books if b.album.casefold() != album.casefold()],
        "zips": zipimport.inbox_zips(inbox.folder_of(INBOX_DIR, "audiobooks")),
        "problems": list(problems), "upload_accept": inbox.upload_accept(),
        "upload_room": diskspace.room_left(INBOX_DIR),
        "album": album, "values": values, "errors": errors, "problem": problem,
        "chosen": chosen, "rest": rest, "folder": folder, "own": own,
        "typed_marks": typed_marks or {},
        "chapter_count": sum(len(f.marks) or 1 for f, _, _ in chosen),
        "known": known, "suggested": suggested, "series_genres": series_genres,
        "seconds": sum(f.item.duration_seconds or 0 for f, _, _ in chosen),
        "folder_ready": AUDIOBOOKS_DIR.is_dir(), **notices,
    }, status_code=400 if errors or problem or problems else 200)


class _InboxFile:
    """An inbox file seen as a book's file (for putting chapters in order)."""

    def __init__(self, item: InboxItem):
        tags = item.tags
        self.item, self.id, self.name = item, item.id, item.name
        self.tag_title, self.tag_track = tags.get("title"), tags.get("track")
        self.title = audiobooks.chapter_title(self)
        self.playable = audiobooks.is_book_file(item.name) and not convert.needs_converting(item.name)
        self.marks: list = []      # chapters marked inside it (read for the filing form)


@app.get("/audiobooks/inbox/book")
def inbox_book_form(album: str = ""):
    """(The old address of the filing form: it's on the inbox page now.)"""
    return RedirectResponse(with_query("/audiobooks/inbox", album=quote(album, safe="")), status_code=303)


def form_ids(form, name: str) -> list[int]:
    return [int(i) for i in form.getlist(name) if str(i).isdigit()]


@app.post("/audiobooks/inbox/book", response_class=HTMLResponse)
async def inbox_file_book(request: Request):
    """File the inbox files on the form as one audiobook, in the order of
    their chapter numbers. "Leave out", "Add to the book" and "Update
    Chapter Order" show the form again instead (nothing is filed or deleted)."""
    form = await read_request_form(request)
    album = str(form.get("album", "")) or None
    rows, chapter_errors = audiobooks.typed_chapters(form, form_ids(form, "ids"))
    values, errors = audiobooks.read_form(form)
    leave, add = form_ids(form, "leave"), form_ids(form, "add")
    typed_marks = {i: [" ".join(str(t).split())[:audiobooks.MAX_DETAIL] for t in form.getlist(f"mark-{i}")]
                   for i, _, _ in rows if form.getlist(f"mark-{i}")}
    if leave or add or form.get("refresh"):
        rows = [r for r in rows if r[0] not in leave]
        with Session(get_engine()) as session:
            for item in session.scalars(select(InboxItem).where(InboxItem.id.in_(add),
                                                                InboxItem.kind == "audiobooks")):
                if item.id not in {r[0] for r in rows}:
                    rows.append((item.id, "", audiobooks.without_numbers([_InboxFile(item).title])[0]))
        return render_book_inbox(request, album, rows, values, chapter_errors, typed_marks=typed_marks)
    errors.update(chapter_errors)
    if not rows:
        errors["ids"] = "Add at least one file to the book."
    if errors:
        return render_book_inbox(request, album, rows, values, errors, typed_marks=typed_marks)
    try:
        with Session(get_engine()) as session:
            wanted = {r[0] for r in rows}
            items = list(session.scalars(select(InboxItem).where(InboxItem.id.in_(wanted),
                                                                 InboxItem.kind == "audiobooks")))
            if len(items) != len(wanted):
                return render_book_inbox(request, album, rows, values, typed_marks=typed_marks,
                                        problem="Some of those files aren't in the inbox any more.")
            book = audiobooks.file_from_inbox(session, INBOX_DIR, AUDIOBOOKS_DIR, items, values, art_dir(),
                                              [(i, title) for i, _, title in rows], typed_marks)
            session.commit()
            book_id = book.id
    except audiobooks.BookFolderTaken as taken:
        return render_book_inbox(request, album, rows, values, typed_marks=typed_marks, problem=(
            f"There's already a book in the folder “{taken}”. Change the title or author, "
            "or put it in a series."))
    except audiobooks.CantFile as odd:
        return render_book_inbox(request, album, rows, values, typed_marks=typed_marks, problem=(
            f"“{odd}” can't go into a book yet: only files a browser can play (MP3, M4A, M4B…). "
            "Leave it out."))
    except OSError as error:
        log.exception("Couldn't file a book")
        return render_book_inbox(request, album, rows, values, typed_marks=typed_marks, problem=(
            "The book couldn't be put in the audiobooks folder. Is the folder set up "
            f"(see the install guide)? ({error.strerror or error})"))
    return go_to(request, f"/audiobooks/books/{book_id}?added=1")


@app.get("/audiobooks/inbox", response_class=HTMLResponse)
def book_inbox(request: Request, album: str = "", uploaded: int | None = None, skipped: int | None = None,
               unpacked: int | None = None, with_details: int | None = None,
               rejected: int | None = None, moved: int | None = None):
    return render_book_inbox(request, album or None, uploaded=uploaded, skipped=skipped, unpacked=unpacked,
                             with_details=with_details, rejected=rejected, moved=moved)


@app.post("/audiobooks/inbox/reject", response_class=HTMLResponse)
async def book_inbox_reject(request: Request):
    """Delete a waiting book's files (or any files) from the Audiobooks
    inbox. Nothing filed is touched."""
    ids = form_ids(await read_request_form(request), "ids")
    with Session(get_engine()) as session:
        items = [i for i in inbox.waiting(session, "audiobooks") if i.id in ids]
        for item in items:
            inbox.reject(session, INBOX_DIR, item)
        session.commit()
    return go_to(request, f"/audiobooks/inbox?rejected={len(items)}")


# ------------------------------------------------------------------ inbox

INBOX_FIELDS = {"series": "Series", "episode_number": "Ep.", "date": "Aired", "title": "Title"}


def render_inbox(request: Request, typed=None, errors=None, problems=(), **notices):
    with Session(get_engine()) as session:
        items = inbox.sync_inbox(session, INBOX_DIR, "radio")
        # Files that look like an audiobook: a quiet line offers to move
        # them to the Audiobooks inbox (they stay here until then).
        books = audiobooks.waiting_books(items)
        groups = inbox.suggested_groups(session, items)
        # Second looks: a batch with series and title the wrong way round,
        # and dates that break a series' line (pointed out, never changed).
        swap = inbox_checks.swapped(items)
        odd = {} if swap else inbox_checks.odd_dates(items)
        in_group = {i: (g, n) for g in groups for n, i in enumerate(g.file_ids, start=1)}
        by_id = {item.id: item for item in items}
        # A suggested group's files are listed together, in part order,
        # where its first file would come.
        ordered, placed = [], set()
        for item in items:
            if item.id in placed:
                continue
            members = in_group[item.id][0].file_ids if item.id in in_group else [item.id]
            ordered.extend(by_id[i] for i in members)
            placed.update(members)
        rows = []
        for item in ordered:
            values = {"series": item.series or "", "episode_number": item.episode_number or "",
                      "title": item.title or "",
                      "date": date_text(item.air_year, item.air_month, item.air_day)}
            values.update((typed or {}).get(item.id, {}))
            # What an empty title becomes, shown as a hint in the box.
            hints = {"title": standin_title(item.episode_number, item.air_year, item.air_month,
                                            item.air_day)}
            have = inbox.already_have(session, item)
            group, number = in_group.get(item.id, (None, None))
            rows.append({"item": item, "vals": values, "hints": hints, "extra": item.extra,
                         "have": have and {"id": have.id, "title": display_title(have)},
                         "group": group, "part": number, "odd": odd.get(item.id),
                         "convert": convert.needs_converting(item.name),
                         "plan": convert.Plan.from_json(item.convert_json)})
        session.expunge_all()
    names = Counter(" ".join(row["vals"]["series"].split()) for row in rows)
    shared = [(name, n) for name, n in names.most_common() if name and n > 1]
    return render(request, "inbox.html", {
        "rows": rows, "fields": INBOX_FIELDS, "errors": errors or {}, "books": books,
        "swap": swap, "odd_rows": [row for row in rows if row["odd"]],

        # Series names: when they differ, the page says so (one series is
        # usually added at a time) and offers the commonest for all.
        "series_names": names.most_common(), "series_guess": shared[0][0] if shared else (
            next(iter(names), "") if len(names) == 1 else ""),
        "duplicates": sum(1 for row in rows if row["have"]),
        "converting": sum(1 for row in rows if row["convert"] and not row["have"]),
        "busy": [row["item"] for row in rows if row["item"].convert_status in converting.BUSY],
        "can_convert": convert.available(),
        "zips": zipimport.inbox_zips(inbox.folder_of(INBOX_DIR, "radio")), "problems": list(problems),
        "zone_names": TIME_ZONES, "inbox_dir": INBOX_DIR, "upload_accept": inbox.upload_accept(),
        "upload_room": diskspace.room_left(INBOX_DIR),
        **notices,
    }, status_code=400 if errors or problems else 200)


@app.get("/inbox", response_class=HTMLResponse)
def inbox_page(request: Request, uploaded: int | None = None, skipped: int | None = None,
               saved: int | None = None, rejected: int | None = None,
               added: int | None = None, added_all: int | None = None,
               skipped_have: int | None = None, unpacked: int | None = None,
               with_details: int | None = None, folder: list[str] = Query(default=[]),
               not_grouped: int | None = None, grouped: int | None = None,
               series_all: int | None = None, series_name: str = "", moved: int | None = None,
               swapped: int | None = None):
    added_file = None
    if added is not None:
        with Session(get_engine()) as session:
            added_file = session.get(AudioFile, added)
            session.expunge_all()
    return render_inbox(request, uploaded=uploaded, skipped=skipped, saved=saved,
                        rejected=rejected, added=added_file, added_all=added_all,
                        skipped_have=skipped_have, unpacked=unpacked,
                        with_details=with_details, folders=folder, not_grouped=not_grouped,
                        grouped=grouped, series_all=series_all, series_name=series_name, moved=moved,
                        swapped=swapped)


def _let_go(upload) -> None:
    """Empty an upload's held copy once it's saved, so a big batch needs
    its room once, not twice, while it's being saved."""
    try:
        upload.file.truncate(0)
    except (OSError, ValueError, AttributeError):
        pass


async def receive_uploads(request: Request, kind: str):
    """Save uploaded files into a kind's inbox (never into the library or
    the audiobooks). Zips are unpacked into it straight away. Refused first
    if they wouldn't fit (the page checks too, before sending)."""
    folder = inbox.folder_of(INBOX_DIR, kind)
    try:
        coming = int(request.headers.get("content-length") or 0)
    except ValueError:
        coming = 0
    diskspace.check(folder, coming, "these uploads")
    form = await read_request_form(request)
    uploaded = skipped = unpacked = with_details = 0
    problems = []
    for upload in form.getlist("files"):
        filename = getattr(upload, "filename", "") or ""
        if zip_name := zipimport.safe_zip_name(filename):
            saved = folder / inbox.save_upload(upload.file, folder, "." + zip_name)
            _let_go(upload)
            try:
                result = unpack_zip(saved, kind)
            except zipimport.ZipProblem as problem:
                problems.append(str(problem).replace(saved.name, zip_name))
                continue
            finally:
                saved.unlink(missing_ok=True)
            uploaded += result.files
            with_details += result.with_details
            unpacked += 1
            continue
        name = inbox.safe_name(filename)
        if name is None:
            skipped += 1
            continue
        inbox.save_upload(upload.file, folder, name)
        _let_go(upload)
        uploaded += 1
    notices = {"uploaded": uploaded, "skipped": skipped, "unpacked": unpacked, "with_details": with_details}
    if problems:
        return render_kind_inbox(request, kind, problems=problems, **notices)
    return go_to(request, with_query(inbox_url(kind), uploaded=str(uploaded),
                                     skipped=str(skipped) if skipped else "",
                                     unpacked=str(unpacked) if unpacked else "",
                                     with_details=str(with_details) if unpacked else ""))


def render_kind_inbox(request: Request, kind: str, **notices):
    if kind == "audiobooks":
        return render_book_inbox(request, **notices)
    return render_inbox(request, **notices)


@app.post("/inbox/upload", response_class=HTMLResponse)
async def inbox_upload(request: Request):
    return await receive_uploads(request, "radio")


@app.post("/audiobooks/inbox/upload", response_class=HTMLResponse)
async def book_inbox_upload(request: Request):
    return await receive_uploads(request, "audiobooks")


def unpack_zip(path: Path, kind: str = "radio") -> zipimport.Unpacked:
    with Session(get_engine()) as session:
        return zipimport.unpack(session, path, inbox.folder_of(INBOX_DIR, kind), upload_dir())


async def unpack_waiting_zip(request: Request, kind: str):
    """Unpack a zip that was copied into a kind's inbox folder."""
    name = str((await read_request_form(request)).get("name", ""))
    path = next((p for p in zipimport.inbox_zips(inbox.folder_of(INBOX_DIR, kind)) if p.name == name), None)
    if path is None:
        raise HTTPException(status_code=404, detail="That zip isn't in the inbox any more")
    try:
        result = unpack_zip(path, kind)
    except zipimport.ZipProblem as problem:
        return render_kind_inbox(request, kind, problems=[str(problem)])
    return go_to(request, with_query(inbox_url(kind), uploaded=str(result.files), unpacked="1",
                                     with_details=str(result.with_details)))


@app.post("/inbox/unpack", response_class=HTMLResponse)
async def inbox_unpack(request: Request):
    return await unpack_waiting_zip(request, "radio")


@app.post("/audiobooks/inbox/unpack", response_class=HTMLResponse)
async def book_inbox_unpack(request: Request):
    return await unpack_waiting_zip(request, "audiobooks")


def save_inbox_details(form) -> tuple[dict, dict, int]:
    """Save the details typed for the waiting files. Returns (typed,
    errors, how many changed); if there are errors nothing is saved."""
    typed, errors, values = {}, {}, {}
    with Session(get_engine()) as session:
        items = inbox.waiting(session, "radio")
        for item in items:
            if f"title-{item.id}" not in form:
                continue
            row = {key: str(form.get(f"{key}-{item.id}", "")) for key in INBOX_FIELDS}
            typed[item.id] = row
            date, error = read_date_text(row["date"])
            if error:
                errors[item.id] = error
            values[item.id] = (row, date)
        if errors:
            return typed, errors, 0
        saved = 0
        for item in items:
            if item.id not in values:
                continue
            row, date = values[item.id]
            new = {"series": _clean(row["series"]), "episode_number": _clean(row["episode_number"]),
                   "title": _clean(row["title"])}
            new.update(zip(("air_year", "air_month", "air_day"), date or (None, None, None)))
            if any(getattr(item, key) != value for key, value in new.items()):
                for key, value in new.items():
                    setattr(item, key, value)
                saved += 1
        session.commit()
    return typed, errors, saved


@app.post("/inbox", response_class=HTMLResponse)
async def inbox_save(request: Request):
    """Save the details typed for the waiting files."""
    typed, errors, saved = save_inbox_details(await read_request_form(request))
    if errors:
        return render_inbox(request, typed, errors)
    return go_to(request, f"/inbox?saved={saved}")


@app.post("/inbox/move", response_class=HTMLResponse)
async def inbox_move(request: Request):
    """The nudge's "Move them to…": waiting files go to another kind's
    inbox (radio's or the Audiobooks one), and you go there too."""
    form = await read_request_form(request)
    kind = str(form.get("to", ""))
    if kind not in inbox.INBOX_KINDS:
        raise HTTPException(status_code=400, detail="Which inbox?")
    with Session(get_engine()) as session:
        items = list(session.scalars(select(InboxItem).where(InboxItem.id.in_(form_ids(form, "ids")))))
        moved = inbox.move_to(session, INBOX_DIR, items, kind)
    return go_to(request, with_query(inbox_url(kind), moved=str(moved)))


def inbox_url(kind: str) -> str:
    """The page of a kind's inbox."""
    return "/audiobooks/inbox" if kind == "audiobooks" else "/inbox"


@app.post("/inbox/series-all", response_class=HTMLResponse)
async def inbox_series_all(request: Request):
    """Save what was typed, then give every waiting file the same series
    (the inbox's details only; nothing is written into the files)."""
    form = await read_request_form(request)
    typed, errors, _saved = save_inbox_details(form)
    if errors:
        return render_inbox(request, typed, errors)
    name = " ".join(str(form.get("series_all", "")).split())
    if not name:
        return render_inbox(request, problems=["Type the series name to use for all the files."])
    with Session(get_engine()) as session:
        items = inbox.waiting(session, "radio")
        for item in items:
            item.series = name
        session.commit()
    return go_to(request, "/inbox?" + urlencode([("series_all", len(items)), ("series_name", name)]))


@app.post("/inbox/swap", response_class=HTMLResponse)
async def inbox_swap(request: Request):
    """Save what was typed, then swap the series and title on the cards the
    page offered to (only those that still look swapped; the inbox's
    details only, nothing is written into the files)."""
    form = await read_request_form(request)
    typed, errors, _saved = save_inbox_details(form)
    if errors:
        return render_inbox(request, typed, errors)
    asked = {int(i) for i in form.getlist("swap_ids") if str(i).isdigit()}
    with Session(get_engine()) as session:
        found = inbox_checks.swapped(inbox.waiting(session, "radio"))
        ids = set(found.ids) & asked if found else set()
        for item in inbox.waiting(session, "radio"):
            if item.id in ids:
                inbox_checks.swap(item, found.series)
        session.commit()
    if not ids:
        return render_inbox(request, problems=["Those files don't look swapped any more, so nothing was changed."])
    return go_to(request, "/inbox?" + urlencode([("swapped", len(ids)), ("series_name", found.series)]))


@app.post("/inbox/add-all", response_class=HTMLResponse)
async def inbox_add_all(request: Request):
    """Save what was typed, then add every waiting file to the library."""
    form = await read_request_form(request)
    typed, errors, _saved = save_inbox_details(form)
    if errors:
        return render_inbox(request, typed, errors)
    added, have, grouped, folders = 0, 0, 0, []
    together = set(form.getlist("together"))
    with Session(get_engine()) as session:
        # Ticked suggested groups first: each goes in as one episode.
        items = inbox.waiting(session, "radio", order_by_name=True)
        for group in inbox.suggested_groups(session, items):
            if group.signature not in together:
                continue
            by_id = {item.id: item for item in items}
            rows = inbox.add_group(session, INBOX_DIR, LIBRARY_DIR,
                                   [by_id[i] for i in group.file_ids], art_dir())
            added += len(rows)
            grouped += len(rows) > 1
            if rows and rows[0].folder not in folders:
                folders.append(rows[0].folder)
            session.commit()
        for item in inbox.waiting(session, "radio", order_by_name=True):
            try:
                row = inbox.add_to_library(session, INBOX_DIR, LIBRARY_DIR, item, art_dir())
            except inbox.AlreadyHave:   # left in the inbox, marked
                have += 1
                continue
            except inbox.NeedsConverting:   # waits in the inbox until it's converted
                continue
            if row is None:            # gone from the inbox meanwhile
                session.delete(item)
            else:
                added += 1
                if row.folder not in folders:
                    folders.append(row.folder)
            session.commit()            # one at a time: each one done stays done
    return go_to(request, "/inbox?" + urlencode(
        [("added_all", added), *([("skipped_have", have)] if have else []),
         *([("grouped", grouped)] if grouped else []),
         *(("folder", folder) for folder in folders)]))


@app.post("/inbox/{item_id}/add", response_class=HTMLResponse)
async def inbox_add(request: Request, item_id: int):
    """Save what was typed, then move this file into the library and add
    it, with its details, as an episode."""
    form = await read_request_form(request)
    typed, errors, _saved = save_inbox_details(form)
    if errors:
        return render_inbox(request, typed, errors)
    together = set(form.getlist("together"))
    with Session(get_engine()) as session:
        item = inbox_item_or_404(session, item_id, "radio")
        items = inbox.waiting(session, "radio")
        group = next((g for g in inbox.suggested_groups(session, items)
                      if item_id in g.file_ids and g.signature in together), None)
        if group is not None:   # a ticked suggested group goes in as one episode
            by_id = {i.id: i for i in items}
            rows = inbox.add_group(session, INBOX_DIR, LIBRARY_DIR,
                                   [by_id[i] for i in group.file_ids], art_dir())
            session.commit()
            if not rows:
                raise HTTPException(status_code=404, detail="Those files aren't in the inbox any more")
            return go_to(request, f"/inbox?added={rows[0].id}")
        try:
            row = inbox.add_to_library(session, INBOX_DIR, LIBRARY_DIR, item, art_dir())
        except inbox.AlreadyHave:
            return render_inbox(request, problems=[
                f"“{item.name}” wasn't added: you already have that episode."])
        except inbox.NeedsConverting:
            return render_inbox(request, problems=[
                f"“{item.name}” wasn't added: it needs converting first."])
        if row is None:
            session.delete(item)
            session.commit()
            raise HTTPException(status_code=404, detail="That file isn't in the inbox any more")
        session.commit()
        added = row.id
    return go_to(request, f"/inbox?added={added}")


@app.post("/inbox/groups/dismiss", response_class=HTMLResponse)
async def inbox_dismiss_group(request: Request):
    """Save what was typed, then stop suggesting these inbox files as one
    broadcast (they're added one by one)."""
    form = await read_request_form(request)
    typed, errors, _saved = save_inbox_details(form)
    if errors:
        return render_inbox(request, typed, errors)
    sig = str(form.get("dismiss") or "")
    with Session(get_engine()) as session:
        items = inbox.waiting(session, "radio")
        match = next((g for g in inbox.suggested_groups(session, items) if g.signature == sig), None)
        if match is not None:
            grouping.dismiss(session, sig, match.label)
            session.commit()
    return go_to(request, "/inbox?not_grouped=1" if match else "/inbox")


@app.get("/inbox/converting", response_class=HTMLResponse)
def inbox_converting(request: Request):
    """The converting box at the top of the inbox, asked for every few
    seconds while files are converting (htmx swaps it in place)."""
    with Session(get_engine()) as session:
        busy = session.scalars(select(InboxItem).where(InboxItem.convert_status.in_(converting.BUSY))
                               .order_by(InboxItem.added_at, InboxItem.id)).all()
        session.expunge_all()
    return templates.TemplateResponse(request, "_converting.html", {
        "busy": busy, "finished": not busy})


@app.post("/inbox/{item_id}/convert/{action}", response_class=HTMLResponse)
async def inbox_convert_action(request: Request, item_id: int, action: str):
    """Cancel converting a file, or try again. What was typed is saved first."""
    if action not in ("cancel", "retry"):
        raise HTTPException(status_code=404)
    typed, errors, _saved = save_inbox_details(await read_request_form(request))
    if errors:
        return render_inbox(request, typed, errors)
    with Session(get_engine()) as session:
        item = inbox_item_or_404(session, item_id)
        (converting.cancel if action == "cancel" else converting.retry)(item)
        kind = inbox.kind_of(item)
        session.commit()
    return go_to(request, inbox_url(kind))


def inbox_item_or_404(session: Session, item_id: int, kind: str | None = None) -> InboxItem:
    """A waiting file (in this kind's inbox, if ``kind`` is given)."""
    item = session.get(InboxItem, item_id)
    if item is None or (kind is not None and inbox.kind_of(item) != kind):
        raise HTTPException(status_code=404, detail="That file isn't in the inbox any more")
    return item


@app.post("/inbox/{item_id}/reject")
def inbox_reject(request: Request, item_id: int):
    """Delete a file from the inbox. The library is never touched."""
    with Session(get_engine()) as session:
        item = inbox_item_or_404(session, item_id)
        kind = inbox.kind_of(item)
        inbox.reject(session, INBOX_DIR, item)
        session.commit()
    return go_to(request, inbox_url(kind) + "?rejected=1")


@app.post("/inbox/clear")
def inbox_clear(request: Request, kind: str = "radio"):
    """Delete every file waiting in a kind's inbox (say, when their tags
    need fixing in another program first). The library is never touched;
    zips waiting to be unpacked stay."""
    kind = kind if kind in inbox.INBOX_KINDS else "radio"
    with Session(get_engine()) as session:
        items = inbox.waiting(session, kind)
        for item in items:
            inbox.reject(session, INBOX_DIR, item)
        session.commit()
    return go_to(request, f"{inbox_url(kind)}?rejected={len(items)}")


@app.post("/inbox/reject-duplicates")
def inbox_reject_duplicates(request: Request):
    """Delete every inbox file whose episode is already in the library."""
    rejected = 0
    with Session(get_engine()) as session:
        for item in inbox.waiting(session, "radio"):
            if inbox.already_have(session, item) is not None:
                inbox.reject(session, INBOX_DIR, item)
                rejected += 1
        session.commit()
    return go_to(request, f"/inbox?rejected={rejected}")


@app.get("/inbox/{item_id}/audio")
def inbox_audio(item_id: int):
    """Listen to a waiting file before adding it."""
    with Session(get_engine()) as session:
        item = inbox_item_or_404(session, item_id)
        path = inbox.item_path(INBOX_DIR, item)
    if path is None:
        raise HTTPException(status_code=404, detail="That file isn't in the inbox any more")
    media_type = AUDIO_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type)


# ----------------------------------------------------------- CSV import


def import_dir() -> Path:
    """Where uploaded spreadsheets wait for the preview (tidied after a day)."""
    return Path(get_engine().url.database).parent / "imports"


@app.get("/import", response_class=HTMLResponse)
def import_page(request: Request, saved: int | None = None, error: str | None = None):
    return render(request, "import.html", {"saved": saved, "error": error},
                  status_code=400 if error else 200)


@app.get("/import-example.csv")
def import_example():
    """An example spreadsheet to start from."""
    return Response(csvimport.example_csv(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="airwave-example.csv"'})


@app.post("/import", response_class=HTMLResponse)
async def import_upload(request: Request):
    form = await read_request_form(request)
    upload = form.get("spreadsheet")
    data = await upload.read(csvimport.MAX_BYTES + 1) if hasattr(upload, "read") else b""
    if not data:
        return import_page(request, error="Please choose a CSV file first.")
    if len(data) > csvimport.MAX_BYTES:
        return import_page(request, error="That file is too big (the limit is 10 MB).")
    headers, rows = csvimport.read_table(data)
    if not headers or not rows:
        return import_page(request, error="That file doesn't look like a spreadsheet with a "
                                          "row of column names and at least one row under it.")
    token = csvimport.save_upload(data, import_dir())
    series = " ".join(str(form.get("series", "")).split())
    return go_to(request, with_query(f"/import/{token}", series=quote(series)))


def load_import(token: str) -> bytes:
    path = csvimport.upload_path(import_dir(), token)
    if path is None:
        raise HTTPException(status_code=404, detail="That import has expired. Please upload the file again.")
    return path.read_bytes()


@app.get("/import/{token}", response_class=HTMLResponse)
def import_preview(request: Request, token: str, series: str = "",
                   col: list[str] = Query(default=[])):
    """Show what the spreadsheet would change. Nothing is saved yet."""
    data = load_import(token)
    columns = [c if c in csvimport.FIELDS else "" for c in col] or None
    with Session(get_engine()) as session:
        headers, columns, rows = csvimport.prepare(session, data, columns, series or None)
        titles = {}   # how to name each matched episode: its title, else its file name
        for r in rows:
            if r.episode_id:
                ep = session.get(Episode, r.episode_id)
                titles[r.episode_id] = ep.title or (ep.parts[0].name if ep.files else "")
    _h, table = csvimport.read_table(data)
    examples = [next((r[i].strip() for r in table if i < len(r) and r[i].strip()), "")
                for i in range(len(headers))]
    return render(request, "import_preview.html", {
        "token": token, "series": series, "headers": headers, "columns": columns,
        "examples": examples, "fields": csvimport.FIELDS, "titles": titles,
        "to_change": [r for r in rows if r.episode_id and (r.changes or r.errors)],
        "same": [r for r in rows if r.episode_id and not r.changes and not r.errors],
        "unmatched": [r for r in rows if not r.episode_id],
        "row_count": len(rows), "max_rows": csvimport.MAX_ROWS,
    })


@app.post("/import/{token}", response_class=HTMLResponse)
async def import_save(request: Request, token: str):
    form = await read_request_form(request)
    data = load_import(token)
    columns = [c if c in csvimport.FIELDS else "" for c in form.getlist("col")]
    ticked = {int(n) for n in form.getlist("row") if str(n).isdigit()}
    series = str(form.get("series", "")) or None
    saved = 0
    with Session(get_engine()) as session:
        _headers, _columns, rows = csvimport.prepare(session, data, columns, series)
        for row in rows:
            if row.number in ticked and row.episode_id and not row.errors:
                episode = session.get(Episode, row.episode_id)
                old_series = episode.series
                if csvimport.apply_row(episode, row.values):
                    saved += 1
                follow_rename(session, old_series, episode.series)
        session.commit()
    csvimport.upload_path(import_dir(), token).unlink(missing_ok=True)
    return go_to(request, f"/import?saved={saved}")


# ------------------------------------------------------------------ search

SEARCH_PAGE_SIZE = 50


@app.get("/search", response_class=HTMLResponse)
def search_page(request: Request, q: str = "", page: int = 1):
    """Series and episodes matching the words typed in the search box."""
    q = q.strip()[:200]
    series, genre_list, files, snippets, total = [], [], [], {}, 0
    page = max(1, page)
    if q:
        with Session(get_engine()) as session:
            words = words_of(q)
            # A series matches by its name and its genres.
            series = [s for s in all_series(session)
                      if s["name"] and all(w in " ".join([s["name"], *s["genres"]]).lower()
                                           for w in words)][:12]
            genre_list = [(g, n) for g, n in genres.with_counts(session)
                          if all(w in g.lower() for w in words)]
            found, total = search(session, q, SEARCH_PAGE_SIZE, (page - 1) * SEARCH_PAGE_SIZE)
            snippets = dict(found)
            # Each episode is shown by its first file (with all parts).
            rows = session.scalars(select(AudioFile).where(
                AudioFile.episode_id.in_(snippets), FIRST_PARTS).options(WITH_PARTS)).unique().all()
            by_episode = {f.episode_id: f for f in rows}
            files = [by_episode[e] for e in snippets if e in by_episode]
    pages = max(1, -(-total // SEARCH_PAGE_SIZE))
    return render(request, "search.html", {
        "q": q, "series": series, "genre_list": genre_list, "files": files, "snippets": snippets, "total": total,
        "page": page, "pages": pages, "rows": total,
        "first_index": (page - 1) * SEARCH_PAGE_SIZE + 1,
        "pager_url": with_query("/search", q=quote(q)) + "&page=",
    })


# ------------------------------------------------------------ bulk editing


def safe_back(back: str | None) -> str:
    """Where to return to after a form: only addresses inside the app."""
    return back if back and back.startswith("/") and not back.startswith("//") else "/"


def with_query(path: str, **values) -> str:
    """'/library' + changed=3 -> '/library?changed=3' (or '&changed=3')."""
    extra = "&".join(f"{k}={v}" for k, v in values.items() if v)
    return path + (("&" if "?" in path else "?") + extra if extra else "")


def chosen_episodes(session: Session, ids: list[int], series: str) -> list[Episode]:
    """The episodes picked for bulk editing: ticked ones, or a whole series."""
    if series:
        query = select(Episode).where(Episode.series == series)
    else:
        query = select(Episode).where(Episode.id.in_(ids[:5000]))
    return list(session.scalars(query.order_by(Episode.air_year, Episode.air_month,
                                               Episode.air_day, Episode.title)))


def render_bulk(request: Request, episodes, ids, series, back, typed=None, errors=None):
    return render(request, "bulk_edit.html", {
        "episodes": episodes, "ids": [e.id for e in episodes] if not series else [],
        "series": series, "back": safe_back(back), "fields": BULK_FIELDS,
        "time_zones": TIME_ZONES, "typed": typed or {}, "errors": errors or {},
    }, status_code=400 if errors else 200)


@app.get("/episodes/edit", response_class=HTMLResponse)
def bulk_edit_page(request: Request, ids: list[int] = Query(default=[]),
                   whole_series: str = "", back: str = "/"):
    with Session(get_engine()) as session:
        episodes = chosen_episodes(session, ids, whole_series)
    return render_bulk(request, episodes, ids, whole_series, back)


@app.post("/episodes/edit", response_class=HTMLResponse)
async def bulk_edit_save(request: Request):
    form = await read_request_form(request)
    ids = [int(v) for v in form.getlist("ids") if str(v).isdigit()]
    series, back = form.get("whole_series", ""), safe_back(form.get("back"))
    changes, time, errors = read_bulk_form(form)
    with Session(get_engine()) as session:
        episodes = chosen_episodes(session, ids, series)
        if errors or not episodes:
            return render_bulk(request, episodes, ids, series, back, dict(form),
                               errors or {"none": "No episodes were ticked."})
        old_names = {e.series for e in episodes}
        changed = skipped = 0
        for episode in episodes:
            did, missed = apply_bulk(episode, changes, time)
            changed += did
            skipped += missed
        if changes.get("series"):
            for old in old_names:
                follow_rename(session, old, changes["series"])
            back = series_url(changes["series"])   # the series' new page
        elif "series" in changes:
            back = series_url(None)
        session.commit()
    return go_to(request, with_query(back, changed=str(changed), skipped=str(skipped)))


@app.post("/episodes/played")
async def mark_played(request: Request):
    """Mark the ticked episodes (or one) as played, or as not played
    (which also forgets where listening stopped)."""
    form = await read_request_form(request)
    ids = [int(v) for v in form.getlist("ids") if str(v).isdigit()]
    played, back = form.get("played") == "1", safe_back(form.get("back"))
    with Session(get_engine()) as session:
        episodes = chosen_episodes(session, ids, "")
        listening.mark(session, episodes, played)
        session.commit()
    return go_to(request, with_query(back, marked=str(len(episodes)),
                                     played="1" if played else "0"))


@app.post("/listening/{episode_id}/dismiss")
def dismiss_listening(request: Request, episode_id: int):
    """Take an episode off the home page's "Continue listening" row
    (its place is kept, so Resume still works)."""
    with Session(get_engine()) as session:
        episode = session.get(Episode, episode_id)
        if episode is None:
            raise HTTPException(status_code=404, detail="No such episode")
        listening.dismiss(session, episode)
        session.commit()
    return go_to(request, "/")


@app.post("/listening/{episode_id}", status_code=204)
async def save_listening_place(request: Request, episode_id: int):
    """The player bar reporting where it is (or that it reached the end)."""
    form = await read_request_form(request)
    try:
        file_id, seconds = int(form.get("file", "")), float(form.get("at", 0))
    except ValueError:
        raise HTTPException(status_code=400, detail="Which part, and where?")
    with Session(get_engine()) as session:
        episode = session.get(Episode, episode_id)
        if episode is None:
            raise HTTPException(status_code=404, detail="No such episode")
        listening.save_place(session, episode, file_id, seconds, form.get("finished") == "1")
        session.commit()
    return Response(status_code=204)


def picture_file(art_hash: str) -> Path | None:
    """The file of one of the app's pictures (from a scan, or uploaded)."""
    if not HASH_PATTERN.match(art_hash or ""):
        return None
    return next((p for p in (art_path(art_dir(), art_hash), art_path(upload_dir(), art_hash))
                 if p.is_file()), None)


def export_plan(session: Session, ids: list[int], whole_series: str, series: list[str] = ()):
    """What an export holds: ticked episodes, a whole series, or (from the
    Advanced page) several whole series."""
    if series:
        episodes = list(session.scalars(
            select(Episode).where(Episode.series.in_(series))
            .order_by(Episode.series, Episode.air_year, Episode.air_month, Episode.air_day,
                      Episode.title)))
    else:
        episodes = chosen_episodes(session, ids, whole_series)
    export.give_ids(episodes)
    session.commit()
    return export.make_plan(session, episodes, LIBRARY_DIR, picture_file)


@app.get("/export", response_class=HTMLResponse)
def export_page(request: Request, ids: list[int] = Query(default=[]),
                whole_series: str = "", series: list[str] = Query(default=[]), back: str = "/"):
    """What an export will hold, with the button to download it."""
    series = sorted(set(filter(None, series)), key=sort_key)
    with Session(get_engine(), expire_on_commit=False) as session:
        plan = export_plan(session, ids, whole_series, series)
    if series:
        query = urlencode([("series", name) for name in series])
    elif whole_series:
        query = urlencode([("whole_series", whole_series)])
    else:
        query = urlencode([("ids", e.id) for e in plan.episodes])
    return render(request, "export.html", {
        "plan": plan, "series": whole_series, "several": series, "back": safe_back(back),
        "download": f"/export/download?{query}",
        "file_name": export.zip_name(whole_series or None, len(plan.episodes), series),
    })


@app.get("/export/download")
def export_download(ids: list[int] = Query(default=[]), whole_series: str = "",
                    series: list[str] = Query(default=[])):
    """The zip itself, made while it downloads."""
    series = sorted(set(filter(None, series)), key=sort_key)
    with Session(get_engine(), expire_on_commit=False) as session:
        plan = export_plan(session, ids, whole_series, series)
        for episode in plan.episodes:       # everything the zip needs, loaded now
            episode.parts
        session.expunge_all()
    if not plan.items:
        raise HTTPException(status_code=404, detail="Nothing to export")
    name = export.zip_name(whole_series or None, len(plan.episodes), series)
    work_dir = Path(get_engine().url.database).parent / "export-temp"
    return StreamingResponse(export.stream_zip(plan, work_dir), media_type="application/zip",
                             headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@app.get("/delete", response_class=HTMLResponse)
def delete_page(request: Request, ids: list[int] = Query(default=[]), back: str = "/library"):
    """Which files deleting these episodes would remove, and the button to
    do it. Nothing is deleted until that button is pressed."""
    with Session(get_engine(), expire_on_commit=False) as session:
        episodes = chosen_episodes(session, ids, "")
        plan = deleting.make_plan(episodes, LIBRARY_DIR)
        firsts = {e.id: e.parts[0] for e in episodes if e.files}
        for f in plan.files + plan.missing:
            f.episode                     # (loaded now, for the page)
        session.expunge_all()
    return render(request, "delete.html", {"plan": plan, "firsts": firsts,
                                           "back": safe_back(back)})


@app.post("/delete", response_class=HTMLResponse)
async def delete_episodes(request: Request):
    """Delete the episodes' files from the disk, and the episodes from the
    app. For good: only after the confirmation page."""
    form = await read_request_form(request)
    ids = [int(v) for v in form.getlist("ids") if str(v).isdigit()]
    back = safe_back(form.get("back"))
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the delete page first")
    with Session(get_engine()) as session:
        episodes = chosen_episodes(session, ids, "")
        series = next((e.series for e in episodes if e.series), None)
        result = deleting.delete_episodes(session, episodes, LIBRARY_DIR)
        session.commit()
        if back.startswith("/files/") or back.startswith("/series/episodes"):
            # That page may be gone now: the series' page if it's still
            # there, else the library.
            still = series and one_series(session, series)
            if back.startswith("/files/") or not still:
                back = series_url(series) if still else "/library"
    if result.problems:
        return render(request, "deleted.html", {"result": result, "back": back})
    return go_to(request, with_query(back, deleted=str(result.deleted),
                                     freed=str(result.freed)))


@app.get("/tags/write", response_class=HTMLResponse)
def write_tags_page(request: Request, ids: list[int] = Query(default=[]), whole_series: str = "",
                    back: str = "/library"):
    """Preview: every file of these episodes (ticked ones, or a whole
    series), and each tag writing their details would change. Nothing is
    written until the button is pressed."""
    with Session(get_engine(), expire_on_commit=False) as session:
        episodes = chosen_episodes(session, ids, whole_series)
        plans = tagwriting.plan_episodes(episodes, LIBRARY_DIR)
        for plan in plans:
            plan.file.episode             # (loaded now, for the page)
        session.expunge_all()
    to_write = [p for p in plans if p.problem is None and not p.up_to_date]
    problems = [p for p in plans if p.problem]
    changed: dict[str, int] = {}
    for plan in to_write:
        for change in plan.changes:
            changed[change.label] = changed.get(change.label, 0) + 1
    shown = plans if len(plans) == 1 else [p for p in plans if not p.up_to_date][:tagwriting.SHOWN]
    return render(request, "write_tags.html", {
        "plans": plans, "episodes": episodes, "back": safe_back(back), "whole_series": whole_series,
        "to_write": to_write, "problems": problems, "shown": shown, "changed": changed,
        "up_to_date": sum(1 for p in plans if p.up_to_date and not p.no_details),
        "no_details": sum(1 for p in plans if p.no_details),
        "busy": tagwriting.busy() or renaming.busy()})


@app.post("/tags/write", response_class=HTMLResponse)
async def write_tags_now(request: Request):
    """Write the episodes' details into their files' tags: only after the
    preview page (owner's choice, 2026-11-09). A few files are written
    straight away; more go to the background, with a progress page."""
    form = await read_request_form(request)
    ids = [int(v) for v in form.getlist("ids") if str(v).isdigit()]
    whole_series = str(form.get("whole_series") or "")
    back = safe_back(form.get("back"))
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the preview page first")
    if tagwriting.busy():
        return go_to(request, "/tags/writing")
    if renaming.busy():
        return go_to(request, "/advanced/renaming")
    with Session(get_engine()) as session:
        episodes = chosen_episodes(session, ids, whole_series)
        files = sum(len(e.parts) for e in episodes)
        if files > tagwriting.AT_ONCE:
            tagwriting.start(get_engine(), LIBRARY_DIR, [e.id for e in episodes], files, back)
            return go_to(request, "/tags/writing")
        export.give_ids(episodes)
        session.commit()
        job = tagwriting.Job(episode_ids=[], files=files, back=back)
        for episode in episodes:
            for f in episode.parts:
                tagwriting.write_one(job, f, episode, LIBRARY_DIR)
                session.commit()
    if job.problems:
        return render(request, "tags_written.html", {"job": job, "back": back})
    return go_to(request, with_query(back, tags_written=str(job.written)))


# ------------------------------------------------------------ the Advanced page

def all_episodes_with_files(session: Session) -> list[Episode]:
    """Every episode that has a recording, by series and air date."""
    return list(session.scalars(
        select(Episode).where(Episode.files.any(AudioFile.missing.is_(False)))
        .order_by(Episode.series, Episode.air_year, Episode.air_month, Episode.air_day,
                  Episode.title)))


@app.get("/advanced", response_class=HTMLResponse)
def advanced_page(request: Request):
    """Radio's Advanced page: power-user tools that work on the whole
    library at once. Reached from Settings (Advanced Tools, while in
    radio). Each kind has its own (audiobooks: /audiobooks/advanced)."""
    with Session(get_engine()) as session:
        files = session.scalar(select(func.count(AudioFile.id)).where(AudioFile.missing.is_(False)))
        episodes = session.scalar(select(func.count(Episode.id))
                                  .where(Episode.files.any(AudioFile.missing.is_(False))))
        convert_info = library_convert_info(session)
    return render(request, "advanced.html", {"files": files, "episodes": episodes,
                                             "busy": tagwriting.busy(), "renaming": renaming.busy(),
                                             **convert_info})


@app.get("/audiobooks/advanced", response_class=HTMLResponse)
def audiobooks_advanced_page(request: Request, remade: int | None = None):
    """Audiobooks' Advanced page: the files made for their podcast feeds."""
    with Session(get_engine()) as session:
        summary = bookfeeds.files_summary(session)
    return render(request, "books_advanced.html", {"summary": summary, "remade": remade,
                                                   "can_make": convert.available()})


@app.get("/audiobooks/advanced/feed-files", response_class=HTMLResponse)
def audiobooks_feed_files(request: Request):
    """The feed files' box, asked for every few seconds while files are made."""
    with Session(get_engine()) as session:
        summary = bookfeeds.files_summary(session)
    return templates.TemplateResponse(request, "_book_feed_files.html", {"summary": summary})


@app.post("/audiobooks/advanced/remake")
def audiobooks_remake_files(request: Request):
    """Make every audiobook feed's files again, in the background."""
    with Session(get_engine()) as session:
        count = bookfeeds.remake_all(session)
    return go_to(request, f"/audiobooks/advanced?remade={count}")


@app.get("/podcasts/advanced", response_class=HTMLResponse)
def podcasts_advanced_page(request: Request):
    """Podcasts' Advanced page: nothing yet."""
    return render(request, "podcasts_advanced.html", {})


def podcast_settings(session: Session) -> dict:
    """The Settings page's Podcasts choices, and what they are now (the
    Podcast Index key's last 4 characters only: the secret is never shown)."""
    key = settings.get(session, podcasts.INDEX_KEY)
    return {"index_key_end": key[-4:] if key and settings.get(session, podcasts.INDEX_SECRET) else None,
            "check_hours": podcast_schedule.check_hours(session),
            "check_choices": podcast_schedule.CHECK_CHOICES,
            "at_once": podcast_downloads.at_once(session), "at_once_choices": podcast_downloads.AT_ONCE_CHOICES,
            "at_once_default": podcast_downloads.AT_ONCE_DEFAULT}


def keep_free_settings(session: Session) -> dict:
    """The Storage section's "Keep free on the disk" choice."""
    return {"gb": diskspace.spare_bytes(session) // diskspace.GB, "choices": diskspace.SPARE_CHOICES,
            "default": 25}


# Help: plain-language pages for anyone who installs the app, opened in a
# new tab from the "?" in the top bar and the "?" beside a page's
# heading. Each kind of media gets its own page; "/help" is Getting
# started. Desktop only (the mobile version is for listening).
HELP_PAGES = {"podcasts": "help_podcasts.html"}
templates.env.globals["help_pages"] = HELP_PAGES


@app.get("/help", response_class=HTMLResponse)
def help_start(request: Request):
    """Help: Getting started, and the list of what else Help covers."""
    return render(request, "help.html", {"topic": "start", "disk_warning": None})


@app.get("/help/{topic}", response_class=HTMLResponse)
def help_topic(request: Request, topic: str):
    """Help for one kind of media."""
    if topic not in HELP_PAGES:
        raise HTTPException(status_code=404, detail="No such help page")
    return render(request, HELP_PAGES[topic], {"topic": topic, "disk_warning": None})


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: bool = False, index: str = ""):
    """Settings (the cog in the top bar): the order of the kinds of media,
    your time zone, podcasts' choices, and the way to the Advanced tools."""
    with Session(get_engine()) as session:
        values = {"time_zone": settings.time_zone(session)}
        pods = podcast_settings(session)
        keep_free = keep_free_settings(session)
    return render(request, "settings.html", {"values": values, "errors": {}, "saved": saved,
                                             "time_zones": TIME_ZONES, "pods": pods, "keep_free": keep_free,
                                             "index": index})


@app.get("/settings/storage", response_class=HTMLResponse)
def settings_storage(request: Request):
    """The Settings page's Storage readout (asked for once the page is
    showing, since adding up a big library's files takes a moment)."""
    disks = storage.measure({storage.RADIO: LIBRARY_DIR, storage.AUDIOBOOKS: AUDIOBOOKS_DIR,
                             storage.PODCASTS: PODCASTS_DIR,
                             storage.APP_DATA: DATA_DIR, storage.INBOX: INBOX_DIR})
    return templates.TemplateResponse(request, "_storage.html", {"disks": disks})


@app.post("/settings/podcasts", response_class=HTMLResponse)
def save_podcast_settings(request: Request, check_hours: int = Form(-1), at_once: int | None = Form(None)):
    """Podcasts' choices: how often shows are checked by themselves, and
    how many episodes download at once."""
    if check_hours not in podcast_schedule.CHECK_CHOICES or (
            at_once is not None and at_once not in podcast_downloads.AT_ONCE_CHOICES):
        raise HTTPException(status_code=400, detail="Pick from the lists.")
    with Session(get_engine()) as session:
        settings.put(session, "podcast_check_hours", str(check_hours))
        if at_once is not None:
            settings.put(session, podcast_downloads.AT_ONCE_SETTING, str(at_once))
        session.commit()
    podcast_schedule.wake()
    podcast_downloads.wake()
    return go_to(request, "/settings?saved=1#podcasts-heading")


@app.post("/settings/podcast-index", response_class=HTMLResponse)
def save_podcast_index(request: Request, key: str = Form(""), secret: str = Form(""), remove: str = Form("")):
    """Podcast Index's key and secret (from a free account on
    api.podcastindex.org), checked with a small search before they're
    kept. Remove takes them out. An empty secret keeps the saved one."""
    with Session(get_engine()) as session:
        if remove:
            settings.put(session, podcasts.INDEX_KEY, None)
            settings.put(session, podcasts.INDEX_SECRET, None)
            session.commit()
            return go_to(request, "/settings?index=removed#podcast-index")
        key = key.strip()
        secret = secret.strip() or (settings.get(session, podcasts.INDEX_SECRET) or "")
    if not key or not secret:
        return go_to(request, "/settings?index=missing#podcast-index")
    try:
        podcasts.search_index("radio", key, secret, limit=1)
        outcome = "ok"
    except podcasts.BadIndexKey:
        return go_to(request, "/settings?index=bad#podcast-index")
    except podcasts.CantFetch:
        outcome = "unchecked"                  # kept anyway: it may just be offline now
    with Session(get_engine()) as session:
        settings.put(session, podcasts.INDEX_KEY, key)
        settings.put(session, podcasts.INDEX_SECRET, secret)
        session.commit()
    return go_to(request, f"/settings?index={outcome}#podcast-index")


@app.post("/settings/keep-free", response_class=HTMLResponse)
def save_keep_free(request: Request, keep_free_gb: int = Form(-1)):
    """How much room the app always leaves free on the disk."""
    if keep_free_gb not in diskspace.SPARE_CHOICES:
        raise HTTPException(status_code=400, detail="Pick from the list.")
    with Session(get_engine()) as session:
        settings.put(session, diskspace.SETTING, str(keep_free_gb))
        session.commit()
        diskspace.spare_bytes(session)        # (the helpers' copy of the choice)
    podcast_downloads.wake()
    return go_to(request, "/settings?saved=1#storage-heading")


@app.post("/settings/kinds", response_class=HTMLResponse)
async def move_kind(request: Request):
    """Move a kind of media up or down the order ("move" is "radio:up",
    "podcasts:down" and so on), or, without "move", show just the ticked
    ones ("show"; at least one). Saved straight away."""
    form = await read_request_form(request)
    name, _, way = str(form.get("move", "")).partition(":")
    with Session(get_engine()) as session:
        if not name:
            if kinds.show_only(session, [str(v) for v in form.getlist("show")]):
                session.commit()
                return go_to(request, "/settings?saved=1#kinds-heading")
            return go_to(request, "/settings")
        if kinds.move(session, name, up=way == "up"):
            session.commit()
    return go_to(request, f"/settings?saved=1#kind-{name}" if name in kinds.KINDS else "/settings")


@app.post("/settings", response_class=HTMLResponse)
async def save_settings(request: Request):
    values, errors = settings.read_form(await read_request_form(request))
    if errors:
        with Session(get_engine()) as session:
            pods = podcast_settings(session)
            keep_free = keep_free_settings(session)
        return render(request, "settings.html", {"values": values, "errors": errors, "saved": False,
                                                 "time_zones": TIME_ZONES, "pods": pods, "keep_free": keep_free},
                      status_code=400)
    with Session(get_engine()) as session:
        settings.save(session, values)
        session.commit()
    return go_to(request, "/settings?saved=1")


@app.get("/advanced/export", response_class=HTMLResponse)
def advanced_export_page(request: Request):
    """Every series with a tick box, to export the ticked ones together."""
    with Session(get_engine()) as session:
        found = [s for s in all_series(session) if s["name"] is not None]
    return render(request, "advanced_export.html", {"series": found})


@app.get("/advanced/join", response_class=HTMLResponse)
def advanced_join_page(request: Request):
    """Join multi-part episodes: the series with episodes in several parts,
    with tick boxes."""
    with Session(get_engine()) as session:
        found = joining.series_with_parts(session)
    return render(request, "advanced_join.html", {"series": found})


JOIN_SHOWN = 300     # episodes listed on the preview (the totals count them all)


@app.get("/advanced/join/preview", response_class=HTMLResponse)
def advanced_join_preview(request: Request, series: list[str] = Query(default=[])):
    """What joining the ticked series' multi-part episodes would do. Nothing
    is changed here."""
    series = sorted(set(filter(None, series)), key=sort_key)
    with Session(get_engine()) as session:
        plans = joining.plans_for(session, series, LIBRARY_DIR) if series else []
        session.expunge_all()
    ready = [p for p in plans if not p.problem]
    return render(request, "advanced_join_preview.html", {
        "series": series, "ready": ready[:JOIN_SHOWN], "ready_count": len(ready),
        "quick": sum(1 for p in ready if p.quick), "blocked": [p for p in plans if p.problem],
        "files": sum(len(p.parts) for p in ready), "busy": joining.busy()})


@app.post("/advanced/join", response_class=HTMLResponse)
async def advanced_join_start(request: Request):
    """Join the ticked series' multi-part episodes (confirmed on the
    preview), in the background, one at a time."""
    form = await read_request_form(request)
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the preview page first")
    series = sorted(set(filter(None, form.getlist("series"))), key=sort_key)
    if not joining.busy() and series:
        with Session(get_engine()) as session:
            ids = [p.episode.id for p in joining.plans_for(session, series, LIBRARY_DIR)
                   if not p.problem]
        joining.start(get_engine(), LIBRARY_DIR, ids, art_dir())
    return go_to(request, "/advanced/joining")


@app.get("/advanced/joining", response_class=HTMLResponse)
def advanced_joining_page(request: Request):
    """Progress of joining, with Stop; then what happened."""
    if joining.current_job() is None:
        return go_to(request, "/advanced/join")
    return render(request, "joining.html", {"job": joining.current_job()})


@app.get("/advanced/joining/status", response_class=HTMLResponse)
def advanced_joining_status(request: Request):
    """The progress box, asked for every couple of seconds while joining."""
    return templates.TemplateResponse(request, "_joining.html", {"job": joining.current_job()})


@app.post("/advanced/joining/stop", response_class=HTMLResponse)
def advanced_joining_stop(request: Request):
    joining.stop()
    return go_to(request, "/advanced/joining")


@app.get("/advanced/tags", response_class=HTMLResponse)
def advanced_tags_page(request: Request):
    """Preview for writing details into every file: the totals, and the
    changes for the first files as an example (reading every file's tags
    first would take too long on a big library; the writing itself checks
    each file and skips those already up to date)."""
    with Session(get_engine(), expire_on_commit=False) as session:
        episodes = all_episodes_with_files(session)
        files = sum(len(e.files) for e in episodes)
        sample, count = [], 0
        for episode in episodes:
            if count >= tagwriting.SHOWN:
                break
            sample.append(episode)
            count += len(episode.parts)
        plans = tagwriting.plan_episodes(sample, LIBRARY_DIR)
        for plan in plans:
            plan.file.episode
        session.expunge_all()
    return render(request, "write_tags.html", {
        "plans": plans, "episodes": sample, "back": "/advanced", "whole_series": "",
        "whole_library": {"episodes": len(episodes), "files": files},
        "to_write": [p for p in plans if p.problem is None and not p.up_to_date],
        "problems": [p for p in plans if p.problem], "changed": {},
        "shown": [p for p in plans if not p.up_to_date],
        "up_to_date": 0, "no_details": 0, "busy": tagwriting.busy() or renaming.busy()})


@app.post("/advanced/tags", response_class=HTMLResponse)
async def advanced_tags_now(request: Request):
    """Write every episode's details into its files, in the background."""
    form = await read_request_form(request)
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the preview page first")
    if renaming.busy():
        return go_to(request, "/advanced/renaming")
    if not tagwriting.busy():
        with Session(get_engine()) as session:
            episodes = all_episodes_with_files(session)
            tagwriting.start(get_engine(), LIBRARY_DIR, [e.id for e in episodes],
                             sum(len(e.files) for e in episodes), "/advanced")
    return go_to(request, "/tags/writing")


@app.get("/advanced/organize", response_class=HTMLResponse)
def advanced_organize_page(request: Request):
    """Preview for renaming and organizing every file: the totals, and the
    first files' old and new names."""
    with Session(get_engine(), expire_on_commit=False) as session:
        episodes = all_episodes_with_files(session)
        moves = renaming.plan(session, episodes, LIBRARY_DIR)
        session.expunge_all()
    to_do = [m for m in moves if m.to_do]
    return render(request, "organize.html", {
        "moves": moves, "episodes": episodes, "back": "/advanced", "whole_series": "",
        "whole_library": True, "to_do": to_do, "shown": to_do[:renaming.SHOWN],
        "up_to_date": [m for m in moves if m.up_to_date],
        "no_details": [m for m in moves if m.no_details],
        "problems": [m for m in moves if m.problem],
        "folders": len({m.new_folder for m in to_do if m.new_folder != m.file.folder}),
        "busy": tagwriting.busy() or renaming.busy()})


@app.post("/advanced/organize", response_class=HTMLResponse)
async def advanced_organize_now(request: Request):
    """Rename and organize every file, in the background."""
    form = await read_request_form(request)
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the preview page first")
    if tagwriting.busy():
        return go_to(request, "/tags/writing")
    if not renaming.busy():
        with Session(get_engine()) as session:
            ids = [e.id for e in all_episodes_with_files(session)]
        renaming.start(get_engine(), LIBRARY_DIR, ids, "The whole library", afterwards=run_scan)
    return go_to(request, "/advanced/renaming")


@app.get("/advanced/renaming", response_class=HTMLResponse)
def advanced_renaming_page(request: Request):
    """Progress of renaming the whole library, with Stop; then what happened."""
    if renaming.current_job() is None:
        return go_to(request, "/advanced")
    return render(request, "renaming.html", {"job": renaming.current_job()})


@app.get("/advanced/renaming/status", response_class=HTMLResponse)
def advanced_renaming_status(request: Request):
    """The progress box, asked for every couple of seconds while renaming."""
    return templates.TemplateResponse(request, "_renaming.html", {"job": renaming.current_job()})


@app.post("/advanced/renaming/stop", response_class=HTMLResponse)
def advanced_renaming_stop(request: Request):
    renaming.stop()
    return go_to(request, "/advanced/renaming")


@app.get("/tags/writing", response_class=HTMLResponse)
def tags_writing_page(request: Request):
    """Progress of writing tags in the background, with Stop; then what happened."""
    job = tagwriting.current_job()
    if job is None:
        return go_to(request, "/library")
    return render(request, "tags_writing.html", {"job": job})


@app.get("/tags/writing/status", response_class=HTMLResponse)
def tags_writing_status(request: Request):
    """The progress box, asked for every couple of seconds while writing."""
    return templates.TemplateResponse(request, "_tags_writing.html", {"job": tagwriting.current_job()})


@app.post("/tags/writing/stop", response_class=HTMLResponse)
def tags_writing_stop(request: Request):
    tagwriting.stop()
    return go_to(request, "/tags/writing")


@app.get("/organize", response_class=HTMLResponse)
def organize_page(request: Request, ids: list[int] = Query(default=[]), whole_series: str = "",
                  back: str = "/library"):
    """Preview: every file of these episodes (ticked ones, or a whole
    series), its name and folder now, and what they'd become. Nothing is
    moved until the button is pressed."""
    with Session(get_engine(), expire_on_commit=False) as session:
        episodes = chosen_episodes(session, ids, whole_series)
        moves = renaming.plan(session, episodes, LIBRARY_DIR)
        session.expunge_all()
    to_do = [m for m in moves if m.to_do]
    return render(request, "organize.html", {
        "moves": moves, "episodes": episodes, "back": safe_back(back),
        "whole_series": whole_series, "to_do": to_do, "shown": to_do[:renaming.SHOWN],
        "up_to_date": [m for m in moves if m.up_to_date],
        "no_details": [m for m in moves if m.no_details],
        "problems": [m for m in moves if m.problem],
        "folders": len({m.new_folder for m in to_do if m.new_folder != m.file.folder}),
        "busy": tagwriting.busy() or renaming.busy()})


@app.post("/organize", response_class=HTMLResponse)
async def organize_now(request: Request):
    """Rename and move the files: only after the preview page (owner's
    choice, 2026-11-10). Every move is written down, so it can be put back."""
    form = await read_request_form(request)
    ids = [int(v) for v in form.getlist("ids") if str(v).isdigit()]
    whole_series = str(form.get("whole_series") or "")
    back = safe_back(form.get("back"))
    if form.get("confirm") != "yes":
        raise HTTPException(status_code=400, detail="Please confirm on the preview page first")
    if tagwriting.busy():
        return go_to(request, "/tags/writing")
    if renaming.busy():
        return go_to(request, "/advanced/renaming")
    with Session(get_engine()) as session:
        episodes = chosen_episodes(session, ids, whole_series)
        label = whole_series or (episodes[0].series if len(episodes) == 1 and episodes[0].series
                                 else f"{len(episodes)} episode{'' if len(episodes) == 1 else 's'}")
        moves = renaming.plan(session, episodes, LIBRARY_DIR)
        result = renaming.rename(session, moves, LIBRARY_DIR, label)
    if result.pictures or result.folders_removed:
        run_scan()                         # (folder pictures moved: look again)
    return render(request, "organized.html", {"result": result, "back": back, "undone": False})


@app.get("/organize/history", response_class=HTMLResponse)
def organize_history(request: Request):
    """Past renames, newest first, each with a button to put it back."""
    with Session(get_engine(), expire_on_commit=False) as session:
        batches = session.scalars(select(RenameBatch).order_by(RenameBatch.id.desc())
                                  .limit(renaming.HISTORY)).all()
        rows = [renaming.summary(batch) for batch in batches]
        session.expunge_all()
    return render(request, "organize_history.html", {"rows": rows})


@app.post("/organize/{batch_id}/undo", response_class=HTMLResponse)
async def organize_undo(request: Request, batch_id: int):
    """Put a batch of renamed files back where they were."""
    form = await read_request_form(request)
    back = safe_back(form.get("back"))
    with Session(get_engine()) as session:
        batch = session.get(RenameBatch, batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="No such batch of renamed files")
        result = renaming.put_back(session, batch, LIBRARY_DIR)
    if result.pictures or result.folders_removed:
        run_scan()
    return render(request, "organized.html", {"result": result, "back": back, "undone": True})


@app.get("/series/rename", response_class=HTMLResponse)
def rename_page(request: Request, name: str = "", error: str | None = None, typed: str = ""):
    with Session(get_engine()) as session:
        totals = series_or_404(session, name)
        others = [s["name"] for s in all_series(session) if s["name"] and s["name"] != name]
    return render(request, "rename.html", {"name": name, "totals": totals, "error": error,
                                           "typed": typed or name, "others": others},
                  status_code=400 if error else 200)


@app.post("/series/rename", response_class=HTMLResponse)
async def rename_save(request: Request, name: str = ""):
    new = " ".join(str((await read_request_form(request)).get("new_name", "")).split())
    if not new:
        return rename_page(request, name, "Please type the new name.", new)
    with Session(get_engine()) as session:
        series_or_404(session, name)
        if new != name:
            count = rename_series(session, name, new)
            follow_rename(session, name, new)
            session.commit()
        else:
            count = 0
    return go_to(request, with_query(series_url(new), renamed=str(count)))


def series_or_404(session: Session, name: str | None) -> dict:
    totals = one_series(session, name) if name else None
    if totals is None:
        raise HTTPException(status_code=404, detail="No episodes in that series")
    return totals


@app.get("/series/picture", response_class=HTMLResponse)
def series_picture_page(request: Request, name: str = "", error: str | None = None):
    """Upload a picture for a series, or remove one."""
    with Session(get_engine()) as session:
        totals = series_or_404(session, name)
    return render(request, "series_picture.html",
                  {"name": name, "totals": totals, "error": error},
                  status_code=400 if error else 200)


@app.post("/series/picture", response_class=HTMLResponse)
async def upload_series_picture(request: Request, name: str = ""):
    with Session(get_engine()) as session:
        series_or_404(session, name)
    art_hash, error = await picture_from_form(request)
    if art_hash:
        with Session(get_engine()) as session:
            set_uploaded_picture(session, name, art_hash)
            session.commit()
        return go_to(request, series_url(name))
    return series_picture_page(request, name, error)


@app.post("/series/picture/remove")
def remove_series_picture(request: Request, name: str = ""):
    with Session(get_engine()) as session:
        series_or_404(session, name)
        set_uploaded_picture(session, name, None)
        session.commit()
    return go_to(request, series_url(name))


@app.get("/genre", response_class=HTMLResponse)
def genre_page(request: Request, name: str = ""):
    """One genre: every series that has it, as tiles."""
    with Session(get_engine()) as session:
        genre = genres.spelled(session, name)
        found = in_genre(session, genre) if genre else []
    if not found:
        raise HTTPException(404, "No series has this genre.")
    if genre != name:   # typed with other capitals: go to the usual address
        return RedirectResponse(genre_url(genre), status_code=303)
    return render(request, "genre.html", {"genre": genre, "series": found})


@app.get("/series/genres", response_class=HTMLResponse)
def series_genres_page(request: Request, name: str = ""):
    """Tick a series' genres, or type new ones."""
    with Session(get_engine()) as session:
        totals = series_or_404(session, name)
        known = genres.genres_in_use(session)
    return render(request, "series_genres.html",
                  {"name": name, "totals": totals, "known": known})


@app.post("/series/genres")
async def save_series_genres(request: Request, name: str = ""):
    form = await read_request_form(request)
    wanted = [str(g) for g in form.getlist("genre")]
    wanted += genres.parse_typed(str(form.get("new_genres", "")))
    with Session(get_engine()) as session:
        series_or_404(session, name)
        genres.set_genres(session, name, wanted)
        session.commit()
    return go_to(request, series_url(name))


def render_about_form(request: Request, name: str, text: str, source: str,
                      error: str | None = None):
    return render(request, "series_about.html", {
        "name": name, "text": text, "source": source, "error": error,
        "max_about": MAX_ABOUT, "search": wikipedia_search(name),
    }, status_code=400 if error else 200)


@app.get("/series/about", response_class=HTMLResponse)
def series_about_page(request: Request, name: str = ""):
    """Write a few sentences about a series (or paste them from Wikipedia),
    and where they came from."""
    with Session(get_engine()) as session:
        series_or_404(session, name)
        row = about_row(session, name)
        text, source = (row.text, row.source or "") if row else ("", "")
    return render_about_form(request, name, text, source)


@app.post("/series/about", response_class=HTMLResponse)
async def save_series_about(request: Request, name: str = ""):
    form = await read_request_form(request)
    text, typed_source = str(form.get("about", "")), str(form.get("source", ""))
    source, error = read_source(typed_source)
    with Session(get_engine()) as session:
        series_or_404(session, name)
        if error:
            return render_about_form(request, name, text, typed_source, error)
        set_about(session, name, text, source)
        session.commit()
    return go_to(request, series_url(name))


# ------------------------------------------------------- parts (several files)


@app.get("/files/{file_id}/parts", response_class=HTMLResponse)
def parts_page(request: Request, file_id: int, error: str | None = None):
    """Choose which files are parts of the same broadcast as this one."""
    f = get_file(file_id)
    with Session(get_engine()) as session:
        candidates = nearby_files(session, session.get(AudioFile, file_id, options=[WITH_PARTS]))
        for row in candidates:   # load each one's episode while the database is open
            if row.episode is not None:
                row.episode.files
    return render(request, "parts.html", {"f": f, "candidates": candidates, "error": error})


@app.post("/files/{file_id}/parts")
async def save_parts(request: Request, file_id: int):
    f = get_file(file_id)
    ids = [int(value) for value in (await read_request_form(request)).getlist("part") if value.isdigit()]
    if not ids:
        return go_to(request, f"/files/{file_id}/parts?error=none")
    with Session(get_engine()) as session:
        episode = session.get(AudioFile, file_id).episode
        chosen = session.scalars(select(AudioFile).where(AudioFile.id.in_(ids))).all()
        if episode is None or not chosen:
            raise HTTPException(status_code=400, detail="Nothing to group")
        set_parts(session, episode, list(chosen))
        session.commit()
        first = episode.parts[0].id
    return go_to(request, f"/files/{first}")


@app.get("/groups/suggested", response_class=HTMLResponse)
def suggested_groups(request: Request):
    """Files that are probably parts of one broadcast, for the owner to
    approve or dismiss (nothing is grouped without approval)."""
    with Session(get_engine()) as session:
        found = grouping.suggestions(session)
        shown = found[:grouping.SHOWN]
        grouping.load_files(session, shown)
        for s in shown:   # load what the page shows while the database is open
            for f in s.files:
                f.episode and f.episode.sources
        grouping.mark_seen(session, shown)
        session.commit()
        return render(request, "groups_suggested.html", {
            "suggestions": shown, "total": len(found)})


@app.post("/groups/approve")
async def approve_groups(request: Request):
    form = await read_request_form(request)
    ticked = set(form.getlist("group"))
    with Session(get_engine()) as session:
        made = grouping.approve(session, ticked)
        session.commit()
    return go_to(request, f"/groups/suggested?approved={made}")


@app.post("/groups/dismiss")
async def dismiss_group(request: Request):
    form = await read_request_form(request)
    sig = str(form.get("dismiss") or "")
    with Session(get_engine()) as session:
        match = next((s for s in grouping.suggestions(session) if s.signature == sig), None)
        if match is None:
            return go_to(request, "/groups/suggested")
        grouping.dismiss(session, sig, match.label)
        session.commit()
    return go_to(request, "/groups/suggested?dismissed=1")


# ------------------------------------------------------- file-name review

REVIEW_FIELDS = {"series": "Series", "episode_number": "Ep.", "date": "Aired", "title": "Title"}


def review_rows(session: Session) -> tuple[list[dict], int]:
    """Files whose names suggest something new. Returns (first rows, total)."""
    # (This reads every file name each time. Fine for tens of thousands of
    # files; if it ever gets slow, remember which files were reviewed.)
    rows: list[dict] = []
    total = 0
    query = (
        select(AudioFile.id, AudioFile.folder, AudioFile.name, Episode.series,
               Episode.episode_number, Episode.title, Episode.air_year, Episode.air_month,
               Episode.air_day, Episode.sources_json)
        .join(Episode, AudioFile.episode_id == Episode.id)
        .where(AudioFile.missing.is_(False), FIRST_PARTS)
        .order_by(AudioFile.folder, AudioFile.name)
    )
    for (file_id, folder, name, series, number, title,
         year, month, day, sources_json) in session.execute(query):
        guess = parse_filename(name)
        if guess is None:
            continue
        sources = json.loads(sources_json) if sources_json else {}
        current = {"series": series, "episode_number": number, "title": title,
                   "date": date_text(year, month, day)}
        proposed = {"series": guess.series, "episode_number": guess.episode_number,
                    "title": guess.title, "date": guess.date_text}
        fields = []
        for key in REVIEW_FIELDS:
            source = sources.get("air_date" if key == "date" else key)
            differs = bool(proposed[key]) and proposed[key] != current[key]
            fields.append({
                "key": key, "proposed": proposed[key] or "", "current": current[key] or "",
                "differs": differs,
                # Would replace something the owner typed or confirmed.
                "conflict": differs and bool(current[key]) and source == MANUAL,
            })
        # Only files offering something for a field the owner hasn't set
        # themselves. (Once a card is saved, it doesn't come back.)
        if not any(field["differs"] and not field["conflict"] for field in fields):
            continue
        total += 1
        if len(rows) < REVIEW_LIMIT:
            rows.append({"id": file_id, "folder": folder, "name": name, "fields": fields,
                         "checked": not any(field["conflict"] for field in fields)})
    return rows, total


def render_review(request: Request, rows, total, saved=None, typed=None, errors=None):
    typed = typed or {}
    for row in rows:   # show what was typed, if the form came back with a problem
        if row["id"] in typed:
            row["checked"] = typed[row["id"]]["accept"]
            for field in row["fields"]:
                field["proposed"] = typed[row["id"]][field["key"]]
    return render(request, "review.html", {
        "rows": rows, "total": total, "saved": saved, "errors": errors or {},
        "labels": REVIEW_FIELDS, "limit": REVIEW_LIMIT,
    })


@app.get("/review/filenames", response_class=HTMLResponse)
def review_page(request: Request, saved: int | None = None):
    with Session(get_engine()) as session:
        rows, total = review_rows(session)
    return render_review(request, rows, total, saved=saved)


@app.post("/review/filenames", response_class=HTMLResponse)
async def save_review(request: Request):
    form = await read_request_form(request)
    ids = [int(i) for i in str(form.get("ids", "")).split(",") if i.strip().isdigit()]
    typed: dict[int, dict] = {}
    errors: dict[int, str] = {}
    accepted: dict[int, dict] = {}
    for file_id in ids:
        entry = {key: str(form.get(f"{key}-{file_id}", "")).strip() for key in REVIEW_FIELDS}
        entry["accept"] = form.get(f"accept-{file_id}") is not None
        typed[file_id] = entry
        if not entry["accept"]:
            continue
        date, problem = read_date_text(entry["date"])
        if problem:
            errors[file_id] = problem
            continue
        accepted[file_id] = {"series": entry["series"], "episode_number": entry["episode_number"],
                             "title": entry["title"], "date": date}

    with Session(get_engine()) as session:
        if errors:
            # Save nothing; show the page again with what was typed.
            rows, total = review_rows(session)
            return render_review(request, rows, total, typed=typed, errors=errors)
        saved = 0
        for file_id, values in accepted.items():
            row = session.get(AudioFile, file_id)
            if row is None or row.episode is None:
                continue
            old_series = row.episode.series
            if apply_confirmed(row.episode, values):
                follow_rename(session, old_series, row.episode.series)
                saved += 1
        session.commit()
    return go_to(request, f"/review/filenames?saved={saved}")


@app.get("/audio/{file_id}")
def audio(file_id: int):
    """Stream one recording. The browser can ask for any part of the file
    (a "range"), which is how jumping ahead works without downloading it all.
    Only files the scanner recorded can be played, so nothing outside the
    library is ever sent."""
    row = get_file(file_id)
    path = LIBRARY_DIR / row.folder / row.name
    if row.missing or not path.is_file():
        raise HTTPException(status_code=404, detail="File is missing; try a rescan")
    media_type = AUDIO_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type)


@app.get("/art/{art_hash}.jpg")
def artwork(art_hash: str):
    """A picture, from the app's own copies. Pictures never change (a new
    picture gets a new name), so browsers may keep them for a long time."""
    if not HASH_PATTERN.match(art_hash):
        raise HTTPException(status_code=404, detail="No such picture")
    path = next((p for p in (art_path(art_dir(), art_hash), art_path(upload_dir(), art_hash))
                 if p.is_file()), None)
    if path is None:
        raise HTTPException(status_code=404, detail="No such picture")
    return FileResponse(path, media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/files/{file_id}/art")
def file_art(file_id: int):
    """The picture for a file's episode (for the player bar and a phone's
    lock screen), or "not found" if it has none."""
    f = get_file(file_id)
    with Session(get_engine()) as session:
        art = episode_art(session, f)
    if art is None:
        raise HTTPException(status_code=404, detail="No picture")
    return RedirectResponse(f"/art/{art}.jpg", status_code=307)


# ------------------------------------------------------------------ feeds
# Podcast feeds (RSS) for podcast apps; see app/feeds.py.

MAX_FEED_TITLE, MAX_FEED_DESCRIPTION = 200, 4000
FEED_PAGE_ITEMS = 25    # recordings listed on a feed's page (the first ones)


def get_feed(session: Session, feed_id: int) -> Feed:
    feed = session.get(Feed, feed_id)
    if feed is None:
        raise HTTPException(status_code=404, detail="No such feed")
    return feed


def server_address(request: Request) -> str:
    """This server's address as the browser (or podcast app) reached it."""
    return str(request.base_url).rstrip("/")


def read_feed_form(form) -> tuple[dict, dict]:
    values = {"title": str(form.get("title", "")).strip(),
              "description": str(form.get("description", "")).strip(),
              "author": str(form.get("author", "")).strip(),
              "order": "newest" if form.get("order") == "newest" else "oldest"}
    errors = {}
    if len(values["author"]) > MAX_FEED_TITLE:
        errors["author"] = f"Keep the author under {MAX_FEED_TITLE} characters."
    if not values["title"]:
        errors["title"] = "Give the podcast a name."
    elif len(values["title"]) > MAX_FEED_TITLE:
        errors["title"] = f"Keep the name under {MAX_FEED_TITLE} characters."
    if len(values["description"]) > MAX_FEED_DESCRIPTION:
        errors["description"] = f"Keep the description under {MAX_FEED_DESCRIPTION} characters."
    return values, errors


@app.get("/feeds", response_class=HTMLResponse)
def feeds_page(request: Request):
    """All the podcast feeds, newest first."""
    with Session(get_engine(), expire_on_commit=False) as session:
        special = onthisday.the_feed(session)
        session.commit()
        rows = [{"feed": special, "art": feeds.feed_picture(session, special,
                                                            feeds.feed_items(session, special)),
                 "on_this_day": onthisday.status(session, special)}]
        for feed in session.scalars(select(Feed).where(Feed.kind.is_(None))
                                    .order_by(Feed.created_at.desc())):
            rolling.bring_up_to_date(session, feed)
            found = feeds.feed_items(session, feed)
            status = (rolling.status(session, feed, feeds.feed_episodes(session, feed))
                      if feed.rolling else None)
            rows.append({"feed": feed, "recordings": len(found),
                         "episodes": len({i.episode.id for i in found}),
                         "art": feeds.feed_picture(session, feed, found), "rolling": status})
        session.expunge_all()
    return render(request, "feeds.html", {"rows": rows})


@app.get("/audiobooks/feeds", response_class=HTMLResponse)
def audiobook_feeds_page(request: Request):
    """Audiobooks' own Feeds page: feeds of one book, of a series, and of
    chosen books. (Radio's feeds are at /feeds.)"""
    with Session(get_engine()) as session:
        rows = []
        for feed in bookfeeds.all_feeds(session):
            found = bookfeeds.episodes(session, feed)
            rows.append({"feed": feed, "title": bookfeeds.feed_title(session, feed),
                         "art": bookfeeds.feed_picture(session, feed, found), "books": len(found),
                         "ready": sum(1 for e in found if bookfeeds.ready_file(e.book) is not None),
                         "author": found[0].book.author if feed.kind == bookfeeds.KIND and found else None})
        session.expunge_all()
    return render(request, "feeds.html", {"rows": rows, "kind": "audiobooks"})


def book_feed_or_404(session: Session, feed_id: int) -> Feed:
    feed = session.get(Feed, feed_id)
    if not bookfeeds.is_it(feed):
        raise HTTPException(status_code=404, detail="No such feed")
    return feed


def book_feed_state(session: Session, feed: Feed) -> dict:
    """An audiobook feed's books, and how each one's file is: made (and up
    to date), being made, or failed."""
    rows, waiting = [], False
    for e in bookfeeds.episodes(session, feed):
        p = bookfeeds.plan(e.book)
        made = bookfeeds.ready_file(e.book)
        current = bookfeeds.up_to_date(e.book)
        making = bookfeeds.status(e.book)
        waiting |= p is not None and not current
        rows.append({"episode": e, "book": e.book, "plan": p, "made": made, "current": current,
                     "making": making, "size": made.stat().st_size if made else 0})
    if waiting:
        bookfeeds.wake()
    failed = [r for r in rows if r["making"] and r["making"].error]
    busy = [r for r in rows if r["plan"] and not r["current"] and not (r["making"] and r["making"].error)]
    now_making = next((r for r in busy if r["making"]), None)
    return {"rows": rows, "failed": failed, "busy": busy,
            "ready": sum(1 for r in rows if r["made"]), "can_make": convert.available(),
            "now_making": now_making,
            # (one file is made at a time: another book's may be ahead)
            "ahead": bookfeeds.making_now(session) if busy and now_making is None else None}


@app.get("/audiobooks/feeds/new", response_class=HTMLResponse)
def new_book_picks_page(request: Request):
    return render_book_picks(request, None, "", set())


@app.post("/audiobooks/feeds/new", response_class=HTMLResponse)
async def new_book_picks(request: Request):
    """Make a feed of the ticked books (a draft)."""
    title, ids, error = read_picks(await read_request_form(request))
    if error:
        return render_book_picks(request, None, title, set(ids), error)
    with Session(get_engine()) as session:
        feed = bookfeeds.make_picks(session, title, ids)
        session.commit()
        feed_id = feed.id
    bookfeeds.wake()
    return go_to(request, f"/audiobooks/feeds/{feed_id}?made=1")


@app.get("/audiobooks/feeds/{feed_id}", response_class=HTMLResponse)
def book_feed_page(request: Request, feed_id: int, made: bool = False, published: str = ""):
    """An audiobook feed: whether it's published, its address and QR code,
    how to add it on an iPhone, and its episodes: one per book, each the
    whole book in one file with its chapters marked inside."""
    with Session(get_engine()) as session:
        feed = book_feed_or_404(session, feed_id)
        state = book_feed_state(session, feed)
        title = bookfeeds.feed_title(session, feed)
        art = bookfeeds.feed_picture(session, feed, [r["episode"] for r in state["rows"]])
        session.expunge_all()
    address = f"{server_address(request)}/feeds/{feed.token}/feed.xml"
    podcast_address = "podcast://" + address.split("://", 1)[1]
    return render(request, "book_feed.html", {
        "feed": feed, "title": title, "art": art, **state,
        "address": address, "podcast_address": podcast_address,
        "qr": feeds.qr_svg(podcast_address) if feed.published else None,
        "just_made": made, "published_now": published,
    })


@app.get("/audiobooks/feeds/{feed_id}/making", response_class=HTMLResponse)
def book_feed_making(request: Request, feed_id: int):
    """The feed page's "Making the books' files…" line, asked for again
    every few seconds; when they're all done, the page reloads."""
    with Session(get_engine()) as session:
        feed = book_feed_or_404(session, feed_id)
        state = book_feed_state(session, feed)
        session.expunge_all()
    if not state["busy"]:
        return Response(headers={"HX-Refresh": "true"})
    return templates.TemplateResponse(request, "_book_feed_making.html", {"feed": feed, **state})


@app.post("/audiobooks/feeds/{feed_id}/retry")
def book_feed_retry(request: Request, feed_id: int):
    """Try again to make the files that failed."""
    with Session(get_engine()) as session:
        feed = book_feed_or_404(session, feed_id)
        ids = [e.book.id for e in bookfeeds.episodes(session, feed)]
    for book_id in ids:
        bookfeeds.retry(book_id)
    return go_to(request, f"/audiobooks/feeds/{feed_id}")


@app.post("/audiobooks/series/feed")
async def make_series_feed(request: Request):
    """Make a series' podcast feed (a draft), or go to the one it has."""
    name = str((await read_request_form(request)).get("name", "")).strip()
    with Session(get_engine()) as session:
        group = audiobooks.in_series(session, name) if name else None
        if group is None:
            raise HTTPException(status_code=404, detail="No such series")
        made = bookfeeds.the_series_feed(session, group.name) is None
        feed = bookfeeds.make_series(session, group.name)
        session.commit()
        feed_id = feed.id
    bookfeeds.wake()
    return go_to(request, f"/audiobooks/feeds/{feed_id}" + ("?made=1" if made else ""))


def render_book_picks(request: Request, feed: Feed | None, title: str, picked: set[int],
                      error: str | None = None):
    """The form for a feed of chosen books: its name, and a tick for each book."""
    with Session(get_engine()) as session:
        books = bookfeeds.library_order(session)
        session.expunge_all()
    return render(request, "book_feed_picks.html", {
        "feed": feed, "title": title, "picked": picked, "books": books, "error": error,
        "default_title": bookfeeds.PICKS_TITLE}, status_code=400 if error else 200)


def read_picks(form) -> tuple[str, list[int], str | None]:
    title = str(form.get("title", "")).strip()
    ids = form_ids(form, "ids")
    error = None
    if not ids:
        error = "Tick at least one book."
    elif len(title) > MAX_FEED_TITLE:
        error = f"Keep the name under {MAX_FEED_TITLE} characters."
    return title, ids, error


@app.get("/audiobooks/feeds/{feed_id}/books", response_class=HTMLResponse)
def book_picks_page(request: Request, feed_id: int):
    """Change which books a feed of chosen books holds, and its name."""
    with Session(get_engine()) as session:
        feed = book_feed_or_404(session, feed_id)
        if feed.kind != bookfeeds.PICKS_KIND:
            return go_to(request, f"/audiobooks/feeds/{feed_id}")
        picked = {e.book.id for e in bookfeeds.episodes(session, feed)}
        session.expunge_all()
    return render_book_picks(request, feed, feed.title, picked)


@app.post("/audiobooks/feeds/{feed_id}/books", response_class=HTMLResponse)
async def save_book_picks(request: Request, feed_id: int):
    title, ids, error = read_picks(await read_request_form(request))
    with Session(get_engine()) as session:
        feed = book_feed_or_404(session, feed_id)
        if feed.kind != bookfeeds.PICKS_KIND:
            raise HTTPException(status_code=400, detail="Not a feed of chosen books")
        if error:
            session.expunge_all()
            return render_book_picks(request, feed, title, set(ids), error)
        feed.title = title or bookfeeds.PICKS_TITLE
        bookfeeds.set_picks(session, feed, ids)
        session.commit()
    bookfeeds.wake()
    return go_to(request, f"/audiobooks/feeds/{feed_id}?saved=1")


@app.get("/podcasts/feeds", response_class=HTMLResponse)
def podcast_feeds_page(request: Request):
    """Podcasts' own Feeds page: the private feeds of shows."""
    with Session(get_engine()) as session:
        rows = []
        for feed in podcastfeeds.all_feeds(session):
            show = podcastfeeds.show_of(session, feed)
            rolling.bring_up_to_date(session, feed)
            episodes = podcastfeeds.episodes(session, feed, PODCASTS_DIR)
            rows.append({"feed": feed, "title": podcastfeeds.title(session, feed), "show": show,
                         "art": podcastfeeds.picture(session, feed), "episodes": len(episodes),
                         "rolling": rolling.status(session, feed, episodes) if feed.rolling else None})
        session.expunge_all()
    return render(request, "feeds.html", {"rows": rows, "kind": "podcasts"})


# A podcast feed's episodes (for app/rolling.py), from the podcasts folder.
rolling.SOURCES[podcastfeeds.KIND] = lambda session, feed: podcastfeeds.episodes(session, feed, PODCASTS_DIR)


def episodes_of_feed(session: Session, feed: Feed) -> list:
    """A feed's episodes, in the order a rolling feed lets them out: a
    podcast's downloaded ones, or radio's."""
    if podcastfeeds.is_it(feed):
        return podcastfeeds.episodes(session, feed, PODCASTS_DIR)
    return feeds.feed_episodes(session, feed)


def podcast_feed_or_404(session: Session, feed_id: int) -> Feed:
    feed = session.get(Feed, feed_id)
    if not podcastfeeds.is_it(feed):
        raise HTTPException(status_code=404, detail="No such feed")
    return feed


@app.get("/podcasts/feeds/{feed_id}", response_class=HTMLResponse)
def podcast_feed_page(request: Request, feed_id: int, made: bool = False, published: str = ""):
    """A podcast's feed: whether it's published, its address and QR code,
    how to add it on an iPhone, its schedule if it's rolling, and what's
    in it (and what's coming)."""
    with Session(get_engine()) as session:
        feed = podcast_feed_or_404(session, feed_id)
        rolling.bring_up_to_date(session, feed)
        show = podcastfeeds.show_of(session, feed)
        found = podcastfeeds.in_the_feed(session, feed, PODCASTS_DIR)
        found.sort(key=lambda pair: (pair[1], *podcastfeeds.order_key(pair[0])[1:]),
                   reverse=not feed.rolling and feed.newest_first)
        status, coming = None, []
        if feed.rolling:
            episodes = podcastfeeds.episodes(session, feed, PODCASTS_DIR)
            status = rolling.status(session, feed, episodes)
            coming = rolling.waiting(session, feed, episodes)
        # Episodes of the show the app hasn't downloaded: not in the feed.
        not_yet = [e for e in (podcasts.episodes_of(session, show) if show else [])
                   if e.audio_url and not podcast_downloads.wanted(e)]
        title = podcastfeeds.title(session, feed)
        art = podcastfeeds.picture(session, feed)
        session.expunge_all()
    now = utcnow()
    address = f"{server_address(request)}/feeds/{feed.token}/feed.xml"
    podcast_address = "podcast://" + address.split("://", 1)[1]
    shown_out = found[-FEED_PAGE_ITEMS:] if feed.rolling else found[:FEED_PAGE_ITEMS]
    return render(request, "podcast_feed.html", {
        "kind": "podcasts", "feed": feed, "show": show, "title": title, "art": art,
        "count": len(found), "bytes": sum(e.file_bytes or 0 for e, _ in found),
        "first": [(e, rolling.day_words(feed, when, now) if feed.rolling else None) for e, when in shown_out],
        "hidden_out": len(found) - len(shown_out),
        "coming": coming[:FEED_PAGE_ITEMS], "hidden_coming": max(0, len(coming) - FEED_PAGE_ITEMS),
        "rolling": status, "max_at_once": rolling.MAX_AT_ONCE,
        "not_yet": len(not_yet),
        "address": address, "podcast_address": podcast_address,
        "qr": feeds.qr_svg(podcast_address) if feed.published else None,
        "made": made, "published_now": published,
    })


@app.get("/podcasts/shows/{show_id}/feed", response_class=HTMLResponse)
def new_podcast_feed_page(request: Request, show_id: int):
    """Make the show's private feed: the form (its name, order, and how
    episodes come out), or the feed it has already."""
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        feed = podcastfeeds.the_feed(session, show)
        if feed is not None:
            return go_to(request, f"/podcasts/feeds/{feed.id}")
        values = {"title": show.title, "description": "", "author": "", "order": "oldest",
                  **rolling.form_values(None, settings.time_zone(session))}
        return render_new_podcast_feed(request, session, show, values, {})


def render_new_podcast_feed(request: Request, session: Session, show: PodcastShow, values: dict,
                            errors: dict):
    preview = skip_preview(session, None, "", [], values.get("roll_skip"), show.id, values["order"])
    unsaved = Feed(kind=podcastfeeds.KIND, podcast_show_id=show.id, newest_first=False)
    count = len(podcastfeeds.episodes(session, unsaved, PODCASTS_DIR))
    session.expunge_all()
    return render(request, "feed_form.html", {
        "feed": None, "show": show, "series": "", "picked": [], "totals": {"episodes": count},
        "values": values, "errors": errors, "can_switch": True, "time_zones": TIME_ZONES,
        "skip": preview, "kind": "podcasts"}, status_code=400 if errors else 200)


@app.post("/podcasts/shows/{show_id}/feed", response_class=HTMLResponse)
async def make_podcast_feed(request: Request, show_id: int):
    """Make the show's private feed (a draft) from the form, or go to the
    one it has."""
    values, errors = read_whole_feed_form(await read_request_form(request))
    if errors and values["release"] == "all":
        errors = {k: v for k, v in errors.items() if not k.startswith("roll_")}
    with Session(get_engine()) as session:
        show = get_show(session, show_id)
        if (feed := podcastfeeds.the_feed(session, show)) is not None:
            return go_to(request, f"/podcasts/feeds/{feed.id}")
        if errors:
            return render_new_podcast_feed(request, session, show, values, errors)
        feed = podcastfeeds.make(session, show, values["title"])
        feed.description = values["description"] or None
        feed.author = values["author"] or None
        feed.newest_first = values["order"] == "newest"
        rolling.apply_form(feed, values)
        if feed.rolling and skip_number(values["roll_skip"]):
            rolling.skip(session, feed, skip_number(values["roll_skip"]), episodes_of_feed(session, feed))
        session.commit()
        feed_id = feed.id
    return go_to(request, f"/podcasts/feeds/{feed_id}?made=1")


def picked_episodes(session: Session, ids: list[int]) -> list[Episode]:
    """Ticked episodes (the ones that still exist), in air-date order."""
    found = []
    ids = list(dict.fromkeys(ids))[:5000]
    for i in range(0, len(ids), 500):
        found += session.scalars(select(Episode).where(Episode.id.in_(ids[i:i + 500]))).all()
    return sorted(found, key=feeds.air_key)


def skip_number(text) -> int:
    """The "Skip the first … episodes" box, as a number (0 if it isn't one)."""
    text = str(text or "").strip()
    return min(int(text), rolling.MAX_SKIP) if text.isdigit() else 0


def skip_preview(session: Session, feed: Feed | None, series: str, ids: list[int],
                 how_many, show_id: int | None = None, order: str = "oldest") -> dict:
    """Which episode a rolling feed starts with when its first few are
    skipped (a new podcast feed: of show ``show_id``, in ``order``)."""
    if feed is not None:
        episodes = episodes_of_feed(session, feed)
    elif show_id is not None:
        unsaved = Feed(kind=podcastfeeds.KIND, podcast_show_id=show_id, newest_first=order == "newest")
        episodes = podcastfeeds.episodes(session, unsaved, PODCASTS_DIR)
    elif series:
        episodes = feeds.series_episodes(session, series)
    else:
        episodes = picked_episodes(session, ids)
    return rolling.skip_preview(session, feed, episodes, skip_number(how_many))


def render_new_feed(request: Request, series: str, totals, picked, back: str,
                    values: dict, errors: dict):
    with Session(get_engine()) as session:
        preview = skip_preview(session, None, series, [e.id for e in picked],
                               values.get("roll_skip"))
        session.expunge_all()
    return render(request, "feed_form.html", {
        "feed": None, "series": series, "totals": totals, "picked": picked,
        "back": safe_back(back) if back else (series_url(series) if series else "/feeds"),
        "values": values, "errors": errors, "can_switch": True, "time_zones": TIME_ZONES,
        "skip": preview},
        status_code=400 if errors else 200)


@app.post("/feeds/skip-preview", response_class=HTMLResponse)
async def feed_skip_preview(request: Request):
    """The feed form's line under "Skip the first … episodes", sent again
    as the number is typed: which episode the feed starts with."""
    form = await read_request_form(request)
    feed_id = str(form.get("feed", ""))
    with Session(get_engine()) as session:
        feed = get_feed(session, int(feed_id)) if feed_id.isdigit() else None
        show = str(form.get("show", ""))
        preview = skip_preview(session, feed, str(form.get("series", "")),
                               [int(i) for i in form.getlist("ids") if str(i).isdigit()],
                               form.get("roll_skip"), int(show) if show.isdigit() else None,
                               str(form.get("order", "oldest")))
        session.expunge_all()
    return HTMLResponse(templates.get_template("_skip_preview.html").render(skip=preview))


def read_whole_feed_form(form) -> tuple[dict, dict]:
    """The feed form: its details, and how episodes come out."""
    values, errors = read_feed_form(form)
    release, release_errors = rolling.read_form(form)
    return {**values, **release}, {**errors, **release_errors}


@app.get("/feeds/new", response_class=HTMLResponse)
def new_feed(request: Request, series: str = "", ids: list[int] = Query(default=[]),
             back: str = ""):
    """Make a feed: of a whole series, or of ticked episodes. Its name and
    description first."""
    with Session(get_engine()) as session:
        totals = one_series(session, series) if series else None
        picked = [] if series else picked_episodes(session, ids)
        session.expunge_all()
    if series and totals is None:
        raise HTTPException(status_code=404, detail="No such series")
    names = {e.series for e in picked}
    title = series or (names.pop() if len(names) == 1 and None not in names else "")
    # A series' "About" text is the description to start with.
    with Session(get_engine()) as session:
        description = about_of(session, title) or ""
        release = rolling.form_values(None, settings.time_zone(session))
    return render_new_feed(request, series, totals, picked, back,
                           {"title": title or "", "description": description, "author": "",
                            "order": "oldest", **release}, {})


@app.post("/feeds", response_class=HTMLResponse)
async def create_feed(request: Request):
    form = await read_request_form(request)
    series = str(form.get("series", ""))
    ids = [int(i) for i in form.getlist("ids") if str(i).isdigit()]
    back = str(form.get("back", ""))
    values, errors = read_whole_feed_form(form)
    with Session(get_engine()) as session:
        totals = one_series(session, series) if series else None
        picked = [] if series else picked_episodes(session, ids)
        if series and totals is None:
            raise HTTPException(status_code=404, detail="No such series")
        if not series and not picked:
            errors["picked"] = "No episodes were ticked."
        if errors:
            session.expunge_all()
            return render_new_feed(request, series, totals, picked, back, values, errors)
        if series:
            feed = feeds.make_series_feed(session, series, values["title"],
                                          values["description"] or None)
        else:
            feed = feeds.make_picked_feed(session, picked, values["title"],
                                          values["description"] or None)
        feed.author = values["author"] or None
        feed.newest_first = values["order"] == "newest"
        rolling.apply_form(feed, values)
        if feed.rolling and skip_number(values["roll_skip"]):
            rolling.skip(session, feed, skip_number(values["roll_skip"]),
                         feeds.feed_episodes(session, feed))
        session.commit()
        feed_id = feed.id
    return go_to(request, f"/feeds/{feed_id}?made=1")


@app.get("/feeds/add", response_class=HTMLResponse)
def add_to_feed_page(request: Request, ids: list[int] = Query(default=[]), back: str = ""):
    """Ticked episodes: choose a hand-picked feed to add them to."""
    with Session(get_engine()) as session:
        picked = picked_episodes(session, ids)
        choices = list(session.scalars(
            select(Feed).where(Feed.series.is_(None), Feed.kind.is_(None)).order_by(Feed.title)))
        session.expunge_all()
    return render(request, "feed_add.html", {
        "picked": picked, "choices": choices, "back": safe_back(back) if back else "/feeds"})


@app.post("/feeds/add")
async def add_to_feed(request: Request):
    """Add ticked episodes to the hand-picked feed chosen."""
    form = await read_request_form(request)
    ids = [int(i) for i in form.getlist("ids") if str(i).isdigit()]
    feed_id = int(form.get("feed", "0")) if str(form.get("feed", "")).isdigit() else 0
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if feed.series is not None:
            raise HTTPException(status_code=400, detail="A series feed holds its whole series")
        picked = picked_episodes(session, ids)
        added = feeds.add_episodes(session, feed, picked)
        session.commit()
    return go_to(request, f"/feeds/{feed_id}?added={added}&already={len(picked) - added}")


@app.post("/feeds/{feed_id}/remove")
async def remove_from_feed(request: Request, feed_id: int):
    """Take ticked episodes out of a hand-picked feed (never out of the library)."""
    form = await read_request_form(request)
    ids = {int(i) for i in form.getlist("ids") if str(i).isdigit()}
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        removed = feeds.remove_episodes(feed, ids)
        session.commit()
    return go_to(request, f"/feeds/{feed_id}?removed={removed}")


@app.get("/feeds/{feed_id}", response_class=HTMLResponse)
def feed_page(request: Request, feed_id: int, made: bool = False, published: str = ""):
    """One feed: its details, whether it's published, its address and QR
    code, how to add it on an iPhone, and the episodes in it (all of a
    hand-picked feed's, with ticks to remove some)."""
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if bookfeeds.is_it(feed):
            return go_to(request, f"/audiobooks/feeds/{feed_id}")
        if podcastfeeds.is_it(feed):
            query = request.url.query
            return go_to(request, f"/podcasts/feeds/{feed_id}" + (f"?{query}" if query else ""))
        rolling.bring_up_to_date(session, feed)
        found = feeds.feed_items(session, feed)
        art = feeds.feed_picture(session, feed, found)
        first = found if feed.series is None else found[:FEED_PAGE_ITEMS]
        status, coming, came_out, hidden_out, hidden_coming = None, [], {}, 0, 0
        special = onthisday.status(session, feed) if onthisday.is_it(feed) else None
        if special:
            now = utcnow()
            came_out = {item.episode.id: rolling.day_words(feed, item.added, now) for item in found}
        if feed.rolling:
            # Out so far (newest last, as they came out), then what's to come.
            episodes = feeds.feed_episodes(session, feed)
            status = rolling.status(session, feed, episodes)
            first = feeds.in_order(found) if feed.series is None else feeds.in_order(found)[-FEED_PAGE_ITEMS:]
            queue = rolling.waiting(session, feed, episodes)
            coming = feeds.items(feed, queue if feed.series is None else queue[:FEED_PAGE_ITEMS],
                                 {e.id: utcnow() for e in queue})
            now = utcnow()
            came_out = {item.episode.id: rolling.day_words(feed, item.added, now) for item in found}
            hidden_out = len(found) - len(first)
            hidden_coming = len(queue) - len({item.episode.id for item in coming})
        session.expunge_all()
    address = f"{server_address(request)}/feeds/{feed.token}/feed.xml"
    podcast_address = "podcast://" + address.split("://", 1)[1]
    return render(request, "feed.html", {
        "feed": feed, "art": art,
        "recordings": len(found), "episodes": len({i.episode.id for i in found}),
        "first": first, "odd": feeds.odd_formats(found),
        "address": address, "podcast_address": podcast_address,
        "qr": feeds.qr_svg(podcast_address) if feed.published else None,
        "made": made, "published_now": published,
        "rolling": status, "coming": coming, "came_out": came_out, "on_this_day": special,
        "hidden_out": hidden_out, "hidden_coming": hidden_coming,
        "max_at_once": rolling.MAX_AT_ONCE,
    })


@app.post("/feeds/{feed_id}/pause")
async def pause_feed(request: Request, feed_id: int):
    """A rolling feed: stop, or carry on, letting episodes out on schedule."""
    paused = str((await read_request_form(request)).get("paused", "")) == "1"
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if not feed.rolling:
            raise HTTPException(status_code=400, detail="Not a rolling feed")
        if paused and not feed.roll_paused:
            rolling.pause(session, feed)
        elif not paused and feed.roll_paused:
            rolling.resume(feed)
        session.commit()
    return go_to(request, f"/feeds/{feed_id}?paused={'yes' if paused else 'no'}")


@app.get("/feeds/{feed_id}/all-at-once", response_class=HTMLResponse)
def all_at_once_page(request: Request, feed_id: int):
    """A rolling feed: what letting everything out would do, and the button."""
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if not feed.rolling:
            return go_to(request, f"/feeds/{feed_id}")
        rolling.bring_up_to_date(session, feed)
        waiting = len(rolling.waiting(session, feed, episodes_of_feed(session, feed)))
        session.expunge_all()
    return render(request, "feed_all_at_once.html", {"feed": feed, "waiting": waiting, **feed_kind(feed)})


@app.post("/feeds/{feed_id}/all-at-once")
async def all_at_once(request: Request, feed_id: int):
    """Let every waiting episode out now; the feed is All at once from then on."""
    if str((await read_request_form(request)).get("confirm", "")) != "yes":
        raise HTTPException(status_code=400, detail="Not confirmed")
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        out = rolling.all_at_once(session, feed) if feed.rolling else 0
        session.commit()
    return go_to(request, f"/feeds/{feed_id}?all_out={out}")


@app.post("/feeds/{feed_id}/release")
async def release_more(request: Request, feed_id: int):
    """A rolling feed: let out the next few episodes now."""
    form = await read_request_form(request)
    text = str(form.get("count", "1")).strip()
    count = min(int(text), rolling.MAX_AT_ONCE) if text.isdigit() else 0
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if not feed.rolling:
            raise HTTPException(status_code=400, detail="Not a rolling feed")
        rolling.catch_up(session, feed)
        out = rolling.release_now(session, feed, count)
        session.commit()
    return go_to(request, f"/feeds/{feed_id}?released={out}")


def render_on_this_day_form(request: Request, session: Session, feed: Feed, values: dict,
                            errors: dict):
    """The "On this day" feed's own edit page: the series to tick, and when
    the day turns over."""
    found = onthisday.series_to_choose(session)
    crowding = onthisday.crowding(session, values["series"])
    session.expunge_all()
    return render(request, "feed_on_this_day_form.html", {
        "feed": feed, "series": found, "values": values, "errors": errors,
        "crowding": crowding, "time_zones": TIME_ZONES}, status_code=400 if errors else 200)


@app.post("/feeds/{feed_id}/crowding", response_class=HTMLResponse)
async def on_this_day_crowding(request: Request, feed_id: int):
    """The "On this day" edit page's warnings, checked again as the owner
    ticks series (both: above each Save button)."""
    form = await read_request_form(request)
    with Session(get_engine()) as session:
        if not onthisday.is_it(get_feed(session, feed_id)):
            raise HTTPException(status_code=404, detail="Not the On this day feed")
        crowding = onthisday.crowding(session, (str(name) for name in form.getlist("series")))
    template = templates.get_template("_crowding.html")
    html = "".join(template.render(crowding=crowding, place=place, oob=True)
                   for place in ("top", "bottom"))
    return HTMLResponse(html)


@app.get("/feeds/{feed_id}/edit", response_class=HTMLResponse)
def edit_feed_form(request: Request, feed_id: int):
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if onthisday.is_it(feed):
            return render_on_this_day_form(request, session, feed, {
                "series": set(onthisday.chosen(session, feed)),
                "roll_time": feed.roll_time or rolling.DEFAULT_TIME,
                "roll_zone": feed.roll_zone or rolling.DEFAULT_ZONE}, {})
        rolling.bring_up_to_date(session, feed)
        preview = skip_preview(session, feed, "", [], feed.roll_skip)
        show = podcastfeeds.show_of(session, feed) if podcastfeeds.is_it(feed) else None
        session.expunge_all()
    return render(request, "feed_form.html", {
        "feed": feed, "series": feed.series, "totals": None, "show": show,
        "values": {"title": feed.title, "description": feed.description or "",
                   "author": feed.author or "",
                   "order": "newest" if feed.newest_first else "oldest",
                   **rolling.form_values(feed)}, "errors": {},
        "can_switch": rolling.can_switch(feed), "time_zones": TIME_ZONES, "skip": preview,
        **feed_kind(feed)})


@app.post("/feeds/{feed_id}/edit", response_class=HTMLResponse)
async def edit_feed(request: Request, feed_id: int):
    form = await read_request_form(request)
    with Session(get_engine()) as session:
        if onthisday.is_it(get_feed(session, feed_id)):
            return save_on_this_day(request, session, get_feed(session, feed_id), form)
    values, errors = read_whole_feed_form(form)
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if not rolling.can_switch(feed):
            values["release"] = "rolling" if feed.rolling else "all"
        if errors and values["release"] == "all":
            errors = {k: v for k, v in errors.items() if not k.startswith("roll_")}
        if errors:
            preview = skip_preview(session, feed, "", [], values.get("roll_skip"))
            show = podcastfeeds.show_of(session, feed) if podcastfeeds.is_it(feed) else None
            session.expunge_all()
            return render(request, "feed_form.html", {
                "feed": feed, "series": feed.series, "totals": None, "show": show,
                "values": values, "errors": errors,
                "can_switch": rolling.can_switch(feed), "time_zones": TIME_ZONES,
                "skip": preview, **feed_kind(feed)},
                status_code=400)
        rolling.catch_up(session, feed)    # (releases due by the old time come out first)
        feed.title, feed.description = values["title"], values["description"] or None
        feed.author = values["author"] or None
        feed.newest_first = values["order"] == "newest"
        rolling.apply_form(feed, values)
        if feed.rolling and skip_number(values["roll_skip"]) != (feed.roll_skip or 0):
            rolling.skip(session, feed, skip_number(values["roll_skip"]),
                         episodes_of_feed(session, feed))
        elif not feed.rolling and feed.roll_skip and rolling.can_switch(feed):
            # A draft switched to "All at once": skipping is for rolling feeds only.
            rolling.skip(session, feed, 0, episodes_of_feed(session, feed))
        feed.updated_at = utcnow()
        session.commit()
    return go_to(request, f"/feeds/{feed_id}")


def save_on_this_day(request: Request, session: Session, feed: Feed, form):
    """Save the "On this day" feed's ticked series and release time."""
    values = {"series": set(filter(None, (str(name) for name in form.getlist("series")))),
              "roll_time": str(form.get("roll_time", "")).strip() or rolling.DEFAULT_TIME,
              "roll_zone": str(form.get("roll_zone", "")) or rolling.DEFAULT_ZONE}
    errors = {}
    if not TIME_PATTERN.match(values["roll_time"]):
        errors["roll_time"] = "Give a time of day, like 3:00 AM."
    if values["roll_zone"] not in TIME_ZONES:
        errors["roll_zone"] = "Pick a time zone from the list."
    if errors:
        return render_on_this_day_form(request, session, feed, values, errors)
    onthisday.choose(session, feed, sorted(values["series"]))
    feed.roll_time, feed.roll_zone = values["roll_time"], values["roll_zone"]
    session.commit()
    return go_to(request, f"/feeds/{feed.id}?saved=1")


@app.get("/feeds/{feed_id}/picture", response_class=HTMLResponse)
def feed_picture_page(request: Request, feed_id: int, error: str | None = None):
    """Upload a picture for a feed, or go back to its series' picture."""
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        art = (podcastfeeds.picture(session, feed) if podcastfeeds.is_it(feed)
               else feeds.feed_picture(session, feed, feeds.feed_items(session, feed)))
        session.expunge_all()
    return render(request, "feed_picture.html", {"feed": feed, "art": art, "error": error,
                                                 **feed_kind(feed)},
                  status_code=400 if error else 200)


@app.post("/feeds/{feed_id}/picture", response_class=HTMLResponse)
async def upload_feed_picture(request: Request, feed_id: int):
    with Session(get_engine()) as session:
        get_feed(session, feed_id)
    art_hash, error = await picture_from_form(request)
    if art_hash:
        with Session(get_engine()) as session:
            feed = get_feed(session, feed_id)
            feed.art_hash, feed.updated_at = art_hash, utcnow()
            session.commit()
        return go_to(request, f"/feeds/{feed_id}")
    return feed_picture_page(request, feed_id, error)


@app.post("/feeds/{feed_id}/picture/remove")
def remove_feed_picture(request: Request, feed_id: int):
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        feed.art_hash, feed.updated_at = None, utcnow()
        session.commit()
    return go_to(request, f"/feeds/{feed_id}")


@app.get("/feeds/{feed_id}/new-link", response_class=HTMLResponse)
def new_link_page(request: Request, feed_id: int):
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        session.expunge_all()
    return render(request, "feed_new_link.html", {"feed": feed, **feed_kind(feed)})


def feed_kind(feed: Feed) -> dict:
    """A feed's pages under /feeds belong to its own kind (a book's to audiobooks)."""
    if podcastfeeds.is_it(feed):
        return {"kind": "podcasts"}
    return {"kind": "audiobooks"} if bookfeeds.is_it(feed) else {}


def feed_page_url(feed: Feed) -> str:
    return templates.env.filters["feed_url"](feed)


@app.post("/feeds/{feed_id}/new-link")
async def new_link(request: Request, feed_id: int):
    """Give a feed a new private address; the old one stops working (for
    when it got out)."""
    if str((await read_request_form(request)).get("confirm", "")) != "yes":
        raise HTTPException(status_code=400, detail="Not confirmed")
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        feed.token, feed.updated_at = feeds.new_token(), utcnow()
        session.commit()
        page = feed_page_url(feed)
    return go_to(request, f"{page}?new_link=1")


@app.post("/feeds/{feed_id}/publish")
async def publish_feed(request: Request, feed_id: int):
    """Publish a feed (its address starts working) or take it back to a
    draft (its address stops working; podcast apps keep what they have).
    An audiobook feed can also be published "when ready" ("ready"), and
    "0" cancels that."""
    wanted = str((await read_request_form(request)).get("published", ""))
    publish = wanted == "1"
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        # "Publish when ready" (an audiobook feed whose files are being
        # made): now if they're made, else by itself once they are.
        if wanted == "ready" and bookfeeds.is_it(feed) and not feed.published:
            if bookfeeds.files_ready(session, feed):
                publish = True
            else:
                feed.publish_when_ready = True
                feed.updated_at = utcnow()
                session.commit()
                return go_to(request, f"{feed_page_url(feed)}?published=ready")
        if feed.publish_when_ready and not publish and not feed.published:
            feed.publish_when_ready = False      # (Cancel: it stays a draft)
            session.commit()
            return go_to(request, feed_page_url(feed))
        feed.publish_when_ready = False
        if publish and not feed.published:
            feed.published_at = utcnow()
            rolling.start(session, feed)
        elif not publish and feed.published:
            rolling.catch_up(session, feed)    # (what was due came out before it stopped)
        feed.published = publish
        feed.updated_at = utcnow()
        session.commit()
        page = feed_page_url(feed)
    return go_to(request, f"{page}?published={'yes' if publish else 'no'}")


@app.get("/feeds/{feed_id}/delete", response_class=HTMLResponse)
def delete_feed_page(request: Request, feed_id: int):
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if onthisday.is_it(feed):
            return go_to(request, f"/feeds/{feed_id}")      # always there
        session.expunge_all()
    return render(request, "feed_delete.html", {"feed": feed, **feed_kind(feed)})


@app.post("/feeds/{feed_id}/delete")
async def delete_feed(request: Request, feed_id: int):
    """Delete a feed (never its recordings). Its address stops working."""
    if str((await read_request_form(request)).get("confirm", "")) != "yes":
        raise HTTPException(status_code=400, detail="Not confirmed")
    with Session(get_engine()) as session:
        feed = get_feed(session, feed_id)
        if onthisday.is_it(feed):
            raise HTTPException(status_code=400, detail="The On this day feed is always there")
        book, podcast = bookfeeds.is_it(feed), podcastfeeds.is_it(feed)
        session.delete(feed)
        session.commit()
    if book:
        bookfeeds.wake()     # (its file is deleted)
    return go_to(request, "/audiobooks/feeds?deleted=1" if book
                 else "/podcasts/feeds?deleted=1" if podcast else "/feeds?deleted=1")


def published_feed(session: Session, token: str) -> Feed:
    """The published feed with this private token (else "not found", the
    same for a draft as for a wrong token)."""
    feed = session.scalar(select(Feed).where(Feed.token == token))
    if feed is None or not feed.published:
        raise HTTPException(status_code=404, detail="No such feed")
    return feed


@app.api_route("/feeds/{token}/feed.xml", methods=["GET", "HEAD"])
def feed_xml(request: Request, token: str):
    """The feed itself, for podcast apps."""
    with Session(get_engine()) as session:
        feed = published_feed(session, token)
        if bookfeeds.is_it(feed):
            body = bookfeeds.rss(session, feed, server_address(request))
            bookfeeds.wake()      # (a book changed since: its file is made again)
        elif podcastfeeds.is_it(feed):
            rolling.bring_up_to_date(session, feed)
            body = podcastfeeds.rss(session, feed, server_address(request), PODCASTS_DIR)
        else:
            rolling.bring_up_to_date(session, feed)
            body = feeds.rss(session, feed, server_address(request))
    return Response(body, media_type="application/rss+xml; charset=utf-8",
                    headers={"Cache-Control": "no-cache"})


@app.api_route("/feeds/{token}/book/{name}", methods=["GET", "HEAD"])
def feed_book_file(token: str, name: str):
    """A book feed's one file (the whole book), for podcast apps (any part
    of it, as asked), or its chapters list (``….json``, Podcasting 2.0)."""
    stem, _, suffix = name.rpartition(".")
    with Session(get_engine()) as session:
        feed = published_feed(session, token)
        path = bookfeeds.feed_file(session, feed, stem) if bookfeeds.is_it(feed) and suffix in ("mp3", "json") else None
    if path is None:
        raise HTTPException(status_code=404, detail="No such recording")
    if suffix == "json":
        return Response(json.dumps(bookfeeds.chapters_json(path), ensure_ascii=False),
                        media_type="application/json+chapters")
    return FileResponse(path, media_type="audio/mpeg")


@app.api_route("/feeds/{token}/podcast/{name}", methods=["GET", "HEAD"])
def feed_podcast_file(token: str, name: str):
    """A downloaded podcast episode of a published podcast feed, for
    podcast apps (any part of it, as asked)."""
    with Session(get_engine()) as session:
        feed = published_feed(session, token)
        path = podcastfeeds.file_of(session, feed, name, PODCASTS_DIR) if podcastfeeds.is_it(feed) else None
    if path is None:
        raise HTTPException(status_code=404, detail="No such recording")
    return FileResponse(path, media_type=AUDIO_TYPES.get(path.suffix.lower(), "application/octet-stream"))


@app.api_route("/feeds/{token}/audio/{name}", methods=["GET", "HEAD"])
def feed_audio(token: str, name: str):
    """A recording of a published feed, for podcast apps (like /audio,
    which can send any part of the file)."""
    stem = name.split(".", 1)[0]
    if not stem.isdigit():
        raise HTTPException(status_code=404, detail="No such recording")
    with Session(get_engine()) as session:
        feed = published_feed(session, token)
        f = session.get(AudioFile, int(stem))
        if f is None or not feeds.in_feed(session, feed, f):
            raise HTTPException(status_code=404, detail="No such recording")
    return audio(int(stem))


@app.get("/health")
def health():
    """A tiny page Docker uses to check that the app is running."""
    return {"status": "ok"}
