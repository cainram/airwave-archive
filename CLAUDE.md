# CLAUDE.md — Working on Airwave Archive

This file is read automatically at the start of every Claude Code session. It
tells you (Claude) how to work on this project and with its owner.

## About the project

Airwave Archive is a self-hosted web app for managing a personal collection of
recorded radio broadcasts (old-time radio, talk radio and the like; not
podcasts, though the app makes podcast feeds of its recordings; audiobooks
and podcasts are planned to join it in this same project, as equals: "three
different pieces of software, one codebase". Code two kinds could use goes
in a shared core; see "Next — Three kinds of media in one project" in the
plan). The full
plan lives in [`docs/PLAN.md`](docs/PLAN.md). **Read it before starting any
work**, and keep it up to date if a decision changes.

## Guiding principle: a personal project

The owner is building Airwave Archive **for themselves**. The GitHub
repository is **public** (since 2026-11-10; Issues, Discussions and the
Wiki are off). Others are welcome to use it under the GPL v3, but the
owner is **not running a community project**. Everything committed is
visible to anyone: never commit the owner's addresses, names of their
machines, or personal details. In practice:

- Make decisions that suit the owner's setup and needs. Don't add options,
  settings, or support for other platforms "in case someone wants them."
- Don't add community scaffolding: contribution guides, issue/PR templates,
  codes of conduct, release processes, changelogs for outsiders, badges.
- Public docs (README, INSTALL) should be accurate and usable, but needn't
  cover every setup or promise support.

## Design philosophy: clean and easy

The owner could have bent a bigger app (AudioBookshelf) to this job, but
it's too busy: everything it does makes sense, there's just too much of
it. Airwave Archive exists to be the calm alternative. So:

- **Prioritize a seamless feel and avoid clutter**, in what you recommend
  and in what you build. Fewer buttons, fewer notices, fewer settings.
  When in doubt, leave it out, or ask.
- Prefer the app quietly doing the right thing over asking the owner to
  choose or configure.
- **Behind-the-scenes tools** (maintenance, bulk fixes, diagnostics,
  anything that "needs to exist" but isn't part of everyday use) should
  be suggested for the **Advanced page**, not added to the everyday
  pages. Each kind has its own (owner's choice, 2026-12-03): radio's
  `/advanced`, audiobooks' `/audiobooks/advanced`, podcasts'
  `/podcasts/advanced`; Settings' "Advanced Tools" button opens the one
  for the kind you're in.
- The mobile version is stricter still: listening only.
- **Built for collectors who curate** (owner, 2026-12-01): usually
  people add one series or book at a time and fill in pictures,
  descriptions and details as they go ("Adding *The Lone Ranger* now").
  **Batches still work:** someone who knows what they're doing can
  upload several radio series at once, and the inbox keeps handling
  that as it does now (they choose whether to check everything before
  adding it). What not to do is bend the design over backwards for
  someone adding 10,000 mixed files at once: that isn't workable,
  technically or for a person reviewing it.
- **Three apps, one codebase:** radio, audiobooks and podcasts share
  *code*, but each has its own *places* (its own inbox, pages and
  menu). When something could be shared or separate on screen, lean
  separate; share what's underneath.

## About the owner — read this first

The project owner is **not a programmer**. The last time they wrote code was in
QBasic. They understand the goals of the project well, but not the tools or the
jargon. Work with them accordingly:

### Always explain what you're doing and why

- Before making changes, say in plain language what you're about to do and why
  it's the right next step.
- After making changes, summarize what changed, in everyday words. Say what
  each new file is *for*, not just its name.
- When there's a choice to make, explain the options and their trade-offs in
  plain terms, give a recommendation, and let the owner decide anything that
  affects how the app looks, behaves, or is run.

### Define technical terms

- The first time you use a technical term in a conversation, define it in one
  short sentence. Example: "a *database* is a file that stores information in
  organized tables so the app can find things quickly."
- Prefer comparisons to things the owner already knows (QBasic, a filing
  cabinet, a music library, a TV guide) over abstract explanations.
- Avoid unexplained acronyms. If you must use one (API, CSS, SQL), spell it
  out and explain it.

### Give exact step-by-step instructions

Whenever the owner needs to do something themselves (install a program, run a
command, click something on GitHub, test a feature):

1. Number every step.
2. Say exactly where to do it (which app, which window, which button).
3. Put any command to type in its own code block, so it can be copied exactly.
4. Say what they should expect to see if it worked, and what to do if it
   didn't.
5. Never assume they know a "standard" step. Spell it out.

### Build in small, visible steps

- Break work into small steps. Each step should produce something the owner can
  **see and test** — a page in the browser, a list of files, a button that
  works.
- At the end of each step, give the owner a short "how to try it" checklist.
- Don't do several big things at once. One working feature beats three
  half-finished ones.
- Follow the build phases in `docs/PLAN.md` in order unless the owner asks
  otherwise.

## Project ground rules

These come from the plan and should not be changed without the owner's OK:

- **Never move, rename, or change files in the library.** The app reads
  recordings where they sit. The only way files enter the library is when the
  owner approves uploads from the **inbox** (`/srv/airwave/inbox`). Writing
  tags back into files is only allowed as an explicit, opt-in action.
  Exports (PLAN.md section 5a) write tags into **copies** only, never the
  originals. The one exception: the owner can **delete** recordings
  (owner's choice, 2026-11-06; they keep backups and snapshots), only as
  an explicit action after a confirmation page listing exactly which
  files will go (`app/deleting.py`). The second exception (owner's
  choice, 2026-11-08): **converting** formats that don't play well
  (Phase 13). The inbox converts uploads and deletes the uploaded
  original. Files added straight to the library and found by a scan are
  an advanced technique: they may be converted in place and the
  original deleted, only after a confirmation page listing them and
  warning about it, and only once the new file has been checked.
  Nothing else ever deletes from the library.
  The third exception (Phase 10a, 2026-11-09): **writing details into
  the files' tags**, only after a preview page listing every file and
  each tag that will change. The sound is never touched
  (`app/tagwriting.py`).
  The fourth exception (Phase 10b, 2026-11-10): **renaming and
  organizing files** into `<Series>/<Series> - <date> - <title>`, only
  after a preview listing every old and new name. Every move is written
  down so it can be put back; an existing file is never replaced; only
  folders left completely empty are removed (`app/renaming.py`).
  The fifth exception (owner's choice, 2026-11-22): **joining an
  episode's parts** into one file (an Advanced page tool), only after a
  preview listing every episode, its parts and the new file. Parts in
  the same format are joined without re-encoding; only odd ones out are
  re-encoded, once, at the best quality. The parts are deleted once the
  joined file has been checked (`app/joining.py`).
  The same goes for the **audiobooks folder**: the app only reads it
  and files books into it from the inbox. The one exception (owner's
  choice, 2026-12-02): **deleting a whole book**, only after a page
  listing every file in its folder that will go. Folders inside it are
  left; only folders left completely empty are removed
  (`audiobooks.delete_book`).
- **Never invent air dates or times.** If only the year is known, store only
  the year. If the time is unknown, show "time unknown".
- **One person per server, self-hosted** (like an iPhone or iPad: each copy
  of the app is one person's; don't plan for accounts or shared play
  history, but keep a later "Who's listening?" picker possible: see
  "Who it's for" in the plan). No logins, no user accounts, no cloud
  services, no tracking.
- **The project hosts no content.** Don't add sample recordings or links to
  download them.
- **Keep the front end light.** Server-rendered pages with htmx; no big
  JavaScript framework.
- **Keep it easy to package for Windows and Mac later.** Folder locations
  and settings come from configuration (environment variables or a
  settings page), never hard-coded Linux paths. Avoid Linux-only
  dependencies. Docker is the main way to run it, but not the only one.
- **License:** GPL v3. New source files are covered by the `LICENSE` file.

## Tech stack (summary — details in docs/PLAN.md)

- Python + FastAPI (the web server)
- Jinja2 HTML templates + htmx (the pages)
- SQLite (the database), via SQLAlchemy, with indexes, WAL mode, and FTS5
  search, so it stays fast for very large libraries
- Docker Compose (how it's installed and run)

## Project layout and commands

- `app/main.py`: the web app (pages and routes)
- `app/db.py`: the database tables (SQLite file `airwave.db` in the data
  folder, `AIRWAVE_DATA`). Changing the layout means bumping
  `SCHEMA_VERSION` and adding a step to `_migrate` (a backup copy is made
  automatically). Never just delete the owner's database: it holds edits.
- `app/episodes.py`: episode fields, edit-form checks, air-date display,
  filling in from tags, saving confirmed guesses
- `app/filenames.py`: guesses series/date/title from file names (for the
  review page)
- `app/parts.py`: episodes made of several files ("Hour 1", "Hour 2"):
  grouping, splitting, numbering the parts
- `app/series.py`: the series list (with totals and pictures), one
  series' episodes in air-date order, the home page's rows of series
  (recently added, most played), the Library's sort orders, and each
  series' "About" text
- `app/genres.py`: genres for each series (the owner's free list):
  saving a series' genres, the genres in use (with how many series
  have each), a genre's series, and moving them when a series is
  renamed
- `app/artwork.py`: finds pictures in files and folders, and keeps small
  copies in the data folder (`artwork/`); fetches a picture from a web
  address the owner gives on a picture page (the only time the app goes
  to the internet; pasting or dropping a copied picture is in `pages.js`)
- `app/bulk.py`: editing many episodes at once, and renaming a series
- `app/csvimport.py`: importing episode logs from CSV spreadsheets
  (reading, matching rows to episodes, preview, saving)
- `app/inbox.py`: the upload inboxes, one per kind (`inbox/radio`,
  `inbox/audiobooks`; `InboxItem.kind`), sharing this code (saving uploads safely, listing what
  waits, guessing details, rejecting, adding approved files to the
  library next to their series; extra details from imports, spotting
  episodes already in the library by ID, rejoining parts)
- `app/otrr.py`: reads the details Old Time Radio Researchers' sets pack
  into their tags (series, date, episode number, title, stars, AFRS,
  notes), for the inbox
- `app/inbox_checks.py`: second looks at radio's waiting files, which
  the inbox page points out (never changes by itself): a batch whose
  series and title came out the wrong way round (offered as one "Swap"
  button), and air dates that break a series' line of episode numbers
  (a note on the card, for the owner's judgement)
- `app/grouping.py`: suggested groups (files that look like parts of
  one broadcast, by name), approving them, and remembering dismissed ones
- `app/listening.py`: continue listening (where playback stopped in each
  episode, the home page's "Continue listening" row) and played / not
  played
- `app/airdates.py`: the calendar (episodes by air date: a month's grid
  and days, nearest months with recordings)
- `app/tagging.py`: writes episode details into a file's tags (standard
  tags plus `AIRWAVE_*` tags), for export copies and for
  `app/tagwriting.py`, and reads Airwave tags back
- `app/tagwriting.py`: writes episode details into the **library's own
  files** (Phase 10a, after the preview page): the preview of each tag
  that changes, and the safe write (a hidden copy, checked, then swapped
  in, with the app's record updated so a scan sees nothing changed)
- `app/renaming.py`: renaming and organizing library files from their
  details (Phase 10b): the names, the preview, the moves (each written
  down first, so a batch can be put back and a restart halfway is tidied
  at start-up), folder pictures moving along, emptied folders removed,
  the past renames page's summaries, and the Advanced page's
  whole-library run in the background (one at a time, with Stop)
- `app/deleting.py`: deleting episodes' files from the library, for good
  (only after the confirmation page), and the episodes from the app
- `app/export.py`: export zips (tagged copies, manifest, pictures), made
  while they download
- `app/feeds.py`: podcast feeds (RSS) for podcast apps (radio's;
  audiobooks' are in `app/bookfeeds.py`, podcasts' in
  `app/podcastfeeds.py`): which recordings
  a feed holds, their dates (when added to the feed, never invented),
  the RSS itself, and QR codes
- `app/rolling.py`: rolling feeds (episodes come out on a schedule): the
  schedule's release times (in a time zone, through clock changes),
  letting episodes out (each written down in `feed_releases`), catching
  up whenever the feed is read (no background job), "Release more now",
  and skipping the first few episodes (`feed_skips`; never out in the feed);
  podcasts' feeds too (`podcast_feed_releases`, `podcast_feed_skips`)
- `app/settings.py`: the owner's settings (the Settings page, behind the
  cog in the top bar): for now, your time zone, the starting choice for
  new feeds
- `app/audiobooks.py`: audiobooks, in their own folder (`/audiobooks`):
  the folder layout (Author/Title, Author/Series/N - Title), scanning it,
  chapter order, chapters marked inside one file (an M4B's: a chapter is
  a stretch of it), filing a book from the inbox (files sharing an album),
  where you are in each book, browsing by author, series and reader
  (authors' pictures and short biographies, series' descriptions,
  renaming an author or joining two),
  genres for books (their own list, apart from radio's), searching
  audiobooks (each kind searches only itself: `/search` is radio's,
  `/podcasts/search` podcasts'), and
  editing a book's details (with the year first published), chapter
  titles and cover (in the app only), and deleting a whole book (after
  the confirmation page)
- `app/podcasts.py`: podcasts (step 1, subscribing and looking):
  finding a show's feed from what was pasted (its feed address, an Apple
  Podcasts page, or the show's site), finding a show by name in Apple's
  podcast directory (`search_directory`) and Podcast Index's (`search_index`,
  with the key and secret from Settings), both at once (`find_shows`, the
  Add a show page's Search), reading the feed (RSS, iTunes
  tags; descriptions as plain text; dates as the feed gives them, never
  guessed), keeping shows and episodes (`podcast_shows`,
  `podcast_episodes`; episodes dropped from a feed are kept), checking
  again (following a feed that moves: `<itunes:new-feed-url>` or a
  permanent redirect; counting checks that fail), unsubscribing, where
  you are in each episode, and the Podcasts home page's Continue
  listening and New episodes rows (× takes one off: `dismissed`), and
  podcasts' search (shows and episodes; `/podcasts/search`)
- `app/podcast_downloads.py`: downloading podcast episodes (step 2): the
  owner's choice per show (keep everything, or only new episodes), the
  queue (in the database, so it survives a restart; its order, `in_line`:
  episodes asked for one by one and new ones a check finds go to the
  front, then whole back catalogues one show at a time in the order
  chosen, newest first; each show's box says where it stands, and the
  Podcasts home page has one box for everything), background helpers
  downloading Settings' "Downloads at once" (2 unless changed; never two
  of the same show) under a hidden name, checking it's
  audio, then naming it `Show/YYYY-MM-DD - Title.mp3` in the podcasts
  folder (`AIRWAVE_PODCASTS`, `/srv/airwave/podcasts`); pausing when the
  disk is nearly full (app/diskspace.py's "Keep free");
  trying a failed download again after 10 minutes, then an hour (3 tries
  in all); deleting a show's files when it's unsubscribed (after the page
  listing them)
- `app/podcastfeeds.py`: private podcast feeds of podcasts: a show's
  feed for podcast apps (`feeds.kind = "podcast_show"`,
  `podcast_show_id`) of its downloaded episodes, with all of radio's
  choices (name, order, all at once or rolling via `app/rolling.py`,
  whose `SOURCES` and `_tables` serve both kinds); oldest first unless
  changed, new episodes waiting their turn at the end; the RSS and the
  files it sends
- `app/podcast_schedule.py`: podcasts keeping up by themselves (step 3):
  one background helper that, every 5 minutes, checks the shows due (by
  Settings' "Check shows for new episodes", every 6 hours unless changed,
  or only when pressed), queues their new episodes, and lets failed
  downloads due another try back in the queue. The only part of the app
  that goes to the internet without a button being pressed
- `app/diskspace.py`: room on the disk: **Keep free on the disk**
  (Settings → Storage, 25 GB unless changed), which everything that
  writes big files checks first (`check`: uploads, copying into the
  library or audiobooks, converting, joining, tag writing, audiobook feed
  files, zips, podcast downloads), recognising a full disk's errors (a
  plain page instead of "Internal Server Error", nothing half-written
  kept), and the warning at the top of every page (60/70/80% full, then
  under 100/50/20 GB left before Keep free, then stopped; Dismiss hides
  it until the next step). In Docker the app gets all of `/srv/airwave`
  as one folder (`/airwave`) so files move between its parts instead of
  being copied, and uploads are held there while they arrive (`TMPDIR`)
- `app/storage.py`: the Settings page's Storage readout (like an
  iPhone's): each disk the app's folders are on, split into OS and other
  files, App data, Radio recordings, Audiobooks, Archived Podcasts,
  Podcast feed files and the inbox, then free space (only reads; measured once the page shows)
- `app/kinds.py`: the three kinds of media (radio, audiobooks, podcasts):
  their order (set in Settings), which kind a page belongs to (by its
  address), and which kind "/" opens on (the browser's last, in a cookie)
- `app/onthisday.py`: the "On this day" feed (made by the app, always
  first on the Feeds page): the chosen series' anniversaries of the last
  7 days, when the day turns over, titles with the year first, and the
  edit page's warning when a day could bring too many (naming the series)
- `app/joining.py`: joining multi-part episodes into one file (Advanced
  page): each part's format, which parts can be joined as they are and
  which need re-encoding, the joined file's name, chapter names, notes
  to add and the tidied title, the preview, and the joining itself (in
  the background, one at a time, with Stop; checked before the parts go)
- `app/convert.py`: converting formats that don't play well (video
  files, RealAudio, WMA, Ogg, Opus, and lossless FLAC, WAV and AIFF)
  with ffmpeg: looking inside a file
  (ffprobe) and working out the plan (copy the sound, or make an MP3),
  the ffmpeg command, checking the new file, and keeping a "video"'s
  still picture as cover art
- `app/converting.py`: the converting queue: a background helper
  converts waiting inbox files, then library files the owner confirmed
  (Phase 13d, advanced), one at a time; checks each new file, then swaps
  it in for the original (deleted) and keeps the details. Library files
  keep their database record, so episodes, groups and feeds carry on
- `app/zipimport.py`: unpacking zips (Airwave exports or plain zips of
  recordings) into the inbox, with the details from the export's manifest
- `app/search.py`: the search index (SQLite FTS5) and searching. The
  index updates itself after every save (an `after_flush` hook); changes
  made with raw SQL or bulk `delete()` must update it themselves.
- `app/scanner.py`: finds audio files, reads length and tags, and keeps the
  database in step with the library
- `app/templates/`: HTML page templates (Help's are `help.html`,
  `help_podcasts.html`… in their own frame, `_help_layout.html`). Pages use `{% extends layout %}`:
  `base.html` for a full page, `_partial.html` when htmx asks for just the
  middle (so the player bar keeps playing).
- `app/static/`: stylesheet, `player.js` (the player bar), `pages.js`
  (small page helpers such as "tick all"), and
  `htmx.min.js` (a copy of htmx 2.0.11; never load it from the internet)
- `tests/`: automated tests. Run them with `pytest` after
  `pip install -r requirements-dev.txt`. On the owner's VM, `python3-venv`
  isn't installed, so run them in a throwaway container instead:
  `docker run --rm -v "$PWD":/src:ro python:3.13-slim sh -c 'cp -r /src /w && cd /w && pip install -q -r requirements-dev.txt && python -m pytest -q -p no:cacheprovider'`
- `Dockerfile`, `compose.yaml`: how the app is packaged and started
- `install.sh`: the one-command install for Ubuntu (`curl … | bash`):
  the same steps as `docs/INSTALL.md` (folders, Docker, download, start);
  running it again updates. It asks for the port and keeps the answer
  in `.env` as `AIRWAVE_PORT`, which `compose.yaml` reads; running it
  again is how to change it (owner, 2026-12-23). A new install suggests
  80 (owner's choice), or 8000 if 80 is taken; an install that has a
  port suggests that one. With no `.env`, compose uses 8000, so nobody's
  port moves on an update. Keep the two in step.
- `docs/INSTALL.md`: owner-facing install guide. Keep it accurate when
  setup steps change.

**Navigation links are buttons** (owner's choice): "← Back", "← All
series", "← Back without saving" and similar links are written as
`<nav class="back"><a class="button" href="...">← ...</a></nav>`, never
as plain text links. Do the same for any new page.

**Action menus** (owner's choice): a page's main action is a button; its
other actions go in a `<details class="drop">` menu ("☰ Actions"), with
plain `<a>` / `<button>` items inside `.drop-list` (delete items get
`class="danger"`). Do the same for any new page with several actions.

**Actions are always buttons, never links** (owner, 2026-12-23): anything
that does something (Download, Cancel, Try again, Mark played…) is a
`<button class="button">` (`small-button` in long lists), never text
styled as a link.

**Pages keep up by themselves** (owner, 2026-12-23): when something runs
in the background (downloads, converting…), the page shows what's
happening and updates as it changes (htmx polling, swapping just the
parts that changed), without a reload and without jumping to the top. A
button on a long list answers with just its own row.

**Help stays in step** (owner, 2026-12-24): Help (`/help`, the
`help*.html` templates) is written for anyone who installs the app, in
plain words. A change that alters what a help page says (a button's
name, a page, a default) updates that help page in the same change. New
pages of a kind that has help get a "?" beside their heading
(`help_link` from `_help.html`) pointing at their part of it. Help
opens in a new tab and isn't on the mobile version.

**Browser checks against the owner's running app** must not save anything
into their real database (it holds their edits, and test values could be
invented dates). Use a throwaway copy of the app with its own data folder
instead, or only look and click without saving.

**Testing Docker builds in a cloud session:** the sandbox's network proxy
breaks `pip install` inside `docker build`. Don't change the real Dockerfile
for this. Build from a temporary copy that adds
`COPY --from=ca ca-bundle.crt /ca.crt` and `ENV PIP_CERT=/ca.crt` before the
`pip install` line, using `--build-context ca=/root/.ccr`. Start the daemon
with `dockerd &` if it isn't running.

## Owner's test setup

Public docs give general recommendations. The owner's own test machine is:

- An Ubuntu Server VM on Proxmox: 128 GB boot disk, 2 TB thin-provisioned
  recordings disk mounted at `/srv/airwave`
  (`library/`, `inbox/`, `data/`).
- Reached over the LAN via remote desktop, and over Tailscale. Their phone
  can open the app over Tailscale, which is useful for testing the phone layout.
- Libraries are expected to get very large. For example: an Art Bell archive of
  about 70 GB / 147 days of audio at ~44 kbps, plus a sizeable old-time radio
  collection (usually low bitrate).

## Git and GitHub

- Commit work with clear messages that describe the change in plain words.
- Explain what a commit, branch, or pull request is the first time it comes up
  in a session, and give click-by-click instructions for anything the owner
  must do on GitHub (reviewing, merging).
