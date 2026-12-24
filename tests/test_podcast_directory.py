"""Tests for finding a show by name in Apple's podcast directory, on the
Add a show page."""

import html
import json
from urllib.parse import urlencode

from test_podcasts import TWO, client, feed, web  # noqa: F401
from app import podcasts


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
    assert "2 shows found in Apple Podcasts' directory for “test hour”" in " ".join(page.split())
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
