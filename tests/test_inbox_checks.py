"""Tests for the inbox's second looks (app/inbox_checks.py): a batch with
series and title the wrong way round, and air dates out of line."""

from types import SimpleNamespace

from mutagen.id3 import TIT2, TPE1

from app.filenames import clean_title_and_number
from app.inbox_checks import odd_dates, swapped
from test_inbox import client, items  # noqa: F401  (the fixture)
from test_scanner import add_tags, make_wav


def card(id, name, series, title, number=None, date=None):
    y, m, d = date or (None, None, None)
    return SimpleNamespace(id=id, name=name, series=series, title=title, episode_number=number,
                           air_year=y, air_month=m, air_day=d)


RANGERS = [(3, "Apache Peak", (1950, 7, 22)), (4, "The Trigger Man", (1950, 7, 29)),
           (5, "Quicksilver", (1950, 8, 5)), (6, "The Broken Spur", (1950, 8, 12))]


def rangers_cards():
    cards = [card(n, f"Tales of the Texas Rangers {y}-{m:02d}-{d:02d} ({n:02d}) {t}.mp3", t,
                  "Tales of the Texas Rangers", str(n), (y, m, d)) for n, t, (y, m, d) in RANGERS]
    # The audition's title kept its "(000)" (before that was taken off).
    cards.append(card(0, "Tales of the Texas Rangers 1950-04-13 (00) Just a Number (Audition).mp3",
                      "Just a Number (Audition)", "Tales of the Texas Rangers (000)"))
    return cards


def test_a_swapped_batch_is_spotted():
    found = swapped(rangers_cards())
    assert found.series == "Tales of the Texas Rangers"
    assert sorted(found.ids) == [0, 3, 4, 5, 6]
    assert found.examples == ["Apache Peak", "The Trigger Man", "Quicksilver"]   # in episode order


def test_a_real_series_is_not_swapped():
    real = [card(n, f"Suspense {t}.mp3", "Suspense", t) for n, t in enumerate(["A", "B", "C", "D"])]
    assert swapped(real) is None
    # The cast in the artist tag, the show in the title: the names don't
    # have the cast in them, so it isn't a swap.
    cast = [card(n, f"Suspense {n}.mp3", actor, "Suspense")
            for n, actor in enumerate(["Orson Welles", "Agnes Moorehead", "Cary Grant"])]
    assert swapped(cast) is None
    assert swapped(rangers_cards()[:2]) is None       # two could be chance


def test_a_zero_episode_number_comes_off_the_title():
    title, date, number = clean_title_and_number("Tales of the Texas Rangers (000) 1950-04-13", ("Just a Number",))
    assert (title, date, number) == ("Tales of the Texas Rangers", (1950, 4, 13), None)


def line(dates, odd_name=None):
    cards = []
    for n, (y, m, d) in enumerate(dates, start=1):
        name = odd_name if odd_name and n == 3 else f"Show {y}-{m:02d}-{d:02d} ({n}) T{n}.mp3"
        cards.append(card(n, name, "Show", f"T{n}", str(n), (y, m, d)))
    return cards


def test_a_date_out_of_line_is_pointed_out():
    dates = [(1952, 6, 29), (1952, 7, 6), (1953, 7, 13), (1952, 7, 20), (1952, 7, 27), (1952, 8, 3)]
    odd = odd_dates(line(dates, odd_name="Show 1952-07-13 (3) T3.mp3"))
    assert list(odd) == [3]
    assert odd[3].date == "1953-07-13"
    assert odd[3].before == (2, "1952-07-06") and odd[3].after == (4, "1952-07-20")
    assert odd[3].from_name == "1952-07-13"
    # Without a file name that says otherwise, it's still pointed out.
    assert odd_dates(line(dates))[3].from_name is None


def test_dates_in_order_or_all_over_say_nothing():
    in_order = [(1950, 1, d) for d in range(1, 8)]
    assert odd_dates(line(in_order)) == {}
    jumbled = [(1950, 1, 5), (1950, 1, 2), (1950, 1, 7), (1950, 1, 1), (1950, 1, 3), (1950, 1, 6)]
    assert odd_dates(line(jumbled)) == {}             # no line to break
    assert odd_dates(line(in_order[:4])) == {}        # too few to tell


def test_the_inbox_offers_the_swap(client):  # noqa: F811
    for n, t, (y, m, d) in RANGERS:
        path = client.box / f"Tales of the Texas Rangers {y}-{m:02d}-{d:02d} ({n:02d}) {t}.wav"
        make_wav(path, 1)
        add_tags(path, artist=TPE1(encoding=3, text=t),
                 title=TIT2(encoding=3, text=f"Tales of the Texas Rangers ({n:03d}) {y}-{m:02d}-{d:02d}"))
    page = " ".join(client.get("/inbox").text.split())
    assert "look like their series and title are the wrong way round" in page
    assert "different names" not in page              # the swap notice says it instead
    before = items(client)
    assert {i.title for i in before.values()} == {"Tales of the Texas Rangers"}
    ids = [i.id for i in before.values()]
    sent = client.post("/inbox/swap", data={"swap_ids": [str(i) for i in ids]}, follow_redirects=False)
    assert sent.status_code == 303
    after = items(client)
    assert {i.series for i in after.values()} == {"Tales of the Texas Rangers"}
    assert sorted(i.title for i in after.values()) == sorted(t for _n, t, _d in RANGERS)
    assert {i.episode_number for i in after.values()} == {"3", "4", "5", "6"}   # untouched
    page = " ".join(client.get(sent.headers["location"]).text.split())
    assert "Swapped the series and title on 4 files" in page
    assert "wrong way round" not in page
    assert list(client.lib.iterdir()) == []           # the library is untouched
