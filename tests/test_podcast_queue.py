"""Tests for the podcast download queue's order, and what the pages say
about it: asked-for and new episodes first, then back catalogues one
show at a time; each show's box says where it stands."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import podcast_downloads as downloads
from app.db import PodcastEpisode
from test_podcast_downloads import MP3, client, episodes, run_downloads, text  # noqa: F401
from test_podcasts import feed

OTHER = "https://example.org/other.xml"
NEWER = [("Other 2", "b-2", "Fri, 23 Dec 2026 05:00:00 GMT", "30:00", 2),
         ("Other 1", "b-1", "Thu, 22 Dec 2026 05:00:00 GMT", "30:00", 1)]


def add_other(client) -> int:
    client.pages[OTHER] = (feed(*NEWER).replace(b"<title>The Test Hour</title>", b"<title>Other Show</title>"),
                           "application/rss+xml")
    for guid in ("b-1", "b-2"):
        client.pages[f"https://example.org/{guid}.mp3"] = (MP3, "audio/mpeg")
    location = client.post("/podcasts/add", data={"address": OTHER}, follow_redirects=False).headers["location"]
    return int(location.split("/")[3].split("?")[0])


def order(client) -> list[str]:
    with Session(client.engine) as session:
        return [e.guid for e in downloads.line(session)]


def test_back_catalogues_go_one_show_at_a_time(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{other}/keep", data={"keep": "all"})
    # The other show's episodes are newer, but it was chosen second.
    assert order(client) == ["ep-2", "ep-1", "b-2", "b-1"]


def test_asked_for_and_new_episodes_go_first(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    b1 = episodes(client)["b-1"]
    client.post(f"/podcasts/episodes/{b1.id}/download")
    assert order(client) == ["b-1", "ep-2", "ep-1"]
    with Session(client.engine) as session:                      # a check finds a new one
        new = session.scalar(select(PodcastEpisode).where(PodcastEpisode.guid == "b-2"))
        downloads.queue([new], front=True)
        session.commit()
    assert order(client) == ["b-1", "b-2", "ep-2", "ep-1"]


def test_a_show_waiting_its_turn_says_so(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{other}/keep", data={"keep": "all"})
    with Session(client.engine) as session:                      # the first show is downloading
        session.scalar(select(PodcastEpisode).where(PodcastEpisode.guid == "ep-2")).download_status = "downloading"
        session.commit()
    page = text(client.get(f"/podcasts/shows/{other}").text)
    assert "2 episodes waiting" in page and "Ahead of them: The Test Hour (2 episodes)" in page
    assert "See what's downloading" in page and "Getting ready" not in page
    mine = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "Downloading “Second”" in mine and "Then 1 more from this show" in mine
    home = client.get("/podcasts/shows").text
    assert "Downloading 1 episode" in text(home) and "“Second” · The Test Hour" in text(home)
    assert "3 episodes waiting from 2 shows" in text(home)
    assert ">Downloading</span>" in home and ">Waiting to download</span>" in home


def test_the_home_box_keeps_up(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    box = client.get("/podcasts/downloads?page=shows").text
    assert 'hx-trigger="every 2s"' in box and f'id="show-state-{client.show_id}"' in box
    run_downloads(client)
    box = client.get("/podcasts/downloads?page=shows").text
    assert "All downloads finished." in box and "every 2s" not in box
    assert f'<span id="show-state-{client.show_id}" class="tile-genres small" hx-swap-oob="outerHTML"></span>' in box


def test_pausing_holds_everything_and_new_episodes_still_go_first(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    with Session(client.engine) as session:
        session.scalar(select(PodcastEpisode).where(PodcastEpisode.guid == "ep-2")).download_status = "downloading"
        session.commit()
    home = text(client.get("/podcasts").text)
    assert "Pause downloading" in home
    client.post("/podcasts/downloads/pause", data={"back": "/podcasts"})
    assert episodes(client)["ep-2"].download_status == "waiting"          # stopped, back in its place
    assert downloads.download_next(client.engine, client.box) is False      # nothing downloads
    with Session(client.engine) as session:                                 # a check finds a new one
        downloads.queue([session.scalar(select(PodcastEpisode).where(PodcastEpisode.guid == "b-2"))], front=True)
        session.commit()
    home = client.get("/podcasts/shows").text
    assert "Downloading is paused. 1 new episode and 2 others waiting from 2 shows" in text(home)
    assert "Resume downloading" in home and ">Downloads paused</span>" in home
    show = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "Downloading is paused. 2 episodes of this show waiting" in show and "Resume downloading" in show
    client.post("/podcasts/downloads/resume", data={"back": "/podcasts"})
    assert order(client)[0] == "b-2"
    run_downloads(client)
    assert all(episodes(client)[g].download_status == "done" for g in ("b-2", "ep-2", "ep-1"))


def test_a_stopped_show_offers_to_carry_on(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{client.show_id}/stop-downloads")
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "Stopped. 2 episodes aren't downloaded yet" in page and "at the end of the line" in page
    client.post(f"/podcasts/shows/{client.show_id}/download-all")
    assert order(client) == ["ep-2", "ep-1"]


def test_the_count_of_downloaded_episodes(client):
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "downloaded" not in page.split("Checked")[0][-60:]                # nothing yet: not said
    first = episodes(client)["ep-1"]
    client.post(f"/podcasts/episodes/{first.id}/download")
    run_downloads(client)
    assert "1 of 2 downloaded (" in text(client.get(f"/podcasts/shows/{client.show_id}").text)
    client.post(f"/podcasts/shows/{client.show_id}/download-all")
    run_downloads(client)
    assert "All 2 downloaded (" in text(client.get(f"/podcasts/shows/{client.show_id}").text)
    with Session(client.engine) as session:                                 # the feed drops one
        session.scalar(select(PodcastEpisode).where(PodcastEpisode.guid == "ep-1")).in_feed = False
        session.commit()
    page = text(client.get(f"/podcasts/shows/{client.show_id}").text)
    assert "1 of 1 downloaded, plus 1 the feed no longer lists (" not in page
    assert "All 1 downloaded, plus 1 the feed no longer lists (" in page


THIRD_SHOW = "https://example.org/third.xml"


def test_two_at_once_one_per_show(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{other}/keep", data={"keep": "all"})
    claimed = [downloads._claim(client.engine, client.box) for _ in range(3)]
    got = {e.guid for e in episodes(client).values() if e.download_status == "downloading"}
    assert claimed[2] is None and got == {"ep-2", "b-2"}            # 2 at once, one from each show
    home = client.get("/podcasts/shows").text
    assert "Downloading 2 episodes at once" in text(home)
    assert "“Second” · The Test Hour" in text(home) and "“Other 2” · Other Show" in text(home)
    assert text(home).count(">Downloading</span>") == 0 and home.count(">Downloading</span>") == 2
    page = text(client.get(f"/podcasts/shows/{other}").text)
    assert "Downloading “Other 2”" in page


def test_one_at_a_time_when_chosen(client):
    other = add_other(client)
    sent = client.post("/settings/podcasts", data={"check_hours": "6", "at_once": "1"}, follow_redirects=False)
    assert sent.status_code == 303
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{other}/keep", data={"keep": "all"})
    assert downloads._claim(client.engine, client.box) is not None
    assert downloads._claim(client.engine, client.box) is None
    page = text(client.get(f"/podcasts/shows/{other}").text)
    assert "Their turn comes after The Test Hour" in page
    assert client.post("/settings/podcasts", data={"check_hours": "6", "at_once": "9"}).status_code == 400


def test_the_settings_page_offers_downloads_at_once(client):
    page = text(client.get("/settings").text)
    assert "Downloads at once" in page and "2 (default)" in page


def test_a_waiting_show_with_two_at_once(client):
    other = add_other(client)
    client.pages[THIRD_SHOW] = (feed(*NEWER).replace(b"<title>The Test Hour</title>", b"<title>Third Show</title>")
                                .replace(b"b-", b"c-"), "application/rss+xml")
    location = client.post("/podcasts/add", data={"address": THIRD_SHOW}, follow_redirects=False).headers["location"]
    third = int(location.split("/")[3].split("?")[0])
    for show_id in (client.show_id, other, third):
        client.post(f"/podcasts/shows/{show_id}/keep", data={"keep": "all"})
    downloads._claim(client.engine, client.box)
    downloads._claim(client.engine, client.box)
    page = text(client.get(f"/podcasts/shows/{third}").text)
    assert "Ahead of them: The Test Hour and Other Show (4 episodes). Downloads go 2 at a time, one per show." in page


def test_the_home_box_has_a_line_per_show_in_line(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    home = client.get("/podcasts").text
    assert home.count('download-line') == 1                     # one show: one line (of 2 at once)
    client.post(f"/podcasts/shows/{other}/keep", data={"keep": "all"})
    assert client.get("/podcasts").text.count('download-line') == 2
    # Between two episodes of a show, it keeps its line.
    downloads._claim(client.engine, client.box)
    assert client.get("/podcasts").text.count('download-line') == 2
    client.post(f"/podcasts/shows/{other}/stop-downloads")
    assert client.get("/podcasts").text.count('download-line') == 1


def test_the_home_box_while_paused_keeps_its_lines(client):
    other = add_other(client)
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    client.post(f"/podcasts/shows/{other}/keep", data={"keep": "all"})
    going = client.get("/podcasts").text
    client.post("/podcasts/downloads/pause", data={"back": "/podcasts"})
    paused = client.get("/podcasts")
    assert paused.status_code == 200 and "Downloading is paused." in paused.text
    box = lambda page: page[page.index('id="podcasts-overall"'):page.index("</div>\n</div>", page.index('id="podcasts-overall"'))]
    assert box(going).count("<p") == box(paused.text).count("<p")      # the same number of lines
