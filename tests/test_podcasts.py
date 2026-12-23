"""Tests for podcasts, step 1: subscribing to a show and listing its
episodes (app/podcasts.py). No real internet: fetching is replaced."""

import io
import json
import urllib.error
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import podcasts
from app.db import PodcastEpisode, PodcastShow, make_engine

FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"
     xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel>
  <title>The Test Hour</title>
  <link>https://example.org/show</link>
  <description>&lt;p&gt;A show about &lt;b&gt;tests&lt;/b&gt;.&lt;/p&gt;&lt;p&gt;Weekly.&lt;/p&gt;</description>
  <itunes:author>Pat Example</itunes:author>
  <itunes:image href="https://example.org/art.jpg"/>
  {items}
</channel>
</rss>"""

ITEM = """<item>
  <title>{title}</title>
  <guid isPermaLink="false">{guid}</guid>
  <pubDate>{date}</pubDate>
  <enclosure url="https://example.org/{guid}.mp3" length="1234" type="audio/mpeg"/>
  <itunes:duration>{duration}</itunes:duration>
  <itunes:episode>{number}</itunes:episode>
  <content:encoded><![CDATA[<p>Notes for {title}.</p><ul><li>One</li><li>Two</li></ul>]]></content:encoded>
</item>"""


def feed(*episodes, extra=""):
    items = "".join(ITEM.format(title=t, guid=g, date=d, duration=du, number=n) for t, g, d, du, n in episodes)
    return FEED.format(items=items + extra).encode()


TWO = [("Second", "ep-2", "Tue, 20 Dec 2026 05:00:00 GMT", "1:02:03", 2),
       ("First", "ep-1", "Tue, 13 Dec 2026 05:00:00 -0500", "45:00", 1)]


class Response(io.BytesIO):
    def __init__(self, body: bytes, kind: str, url: str):
        super().__init__(body)
        self.headers = {"Content-Type": kind}
        self.url = url

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def web(monkeypatch):
    """A pretend internet: address -> (body, content type), or an error code."""
    class Pages(dict):
        pass
    pages, asked = Pages(), []

    def fake_open(url):
        asked.append(url)
        if url not in pages:
            raise urllib.error.URLError("no such host")
        body, kind = pages[url]
        if isinstance(body, int):
            raise urllib.error.HTTPError(url, body, "error", {}, None)
        return Response(body, kind, url)

    monkeypatch.setattr(podcasts, "_open", fake_open)
    monkeypatch.setattr(podcasts.artwork, "fetch_picture", lambda url, follow_page=True: (_ for _ in ()).throw(
        podcasts.artwork.CantFetch("no pictures in tests")))
    pages.asked = asked
    return pages


@pytest.fixture
def client(tmp_path, monkeypatch, web):
    import app.main as main
    monkeypatch.setattr(main, "_engine", make_engine(tmp_path / "data" / "airwave.db"))
    client = TestClient(main.app)
    client.engine, client.web = main._engine, web
    return client


def test_a_feed_is_read():
    show = podcasts.parse_feed(feed(*TWO, extra="<item><title>No audio</title></item>"))
    assert show.title == "The Test Hour" and show.author == "Pat Example"
    assert show.description == "A show about tests.\n\nWeekly."
    assert show.image_url == "https://example.org/art.jpg"
    assert [e.title for e in show.episodes] == ["Second", "First"] and show.skipped == 1
    second, first = show.episodes
    assert second.published_at == datetime(2026, 12, 20, 5, 0)       # UTC
    assert first.published_at == datetime(2026, 12, 13, 10, 0)       # -0500 becomes UTC
    assert second.duration_seconds == 3723 and first.duration_seconds == 2700
    assert second.episode_number == 2 and second.audio_bytes == 1234
    assert second.description == "Notes for Second.\n\n• One\n\n• Two"


def test_dates_and_lengths_are_never_guessed():
    assert podcasts.parse_date(None) is None and podcasts.parse_date("someday") is None
    assert podcasts.parse_date("2026-12-20T05:00:00Z") == datetime(2026, 12, 20, 5, 0)
    assert podcasts.parse_duration("3723") == 3723 and podcasts.parse_duration("abc") is None
    assert podcasts.parse_duration("1:2:3:4") is None


def test_not_a_feed_says_so():
    with pytest.raises(podcasts.CantFetch, match="RSS"):
        podcasts.parse_feed(b"<html><body>hi</body></html>")
    with pytest.raises(podcasts.CantFetch, match="can read"):
        podcasts.parse_feed(b"not xml at all")


def test_subscribing_lists_the_episodes(client):
    client.web["https://example.org/feed.xml"] = (feed(*TWO), "application/rss+xml")
    sent = client.post("/podcasts/add", data={"address": " https://example.org/feed.xml "}, follow_redirects=False)
    assert sent.status_code == 303
    page = " ".join(client.get(sent.headers["location"]).text.split())
    assert "Subscribed to “The Test Hour”" in page
    assert "Second" in page and "First" in page and page.index("Second") < page.index("First")   # newest first
    assert "Episode 2" in page and "1:02:03" in page
    home = client.get("/podcasts/shows").text
    assert "The Test Hour" in home and "2 episodes" in home
    # Subscribing again checks it again, and doesn't make a second show.
    again = client.post("/podcasts/add", data={"address": "https://example.org/feed.xml"}, follow_redirects=False)
    assert "already=1" in again.headers["location"]
    with Session(client.engine) as session:
        assert len(session.scalars(select(PodcastShow)).all()) == 1


def test_checking_again_adds_new_and_keeps_dropped_episodes(client):
    url = "https://example.org/feed.xml"
    client.web[url] = (feed(*TWO), "application/rss+xml")
    location = client.post("/podcasts/add", data={"address": url}, follow_redirects=False).headers["location"]
    show_id = int(location.split("/")[3].split("?")[0])
    # The feed now has a new episode, and has dropped the first.
    client.web[url] = (feed(("Third", "ep-3", "Tue, 27 Dec 2026 05:00:00 GMT", "30:00", 3), TWO[0]),
                       "application/rss+xml")
    sent = client.post(f"/podcasts/shows/{show_id}/check", follow_redirects=False)
    assert sent.headers["location"].endswith("?checked=1")
    page = " ".join(client.get(sent.headers["location"]).text.split())
    assert "1 new episode." in page and "Third" in page
    assert "First" in page and "No longer in the feed" in page
    with Session(client.engine) as session:
        assert {e.guid: e.in_feed for e in session.scalars(select(PodcastEpisode))} == {
            "ep-1": False, "ep-2": True, "ep-3": True}
    # A failed check says why, and keeps the episodes.
    client.web[url] = (500, "")
    sent = client.post(f"/podcasts/shows/{show_id}/check", follow_redirects=False)
    page = " ".join(client.get(sent.headers["location"]).text.split())
    assert "The last check didn't work: The site said no (error 500)." in page and "Third" in page


def test_an_apple_page_or_a_web_site_finds_the_feed(client):
    client.web["https://itunes.apple.com/lookup?id=12345&entity=podcast"] = (
        json.dumps({"results": [{"feedUrl": "https://example.org/feed.xml"}]}).encode(), "text/javascript")
    client.web["https://example.org/feed.xml"] = (feed(*TWO), "application/rss+xml")
    url, show = podcasts.find_feed("https://podcasts.apple.com/us/podcast/the-test-hour/id12345")
    assert url == "https://example.org/feed.xml" and show.title == "The Test Hour"
    client.web["https://example.org/"] = (
        b'<!doctype html><html><head><link rel="alternate" type="application/rss+xml" href="/feed.xml">'
        b'</head></html>', "text/html")
    assert podcasts.find_feed("example.org/")[0] == "https://example.org/feed.xml"
    client.web["https://example.org/plain"] = (b"<!doctype html><html></html>", "text/html")
    with pytest.raises(podcasts.CantFetch, match="doesn't say where its podcast feed is"):
        podcasts.find_feed("https://example.org/plain")


def test_problems_are_shown_on_the_form(client):
    sent = client.post("/podcasts/add", data={"address": "https://nowhere.example/feed"})
    assert sent.status_code == 400 and "reach that address" in sent.text
    assert 'value="https://nowhere.example/feed"' in sent.text          # kept to fix
    client.web["https://example.org/gone"] = (404, "")
    assert "error 404" in client.post("/podcasts/add", data={"address": "https://example.org/gone"}).text
    assert "feed address first" in client.post("/podcasts/add", data={"address": " "}).text
    assert "a web address: paste" in client.post("/podcasts/add", data={"address": "ftp://x"}).text


def test_unsubscribing(client):
    client.web["https://example.org/feed.xml"] = (feed(*TWO), "application/rss+xml")
    location = client.post("/podcasts/add", data={"address": "https://example.org/feed.xml"},
                           follow_redirects=False).headers["location"]
    show_id = int(location.split("/")[3].split("?")[0])
    sent = client.post(f"/podcasts/shows/{show_id}/remove", follow_redirects=False)
    assert "Unsubscribed from “The Test Hour”" in client.get(sent.headers["location"]).text
    with Session(client.engine) as session:
        assert session.scalars(select(PodcastEpisode)).all() == []
    assert client.get(f"/podcasts/shows/{show_id}").status_code == 404


def test_the_app_only_goes_online_when_asked(client):
    client.get("/podcasts")
    client.get("/podcasts/add")
    assert client.web.asked == []
