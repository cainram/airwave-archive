"""The three kinds of media: radio, audiobooks and podcasts.

Each kind is its own experience, with its own home page and menu; the
drop-down in the top bar moves between them (see "Next — Three kinds of
media in one project" in docs/PLAN.md). The Settings page puts them in
order, and ticks the ones to show (owner's request, 2026-12-06; all
three on a new install, never none): the first shown is where a new
browser opens, and the drop-down lists the shown ones in that order. With
only one shown there's no drop-down. Hiding a kind only takes it out of
the drop-down: its pages and feeds keep working, and Settings still
lists it. After that, each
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
SHARED = ("/settings", "/help", "/view", "/health",
          "/art", "/audio", "/listening", "/static", "/import-example.csv")


def order(session: Session) -> list[str]:
    """The kinds in the order set in Settings (radio first until it's set).
    Anything odd in the saved value is ignored, and a kind missing from it
    goes at the end, so all three are always there."""
    saved = (settings.get(session, "kind_order") or "").split(",")
    found = [name for name in dict.fromkeys(saved) if name in KINDS]
    return found + [name for name in DEFAULT_ORDER if name not in found]


def shown(session: Session) -> list[str]:
    """The kinds ticked in Settings, in order (all of them until it's set;
    never none: a saved value that hides every kind is ignored)."""
    hidden = set((settings.get(session, "kind_hidden") or "").split(","))
    kinds = [name for name in order(session) if name not in hidden]
    return kinds or order(session)


def show_only(session: Session, names: list[str]) -> bool:
    """Show just these kinds (the ticked boxes). False, and nothing
    saved, if none of them is a kind: at least one must stay shown."""
    wanted = {name for name in names if name in KINDS}
    if not wanted:
        return False
    settings.put(session, "kind_hidden", ",".join(n for n in DEFAULT_ORDER if n not in wanted))
    return True


def switch_list(shown_kinds: list[str], current: str) -> list[str]:
    """The drop-down's kinds: the shown ones, plus the one you're in if
    you reached a hidden one by its address (so you can get back). No
    drop-down if that's only one."""
    return shown_kinds + ([current] if current in KINDS and current not in shown_kinds else [])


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
    """The kind to open on: the one this browser used last (if it's still
    shown), else the first shown in the Settings order. `kind_order` is
    the shown kinds."""
    return cookie if cookie in kind_order else kind_order[0]
