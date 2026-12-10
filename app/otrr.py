"""Files from the Old Time Radio Researchers' sets (OTRR): reading the
details packed into their tags.

An OTRR file's title tag holds everything on one line:

    Suspense 531221 531 'Twas The Night Before Christmas (132-44) 29051 29m53s
    series   date   no. title                           (quality) size length

(the date is year-month-day, two digits each; some end "AFRS" or "AFRTS",
the Armed Forces Radio Service's rebroadcast). Most also say it again in
the composer tag, with the full year, the stars ("w" for "with") and the
transfer's notes:

    Suspense_1953-12-21_TwasTheNightBeforeChristmas_wGreerGarson UPGRADE

Names are spaced as the tags spell them, never corrected. A full date is
used only when a second tag confirms the century (the composer's date, or
the date tag's year): dates are never guessed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TITLE = re.compile(
    r"^(?P<series>.+?)\s+(?P<date>\d{6})\s+(?P<number>\d{1,4})\s+(?P<title>.+?)\s*"
    r"\(\d{2,3}-\d{2}\)\s+\d+(?:\s+\d+)?\s+\d+m\d\ds\s*(?P<service>AFRS|AFRTS)?\s*$")
COMPOSER = re.compile(r"^(?P<series>.+?)[_ ](?P<date>(?:\d{2}|\d{4})-\d{2}-\d{2})[_ ](?P<rest>.*)$")
STARS = re.compile(r"_\s?w([A-Z][^\s_()]*)")
REMARK = re.compile(r"\(([^()]+)\)")
SERVICES = ("AFRS", "AFRTS")
WEB = re.compile(r"(?:https?://|www\.)\S+|\S+\.(?:com|org|net)\b", re.I)

# Where the composer and grouping tags live in each tag format.
COMPOSER_KEYS = ("TCOM", "\xa9wrt", "composer", "WM/Composer")
GROUPING_KEYS = ("TIT1", "GRP1", "\xa9grp", "grouping", "WM/ContentGroupDescription")


@dataclass
class Found:
    """What an OTRR file's tags say."""
    series: str
    episode_number: str
    title: str
    date: tuple[int | None, int | None, int | None]
    extra: dict = field(default_factory=dict)    # network, cast, notes


def tag(all_tags: list[tuple[str, str]], keys: tuple[str, ...]) -> str | None:
    """The first tag of ``all_tags`` (as the scanner lists them) named one of ``keys``."""
    wanted = {k.lower() for k in keys}
    return next((value for key, value in all_tags if key.split(":")[0].lower() in wanted), None)


def looks_like(title: str | None) -> bool:
    """Whether a title tag is laid out the OTRR way."""
    return bool(title and TITLE.match(title.strip()))


def spaced(name: str) -> str:
    """A name written without spaces, spaced where its capitals are:
    "EdwardGRobinson" -> "Edward G. Robinson", "MercedesMcCambridge" ->
    "Mercedes McCambridge". Spelling is left as it is."""
    words = re.findall(r"[A-Z][a-z'’.-]*|[a-z'’.-]+|\d+", name)
    joined: list[str] = []
    for word in words:
        if joined and joined[-1] in ("Mc", "Mac", "O'", "O’"):
            joined[-1] += word
        else:
            joined.append(word)
    return " ".join(w + "." if len(w) == 1 and w.isupper() else w for w in joined)


def stars(rest: str) -> str | None:
    """The stars named in the composer tag's last part: "wDaneClark&HowardDuff"
    -> "Dane Clark & Howard Duff"."""
    found = STARS.search(rest)
    if not found:
        return None
    names = [spaced(n) for n in found.group(1).split("&") if n]
    return " & ".join(n for n in names if n) or None


def full_comment(tags: dict[str, str], all_tags: list[tuple[str, str]]) -> str | None:
    """The file's comment, but not the short copy older players keep
    (ID3v1, cut off at 30 letters: "Suspense Upgrades Encode Incre")."""
    found = [(key.split(":")[1], value) for key, value in all_tags if key.startswith("COMM:")]
    if not found:
        return tags.get("comment")
    return next((value for desc, value in found
                 if desc != "ID3v1 Comment" and not desc.startswith("iTun")), None)


def notes(rest: str, comment: str | None) -> str | None:
    """The comment tag (without web addresses) and remarks in brackets
    in the composer tag ("returns to NY"), but not ones that only name
    the Armed Forces service (that's the network). Collectors' shorthand
    ("UPGRADE-2", "EQ RT") is left out."""
    kept = []
    text = WEB.sub("", comment or "").strip(" -–·,;")
    if text:
        kept.append(text)
    for remark in REMARK.findall(rest):
        remark = remark.strip()
        if remark and not remark.upper().startswith(SERVICES):
            kept.append(remark)
    return "\n".join(kept) or None


def _date(short: str, composer_date: str | None, tag_year: int | None):
    """The full date from the title's six digits, once the century is
    confirmed by the composer tag's date (which must agree) or the date
    tag's year. Otherwise none."""
    yy, month, day = int(short[:2]), int(short[2:4]), int(short[4:])
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    year = None
    if composer_date:
        parts = composer_date.split("-")
        if (int(parts[0]) % 100, int(parts[1]), int(parts[2])) != (yy, month, day):
            return None
        if len(parts[0]) == 4:
            year = int(parts[0])
    if year is None and tag_year and tag_year % 100 == yy:
        year = tag_year
    return (year, month, day) if year else None


def read(tags: dict[str, str], all_tags: list[tuple[str, str]]) -> Found | None:
    """The details in an OTRR file's tags (``tags``: the common ones;
    ``all_tags``: every tag), or None if it isn't laid out that way."""
    title = (tags.get("title") or "").strip()
    found = TITLE.match(title)
    if not found:
        return None
    composer = (tag(all_tags, COMPOSER_KEYS) or "").strip()
    made = COMPOSER.match(composer)
    year = re.match(r"\s*(\d{4})", tags.get("date") or "")
    date = _date(found["date"], made["date"] if made else None, int(year[1]) if year else None)
    rest = made["rest"] if made else composer
    grouping = (tag(all_tags, GROUPING_KEYS) or "").strip().upper()
    service = found["service"] or (grouping if grouping in SERVICES else None)
    extra = {"network": service, "cast": stars(rest), "notes": notes(rest, full_comment(tags, all_tags))}
    return Found(series=found["series"].strip(), episode_number=str(int(found["number"])),
                 title=found["title"].strip(), date=date or (None, None, None),
                 extra={k: v for k, v in extra.items() if v})
