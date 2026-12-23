"""Tests for private feeds of podcasts (app/podcastfeeds.py): making one
from a show, publishing it, what podcast apps read (downloaded episodes,
real dates, the show's own ids), the files, and what happens when the
show is unsubscribed."""

import re
import xml.etree.ElementTree as ET

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Feed, PodcastEpisode
from test_podcast_downloads import client, episodes, run_downloads, text  # noqa: F401

IT = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"


def make_feed(client, **choices) -> int:
    data = {"title": "The Test Hour", "release": "all", **choices}
    r = client.post(f"/podcasts/shows/{client.show_id}/feed", data=data, follow_redirects=False)
    assert r.status_code == 303 and "made=1" in r.headers["location"]
    return int(r.headers["location"].split("/")[3].split("?")[0])


def token(client, feed_id) -> str:
    with Session(client.engine) as session:
        return session.get(Feed, feed_id).token


def publish(client, feed_id):
    client.post(f"/feeds/{feed_id}/publish", data={"published": "1"})


def read(client, feed_id) -> ET.Element:
    r = client.get(f"/feeds/{token(client, feed_id)}/feed.xml")
    assert r.status_code == 200
    return ET.fromstring(r.content).find("channel")


def test_the_show_offers_a_feed_then_links_to_it(client):
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert "Make a podcast feed…" in page
    feed_id = make_feed(client)
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert "Its podcast feed" in page and f'href="/podcasts/feeds/{feed_id}"' in page
    again = client.get(f"/podcasts/shows/{client.show_id}/feed", follow_redirects=False)
    assert again.headers["location"] == f"/podcasts/feeds/{feed_id}"      # only one


def test_a_new_feed_is_a_draft(client):
    feed_id = make_feed(client)
    page = text(client.get(f"/podcasts/feeds/{feed_id}?made=1").text)
    assert "Feed made. It's a draft" in page and "The Test Hour" in page
    assert "No episodes yet. Episodes join as the app downloads them." in page
    assert "2 episodes of the show aren't downloaded" in page
    assert client.get(f"/feeds/{token(client, feed_id)}/feed.xml").status_code == 404
    listing = text(client.get("/podcasts/feeds").text)
    assert "The Test Hour Draft 0 downloaded episodes" in listing


def test_radios_feeds_page_doesnt_list_it(client):
    make_feed(client)
    assert "The Test Hour" not in text(client.get("/feeds").text)


def test_podcast_apps_read_the_downloaded_episodes(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    run_downloads(client)
    feed_id = make_feed(client)
    publish(client, feed_id)
    channel = read(client, feed_id)
    assert channel.findtext("title") == "The Test Hour"
    assert channel.findtext(IT + "author") == "Pat Example"
    assert channel.findtext(IT + "type") == "serial" and channel.findtext(IT + "block") == "Yes"
    items = channel.findall("item")
    assert [i.findtext("title") for i in items] == ["First", "Second"]          # oldest first
    assert [i.findtext("guid") for i in items] == ["ep-1", "ep-2"]              # the show's own ids
    items = items[::-1]
    assert items[0].findtext("pubDate") == "Sun, 20 Dec 2026 05:00:00 +0000"   # its real date
    assert "Notes for Second." in items[0].findtext("description")
    assert "First released" not in items[0].findtext("description")
    assert items[0].findtext(IT + "episode") == "2"
    url = items[0].find("enclosure").get("url")
    assert re.search(r"/feeds/[\w-]+/podcast/\d+\.mp3$", url)
    audio = client.get(url.replace("http://testserver", ""))
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"


def test_only_downloaded_episodes_are_in_it(client):
    e = episodes(client)["ep-1"]
    client.post(f"/podcasts/episodes/{e.id}/download")
    run_downloads(client)
    feed_id = make_feed(client)
    publish(client, feed_id)
    assert [i.findtext("title") for i in read(client, feed_id).findall("item")] == ["First"]
    page = text(client.get(f"/podcasts/feeds/{feed_id}").text)
    assert "Published" in page and "1 episode" in page and "Add it on your iPhone" in page


def test_episodes_the_show_dropped_stay(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    run_downloads(client)
    with Session(client.engine) as session:
        for e in session.scalars(select(PodcastEpisode)):
            e.in_feed = False
        session.commit()
    feed_id = make_feed(client)
    publish(client, feed_id)
    assert len(read(client, feed_id).findall("item")) == 2


def test_files_of_other_shows_or_not_downloaded_arent_served(client):
    eps = episodes(client)
    client.post(f"/podcasts/episodes/{eps['ep-1'].id}/download")
    run_downloads(client)
    feed_id = make_feed(client)
    publish(client, feed_id)
    t = token(client, feed_id)
    assert client.get(f"/feeds/{t}/podcast/{eps['ep-2'].id}.mp3").status_code == 404   # not downloaded
    assert client.get(f"/feeds/{t}/podcast/../x.mp3").status_code == 404
    assert client.get(f"/feeds/wrong/podcast/{eps['ep-1'].id}.mp3").status_code == 404
    client.post(f"/feeds/{feed_id}/publish", data={"published": "0"})                  # a draft again
    assert client.get(f"/feeds/{t}/podcast/{eps['ep-1'].id}.mp3").status_code == 404


def test_deleting_the_feed_keeps_the_show(client):
    feed_id = make_feed(client)
    page = text(client.get(f"/feeds/{feed_id}/delete").text)
    assert "The show isn't touched" in page
    r = client.post(f"/feeds/{feed_id}/delete", data={"confirm": "yes"}, follow_redirects=False)
    assert r.headers["location"] == "/podcasts/feeds?deleted=1"
    assert client.get(f"/podcasts/shows/{client.show_id}").status_code == 200


def test_unsubscribing_deletes_the_feed_and_says_so(client):
    feed_id = make_feed(client)
    assert "Its podcast feed is deleted too" in text(client.get(f"/podcasts/shows/{client.show_id}/remove").text)
    client.post(f"/podcasts/shows/{client.show_id}/remove")
    with Session(client.engine) as session:
        assert session.get(Feed, feed_id) is None


def test_old_feed_pages_go_to_podcasts(client):
    feed_id = make_feed(client)
    r = client.get(f"/feeds/{feed_id}", follow_redirects=False)
    assert r.headers["location"] == f"/podcasts/feeds/{feed_id}"
    assert client.get(f"/audiobooks/feeds/{feed_id}").status_code == 404


def test_the_phone_lists_only_published_feeds(client):
    feed_id = make_feed(client)
    phone = {"user-agent": "iPhone Mobile"}
    assert "No podcast feeds yet" in text(client.get("/podcasts/feeds", headers=phone).text)
    publish(client, feed_id)
    assert "The Test Hour" in text(client.get("/podcasts/feeds", headers=phone).text)


# ------------------------------------------------------------- the schedule

def downloaded(client):
    client.post(f"/podcasts/shows/{client.show_id}/keep", data={"keep": "all"})
    run_downloads(client)


def titles(client, feed_id) -> list[str]:
    return [i.findtext("title") for i in read(client, feed_id).findall("item")]


def test_the_form_starts_rolling_oldest_first_with_the_shows_name(client):
    downloaded(client)
    page = client.get(f"/podcasts/shows/{client.show_id}/feed").text
    assert 'value="The Test Hour"' in page and "A private podcast feed of" in page
    assert 'name="release" value="rolling" checked' in page
    assert 'name="order" value="oldest" checked' in page
    assert "Starts with" in text(page) and "the 1st of 2, First" in text(page)
    assert 'hx-vals=\'{"show": "' in page


def test_a_rolling_feed_lets_out_the_oldest_first(client):
    downloaded(client)
    feed_id = make_feed(client, release="rolling", roll_every="day", roll_start="1")
    publish(client, feed_id)
    assert titles(client, feed_id) == ["First"]
    item = read(client, feed_id).find("item")
    assert "First released December 13, 2026." in item.findtext("description")   # its own date, in the notes
    page = text(client.get(f"/podcasts/feeds/{feed_id}").text)
    assert "1 of 2 out" in page and "Next: Second" in page and "Release more now" in page
    assert "New episodes of the show wait their turn at the end" in page


def test_episodes_not_out_yet_arent_sent(client):
    downloaded(client)
    feed_id = make_feed(client, release="rolling", roll_every="demand", roll_start="1")
    publish(client, feed_id)
    second = episodes(client)["ep-2"]
    assert client.get(f"/feeds/{token(client, feed_id)}/podcast/{second.id}.mp3").status_code == 404


def test_release_more_now_pause_and_everything(client):
    downloaded(client)
    feed_id = make_feed(client, release="rolling", roll_every="day", roll_start="0")
    publish(client, feed_id)
    assert titles(client, feed_id) == []
    r = client.post(f"/feeds/{feed_id}/release", data={"count": "1"})
    assert "1 more episode came out" in text(r.text)                   # (the query survives the redirect)
    assert titles(client, feed_id) == ["First"]
    assert "Paused" in text(client.post(f"/feeds/{feed_id}/pause", data={"paused": "1"}).text)
    r = client.post(f"/feeds/{feed_id}/all-at-once", data={"confirm": "yes"})
    assert "It's an ordinary feed now" in text(r.text)
    assert sorted(titles(client, feed_id)) == ["First", "Second"]


def test_newest_first_rolls_from_the_newest(client):
    downloaded(client)
    feed_id = make_feed(client, release="rolling", roll_every="day", roll_start="1", order="newest")
    publish(client, feed_id)
    assert titles(client, feed_id) == ["Second"]
    assert read(client, feed_id).findtext(IT + "type") == "episodic"


def test_skipping_the_first_ones(client):
    downloaded(client)
    r = client.post("/feeds/skip-preview", data={"show": str(client.show_id), "roll_skip": "1"})
    assert "the 2nd of 2" in text(r.text) and "Second" in text(r.text)
    feed_id = make_feed(client, release="rolling", roll_every="day", roll_start="1", roll_skip="1")
    publish(client, feed_id)
    assert titles(client, feed_id) == ["Second"]
    assert "1 skipped episode" in text(client.get(f"/podcasts/feeds/{feed_id}").text)


def test_an_episode_downloaded_later_waits_its_turn(client):
    eps = episodes(client)
    client.post(f"/podcasts/episodes/{eps['ep-1'].id}/download")
    run_downloads(client)
    feed_id = make_feed(client, release="rolling", roll_every="demand", roll_start="1")
    publish(client, feed_id)
    assert titles(client, feed_id) == ["First"]
    page = text(client.get(f"/podcasts/feeds/{feed_id}").text)
    assert "1 episode of the show isn't downloaded" in page and "Download it" in page
    client.post(f"/podcasts/episodes/{eps['ep-2'].id}/download")
    run_downloads(client)
    assert titles(client, feed_id) == ["First"]                         # not out by itself
    assert "Next: Second" in text(client.get(f"/podcasts/feeds/{feed_id}").text)


def test_editing_the_details(client):
    downloaded(client)
    feed_id = make_feed(client)
    page = client.get(f"/feeds/{feed_id}/edit").text
    assert 'value="The Test Hour"' in page and "Left empty: the show's own" in page
    assert 'href="/podcasts/feeds/' in page
    r = client.post(f"/feeds/{feed_id}/edit", data={"title": "Test Hour Rewind", "description": "Again.",
                                                    "author": "Me", "order": "newest", "release": "all"})
    assert r.status_code == 200 and "Test Hour Rewind" in text(r.text)
    channel = read_draft(client, feed_id)
    assert channel.findtext("title") == "Test Hour Rewind" and channel.findtext("description") == "Again."
    assert channel.findtext(IT + "author") == "Me"
    assert [i.findtext("title") for i in channel.findall("item")] == ["Second", "First"]


def read_draft(client, feed_id):
    publish(client, feed_id)
    return read(client, feed_id)


def test_the_picture_page_is_podcasts(client):
    feed_id = make_feed(client)
    page = client.get(f"/feeds/{feed_id}/picture").text
    assert "the show keeps its own" in text(page) and f'href="/podcasts/feeds/{feed_id}"' in page


def test_the_form_needs_a_name(client):
    r = client.post(f"/podcasts/shows/{client.show_id}/feed", data={"title": "", "release": "all"})
    assert r.status_code == 400 and "Give the podcast a name" in text(r.text)
