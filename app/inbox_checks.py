"""Second looks at the files waiting in radio's inbox, for the page to point
out (never to change anything by itself):

- ``swapped``: a batch whose series and title came out the wrong way round.
  Some sets have each episode's name in the artist tag (which the app reads
  as the series) and the show's name in the title tag, so every card says
  series "Apache Peak", title "Tales of the Texas Rangers". The tell: many
  cards share one title, nearly every one has a different series, and each
  file's name has both in it.
- ``odd_dates``: in a series whose episode numbers and air dates run in step,
  the few episodes whose date breaks the line (a typo such as 1953 for
  1952), with what the neighbours say, for the person to look at.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date as Date

from app.filenames import date_text, parse_filename

# A batch needs this many cards to look swapped (two could be chance).
SWAP_AT_LEAST = 3
# The share of a swapped batch's series that differ ("Play for Keeps" can
# air twice).
SWAP_DIFFERENT = 0.8

# A series needs this many numbered, fully dated episodes for their order
# to mean anything, and this share of them in step for the rest to stand out.
LINE_AT_LEAST = 5
LINE_IN_STEP = 0.8


def _key(text: str | None) -> str:
    """Words only, case and punctuation aside: for comparing names."""
    return " ".join(re.findall(r"[^\W_]+", (text or "").casefold()))


def _title_key(text: str | None) -> str:
    """A title for comparing, without a number in brackets at the end
    ("Tales of the Texas Rangers (000)")."""
    return _key(re.sub(r"\s*[(\[]\s*#?\d{1,5}\s*[)\]]\s*$", "", text or ""))


@dataclass
class Swap:
    ids: list[int]          # the cards to swap
    series: str             # the series they'd all get (the shared title)
    examples: list[str]     # some of the titles they'd get


def swapped(items) -> Swap | None:
    """The biggest batch of waiting cards whose series and title look the
    wrong way round, or None."""
    by_title = defaultdict(list)
    for item in items:
        if item.title and item.series:
            by_title[_title_key(item.title)].append(item)
    best = None
    for key, group in by_title.items():
        if not key or len(group) < SWAP_AT_LEAST:
            continue
        if len({_key(i.series) for i in group}) < SWAP_DIFFERENT * len(group):
            continue
        # Each file's name has both names in it, so it isn't, say, the
        # cast in the artist tag (which wouldn't make a title).
        if not all(_key(i.series) in _key(i.name) and key in _key(i.name) for i in group):
            continue
        if best is None or len(group) > len(best):
            best = group
    if best is None:
        return None
    # The shared title as written most often, without "(000)" and the like.
    spelled = Counter(re.sub(r"\s*[(\[]\s*#?\d{1,5}\s*[)\]]\s*$", "", i.title).strip() for i in best)
    examples = sorted({i.series for i in best}, key=lambda s: next(
        (int(i.episode_number) for i in best if i.series == s and (i.episode_number or "").isdigit()), 10**9))
    return Swap(ids=[i.id for i in best], series=spelled.most_common(1)[0][0], examples=examples[:3])


def swap(item, series: str) -> None:
    """Swap one card's series and title (``series`` is the title as shared
    by the batch, tidied)."""
    item.series, item.title = series, item.series


@dataclass
class OddDate:
    id: int
    date: str                        # what the card says
    before: tuple | None = None      # (number, date) of the episode before it in the line
    after: tuple | None = None       # and the one after
    from_name: str | None = None     # the file name's date, if it's different and fits
    fits: bool = field(default=False)


def _full_date(item) -> Date | None:
    if item.air_year and item.air_month and item.air_day:
        try:
            return Date(item.air_year, item.air_month, item.air_day)
        except ValueError:
            return None
    return None


def _in_step(dates: list[Date]) -> list[int]:
    """The positions of the longest run of ``dates`` (in episode order) that
    never goes back in time; the others are the odd ones out."""
    # Longest non-decreasing subsequence, remembering the way back.
    tails, tail_at, back = [], [], [None] * len(dates)
    for i, d in enumerate(dates):
        lo, hi = 0, len(tails)
        while lo < hi:
            mid = (lo + hi) // 2
            if tails[mid] <= d:
                lo = mid + 1
            else:
                hi = mid
        back[i] = tail_at[lo - 1] if lo else None
        if lo == len(tails):
            tails.append(d)
            tail_at.append(i)
        else:
            tails[lo], tail_at[lo] = d, i
    run, i = [], tail_at[-1] if tail_at else None
    while i is not None:
        run.append(i)
        i = back[i]
    return run[::-1]


def odd_dates(items) -> dict[int, OddDate]:
    """For each series with a clear line of numbered, dated episodes, the
    cards whose date doesn't fit it, by card id."""
    by_series = defaultdict(list)
    for item in items:
        number = (item.episode_number or "").strip()
        when = _full_date(item)
        if item.series and number.isdigit() and when:
            by_series[_key(item.series)].append((int(number), when, item))
    odd = {}
    for episodes in by_series.values():
        if len(episodes) < LINE_AT_LEAST:
            continue
        episodes.sort(key=lambda e: (e[0], e[1]))
        run = _in_step([e[1] for e in episodes])
        if len(run) < LINE_IN_STEP * len(episodes) or len(run) == len(episodes):
            continue
        kept = set(run)
        for i, (number, when, item) in enumerate(episodes):
            if i in kept:
                continue
            before = next((episodes[j] for j in range(i - 1, -1, -1) if j in kept), None)
            after = next((episodes[j] for j in range(i + 1, len(episodes)) if j in kept), None)
            found = OddDate(id=item.id, date=when.isoformat(),
                            before=before and (before[0], before[1].isoformat()),
                            after=after and (after[0], after[1].isoformat()))
            # What the file name says, if it's a different full date that fits.
            guess = parse_filename(item.name)
            if guess and guess.year and guess.month and guess.day:
                try:
                    named = Date(guess.year, guess.month, guess.day)
                except ValueError:
                    named = None
                if named and named != when and (before is None or before[1] <= named) \
                        and (after is None or named <= after[1]):
                    found.from_name = date_text(guess.year, guess.month, guess.day)
            odd[item.id] = found
    return odd
