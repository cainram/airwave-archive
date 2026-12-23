"""Downloading podcast episodes (podcasts, step 2).

Episodes the owner wants (a show's "Keep everything", a Download button,
or new episodes of a show they chose to keep) wait in a queue kept in the
database (``podcast_episodes.download_status``), so it carries on after a
restart. One helper (a background *thread*: a line of work running
alongside the pages) downloads them one at a time, in line (``in_line``):
episodes asked for one by one, and new ones a check finds, go to the
front; whole back catalogues ("Keep everything", "Download the other N")
follow one show at a time, in the order chosen, newest first.

For each episode:

1. If the disk has less than the room the app keeps free (app/diskspace.py; plus the file's size,
   if the feed gives it), downloading pauses (``paused``); the pages say so.
2. The file is downloaded under a hidden name in the show's folder (hidden
   files aren't listed, so a half-made file never shows).
3. It's checked: it has to be audio the app can read.
4. It takes its proper name, ``Show/YYYY-MM-DD - Title.mp3`` (a number is
   added if that's taken; "Date unknown" when the feed gives no date). The
   name it had on the show's server is kept in the database.

If anything goes wrong, the episode is marked "failed" with the reason.
It's tried again by itself (``retry_at``: after 10 minutes, then an hour;
app/podcast_schedule.py lets it back into the queue), up to ``MAX_TRIES``
in all; after that it waits for the owner's "Try again".

How much room is kept free is the owner's choice in Settings, for the
whole app (app/diskspace.py: 25 GB unless changed).
"""

from __future__ import annotations

import logging
import re
import shutil
import threading
from datetime import timedelta
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from typing import Callable
from urllib.parse import unquote, urlsplit

from mutagen import File as AudioFile
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app import diskspace, podcasts, settings
from app.db import PodcastEpisode, PodcastShow, utcnow

log = logging.getLogger(__name__)

WAITING, DOWNLOADING, DONE, FAILED = "waiting", "downloading", "done", "failed"
BUSY = (WAITING, DOWNLOADING)
TEMPORARY = ".downloading-"           # start of a half-downloaded file's name
MAX_TRIES = 3                         # tries in all before waiting for "Try again"
RETRY_AFTER = (timedelta(minutes=10), timedelta(hours=1))   # after the 1st and 2nd failure
GUESSED_BYTES_PER_SECOND = 16_000     # 128 kbit/s: for sizes the feed doesn't give
CHUNK = 256 * 1024
TIMEOUT = 60                          # seconds without a byte before giving up

AUDIO_SUFFIXES = {"audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/x-m4a": ".m4a", "audio/mp4": ".m4a",
                  "audio/aac": ".aac", "audio/ogg": ".ogg", "audio/opus": ".opus", "audio/wav": ".wav",
                  "audio/x-wav": ".wav", "audio/flac": ".flac", "video/mp4": ".mp4"}

_WAKE = threading.Event()
_CLAIM = threading.Lock()
paused: str | None = None             # why downloading is paused, if it is


# ------------------------------------------------------------------ names

def safe_part(text: str, limit: int = 120) -> str:
    """Text made safe as a file or folder name on any computer."""
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text or "")
    text = " ".join(text.split()).strip(" .")
    return text[:limit].rstrip(" .") or "Untitled"


def show_folder(session: Session, podcasts_dir: Path, show: PodcastShow) -> str:
    """The show's folder (made up once, from its title, then kept)."""
    if not show.folder:
        name, n = safe_part(show.title), 1
        taken = {f.name.casefold() for f in (podcasts_dir.iterdir() if podcasts_dir.is_dir() else ())}
        taken |= {f.casefold() for f in session.scalars(select(PodcastShow.folder)) if f}
        folder = name
        while folder.casefold() in taken:
            n += 1
            folder = f"{name} ({n})"
        show.folder = folder
    return show.folder


def original_name(url: str | None) -> str | None:
    if not url:
        return None
    name = PurePosixPath(unquote(urlsplit(url).path)).name
    return name or None


def suffix_for(episode: PodcastEpisode, content_type: str | None = None) -> str:
    """The file's ending: from its address, else the type of file."""
    suffix = PurePosixPath(original_name(episode.audio_url) or "").suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{2,4}", suffix):
        return suffix
    for kind in (content_type, episode.audio_type):
        if kind and kind.split(";")[0].strip().lower() in AUDIO_SUFFIXES:
            return AUDIO_SUFFIXES[kind.split(";")[0].strip().lower()]
    return ".mp3"


def file_name(episode: PodcastEpisode, suffix: str) -> str:
    """``2026-12-20 - Title.mp3`` (``Date unknown - Title.mp3`` with no date)."""
    day = episode.published_at.strftime("%Y-%m-%d") if episode.published_at else "Date unknown"
    return f"{day} - {safe_part(episode.title, 150)}{suffix}"


def free_name(folder: Path, name: str) -> str:
    stem, suffix = Path(name).stem, Path(name).suffix
    n, candidate = 1, name
    while (folder / candidate).exists():
        n += 1
        candidate = f"{stem} ({n}){suffix}"
    return candidate


# ------------------------------------------------------------------ what to download

def guessed_bytes(episode: PodcastEpisode) -> int:
    """About how big an episode's file is: the feed's figure if it looks
    real, else from its length."""
    if episode.audio_bytes and episode.audio_bytes > 100_000:
        return episode.audio_bytes
    return int((episode.duration_seconds or 0) * GUESSED_BYTES_PER_SECOND)


def wanted(episode: PodcastEpisode) -> bool:
    return episode.download_status in (WAITING, DOWNLOADING, DONE)


def queue(episodes, front: bool = False) -> int:
    """Ask for episodes to be downloaded (those not already done or on
    their way). ``front``: they go to the front of the line (an episode
    asked for on its own, or new ones a check found); otherwise they join
    the end, as one show's back catalogue. Returns how many joined the
    queue. (Call ``wake`` once it's saved, or the helper may look before
    it's there.)"""
    n, now = 0, utcnow()
    for e in episodes:
        if e.audio_url and e.download_status not in (WAITING, DOWNLOADING, DONE):
            e.download_status, e.download_error, e.download_progress = WAITING, None, None
            e.download_attempts, e.retry_at = 0, None
            e.queued_at, e.front = now, front
            n += 1
    return n


def in_line():
    """The queue's order: the front first, then by when queued (a show's
    back catalogue at a time), newest first within each."""
    return (PodcastEpisode.front.desc(), PodcastEpisode.queued_at.is_(None), PodcastEpisode.queued_at,
            PodcastEpisode.published_at.is_(None), PodcastEpisode.published_at.desc(), PodcastEpisode.id.desc())


def line(session: Session) -> list[PodcastEpisode]:
    """Everything downloading and waiting, in order (the one downloading first)."""
    return list(session.scalars(
        select(PodcastEpisode).where(PodcastEpisode.download_status.in_(BUSY))
        .order_by(PodcastEpisode.download_status != DOWNLOADING, *in_line())))


PAUSE_SETTING = "podcast_downloads_paused"
AT_ONCE_SETTING = "podcast_downloads_at_once"
AT_ONCE_CHOICES = (1, 2, 3, 4)
AT_ONCE_DEFAULT = 2


def at_once(session: Session) -> int:
    """How many episodes download at the same time (the owner's choice in
    Settings; never two of the same show)."""
    try:
        n = int(settings.get(session, AT_ONCE_SETTING) or AT_ONCE_DEFAULT)
    except ValueError:
        n = AT_ONCE_DEFAULT
    return n if n in AT_ONCE_CHOICES else AT_ONCE_DEFAULT


def owner_paused(session: Session) -> bool:
    """Has the owner paused downloading (everything, until Resume)?"""
    return settings.get(session, PAUSE_SETTING) == "1"


def pause(session: Session) -> None:
    """Pause all downloading: the line stays as it is (new episodes a check
    finds still join its front), nothing downloads until ``resume``. The
    episode downloading stops and goes back to the front of its place."""
    settings.put(session, PAUSE_SETTING, "1")
    for e in session.scalars(select(PodcastEpisode).where(PodcastEpisode.download_status == DOWNLOADING)):
        e.download_status, e.download_progress = WAITING, None


def resume(session: Session) -> None:
    settings.put(session, PAUSE_SETTING, None)


def names(shows: list[str]) -> str:
    """"A", "A and B", "A, B and 2 other shows"."""
    if len(shows) <= 2:
        return " and ".join(shows)
    rest = len(shows) - 2
    return f"{shows[0]}, {shows[1]} and {rest} other show{'' if rest == 1 else 's'}"


def show_situation(session: Session, show: PodcastShow) -> dict:
    """What a show's downloads box says: its episodes on their way
    (``busy``), the one downloading (``now``, if it's this show's), and
    otherwise what's ahead of them in line (``ahead``: how many episodes,
    ``ahead_names``: whose)."""
    everything = line(session)
    busy = [e for e in everything if e.show_id == show.id]
    if not busy:
        # Kept in full, but some aren't downloaded or on their way: stopped.
        left = [e for e in show.episodes if e.audio_url and e.download_status is None] if show.keep == "all" else []
        return {"busy": [], "now": None, "ahead": 0, "ahead_names": "", "ahead_show": None, "next": None,
                "waiting_bytes": 0, "paused": None, "owner_paused": False,
                "stopped": len(left), "stopped_bytes": sum(guessed_bytes(e) for e in left)}
    first = everything.index(busy[0])
    before = everything[:first]
    whose = list(dict.fromkeys(e.show.title for e in before))
    now = busy[0] if busy[0].download_status == DOWNLOADING else None
    return {"busy": busy, "now": now, "ahead": len(before), "ahead_names": names(whose),
            "ahead_show": before[0].show_id if before else None,
            "waiting_bytes": sum(guessed_bytes(e) for e in busy if e is not now),
            "next": busy[0], "paused": paused, "owner_paused": owner_paused(session), "stopped": 0,
            "at_once": at_once(session)}


def overall(session: Session) -> dict:
    """The Podcasts home page's box: the one downloading, and how many
    wait from how many shows; and each show's state for its tile."""
    everything = line(session)
    nows = [e for e in everything if e.download_status == DOWNLOADING]
    waiting = [e for e in everything if e.download_status != DOWNLOADING]
    for e in nows:
        e.show                       # (loaded now: the page names it)
    states, held = {}, owner_paused(session)
    for e in everything:
        states.setdefault(e.show_id, "paused" if held else "downloading" if e in nows else "waiting")
    # The box has a line for each download that can run: one per show still
    # in line (waiting or downloading), up to "Downloads at once". It only
    # shrinks as whole shows finish (not between two episodes of a show).
    shows_in_line = len({e.show_id for e in everything})
    return {"busy": everything, "now": nows[0] if nows else None, "nows": nows, "at_once": at_once(session),
            "slots": max(1, min(at_once(session), shows_in_line)),
            "waiting": len(waiting), "owner_paused": owner_paused(session),
            "new_waiting": sum(1 for e in waiting if e.front),
            "waiting_shows": len({e.show_id for e in waiting}),
            "waiting_bytes": sum(guessed_bytes(e) for e in waiting), "states": states,
            "paused": paused if everything else None}


def cancel(episodes) -> int:
    """Take waiting episodes off the queue (one that's downloading stops)."""
    n = 0
    for e in episodes:
        if e.download_status in BUSY:
            e.download_status, e.download_progress = None, None
            n += 1
    return n


def choose(session: Session, show: PodcastShow, keep: str) -> int:
    """The owner's choice for a show: "all" queues every episode not yet
    downloaded; "new" only those that come out from now on (none now).
    Returns how many joined the queue."""
    show.keep = keep
    if keep == "all":
        return queue(podcasts.episodes_of(session, show))
    return 0


def queue_new(session: Session, show: PodcastShow, new_ids: list[int]) -> int:
    """After a check: new episodes of a show the owner chose to keep."""
    if not show.keep or not new_ids:
        return 0
    return queue(session.scalars(select(PodcastEpisode).where(PodcastEpisode.id.in_(new_ids))), front=True)


def room(podcasts_dir: Path) -> int | None:
    """Free space on the podcasts folder's disk (None if it's not there)."""
    try:
        return shutil.disk_usage(podcasts_dir).free
    except OSError:
        return None


def folder_problem(podcasts_dir: Path) -> str | None:
    """Why files can't be saved in the podcasts folder, or None."""
    if not podcasts_dir.is_dir():
        return "missing"
    probe = podcasts_dir / ".airwave-can-write"
    try:
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return "not-writable"
    return None


# ------------------------------------------------------------------ the helper

def _open(url: str):
    """(Tests replace this.)"""
    request = urllib.request.Request(url, headers={"User-Agent": podcasts.USER_AGENT, "Accept": "*/*"})
    return urllib.request.urlopen(request, timeout=TIMEOUT)


def _claim(engine: Engine, podcasts_dir: Path) -> int | None:
    """Take the next waiting episode (in line: see ``in_line``), or None. Pauses
    (``paused``) when the disk is nearly full."""
    global paused
    with _CLAIM, Session(engine) as session:
        if owner_paused(session):
            return None
        downloading = list(session.scalars(
            select(PodcastEpisode).where(PodcastEpisode.download_status == DOWNLOADING)))
        if len(downloading) >= at_once(session):
            return None
        # (One per show at a time: no show's server gets several at once.)
        episode = session.scalars(
            select(PodcastEpisode).where(PodcastEpisode.download_status == WAITING,
                                         PodcastEpisode.show_id.not_in({e.show_id for e in downloading}))
            .order_by(*in_line()).limit(1)).first()
        if episode is None:
            paused = None
            return None
        problem = folder_problem(podcasts_dir)
        if problem:
            paused = ("The podcasts folder isn't there." if problem == "missing"
                      else "The app isn't allowed to save files in the podcasts folder.")
            return None
        free, spare = room(podcasts_dir), diskspace.spare_bytes(session)
        # (Room for this one, and for what the others still have to come.)
        coming = sum(guessed_bytes(e) * (1 - (e.download_progress or 0)) for e in downloading)
        if free is not None and free < spare + guessed_bytes(episode) + coming:
            paused = (f"The disk is nearly full (less than {diskspace.size_text(spare)} would be left; "
                      "you can change that in Settings, under Storage).")
            return None
        paused = None
        episode.download_status, episode.download_progress = DOWNLOADING, 0.0
        session.commit()
        return episode.id


def _update(engine: Engine, episode_id: int, **values) -> bool:
    """Change an episode's download details; False if it's gone or was
    cancelled meanwhile."""
    with Session(engine) as session:
        episode = session.get(PodcastEpisode, episode_id)
        if episode is None or episode.download_status != DOWNLOADING:
            return False
        for key, value in values.items():
            setattr(episode, key, value)
        session.commit()
        return True


def download_next(engine: Engine, podcasts_dir: Path) -> bool:
    """Download the next waiting episode. False if there was none (or
    downloading is paused)."""
    episode_id = _claim(engine, podcasts_dir)
    if episode_id is None:
        return False
    with Session(engine) as session:
        episode = session.get(PodcastEpisode, episode_id)
        folder_name = show_folder(session, podcasts_dir, episode.show)
        session.commit()
        url, expected = episode.audio_url, episode.audio_bytes
    folder = podcasts_dir / folder_name
    temporary = None
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with _open(url) as response:
            kind = response.headers.get("Content-Type")
            size = int(response.headers.get("Content-Length") or 0) or expected or 0
            temporary = folder / f"{TEMPORARY}{episode_id}"
            got, last = 0, 0.0
            with open(temporary, "wb") as out:
                while chunk := response.read(CHUNK):
                    out.write(chunk)
                    got += len(chunk)
                    if size and got / size - last >= 0.02:
                        last = min(got / size, 1.0)
                        if not _update(engine, episode_id, download_progress=last):
                            raise _Cancelled
        if got == 0:
            raise podcasts.CantFetch("The show's server sent an empty file.")
        try:
            audio = AudioFile(temporary)
        except Exception:
            audio = None
        if audio is None or not getattr(audio.info, "length", 0):
            raise podcasts.CantFetch("What the show's server sent isn't audio the app can play.")
        with Session(engine) as session:
            episode = session.get(PodcastEpisode, episode_id)
            if episode is None or episode.download_status != DOWNLOADING:
                raise _Cancelled
            name = free_name(folder, file_name(episode, suffix_for(episode, kind)))
            temporary.rename(folder / name)
            temporary = None
            episode.download_status, episode.download_error, episode.download_progress = DONE, None, None
            episode.file_path = f"{folder_name}/{name}"
            episode.file_bytes = got
            episode.original_name = original_name(url)
            episode.downloaded_at = utcnow()
            # The file's own length (feeds' figures are often off).
            episode.duration_seconds = audio.info.length
            session.commit()
    except _Cancelled:
        pass
    except (podcasts.CantFetch, urllib.error.URLError, OSError, ValueError) as error:
        _failed(engine, episode_id, _reason(error))
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return True


class _Cancelled(Exception):
    pass


def _failed(engine: Engine, episode_id: int, reason: str) -> None:
    """Mark a download failed, and when to try again (if it will be)."""
    with Session(engine) as session:
        episode = session.get(PodcastEpisode, episode_id)
        if episode is None or episode.download_status != DOWNLOADING:
            return
        episode.download_attempts = (episode.download_attempts or 0) + 1
        tries = episode.download_attempts
        episode.retry_at = utcnow() + RETRY_AFTER[tries - 1] if tries < MAX_TRIES else None
        episode.download_status, episode.download_progress, episode.download_error = FAILED, None, reason
        session.commit()


def _reason(error: Exception) -> str:
    if isinstance(error, podcasts.CantFetch):
        return str(error)
    if isinstance(error, urllib.error.HTTPError):
        return f"The show's server said no (error {error.code})."
    reason = getattr(error, "reason", None) or error
    if "timed out" in str(reason):
        return "The show's server took too long to answer."
    if isinstance(error, OSError) and getattr(error, "errno", None) == 28:
        return "The disk is full."
    return f"The app couldn't download it ({reason})."


def retry(episodes) -> int:
    n = 0
    for e in episodes:
        if e.download_status == FAILED:
            e.download_status, e.download_error = WAITING, None
            e.download_attempts, e.retry_at = 0, None
            e.queued_at, e.front = utcnow(), True      # (asked for: to the front)
            n += 1
    return n


def retry_due(session: Session) -> int:
    """Failed downloads whose time to try again has come go back in the
    queue (without counting as a fresh start). Returns how many."""
    n = 0
    for e in session.scalars(select(PodcastEpisode).where(
            PodcastEpisode.download_status == FAILED, PodcastEpisode.retry_at.is_not(None),
            PodcastEpisode.retry_at <= utcnow())):
        e.download_status, e.retry_at = WAITING, None
        n += 1
    return n


def recover(engine: Engine, podcasts_dir: Path) -> None:
    """After a restart: episodes that were downloading wait again, and
    half-downloaded files go."""
    with Session(engine) as session:
        for e in session.scalars(select(PodcastEpisode).where(PodcastEpisode.download_status == DOWNLOADING)):
            e.download_status, e.download_progress = WAITING, None
        session.commit()
    if podcasts_dir.is_dir():
        for folder in podcasts_dir.iterdir():
            if folder.is_dir():
                for f in folder.glob(TEMPORARY + "*"):
                    f.unlink(missing_ok=True)


def delete_files(podcasts_dir: Path, episodes) -> int:
    """Delete downloaded episodes' files (after the confirmation page).
    Returns how many went. Only files inside the podcasts folder."""
    n, root = 0, podcasts_dir.resolve()
    for e in episodes:
        if not e.file_path:
            continue
        path = (podcasts_dir / e.file_path).resolve()
        if root in path.parents and path.is_file():
            path.unlink()
            n += 1
        e.file_path, e.file_bytes, e.download_status, e.downloaded_at = None, None, None, None
    return n


def remove_empty_folder(podcasts_dir: Path, folder: str | None) -> None:
    """A show's folder, once nothing at all is left in it."""
    if not folder:
        return
    path = podcasts_dir / folder
    try:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        pass


def wake() -> None:
    _WAKE.set()


_started = False


def start(get_engine: Callable[[], Engine], get_dir: Callable[[], Path]) -> None:
    """Start the helpers (once): as many as could ever be asked for; each
    only takes an episode while fewer than the owner's "Downloads at once"
    are going. What a restart interrupted is tidied first, before any
    helper starts (so none of their files is mistaken for a leftover)."""
    global _started
    if _started:
        return
    _started = True
    try:
        recover(get_engine(), get_dir())
    except Exception:   # noqa: BLE001
        log.exception("Couldn't tidy up the podcast downloads")

    def helper() -> None:
        while True:
            try:
                while download_next(get_engine(), get_dir()):
                    pass
            except Exception:   # noqa: BLE001 (keep the helper going)
                log.exception("The podcast downloader stumbled")
            _WAKE.wait(timeout=60)
            _WAKE.clear()

    for n in range(1, max(AT_ONCE_CHOICES) + 1):
        threading.Thread(target=helper, name=f"podcast-downloads-{n}", daemon=True).start()
