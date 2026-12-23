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


def make_feed(client) -> int:
    r = client.post(f"/podcasts/shows/{client.show_id}/feed", follow_redirects=False)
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
    assert "Make a podcast feed" in page
    feed_id = make_feed(client)
    page = client.get(f"/podcasts/shows/{client.show_id}").text
    assert "Its podcast feed" in page and f'href="/podcasts/feeds/{feed_id}"' in page
    again = client.post(f"/podcasts/shows/{client.show_id}/feed", follow_redirects=False)
    assert again.headers["location"] == f"/podcasts/feeds/{feed_id}"      # only one


def test_a_new_feed_is_a_draft(client):
    feed_id = make_feed(client)
    page = text(client.get(f"/podcasts/feeds/{feed_id}?made=1").text)
    assert "Feed made. It's a draft" in page and "The Test Hour" in page
    assert "Nothing of this show is downloaded yet" in page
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
    assert channel.findtext(IT + "type") == "episodic" and channel.findtext(IT + "block") == "Yes"
    items = channel.findall("item")
    assert [i.findtext("title") for i in items] == ["Second", "First"]          # newest first
    assert [i.findtext("guid") for i in items] == ["ep-2", "ep-1"]              # the show's own ids
    assert items[0].findtext("pubDate") == "Sun, 20 Dec 2026 05:00:00 +0000"   # its real date
    assert "Notes for Second." in items[0].findtext("description")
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
