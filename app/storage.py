"""How much room things take on the disk: the Settings page's Storage
readout (like an iPhone's), worked out when the page asks for it.

Each of the app's folders (radio recordings, audiobooks, the inbox and
the app's own data) is measured by adding up the sizes of the files in
it. Folders on the same disk share one bar: what the app's folders hold,
what else is on that disk ("OS and other files"), and the space still free. Folders
on different disks get a bar each.

This only reads: it never changes, moves or deletes anything."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

# The parts (each keeps its colour: see style.css), and the bar's order
# (the owner's): the system's, the app's, then what you collect.
RADIO, AUDIOBOOKS, PODCASTS, FEEDS, APP_DATA, INBOX, OTHER = (
    "radio", "audiobooks", "podcasts", "feeds", "data", "inbox", "other")
LABELS = {RADIO: "Radio recordings", AUDIOBOOKS: "Audiobooks", PODCASTS: "Archived Podcasts",
          FEEDS: "Podcast feed files", APP_DATA: "App data", INBOX: "Waiting in the inbox",
          OTHER: "OS and other files"}
# ("Archived Podcasts" are the shows downloaded; "Podcast feed files" the
# files the app makes for podcast apps, a different thing.)
ORDER = (OTHER, APP_DATA, RADIO, AUDIOBOOKS, PODCASTS, FEEDS, INBOX)

# What's inside the data folder: the podcast feeds' files (audiobooks
# made into one file each, a part of their own), and the rest, for App
# data's line of detail.
BOOK_FEEDS = "book-feeds"
PICTURES = ("artwork", "uploaded-artwork")
DATABASE = "airwave.db"


@dataclass
class Part:
    key: str          # one of ORDER
    label: str
    size: int         # bytes
    detail: list[tuple[str, int]] = field(default_factory=list)   # App data's pieces


@dataclass
class Disk:
    used: int         # bytes in use on the disk (by anything)
    free: int         # bytes free for the app to use
    parts: list[Part]

    @property
    def total(self) -> int:
        """The bar's whole length: used and free. (A disk also keeps some
        room back for the system; it's neither, so it isn't shown.)"""
        return self.used + self.free

    def share(self, size: int) -> float:
        """A part's share of the bar, as a percentage."""
        return 100 * size / self.total if self.total else 0.0

    @property
    def holds(self) -> str:
        """What's on this disk, for its heading when there are several."""
        names = [p.label for p in self.parts if p.key != OTHER]
        return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def folder_size(path: Path) -> int:
    """The sizes of every file in a folder (and the folders inside it)
    added up. Links aren't followed, and a file that can't be read (or
    goes while counting) is skipped."""
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _data_detail(data: Path) -> tuple[int, list[tuple[str, int]]]:
    """The data folder's size (without the podcast feeds' files), and its
    pieces: the database (with its working files), pictures, the
    database's backup copies and anything else."""
    pieces = {"database": 0, "pictures": 0, "backups": 0, "other": 0}
    try:
        entries = list(os.scandir(data))
    except OSError:
        entries = []
    for entry in entries:
        try:
            is_dir = entry.is_dir(follow_symlinks=False)
            size = folder_size(Path(entry.path)) if is_dir else entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
        name = entry.name
        if name == BOOK_FEEDS:
            continue
        if name in PICTURES:
            pieces["pictures"] += size
        elif name.startswith(DATABASE + ".before-"):
            pieces["backups"] += size
        elif name.startswith(DATABASE):
            pieces["database"] += size
        else:
            pieces["other"] += size
    return sum(pieces.values()), [(k, v) for k, v in pieces.items() if v]


def measure(folders: dict[str, Path]) -> list[Disk]:
    """The disks the app's folders (``folders``: radio, audiobooks,
    podcasts, data, inbox) are on, each with what's using it, biggest disk first."""
    by_disk: dict[int, list[Part]] = {}
    where: dict[int, Path] = {}
    for key in (RADIO, AUDIOBOOKS, PODCASTS, APP_DATA, INBOX):
        path = folders.get(key)
        if path is None or not path.is_dir():
            continue
        device = path.stat().st_dev
        found = by_disk.setdefault(device, [])
        if key == APP_DATA:
            # (Kept in the data folder, but a part of their own.)
            found.append(Part(FEEDS, LABELS[FEEDS], folder_size(path / BOOK_FEEDS)))
            size, detail = _data_detail(path)
        else:
            size, detail = folder_size(path), []
        found.append(Part(key, LABELS[key], size, detail))
        where.setdefault(device, path)
    disks = []
    for device, parts in by_disk.items():
        usage = shutil.disk_usage(where[device])
        ours = sum(p.size for p in parts)
        shown = [p for p in parts if p.size]
        # Everything else on the disk: other programs' files, the system's.
        other = max(0, usage.used - ours)
        if other:
            shown.append(Part(OTHER, LABELS[OTHER], other))
        disks.append(Disk(usage.used, usage.free, sorted(shown, key=lambda p: ORDER.index(p.key))))
    return sorted(disks, key=lambda d: d.total, reverse=True)
