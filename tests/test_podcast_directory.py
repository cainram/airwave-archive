"""Tests for finding a show by name in Apple's podcast directory, on the
Add a show page."""

import html
import json
from urllib.parse import urlencode

import urllib.error

import pytest
from sqlalchemy.orm import Session

from test_podcasts import TWO, Response, client, feed, web  # noqa: F401
from app import podcasts, settings


def apple(term: str) -> str:
    return "https://itunes.apple.com/search?" + urlencode(
        {"media": "podcast", "entity": "podcast", "limit": podcasts.DIRECTORY_LIMIT, "term": term})


def find(client, typed: str) -> str:
    return html.unescape(client.get("/podcasts/add", params={"find": typed}).text)


def answer(*shows) -> tuple[bytes, str]:
    return json.dumps({"resultCount": len(shows), "results": list(shows)}).encode(), "text/javascript"


TEST_HOUR = {"collectionName": "The Test Hour", "artistName": "Pat Example", "feedUrl": "https://example.org/feed.xml",
             "trackCount": 329, "releaseDate": "2026-12-18T18:00:00Z", "primaryGenreName": "Documentary",
             "artworkUrl100": "https://pictures.example/100.jpg"}
NO_FEED = {"collectionName": "Apple Only", "artistName": "Someone"}                 # no feed: can't be kept
SAME_NAME = {"collectionName": "Other Hour", "artistName": "Other Hour", "feedUrl": "https://example.org/other.xml"}


def test_the_directory_is_asked_only_when_search_is_pressed(client):
    page = client.get("/podcasts/add").text
    assert "Find it by name" in page and "Or paste its feed address" in page
    assert client.web.asked == []


def test_shows_found_can_be_subscribed_to(client):
    client.web[apple("test hour")] = answer(TEST_HOUR, NO_FEED, SAME_NAME)
    client.web["https://example.org/feed.xml"] = (feed(*TWO), "application/rss+xml")
    page = find(client, "  test   hour ")
    assert client.web.asked == [apple("test hour")]
    assert "2 shows found in Apple Podcasts for “test hour”" in " ".join(page.split())
    assert "Apple Only" not in page
    assert "Pat Example · Documentary · 329 episodes · latest Dec 18, 2026" in page
    assert 'src="https://pictures.example/100.jpg"' in page and 'referrerpolicy="no-referrer"' in page
    assert "Other Hour</div>\n      <div class=\"muted small\"></div>" in page      # host = name: not said twice
    assert 'name="address" value="https://example.org/feed.xml"' in page
    sent = client.post("/podcasts/add", data={"address": "https://example.org/feed.xml", "find": "test hour"},
                       follow_redirects=False)
    assert sent.status_code == 303 and "added=1" in sent.headers["location"]
    # Searching again says it's already subscribed, with a link to the show.
    page = find(client, "test hour")
    show_path = sent.headers["location"].split("?")[0]
    assert f'href="{show_path}">Subscribed</a>' in page
    assert f'<a class="title" href="{show_path}">The Test Hour</a>' in page        # its name links there too
    assert '<div class="title">Other Hour</div>' in page                             # not kept: plain text
    assert 'value="https://example.org/other.xml"' in page            # the other one can still be added


def test_nothing_found_or_no_answer_says_so(client):
    client.web[apple("nothing")] = answer()
    assert "has no show called “nothing”" in find(client, "nothing")
    page = find(client, "offline")     # not in the pretend internet
    assert "Apple's podcast directory couldn't be searched." in page and "has no show" not in page
    client.web[apple("garbled")] = (b"<html>oops</html>", "text/html")
    assert "an answer the app couldn't read" in find(client, "garbled")


def test_a_failed_subscribe_keeps_the_search(client):
    page = html.unescape(client.post("/podcasts/add", data={"address": "https://nowhere.example/feed",
                                                            "find": "test hour"}).text)
    assert 'value="test hour"' in page and "couldn't reach" in page


# ------------------------------------------------------------------ Podcast Index

def index(term: str, limit: int = podcasts.DIRECTORY_LIMIT) -> str:
    return f"{podcasts.INDEX_API}/search/byterm?" + urlencode({"q": term, "max": limit})


@pytest.fixture
def signed(client, monkeypatch):
    """The pretend internet, also noting Podcast Index's sign-in headers,
    and turning down any key but "KEY" with "SECRET"."""
    plain, heard = podcasts._open, []

    def fake_open(url, headers=None):
        if headers is None:
            return plain(url)
        heard.append(headers)
        client.web.asked.append(url)
        expected = podcasts._index_headers("KEY", "SECRET", float(headers["X-Auth-Date"]))
        if headers != expected:
            raise urllib.error.HTTPError(url, 401, "no", {}, None)
        if url not in client.web:
            raise urllib.error.URLError("no such host")
        body, kind = client.web[url]
        return Response(body, kind, url)

    monkeypatch.setattr(podcasts, "_open", fake_open)
    client.heard = heard
    return client


def pi(*feeds) -> tuple[bytes, str]:
    return json.dumps({"status": "true", "feeds": list(feeds), "count": len(feeds)}).encode(), "application/json"


PI_SAME = {"id": 1, "title": "The Test Hour", "url": "http://www.example.org/feed.xml/", "itunesId": 99}
PI_ONLY = {"id": 2, "title": "Indie Hour", "author": "Sam Indie", "url": "https://indie.example/rss",
           "episodeCount": 12, "newestItemPubdate": 1766000000, "categories": {"77": "History"},
           "artwork": "https://indie.example/art.jpg"}
PI_DEAD = {"id": 3, "title": "Gone Hour", "url": "https://gone.example/rss", "dead": 1}
PI_APPLE_TWIN = {"id": 4, "title": "Other Hour (mirror)", "url": "https://mirror.example/other", "itunesId": 55}


def save_key(client, key="KEY", secret="SECRET", **more):
    client.web[index("radio", 1)] = pi(PI_ONLY)
    return client.post("/settings/podcast-index", data={"key": key, "secret": secret, **more},
                       follow_redirects=False).headers["location"]


def test_the_key_is_checked_before_it_is_kept(signed):
    client = signed
    assert "index=bad" in save_key(client, secret="WRONG")
    settings_page = html.unescape(client.get("/settings?index=bad").text)
    assert "turned down that key and secret, so they weren't saved" in settings_page
    assert "Saved: …" not in settings_page
    assert "index=ok" in save_key(client)
    page = html.unescape(client.get("/settings?index=ok").text)
    assert "Podcast Index accepted the key" in page and "Saved: …" + "KEY"[-4:] in page
    assert "SECRET" not in page                                       # never shown again
    assert "index=ok" in save_key(client, secret="")                  # empty: the saved one is kept
    assert "index=missing" in save_key(client, key="")
    assert "index=removed" in client.post("/settings/podcast-index", data={"remove": "1"},
                                          follow_redirects=False).headers["location"]
    assert "Saved: …" not in client.get("/settings").text


def test_no_key_means_apple_only(signed):
    client = signed
    client.web[apple("hour")] = answer(TEST_HOUR)
    page = find(client, "hour")
    assert client.heard == [] and "found in Apple Podcasts for" in " ".join(page.split())


def test_both_directories_are_searched_as_one_list(signed):
    client = signed
    save_key(client)
    client.heard.clear()
    client.web[apple("hour")] = answer(TEST_HOUR, dict(SAME_NAME, collectionId=55))
    client.web[index("hour")] = pi(PI_SAME, PI_ONLY, PI_DEAD, PI_APPLE_TWIN)
    page = find(client, "hour")
    words = " ".join(page.split())
    assert len(client.heard) == 1 and "SECRET" not in str(client.heard)       # only a fingerprint is sent
    assert "3 shows found in Apple Podcasts and Podcast Index for “hour”" in words
    # The Test Hour once (same feed, written differently), the mirror not at all
    # (Apple's own number), the dead one left out; Apple's first.
    assert page.count(">The Test Hour<") == 1 and "Other Hour (mirror)" not in page and "Gone Hour" not in page
    assert page.index("The Test Hour") < page.index("Other Hour") < page.index("Indie Hour")
    assert "Sam Indie · History · 12 episodes · latest Dec 17, 2025" in words
    assert 'name="address" value="https://indie.example/rss"' in page


def test_one_directory_failing_still_lists_the_other(signed):
    client = signed
    save_key(client)
    client.web[apple("hour")] = answer(TEST_HOUR)                  # Podcast Index: no answer
    page = find(client, "hour")
    assert "Podcast Index couldn't be searched." in page and "The Test Hour" in page
    with Session(client.engine) as session:
        settings.put(session, podcasts.INDEX_SECRET, "CHANGED")       # e.g. the key was reset on the site
        session.commit()
    client.web[index("hour")] = pi(PI_ONLY)
    page = find(client, "hour")
    assert "turned down the key and secret in Settings" in page and "The Test Hour" in page
