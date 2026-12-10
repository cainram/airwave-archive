"""Tests for files from Old Time Radio Researchers' sets (app/otrr.py):
the details packed into their tags, and the inbox using them.
Run with:  pytest"""

import json

from mutagen.id3 import COMM, TALB, TCOM, TDRC, TIT1, TIT2, TPE1
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import otrr
from app.db import Episode, InboxItem
from test_inbox import client, items  # noqa: F401 (the fixture)
from test_scanner import add_tags, make_wav

TITLE = "Suspense 531221 531 'Twas The Night Before Christmas (132-44) 29051 29m53s"
COMPOSER = "Suspense_1953-12-21_TwasTheNightBeforeChristmas_wGreerGarson UPGRADE"


def read(title=TITLE, composer=COMPOSER, date="1953", comments=(), grouping=None):
    all_tags = [("TCOM", composer)] if composer else []
    all_tags += [(f"COMM:{desc}:eng", text) for desc, text in comments]
    if grouping:
        all_tags.append(("TIT1", grouping))
    return otrr.read({"title": title, "date": date}, all_tags)


def test_the_title_tag():
    found = read()
    assert (found.series, found.episode_number, found.title) == (
        "Suspense", "531", "'Twas The Night Before Christmas")
    assert found.date == (1953, 12, 21) and found.extra == {"cast": "Greer Garson"}
    assert read("Suspense 430803 052 A Friend to Alexander (128-44) 28548 30m06s").episode_number == "52"
    # The hour-long ones, and the Armed Forces' rebroadcasts.
    assert read("Suspense 480221 285 Beyond Reason (64-44) 28709 1 59m52s").title == "Beyond Reason"
    found = read("Suspense 570707 706 Alibi (128-44) 28812  30m03s AFRS")
    assert found.title == "Alibi" and found.extra["network"] == "AFRS"
    assert read(grouping="AFRTS").extra["network"] == "AFRTS"
    # Anything else isn't an OTRR file.
    assert read("Suspense 1943-05-13 - Donovan's Brain") is None
    assert not otrr.looks_like("'Twas The Night Before Christmas")


def test_the_date_is_never_guessed():
    # The century comes from the composer tag's date, or else the date tag's year.
    assert read(composer=None).date == (1953, 12, 21)
    assert read(composer="Suspense 53-12-21 Twas EQ RT").date == (1953, 12, 21)
    assert read(composer=None, date="").date == (None, None, None)          # 1953 or 2053?
    assert read(composer=None, date="1954").date == (None, None, None)      # they disagree
    assert read(composer="Suspense_1953-12-22_Twas_wGreerGarson").date == (None, None, None)
    assert read("Suspense 531321 531 Twas (132-44) 29051 29m53s", composer=None).date == (None, None, None)


def test_stars_are_spaced_not_spelled():
    assert otrr.spaced("EdwardGRobinson") == "Edward G. Robinson"
    assert otrr.spaced("MercedesMcCambridge") == "Mercedes McCambridge"
    assert otrr.spaced("MABarrett") == "M. A. Barrett"
    assert otrr.spaced("EdmondO'Brien") == "Edmond O'Brien"
    assert otrr.stars("ACaseOfIdentity_ wPBaer&MABarrett Upgrade-2") == "P. Baer & M. A. Barrett"
    assert otrr.stars("Backseat_Driver_wJim&MarionJordan UPGRADE") == "Jim & Marion Jordan"
    assert otrr.stars("AugustHeat_wRonaldColeman UPGRADE") == "Ronald Coleman"     # (as the tag spells it)
    assert otrr.stars("Shipment Of Mute Fate EQ RT") is None


def test_notes():
    found = read(composer="Suspense_1959-08-30_AMatterOfExecution_wPeterLazer_(AFRS) (returns to NY)",
                 comments=[("iTunNORM", " 00000DA6 00000DA6"), ("", "www.otrnow.com"),
                           ("ID3v1 Comment", "www.otrnow.com")])
    assert found.extra == {"cast": "Peter Lazer", "notes": "returns to NY"}
    found = read(comments=[("", "AFRTS#973 transcription disc by Doug Hopkinson")])
    assert found.extra["notes"] == "AFRTS#973 transcription disc by Doug Hopkinson"
    # The 30-letter copy older players keep is cut off: not used.
    assert "notes" not in read(comments=[("ID3v1 Comment", "Suspense Upgrades Encode Incre")]).extra


def otrr_file(client, name="Suspense 'Twas The Night Before Christmas.wav"):
    path = client.box / name
    make_wav(path, 1)
    add_tags(path, title=TIT2(encoding=3, text=TITLE), artist=TPE1(encoding=3, text="Main Folder - Network"),
             album=TALB(encoding=3, text="Suspense OTRR Set v2 - Main Folder - Network"),
             date=TDRC(encoding=3, text="1953"), composer=TCOM(encoding=3, text=COMPOSER + " (returns to NY)"),
             grouping=TIT1(encoding=3, text="AFRS"),
             levels=COMM(encoding=3, lang="eng", desc="iTunNORM", text=" 00000DA6 00000DA6"))
    return path


def test_the_inbox_reads_them(client):
    otrr_file(client)
    page = client.get("/inbox").text
    item, = items(client).values()
    assert (item.series, item.episode_number, item.title) == ("Suspense", "531", "'Twas The Night Before Christmas")
    assert (item.air_year, item.air_month, item.air_day) == (1953, 12, 21)
    assert item.extra == {"cast": "Greer Garson", "network": "AFRS", "notes": "returns to NY"}
    assert "Cast: Greer Garson" in page and "Main Folder" not in page and "00000DA6" not in page
    # Added to the library: the episode has them all.
    data = {f"{key}-{item.id}": value for key, value in (
        ("series", "Suspense"), ("episode_number", "531"), ("title", item.title), ("date", "1953-12-21"))}
    client.post("/inbox/add-all", data=data)
    import app.main as main
    with Session(main._engine) as session:
        episode = session.scalar(select(Episode))
        assert (episode.series, episode.title, episode.cast, episode.network, episode.notes) == (
            "Suspense", "'Twas The Night Before Christmas", "Greer Garson", "AFRS", "returns to NY")


def test_files_already_waiting_are_read_again_once(client):
    path = otrr_file(client)
    client.get("/inbox")
    import app.main as main
    with Session(main._engine) as session:
        # As the inbox left it before it knew OTRR's layout...
        item = session.scalar(select(InboxItem))
        item.series, item.title, item.episode_number, item.extra = "Main Folder - Network", TITLE, None, {}
        item.air_month = item.air_day = None
        other = InboxItem(name="typed.wav", size_bytes=1, added_at=item.added_at, kind="radio",
                          series="Main Folder - Network", title="My own title",
                          tags_json=json.dumps({"title": TITLE}))
        session.add(other)
        session.commit()
    make_wav(client.box / "typed.wav", 1)
    add_tags(client.box / "typed.wav", title=TIT2(encoding=3, text=TITLE))
    client.get("/inbox")
    found = items(client)
    item = found[path.name]
    assert (item.series, item.title, item.air_day) == ("Suspense", "'Twas The Night Before Christmas", 21)
    assert item.extra["cast"] == "Greer Garson"
    # A title the owner typed means hands off.
    assert (found["typed.wav"].series, found["typed.wav"].title) == ("Main Folder - Network", "My own title")
