"""Tests for podcasts' search (podcasts.search, /podcasts/search): shows
and episodes, every word matching, and result rows that keep up while
an episode downloads."""

from sqlalchemy.orm import Session

from app import podcasts
from test_podcast_downloads import client, episodes, run_downloads, text  # noqa: F401


def search(client, q) -> str:
    return client.get("/podcasts/search", params={"q": q}).text


def test_an_empty_search_explains_itself(client):
    page = text(search(client, ""))
    assert "Search podcasts" in page and "Every word must match" in page


def test_a_shows_name_finds_the_show_not_every_episode(client):
    page = text(search(client, "test hour"))
    assert "Shows TH The Test Hour" in page and "Episodes" not in page


def test_the_host_finds_the_show(client):
    assert "The Test Hour" in text(search(client, "pat exam"))


def test_episodes_by_title_and_notes(client):
    page = text(search(client, "second"))
    assert "Episodes (1)" in page and "The Test Hour · " in page
    assert "Shows" not in page.split("Search podcasts Search", 1)[1]
    page = text(search(client, "notes for first"))
    assert "Episodes (1)" in page and "First" in page and "Second" not in page.split("Episodes")[1]


def test_the_shows_name_and_an_episodes_words_together(client):
    assert "Episodes (1)" in text(search(client, "hour second"))


def test_every_word_must_match(client):
    assert "Nothing found" in text(search(client, "second zebra"))


def test_accents_and_case_dont_matter(client):
    assert "Episodes (1)" in text(search(client, "SÉCOND"))


def test_only_the_newest_are_shown_when_many_match(client):
    with Session(client.engine) as session:
        found = podcasts.search(session, "notes", limit=1)
    assert found.total == 2 and [e.guid for e in found.episodes] == ["ep-2"]


def test_a_found_episode_can_be_downloaded_and_keeps_up(client):
    e = episodes(client)["ep-1"]
    page = search(client, "first")
    assert f'href="/podcasts/shows/{client.show_id}#episode-{e.id}"' in page
    assert 'hx-vals=\'{"where": "search"}\'' in page
    row = client.post(f"/podcasts/episodes/{e.id}/download", data={"where": "search"},
                      headers={"HX-Request": "true"}).text
    assert "Waiting to download" in row and 'hx-get="/podcasts/episodes/' in row
    assert 'id="podcast-downloads"' not in row                # just the row
    run_downloads(client)
    row = client.get(f"/podcasts/episodes/{e.id}/row").text
    assert "Downloaded" in row and "hx-trigger" not in row.split("<div")[0] and "Play First" in row


def test_the_show_page_rows_dont_poll_themselves(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert '/row"' not in page

