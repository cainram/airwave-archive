"""Tests for podcasts, step 2: downloading episodes and playing them
(app/podcast_downloads.py). No real internet: fetching is replaced."""

from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import podcast_downloads as downloads
from app import podcasts
from app.db import PodcastEpisode, PodcastShow, make_engine
from test_podcasts import TWO, Response, feed

MP3 = (b"\xff\xfb\x90\x64" + b"\x00" * 413) * 40     # a tiny silent MP3


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app.main as main
    pages = {"https://example.org/feed.xml": (feed(*TWO), "application/rss+xml"),
             "https://example.org/ep-1.mp3?x=1": (MP3, "audio/mpeg"),
             "https://example.org/ep-1.mp3": (MP3, "audio/mpeg"),
             "https://example.org/ep-2.mp3": (MP3, "audio/mpeg")}

    def fake_open(url):
        if url not in pages:
            import urllib.error
            raise urllib.error.URLError("no such host")
        body, kind = pages[url]
        if isinstance(body, int):
            import urllib.error
            raise urllib.error.HTTPError(url, body, "error", {}, None)
        return Response(body, kind, url)

    monkeypatch.setattr(podcasts, "_open", fake_open)
    monkeypatch.setattr(downloads, "_open", fake_open)
    monkeypatch.setattr(podcasts, "_picture", lambda url, art_dir: None)
    monkeypatch.setattr(downloads, "ROOM_TO_SPARE", 0)
    box = tmp_path / "podcasts"
    box.mkdir()
    monkeypatch.setattr(main, "PODCASTS_DIR", box)
    monkeypatch.setattr(main, "_engine", make_engine(tmp_path / "data" / "airwave.db"))
    client = TestClient(main.app)
    client.engine, client.box, client.pages = main._engine, box, pages
    location = client.post("/podcasts/add", data={"address": "https://example.org/feed.xml"},
                           follow_redirects=False).headers["location"]
    client.show_id = int(location.split("/")[3].split("?")[0])
    return client


def episodes(client) -> dict[str, PodcastEpisode]:
    with Session(client.engine) as session:
        rows = session.scalars(select(PodcastEpisode)).all()
        session.expunge_all()
    return {e.guid: e for e in rows}


def text(page: str) -> str:
    """A page's words, without its tags."""
    import html
    import re
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def run_downloads(client):
    while downloads.download_next(client.engine, client.box):
        pass


def test_the_show_asks_what_to_keep(client):
    page = " ".join(client.get(f"/podcasts/shows/{client.show_id}").text.split())
    assert "What should the app keep of this show?" in page
    assert "All 2 episodes" in page and "free" in page
    assert all(e.download_status is None for e in episodes(client).values())     # nothing yet


def test_keep_everything_downloads_every_episode(client):
    sent = client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"}, follow_redirects=False)
    assert sent.headers["location"].endswith("?queued=2")
    page = " ".join(client.get(sent.headers["location"]).text.split())
    assert "Starting to download 2 episodes" in page and "What should the app keep" not in page
    run_downloads(client)
    found = episodes(client)
    assert {e.download_status for e in found.values()} == {"done"}
    assert found["ep-2"].file_path == "The Test Hour/2026-12-20 - Second.mp3"
    assert found["ep-1"].file_path == "The Test Hour/2026-12-13 - First.mp3"
    assert found["ep-2"].original_name == "ep-2.mp3" and found["ep-2"].file_bytes == len(MP3)
    assert (client.box / "The Test Hour" / "2026-12-20 - Second.mp3").read_bytes() == MP3
    assert not list(client.box.glob("*/.downloading-*"))
    # Played in the app.
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert f'data-src="/podcasts/episodes/{found["ep-2"].id}/audio"' in page
    assert client.get(f"/podcasts/episodes/{found['ep-2'].id}/audio").content == MP3
    # Your place is remembered.
    assert client.post(f"/podcasts/listening/{found['ep-2'].id}", data={"file": "", "at": "75.5"}).status_code == 204
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert 'data-resume-at="75.5"' in page and "left" in page
    client.post(f"/podcasts/listening/{found['ep-2'].id}", data={"file": "", "at": "0", "finished": "1"})
    assert "✓ Played" in client.get(f"/podcasts/shows/{client.show_id}").text


def test_only_new_episodes_waits_for_new_ones(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "new"})
    assert all(e.download_status is None for e in episodes(client).values())
    client.pages["https://example.org/feed.xml"] = (feed(("Third", "ep-3", "Tue, 27 Dec 2026 05:00:00 GMT", "30:00", 3),
                                                         *TWO), "application/rss+xml")
    client.pages["https://example.org/ep-3.mp3"] = (MP3, "audio/mpeg")
    client.post(f"/podcasts/shows/{client.show_id}/check")
    found = episodes(client)
    assert found["ep-3"].download_status == "waiting" and found["ep-1"].download_status is None
    # One back episode, by hand.
    client.post(f"/podcasts/episodes/{found['ep-1'].id}/download")
    run_downloads(client)
    found = episodes(client)
    assert found["ep-3"].download_status == "done" and found["ep-1"].download_status == "done"
    assert found["ep-2"].download_status is None


def test_problems_are_kept_and_can_be_tried_again(client):
    client.pages["https://example.org/ep-2.mp3"] = (b"<html>not audio</html>", "text/html")
    client.pages["https://example.org/ep-1.mp3"] = (404, "")
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    run_downloads(client)
    found = episodes(client)
    assert found["ep-2"].download_status == "failed" and "isn't audio" in found["ep-2"].download_error
    assert found["ep-1"].download_error == "The show's server said no (error 404)."
    assert not list(client.box.rglob("*.mp3")) and not list(client.box.rglob(".downloading-*"))
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "Couldn't download it: The show's server said no (error 404)." in page and "Try again" in page
    client.pages["https://example.org/ep-1.mp3"] = (MP3, "audio/mpeg")
    client.post(f"/podcasts/episodes/{found['ep-1'].id}/retry")
    run_downloads(client)
    assert episodes(client)["ep-1"].download_status == "done"


def test_a_nearly_full_disk_pauses_downloading(client, monkeypatch):
    monkeypatch.setattr(downloads, "ROOM_TO_SPARE", 10**18)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    assert downloads.download_next(client.engine, client.box) is False
    assert downloads.paused.startswith("The disk is nearly full")
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "Downloading is paused: The disk is nearly full" in page
    assert {e.download_status for e in episodes(client).values()} == {"waiting"}   # still waiting


def test_a_missing_folder_says_how_to_fix_it(client):
    client.box.rmdir()
    page = " ".join(client.get(f"/podcasts/shows/{client.show_id}").text.split())
    assert "Episodes can't be downloaded yet" in page and "sudo chown 1000:1000 /srv/airwave/podcasts" in page


def test_stopping_and_a_restart(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{client.show_id}/stop-downloads")
    assert {e.download_status for e in episodes(client).values()} == {None}
    # A restart halfway: the episode waits again and the half file goes.
    with Session(client.engine) as session:
        e = session.scalars(select(PodcastEpisode)).first()
        e.download_status = "downloading"
        session.commit()
    (client.box / "The Test Hour").mkdir()
    (client.box / "The Test Hour" / ".downloading-1").write_bytes(b"half")
    downloads.recover(client.engine, client.box)
    assert "waiting" in {e.download_status for e in episodes(client).values()}
    assert not (client.box / "The Test Hour" / ".downloading-1").exists()


def test_unsubscribing_lists_and_deletes_the_files(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    run_downloads(client)
    page = " ".join(client.get(f"/podcasts/shows/{client.show_id}/remove").text.split())
    assert "2 downloaded episodes are deleted for good" in page
    assert "The Test Hour/2026-12-20 - Second.mp3" in page
    sent = client.post(f"/podcasts/shows/{client.show_id}/remove", follow_redirects=False)
    assert sent.status_code == 303
    assert list(client.box.iterdir()) == []            # the files and the emptied folder
    with Session(client.engine) as session:
        assert session.scalars(select(PodcastShow)).all() == []


def test_names_are_safe_and_never_reused(tmp_path):
    e = PodcastEpisode(title='What: a "show"? / Part 1', published_at=datetime(2026, 1, 2),
                       audio_url="https://x.org/a/b.m4a?token=1")
    assert downloads.file_name(e, downloads.suffix_for(e)) == "2026-01-02 - What a show Part 1.m4a"
    e.published_at = None
    assert downloads.file_name(e, ".mp3") == "Date unknown - What a show Part 1.mp3"
    (tmp_path / "x.mp3").write_bytes(b"")
    assert downloads.free_name(tmp_path, "x.mp3") == "x (2).mp3"
    assert downloads.suffix_for(PodcastEpisode(audio_url="https://x.org/stream", audio_type="audio/x-m4a")) == ".m4a"


def test_storage_has_archived_podcasts(tmp_path):
    from app import storage
    (tmp_path / "pods" / "Show").mkdir(parents=True)
    (tmp_path / "pods" / "Show" / "a.mp3").write_bytes(b"x" * 5000)
    disk = storage.measure({storage.PODCASTS: tmp_path / "pods"})[0]
    assert [(p.label, p.size) for p in disk.parts if p.key == "podcasts"] == [("Archived Podcasts", 5000)]


def test_the_page_keeps_up_by_itself(client):
    """Pressing Download answers with just that episode's row and the
    downloads box; the box then brings the row along as it changes."""
    second = episodes(client)["ep-2"]
    htmx = {"HX-Request": "true"}
    sent = client.post(f"/podcasts/episodes/{second.id}/download", headers=htmx)
    assert sent.status_code == 200
    assert f'<li class="podcast-episode" id="episode-{second.id}"' in sent.text
    assert "Waiting to download" in sent.text and 'class="button small-button"' in sent.text
    assert 'id="podcast-downloads"' in sent.text and 'hx-swap-oob="outerHTML"' in sent.text
    assert f'"watch": "{second.id}"' in sent.text
    # Still waiting: the box says it's starting, and sends no rows.
    box = client.get(f"/podcasts/shows/{client.show_id}/downloads", params={"watch": str(second.id)}).text
    assert "Starting to download 1 episode" in box and "episode-" not in box
    run_downloads(client)
    box = client.get(f"/podcasts/shows/{client.show_id}/downloads", params={"watch": str(second.id)}).text
    assert "Downloaded." in box and "every 2s" not in box                  # done: it stops asking
    assert f'id="episode-{second.id}" hx-swap-oob="outerHTML"' in box and "data-play" in box


def test_actions_are_buttons(client):
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert "link-button" not in page
    assert page.count('<button class="button small-button" type="submit">Download</button>') == 2
