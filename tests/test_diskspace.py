"""Tests for room on the disk (app/diskspace.py): Keep free, checking
before writing, and the warnings at the top of the pages."""

import errno
import sqlite3

import pytest
from sqlalchemy.orm import Session

from app import diskspace, inbox, settings
from test_inbox import client, wav_bytes  # noqa: F401 (the fixture)

GB = diskspace.GB


def disk(monkeypatch, used_gb, free_gb):
    monkeypatch.setattr(diskspace, "disk_of", lambda folders: (used_gb * GB, free_gb * GB))


@pytest.mark.parametrize("used, free, step, level", [
    (500, 1500, 0, None),          # 25% full: nothing
    (1200, 800, 1, "note"),        # 60%
    (1450, 550, 2, "note"),        # 72%
    (1650, 350, 3, "note"),        # 82%
    (1900, 120, 4, "warning"),     # 95 GB left before the 25 GB kept free
    (1950, 70, 5, "warning"),      # 45 GB left
    (1980, 40, 6, "warning"),      # 15 GB left
    (1990, 20, 7, "error"),        # under 25 GB free: stopped
])
def test_the_steps(used, free, step, level):
    found = diskspace.warning_for(used * GB, free * GB, 25 * GB)
    assert (found.step if found else 0) == step
    assert (found.level if found else None) == level


def test_a_small_disk_goes_straight_to_room_left():
    found = diskspace.warning_for(70 * GB, 55 * GB, 25 * GB)     # 56% full, but only 30 GB to go
    assert found.step == 5 and found.left == 30 * GB


def test_the_warning_shows_dismisses_and_comes_back(client, monkeypatch):
    disk(monkeypatch, 1450, 550)
    page = client.get("/library").text
    assert "The disk is 72% full." in page and "See what's using the space" in page
    assert client.post("/disk-warning/dismiss", data={"step": "2"},
                       headers={"HX-Request": "true"}).text == ""
    assert "disk-warning" not in client.get("/library").text
    disk(monkeypatch, 1650, 350)                                   # fuller: back again
    assert "The disk is 82% full." in client.get("/library").text
    client.post("/disk-warning/dismiss", data={"step": "3"})
    disk(monkeypatch, 500, 1500)                                   # space freed...
    assert "disk-warning" not in client.get("/library").text
    disk(monkeypatch, 1450, 550)                                   # ...and filled again
    assert "The disk is 72% full." in client.get("/library").text


def test_getting_close_and_stopped(client, monkeypatch):
    monkeypatch.setattr(diskspace, "DEFAULT_SPARE_GB", 25)
    disk(monkeypatch, 1950, 70)
    page = client.get("/library").text
    assert "about 45 GB can still be added" in " ".join(page.split())
    disk(monkeypatch, 1990, 20)
    assert "it has stopped saving new" in " ".join(client.get("/library").text.split())


def test_no_warning_on_the_phone(client, monkeypatch):
    disk(monkeypatch, 1450, 550)
    phone = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148"}
    assert "disk-warning" not in client.get("/", headers=phone).text


def test_keep_free_is_saved_in_settings(client):
    page = client.get("/settings").text
    assert "Keep free on the disk" in page and "25 GB (default)" in page
    assert client.post("/settings/keep-free", data={"keep_free_gb": "100"},
                       follow_redirects=False).status_code == 303
    assert diskspace.spare_bytes() == 100 * GB
    assert client.post("/settings/keep-free", data={"keep_free_gb": "7"}).status_code == 400


def test_check(tmp_path, monkeypatch):
    monkeypatch.setattr(diskspace, "free_bytes", lambda folder: 30 * GB)
    monkeypatch.setattr(diskspace, "_spare", 25 * GB)
    diskspace.check(tmp_path, 4 * GB)
    with pytest.raises(diskspace.NoRoom, match="it needs about 6 GB, and the disk has 30 GB free"):
        diskspace.check(tmp_path, 6 * GB)


def test_uploads_that_wont_fit_are_refused(client, tmp_path, monkeypatch):
    page = client.get("/inbox").text
    assert "data-room=" in page and "data-no-room" in page
    monkeypatch.setattr(diskspace, "free_bytes", lambda folder: 1000)
    sent = client.post("/inbox/upload", files=[("files", ("a.wav", wav_bytes(tmp_path, "a.wav"), "audio/wav"))])
    assert sent.status_code == 400 and "Not enough room on the disk" in sent.text
    assert not list(client.box.glob("*")) if client.box.exists() else True


def test_a_disk_that_fills_up_while_saving(client, tmp_path, monkeypatch):
    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(inbox.shutil, "copyfileobj", full)
    sent = client.post("/inbox/upload", files=[("files", ("a.wav", wav_bytes(tmp_path, "a.wav"), "audio/wav"))])
    assert sent.status_code == 400 and "The disk filled up while this was being saved" in sent.text
    assert not [p for p in client.box.iterdir()]                    # nothing half-written left


def test_copying_into_another_disk_checks_first(tmp_path, monkeypatch):
    source = tmp_path / "a.mp3"
    source.write_bytes(b"x" * 1000)
    monkeypatch.setattr(inbox.os, "rename", lambda a, b: (_ for _ in ()).throw(OSError(errno.EXDEV, "cross")))
    monkeypatch.setattr(diskspace, "free_bytes", lambda folder: 500)
    with pytest.raises(diskspace.NoRoom):
        inbox.move_into(source, tmp_path / "library")
    assert source.exists()


def test_recognising_a_full_disk():
    assert diskspace.is_disk_full(OSError(errno.ENOSPC, "full"))
    assert diskspace.is_disk_full(sqlite3.OperationalError("database or disk is full"))
    assert not diskspace.is_disk_full(OSError(errno.ENOENT, "gone"))
