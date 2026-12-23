"""Tests for the three kinds of media (radio, audiobooks, podcasts): the
drop-down, the order in Settings, and opening on the kind used last.
Run with:  pytest"""

import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import kinds
from app.db import make_engine
from test_export import make_mp3

PHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148"}
HTMX = {"HX-Request": "true"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app.main as main
    make_mp3(tmp_path / "library" / "Suspense" / "a.mp3")
    monkeypatch.setattr(main, "LIBRARY_DIR", tmp_path / "library")
    (tmp_path / "audiobooks").mkdir()
    monkeypatch.setattr(main, "AUDIOBOOKS_DIR", tmp_path / "audiobooks")
    monkeypatch.setattr(main, "_engine", make_engine(tmp_path / "data" / "airwave.db"))
    client = TestClient(main.app)
    client.engine = main._engine
    return client


def switch(page):
    """The drop-down: (the kind it shows, the kinds it lists)."""
    part = page.split('id="kind-switch"')[1].split("</details>")[0]
    shown = re.search(r'aria-label="Kind of media: (\w+)"', part).group(1)
    return shown, re.findall(r'<a href="[^"]+"[^>]*>(\w+)</a>', part)


def menu(page):
    nav = page.split('id="menu"')[1].split("</nav>")[0]
    return re.findall(r'data-paths="[^"]*"[^>]*>([A-Za-z]+)', nav)


def move(client, value):
    return client.post("/settings/kinds", data={"move": value}, follow_redirects=False)


def test_a_new_install_opens_on_radio(client):
    page = client.get("/").text
    assert switch(page) == ("Radio", ["Radio", "Audiobooks", "Podcasts"])
    assert menu(page) == ["Home", "Series", "Calendar", "Feeds", "Inbox"]
    assert '<h1 class="visually-hidden">Home</h1>' in page        # radio's home page
    # The drop-down sits just left of the dark-mode switch.
    assert page.index('id="kind-switch"') < page.index("theme-switch") < page.index("search-box")


def test_each_kind_has_its_own_home_and_menu(client):
    books = client.get("/audiobooks").text
    assert "No audiobooks yet." in books
    assert switch(books)[0] == "Audiobooks"
    assert menu(books) == ["Home", "Books", "Authors", "Series", "Feeds", "Inbox"]
    assert 'href="/audiobooks" data-paths="/ /audiobooks=" aria-current="page">Home' in books
    # Each kind searches only itself.
    assert '<form id="search-box" class="search-box" action="/audiobooks/search"' in books
    assert not re.search(r'id="search-box"[^>]* hidden', books)
    shows = client.get("/podcasts").text
    assert "No podcasts yet." in shows and switch(shows)[0] == "Podcasts"
    assert '<form id="search-box" class="search-box" action="/podcasts/search"' in shows
    assert not re.search(r'id="search-box"[^>]* hidden', shows)
    radio = client.get("/radio").text
    assert switch(radio)[0] == "Radio" and menu(radio)[1] == "Series"
    assert '<form id="search-box" class="search-box" action="/search"' in radio
    assert not re.search(r'id="search-box"[^>]* hidden', radio)


def test_the_app_opens_on_the_kind_used_last(client):
    client.get("/audiobooks")
    assert client.cookies.get(kinds.KIND_COOKIE) == "audiobooks"
    front = client.get("/").text
    assert "No audiobooks yet." in front and switch(front)[0] == "Audiobooks"
    # Shared pages stay in the kind you came from.
    assert switch(client.get("/settings").text)[0] == "Audiobooks"
    # Searching belongs to a kind: radio's search is radio's.
    assert switch(client.get("/search?q=x").text)[0] == "Radio"
    assert switch(client.get("/audiobooks/search?q=x").text)[0] == "Audiobooks"
    client.get("/audiobooks")
    assert menu(client.get("/settings").text) == ["Home", "Books", "Authors", "Series", "Feeds", "Inbox"]
    assert client.cookies.get(kinds.KIND_COOKIE) == "audiobooks"
    # Each kind has its own inbox: radio's belongs to radio.
    assert 'href="/audiobooks/inbox"' in client.get("/audiobooks").text
    client.get("/inbox")
    assert client.cookies.get(kinds.KIND_COOKIE) == "radio"
    client.get("/audiobooks/inbox")
    assert client.cookies.get(kinds.KIND_COOKIE) == "audiobooks"


def test_each_kind_has_its_own_feeds(client):
    books = client.get("/audiobooks/feeds").text
    assert "No audiobook feeds yet" in books and "On this day" not in books
    assert 'href="/audiobooks/feeds" data-paths="/audiobooks/feeds" aria-current="page"' in books
    assert switch(books)[0] == "Audiobooks"
    shows = client.get("/podcasts/feeds").text
    assert "No podcast feeds yet" in shows and 'href="/podcasts/feeds"' in shows
    radio = client.get("/feeds").text
    assert "On this day" in radio and switch(radio)[0] == "Radio"
    assert client.cookies.get(kinds.KIND_COOKIE) == "radio"
    # A radio page takes you back to radio.
    client.get("/series")
    assert client.cookies.get(kinds.KIND_COOKIE) == "radio"
    assert switch(client.get("/").text)[0] == "Radio"


def test_the_order_in_settings(client):
    page = client.get("/settings").text
    assert re.findall(r'<li id="kind-(\w+)">', page) == ["radio", "audiobooks", "podcasts"]
    assert 'value="radio:up"\n                  aria-label="Move Radio up" disabled' in page
    sent = move(client, "audiobooks:up")
    assert sent.status_code == 303 and sent.headers["location"] == "/settings?saved=1#kind-audiobooks"
    with Session(client.engine) as session:
        assert kinds.order(session) == ["audiobooks", "radio", "podcasts"]
    page = client.get("/settings?saved=1").text
    assert re.findall(r'<li id="kind-(\w+)">', page) == ["audiobooks", "radio", "podcasts"]
    assert switch(page)[1] == ["Audiobooks", "Radio", "Podcasts"]
    move(client, "podcasts:up")
    move(client, "podcasts:up")
    with Session(client.engine) as session:
        assert kinds.order(session) == ["podcasts", "audiobooks", "radio"]


def show(client, *names):
    return client.post("/settings/kinds", data={"show": list(names)}, follow_redirects=False)


def test_ticking_the_kinds_to_show(client):
    page = client.get("/settings").text
    assert page.count('data-save-on-change') == 3 and page.count(" checked") == 3   # all, on a new install
    sent = show(client, "radio", "podcasts")
    assert sent.status_code == 303 and sent.headers["location"] == "/settings?saved=1#kinds-heading"
    page = client.get("/radio").text
    assert switch(page)[1] == ["Radio", "Podcasts"]
    # Settings still lists all three, the hidden one unticked; its pages still work.
    page = client.get("/settings").text
    assert re.findall(r'<li id="kind-(\w+)"', page) == ["radio", "audiobooks", "podcasts"]
    assert '<li id="kind-audiobooks" class="kind-hidden">' in page
    assert client.get("/audiobooks/feeds").status_code == 200
    # Reached by its address, a hidden kind is in the drop-down, so you can get back.
    assert switch(client.get("/audiobooks").text)[1] == ["Radio", "Podcasts", "Audiobooks"]


def test_one_kind_has_no_drop_down(client):
    show(client, "audiobooks")
    client.cookies.clear()
    page = client.get("/").text
    assert "No audiobooks yet." in page                       # opens on the one shown
    assert '<details id="kind-switch"' not in page and '<span id="kind-switch" hidden' in page
    page = client.get("/settings").text
    assert "so there's no drop-down at the top" in page
    assert 'aria-label="Show Audiobooks" checked disabled' in page   # the last can't be unticked
    assert '<input type="hidden" name="show" value="audiobooks">' in page
    # A cookie for a hidden kind doesn't open it.
    client.cookies.set(kinds.KIND_COOKIE, "radio")
    assert "No audiobooks yet." in client.get("/").text
    # A click inside the app swaps the drop-down's place too.
    assert re.search(r'<span id="kind-switch" hidden[^>]*hx-swap-oob="true"', client.get("/audiobooks", headers=HTMX).text)


def test_never_none_shown(client):
    assert show(client).headers["location"] == "/settings"          # nothing ticked: nothing saved
    show(client, "jazz")
    with Session(client.engine) as session:
        assert kinds.shown(session) == kinds.DEFAULT_ORDER
        from app import settings
        settings.put(session, "kind_hidden", "radio,audiobooks,podcasts")    # an odd saved value
        session.commit()
        assert kinds.shown(session) == kinds.DEFAULT_ORDER


def test_a_new_browser_opens_on_the_first_kind(client):
    move(client, "podcasts:up")
    move(client, "podcasts:up")
    client.cookies.clear()
    front = client.get("/").text
    assert "No podcasts yet." in front and switch(front)[0] == "Podcasts"
    # The browser's own last kind still wins.
    client.get("/radio")
    assert switch(client.get("/").text)[0] == "Radio"


def test_moves_that_cant_happen(client):
    assert move(client, "radio:up").status_code == 303        # already first: nothing changes
    move(client, "podcasts:down")
    move(client, "jazz:up")
    move(client, "")
    with Session(client.engine) as session:
        assert kinds.order(session) == kinds.DEFAULT_ORDER


def test_an_odd_saved_order_still_has_all_three(client):
    from app import settings
    with Session(client.engine) as session:
        settings.put(session, "kind_order", "podcasts,jazz,podcasts")
        session.commit()
        assert kinds.order(session) == ["podcasts", "radio", "audiobooks"]


def test_an_odd_cookie_is_ignored(client):
    client.cookies.set(kinds.KIND_COOKIE, "jazz")
    assert switch(client.get("/").text)[0] == "Radio"


def test_moving_between_kinds_inside_the_app(client):
    """A click inside the app sends only the middle of the page, with the
    menu, drop-down and search box "out of band", so they change too."""
    part = client.get("/audiobooks", headers=HTMX).text
    assert '<nav id="menu" class="menu" hx-swap-oob="true">' in part
    assert re.search(r'<details id="kind-switch"[^>]*hx-swap-oob="true"', part)
    assert re.search(r'<form id="search-box"[^>]*action="/audiobooks/search"[^>]*hx-swap-oob="true"', part)
    assert 'data-page-kind="audiobooks"' in part


def test_on_a_phone(client):
    page = client.get("/audiobooks", headers=PHONE).text
    assert switch(page)[0] == "Audiobooks"
    assert menu(page) == ["Home", "Books", "Feeds"]
    assert 'href="/settings"' not in page          # no Settings on the phone
    assert "Use a computer" in client.get("/settings", headers=PHONE).text


def test_which_kind_a_page_belongs_to():
    assert kinds.for_path("/") is None
    assert kinds.for_path("/audiobooks") == "audiobooks"
    assert kinds.for_path("/podcasts/12") == "podcasts"
    assert kinds.for_path("/radio") == "radio"
    assert kinds.for_path("/series/Suspense") == "radio"
    assert kinds.for_path("/calendar") == "radio"
    assert kinds.for_path("/feeds/3") == "radio"             # each kind has its own feeds
    assert kinds.for_path("/audiobooks/feeds") == "audiobooks"
    assert kinds.for_path("/inbox") == "radio"               # each kind has its own inbox
    assert kinds.for_path("/audiobooks/inbox") == "audiobooks"
    assert kinds.for_path("/settings") is None
    assert kinds.for_path("/feedsy") == "radio"      # only whole names count
