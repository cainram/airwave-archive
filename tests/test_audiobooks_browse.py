"""Tests for audiobooks 2c: browsing by author, series and reader, editing
a book's details and chapter titles, and uploading a cover.
Run with:  pytest"""

import io
import re

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audiobooks
from app.db import Book
from test_audiobooks import PHONE, book_id, books, client, cover, tagged_mp3  # noqa: F401

DOYLE = "Arthur Conan Doyle"


def shelf(client):
    """Four books: two in a series (folders out of order), two not."""
    for folder in (f"{DOYLE}/Sherlock Holmes/2 - The Sign of Four",
                   f"{DOYLE}/Sherlock Holmes/1 - A Study in Scarlet",
                   f"{DOYLE}/The Lost World", "Jane Austen/Emma"):
        for n in (1, 2):
            tagged_mp3(client.books / folder / f"{n:02d}.mp3", title=f"{n:02d} - Chapter {n}")
    audiobooks.scan_soon()
    client.get("/audiobooks/books")        # (scans them)


def tiles(page):
    return re.findall(r'<span class="tile-name">([^<]+)</span>', page)


def picture(data_colour="blue"):
    data = io.BytesIO()
    Image.new("RGB", (40, 40), data_colour).save(data, "JPEG")
    return data.getvalue()


def test_authors_and_their_books(client):
    shelf(client)
    page = client.get("/audiobooks/authors").text
    assert tiles(page) == [DOYLE, "Jane Austen"]
    assert "3 books" in page and 'href="/audiobooks/authors?name=Arthur%20Conan%20Doyle"' in page
    one = client.get("/audiobooks/authors", params={"name": DOYLE}).text
    # Their series first (in order, numbered), then their other books.
    assert one.index("Sherlock Holmes") < one.index("Other books")
    assert tiles(one) == ["A Study in Scarlet", "The Sign of Four", "The Lost World"]
    assert "Book 1 · Arthur Conan Doyle" in one
    # Any capitals find them; an unknown name doesn't.
    assert client.get("/audiobooks/authors", params={"name": "jane austen"}).status_code == 200
    assert client.get("/audiobooks/authors", params={"name": "Nobody"}).status_code == 404
    # An author with no series has no "Other books" heading.
    assert "Other books" not in client.get("/audiobooks/authors", params={"name": "Jane Austen"}).text


def test_series(client):
    page = client.get("/audiobooks/series").text
    assert "No series yet." in page
    shelf(client)
    page = client.get("/audiobooks/series").text
    assert tiles(page) == ["Sherlock Holmes"] and "2 books" in page
    one = client.get("/audiobooks/series", params={"name": "Sherlock Holmes"}).text
    assert tiles(one) == ["A Study in Scarlet", "The Sign of Four"]
    assert 'By <a href="/audiobooks/authors?name=Arthur%20Conan%20Doyle">' in one
    assert '← All series' in one


def test_the_menu(client):
    page = client.get("/audiobooks/series").text
    nav = page.split('id="menu"')[1].split("</nav>")[0]
    assert re.findall(r'data-paths="[^"]*"[^>]*>([A-Za-z]+)', nav) == [
        "Home", "Books", "Authors", "Series", "Feeds", "Inbox"]
    assert 'data-paths="/audiobooks/series" aria-current="page">Series' in nav
    # A reader's page is under Authors.
    shelf(client)
    client.post(f"/audiobooks/books/{book_id(client, 'Jane Austen/Emma')}/edit",
                data={"title": "Emma", "author": "Jane Austen", "narrator": "Moira Fogarty"})
    reader = client.get("/audiobooks/readers", params={"name": "Moira Fogarty"}).text
    assert 'aria-current="page">Authors' in reader


def test_editing_a_books_details(client):
    shelf(client)
    folder = "Jane Austen/Emma"
    number = book_id(client, folder)
    form = client.get(f"/audiobooks/books/{number}/edit").text
    assert 'value="Emma"' in form and "Jane Austen/Emma" in form
    sent = client.post(f"/audiobooks/books/{number}/edit", follow_redirects=False, data={
        "title": "Emma", "author": "Jane Austen", "narrator": "Moira Fogarty",
        "series": "Austen Novels", "series_number": "4", "description": "Matchmaking."})
    assert sent.status_code == 303 and sent.headers["location"] == f"/audiobooks/books/{number}?saved=1"
    assert books(client)[folder][:5] == ("Emma", "Jane Austen", "Austen Novels", "4", "Moira Fogarty")
    page = client.get(f"/audiobooks/books/{number}?saved=1").text
    assert "Saved." in page and "Matchmaking." in page
    assert 'Read by <a href="/audiobooks/readers?name=Moira%20Fogarty">' in page
    assert 'href="/audiobooks/series?name=Austen%20Novels"' in page
    assert tiles(client.get("/audiobooks/readers", params={"name": "moira fogarty"}).text) == ["Emma"]
    assert tiles(client.get("/audiobooks/readers").text) == ["Moira Fogarty"]
    # Nothing moved, and a full rescan keeps what was typed.
    assert (client.books / folder / "01.mp3").is_file()
    client.post("/audiobooks/rescan")
    assert books(client)[folder][:5] == ("Emma", "Jane Austen", "Austen Novels", "4", "Moira Fogarty")
    # Taking the series away takes its number too.
    client.post(f"/audiobooks/books/{number}/edit", data={"title": "Emma", "author": ""})
    assert books(client)[folder][:5] == ("Emma", "Unknown author", None, None, None)


def test_mistakes_in_the_details(client):
    shelf(client)
    number = book_id(client, "Jane Austen/Emma")
    sent = client.post(f"/audiobooks/books/{number}/edit",
                       data={"title": " ", "author": "Someone Else", "series_number": "two"})
    assert sent.status_code == 400
    assert "Give the book a title." in sent.text and "A number, like 2 or 2.5." in sent.text
    assert 'value="Someone Else"' in sent.text            # what was typed stays
    assert books(client)["Jane Austen/Emma"][:2] == ("Emma", "Jane Austen")
    assert client.get("/audiobooks/books/999/edit").status_code == 404


def edit(client, number, chapters=(), **values):
    """Send the edit form: chapters as (chapter id, number, title)."""
    data = {"title": "Emma", "author": "Jane Austen", "chapters": [c[0] for c in chapters]}
    for i, n, title in chapters:
        data[f"number-{i}"], data[f"title-{i}"] = n, title
    data.update(values)
    return client.post(f"/audiobooks/books/{number}/edit", data=data, follow_redirects=False)


def test_chapter_titles_and_order(client):
    shelf(client)
    folder = "Jane Austen/Emma"
    number = book_id(client, folder)
    with Session(client.engine) as session:
        first, second = [c.id for c in session.get(Book, number).chapters]
    form = client.get(f"/audiobooks/books/{number}/edit").text
    assert f'name="number-{first}" type="text" inputmode="decimal" value="1"' in form
    assert edit(client, number, [(first, "1", "  Volume   One "), (second, "2", "Volume Two")]).status_code == 303
    assert books(client)[folder][5] == ["Volume One", "Volume Two"]
    client.post("/audiobooks/rescan")
    assert books(client)[folder][5] == ["Volume One", "Volume Two"]
    page = client.get(f"/audiobooks/books/{number}").text
    assert "Volume One" in page and '&#34;Volume One&#34;' in page     # the player's chapter names too
    # Empty: back to the title in the file. A number moves a chapter.
    edit(client, number, [(first, "3", "Volume One"), (second, "2", "")])
    assert books(client)[folder][5] == ["Chapter 2", "Volume One"]
    client.post("/audiobooks/rescan")
    assert books(client)[folder][5] == ["Chapter 2", "Volume One"]
    sent = edit(client, number, [(first, "x", "Volume One"), (second, "2", "")])
    assert sent.status_code == 400 and "A number." in sent.text


def test_uploading_a_cover(client, tmp_path):
    shelf(client)
    cover(client.books / "Jane Austen/Emma/cover.jpg", "red")
    client.post("/audiobooks/rescan")
    number = book_id(client, "Jane Austen/Emma")
    with Session(client.engine) as session:
        own = session.get(Book, number).art_hash
    assert own
    page = client.get(f"/audiobooks/books/{number}/cover").text
    assert "from the book's folder or its audio files" in page and "Remove my cover" not in page
    sent = client.post(f"/audiobooks/books/{number}/cover", follow_redirects=False,
                       files={"picture": ("emma.jpg", picture(), "image/jpeg")})
    assert sent.status_code == 303
    with Session(client.engine) as session:
        book = session.get(Book, number)
        uploaded = book.cover_hash
        assert uploaded and uploaded != own and book.art_hash == own
    assert f"/art/{uploaded}.jpg" in client.get(f"/audiobooks/books/{number}").text
    assert f"/art/{uploaded}.jpg" in client.get("/audiobooks/books").text
    assert client.get(f"/art/{uploaded}.jpg").status_code == 200
    assert not list((client.books / "Jane Austen/Emma").glob("*.png"))
    assert "Remove my cover" in client.get(f"/audiobooks/books/{number}/cover").text
    # A rescan keeps it; removing it goes back to the book's own.
    client.post("/audiobooks/rescan")
    with Session(client.engine) as session:
        assert session.get(Book, number).cover_hash == uploaded
    client.post(f"/audiobooks/books/{number}/cover/remove")
    with Session(client.engine) as session:
        assert session.get(Book, number).cover == own
    bad = client.post(f"/audiobooks/books/{number}/cover",
                      files={"picture": ("notes.txt", b"not a picture", "text/plain")})
    assert bad.status_code == 400 and "a picture the app can read" in bad.text


def test_on_a_phone(client):
    shelf(client)
    number = book_id(client, "Jane Austen/Emma")
    page = client.get(f"/audiobooks/books/{number}", headers=PHONE).text
    assert "Edit details…" not in page
    assert "Use a computer" in client.get(f"/audiobooks/books/{number}/edit", headers=PHONE).text
    assert "Use a computer" in client.get(f"/audiobooks/books/{number}/cover", headers=PHONE).text
    # Authors and series pages work on the phone (from a book's links),
    # though they aren't in its menu.
    authors = client.get("/audiobooks/authors", params={"name": "Jane Austen"}, headers=PHONE).text
    assert tiles(authors) == ["Emma"] and ">Authors</a>" not in authors.split('id="menu"')[1].split("</nav>")[0]


def test_an_authors_picture(client):
    shelf(client)
    cover(client.books / "Jane Austen/Emma/cover.jpg", "red")
    client.post("/audiobooks/rescan")
    with Session(client.engine) as session:
        emma = session.scalar(select(Book).where(Book.folder == "Jane Austen/Emma")).art_hash
    # Until one is uploaded: a book's cover on the tile, none on their page.
    assert f"/art/{emma}.jpg" in client.get("/audiobooks/authors").text
    page = client.get("/audiobooks/authors", params={"name": "Jane Austen"}).text
    assert 'class="summary with-art"' not in page
    assert "Add a picture…" in page
    form = client.get("/audiobooks/authors/picture", params={"name": "jane austen"}).text
    assert "shows the cover of one of their books" in form
    sent = client.post("/audiobooks/authors/picture", params={"name": "jane austen"}, follow_redirects=False,
                       files={"picture": ("austen.jpg", picture("green"), "image/jpeg")})
    assert sent.status_code == 303 and sent.headers["location"] == "/audiobooks/authors?name=Jane%20Austen"
    with Session(client.engine) as session:
        from app.db import AuthorPicture
        mine = session.get(AuthorPicture, "jane austen").art_hash
    assert mine != emma
    assert f"/art/{mine}.jpg" in client.get("/audiobooks/authors").text
    page = client.get("/audiobooks/authors", params={"name": "Jane Austen"}).text
    assert 'class="summary with-art"' in page and f"/art/{mine}.jpg" in page and "Change picture…" in page
    assert "Remove my picture" in client.get("/audiobooks/authors/picture", params={"name": "Jane Austen"}).text
    # Books keep their own covers.
    assert f"/art/{emma}.jpg" in client.get("/audiobooks/books").text
    # Removing it.
    client.post("/audiobooks/authors/picture/remove", params={"name": "Jane Austen"})
    assert f"/art/{mine}.jpg" not in client.get("/audiobooks/authors").text
    # Mistakes, an unknown author, and the phone.
    bad = client.post("/audiobooks/authors/picture", params={"name": "Jane Austen"},
                      files={"picture": ("notes.txt", b"not a picture", "text/plain")})
    assert bad.status_code == 400 and "a picture the app can read" in bad.text
    assert client.get("/audiobooks/authors/picture", params={"name": "Nobody"}).status_code == 404
    assert "Use a computer" in client.get("/audiobooks/authors/picture", params={"name": "Jane Austen"},
                                          headers=PHONE).text
    assert "Add a picture…" not in client.get("/audiobooks/authors", params={"name": "Jane Austen"},
                                              headers=PHONE).text


def test_an_authors_biography(client):
    shelf(client)
    page = client.get("/audiobooks/authors", params={"name": "Jane Austen"}).text
    assert 'href="/audiobooks/authors/about?name=Jane%20Austen">Add a biography</a>' in page
    assert "Add a biography…" in page
    form = client.get("/audiobooks/authors/about", params={"name": "jane austen"}).text
    assert "<h1>About Jane Austen</h1>" in form and "search=Jane+Austen" in form
    # A wrong source: nothing saved, what was typed stays.
    bad = client.post("/audiobooks/authors/about", params={"name": "Jane Austen"},
                      data={"about": "An English novelist.", "source": "not an address"})
    assert bad.status_code == 400 and "An English novelist." in bad.text
    sent = client.post("/audiobooks/authors/about", params={"name": "jane austen"}, follow_redirects=False,
                       data={"about": "Jane Austen was an English novelist.[1]\r\n\r\nShe wrote six novels.[2]",
                             "source": "https://en.wikipedia.org/wiki/Jane_Austen"})
    assert sent.status_code == 303 and sent.headers["location"] == "/audiobooks/authors?name=Jane%20Austen"
    page = client.get("/audiobooks/authors", params={"name": "Jane Austen"}).text
    assert '<div class="about-wrap three-lines" data-about>' in page
    assert "Jane Austen was an English novelist.\n\nShe wrote six novels.</p>" in page
    assert ">Wikipedia</a>" in page and "Edit biography…" in page and "Add a biography</a>" not in page
    # Any capitals find it; the phone gets a button that opens it.
    phone = client.get("/audiobooks/authors", params={"name": "JANE AUSTEN"}, headers=PHONE).text
    assert '<summary class="button">About this author</summary>' in phone and "Edit biography" not in phone
    # Another author has none; emptying it takes it off.
    assert "She wrote six novels" not in client.get("/audiobooks/authors", params={"name": DOYLE}).text
    client.post("/audiobooks/authors/about", params={"name": "Jane Austen"}, data={"about": "  ", "source": ""})
    assert "Add a biography</a>" in client.get("/audiobooks/authors", params={"name": "Jane Austen"}).text
    assert client.get("/audiobooks/authors/about", params={"name": "Nobody"}).status_code == 404
    assert "Use a computer" in client.get("/audiobooks/authors/about", params={"name": "Jane Austen"},
                                          headers=PHONE).text


def test_a_series_description(client):
    shelf(client)
    page = client.get("/audiobooks/series", params={"name": "Sherlock Holmes"}).text
    assert 'href="/audiobooks/series/about?name=Sherlock%20Holmes">Add a description</a>' in page
    assert "Add a description…" in page
    form = client.get("/audiobooks/series/about", params={"name": "sherlock holmes"}).text
    assert "<h1>About Sherlock Holmes</h1>" in form and "About this series" in form
    assert 'href="/audiobooks/series?name=Sherlock%20Holmes">Cancel' in form
    sent = client.post("/audiobooks/series/about", params={"name": "sherlock holmes"}, follow_redirects=False,
                       data={"about": "A consulting detective in London.[3]", "source": ""})
    assert sent.status_code == 303 and sent.headers["location"] == "/audiobooks/series?name=Sherlock%20Holmes"
    page = client.get("/audiobooks/series", params={"name": "Sherlock Holmes"}).text
    assert '<div class="about-wrap three-lines" data-about>' in page
    assert "A consulting detective in London.</p>" in page and "Edit description…" in page
    phone = client.get("/audiobooks/series", params={"name": "Sherlock Holmes"}, headers=PHONE).text
    assert '<summary class="button">About this series</summary>' in phone
    # Kept apart from the author's biography, and from radio series.
    assert "consulting detective" not in client.get("/audiobooks/authors", params={"name": DOYLE}).text
    assert client.get("/series/about", params={"name": "Sherlock Holmes"}).status_code == 404
    # The series' podcast feed starts with it.
    from app import bookfeeds
    from app.db import Feed
    client.post("/audiobooks/series/feed", data={"name": "Sherlock Holmes"})
    with Session(client.engine) as session:
        feed = session.scalar(select(Feed).where(Feed.kind == "book_series"))
        found = bookfeeds.episodes(session, feed)
        assert bookfeeds.feed_description(session, feed, found) == "A consulting detective in London."
    assert client.get("/audiobooks/series/about", params={"name": "Nobody"}).status_code == 404


def genres_of(client, folder):
    with Session(client.engine) as session:
        return session.scalar(select(Book).where(Book.folder == folder)).genres


def test_genres_for_books(client):
    shelf(client)
    study = f"{DOYLE}/Sherlock Holmes/1 - A Study in Scarlet"
    number = book_id(client, study)
    form = client.get(f"/audiobooks/books/{number}/edit").text
    assert "<legend>Genres" in form and 'name="new_genres"' in form and 'name="genre"' not in form
    sent = client.post(f"/audiobooks/books/{number}/edit", follow_redirects=False, data={
        "title": "A Study in Scarlet", "author": DOYLE, "series": "Sherlock Holmes", "series_number": "1",
        "new_genres": "Mystery,  detective fiction , mystery"})
    assert sent.status_code == 303
    assert genres_of(client, study) == ["detective fiction", "Mystery"]
    page = client.get(f"/audiobooks/books/{number}").text
    assert '<a class="genre" href="/audiobooks/genres?name=Mystery">Mystery</a>' in page
    # A genre in use is offered as a tick box, and typing it again takes its spelling.
    emma = book_id(client, "Jane Austen/Emma")
    form = client.get(f"/audiobooks/books/{emma}/edit").text
    assert 'name="genre" value="Mystery">' in form and 'value="detective fiction">' in form
    client.post(f"/audiobooks/books/{emma}/edit", data={
        "title": "Emma", "author": "Jane Austen", "genre": ["Mystery"], "new_genres": "ROMANCE, DETECTIVE FICTION"})
    assert genres_of(client, "Jane Austen/Emma") == ["detective fiction", "Mystery", "ROMANCE"]
    # The Books page lists them with how many books have each; a genre's page has its books.
    books_page = client.get("/audiobooks/books").text
    assert 'href="/audiobooks/genres?name=Mystery">Mystery<span class="genre-count" aria-label="2 books">2</span>' in books_page
    assert tiles(client.get("/audiobooks/genres", params={"name": "Mystery"}).text) == ["Emma", "A Study in Scarlet"]
    moved = client.get("/audiobooks/genres", params={"name": "mystery"}, follow_redirects=False)
    assert moved.headers["location"] == "/audiobooks/genres?name=Mystery"
    assert client.get("/audiobooks/genres", params={"name": "Western"}).status_code == 404
    assert 'data-paths="/audiobooks/books /audiobooks/genres" aria-current="page"' in client.get(
        "/audiobooks/genres", params={"name": "Mystery"}).text
    # A series shows its books' genres.
    series = client.get("/audiobooks/series", params={"name": "Sherlock Holmes"}).text
    assert '<p class="genres" aria-label="Genres"><a class="genre" href="/audiobooks/genres?name=detective%20fiction">' in series
    # Unticking takes one off; a genre no book has drops off the list.
    client.post(f"/audiobooks/books/{emma}/edit", data={"title": "Emma", "author": "Jane Austen", "genre": ["Mystery"]})
    assert genres_of(client, "Jane Austen/Emma") == ["Mystery"]
    assert "ROMANCE" not in client.get("/audiobooks/books").text
    # Phones get a drop-down; radio's genres are a list of their own.
    assert '<summary class="button">Genres <span class="muted small">(2)' in client.get("/audiobooks/books", headers=PHONE).text
    assert "Mystery" not in client.get("/series").text


def test_recently_added_in_a_genre(client):
    shelf(client)
    from datetime import timedelta
    with Session(client.engine) as session:
        books = {b.title: b for b in session.scalars(select(Book))}
        first = min(b.created_at for b in books.values())
        # Added in this order, oldest first.
        for n, title in enumerate(("A Study in Scarlet", "The Sign of Four", "The Lost World", "Emma")):
            books[title].created_at = first + timedelta(minutes=n)
        given = {"A Study in Scarlet": ["Mystery"], "The Sign of Four": ["Mystery"],
                 "The Lost World": ["Adventure", "Science Fiction"], "Emma": ["Romance"]}
        for title, genres in given.items():
            audiobooks.set_book_genres(session, books[title], genres)
        session.commit()
    home = client.get("/audiobooks").text
    headings = re.findall(r'<h2 id="genre-books-heading-\d">.*?>Recently added in ([^<]+?) <', home)
    assert headings == ["Romance", "Adventure", "Science Fiction"]      # newest books' genres, three of them
    assert 'href="/audiobooks/genres?name=Romance">Recently added in Romance' in home
    adventure = home.split("Recently added in Adventure")[1].split("</section>")[0]
    assert tiles(adventure) == ["The Lost World"]
    with Session(client.engine) as session:
        audiobooks.set_book_genres(session, session.scalar(select(Book).where(Book.title == "Emma")), [])
        session.commit()
    home = client.get("/audiobooks").text
    assert re.findall(r'>Recently added in ([^<]+?) <', home) == ["Adventure", "Science Fiction", "Mystery"]
    mystery = home.split("Recently added in Mystery")[1].split("</section>")[0]
    assert tiles(mystery) == ["The Sign of Four", "A Study in Scarlet"]       # newest first


def test_searching_audiobooks(client):
    shelf(client)
    with Session(client.engine) as session:
        books = {b.title: b for b in session.scalars(select(Book))}
        books["The Lost World"].description = "Professor Challenger's expedition to a plateau in Amazonia."
        books["The Lost World"].year = 1912
        books["Emma"].narrator = "Moira Fogarty"
        audiobooks.set_book_genres(session, books["The Lost World"], ["Science Fiction"])
        books["Emma"].chapters[0].title = "Mr. Knightley's Visit"
        session.commit()

    def found(q):
        page = client.get("/audiobooks/search", params={"q": q}).text
        return {heading: tiles(part.split("</ul>")[0])
                for heading, part in re.findall(r"<h2>(\w+)[^<]*(?:<span[^>]*>[^<]*</span>)?</h2>\s*(.*?)(?=<h2>|$)", page, re.S)}

    doyle = found("doyle")
    assert doyle["Authors"] == ["Arthur Conan Doyle"] and set(doyle) == {"Authors", "Books"}
    assert set(doyle["Books"]) == {"A Study in Scarlet", "The Sign of Four", "The Lost World"}
    holmes = found("holmes")
    assert holmes["Series"] == ["Sherlock Holmes"] and set(holmes) == {"Series", "Books"}
    assert set(holmes["Books"]) == {"A Study in Scarlet", "The Sign of Four"}
    assert found("plateau AMAZONIA") == {"Books": ["The Lost World"]}       # the description, any capitals
    assert found("1912")["Books"] == ["The Lost World"]
    assert found("knightley")["Books"] == ["Emma"]                            # a chapter title
    assert found("fogarty")["Books"] == ["Emma"]                              # the reader
    page = client.get("/audiobooks/search", params={"q": "science"}).text
    assert 'href="/audiobooks/genres?name=Science%20Fiction">Science Fiction<span class="genre-count"' in page
    assert found("science")["Books"] == ["The Lost World"]
    assert "Nothing found for <strong>radio</strong>" in client.get("/audiobooks/search", params={"q": "radio"}).text
    assert "Type a few words" in client.get("/audiobooks/search").text


def test_each_kinds_search_stays_apart(client, tmp_path):
    shelf(client)
    # Radio has a recording named "emma", and its series "Suspense".
    from test_export import make_mp3
    make_mp3(tmp_path / "library" / "Suspense" / "emma.mp3")
    radio = client.get("/search", params={"q": "emma"}).text
    assert "/audiobooks/books/" not in radio
    books = client.get("/audiobooks/search", params={"q": "suspense"}).text
    assert "Nothing found" in books and "/files/" not in books
