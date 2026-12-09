"""Tests for the Settings page's Storage readout (app/storage.py).
Run with:  pytest"""

import re
from collections import namedtuple

from app import storage
from test_audiobooks import client  # noqa: F401 (the fixture)

Usage = namedtuple("Usage", "total used free")


def write(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def folders(tmp_path):
    names = {storage.RADIO: "library", storage.AUDIOBOOKS: "audiobooks",
             storage.APP_DATA: "data", storage.INBOX: "inbox"}
    for name in names.values():
        (tmp_path / name).mkdir(exist_ok=True)
    return {key: tmp_path / name for key, name in names.items()}


def test_adding_up_a_folder(tmp_path):
    write(tmp_path / "a.mp3", 1000)
    write(tmp_path / "Suspense" / "1948" / "b.mp3", 500)
    (tmp_path / "link.mp3").symlink_to(tmp_path / "a.mp3")     # (not counted twice)
    assert storage.folder_size(tmp_path) == 1500
    assert storage.folder_size(tmp_path / "nowhere") == 0


def test_one_disk_split_into_parts(tmp_path, monkeypatch):
    found = folders(tmp_path)
    write(found[storage.RADIO] / "Suspense" / "a.mp3", 3000)
    write(found[storage.AUDIOBOOKS] / "Doyle" / "Sherlock" / "01.mp3", 2000)
    write(found[storage.APP_DATA] / "airwave.db", 300)
    write(found[storage.APP_DATA] / "airwave.db-wal", 100)
    write(found[storage.APP_DATA] / "airwave.db.before-v44", 250)
    write(found[storage.APP_DATA] / "artwork" / "ab" / "abcd.jpg", 50)
    write(found[storage.APP_DATA] / "book-feeds" / "book-1-x.mp3", 900)
    # The disk: 10,000 bytes used (by anything), 90,000 free.
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda path: Usage(105_000, 10_000, 90_000))
    disk, = storage.measure(found)
    assert [(p.key, p.size) for p in disk.parts] == [
        ("other", 3400), ("data", 700), ("radio", 3000), ("audiobooks", 2000), ("feeds", 900)]
    # (The empty inbox isn't shown.)
    assert disk.parts[1].detail == [("database", 400), ("pictures", 50), ("backups", 250)]
    assert disk.total == 100_000 and disk.share(3000) == 3.0


def test_folders_on_two_disks(tmp_path, monkeypatch):
    found = folders(tmp_path)
    write(found[storage.RADIO] / "a.mp3", 3000)
    write(found[storage.APP_DATA] / "airwave.db", 300)
    real_stat = storage.Path.stat

    def stat(path, *args, **kwargs):     # the library is on a disk of its own
        result = real_stat(path, *args, **kwargs)
        if path == found[storage.RADIO]:
            return type("Stat", (), {"st_dev": -1, "st_mode": result.st_mode})()
        return result
    monkeypatch.setattr(storage.Path, "stat", stat)
    monkeypatch.setattr(storage.shutil, "disk_usage",
                        lambda path: Usage(10**9, 5000, 10**9 - 5000) if path == found[storage.RADIO]
                        else Usage(10**6, 1000, 10**6 - 1000))
    big, small = storage.measure(found)
    assert big.holds == "Radio recordings" and small.holds == "App data"


def test_the_settings_page(client, tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, "DATA_DIR", tmp_path / "data")
    page = client.get("/settings").text
    assert 'hx-get="/settings/storage"' in page and "Working out how much room things take" in page
    part = client.get("/settings/storage").text
    assert "used" in part and "free" in part and "Radio recordings" in part and "App data" in part
    assert part.index("OS and other files") < part.index("App data") < part.index("Radio recordings")
    assert "storage-disk" not in part                    # one disk: no heading for it
    widths = [float(w) for w in re.findall(r"width: ([\d.]+)%", part)]
    assert widths and sum(widths) <= 100
