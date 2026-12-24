"""Tests for Help (/help): its pages, the "?" that open it in a new tab,
and its absence from the mobile version. Run with:  pytest"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import make_engine
from test_mobile import IPHONE

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, "LIBRARY_DIR", tmp_path / "library")
    monkeypatch.setattr(main, "PODCASTS_DIR", tmp_path / "podcasts")
    monkeypatch.setattr(main, "_engine", make_engine(tmp_path / "data" / "airwave.db"))
    return TestClient(main.app)


def help_button(page: str) -> str:
    return re.search(r'<a id="help-button"[^>]*>', page).group(0)


def test_getting_started_and_podcasts_help(client):
    start = client.get("/help")
    assert start.status_code == 200
    assert "<h1>Getting started</h1>" in start.text
    # Its own frame: no menu and no player bar, and the list of help pages.
    assert 'id="menu"' not in start.text and 'id="player"' not in start.text
    assert 'href="/help/podcasts"' in start.text
    pods = client.get("/help/podcasts")
    assert pods.status_code == 200
    assert "<h1>Podcasts</h1>" in pods.text and 'id="podcast-index"' in pods.text
    assert client.get("/help/nothing-here").status_code == 404


def test_the_top_bar_opens_help_for_the_kind_in_a_new_tab(client):
    radio = help_button(client.get("/").text)
    assert 'href="/help"' in radio and 'target="_blank"' in radio and 'hx-boost="false"' in radio
    assert 'href="/help/podcasts"' in help_button(client.get("/podcasts").text)
    # Clicking around inside the app (just the middle of the page) brings it along.
    partial = client.get("/podcasts/shows", headers={"HX-Request": "true"}).text
    assert 'hx-swap-oob="true"' in help_button(partial) and 'href="/help/podcasts"' in help_button(partial)


def test_podcast_pages_have_a_question_mark_to_their_help(client):
    page = client.get("/podcasts/add").text
    link = re.search(r'<a class="help-link"[^>]*>', page).group(0)
    assert 'href="/help/podcasts#add"' in link and 'target="_blank"' in link
    assert 'href="/help#settings"' in client.get("/settings").text


def test_every_question_mark_points_at_a_real_part_of_help(client):
    """Each help_link("page#part") in the templates names a part that
    the help page has (so rewording Help can't break them)."""
    pages = {"": client.get("/help").text, "podcasts": client.get("/help/podcasts").text}
    found = 0
    for template in TEMPLATES.glob("*.html"):
        for page, part in re.findall(r'help_link\("([a-z]*)#([a-z-]+)"', template.read_text()):
            found += 1
            assert f'id="{part}"' in pages[page], f"{template.name}: {page}#{part}"
    assert found >= 10


def test_no_help_on_the_mobile_version(client):
    phone = {"User-Agent": IPHONE}
    page = client.get("/podcasts", headers=phone).text
    assert 'id="help-button"' not in page and "help-link" not in page
    assert "help-button" not in client.get("/podcasts", headers={**phone, "HX-Request": "true"}).text
    assert "Use a computer for this" in client.get("/help", headers=phone).text
    assert "Use a computer for this" in client.get("/help/podcasts", headers=phone).text
