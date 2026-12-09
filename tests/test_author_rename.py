"""Tests for renaming an audiobook author, and joining two authors.
Run with:  pytest"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audiobooks
from app.db import AuthorAbout, AuthorPicture, Book
from test_audiobooks import client  # noqa: F401 (the fixture)
from test_export import make_mp3


def add_book(client, author, title):
    make_mp3(client.books / author / title / "01.mp3", 5)


def authors_of(client):
    with Session(client.engine) as session:
        return sorted((b.title, b.author) for b in session.scalars(select(Book)))


def rename(client, old, new):
    return client.post("/audiobooks/authors/rename", params={"name": old},
                       data={"new_name": new}, follow_redirects=False)


def test_renaming_an_author(client):
    add_book(client, "A C Doyle", "The Lost World")
    add_book(client, "A C Doyle", "A Study in Scarlet")
    client.get("/audiobooks/books")
    page = client.get("/audiobooks/authors", params={"name": "A C Doyle"}).text
    assert "Rename the author…" in page
    page = client.get("/audiobooks/authors/rename", params={"name": "A C Doyle"}).text
    assert "all 2 books" in page and 'value="A C Doyle"' in page
    sent = rename(client, "A C Doyle", "  Arthur   Conan Doyle ")
    assert sent.status_code == 303 and "Arthur%20Conan%20Doyle" in sent.headers["location"]
    assert authors_of(client) == [("A Study in Scarlet", "Arthur Conan Doyle"),
                                  ("The Lost World", "Arthur Conan Doyle")]
    # Only the app's record changes: the folders stay as they were.
    assert (client.books / "A C Doyle" / "The Lost World" / "01.mp3").exists()
    client.get("/audiobooks/books")   # (a scan keeps the new name)
    assert {a for _, a in authors_of(client)} == {"Arthur Conan Doyle"}


def test_joining_two_authors(client):
    add_book(client, "Arthur Conan Doyle", "The Lost World")
    add_book(client, "Conan Doyle", "A Study in Scarlet")
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        audiobooks.set_author_picture(session, "Conan Doyle", "aaaa")
        audiobooks.set_about(session, "authors", "Conan Doyle", "Wrote about a detective.")
        audiobooks.set_about(session, "authors", "Arthur Conan Doyle", "A Scottish writer.")
        session.commit()
    page = client.get("/audiobooks/authors/rename", params={"name": "Conan Doyle"}).text
    assert '<option value="Arthur Conan Doyle">' in page and "changes the author on the book" in page
    rename(client, "conan doyle", "arthur conan DOYLE")       # (their spelling is kept)
    assert {a for _, a in authors_of(client)} == {"Arthur Conan Doyle"}
    with Session(client.engine) as session:
        # The picture comes along; the biography already there is kept.
        assert session.get(AuthorPicture, "arthur conan doyle").art_hash == "aaaa"
        assert session.get(AuthorAbout, "arthur conan doyle").text == "A Scottish writer."
        assert session.get(AuthorPicture, "conan doyle") is None
        assert session.get(AuthorAbout, "conan doyle") is None
    page = client.get("/audiobooks/authors", params={"name": "Arthur Conan Doyle"}).text
    assert "The Lost World" in page and "A Study in Scarlet" in page


def test_changing_only_the_capitals(client):
    add_book(client, "h g wells", "The Time Machine")
    client.get("/audiobooks/books")
    with Session(client.engine) as session:
        audiobooks.set_author_picture(session, "h g wells", "bbbb")
        session.commit()
    rename(client, "h g wells", "H G Wells")
    assert authors_of(client) == [("The Time Machine", "H G Wells")]
    with Session(client.engine) as session:
        assert session.get(AuthorPicture, "h g wells").art_hash == "bbbb"


def test_a_name_is_needed(client):
    add_book(client, "H G Wells", "The Time Machine")
    client.get("/audiobooks/books")
    sent = rename(client, "H G Wells", "   ")
    assert sent.status_code == 400 and "Please type the new name." in sent.text
    assert rename(client, "Nobody", "Somebody").status_code == 404
    assert authors_of(client) == [("The Time Machine", "H G Wells")]
