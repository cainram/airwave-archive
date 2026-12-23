"""Room on the disk: how much the app always keeps free, checking before
anything big is written, and the warnings as the disk fills up.

**Keep free** (Settings → Storage, ``keep_free_gb``, 25 GB unless
changed): nothing the app writes may leave less than this free.
Uploads, adding files to the library or the audiobooks (when they have
to be copied), converting, joining, the audiobook files made for podcast
apps, unpacking zips and podcast downloads all ask ``check`` first, and
say plainly when there isn't room. If the disk fills up anyway (another
program wrote to it meanwhile), ``is_disk_full`` recognises the error so
the half-written file can be removed and the owner told what happened.

**Warnings** (a notice at the top of every page, with a button to the
Storage readout and Dismiss): when the disk is 60%, 70% and 80% full;
then, as it gets close to the point where the app stops saving, when
less than 100 GB, 50 GB and 20 GB are left before that point; and when
it has stopped. Dismissing one hides it until the next step is reached
(and freeing space resets them, so they come back if it fills again).
"""

from __future__ import annotations

import errno
import os
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app import settings

GB = 1024 ** 3                           # (as the Storage readout counts)
SPARE_CHOICES = (10, 25, 50, 100, 200)   # GB, for Settings
DEFAULT_SPARE_GB = 25
SETTING = "keep_free_gb"
DISMISSED = "disk_warning_dismissed"

PERCENT_STEPS = (60, 70, 80)             # % full
LEFT_STEPS = (100, 50, 20)               # GB left before the app stops saving

_spare = DEFAULT_SPARE_GB * GB           # the owner's choice, kept up to date by spare_bytes


def spare_bytes(session: Session | None = None) -> int:
    """How much room is always kept free (the owner's choice in Settings).
    Without a session, the choice last read (fine for helpers that have
    none: it's read at start-up and whenever Settings are saved)."""
    global _spare
    if session is None:
        return _spare
    try:
        gb = int(settings.get(session, SETTING) or 0)
    except ValueError:
        gb = 0
    _spare = (gb if gb in SPARE_CHOICES else DEFAULT_SPARE_GB) * GB
    return _spare


def free_bytes(folder: Path) -> int | None:
    """Room free for the app on the disk ``folder`` is on (or would be on:
    its nearest folder that exists). None if it can't be told."""
    for place in (folder, *folder.parents):
        if place.exists():
            try:
                return shutil.disk_usage(place).free
            except OSError:
                return None
    return None


def size_text(size: int) -> str:
    """Bytes as a person would say them: "750 MB", "1.4 GB", "312 GB"."""
    if size >= 100 * GB:
        return f"{size / GB:,.0f} GB"
    if size >= GB:
        return f"{size / GB:.1f} GB".replace(".0 GB", " GB")
    return f"{max(size, 0) / 1024 ** 2:,.0f} MB"


class NoRoom(RuntimeError):
    """There isn't room on the disk for it (the message says so plainly)."""


def no_room_message(what: str, needed: int, free: int, spare: int) -> str:
    return (f"There isn't room on the disk for {what}: it needs about {size_text(needed)}, and the disk has "
            f"{size_text(free)} free, of which the app always keeps {size_text(spare)} "
            "(you can change that in Settings, under Storage). Free up some space and try again.")


def check(folder: Path, needed: int, what: str = "it", session: Session | None = None) -> None:
    """Raise NoRoom if writing ``needed`` bytes into ``folder`` would leave
    less than the room kept free."""
    free = free_bytes(folder)
    spare = spare_bytes(session)
    if free is not None and free - needed < spare:
        raise NoRoom(no_room_message(what, needed, free, spare))


def room_left(folder: Path, session: Session | None = None) -> int | None:
    """How much can still be written into ``folder`` before the app stops
    (for the upload form, which checks before sending)."""
    free = free_bytes(folder)
    return None if free is None else max(0, free - spare_bytes(session))


def is_disk_full(error: BaseException) -> bool:
    """Is this the error a full disk gives? (A file being written, or the
    database: SQLite says "database or disk is full".)"""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, OSError) and error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)):
            return True
        if isinstance(error, sqlite3.OperationalError) and "disk is full" in str(error):
            return True
        if getattr(error, "orig", None) is not None:      # (SQLAlchemy wraps SQLite's errors)
            error = error.orig
            continue
        error = error.__cause__ or error.__context__
    return False


# ---- Warnings --------------------------------------------------------------

@dataclass
class Warning:
    step: int          # how serious: 1 (60% full) up to the last (stopped)
    percent: int       # how full the disk is
    free: int          # bytes free
    left: int          # bytes that can still be written before the app stops
    spare: int         # bytes kept free
    stopped: bool      # the app has stopped saving new files

    @property
    def level(self) -> str:
        """The notice's look: a note, a warning, or an error."""
        return "error" if self.stopped else "warning" if self.step > len(PERCENT_STEPS) else "note"


def disk_of(folders: list[Path]) -> tuple[int, int] | None:
    """(used, free) of the fullest disk the folders are on."""
    worst = None
    seen = set()
    for folder in folders:
        try:
            device = os.stat(folder).st_dev
            if device in seen:
                continue
            seen.add(device)
            usage = shutil.disk_usage(folder)
        except OSError:
            continue
        total = usage.used + usage.free
        if total and (worst is None or usage.used / total > worst[0] / (worst[0] + worst[1])):
            worst = (usage.used, usage.free)
    return worst


def warning_for(used: int, free: int, spare: int) -> Warning | None:
    """The warning for a disk with this much used and free, if any."""
    total = used + free
    if not total:
        return None
    percent = int(100 * used / total)
    left = free - spare
    step = sum(percent >= p for p in PERCENT_STEPS)
    for i, gb in enumerate(LEFT_STEPS):
        if left < gb * GB:
            step = len(PERCENT_STEPS) + i + 1
    stopped = left <= 0
    if stopped:
        step = len(PERCENT_STEPS) + len(LEFT_STEPS) + 1
    if not step:
        return None
    return Warning(step, percent, free, max(left, 0), spare, stopped)


def warning(session: Session, folders: list[Path]) -> Warning | None:
    """The warning to show on the pages now (None if there's none, or the
    owner dismissed it). Freeing space lowers what was dismissed, so a
    warning comes back if the disk fills again."""
    disk = disk_of(folders)
    if disk is None:
        return None
    found = warning_for(*disk, spare_bytes(session))
    step = found.step if found else 0
    try:
        dismissed = int(settings.get(session, DISMISSED) or 0)
    except ValueError:
        dismissed = 0
    if step < dismissed:
        try:
            settings.put(session, DISMISSED, str(step))
            session.commit()
        except Exception:   # noqa: BLE001 (a full disk can refuse even this: never mind)
            session.rollback()
        return None
    return found if found and step > dismissed else None


def dismiss(session: Session, step: int) -> None:
    """Hide the warnings up to this step (until a more serious one)."""
    settings.put(session, DISMISSED, str(step))
