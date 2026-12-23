"""Podcasts keeping up by themselves (podcasts, step 3).

One helper (a background *thread*) looks every few minutes for:

- **Shows due a check:** each show's feed is fetched again once its last
  check is older than the owner's choice in Settings
  (``podcast_check_hours``: every 1, 3, 6, 12 or 24 hours, 6 unless
  changed, or 0 for "only when I press Check"). New episodes of shows the
  owner chose to keep join the download queue. Shows are checked one at a
  time, so the app never fetches many feeds at once.
- **Failed downloads due another try** (podcast_downloads.retry_due).

This is the one part of the app that reaches the internet without a
button being pressed, as the owner chose for podcasts.
"""

from __future__ import annotations

import logging
import threading
from datetime import timedelta
from pathlib import Path
from typing import Callable

from sqlalchemy import or_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app import podcast_downloads, podcasts, settings
from app.db import PodcastShow, utcnow

log = logging.getLogger(__name__)

CHECK_CHOICES = (1, 3, 6, 12, 24, 0)   # hours; 0 = only when the owner presses Check
DEFAULT_HOURS = 6
LOOK_EVERY = 300                       # seconds between looks

_WAKE = threading.Event()


def check_hours(session: Session) -> int:
    """How often shows are checked (hours; 0 = never by itself)."""
    try:
        hours = int(settings.get(session, "podcast_check_hours") or DEFAULT_HOURS)
    except ValueError:
        hours = DEFAULT_HOURS
    return hours if hours in CHECK_CHOICES else DEFAULT_HOURS


def due(session: Session) -> list[PodcastShow]:
    """Shows whose last check is older than the owner's choice (oldest
    first), or none if they check only when asked."""
    hours = check_hours(session)
    if not hours:
        return []
    before = utcnow() - timedelta(hours=hours)
    return list(session.scalars(
        select(PodcastShow).where(or_(PodcastShow.checked_at.is_(None), PodcastShow.checked_at <= before))
        .order_by(PodcastShow.checked_at.is_not(None), PodcastShow.checked_at)))


def next_check(session: Session, show: PodcastShow):
    """When the show will next be checked by itself (UTC), or None."""
    hours = check_hours(session)
    if not hours or show.checked_at is None:
        return None
    return show.checked_at + timedelta(hours=hours)


def run_once(engine: Engine, art_dir: Path) -> int:
    """Check the shows that are due, and let failed downloads whose time
    has come try again. Returns how many shows were checked."""
    with Session(engine) as session:
        if podcast_downloads.retry_due(session):
            session.commit()
            podcast_downloads.wake()
        show_ids = [s.id for s in due(session)]
    checked = 0
    for show_id in show_ids:
        with Session(engine) as session:
            show = session.get(PodcastShow, show_id)
            if show is None:
                continue
            try:
                new = podcasts.check(session, show, art_dir)
                session.flush()
                if podcast_downloads.queue_new(session, show, [e.id for e in new]):
                    log.info("%d new episode(s) of %s to download", len(new), show.title)
            except podcasts.CantFetch:
                pass   # (kept on the show, and counted)
            except Exception:   # noqa: BLE001 (one odd feed mustn't stop the rest)
                log.exception("Couldn't check %s", show.feed_url)
                session.rollback()
                continue
            session.commit()
            checked += 1
        podcast_downloads.wake()
    return checked


def wake() -> None:
    """Look now (after Settings change, say)."""
    _WAKE.set()


_started = False


def start(get_engine: Callable[[], Engine], get_art_dir: Callable[[], Path]) -> None:
    """Start the helper (once)."""
    global _started
    if _started:
        return
    _started = True

    def work() -> None:
        while True:
            try:
                run_once(get_engine(), get_art_dir())
            except Exception:   # noqa: BLE001 (keep the helper going)
                log.exception("The podcast checker stumbled")
            _WAKE.wait(timeout=LOOK_EVERY)
            _WAKE.clear()

    threading.Thread(target=work, name="podcast-checks", daemon=True).start()
