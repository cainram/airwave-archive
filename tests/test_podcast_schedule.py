"""Tests for podcasts, step 3: keeping up by themselves (checking on a
schedule, trying failed downloads again, feeds that move or stop)."""

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import podcast_downloads as downloads
from app import podcast_schedule as schedule
from app import podcasts, settings
from app.db import PodcastEpisode, PodcastShow, utcnow
from test_podcast_downloads import MP3, client, episodes, run_downloads, text  # noqa: F401
from test_podcasts import TWO, Response, feed

THIRD = ("Third", "ep-3", "Tue, 27 Dec 2026 05:00:00 GMT", "30:00", 3)
URL = "https://example.org/feed.xml"


def show(client) -> PodcastShow:
    with Session(client.engine) as session:
        found = session.get(PodcastShow, client.show_id)
        session.expunge_all()
    return found


def age(client, hours):
    """Make the show's last check ``hours`` old."""
    with Session(client.engine) as session:
        session.get(PodcastShow, client.show_id).checked_at = utcnow() - timedelta(hours=hours)
        session.commit()


def set_setting(client, key, value):
    with Session(client.engine) as session:
        settings.put(session, key, value)
        session.commit()


def test_shows_are_checked_when_due(client, tmp_path):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "new"})
    client.pages[URL] = (feed(THIRD, *TWO), "application/rss+xml")
    client.pages["https://example.org/ep-3.mp3"] = (MP3, "audio/mpeg")
    assert schedule.run_once(client.engine, tmp_path) == 0            # just checked: not due
    age(client, 7)
    assert schedule.run_once(client.engine, tmp_path) == 1            # 6 hours, the usual
    assert episodes(client)["ep-3"].download_status == "waiting"       # kept: it downloads
    run_downloads(client)
    assert episodes(client)["ep-3"].download_status == "done"
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "next in about 6 hours" in page


def test_how_often_is_the_owners_choice(client, tmp_path):
    age(client, 2)
    assert schedule.run_once(client.engine, tmp_path) == 0
    set_setting(client, "podcast_check_hours", "1")
    assert schedule.run_once(client.engine, tmp_path) == 1
    age(client, 100)
    set_setting(client, "podcast_check_hours", "0")                   # only when pressed
    assert schedule.run_once(client.engine, tmp_path) == 0
    assert "next in" not in text(client.get(f"/podcasts/shows/{client.show_id}").text)


def test_the_settings_page_saves_the_choices(client):
    page = text(client.get("/settings").text)
    assert "Check shows for new episodes" in page and "Every 6 hours (default)" in page
    assert "Keep free on the disk" in page and "25 GB (default)" in page
    sent = client.post("/settings/podcasts", data={"check_hours": "24", "spare_gb": "100"}, follow_redirects=False)
    assert sent.status_code == 303
    with Session(client.engine) as session:
        assert schedule.check_hours(session) == 24
        assert downloads.spare_bytes(session) == 100_000_000_000
    assert client.post("/settings/podcasts", data={"check_hours": "5", "spare_gb": "100"}).status_code == 400


def test_the_spare_room_is_the_owners_choice(client, monkeypatch):
    monkeypatch.setattr(downloads, "room", lambda folder: 60_000_000_000)
    set_setting(client, "podcast_spare_gb", "50")
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    assert downloads.download_next(client.engine, client.box) is True    # 60 GB free, 50 kept: fine
    set_setting(client, "podcast_spare_gb", "100")
    assert downloads.download_next(client.engine, client.box) is False
    assert "less than 100 GB would be left" in downloads.paused


def test_failed_downloads_are_tried_again_by_themselves(client, tmp_path):
    client.pages["https://example.org/ep-2.mp3"] = (503, "")
    second = episodes(client)["ep-2"]
    client.post(f"/podcasts/episodes/{second.id}/download")
    run_downloads(client)
    e = episodes(client)["ep-2"]
    assert e.download_status == "failed" and e.download_attempts == 1
    assert timedelta(minutes=9) < e.retry_at - utcnow() <= timedelta(minutes=10)
    assert "The app tries again in about 10 minutes." in text(client.get(f"/podcasts/shows/{client.show_id}").text)
    # Not yet due: nothing happens. Due: it waits again, and fails again.
    assert schedule.run_once(client.engine, tmp_path) == 0 and episodes(client)["ep-2"].download_status == "failed"
    for tries in (2, 3):
        with Session(client.engine) as session:
            session.get(PodcastEpisode, second.id).retry_at = utcnow() - timedelta(seconds=1)
            session.commit()
        schedule.run_once(client.engine, tmp_path)
        assert episodes(client)["ep-2"].download_status == "waiting"
        run_downloads(client)
        assert episodes(client)["ep-2"].download_attempts == tries
    e = episodes(client)["ep-2"]
    assert e.retry_at is None                                          # three tries: it stops
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "Couldn't download it after 3 tries: The show's server said no (error 503)." in page
    # "Try again" starts afresh, and this time it works.
    client.pages["https://example.org/ep-2.mp3"] = (MP3, "audio/mpeg")
    client.post(f"/podcasts/episodes/{second.id}/retry")
    assert episodes(client)["ep-2"].download_attempts == 0
    run_downloads(client)
    assert episodes(client)["ep-2"].download_status == "done"


def test_a_feed_that_stops_working_is_counted(client, tmp_path):
    client.pages[URL] = (500, "")
    for _ in range(3):
        age(client, 7)
        schedule.run_once(client.engine, tmp_path)
    s = show(client)
    assert s.check_failures == 3 and s.failing_since is not None
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "The show's feed hasn't worked since" in page and "3 checks in a row" in page
    assert "Feed not working" in client.get("/podcasts").text
    assert len(episodes(client)) == 2                                   # everything stays
    client.pages[URL] = (feed(*TWO), "application/rss+xml")
    client.post(f"/podcasts/shows/{client.show_id}/check")
    assert show(client).check_failures == 0 and show(client).failing_since is None
    assert "Feed not working" not in client.get("/podcasts").text


def test_a_feed_that_says_it_moved_is_followed(client):
    new = "https://new.example.org/feed.xml"
    client.pages[URL] = (feed(*TWO).replace(b"</channel>", f"<itunes:new-feed-url>{new}</itunes:new-feed-url></channel>".encode()),
                         "application/rss+xml")
    client.pages[new] = (feed(THIRD, *TWO), "application/rss+xml")
    client.post(f"/podcasts/shows/{client.show_id}/check")
    s = show(client)
    assert s.feed_url == new and s.moved_from == URL and s.new_feed_url is None
    assert "ep-3" in episodes(client)
    assert "This show's feed moved to a new address" in text(client.get(f"/podcasts/shows/{client.show_id}").text)


def test_a_feed_whose_new_address_fails_stays_put(client):
    client.pages[URL] = (feed(*TWO).replace(
        b"</channel>", b"<itunes:new-feed-url>https://nowhere.example/feed</itunes:new-feed-url></channel>"),
        "application/rss+xml")
    client.post(f"/podcasts/shows/{client.show_id}/check")
    assert show(client).feed_url == URL
    assert "that address didn't work" in text(client.get(f"/podcasts/shows/{client.show_id}").text)


def test_a_permanent_redirect_is_followed(client, monkeypatch):
    new = "https://moved.example.org/rss"
    plain = podcasts._open

    def moved(url):
        if url == URL:
            response = Response(feed(*TWO), "application/rss+xml", new)
            response.permanent = True
            return response
        return plain(url)

    monkeypatch.setattr(podcasts, "_open", moved)
    client.post(f"/podcasts/shows/{client.show_id}/check")
    assert show(client).feed_url == new and show(client).moved_from == URL


def test_a_move_to_https_is_quiet(client, monkeypatch):
    plain = podcasts._open
    secure = URL.replace("https://", "http://")
    with Session(client.engine) as session:
        session.get(PodcastShow, client.show_id).feed_url = secure
        session.commit()

    def moved(url):
        if url == secure:
            response = Response(feed(*TWO), "application/rss+xml", URL)
            response.permanent = True
            return response
        return plain(url)

    monkeypatch.setattr(podcasts, "_open", moved)
    client.post(f"/podcasts/shows/{client.show_id}/check")
    assert show(client).feed_url == URL and show(client).moved_at is None
    # Subscribing by an address that moves for good keeps the new one.
    assert podcasts.find_feed(secure)[0] == URL
