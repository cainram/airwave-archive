"""Tests for audiobooks: the folder layout, scanning, the Books and book
pages, and filing a book from the inbox. Run with:  pytest"""

import io
import json
import re

import pytest
from fastapi.testclient import TestClient
from mutagen.id3 import ID3, TALB, TCON, TIT2, TPE1, TRCK
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audiobooks
from app.db import Book, BookFile, InboxItem, make_engine
from test_export import make_mp3

PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148"}


def tagged_mp3(path, title=None, artist=None, album=None, track=None, frames=40, genre=None):
    make_mp3(path, frames)
    tags = ID3()
    for frame, value in ((TIT2, title), (TPE1, artist), (TALB, album), (TRCK, track), (TCON, genre)):
        if value:
            tags.add(frame(encoding=3, text=value))
    tags.save(path)


def librivox(folder, chapters=("00 - Prologue", "01 - Toward the Eternal Fires", "02 - A Strange World")):
    """A LibriVox book as it comes: only title, artist and album tags."""
    for n, title in enumerate(chapters):
        tagged_mp3(folder / f"earthscore_{n:02d}_burroughs_64kb.mp3", title=title,
                   artist="Edgar Rice Burroughs", album="At the Earth's Core")


def cover(path, colour="red"):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = io.BytesIO()
    Image.new("RGB", (40, 40), colour).save(data, "JPEG")
    path.write_bytes(data.getvalue())


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app.main as main
    for name in ("library", "inbox/audiobooks", "inbox/radio", "audiobooks"):
        (tmp_path / name).mkdir(parents=True)
    make_mp3(tmp_path / "library" / "Suspense" / "a.mp3")
    monkeypatch.setattr(main, "LIBRARY_DIR", tmp_path / "library")
    monkeypatch.setattr(main, "INBOX_DIR", tmp_path / "inbox")
    monkeypatch.setattr(main, "AUDIOBOOKS_DIR", tmp_path / "audiobooks")
    monkeypatch.setattr(main, "_engine", make_engine(tmp_path / "data" / "airwave.db"))
    audiobooks.scan_soon()
    client = TestClient(main.app)
    client.engine = main._engine
    client.books = tmp_path / "audiobooks"
    client.inbox = tmp_path / "inbox" / "audiobooks"     # the Audiobooks inbox
    client.radio_inbox = tmp_path / "inbox" / "radio"
    return client


def books(client):
    with Session(client.engine) as session:
        return {b.folder: (b.title, b.author, b.series, b.series_number, b.narrator,
                           [c.title for c in b.chapters])
                for b in session.scalars(select(Book))}


def book_id(client, folder):
    with Session(client.engine) as session:
        return session.scalar(select(Book.id).where(Book.folder == folder))


# ------------------------------------------------------------ folder names

def test_what_a_folder_says():
    assert audiobooks.from_folder("Jane Austen/Pride and Prejudice") == {
        "author": "Jane Austen", "series": None, "series_number": None, "title": "Pride and Prejudice"}
    assert audiobooks.from_folder("Arthur Conan Doyle/Sherlock Holmes/2 - The Sign of Four") == {
        "author": "Arthur Conan Doyle", "series": "Sherlock Holmes", "series_number": "2",
        "title": "The Sign of Four"}
    assert audiobooks.from_folder("Doyle/Holmes/Book 1 - A Study in Scarlet")["series_number"] == "1"
    assert audiobooks.from_folder("Doyle/Holmes/A Study in Scarlet")["series_number"] is None
    # A number with no series isn't a place in one: "1984" is a title.
    assert audiobooks.from_folder("George Orwell/1984")["title"] == "1984"
    assert audiobooks.from_folder("Treasure Island") == {
        "author": None, "series": None, "series_number": None, "title": "Treasure Island"}
    # Deeper folders: the last three count.
    assert audiobooks.from_folder("Fiction/Doyle/Holmes/3 - Hound")["author"] == "Doyle"


def test_where_a_book_goes():
    assert audiobooks.folder_for("Jane Austen", "Pride and Prejudice") == "Jane Austen/Pride and Prejudice"
    assert audiobooks.folder_for("Doyle", "The Sign of Four", "Sherlock Holmes", "2") == \
        "Doyle/Sherlock Holmes/2 - The Sign of Four"
    assert audiobooks.folder_for(None, "Beowulf") == "Unknown author/Beowulf"
    assert audiobooks.folder_for("A/B", "What? Now: 1") == "A_B/What_ Now_ 1"


class F:
    def __init__(self, name, title=None, track=None):
        self.name, self.tag_title, self.tag_track = name, title, track


def test_chapter_order():
    by_track = [F("b.mp3", "Two", "2/3"), F("a.mp3", "Three", "3"), F("c.mp3", "One", "1")]
    assert [f.tag_title for f in audiobooks.in_order(by_track)] == ["One", "Two", "Three"]
    by_title = [F("x.mp3", "10 - End"), F("y.mp3", "00 - Prologue"), F("z.mp3", "2 - Middle")]
    assert [f.tag_title for f in audiobooks.in_order(by_title)] == ["00 - Prologue", "2 - Middle", "10 - End"]
    # Not every title has a number: by name, counting numbers as numbers.
    by_name = [F("Chapter 10.mp3", "Ten"), F("Chapter 9.mp3"), F("Chapter 1.mp3", "1 - One")]
    assert [f.name for f in audiobooks.in_order(by_name)] == ["Chapter 1.mp3", "Chapter 9.mp3", "Chapter 10.mp3"]
    assert audiobooks.chapter_title(F("chapter_09_doyle.mp3")) == "chapter 09 doyle"


def test_chapter_numbers_come_off_titles():
    """The app numbers chapters itself, so numbers at the start of titles
    come off, but only when every title has one."""
    off = audiobooks.without_numbers
    assert off(["01 - Kidnapped", "02 - Marooned"]) == ["Kidnapped", "Marooned"]
    assert off(["1. One", "Chapter 2: Two", "Ch. 3 - Three", "Part 4 Four", "05 Five", "06_Six"]) == [
        "One", "Two", "Three", "Four", "Five", "Six"]
    assert off(["1984", "Animal Farm"]) == ["1984", "Animal Farm"]       # not all numbered
    assert off(["Chapter 1", "Chapter 2"]) == ["Chapter 1", "Chapter 2"]  # nothing left: kept
    # Two numbers (LibriVox's way): both come off. "Chapter N" comes off on its own.
    assert off(["01 - Prologue & Introduction", "02 - Chapter 1: Stellara", "07 - Chapter 6: The Island"]) == [
        "Prologue & Introduction", "Stellara", "The Island"]
    assert off(["Prologue", "Chapter 1: Stellara", "Part 2: The Return"]) == [
        "Prologue", "Stellara", "Part 2: The Return"]
    assert audiobooks.chapter_title(F("x.mp3", "Chapter 9")) == "Chapter 9"


# ------------------------------------------------------------------ scanning

def test_books_in_the_folder_are_found(client):
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    tagged_mp3(client.books / "Doyle" / "Sherlock Holmes" / "2 - The Sign of Four" / "01.mp3", title="Ch 1")
    cover(client.books / "Doyle" / "Sherlock Holmes" / "2 - The Sign of Four" / "cover.jpg")
    tagged_mp3(client.books / "Treasure Island" / "1.mp3", artist="Robert Louis Stevenson")
    make_mp3(client.books / "loose.mp3")                 # at the very top: not a book
    page = client.get("/audiobooks/books").text
    assert "3 books" in page
    assert books(client) == {
        "Edgar Rice Burroughs/At the Earth's Core": (
            "At the Earth's Core", "Edgar Rice Burroughs", None, None, None,
            ["Prologue", "Toward the Eternal Fires", "A Strange World"]),
        "Doyle/Sherlock Holmes/2 - The Sign of Four": (
            "The Sign of Four", "Doyle", "Sherlock Holmes", "2", None, ["Ch 1"]),
        "Treasure Island": ("Treasure Island", "Robert Louis Stevenson", None, None, None, ["1"]),
    }
    # Sorted by title, without "The".
    titles = re.findall(r'<span class="tile-name">([^<]+)</span>', page)
    assert titles == ["At the Earth&#39;s Core", "The Sign of Four", "Treasure Island"]
    with Session(client.engine) as session:
        holmes = session.scalar(select(Book).where(Book.series == "Sherlock Holmes"))
        assert holmes.art_hash                                # cover.jpg
    assert f'src="/art/{holmes.art_hash}.jpg"' in page


def test_a_book_page(client):
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    client.get("/audiobooks/books")
    page = client.get(f"/audiobooks/books/{book_id(client, 'Edgar Rice Burroughs/At the Earth' + chr(39) + 's Core')}").text
    assert "<h1>At the Earth&#39;s Core</h1>" in page
    assert '<p class="book-author"><a href="/audiobooks/authors?name=Edgar%20Rice%20Burroughs">Edgar Rice Burroughs</a></p>' in page
    assert "3 chapters" in page
    assert re.findall(r'<span class="chapter-title">([^<]+)</span>', page) == [
        "Prologue", "Toward the Eternal Fires", "A Strange World"]
    # The big Play button plays every chapter, in order, naming each.
    big = page.split('class="play-button button primary"')[1].split("</button>")[0]
    queue = re.search(r'data-queue="([^"]+)"', big).group(1).split()
    assert len(queue) == 3 and all(q.startswith("/audiobooks/files/") for q in queue)
    marks = json.loads(re.search(r'data-marks="([^"]+)"', big).group(1).replace("&#34;", '"'))
    assert marks == [[0, 0.0, "Prologue"], [1, 0.0, "Toward the Eternal Fires"], [2, 0.0, "A Strange World"]]
    assert "data-episode" not in big                     # (no place-keeping yet: 2b)
    # A chapter's button plays from that chapter on.
    third = page.split('aria-label="Play from A Strange World"')[1].split("</button>")[0]
    assert len(re.search(r'data-queue="([^"]+)"', third).group(1).split()) == 1
    # Its file can be played.
    sent = client.get(queue[0])
    assert sent.status_code == 200 and sent.headers["content-type"] == "audio/mpeg"
    assert client.get("/audiobooks/files/999/audio").status_code == 404
    assert client.get("/audiobooks/books/999").status_code == 404


def test_changes_in_the_folder(client):
    folder = client.books / "Edgar Rice Burroughs" / "At the Earth's Core"
    librivox(folder)
    client.get("/audiobooks/books")
    (folder / "earthscore_01_burroughs_64kb.mp3").unlink()
    tagged_mp3(folder / "earthscore_03_burroughs_64kb.mp3", title="03 - A Change of Masters")
    client.post("/audiobooks/rescan")
    found = books(client)["Edgar Rice Burroughs/At the Earth's Core"][5]
    assert found == ["Prologue", "Toward the Eternal Fires", "A Strange World",
                     "A Change of Masters"]
    page = client.get(f"/audiobooks/books/{book_id(client, 'Edgar Rice Burroughs/At the Earth' + chr(39) + 's Core')}").text
    assert "Toward" not in page.split("<h2>Chapters</h2>")[1]          # missing: not listed
    assert "The file of 1\n  chapter can" in page
    # A book whose folder has gone isn't listed.
    for f in folder.iterdir():
        f.unlink()
    client.post("/audiobooks/rescan")
    assert "No audiobooks yet." in client.get("/audiobooks/books").text


def test_audiobooks_home(client):
    assert "No audiobooks yet." in client.get("/audiobooks").text
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    audiobooks.scan_soon()
    home = client.get("/audiobooks").text
    assert "Recently added" in home and "At the Earth&#39;s Core" in home


def test_without_an_audiobooks_folder(client, monkeypatch, tmp_path):
    import app.main as main
    monkeypatch.setattr(main, "AUDIOBOOKS_DIR", tmp_path / "nowhere")
    audiobooks.scan_soon()
    assert "The audiobooks folder isn't set up yet." in client.get("/audiobooks/books").text


def test_radio_doesnt_see_books(client):
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    client.get("/audiobooks/books")
    assert "Earth" not in client.get("/series").text
    assert "Earth" not in client.get("/library").text


# ----------------------------------------------------------- from the inbox

def nudges(page):
    """Radio's inbox's lines about files that look like an audiobook."""
    return re.findall(r'<em>([^<]+)</em>(?: \(([^)]+)\))? looks like an audiobook', page)


def radio_cards(page):
    return re.findall(r'aria-label="Listen to ([^"]+)"', page)


def test_the_audiobooks_inbox(client):
    librivox(client.inbox)
    make_mp3(client.inbox / "loose.mp3")
    page = client.get("/audiobooks/inbox").text
    # The book is open straight away, as chapter cards.
    assert '<h2 id="filing"><em>At the Earth&#39;s Core</em></h2>' in page
    assert len(cards(page)) == 3 and "Update Chapter Order" in page
    assert "Other files waiting in the inbox (1)" in page and "loose.mp3" in page
    assert "Also waiting" not in page
    # Another book waiting is listed, to open instead.
    for n in (1, 2):
        tagged_mp3(client.inbox / f"emma{n}.mp3", title=f"Chapter {n}", artist="Jane Austen", album="Emma")
    page = client.get("/audiobooks/inbox").text
    assert "Also waiting (1)" in page and 'href="/audiobooks/inbox?album=Emma"' in page
    emma = client.get("/audiobooks/inbox?album=Emma").text
    assert '<h2 id="filing"><em>Emma</em></h2>' in emma and len(cards(emma)) == 2
    assert 'href="/audiobooks/inbox?album=At%20the%20Earth%27s%20Core"' in emma
    for n in (1, 2):
        (client.inbox / f"emma{n}.mp3").unlink()
    page = client.get("/audiobooks/inbox").text
    # Radio's inbox doesn't show them, and its menu count is its own.
    radio = client.get("/inbox").text
    assert "The inbox is empty." in radio and "earthscore" not in radio
    assert '<span class="menu-count"><span class="visually-hidden">, </span>4<' in page
    assert 'class="menu-count"' not in radio.split('id="menu"')[1].split("</nav>")[0]
    # Rejecting a waiting book deletes its files from the inbox.
    with Session(client.engine) as session:
        ids = [i.id for i in session.scalars(select(InboxItem)) if i.name.startswith("earthscore")]
    client.post("/audiobooks/inbox/reject", data={"ids": ids})
    assert sorted(p.name for p in client.inbox.iterdir()) == ["loose.mp3"]


def test_uploading_to_the_audiobooks_inbox(client):
    import io
    make_mp3(client.inbox.parent.parent / "tmp.mp3")
    sent = client.post("/audiobooks/inbox/upload", follow_redirects=False, files=[
        ("files", ("book.m4b", (client.inbox.parent.parent / "tmp.mp3").read_bytes(), "audio/mp4"))])
    assert sent.status_code == 303 and sent.headers["location"].startswith("/audiobooks/inbox?uploaded=1")
    assert [p.name for p in client.inbox.iterdir()] == ["book.m4b"]
    assert not list(client.radio_inbox.iterdir())
    # A name taken in radio's inbox isn't used in the Audiobooks one.
    make_mp3(client.radio_inbox / "show.mp3")
    client.post("/audiobooks/inbox/upload", files=[("files", ("show.mp3", b"x" * 500, "audio/mpeg"))])
    assert sorted(p.name for p in client.inbox.iterdir()) == ["book.m4b", "show (2).mp3"]


def test_the_nudge_in_radios_inbox(client):
    librivox(client.radio_inbox)
    # A radio series' files share an album that's just their series: no nudge.
    for n in (1, 2):
        tagged_mp3(client.radio_inbox / f"suspense{n}.mp3", title=f"Episode {n}", artist="Suspense",
                   album="Suspense")
    page = client.get("/inbox").text
    assert nudges(page) == [("At the Earth&#39;s Core", "Edgar Rice Burroughs")]
    # The files stay radio's (and are added like any others) until moved.
    assert len(radio_cards(page)) == 5 and "Add all 5 to library" in page
    ids = re.findall(r'name="to" value="audiobooks">\s*((?:<input type="hidden" name="ids" value="\d+">)+)', page)
    ids = re.findall(r'value="(\d+)"', ids[0])
    sent = client.post("/inbox/move", data={"to": "audiobooks", "ids": ids}, follow_redirects=False)
    assert sent.headers["location"] == "/audiobooks/inbox?moved=3"
    assert sorted(p.name for p in client.radio_inbox.iterdir()) == ["suspense1.mp3", "suspense2.mp3"]
    assert len(list(client.inbox.iterdir())) == 3
    assert "Moved 3 files here from radio's inbox." in client.get(sent.headers["location"]).text
    assert nudges(client.get("/inbox").text) == []


def test_the_nudge_in_the_audiobooks_inbox(client):
    make_mp3(client.inbox / "Suspense 1947-03-12 The Hitchhiker.mp3")
    librivox(client.inbox)
    page = client.get("/audiobooks/inbox").text
    assert "1 file looks like radio" in page
    item = re.search(r'name="to" value="radio">\s*<input type="hidden" name="ids" value="(\d+)">', page).group(1)
    sent = client.post("/inbox/move", data={"to": "radio", "ids": [item]}, follow_redirects=False)
    assert sent.headers["location"] == "/inbox?moved=1"
    assert [p.name for p in client.radio_inbox.iterdir()] == ["Suspense 1947-03-12 The Hitchhiker.mp3"]
    assert "Moved 1 file here from the Audiobooks inbox." in client.get("/inbox?moved=1").text


def test_other_signs_of_a_book(client):
    box = client.radio_inbox
    # One M4B file is a book (named after its title tag, or its file).
    make_mp3(box / "Pride and Prejudice.m4b")
    # So is one with an "Audiobook" genre.
    tagged_mp3(box / "emma.mp3", title="Emma", artist="Jane Austen", genre="Audiobook")
    # Files sharing an album, but dated like radio: not a book.
    for day in (12, 19):
        tagged_mp3(box / f"Lux Radio Theatre 1947-03-{day}.mp3", album="Lux Classics")
    # Unless something says "book" anyway.
    for n in (1, 2):
        tagged_mp3(box / f"Chapter 1947-0{n}-01.mp3", album="Dated Book", genre="Audiobook")
    page = client.get("/inbox").text
    assert nudges(page) == [("Dated Book", ""), ("Emma", "Jane Austen"), ("Pride and Prejudice", "")]
    # In the Audiobooks inbox, the filing form finds a book named after its file.
    make_mp3(client.inbox / "Persuasion.m4b")
    client.get("/audiobooks/inbox")
    form = client.get("/audiobooks/inbox?album=Persuasion").text
    assert 'value="Persuasion"' in form and "Persuasion.m4b" in form


def test_the_form(client):
    librivox(client.inbox)
    make_mp3(client.inbox / "other.mp3")
    client.get("/audiobooks/inbox")
    page = client.get("/audiobooks/inbox").text
    assert 'value="At the Earth&#39;s Core"' in page and 'value="Edgar Rice Burroughs"' in page
    assert cards(page) == [("1", "Prologue"), ("2", "Toward the Eternal Fires"),
                           ("3", "A Strange World")]
    assert "Other files waiting in the inbox (1)" in page and "Add to the book" in page
    # Enter in a box mustn't press the first "Leave out".
    assert page.index('name="refresh" value="1" tabindex="-1"') < page.index(">Leave out<")
    assert "It goes into the folder <strong>Edgar Rice Burroughs/At the Earth&#39;s Core</strong>" in page
    # On a phone, it's for a computer.
    assert "Use a computer" in client.get("/audiobooks/inbox", headers=PHONE).text
    # The form's old address leads to the inbox.
    old = client.get("/audiobooks/inbox/book?album=At the Earth's Core", follow_redirects=False)
    assert old.headers["location"] == "/audiobooks/inbox?album=At%20the%20Earth%27s%20Core"


def cards(page):
    """The chapter cards on the form: (number, title) each, in order."""
    return re.findall(r'name="number-\d+" type="text" inputmode="decimal" value="([^"]*)"[\s\S]*?'
                      r'name="title-\d+" type="text" maxlength="200" value="([^"]*)"', page)


def ids_of(client):
    with Session(client.engine) as session:
        return {i.name: i.id for i in session.scalars(select(InboxItem))}


def file_book(client, names=None, **values):
    """Send the form with these files (all, by name) as chapters 1, 2, 3...
    with their own titles (``title-<file name>`` / ``number-<file name>``
    in ``values`` change them)."""
    ids = ids_of(client)
    names = sorted(ids) if names is None else names
    data = {"title": "At the Earth's Core", "author": "Edgar Rice Burroughs", "narrator": "",
            "series": "", "series_number": "", "description": "",
            "album": "At the Earth's Core", "ids": [ids[n] for n in names]}
    for n, name in enumerate(names, start=1):
        data[f"number-{ids[name]}"] = values.pop(f"number-{name}", str(n))
        data[f"title-{ids[name]}"] = values.pop(f"title-{name}", "")
    data.update(values)
    return client.post("/audiobooks/inbox/book", data=data, follow_redirects=False)


def test_filing_a_book(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    sent = file_book(client, narrator="Mark Nelson", series="Pellucidar", series_number="1",
                     description="Down into the hollow earth.")
    assert sent.status_code == 303
    assert sent.headers["location"].endswith("?added=1")
    folder = "Edgar Rice Burroughs/Pellucidar/1 - At the Earth's Core"
    assert sorted(p.name for p in (client.books / folder).iterdir()) == [
        "earthscore_00_burroughs_64kb.mp3", "earthscore_01_burroughs_64kb.mp3",
        "earthscore_02_burroughs_64kb.mp3"]
    assert not list(client.inbox.iterdir())
    assert ids_of(client) == {}
    assert books(client)[folder] == ("At the Earth's Core", "Edgar Rice Burroughs", "Pellucidar", "1",
                                     "Mark Nelson", ["Prologue", "Toward the Eternal Fires",
                                                     "A Strange World"])
    page = client.get(sent.headers["location"]).text
    assert "Added to your audiobooks" in page and 'Read by <a href="/audiobooks/readers?name=Mark%20Nelson">Mark Nelson</a>' in page
    assert 'Book 1 of <a href="/audiobooks/series?name=Pellucidar"><em>Pellucidar</em></a>' in page and "Down into the hollow earth." in page
    # A later scan keeps the typed details.
    client.post("/audiobooks/rescan")
    assert books(client)[folder][4] == "Mark Nelson"


def test_filing_only_the_ticked_files(client):
    librivox(client.inbox)
    make_mp3(client.inbox / "other.mp3")
    client.get("/audiobooks/inbox")
    file_book(client, names=["earthscore_00_burroughs_64kb.mp3", "earthscore_01_burroughs_64kb.mp3"])
    assert sorted(ids_of(client)) == ["earthscore_02_burroughs_64kb.mp3", "other.mp3"]


def test_mistakes_in_the_form(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    sent = file_book(client, title="  ")
    assert sent.status_code == 400 and "Give the book a title." in sent.text
    sent = file_book(client, series_number="two", series="Pellucidar")
    assert "A number, like 2 or 2.5." in sent.text
    sent = file_book(client, series_number="2")
    assert "Give the series&#39; name too" in sent.text
    sent = file_book(client, names=[])
    assert "Add at least one file to the book." in sent.text
    assert len(ids_of(client)) == 3                      # nothing moved
    assert not any(client.books.iterdir())


def test_a_folder_already_taken(client):
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    sent = file_book(client)
    assert sent.status_code == 400 and "There&#39;s already a book in the folder" in sent.text
    assert len(ids_of(client)) == 3


def test_update_the_list_doesnt_file(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    sent = file_book(client, author="E. R. Burroughs", refresh="1")
    assert sent.status_code == 200
    assert "It goes into the folder <strong>E. R. Burroughs/At the Earth&#39;s Core</strong>" in sent.text
    assert len(ids_of(client)) == 3


def test_chapters_typed_on_the_form(client):
    """Like the inbox's cards: each chapter's number and title can be
    changed; the numbers set the order."""
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    first, last = "earthscore_00_burroughs_64kb.mp3", "earthscore_02_burroughs_64kb.mp3"
    sent = file_book(client, **{f"number-{first}": "4", f"title-{first}": "  Prologue  ",
                                f"title-{last}": "Chapter Two"})
    assert sent.status_code == 303
    folder = "Edgar Rice Burroughs/At the Earth's Core"
    # (An empty title is the file's own.)
    assert books(client)[folder][5] == ["Toward the Eternal Fires", "Chapter Two", "Prologue"]
    with Session(client.engine) as session:
        assert [c.position for c in session.scalar(select(Book)).chapters] == [1, 2, 3]
    client.post("/audiobooks/rescan")                 # the order is kept
    assert books(client)[folder][5] == ["Toward the Eternal Fires", "Chapter Two", "Prologue"]


def test_putting_chapters_in_order(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    first = "earthscore_00_burroughs_64kb.mp3"
    sent = file_book(client, refresh="1", **{f"number-{first}": "9", f"title-{first}": "Prologue"})
    assert sent.status_code == 200
    assert cards(sent.text) == [("1", ""), ("2", ""), ("3", "Prologue")]   # renumbered
    assert len(ids_of(client)) == 3
    # A number typed says where the chapter goes; the others make room.
    second, third = "earthscore_01_burroughs_64kb.mp3", "earthscore_02_burroughs_64kb.mp3"
    sent = file_book(client, refresh="1", **{f"number-{second}": "1", f"title-{second}": "B",
                                             f"title-{first}": "A", f"title-{third}": "C"})
    assert cards(sent.text) == [("1", "B"), ("2", "A"), ("3", "C")]
    sent = file_book(client, refresh="1", **{f"number-{first}": "3", f"title-{first}": "A",
                                             f"title-{second}": "B", f"title-{third}": "C"})
    assert cards(sent.text) == [("1", "B"), ("2", "C"), ("3", "A")]
    sent = file_book(client, refresh="1", **{f"number-{third}": "1.5", f"title-{first}": "A",
                                             f"title-{second}": "B", f"title-{third}": "C"})
    assert cards(sent.text) == [("1", "A"), ("2", "C"), ("3", "B")]
    sent = file_book(client, **{f"number-{first}": "two"})
    assert sent.status_code == 400 and "A number." in sent.text
    assert len(ids_of(client)) == 3


def test_leaving_a_chapter_out(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    ids = ids_of(client)
    middle = ids["earthscore_01_burroughs_64kb.mp3"]
    sent = file_book(client, leave=str(middle))
    assert sent.status_code == 200
    assert [n for n, _ in cards(sent.text)] == ["1", "2"]
    assert f'name="number-{middle}"' not in sent.text
    assert "Other files waiting in the inbox (1)" in sent.text
    assert len(ids_of(client)) == 3                      # still in the inbox
    # And back again, at the end.
    names = ["earthscore_00_burroughs_64kb.mp3", "earthscore_02_burroughs_64kb.mp3"]
    sent = file_book(client, names=names, add=str(middle))
    assert cards(sent.text)[2] == ("3", "Toward the Eternal Fires")
    # Filing without it leaves it in the inbox.
    file_book(client, names=names)
    assert list(ids_of(client)) == ["earthscore_01_burroughs_64kb.mp3"]


def test_files_waiting_from_before_get_their_tags(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    with Session(client.engine) as session:
        for item in session.scalars(select(InboxItem)):
            item.tags_json = None                     # as if waiting since version 30
        session.commit()
    assert "<em>At the Earth&#39;s Core</em></h2>" in client.get("/audiobooks/inbox").text


def test_a_book_on_a_phone(client):
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    page = client.get("/audiobooks/books", headers=PHONE).text
    assert "At the Earth&#39;s Core" in page and "Rescan" not in page
    with Session(client.engine) as session:
        book = session.scalar(select(Book))
    assert "A Strange World" in client.get(f"/audiobooks/books/{book.id}", headers=PHONE).text


# ----------------------------------------------------------------- listening

def a_book(client):
    """At the Earth's Core in the folder: (book id, its files' ids in order)."""
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core",
             chapters=("00 - Prologue", "01 - Toward the Eternal Fires", "02 - A Strange World"))
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        book = session.scalar(select(Book))
        return book.id, [c.file_id for c in book.chapters]


def report(client, book, file, at, finished=False):
    data = {"file": str(file), "at": str(at)}
    if finished:
        data["finished"] = "1"
    return client.post(f"/audiobooks/listening/{book}", data=data)


def big_button(page):
    return page.split('class="play-button button primary"')[1].split("</button>")[0]


def test_your_place_in_a_book_is_kept(client):
    book, files = a_book(client)
    page = client.get(f"/audiobooks/books/{book}").text
    assert f'data-save-to="/audiobooks/listening/{book}"' in big_button(page)
    assert "data-resume-file" not in big_button(page) and "▶ Play" in big_button(page)
    assert report(client, book, files[1], 0.6).status_code == 204
    page = client.get(f"/audiobooks/books/{book}").text
    big = big_button(page)
    assert f'data-resume-file="{files[1]}"' in big and 'data-resume-at="0.0"' in big
    assert "▶ Resume" in big
    # The resuming button's queue is the whole book, so it can find the chapter.
    assert len(re.search(r'data-queue="([^"]+)"', big).group(1).split()) == 3
    assert "<span class=\"muted\">In</span> Toward the Eternal Fires" in page
    assert "You&#39;re here" in page or "You're here" in page
    # Chapters before it count as heard; a chapter's own button starts there.
    assert page.count('class="chapter is-heard"') == 1
    third = page.split('aria-label="Play from A Strange World"')[1].split("</button>")[0]
    assert "data-from-here" in third and "data-resume-file" not in third


def test_continue_listening_and_finishing(client):
    book, files = a_book(client)
    assert "Continue listening" not in client.get("/audiobooks").text
    report(client, book, files[2], 0.5)
    home = client.get("/audiobooks").text
    assert "Continue listening" in home and "A Strange World" in home
    assert f'action="/audiobooks/listening/{book}/dismiss"' in home
    # Hearing the end finishes it.
    report(client, book, files[2], 0, finished=True)
    home = client.get("/audiobooks").text
    assert "Continue listening" not in home
    assert "Finished</h2>" in home and "✓ Finished" in home
    page = client.get(f"/audiobooks/books/{book}").text
    assert "Mark as not finished" in page and page.count('class="chapter is-heard"') == 3
    # Not finished: from the beginning again.
    client.post(f"/audiobooks/books/{book}/finished", data={"finished": "0"})
    page = client.get(f"/audiobooks/books/{book}").text
    assert "Mark as finished" in page and "✓ Finished" not in page and "▶ Play" in big_button(page)
    client.post(f"/audiobooks/books/{book}/finished", data={"finished": "1"})
    assert "✓ Finished" in client.get(f"/audiobooks/books/{book}").text


def test_dismissing_keeps_the_place(client):
    book, files = a_book(client)
    report(client, book, files[1], 30)
    client.post(f"/audiobooks/listening/{book}/dismiss")
    assert "Continue listening" not in client.get("/audiobooks").text
    assert 'data-resume-at="27.0"' in big_button(client.get(f"/audiobooks/books/{book}").text)
    report(client, book, files[1], 45)                   # listening again brings it back
    assert "Continue listening" in client.get("/audiobooks").text


def test_odd_reports(client):
    book, files = a_book(client)
    assert report(client, book, "x", 3).status_code == 400
    assert report(client, 999, files[0], 3).status_code == 404
    report(client, book, 99999, 3)                       # not this book's file: ignored
    with Session(client.engine) as session:
        assert session.scalar(select(Book)).listening.file_id is None
    # The very start of the book isn't "started".
    report(client, book, files[0], 4)
    assert "Continue listening" not in client.get("/audiobooks").text


def test_a_book_and_radio_keep_separate_places(client):
    book, files = a_book(client)
    report(client, book, files[1], 30)
    assert "Continue listening" not in client.get("/radio").text


def test_tidying_titles_filed_before(client):
    """Books filed before titles lost their numbers lose them once, unless
    a title was typed."""
    from app.db import BookChapter
    for name in ("One", "Two"):
        librivox(client.books / "Edgar Rice Burroughs" / name)
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        for c in session.scalars(select(BookChapter)):          # as filed before
            c.title = audiobooks.chapter_title(c.file)
        typed = session.scalar(select(Book).where(Book.folder.endswith("Two")))
        typed.chapters[0].title = "My own title"
        session.commit()
        assert audiobooks.tidy_chapter_titles(session) == 1
        session.commit()
    assert books(client)["Edgar Rice Burroughs/One"][5] == ["Prologue", "Toward the Eternal Fires",
                                                            "A Strange World"]
    assert books(client)["Edgar Rice Burroughs/Two"][5] == ["My own title", "01 - Toward the Eternal Fires",
                                                            "02 - A Strange World"]


# ------------------------------------------------------------------ feeds

def a_book_with_a_feed(client):
    librivox(client.books / "Edgar Rice Burroughs" / "At the Earth's Core")
    audiobooks.scan_soon()
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        book_id = session.scalar(select(Book.id))
    assert "Make a podcast feed" in client.get(f"/audiobooks/books/{book_id}").text
    sent = client.post(f"/audiobooks/books/{book_id}/feed", follow_redirects=False)
    return book_id, sent.headers["location"]


def test_a_feed_of_a_book(client):
    from app import bookfeeds
    from app.db import Feed
    book_id, feed_page = a_book_with_a_feed(client)
    assert re.fullmatch(r"/audiobooks/feeds/\d+\?made=1", feed_page)
    feed_id = int(re.search(r"(\d+)", feed_page)[1])
    page = client.get(feed_page).text
    assert "Feed made." in page and "Draft" in page
    # The chapters, as they'll be marked inside the book's one file.
    assert re.findall(r'<td class="num">\d+</td><td>([^<]+)</td>', page) == [
        "Prologue", "Toward the Eternal Fires", "A Strange World"]
    # (The progress line replaces only itself, never the whole page.)
    assert 'hx-target="this" hx-swap="outerHTML"' in page or "ffmpeg isn't installed" in page
    assert 'id="book-feed-making"' in page or "ffmpeg isn't installed" in page
    assert ">Publish when ready</button>" in page or re.search(r'name="published" value="1"\s+disabled', page)
    # Only one feed per book; the book links it now.
    again = client.post(f"/audiobooks/books/{book_id}/feed", follow_redirects=False)
    assert again.headers["location"] == f"/audiobooks/feeds/{feed_id}"
    assert f'href="/audiobooks/feeds/{feed_id}">Its podcast feed' in client.get(f"/audiobooks/books/{book_id}").text
    # Listed on audiobooks' Feeds page, not radio's.
    assert f'href="/audiobooks/feeds/{feed_id}"' in client.get("/audiobooks/feeds").text
    assert f"/feeds/{feed_id}\"" not in client.get("/feeds").text
    assert client.get(f"/feeds/{feed_id}", follow_redirects=False).headers["location"] == f"/audiobooks/feeds/{feed_id}"
    # As if the builder had made the file (no ffmpeg needed here).
    with Session(client.engine) as session:
        token = session.get(Feed, feed_id).token
        p = bookfeeds.plan(session.get(Book, book_id))
    assert [c.title for c in p.chapters] == ["Prologue", "Toward the Eternal Fires", "A Strange World"]
    assert p.chapters[1].start == pytest.approx(p.lengths[0]) and p.chapters[-1].end == pytest.approx(p.seconds)
    bookfeeds.made_folder().mkdir(parents=True, exist_ok=True)
    (bookfeeds.made_folder() / p.name).write_bytes(b"mp3" * 1000)
    assert client.get(f"/feeds/{token}/feed.xml").status_code == 404        # a draft
    sent = client.post(f"/feeds/{feed_id}/publish", data={"published": "1"}, follow_redirects=False)
    assert sent.headers["location"] == f"/audiobooks/feeds/{feed_id}?published=yes"
    assert "Add it on your iPhone" in client.get(sent.headers["location"]).text
    # One episode: the whole book.
    xml = client.get(f"/feeds/{token}/feed.xml").text
    assert "<title>At the Earth's Core</title>" in xml and xml.count("<item>") == 1
    assert f'<guid isPermaLink="false">airwave-book-{book_id}</guid>' in xml
    url = re.search(r'enclosure url="http://testserver(/feeds/[^"]+)" length="3000" type="audio/mpeg"', xml)[1]
    assert client.get(url).content == b"mp3" * 1000
    assert "0:00 Prologue" in xml
    assert client.head(url).status_code == 200 and client.head(f"/feeds/{token}/feed.xml").status_code == 200
    # The chapters list (Podcasting 2.0) beside it.
    assert f'<podcast:chapters url="http://testserver{url[:-4]}.json" type="application/json+chapters"' in xml
    assert client.get(url[:-4] + ".json").json()["version"] == "1.2.0"
    assert client.get(url.replace(f"book-{book_id}-", f"book-{book_id + 1}-")).status_code == 404
    # Editing a chapter title changes the file wanted; the old one is sent meanwhile.
    with Session(client.engine) as session:
        book = session.get(Book, book_id)
        book.chapters[0].title = "Introduction"
        session.commit()
        p2 = bookfeeds.plan(book)
        assert p2.fingerprint != p.fingerprint and not bookfeeds.up_to_date(book)
        assert bookfeeds.ready_file(book).name == p.name
    # Deleting the feed leaves the book; its file is tidied away.
    sent = client.post(f"/feeds/{feed_id}/delete", data={"confirm": "yes"}, follow_redirects=False)
    assert sent.headers["location"] == "/audiobooks/feeds?deleted=1"
    assert "No audiobook feeds yet" in client.get("/audiobooks/feeds").text
    assert len(books(client)) == 1
    with Session(client.engine) as session:
        bookfeeds.tidy(session)
    assert not list(bookfeeds.made_folder().iterdir())


@pytest.mark.skipif(not __import__("app.convert").convert.available(), reason="ffmpeg isn't installed here")
def test_making_a_books_file(client):
    import subprocess
    from app import bookfeeds, convert
    book_id, _ = a_book_with_a_feed(client)
    with Session(client.engine) as session:
        p = bookfeeds.plan(session.get(Book, book_id))
    made = bookfeeds.make_file(p)
    assert made.name == p.name
    found = json.loads(subprocess.run([convert.ffprobe_path(), "-v", "error", "-print_format", "json",
                                       "-show_chapters", "-show_format", str(made)],
                                      capture_output=True, check=True).stdout)
    assert [c["tags"]["title"] for c in found["chapters"]] == ["Prologue", "Toward the Eternal Fires",
                                                               "A Strange World"]
    assert found["format"]["tags"]["title"] == "At the Earth's Core"
    assert not [x for x in made.parent.iterdir() if x.name.startswith(".")]
    listed = bookfeeds.chapters_json(made)["chapters"]
    assert [c["title"] for c in listed] == ["Prologue", "Toward the Eternal Fires", "A Strange World"]
    assert listed[0]["startTime"] == 0 and listed[1]["startTime"] == pytest.approx(p.chapters[1].start, abs=0.1)


def two_in_a_series(client):
    """Two books of a series (book 2 filed first), and one on its own."""
    librivox(client.books / "Edgar Rice Burroughs" / "Pellucidar" / "2 - Pellucidar",
             chapters=("01 - The Return", "02 - Lost"))
    librivox(client.books / "Edgar Rice Burroughs" / "Pellucidar" / "1 - At the Earth's Core")
    tagged_mp3(client.books / "Jane Austen" / "Emma" / "01.mp3", title="Chapter 1")
    audiobooks.scan_soon()
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        return {b.title: b.id for b in session.scalars(select(Book))}


def made_up_files(client, feed_id):
    """As if the builder had made every book's file (no ffmpeg needed)."""
    from app import bookfeeds
    from app.db import Feed
    with Session(client.engine) as session:
        feed = session.get(Feed, feed_id)
        bookfeeds.made_folder().mkdir(parents=True, exist_ok=True)
        for e in bookfeeds.episodes(session, feed):
            (bookfeeds.made_folder() / bookfeeds.plan(e.book).name).write_bytes(b"mp3" * 10)
        return feed.token


def test_a_feed_of_a_series(client):
    ids = two_in_a_series(client)
    page = client.get("/audiobooks/series?name=Pellucidar").text
    assert 'action="/audiobooks/series/feed"' in page and "Make a podcast feed" in page
    sent = client.post("/audiobooks/series/feed", data={"name": "pellucidar"}, follow_redirects=False)
    feed_id = int(re.search(r"/audiobooks/feeds/(\d+)\?made=1", sent.headers["location"])[1])
    page = client.get(f"/audiobooks/feeds/{feed_id}").text
    assert "Every book of the" in page
    # One episode per book, in series order.
    assert re.findall(r'<a class="title" href="/audiobooks/books/\d+">([^<]+)</a>', page) == [
        "At the Earth&#39;s Core", "Pellucidar"]
    assert f'href="/audiobooks/feeds/{feed_id}">Its podcast feed' in client.get("/audiobooks/series?name=Pellucidar").text
    again = client.post("/audiobooks/series/feed", data={"name": "Pellucidar"}, follow_redirects=False)
    assert again.headers["location"] == f"/audiobooks/feeds/{feed_id}"
    token = made_up_files(client, feed_id)
    client.post(f"/feeds/{feed_id}/publish", data={"published": "1"})
    xml = client.get(f"/feeds/{token}/feed.xml").text
    assert "<title>Pellucidar</title>" in xml
    assert re.findall(r"<item>\s*<title>([^<]+)</title>", xml) == ["At the Earth's Core", "Pellucidar"]
    assert re.findall(r"<itunes:episode>(\d+)</itunes:episode>", xml) == ["1", "2"]
    for n, book_id in enumerate((ids["At the Earth's Core"], ids["Pellucidar"])):
        assert f"airwave-book-{book_id}<" in xml
    # Each book's file plays from the feed; a book outside it doesn't.
    url = re.findall(r'enclosure url="http://testserver(/feeds/[^"]+)"', xml)[1]
    assert client.get(url).status_code == 200
    from app import bookfeeds
    with Session(client.engine) as session:
        emma = bookfeeds.plan(session.get(Book, ids["Emma"]))
    (bookfeeds.made_folder() / emma.name).write_bytes(b"x")
    assert client.get(f"/feeds/{token}/book/{emma.name}").status_code == 404
    assert "Series: Pellucidar · 2 books" in client.get("/audiobooks/feeds").text


def test_a_feed_of_chosen_books(client):
    ids = two_in_a_series(client)
    page = client.get("/audiobooks/feeds/new").text
    assert page.count('name="ids"') == 3
    assert "Tick at least one book." in client.post("/audiobooks/feeds/new", data={"title": "x"}).text
    sent = client.post("/audiobooks/feeds/new", follow_redirects=False,
                       data={"title": "", "ids": [ids["Emma"], ids["Pellucidar"]]})
    feed_id = int(re.search(r"/audiobooks/feeds/(\d+)\?made=1", sent.headers["location"])[1])
    page = client.get(f"/audiobooks/feeds/{feed_id}").text
    assert "<h1>My audiobooks</h1>" in page and "Choose books…" in page
    # In library order: by author (as written), then series, then title.
    assert re.findall(r'<a class="title" href="/audiobooks/books/\d+">([^<]+)</a>', page) == ["Pellucidar", "Emma"]
    token = made_up_files(client, feed_id)
    client.post(f"/feeds/{feed_id}/publish", data={"published": "1"})
    first = client.get(f"/feeds/{token}/feed.xml").text
    assert re.findall(r"<item>\s*<title>([^<]+)</title>", first) == ["Pellucidar", "Emma"]
    # Adding a book later: it's dated then (new in podcast apps); the others keep theirs.
    dates = dict(re.findall(r"<title>([^<]+)</title>[\s\S]*?<pubDate>([^<]+)</pubDate>", first.split("<item>", 1)[1]))
    picks = client.get(f"/audiobooks/feeds/{feed_id}/books").text
    assert len(re.findall(r'name="ids" value="\d+" checked>', picks)) == 2
    sent = client.post(f"/audiobooks/feeds/{feed_id}/books", follow_redirects=False,
                       data={"title": "Bedtime", "ids": [ids["Emma"], ids["Pellucidar"], ids["At the Earth's Core"]]})
    assert sent.headers["location"] == f"/audiobooks/feeds/{feed_id}?saved=1"
    made_up_files(client, feed_id)
    xml = client.get(f"/feeds/{token}/feed.xml").text
    assert "<title>Bedtime</title>" in xml
    assert re.findall(r"<item>\s*<title>([^<]+)</title>", xml) == ["At the Earth's Core", "Pellucidar", "Emma"]
    later = dict(re.findall(r"<title>([^<]+)</title>[\s\S]*?<pubDate>([^<]+)</pubDate>", xml.split("<item>", 1)[1]))
    assert later["Pellucidar"] == dates["Pellucidar"] and later["Emma"] == dates["Emma"]
    # Taking one out.
    client.post(f"/audiobooks/feeds/{feed_id}/books", data={"title": "Bedtime", "ids": [ids["Emma"]]})
    assert re.findall(r"<item>\s*<title>([^<]+)</title>", client.get(f"/feeds/{token}/feed.xml").text) == ["Emma"]
    # Deleting the feed leaves the books.
    client.post(f"/feeds/{feed_id}/delete", data={"confirm": "yes"})
    assert len(books(client)) == 3


# ------------------------------------------------------- the year, deleting

def test_the_year_first_published(client):
    number, _ = a_book(client)
    form = client.get(f"/audiobooks/books/{number}/edit").text
    assert 'name="year"' in form and "Year first published" in form
    data = {"title": "At the Earth's Core", "author": "Edgar Rice Burroughs"}
    for wrong in ("1914a", "19145", "2999"):
        sent = client.post(f"/audiobooks/books/{number}/edit", data={**data, "year": wrong})
        assert sent.status_code == 400 and "A year, like 1912." in sent.text
    client.post(f"/audiobooks/books/{number}/edit", data={**data, "year": " 1914 "})
    with Session(client.engine) as session:
        assert session.get(Book, number).year == 1914
    assert "First published 1914 ·" in client.get(f"/audiobooks/books/{number}").text
    assert 'value="1914"' in client.get(f"/audiobooks/books/{number}/edit").text
    client.post(f"/audiobooks/books/{number}/edit", data=data)          # emptied
    with Session(client.engine) as session:
        assert session.get(Book, number).year is None
    from app import bookfeeds
    with Session(client.engine) as session:
        book = session.get(Book, number)
        book.year = 1914
        assert "First published 1914" in bookfeeds.episode_lines(book)


def test_filing_a_book_with_its_year(client):
    librivox(client.inbox)
    client.get("/audiobooks/inbox")
    assert 'name="year"' in client.get("/audiobooks/inbox").text
    file_book(client, year="1914")
    with Session(client.engine) as session:
        assert session.scalar(select(Book)).year == 1914


def test_deleting_a_book(client):
    ids = two_in_a_series(client)
    folder = client.books / "Edgar Rice Burroughs" / "Pellucidar" / "1 - At the Earth's Core"
    cover(folder / "cover.jpg")
    (folder / "extra").mkdir()
    (folder / "extra" / "notes.txt").write_text("keep")
    core = ids["At the Earth's Core"]
    feed = client.post(f"/audiobooks/books/{core}/feed", follow_redirects=False)
    feed_id = int(re.search(r"/audiobooks/feeds/(\d+)", feed.headers["location"])[1])
    client.post("/audiobooks/series/feed", data={"name": "Pellucidar"})
    assert f'href="/audiobooks/books/{core}/delete"' in client.get(f"/audiobooks/books/{core}").text
    page = client.get(f"/audiobooks/books/{core}/delete").text
    assert "This deletes 4 files" in page and "<code>cover.jpg</code>" in page
    assert "earthscore_00_burroughs_64kb.mp3" in page and "<code>extra</code>" in page
    assert "is deleted too" in page and "It leaves the feed" in page
    # Only with the confirmation.
    assert client.post(f"/audiobooks/books/{core}/delete").status_code == 400
    assert (folder / "cover.jpg").is_file()
    sent = client.post(f"/audiobooks/books/{core}/delete", data={"confirm": "yes"}, follow_redirects=False)
    assert sent.headers["location"] == "/audiobooks/books?deleted=At%20the%20Earth%27s%20Core"
    assert "Deleted “At the Earth&#39;s Core”." in client.get(sent.headers["location"]).text
    assert sorted(p.name for p in folder.iterdir()) == ["extra"]       # a folder inside is left
    assert (client.books / "Edgar Rice Burroughs" / "Pellucidar" / "2 - Pellucidar").is_dir()
    with Session(client.engine) as session:
        from app.db import Feed
        assert session.get(Book, core) is None and session.get(Feed, feed_id) is None
        assert session.scalar(select(Feed).where(Feed.kind == "book_series")) is not None
    assert client.get(f"/audiobooks/books/{core}").status_code == 404
    # A book alone in its author's folder: the emptied folders go too.
    emma = ids["Emma"]
    client.post(f"/audiobooks/books/{emma}/delete", data={"confirm": "yes"})
    assert not (client.books / "Jane Austen").exists()
    assert client.books.is_dir()


def test_deleting_a_book_already_gone(client):
    number, _ = a_book(client)
    import shutil
    shutil.rmtree(client.books / "Edgar Rice Burroughs")
    page = client.get(f"/audiobooks/books/{number}/delete").text
    assert "already empty or gone" in page
    client.post(f"/audiobooks/books/{number}/delete", data={"confirm": "yes"})
    with Session(client.engine) as session:
        assert session.get(Book, number) is None
    assert client.books.is_dir()


def test_deleting_is_for_a_computer(client):
    number, _ = a_book(client)
    assert "Delete the book" not in client.get(f"/audiobooks/books/{number}", headers=PHONE).text
    assert "Use a computer" in client.get(f"/audiobooks/books/{number}/delete", headers=PHONE).text


def test_filing_a_book_with_genres(client):
    # A book already in the series, with genres.
    librivox(client.books / "Edgar Rice Burroughs" / "Pellucidar" / "2 - Pellucidar", chapters=("01 - One",))
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        audiobooks.set_book_genres(session, session.scalar(select(Book)), ["Science Fiction", "Adventure"])
        session.commit()
    for n, title in enumerate(("Prologue", "Toward the Eternal Fires")):
        tagged_mp3(client.inbox / f"core_{n}.mp3", title=title, artist="Edgar Rice Burroughs",
                   album="At the Earth's Core", genre="Speech; Lost Worlds")
    page = client.get("/audiobooks/inbox").text
    # The genres in use, and one named in the tags (not "Speech"), offered unticked.
    assert 'name="genre" value="Adventure">' in page and 'name="genre" value="Science Fiction">' in page
    assert "Lost Worlds <span class=\"muted small\">(in the files' tags)</span>" in page
    assert 'value="Speech"' not in page
    # The series' genres, for ticking when the series is typed.
    assert "data-series-genres='{\"pellucidar\": [\"Adventure\", \"Science Fiction\"]}'" in page
    sent = file_book(client, series="Pellucidar", series_number="1",
                     genre=["Science Fiction", "Lost Worlds"], new_genres="hollow earth")
    assert sent.status_code == 303
    with Session(client.engine) as session:
        book = session.scalar(select(Book).where(Book.title == "At the Earth's Core"))
        assert book.genres == ["hollow earth", "Lost Worlds", "Science Fiction"]
        number = book.id
    # Deleting the book takes its genres too.
    client.post(f"/audiobooks/books/{number}/delete", data={"confirm": "yes"})
    assert "Lost Worlds" not in client.get("/audiobooks/books").text


# ------------------------------------------------------------ Advanced pages

def test_each_kind_has_its_own_advanced_page(client):
    from app import kinds
    client.get("/audiobooks")
    settings = client.get("/settings").text
    assert 'href="/audiobooks/advanced">Advanced Tools for Audiobooks</a>' in settings
    page = client.get("/audiobooks/advanced").text
    assert "<h2>Podcast feed files</h2>" in page and "Write details into every file" not in page
    assert "No audiobook feed has a book in it yet" in page
    assert 'data-paths="/settings /advanced /audiobooks/advanced /podcasts/advanced" aria-label="Settings"' in page
    assert 'aria-current="page"' in page.split("settings-cog")[1].split("</a>")[0]
    # Radio's Advanced page is radio's: it shows radio's menu, wherever you came from.
    radio = client.get("/advanced").text
    assert re.search(r'aria-label="Kind of media: Radio"', radio)
    assert client.cookies.get(kinds.KIND_COOKIE) == "radio"
    assert 'href="/advanced">Advanced Tools for Radio</a>' in client.get("/settings").text
    client.get("/podcasts")
    assert 'href="/podcasts/advanced">Advanced Tools for Podcasts</a>' in client.get("/settings").text
    assert "Nothing here yet" in client.get("/podcasts/advanced").text
    assert "Use a computer" in client.get("/audiobooks/advanced", headers=PHONE).text


def test_publish_when_ready(client, monkeypatch):
    from app import bookfeeds, convert
    from app.db import Feed
    monkeypatch.setattr(convert, "available", lambda: True)
    book_id, feed_page = a_book_with_a_feed(client)
    feed_id = int(re.search(r"(\d+)", feed_page)[1])
    page = client.get(feed_page).text
    assert "press\n  <strong>Publish when ready</strong>" in page
    assert 'value="ready">Publish when ready</button>' in page and 'value="1"' not in page
    sent = client.post(f"/feeds/{feed_id}/publish", data={"published": "ready"}, follow_redirects=False)
    assert sent.headers["location"] == f"/audiobooks/feeds/{feed_id}?published=ready"
    page = client.get(sent.headers["location"]).text
    assert "It'll publish itself as soon as the" in page and "Publishes itself when ready" in page
    assert "Draft" in page
    # Cancel: an ordinary draft again.
    sent = client.post(f"/feeds/{feed_id}/publish", data={"published": "0"}, follow_redirects=False)
    assert sent.headers["location"] == f"/audiobooks/feeds/{feed_id}"
    assert "Publishes itself" not in client.get(sent.headers["location"]).text
    # Once the builder has made the file, it publishes the feed.
    client.post(f"/feeds/{feed_id}/publish", data={"published": "ready"})

    def make(p, progress=None):
        bookfeeds.made_folder().mkdir(parents=True, exist_ok=True)
        (bookfeeds.made_folder() / p.name).write_bytes(b"mp3")
    monkeypatch.setattr(bookfeeds, "make_file", make)
    while bookfeeds.build_waiting(client.engine):
        pass
    with Session(client.engine) as session:
        feed = session.get(Feed, feed_id)
        assert feed.published and feed.published_at and not feed.publish_when_ready
    page = client.get(feed_page.split("?")[0]).text
    assert "Published" in page and "Publish when ready" not in page


def test_waiting_for_another_books_file(client):
    from app import bookfeeds
    ids = two_in_a_series(client)
    sent = client.post(f"/audiobooks/books/{ids['Emma']}/feed", follow_redirects=False)
    feed_id = int(re.search(r"/audiobooks/feeds/(\d+)", sent.headers["location"])[1])
    bookfeeds.STATUS[ids["Pellucidar"]] = bookfeeds.Status("whatever", progress=0.45)
    try:
        box = client.get(f"/audiobooks/feeds/{feed_id}/making").text
        assert "Waiting: the file of “Pellucidar” is being made first (45%)." in box
    finally:
        bookfeeds.STATUS.clear()


def test_publish_when_ready_with_the_file_already_made(client):
    from app.db import Feed
    ids = two_in_a_series(client)
    sent = client.post("/audiobooks/series/feed", data={"name": "Pellucidar"}, follow_redirects=False)
    feed_id = int(re.search(r"/audiobooks/feeds/(\d+)", sent.headers["location"])[1])
    made_up_files(client, feed_id)
    page = client.get(f"/audiobooks/feeds/{feed_id}").text
    assert ">Publish</button>" in page and "Publish when ready" not in page
    # (A page left open from before: published straight away.)
    sent = client.post(f"/feeds/{feed_id}/publish", data={"published": "ready"}, follow_redirects=False)
    assert sent.headers["location"] == f"/audiobooks/feeds/{feed_id}?published=yes"
    with Session(client.engine) as session:
        assert session.get(Feed, feed_id).published
    assert ids


def test_making_the_feed_files_again(client, monkeypatch):
    from app import bookfeeds
    ids = two_in_a_series(client)
    sent = client.post("/audiobooks/series/feed", data={"name": "Pellucidar"}, follow_redirects=False)
    feed_id = int(re.search(r"/audiobooks/feeds/(\d+)", sent.headers["location"])[1])
    made_up_files(client, feed_id)
    (bookfeeds.made_folder() / ".making-abc.mp3").write_bytes(b"half")     # not counted
    page = client.get("/audiobooks/advanced").text
    assert "<strong>2 files, 60 bytes</strong>" in page and "for 2 books in your feeds" in page
    assert "hx-get" not in page.split('class="feed-files"')[1].split(">")[0]   # nothing to wait for
    sent = client.post("/audiobooks/advanced/remake", follow_redirects=False)
    assert sent.headers["location"] == "/audiobooks/advanced?remade=2"
    assert bookfeeds.REMAKE == {ids["At the Earth's Core"], ids["Pellucidar"]}
    page = client.get(sent.headers["location"]).text
    assert "2 books are being made again, one at a time." in page
    box = client.get("/audiobooks/advanced/feed-files").text
    assert 'hx-get="/audiobooks/advanced/feed-files"' in box and "2  to make" in box
    # The builder makes them again, although their files are there.
    made = []
    monkeypatch.setattr(bookfeeds, "make_file", lambda p, progress=None: made.append(p.book_id))
    while bookfeeds.build_waiting(client.engine):
        pass
    assert sorted(made) == sorted(ids[t] for t in ("At the Earth's Core", "Pellucidar"))
    assert bookfeeds.REMAKE == set()
    assert "hx-get" not in client.get("/audiobooks/advanced/feed-files").text
