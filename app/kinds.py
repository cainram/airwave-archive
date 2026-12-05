"""The three kinds of media: radio, audiobooks and podcasts.

Each kind is its own experience, with its own home page and menu; the
drop-down in the top bar moves between them (see "Next — Three kinds of
media in one project" in docs/PLAN.md). All three are always there. The
Settings page puts them in order: the first is where a new browser
opens, and the drop-down lists them in that order. After that, each
browser opens on the kind it used last, remembered in a cookie (like the
mobile / desktop choice).

Pages are sorted into kinds by their address: ``/audiobooks…`` and
``/podcasts…`` belong to those kinds; the shared pages (Settings,
search…) belong to whichever kind you came from; everything else is
radio's (``/inbox`` and ``/feeds`` too: each kind has its own inbox and
Feeds page, audiobooks' at ``/audiobooks/inbox`` and ``/audiobooks/feeds``).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from app import settings


@dataclass(frozen=True)
class Kind:
    name: str       # as stored and in the cookie
    label: str      # as shown
    home: str       # its home page (the drop-down's link)

    @property
    def advanced(self) -> str:
        """Its Advanced page (radio's is the original /advanced)."""
        return "/advanced" if self.name == "radio" else f"{self.home}/advanced"


KINDS = {
    "radio": Kind("radio", "Radio", "/radio"),
    "audiobooks": Kind("audiobooks", "Audiobooks", "/audiobooks"),
    "podcasts": Kind("podcasts", "Podcasts", "/podcasts"),
}
DEFAULT_ORDER = ["radio", "audiobooks", "podcasts"]   # a new install: radio first

# The kind this browser used last.
KIND_COOKIE = "airwave-kind"
COOKIE_YEARS = 10

# Pages every kind shares: they don't change which kind you're in. (Each
# kind searches only itself, and has its own Advanced page: /search and
# /advanced are radio's, /audiobooks/search and /audiobooks/advanced books'.)
SHARED = ("/settings", "/view", "/health",
          "/art", "/audio", "/listening", "/static", "/import-example.csv")


def order(session: Session) -> list[str]:
    """The kinds in the order set in Settings (radio first until it's set).
    Anything odd in the saved value is ignored, and a kind missing from it
    goes at the end, so all three are always there."""
    saved = (settings.get(session, "kind_order") or "").split(",")
    found = [name for name in dict.fromkeys(saved) if name in KINDS]
    return found + [name for name in DEFAULT_ORDER if name not in found]


def move(session: Session, name: str, up: bool) -> bool:
    """Move a kind one place up or down in the order. False if it can't
    move (it's already first or last, or there's no such kind)."""
    now = order(session)
    if name not in now:
        return False
    i = now.index(name)
    j = i - 1 if up else i + 1
    if not 0 <= j < len(now):
        return False
    now[i], now[j] = now[j], now[i]
    settings.put(session, "kind_order", ",".join(now))
    return True


def for_path(path: str) -> str | None:
    """The kind a page belongs to, or None for a shared page (and for "/",
    which opens on the browser's own kind)."""
    if path == "/":
        return None
    for name in ("audiobooks", "podcasts", "radio"):
        if path == f"/{name}" or path.startswith(f"/{name}/"):
            return name
    if any(path == start or path.startswith(start + "/") for start in SHARED):
        return None
    return "radio"


def landing(kind_order: list[str], cookie: str | None) -> str:
    """The kind to open on: the one this browser used last, else the first
    in the Settings order."""
    return cookie if cookie in KINDS else kind_order[0]
