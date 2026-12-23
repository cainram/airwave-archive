"""Tests for the Podcasts home page's Continue listening and New episodes
rows: what's in them, × taking one off, and the downloads box bringing
them up to date when a download finishes."""

import re
import pytest
from sqlalchemy.orm import Session

from app import podcasts
from app.db import PodcastEpisode
from test_podcast_downloads import client, episodes, run_downloads, text  # noqa: F401


@pytest.fixture(autouse=True)
def recent_enough(monkeypatch):
    """The made-up feed's dates stay "new" whenever the tests run."""
    monkeypatch.setattr(podcasts, "NEW_DAYS", 100000)


def downloaded(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    run_downloads(client)
    return episodes(client)


def listen(client, e, seconds, finished=False):
    data = {"at": str(seconds)}
    if finished:
        data["finished"] = "1"
    assert client.post(f"/podcasts/listening/{e.id}", data=data).status_code == 204


def main(page: str) -> str:
    """The words of a page's middle (not its menu or player bar)."""
    return text(page.split('<main id="content"', 1)[1].split("</main>", 1)[0])


def home(client) -> str:
    return client.get("/podcasts").text


def test_new_episodes_lists_downloaded_ones_newest_first(client):
    downloaded(client)
    page = text(home(client))
    assert "New episodes" in page and "Continue listening" not in page
    assert page.index("Second") < page.index("First")
    assert "Play Second" in home(client)


def test_nothing_downloaded_means_no_rows(client):
    page = text(home(client))
    assert "New episodes" not in page and "Continue listening" not in page


def test_starting_one_moves_it_to_continue_listening(client):
    eps = downloaded(client)
    listen(client, eps["ep-2"], 600)
    page = home(client)
    words = text(page)
    assert words.index("Continue listening") < words.index("Second") < words.index("New episodes")
    assert "min left" in words or "less than a minute left" in words
    assert 'data-resume-at="600.0"' in page
    listen(client, eps["ep-2"], 0, finished=True)          # finished: off both rows
    words = main(home(client))
    assert "Continue listening" not in words and "Second" not in words


def test_a_few_seconds_isnt_started(client):
    eps = downloaded(client)
    listen(client, eps["ep-2"], 3)
    words = main(home(client))
    assert "Continue listening" not in words and "Second" in words


def test_old_episodes_arent_new(client, monkeypatch):
    downloaded(client)
    monkeypatch.setattr(podcasts, "NEW_DAYS", 0)
    assert "New episodes" not in text(home(client))


def test_at_most_a_few_from_one_show(client, monkeypatch):
    downloaded(client)
    monkeypatch.setattr(podcasts, "NEW_PER_SHOW", 1)
    with Session(client.engine) as session:
        assert [e.guid for e in podcasts.new_episodes(session, per_show=1)] == ["ep-2"]


def test_the_x_takes_it_off_until_its_played_again(client):
    eps = downloaded(client)
    listen(client, eps["ep-1"], 300)
    r = client.post(f"/podcasts/listening/{eps['ep-1'].id}/dismiss", follow_redirects=False)
    assert r.status_code == 303
    r = client.post(f"/podcasts/listening/{eps['ep-2'].id}/dismiss", follow_redirects=False)
    words = text(home(client))
    assert "Continue listening" not in words and "New episodes" not in words
    with Session(client.engine) as session:                 # the place is kept
        assert session.get(PodcastEpisode, eps["ep-1"].id).listening.position == 300
    listen(client, eps["ep-1"], 320)                         # playing again brings it back
    assert "Continue listening" in text(home(client))


def test_the_downloads_box_brings_the_rows_along_when_they_change(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    page = home(client)
    assert "New episodes" not in text(page)
    import re
    signature = re.search(r'hx-vals=\'\{"page": "home", "rows": "([^"]*)"\}\'', page).group(1)
    same = client.get("/podcasts/downloads", params={"rows": signature}).text
    assert 'id="podcasts-rows"' not in same                   # nothing changed yet
    run_downloads(client)
    after = client.get("/podcasts/downloads", params={"rows": signature}).text
    assert 'id="podcasts-rows" hx-swap-oob="outerHTML"' in after and "New episodes" in text(after)
    assert "All downloads finished" in text(after)


def test_the_phone_shows_the_rows_too(client):
    downloaded(client)
    page = client.get("/podcasts", headers={"user-agent": "iPhone Mobile"}).text
    assert "New episodes" in text(page) and "Play Second" in page


def test_shows_have_their_own_page(client):
    """Home keeps the rows; the tiles and "Add a show" are on Shows, between
    Home and Feeds in the menu."""
    page = home(client)
    assert 'class="tile"' not in page and 'id="podcasts-rows"' in page
    assert re.findall(r'<nav id="menu".*?</nav>', page, re.S)[0].count("<a ") == 3
    assert page.index(">Home<") < page.index(">Shows<") < page.index(">Feeds<")
    shows = client.get("/podcasts/shows").text
    assert 'class="tile"' in shows and "Add a show" in shows
    assert 'href="/podcasts/shows" data-paths="/podcasts/shows /podcasts/add" aria-current="page">Shows' in shows
    one = client.get(f"/podcasts/shows/{client.show_id}").text
    assert 'aria-current="page">Shows' in one and 'href="/podcasts/shows">← All shows' in one
    # The downloads box on each page asks only for what that page has.
    box = client.get("/podcasts/downloads").text
    assert "show-state-" not in box
