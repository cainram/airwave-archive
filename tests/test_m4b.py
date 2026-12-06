"""Tests for audiobooks with chapters marked inside one file (an M4B's):
reading the marks, filing, the book page, your place, editing and Rescan.
Run with:  pytest"""

import json
import re
import shutil
import subprocess

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audiobooks, convert
from app.db import Book
from test_audiobooks import big_button, client, ids_of, report  # noqa: F401 (the fixture)
from test_export import make_mp3

SHERLOCK = [("01 - A Scandal in Bohemia", 0.0, 0.3), ("02 - The Red-Headed League", 0.3, 0.6),
            ("03 - A Case of Identity", 0.6, 1.0)]


def pretend_marks(monkeypatch, marks=SHERLOCK):
    """ffprobe's answer for every .m4b file: these chapters inside it."""
    found = [{"start_time": str(start), "end_time": str(end), "tags": {"title": title}}
             for title, start, end in marks]
    monkeypatch.setattr(audiobooks, "_marks_inside", lambda path: found)


def m4b(path):
    """A one-file book (sound a test can read, named as an M4B)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    make_mp3(path, 40)


def chapters(client):
    with Session(client.engine) as session:
        book = session.scalar(select(Book))
        return [(c.title, c.start_seconds, c.end_seconds, c.own_title) for c in book.chapters]


def file_it(client, **extra):
    ids = ids_of(client)
    (name, i), = ids.items()
    data = {"title": "The Adventures of Sherlock Holmes", "author": "Arthur Conan Doyle",
            "narrator": "", "series": "", "series_number": "", "description": "",
            "album": "The Adventures of Sherlock Holmes", "ids": [i], f"number-{i}": "1", f"title-{i}": ""}
    data.update({key.replace("ID", str(i)): value for key, value in extra.items()})
    return client.post("/audiobooks/inbox/book", data=data, follow_redirects=False), i


def test_reading_the_marks(monkeypatch, tmp_path):
    pretend_marks(monkeypatch)
    marks = audiobooks.read_marks(tmp_path / "book.m4b")
    assert [(m.title, m.start) for m in marks] == [
        ("A Scandal in Bohemia", 0.0), ("The Red-Headed League", 0.3), ("A Case of Identity", 0.6)]
    assert audiobooks.read_marks(tmp_path / "chapter.mp3") == []      # MP3s aren't looked inside
    pretend_marks(monkeypatch, SHERLOCK[:1])
    assert audiobooks.read_marks(tmp_path / "book.m4b") == []         # one mark: just the whole file


@pytest.mark.skipif(not convert.available(), reason="ffmpeg isn't installed")
def test_reading_a_real_m4b(tmp_path):
    """ffprobe's real answer for an M4A file with chapters marked inside."""
    meta = tmp_path / "chapters.txt"
    meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=1000\ntitle=01 - One\n"
                    "[CHAPTER]\nTIMEBASE=1/1000\nSTART=1000\nEND=2000\ntitle=02 - Two\n")
    made = tmp_path / "book.m4b"
    subprocess.run([convert.ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono",
                    "-i", str(meta), "-map", "0", "-map_chapters", "1", "-t", "2", "-c:a", "aac",
                    "-f", "mp4", str(made)], check=True)
    assert [(m.title, m.start) for m in audiobooks.read_marks(made)] == [("One", 0.0), ("Two", 1.0)]


def test_filing_an_m4b(client, monkeypatch):
    pretend_marks(monkeypatch)
    m4b(client.inbox / "Adventures of Sherlock Holmes_librivox.m4b")
    page = client.get("/audiobooks/inbox").text
    assert "3 chapters are marked inside this file:" in page and "Chapters (3," in page
    assert page.count('name="mark-') == 3 and 'value="A Scandal in Bohemia"' in page
    # Titles typed on the form are kept when the form comes back ("Update").
    sent, i = file_it(client, refresh="1", **{"mark-ID": ["Bohemia", "", "Identity"]})
    assert 'value="Bohemia"' in sent.text and 'value="Identity"' in sent.text
    sent, i = file_it(client, **{"mark-ID": ["A Scandal in Bohemia", "", "A Case of Identity!"]})
    assert sent.status_code == 303
    assert chapters(client) == [
        ("A Scandal in Bohemia", 0.0, 0.3, "A Scandal in Bohemia"),
        ("The Red-Headed League", 0.3, 0.6, "The Red-Headed League"),    # (left empty: its own)
        ("A Case of Identity!", 0.6, None, "A Case of Identity")]         # (the last runs to the end)
    page = client.get(sent.headers["location"]).text
    assert "3 chapters" in page and page.count('<li class="chapter') == 3


def a_filed_m4b(client, monkeypatch):
    pretend_marks(monkeypatch)
    m4b(client.books / "Arthur Conan Doyle" / "The Adventures of Sherlock Holmes" / "sherlock.m4b")
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        book = session.scalar(select(Book))
        return book.id, book.files[0].id


def test_playing_from_a_chapter_inside_the_file(client, monkeypatch):
    book, file = a_filed_m4b(client, monkeypatch)
    page = client.get(f"/audiobooks/books/{book}").text
    big = big_button(page)
    # One file to play, and where each chapter starts in it.
    assert re.search(r'data-queue="([^"]+)"', big).group(1).split() == [f"/audiobooks/files/{file}/audio"]
    marks = json.loads(re.search(r'data-marks="([^"]+)"', big).group(1).replace("&#34;", '"'))
    assert marks == [[0, 0.0, "A Scandal in Bohemia"], [0, 0.3, "The Red-Headed League"],
                     [0, 0.6, "A Case of Identity"]]
    # A chapter's button starts at its place in the file.
    second = page.split('aria-label="Play from The Red-Headed League"')[1].split("</button>")[0]
    assert f'data-resume-file="{file}" data-resume-at="0.3"' in second and "data-from-here" in second
    assert f'data-src="/audiobooks/files/{file}/audio#t=0.3"' in second


def test_your_place_in_an_m4b(client, monkeypatch):
    book, file = a_filed_m4b(client, monkeypatch)
    report(client, book, file, 0.7)
    page = client.get(f"/audiobooks/books/{book}").text
    assert '<span class="muted">In</span> A Case of Identity' in page
    assert page.count('class="chapter is-heard"') == 2
    assert f'data-resume-file="{file}"' in big_button(page)


def test_editing_an_m4bs_chapters(client, monkeypatch):
    book, file = a_filed_m4b(client, monkeypatch)
    page = client.get(f"/audiobooks/books/{book}/edit").text
    assert "from 0:00" in page and 'placeholder="The Red-Headed League"' in page
    assert f'/audiobooks/files/{file}/audio#t=0.3' in page          # its Play button starts there
    with Session(client.engine) as session:
        ids = [c.id for c in session.scalar(select(Book)).chapters]
    # Moving one chapter of the file doesn't split it: the file plays straight through.
    data = {"title": "The Adventures of Sherlock Holmes", "author": "Arthur Conan Doyle", "chapters": ids,
            f"number-{ids[0]}": "1", f"title-{ids[0]}": "Bohemia",
            f"number-{ids[1]}": "2", f"title-{ids[1]}": "",
            f"number-{ids[2]}": "1", f"title-{ids[2]}": "Identity"}
    assert client.post(f"/audiobooks/books/{book}/edit", data=data, follow_redirects=False).status_code == 303
    assert [c[0] for c in chapters(client)] == ["Bohemia", "The Red-Headed League", "Identity"]


def test_rescan_finds_the_marks_in_a_book_filed_before(client, monkeypatch):
    """A book filed before the app read the marks is one long chapter:
    Rescan (which reads every file again) splits it."""
    monkeypatch.setattr(audiobooks, "_marks_inside", lambda path: [])
    m4b(client.books / "Arthur Conan Doyle" / "The Adventures of Sherlock Holmes" / "sherlock.m4b")
    client.get("/audiobooks/books")
    assert len(chapters(client)) == 1
    pretend_marks(monkeypatch)
    client.post("/audiobooks/rescan")
    assert [c[0] for c in chapters(client)] == ["A Scandal in Bohemia", "The Red-Headed League",
                                                 "A Case of Identity"]


def test_rescan_leaves_a_typed_title_alone(client, monkeypatch):
    monkeypatch.setattr(audiobooks, "_marks_inside", lambda path: [])
    m4b(client.books / "Arthur Conan Doyle" / "The Adventures of Sherlock Holmes" / "sherlock.m4b")
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        book = session.scalar(select(Book))
        book.chapters[0].title = "All twelve stories"
        session.commit()
    pretend_marks(monkeypatch)
    client.post("/audiobooks/rescan")
    assert [c[0] for c in chapters(client)] == ["All twelve stories"]
