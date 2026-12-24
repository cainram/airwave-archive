# Airwave Archive — Project Plan

## 1. Purpose

Airwave Archive is a **self-hosted, homelab-first web app** for managing a
personal collection of recorded **radio broadcasts**: old-time radio, talk
radio, and anything else that went out over the air.

Today it handles radio only. **Audiobooks and podcasts are planned to join
it, in this same project, not as forks** (owner's decision, 2026-11-27,
replacing the 2026-11-19 idea of a separate fork for podcasts), as equals:
"three different pieces of software, one codebase", and any of them can
be put first in Settings (2026-11-30). See
"Next — Three kinds of media in one project" in section 9. That's
different from the app's own **podcast feeds** (Phase 12), which let
podcast apps play your recordings: those are a key feature.

Think of it as a music library (like Plex or iTunes), but built around the
information that matters for radio:

- **Original air date and time** (often only partly known)
- **Station / network** (e.g. CBS, NBC Blue, WOR)
- **Series** (e.g. *Suspense*, *The Shadow*)
- **Episode number** and **episode title**
- **Host**, **cast**, and free-form **notes**

"Self-hosted" means it runs on a computer you own (a home server, NAS, or an
old PC — your "homelab"), not on someone else's website. You open it in a web
browser on any device in your house.

### Who it's for

- **One person per server** (owner's choice, 2026-11-27): like an iPhone
  or iPad, each copy of the app belongs to one person. It's not a service
  for the public, and it doesn't need sign-ups or accounts. Play history,
  "Continue listening" and played marks are simply that person's; don't
  plan for sharing them. **No logins or passwords.**
  - *Kept open for later* (owner, 2026-11-27): a "Who's listening?"
    picker like Netflix profiles: tap your name, no password. Not
    planned yet, but don't build anything that rules it out: keep
    each listener's things (where they stopped, played marks, the last
    kind of media used) in their own tables, as `listening` already is,
    never mixed into the episodes or the library's details.
- **People who already have their recordings.** The project hosts and
  distributes **no content**. You bring your own files.
- **Collectors who add things methodically and curate them** (owner,
  2026-12-01). The everyday way in is one series (or one book) at a
  time: "Adding *The Lone Ranger* now. Here's the series picture, and a
  description." **Batches keep working** as they do now: someone who
  knows what they're doing can upload several radio series at once,
  and decide whether to sift through them before adding them to the
  library. What the app needn't do is bend over backwards for tens of
  thousands of unsorted, mixed files at once, which wouldn't work
  technically and nobody could sensibly review.

### A personal project

Airwave Archive is built for its owner's own use. It's free software (GPL v3)
and anyone may use or adapt it, but it isn't run as a community project:
there's no promise of support, feature requests, or releases on a schedule.

## 2. Key feature: the calendar

The headline feature is a **calendar view** — like a TV guide for the past.

- Switch between **day**, **week**, and **month** views.
- The calendar shows **every program in your collection that originally aired
  during the time range you're looking at**, across all series.
- Example: open the week of May 9–15, 1943 and see every *Suspense*, *Jack
  Benny*, and news broadcast you own from that week, laid out by day and time.
- Click any program to open its detail page or start playing it.

### Handling incomplete air dates

Real-world air dates are often incomplete. The app must be honest about that:

| What's known            | How it's stored         | How it's shown                          |
|-------------------------|-------------------------|-----------------------------------------|
| Year only (1943)        | year                    | Counted under the year's months ("3 episodes from 1943 have only the year known"), never placed on a day |
| Year + month            | year, month             | Under that month, "Sometime in May 1943" |
| Full date, no time      | year, month, day        | On that day, after the ones with a known time |
| Full date and time      | date, time, time zone   | On that day, in the order they aired    |

Rules:

- **Never invent missing parts.** No defaulting to January 1st or midnight.
- **Dates are shown the American way** (owner's choice): "Friday, April
  14th, 1939"; short form "Apr 14, 1939". Typed dates on the review page
  stay in the 1939-04-14 form, which can't be misread. The time of day is
  kept but not shown (see "Air times not shown" in section 9).
- **Store the time zone** with any time (e.g. a broadcast at 8:00 PM US
  Eastern). Old-time radio was often aired at different local times for East
  and West coasts, so the time zone matters.
- Programs known only to the month are listed under the month ("Sometime
  in …"); those known only to the year are counted on its months, so
  they're never silently hidden.

### Overnight shows and multi-part broadcasts

- **Shows that cross midnight.** Overnight talk shows (e.g. Art Bell's
  *Coast to Coast AM*, roughly 10 PM–3 AM Pacific) are stored with a start
  time and a length, and appear on the calendar as **one** broadcast spanning
  both dates — not split in two, not on the wrong day.
- **One broadcast, several files.** Long shows are often saved as "Hour 1",
  "Hour 2", and so on. The app can group those parts into a single episode
  that plays straight through, while still remembering each separate file.

## 3. Files and storage

### Ground rule

**The app never moves, renames, or changes files in your library on its
own.** Files are added to the library only when *you* approve uploads from
the inbox (below). Anything else that changes library files is one of the
four exceptions below: always an explicit action, after a page showing
exactly what will happen.

**The first exception is deleting** (owner's choice, 2026-11-06; the owner keeps
backups and snapshots): you can delete an episode's recordings from the disk,
from its page ("Delete…") or by ticking episodes ("Delete ticked…"). It's
always an explicit action, after a page listing exactly which files will go,
and only files inside the library can be deleted. The episode and its details
are removed from the app too. Folders are left as they are.

**A second exception is converting** (owner's choice, 2026-11-08). The
inbox is the main way recordings arrive, and it converts formats that
can't be played well before anything reaches the library. Adding files
straight into the library folder and scanning is an **advanced
technique**: recordings found that way in those formats can be converted
where they sit, **and the originals deleted**, but only after a page
listing exactly which files will be converted and warning that the
originals go. A new file replaces the original only once it has been
checked (it opens, and its length matches). See Phase 13.

**A third exception is writing details into the files' tags** (Phase 10a,
owner's go-ahead 2026-11-09). Only when asked, after a preview page listing
every file and each tag that will change. Only the tags change, never the
sound; tags the app doesn't know about are kept. Each file is written as a
hidden copy beside it, checked, and only then put in the original's place,
so a file is never left half-written.

**A fourth exception is renaming and organizing files** (Phase 10b,
owner's go-ahead 2026-11-10). Only when asked, after a preview page listing
every file's name and folder now and what they'll become. The files
themselves aren't changed, only their names and folders; an existing file
is never replaced. Every move is written down first, so a batch can be put
back. Folder pictures move along with the recordings, and folders left
empty are removed (nothing else is ever deleted).

### Where things live

The recommended layout on the server is one folder, `/srv/airwave`:

| Folder | What's in it |
|--------|--------------|
| `/srv/airwave/library/` | Your recordings, in whatever folder structure you like. |
| `/srv/airwave/inbox/` | Web uploads waiting for review (see below). |
| `/srv/airwave/data/` | The app's database and artwork cache. Small, but holds all your edits — back this up. |

- The app reads recordings **where they sit**; it never makes copies.
- Deleting the app or its database never touches your recordings.
- In Docker, the library is mounted **writable** (owner's choice, Phase 7)
  so approved uploads can be added to it, and so the exceptions in the
  ground rule (deleting, converting, writing tags, renaming) can work when
  the owner asks. The owner keeps backups and snapshots.
- Network shares (NFS/SMB) aren't a goal for now. Anything mounted into
  `/srv/airwave/library` by the operating system will simply work, though.

### Uploads and the inbox

You can upload recordings through the web page (useful for small batches;
for large collections, copying files onto the server is faster).

1. **Upload** — files land in the **inbox**, a holding area separate from the
   library. Only audio file types are accepted, and nothing is ever
   overwritten (duplicate names get a number added).
2. **Review** — the inbox page shows each upload batch with what the app
   worked out from tags and filenames (series, date, title). You fix
   anything that's wrong. Usually one series is added at a time, so when
   the waiting files' series names differ, a notice says so (with the
   commonest names) and a **Series for all** box, filled in with the
   commonest name, gives every waiting file that series at once. When
   they already match, the same box is folded away under "Same series
   for all…" (owner's request, 2026-11-19).
3. **Add to library** — approved files are moved into the library, filed in
   a folder for their series (e.g. `library/Suspense/`).
4. **Or reject** — rejected files are deleted from the inbox. The library is
   never touched. A red **Clear the inbox** button next to Upload (after
   a confirmation) rejects every waiting recording at once, for when the
   tags are better fixed in another program first (owner's request,
   2026-11-13). Zips waiting to be unpacked stay.

## 4. User interface

The look and feel is inspired by **Plex**: clean, visual, easy to browse.

- **Menu** — Home · Series · Calendar · Feeds · Inbox. The Library is
  reached from the Series page (☰ Actions → All files). While recordings
  wait in the inbox, its link carries a red number (99+ above 99). The
  mobile version's menu is shorter (see "Mobile version" in section 9).
- **Home page** (`/`, owner's choice 2026-11-07) — the first item in the
  menu and where the app opens. Rows, top to bottom: **Continue listening** (the 4 most recently
  played unfinished episodes; starting another pushes the oldest off); **Recently added
  series** (series by their newest recording, so an old series with a new
  episode comes back to the front; no time limit); **Most played** (series
  by how many of their episodes have been listened to; the app doesn't
  count replays). The series rows are tiles like the Series page: on a
  computer, one line of as many as fit the window; on a phone, 10 in a
  line you swipe sideways. An empty row isn't shown. Below them, up to
  three "Recently added in [genre]" rows (see "Genres" in section 9).
- **Series grid** (`/series`) — a wall of series with their artwork, like
  album covers. Its **List** view has a **Date added** column (when the
  series' newest recording was added); clicking the **Series** or **Date
  added** heading sorts by it, and clicking again turns it around. Every
  visit starts in name order (owner's request, 2026-11-19).
- **Library** (`/library`) — every file, series by series (each in
  air-date order). Clicking the **Title / file**, **Series** or **Date
  added** heading sorts by it (newest first for Date added); clicking
  again turns it around (owner's request, 2026-11-19).
- **Series page** — the episode list in **original air-date order**, with
  unknown dates grouped clearly.
- **Episode detail page** — artwork, title, air date, station, host,
  cast, notes, and a Play button. The air date links to its month in the
  calendar (when the month is known). Its ← Back button goes to the
  episode's series. The **File** and **Tags in the file** sections start
  folded away; clicking a heading opens them.
- **Easy metadata editing** — edit any field right on the page. **Bulk edit**:
  select many episodes and set the same field (e.g. network = "CBS") on all of
  them at once.
- **Search** — across titles, series, cast, host, notes.
- **Series totals** — number of episodes, total listening time, and total
  size for each series.
- **Continue listening** — remembers where you stopped in each episode and
  lists partly-played episodes on the home page. Each card has a small ×
  to take it off the row (its place is kept; listening again brings it
  back).
- **Persistent player bar** — a player at the bottom of the screen that keeps
  playing while you browse to other pages. A × at its right end stops it and hides the
  bar, to free the screen (the place is kept, so Resume still works).
- **Calendar** — day / week / month (section 2). The month grid shows
  each episode's series, with its title under it.
- **Action menus** (owner's choice, 2026-11-07) — to save space, mostly
  on phones, a page's main action stays a button (Play, Rescan) and the
  rest go in a **☰ Actions** drop-down; ticked episodes have a **☰ With
  ticked** menu. Delete items are red.
- **Light and dark themes** — a switch in the top bar, left of the search
  box. Each browser remembers its choice; until one is made, it follows
  the device's own light/dark setting. All colours are listed once at the
  top of `style.css` (light, then dark).

Design goals:

- **Clean and easy** (owner's principle, see `CLAUDE.md`): the calm
  alternative to bigger apps like AudioBookshelf. Fewer buttons, notices
  and settings; the app quietly does the right thing. Behind-the-scenes
  tools go on the Advanced page, not the everyday pages.
- **Works well on phones** as well as computers. On a phone it's for
  listening only (see "Mobile version" in section 9).
- **Not a heavy JavaScript app.** Pages are built on the server and sent
  ready to display; a small library (htmx) handles the interactive parts. This
  keeps it fast, simple, and easy to maintain.

## 5. Getting information (metadata) in

"Metadata" means information *about* a recording — title, date, cast — as
opposed to the sound itself. The app gets it from several sources:

1. **Existing ID3 tags.** Most MP3 files already contain labels (called "ID3
   tags") with things like title and artist. The app reads these on scan.
   Other formats (FLAC, M4A, OGG) have their own tag formats and are read too.
2. **Filename parsing.** Many collections encode information in the file
   name, e.g. `Suspense 1943-05-13 - Donovan's Brain.mp3` → series
   *Suspense*, air date May 13th, 1943, title *Donovan's Brain*. The app will
   recognize common patterns, show you what it guessed, and let you confirm
   or fix it. Partial dates like `1943-xx-xx` are supported.
3. **CSV import.** A CSV file is a simple spreadsheet saved as plain text. You
   can prepare episode logs in a spreadsheet (or use one found online) and
   import them, matched to files by filename or by series + date.
4. **Manual and bulk editing** in the web interface.
5. **Optional: write tags back to files.** If you choose, the app saves
   its information into the files' own tags (including custom radio fields
   like air date and network), so other players can see it too. Never
   automatic; always previewed first (Phase 10a).
6. **Optional: rename files from their details.** File names and folders
   follow the app's details, like classic MP3 software's "organise"
   feature. Always previewed and undoable (Phase 10b).

### Airwave tags

When the app writes information into files (tag write-back, section 5 item 5,
or exports, section 5a), it uses a documented set of **custom tags** for the
radio-specific fields: air date (including partial dates), air time, time
zone, station/network, series, episode number, host, cast, notes, a
stable episode ID, and the series' genres and "About" text. Each audio format stores custom tags its own way (MP3: ID3
"TXXX" frames; FLAC/OGG: Vorbis comments; M4A: freeform atoms), but the field
names are the same everywhere. Another Airwave Archive server can then read
them back exactly.

When sources disagree, the app records **where each value came from** and
**manual edits always win** over automatic ones, so a re-scan never
overwrites your corrections.

## 5a. Export and sharing

You can select episodes (or a whole series) and **export** them as a zip
file to share with someone else who runs Airwave Archive.

- The export works on **copies**. Each copy gets the database information
  written into its tags (standard and Airwave tags). **Library files are
  never modified.**
- The zip also includes a small **manifest** file listing every episode and
  its information, plus series artwork. That way nothing is lost even for
  formats with limited tag support.
- Audio files are already compressed, so the zip stores them as-is ("store"
  mode). This makes exports fast, and large exports (tens of GB) are
  supported.
- **Importing:** the receiving server accepts the zip into its **inbox**.
  Every episode arrives already filled in, ready to review and add to the
  library. Episode IDs let it spot episodes you already have.
- The project itself provides no sharing service. Moving the zip between
  people (and having the right to share the recordings) is up to them.

## 6. Suggested technology (and why)

| Piece | Choice | What it is, and why |
|-------|--------|---------------------|
| Language | **Python** | A programming language known for being readable — closer to QBasic in spirit than most. It has excellent libraries for reading audio tags (e.g. *mutagen*) and handling dates. |
| Web framework | **FastAPI** | A "framework" is a ready-made toolkit so we don't write a web server from scratch. FastAPI is modern, fast, well documented, and catches many mistakes automatically. |
| Pages | **Server-rendered HTML templates (Jinja2) + htmx** | The server builds each page from a template (a page with blanks to fill in) and sends finished HTML to the browser. **htmx** is a small add-on that lets parts of a page update without reloading — e.g. saving an edit or keeping the player bar running. This avoids a big, complex JavaScript app. |
| Database | **SQLite** | A database stored in a single ordinary file. No separate database server to install or manage; easy to back up (just copy the file). Plex and Jellyfin use it for the same kind of library. See "Large libraries" below. |
| Deployment | **Docker Compose** | Docker packages the app with everything it needs into a "container" — a sealed box that runs the same way on any machine. Docker Compose is a short settings file describing how to start it, which folders it can see, and which port to use. Installing or updating becomes one or two commands. |

### Large libraries

The app should stay fast with very large collections (hundreds of thousands
of episodes, multiple terabytes of audio). For scale: talk radio at ~44 kbps
is about 20 MB per hour; a 50,000-episode old-time radio collection is
roughly 500 GB. The **database stays small** — a few hundred MB even for
100,000 episodes — because it stores information *about* the files, not the
audio.

Speed comes from how the app is built:

- **Indexes** — like the index at the back of a book, so "everything that
  aired in May 1943" is looked up directly instead of reading every row.
- **Full-text search** (SQLite's built-in FTS5) for fast search across titles,
  cast, and notes.
- **Incremental scanning** — re-scans only examine new or changed files.
- **WAL mode** — a SQLite setting that lets pages keep loading while a scan is
  saving changes.
- **SQLAlchemy** — a standard Python library the code uses to talk to the
  database, so a move to PostgreSQL (a larger, separate database server)
  would be a contained job if it's ever needed.

## 7. Recommended server

Airwave Archive is light. Recommended starting point (e.g. a Proxmox VM):

- **OS:** Ubuntu Server LTS (26.04 or 24.04).
- **CPU / RAM:** 2 cores, 4 GB RAM (2 GB minimum).
- **Disk:** about 32 GB for the operating system, Docker, and the app,
  plus room for your collection to grow. The app's folders live in
  `/srv/airwave`. (A separate disk for the recordings is fine too, but
  the guide doesn't cover it: owner's choice, 2026-11-19.)
- **Docker:** installed from Docker's own package repository, not the Ubuntu
  "snap" version (which restricts which folders containers can see).

Step-by-step setup is in [`INSTALL.md`](INSTALL.md).

## 8. License

**GNU General Public License v3 (GPL v3).** In plain terms: anyone may use,
study, change, and share the software, but if they distribute a modified
version they must share their source code under the same license. The full
text is in the `LICENSE` file.

## 9. Build phases

Each phase ends with something you can see and try. Later phases build on
earlier ones. Phases may be split into smaller steps as we go.

Released versions (GitHub Releases): **v1.0** (2026-11-07: Phases 0–9,
11 and 12), **v2.0** (2026-11-10: suggested groups, converting, writing
tags, renaming, the Advanced page), **v26.11.0** (2026-11-20: genres,
the mobile version, sorting, About this series, and more),
**v26.11.1** (2026-11-22: rolling podcast feeds, joining multi-part
episodes, exporting chosen series), **v26.11.2** (2026-11-27: the
"On this day" feed, the Settings page; its notes mention, vaguely, that
a larger upgrade has started) and **v26.11.3** (2026-11-28: skipping a
rolling feed's first episodes; its notes say work has begun on
audiobook support) and **v26.12.0** (2026-12-02: audiobooks, with
radio, audiobooks and podcasts as three kinds in one app, each with its
own inbox, feeds and search; audiobook feeds; pictures fetched or
pasted from the web. The owner then turns to filling their own
audiobook library on their main machine to test it, and development
goes quiet for a while) and **v26.12.1** (2026-12-23: M4B chapters,
renaming authors, Publish when ready, the Storage readout, choosing
which kinds show, an Advanced page per kind, on-demand rolling feeds,
OTRR tags, swapped series/title and out-of-line dates in the inbox,
the one-command install; its notes say work has begun on podcasts,
while a tester tries the audiobooks) and **v26.12.2** (2026-12-23:
podcasts: subscribing, downloading, keeping up by themselves, Continue
listening and New episodes, search, a Shows page, private feeds of a
show with radio's rolling schedules; one Keep free for the whole disk
with warnings; the top bar staying put on the desktop). Everything
after that is on `main`, waiting for the next version (only when the
owner asks for one).

Version numbers (owner's choice, 2026-11-20, after Ubuntu's): from
26.11.0 on, a version is **year.month.fix**: 26.11 is November 2026, when
it was released, and the last number counts fixes to it (26.11.1,
26.11.2…). The next release in a later month starts over at .0 (say
27.02.0). Tags are written `v26.11.0`.

### Phase 0 — Project setup ✅ *done*
- `CLAUDE.md` (how to work together) and this plan.
- **Try it:** read the plan on GitHub.

### Phase 1 — Hello, library ✅ *done*
- Minimal FastAPI app that scans one folder and **lists the audio files on a
  web page** (filename, folder, size, length), with a Rescan button.
- Runs locally and via Docker Compose, with the music folder mounted
  read-only.
- **Try it:** start the app, open it in a browser, see your files listed.

### Phase 2 — Remember what we found ✅ *done*
- Store scan results in SQLite (with indexes and WAL mode from day one);
  re-scans pick up new, changed, and removed files without starting over.
- Read existing tags (ID3 etc.) and show them.
- **Try it:** add a file to the folder, re-scan, see it appear.
- Notes: the database is `airwave.db` in the data folder. A re-scan only
  opens files whose size or modified time changed. Files that disappear are
  dropped from the database; once Phase 4 adds manual edits, they should be
  marked "missing" instead, so edits aren't lost if a disk is unplugged. If
  the library folder itself is missing, a scan changes nothing.

### Phase 3 — Play it ✅ *done*
- Stream audio from the server into a player on the page.
- Persistent player bar that keeps playing while you browse (htmx).
- **Try it:** play an episode, click to another page, it keeps playing.
- Notes: a simple file page (`/files/<id>`) was added so there's somewhere
  to browse to; Phase 5 grows it into the full episode page. htmx is kept
  in the app (`app/static/htmx.min.js`, version 2.0.11), not loaded from
  the internet. Formats a browser can't play (often WMA, sometimes AIFF)
  show a message in the player bar.

### Phase 4 — Radio metadata
Split into five smaller steps, done in order.

#### 4a — Episode details and an edit form ✅ *done*
- Database fields for series, episode number, title, station/network,
  host, cast, notes, and **partial air date + time + time zone**.
- Episodes are stored separately from files (one episode can later have
  several files, for 4e). Every file gets an episode automatically.
- Edit form for the episode details. Manual edits are recorded as manual,
  and a re-scan never overwrites them.
- Files that disappear but carry edits are marked **missing** instead of
  being forgotten; if they come back (or turn up in another folder with
  the same name and size), they're reconnected. Missing files can be
  forgotten by hand.
- **Try it:** add the cast and air date to *The Patriot*, re-scan, see the
  edits are still there.
- Notes: the database layout is now version 2. When the app updates an
  older database it first saves a copy (`airwave.db.before-v2`). Time
  zones offered: US Eastern/Central/Mountain/Pacific, UK, UTC.

#### 4b — Fill in from tags ✅ *done*
- Pre-fill episode details from the file's own tags (e.g. artist → series),
  marked as automatic. Manual edits always win.
- **Try it:** Campbell Playhouse files show series and title with no typing.
- Notes: series comes from the artist tag (or album if there's no artist),
  title from the title tag, the air date from the date tag (only clear
  forms: `1939`, `1939-04`, `1939-04-14`; any time is ignored as it has no
  zone), and the whole comment goes into Notes (owner's choice). Pulling
  cast and exact dates out of comments is left for 4c, where guesses are
  confirmed first. Database version 3 fills in existing episodes once.
- **Clean titles** (owner's choice, 2026-11-12): many title tags carry the
  air date and series too (`Suspense - 1943-05-13 - Donovan's Brain`). In
  the scan and the inbox, a date at the very start or end of the title
  tag, and the series name at its start (followed by a mark or a date), are
  taken off, so the title is just `Donovan's Brain` in the listings, the
  player and podcast apps (`clean_title` in `app/filenames.py`). The
  title's date is used when it says more than the date tag (`1943`); if
  they're as full, the date tag wins. A date in the middle (`The
  1943-05-13 Affair`) and six run-together digits at the end (`Case
  380411`) are left alone. Only new or changed files are affected:
  existing episodes keep their titles (owner's choice: no clean-up run).
  An episode number at the very start or end of the title tag comes off
  too (owner's request, 2026-11-14): `(12)`, `[012]`, `(#12)`,
  `(Episode 12)`, `(Ep. 12)`, `#12`, `Episode 12`
  (`take_number_off` / `clean_title_and_number`). It fills a blank
  episode number (the file name's number comes first in the inbox). A
  year in brackets (`The Thin Man (1945)`), a number in the middle, a
  bare number without brackets or a mark (`Apollo 13`), and a title
  that's only a number are left alone.
  Also (2026-11-15, from a batch of Ellery Queen files): an unknown date
  written as x's (`xxxxxx`, `xx-xx-xx`) comes off a title's start or end;
  a title tag that's only a short number (`29`) or a file name
  (`01 Ellery Queen.mp3`) isn't used as a title (the file name's title
  is); a stray date at the end of a series name (`Ellery Queen 44-01`,
  `... xx xx xx`) comes off (`clean_series`). File names: two-digit-year
  dates with underscores or dots (`Ellery_Queen_43_09_30_...`) are
  dates now, like `43-09-30` (not with spaces: `01 02 03`).
- **Stand-in titles** (owner's choice, 2026-11-15): an episode is never
  left without a title (blank titles trouble podcast apps). Whenever an
  episode is saved without one, it gets a stand-in: `Episode 12` if its
  number is known, else its air date if the **whole** date is known
  (`April 14th, 1939`; never a year or month alone), else `Untitled
  Episode`, easy to search for and fix. The stand-in is marked as such
  (source `standin`) and follows the number and date until a real title
  is typed or arrives from tags; emptying a title brings it back. Done
  in one place, a before-save hook (`app/episodes.py`), so every way an
  episode changes is covered. In the edit form and the inbox it shows as
  a grey hint in the Title box, so saving doesn't make it a real title.
  It's **never written into the library's own files** (Write details
  into files) and never used to rename files; export copies get it in
  the ordinary title tag only if the file has no title of its own, and
  the manifest and Airwave tags leave it out (an import works it out
  again). Existing episodes get one the next time they're changed (no
  clean-up run: owner's choice).

#### 4c — Filename parser with a confirm screen ✅ *done*
- Recognise common naming patterns (`Suspense 1943-05-13 - Donovan's
  Brain.mp3`, `CampbellPlayhouse39-04-14ThePatriot.mp3`, partial dates like
  `1943-xx-xx`).
- Review screen showing each guess; accept, fix, or skip. Nothing is saved
  until confirmed.
- **Try it:** confirm air dates for all five Campbell Playhouse episodes at
  once.
- Notes: the reader looks for a date (`1943-05-13`, `1943.05.13`,
  `19430513`, `43-05-13` read as 19xx, `xx` for unknown parts); text before
  it is the series, after it the title; an episode number only when marked
  (`#42`, `Ep 42`; widened 2026-11-10, see below). Month names work too (`Mar 01 2010`, `March 2nd,
  1996`, `01-Mar-2010`, added in 4e; `380411` = 1938-04-11, six digits
  run together with a two-digit year read as 19xx, added 2026-11-08 for
  Lone Ranger downloads, which also taught it to drop labels such as
  "Old Time Radio" or "OTR" from the series), and a part marker at the end
  (`Hour 1`, `Part 2`) isn't taken as a title. Episode numbers (added
  2026-11-10): in brackets or bare just after the date (`Dragnet 49-06-03
  (001) Production 1`, `Gunsmoke 1952-04-26 001 Billy the Kid`; bare
  numbers only up to three digits, so a title like `1984` is left alone),
  marked just before the date (`#001`, `(01)`), or marked at the end of the
  title (`- Episode 270`). Marks are `#`, `Ep`, `Episode`, `No.`, `e042`.
  Leading zeros are dropped (`001` -> `1`). Names **without a date** are
  read too when they hold a clear number: marked, in brackets with a title
  after, between ` - ` or `_` marks, or with a leading 0 (`X Minus One -
  001 - No Contact`); before it is the series, after it the title. A
  series like `Box 13` or a browser's `Title (1)` isn't taken as a number.
  The inbox also takes a marked number from the album or title tag
  (`xx/xx/1952 episode 09`), and fills in a blank number for files that
  were already waiting (never replacing one that is there). The review page (`/review/filenames`) shows only files
  offering something for a field the owner hasn't set; cards that would
  replace the owner's own values start unticked. Confirmed values count as
  manual. Pulling cast lists out of comments is not done (could be a later
  idea).
- **Old Time Radio Researchers' sets** (owner, 2026-12-10; `app/otrr.py`):
  their title tags pack everything into one line (`Suspense 531221 531
  'Twas The Night Before Christmas (132-44) 29051 29m53s`: series, date as
  YYMMDD, OTRR's episode number, title, quality, size, length, sometimes
  "AFRS"/"AFRTS"), and most repeat it in the composer tag with the full
  date, the stars (`wGreerGarson`) and transfer notes. The inbox reads
  them: series, episode number, title, the full date (only when the
  composer's date or the date tag's year confirms the century), the stars
  as Cast (spaced at the capitals, spelled as the tags spell them: no
  corrections, no looking anything up), AFRS/AFRTS as the network (other
  files' network stays empty: "CBS" would be the app's guess), and as
  Notes the full comment (no web addresses) and remarks in brackets, not
  collectors' shorthand ("UPGRADE-2"). OTRR's "Main Folder - Network"
  artist is no longer taken as the series. Files already waiting whose
  title is still the tag's whole line are read again once.
  iTunes' hidden comments (`iTunNORM`: rows of numbers) are no longer
  taken as a file's comment, anywhere.
- **Second looks** (owner, 2026-12-23; `app/inbox_checks.py`): the inbox
  points out, and never fixes by itself:
  - **Series and title swapped:** some sets put each episode's name in
    the artist tag and the show in the title tag. When 3 or more cards
    share one title, nearly all their series differ, and each file's
    name has both, a notice offers one "Swap series and title" button.
    A "(000)" (an audition) is taken off titles like other numbers.
  - **A date out of line:** in a series of 5 or more numbered, fully
    dated cards whose dates mostly run in step with the numbers, a card
    whose date breaks the line gets a note naming its neighbours' dates
    (and the file name's date, if it differs and fits). The owner decides.

#### 4d — Overnight broadcasts ✅ *done*
- Start time + length, so a broadcast that crosses midnight is one
  broadcast, shown with its end on the next day.
- **Try it:** set a start time on a long file and see the end time on the
  next day.
- Notes: the episode stores only its start (date, time, zone); the length
  is the recording's length (no separate "length on air" field for now; in
  4e a grouped episode's length is the sum of its parts). The end is shown
  as "until about 3:00 AM on Friday, May 3rd", worked out in the episode's
  time zone so nights when the clocks change come out right. The `tzdata`
  package carries the time zone rules so this also works on Windows.

#### 4e — Multi-part broadcasts ✅ *done*
- Group files ("Hour 1", "Hour 2", …) into one episode that plays straight
  through, while still remembering each file.
- **Try it:** group three files and play them as one.
- Notes: grouping is by hand, from a file's page ("Group with other
  files…"), choosing among nearby files in the same folder. Parts play in
  file-name order ("Hour 2" before "Hour 10"); each file gets a
  `part_number` (database version 4). The group keeps the details of the
  episode it was made from; series, title and date from tags come from
  part 1, and Notes gather the descriptions of all parts (each different
  one once, labelled "Part 1:", "Parts 2 and 3:"; owner's choice). The
  library shows a group as one row with its total length; the overnight end
  time uses the total too (owner's choice: the recordings' length decides
  the end time, even if commercials were cut; no separate "length on
  air"). Grouping counts as a manual edit, so a missing
  part is kept (and skipped when playing). Guessing groups from file
  names came later, as suggestions the owner approves (see "Suggested
  groups" below, v1.1 and v1.2).

### Phase 5 — Browse like Plex
Split into four smaller steps, done in order.

#### 5a — Series list and series pages ✅ *done*
- A list of series with totals (episodes, listening time, size, years).
- Series page with its episodes in air-date order (each links to its
  episode page, which already exists).
- **Try it:** open the Series list, pick a series, and see its episodes
  in the order they aired.
- Notes: a series is every episode with the same Series name, exactly
  as typed (joining two spellings means renaming; bulk renaming is Phase
  6). Names sort ignoring "The/A/An". Episodes without a series are
  listed last as "No series yet". Within a series: full dates in order,
  then within each year those known only to the month or year, then
  undated ones by episode number (as a number) and title. A menu (Library
  · Series) is in the top bar; series names in the library and on
  episode pages link to the series.

#### 5b — Artwork from the files and folders ✅ *done*
- Pictures stored inside the audio files, or an image in the folder
  (`cover.jpg`, `folder.jpg`...), shown as tiles in a series grid.
- **Try it:** see the series grid with pictures.
- Notes: pictures are read from MP3/WAV/AIFF (ID3), FLAC, M4A and
  Ogg/Opus files (not WMA), and from `cover`, `folder`, `front`,
  `poster`, `album`, `artwork` + `.jpg/.jpeg/.png/.webp` in a folder (or
  a folder above it, but not the very top of the library). The app keeps
  600-pixel JPEG copies in `data/artwork/`, named by a fingerprint of the
  picture, so a logo shared by many files is kept once. A series uses its
  main folder's picture first, then one from inside its files; an episode
  uses its own (first part's) picture first, then its folder's. Series
  without a picture get a coloured square with their initials. The
  Series page shows tiles, or a list. Database version 6 adds the
  pictures and makes the next scan read every file once more.
- Found while trying 5b: a browser tab opened before an update kept the
  old stylesheet (htmx only swaps the middle of the page), so the new
  tiles looked broken in Chrome. Now the stylesheet and scripts carry a
  version in their address, and a tab from before an update reloads the
  page it's going to by itself.
- Owner's choice: the Series tiles are the front page (`/`); the file
  list moved to `/library`. The menu reads Series · Library. (Later
  the home page took `/`, and the series moved to `/series`; see
  section 4.)

#### 5c — Uploading artwork ✅ *done*
- Upload your own picture for a series (kept in the data folder, never
  in the library).
- **Try it:** give a series without a picture one of your own.
- Notes: "Change picture…" on a series page. JPEG, PNG or WebP, up to
  30 MB; the app keeps a 600-pixel copy in `data/uploaded-artwork/`
  (needs backing up, unlike `data/artwork/`). Phone photos are turned the
  right way up. An uploaded picture wins over the library's, for the
  series and for **every** one of its episodes, even those with a
  picture inside their files (owner's choice, 2026-11-13: so all of a
  series' episodes look the same; also each episode's picture in podcast
  feeds). Renaming
  every episode of a series carries its picture to the new name. Database
  version 7 adds the `series_art` table. Pictures for single episodes
  aren't offered (could be added later).

#### 5d — Phone-friendly layout ✅ *done*
- Check every page on a phone, and fix what doesn't fit.
- **Try it:** browse your collection on your phone.
- Notes: checked every page at phone size (390 pixels wide). On touch
  screens everything tappable is at least 44 pixels; text boxes use
  16-pixel text so iPhones don't zoom in; the series list hides its
  Years column on phones so names don't break mid-word. The player bar
  shows the show's picture, and so does the phone's lock screen
  (`/files/{id}/art` finds an episode's picture).
- The browser's own audio controls were too small on the iPhone, so the
  player bar has the app's own: a big Play/Pause button, back 15 s and
  forward 30 s buttons (also on the lock screen), and a wide progress
  bar with a big handle.

### Phase 6 — Bulk editing, search, CSV import
Split into three smaller steps, done in order.

#### 6a — Bulk editing ✅ *done*
- Tick several episodes (or all of a series) and set details for all of
  them at once: series, station/network, host, cast, notes, and a start
  time with time zone.
- Rename a whole series in one step.
- **Try it:** fix a network on many episodes at once; rename a series.
- Notes: tick boxes on series pages and the library ("tick all" ticks
  the page); "Edit all N…" on a series page takes every episode of the
  series, across pages. Each detail: leave as it is / change to / empty
  it. A start time only goes on episodes with a full air date (the rest
  are counted and reported). Changed details count as manual. "Rename…"
  renames every episode of a series (typing another series' name joins
  them); an uploaded picture follows. Titles, episode numbers and dates
  are per-episode and not offered for bulk editing.

#### 6b — Search ✅ *done*
- Search box across titles, series, cast, host, notes (SQLite FTS5).
- **Try it:** search for an actor's name and find their episodes.
- Notes: a search box in the top bar (its own row on phones) and a
  `/search` page. It searches titles, series, cast and host, station,
  episode numbers, notes and file names. Every word must match, in any
  order; the end of a word can be left off; accents and capitals don't
  matter; "quoted words" must be together. Best matches first (a match in
  the title counts most), with highlighted snippets; matching series are
  shown as tiles above. The index (`episode_search`, database version 8)
  is updated automatically whenever episodes or files are saved.

#### 6c — CSV import ✅ *done*
- Import an episode log (a CSV spreadsheet) with a preview before
  anything is saved.
- **Try it:** import an episode log for a series.
- Notes: "Import spreadsheet…" on the Library page. Commas, semicolons
  or tabs; Excel's text encodings. Columns are recognised by common names
  (Series/Show, Date/Air Date, Ep/#, Title, Starring/Cast/Guests,
  Description/Notes, Network/Station, Host, Time, Zone, File) and can be
  changed on the preview. Rows match an episode by file name, else series
  + full air date, else series + episode number; a row fitting several
  episodes isn't matched. An optional "Series" box fills in rows without
  one. Dates: 1939-04-14, 4/14/1939 and 4/14/39 (American order, two-digit
  years as 19xx), April 14, 1939, 14 April 1939, April 1939, 1939. Empty
  cells change nothing; rows replacing the owner's own values start
  unticked; rows with unreadable values can't be saved. Imported values
  count as manual. The uploaded file waits in `data/imports/` and is
  deleted after saving (or after a day). Built for common formats without
  a real log to test with: adjust when the owner tries one.
- A "Download an example spreadsheet" button gives a CSV with every
  column the app understands and one example row (a made-up series, so
  importing it unchanged touches nothing).

### Phase 7 — Upload inbox
Split into two steps. Owner's choice (2026-11-05): the whole library is
mounted writable, and approved files go into `library/<Series>/` next to
existing ones (they keep backups and snapshots). Adding never overwrites
anything. (Changing files already in the library came later, as the
exceptions in section 3.)

#### 7a — Upload and review ✅ *done*
- Upload files through the web page into the inbox (`/srv/airwave/inbox`,
  `AIRWAVE_INBOX`); fix the details worked out for each; reject (delete
  from the inbox). The library isn't touched.
- **Try it:** upload a few files, fix their details, reject one.
- Notes: an "Inbox" menu item. Only audio files are accepted; names are
  made safe and never overwrite (a number is added). Uploads are written
  under a hidden name until complete. Files copied into the inbox by hand
  appear too. Details come from tags first, with the file name filling
  gaps and giving the date if fuller. Each waiting file can be played. The
  `inbox_items` table (database version 9) holds the details. Big batches
  work: hundreds of waiting files, and over 1,000 uploaded at once (fixed
  2026-11-10; the web framework's usual limit of 1,000 boxes per page is
  raised, since the app runs in one household).

#### 7b — Add to the library ✅ *done*
- Approve files: moved into `library/<Series>/`, scanned, with the
  details confirmed in the inbox saved on their episodes.
- **Try it:** upload a few files from your laptop, fix their dates, add
  them to the library.
- Notes: an "Add to library" button on each waiting file, and "Add all" for
  every waiting file at once (both save what
  was typed first). The file goes into the folder holding most of its
  series' recordings; if the series is new, a folder named after it
  (made safe); with no series, `Unsorted`. Names are never reused. Between
  disks the file is copied under a hidden name, then renamed, then removed
  from the inbox. Only that one file is read (no full rescan). Its details
  count as manual edits. The library is mounted writable in
  `compose.yaml`.

### Phase 8 — Continue listening ✅ *done*
- Save playback position; "Continue listening" row on the home page.
- Mark as played / unplayed.
- **Try it:** stop halfway through an episode, come back later, resume.
- Notes: the player reports its place (part + seconds) every 10 seconds,
  on pause, when switching episodes and when the page is hidden. Play
  picks up 3 seconds before that place (a later part's own button only
  resumes within or after that part). Under 10 seconds in doesn't count as
  started. Hearing the last part to its end marks the episode played;
  playing it again un-marks it. "Mark played" / "Mark not played" (or
  "Start over") on the episode page and for ticked episodes. Lists show
  "✓ Played" or the time left. The `listening` table (database version
  10) is removed along with its episode.

### Phase 9 — The calendar ✅ *done*
- Month view, then week view, then day view.
- 9a (month view) ✅ *done*: "Calendar" in the menu; a month grid (weeks
  start on Sunday) with the number of episodes each day (titles on wide
  screens), then the month's episodes day by day in time order (unknown
  times last), then "Sometime in <month>" for those with no day. Episodes
  with only a year are counted, never placed. ← / → for the next month;
  "Earlier/Later recordings" jump over empty months; a month + year box
  jumps anywhere. Opens on the most recent month with recordings. Code in
  `app/airdates.py`.
- 9b (week view) ✅ *done*: `/calendar/week?date=…` shows Sunday to
  Saturday around any date (typed any common way, e.g. 10/30/1938). Each
  day's episodes in time order with their span ("10:00 PM – 1:00 AM (next
  day) US Pacific": start plus the recordings' length). Days stack on
  phones, seven columns on wide screens. Previous/next week, jumps over
  empty weeks, "Month view"; the month view has "Week view" and a "Week"
  button on each day. Episodes with no known day are counted with a link
  to their month.
- 9c (day view) ✅ *done*: `/calendar/day?date=…` lists the day hour by
  hour ("8 PM"), by each show's own local time (a note says so when zones
  are mixed), then "Time unknown". Shows from the night before still on
  after midnight appear first as "Continued from the night before".
  Previous/next day, jumps over empty days, Week and Month view buttons;
  day headings in the week and month views link to their day.
- Correct handling of partial dates, "time unknown", time zones, and
  overnight shows.
- **Try it:** open the week of a famous broadcast and see everything you own
  from that week.

### Phase 10 — Writing tags back and renaming files ✅ *done* (v2.0)

Left out of v1.0 (owner's decision, 2026-11-07) and built for v2.0. Both
parts change files that are already in the library, so each is an
exception in the ground rule (section 3).

Rules for both parts:
- Always an **explicit action**: one episode, ticked episodes, a series, or
  the whole library. Never automatic, never during a scan.
- A **preview page first**, listing every file and exactly what will change.
  Nothing happens until it's confirmed.
- Only files inside the library are touched. The sound itself is never
  re-encoded.
- Large batches run with progress shown and can be stopped partway. A
  stopped batch leaves every file either fully done or untouched.

Whole-library runs of both parts live on the hidden **Advanced page**
(`/advanced`, see "Later" below). Everyday pages offer only one episode,
ticked episodes, or a series.

#### 10a — Write details into the files' tags ✅ *done*
- Save the app's details into each file's own tags: the standard tags
  (title, artist/series, year...) plus the Airwave tags (section 5), so
  other players and other Airwave servers can see them.
- Reuse `app/tagging.py`, which already does this for export copies
  (Phase 11). The difference is that here it writes to the originals.
- After writing, the next scan sees the files as changed. It must not undo
  the owner's edits (manual details still win, section 5).
- **Try it:** write tags to one episode, open the file in another player
  (VLC, iTunes/Music), see the new details.
- **Step 1 ✅ *done*: one episode.** On an episode's page, **☰ Actions →
  Write details into the file…** (or "files…" for an episode in parts)
  opens `/tags/write`, a preview: each file, and a table of each usual tag
  (title, artist, album, date, comment, track) as it is now and as it
  will be, with the Airwave tags in a fold-out. Files already up to date,
  missing, or that can't hold tags are said so and left alone; an episode
  with no details has nothing to write (a lone ID would be no use).
  **Write the details into N files** does it. Notes (`app/tagwriting.py`):
  the episode gets its permanent ID first (as exports do). Each file is
  copied to a hidden `.tagging-…` file beside it, the tags are written
  into the copy, the copy is checked (it opens, and is as long as the
  original), and it replaces the original only if the original hasn't
  changed meanwhile; all with the scan lock held. The app's record of the
  file (size, time, tags) is updated in the same step, so the next scan
  doesn't see a changed file and nothing the owner typed is undone.
  Hidden copies left by a restart are cleared at start-up. Checked on
  copies of real files: the sound is identical afterwards, and cover art
  and other tags (genre, the original comment) are kept.
- **Step 2 ✅ *done*: many at once.** **☰ With ticked → Write details
  into files…** (series and Library pages) and a series page's **☰
  Actions → Write details into files…** open the same preview. With more
  than one file it starts with a summary (how many will be written, which
  tags change and in how many files, how many are already up to date,
  have no details, or can't be written), then shows the changes for the
  first 50 files and counts the rest. Up to 10 files are written straight
  away; more run in the background on a progress page (`/tags/writing`,
  updating every 2 seconds, which can be left) with **Stop writing**.
  Afterwards it says how many were written and lists any files left
  alone, with why. Notes: one batch at a time (the preview says so if one
  is running). The batch is kept in memory, not the database: after a
  restart it's simply gone, every file it reached fully done and the rest
  untouched; running it again skips files already up to date. Whole-library
  runs are left for the Advanced page.

#### 10b — Rename and organise files from the database ✅ *done*
Like the "organise my music folder" feature in classic MP3 software
(Winamp, iTunes, MusicBrainz Picard): file names and folders follow the
app's details.
- A **naming pattern**, fixed rather than a setting (owner's choice, see
  step 1): `Suspense/Suspense - 1943-05-13 - Donovan's Brain.mp3`.
  Multi-part episodes add `- Part 1`, `- Part 2`...
- **Never invent dates** (ground rule): a partial date is written as known,
  e.g. `1943` or `1943-05`. Empty fields are left out cleanly, with no
  stray dashes or brackets.
- Names are made **safe on Windows and Mac too**: characters like `: ? " / \`
  are replaced, and names are kept to a sensible length.
- **Clashes** (two episodes that would get the same name) get a number
  added. An existing file is never overwritten.
- **The app updates its own records in the same step**, so edits, listening
  history, artwork and podcast feeds keep working. Feed entries use file
  IDs, not names, so podcast apps won't see "new" episodes. (Renaming files
  *outside* the app would look like delete-and-add to the scanner, and the
  details would be lost. That's why the app has to do it.)
- **An undo record**: every rename (old name → new name) is kept, so a batch
  can be put back.
- Folders left empty by a move are removed. Pictures in a folder
  (`cover.jpg`...) move along with the recordings.
- Caveat: other programs that point at the old file names (another
  player's playlists, for example) will lose track of them.
- **Try it:** preview renaming one series, confirm, check the files on
  disk, then undo it.
- **Step 1 ✅ *done*: the pattern, the preview, renaming and putting back.**
  The pattern (owner's choice, 2026-11-10) is fixed, not a setting:
  `<Series>/<Series> - <air date> - <title>.<ext>`, e.g.
  `Gunsmoke/Gunsmoke - 1952-09-13 - Home Surgery.mp3`; the date is
  year-month-day (so files sort in air-date order) and only as far as
  known; parts end `- Part 1`; no series means no series in the name and
  the `Unsorted` folder; an episode with neither a date nor a title is left
  alone. Names are cleaned for Windows and Mac (`:` becomes ` - `, `/ \ |`
  become `-`, `? * " < >` are dropped) and kept to 180 characters.
  Offered from an episode's **☰ Actions → Rename the file from the
  details…**, a series' **☰ Actions → Rename and organize files…** (the
  series' own "Rename…" is now "Rename the series…"), and **☰ With ticked
  → Rename and organize files…**. `/organize` shows a summary and a table
  of old and new names (first 300, the rest counted); files missing,
  waiting to be converted, already named, or without details are left
  alone and said so. Renaming is done straight away (a rename on the same
  disk is instant). Notes (`app/renaming.py`, database version 22:
  `rename_batches`, `renamed`): each move is written down (`done` false),
  then the file is renamed (never across disks, never over another
  file), then the app's record of the file and the note are updated
  together. At start-up, notes not marked done are tidied: the file moved
  (record updated) or didn't (note forgotten). Taken names (a file on the
  disk, another recording the app knows, or another file in the batch) get
  ` (2)`, ` (3)`. Folder pictures move along only when every recording in
  their folder went to the same new folder; folders left completely empty
  are removed; a scan then picks up the pictures. The result page has
  **Put them back**, which moves the batch back newest first, skipping
  files moved again since or whose old name is taken. Checked on copies of
  real files (RUSC.com's Gunsmoke and One Night Stand): renamed, played,
  put back. Note: the RUSC.com files' own tags have the
  date inside the title, so tidy details before renaming.
- **Step 2 ✅ *done*: past renames.** `/organize/history` (Library's **☰
  Actions → Past renames**, and linked from the rename pages) lists the
  last 100 batches, newest first: what was renamed and when, the files in a
  fold-out (old and new names, those put back marked), and **Put them
  back** for any batch not fully put back yet. The whole-library version
  is left for the Advanced page.

### Phase 11 — Export and import
- 11a (export) ✅ *done*: "Export…" on a series page and "Export ticked…"
  in the tick-box toolbar open a summary (episodes, recordings, size);
  "Download zip" streams the zip while it's made: each recording is copied
  to `export-temp/` in the data folder, tagged (`app/tagging.py`), stored
  (no compression), and deleted. Zip: `<Series>/<file>`, `manifest.json`
  (format "airwave-archive-export", version 1), `pictures/`, `README.txt`.
  Episodes get a permanent ID (`episodes.uid`, database version 11) the
  first time they're exported.
- 11b (import) ✅ *done*: the inbox's upload takes zips (`app/zipimport.py`);
  a zip copied into the inbox folder gets an "Unpack" button. Recordings
  are unpacked into the inbox (folder names in the zip ignored, names made
  safe, free space checked first) and the zip is deleted. From an Airwave
  zip, the manifest (or, for a lone tagged copy, its Airwave tags) fills
  in the inbox boxes; the other details (time, station, host, cast, notes,
  ID, part, series picture) wait in `inbox_items.extra_json` (database
  version 12) and are saved as manual edits when the file is added. An
  air time is kept only if the date wasn't changed in the inbox. A file
  whose episode ID is already in the library is marked "Already in your
  library" and can only be rejected ("Add all" skips it; one button
  deletes them all); a part an episode is still missing joins it. A series
  picture is used only if the series has none.
- Export selected episodes or series as a zip of tagged copies + manifest.
- Import an Airwave zip through the inbox, with duplicates detected.
- **Try it:** export a series, import it on a second test server (or a
  fresh install), and see it arrive fully labelled.

### Phase 12 — Podcast feeds (RSS)
Owner's request (2026-11-07): a **Feeds** menu entry; the app makes RSS
feeds of episodes for podcast apps, from whole series or ticked
episodes, with basic details to edit, publish, manage and delete them.
Apple Podcasts on the owner's iPhone comes first: it reads LAN-only
plain-http feeds and their artwork fine (the owner has done so for years
with WordPress's Seriously Simple Podcasting), so feeds are standard RSS
2.0 with Apple's `itunes:` tags. Cloud-based podcast apps (Pocket Casts,
Overcast...) can't reach a home server.

Decisions (owner, 2026-11-07):
- **Dates (option A):** an item's date is when it was added to the feed,
  never an invented air date. Episodes already in the series when the
  feed is made count as added then, one second apart in air-date order
  (so apps keep that order); later ones, when they arrived in the
  library. The real air date (and time, station, cast, notes) is only in
  the episode's description.
- **Names:** the podcast's name starts as the series name (changeable);
  each item's name is the episode's title in Airwave Archive. An episode
  in several parts is one item per part ("Title (part 1 of 2)").
- **Drafts first:** a feed's address works only once it's published.
- **Oldest first (option A):** feeds are "serial" shows, so Podcasts
  lists them in air-date order with each episode's parts 1, 2, 3, and
  plays on to the next; episodes added later come at the end.
- **QR code** on the feed page (`podcast://` address, opens Podcasts).
- Each feed has a private address with a long random token (podcast apps
  can't log in); `itunes:block` keeps it out of Apple's directory. The
  addresses use the server name the page (or podcast app) used.

- 12a (series feeds) ✅ *done*: **Feeds** in the menu (list of feeds,
  draft or published); "☰ Actions → Make a feed…" on a series (name and
  description); a feed's page (Publish, ☰ Actions: edit name and
  description, unpublish, delete), with "Add it on your iPhone": QR code,
  "Open in Podcasts", the address with a Copy button, and steps for
  "Follow a Show by URL". The feed is `/feeds/<token>/feed.xml`, its
  recordings `/feeds/<token>/audio/<file id>.<ext>` (only while
  published, only that feed's recordings). Files Apple's app may not play
  (not MP3/M4A/AAC) are pointed out. A feed follows its series when it's
  renamed. Deleting a feed never touches recordings. Database version 14
  (`feeds` table). `app/feeds.py`; QR codes by segno.
- 12b (hand-picked feeds) ✅ *done*: "☰ With ticked → Make a feed…"
  (name suggested when they're all one series) and "Add to a feed…"
  (choose a hand-picked feed; ones already in it are skipped; new ones go
  at the end). A hand-picked feed's page lists all its episodes with
  ticks to take some out (never out of the library). Episodes deleted
  from the library drop out (`feed_items` rows go with their episode;
  database version 15). Each batch is a second apart per part in
  air-date order. The picture is the first episode's series picture.
- 12c (editing and extras) ✅ *done*: "Edit details…" adds an author
  (empty: "Airwave Archive") and the order: oldest first (a "serial"
  show, the default) or newest first (an "episodic" one); parts read 1,
  2, 3 either way (in newest first, part 1 gets the latest second).
  "Change picture…" uploads a picture for just that feed (kept with the
  uploaded series pictures), or goes back to the series' picture. "New
  private link…" (after a confirmation page) gives the feed a new token;
  the old address stops working. Database version 16 (`feeds.author`,
  `art_hash`, `newest_first`).
- Not done (offered, not asked for): a setting to fix the feed address
  (e.g. always the Tailscale name) instead of using the address the page
  was opened with.
- **Try it:** make a feed of a series, publish it, add it on the iPhone
  (QR code), and play an episode in Podcasts.

### Rolling feeds (owner's request, 2026-11-22)
A feed is either **All at once** (as before: everything is there when it's
published) or **Rolling**: episodes come out a few at a time on a
schedule, like a station rerunning a series, so a new one is waiting each
morning or each week.

**A major feature** (owner, 2026-11-22): the owner's original idea for
this project, about 30 years ago, was that the calendar would be its
"killer app". Rolling feeds are the full realization of that idea:
radio coming back on a schedule. Most people won't use Tailscale; they'll
use Airwave Archive as a podcast feeder that fills their phones overnight
while they sleep. (The mobile version stays and keeps being refined.)

Decisions (owner, 2026-11-22):
- **Chosen when making the feed** (Rolling is picked to start with, owner's
  choice 2026-11-22), or while it's still a draft. A rolling
  feed can later be switched to All at once (the rest come out then); not
  the other way (episodes would vanish from podcast apps).
- **Schedule:** every day, weekdays, weekly on a chosen day, or every N
  days; a release time (**3:00 AM** to start with, so podcast apps have
  it by morning); a **time zone** chosen with it (the app's usual list;
  the last one used is suggested next time, else **US Central**). One episode per
  release. **How many to start with** come out when it's published.
- **The clock starts when the feed is published.**
- **Order:** the feed's usual order, oldest first. An episode in several
  parts comes out all at once. A new episode added to a series feed takes
  its air-date place among those still waiting (rare: OTR collections are
  fairly complete); nothing already out is reshuffled.
- **Podcast apps see only what's out**, each dated with its release
  time (never an air date). Releases due while nobody asked (the server
  was off, the phone didn't check) come out, with their own times, the
  next time the feed is read.
- **Feed page:** a status line ("12 of 52 out · next: …, Tuesday at 6:00
  AM"), **Release more now** (with a number), **Pause** / **Resume**.
  Resuming carries on with the next episode at the next release time; the
  ones missed while paused don't all come out at once.
- **No background helper:** what's due is worked out whenever the feed
  or its page is opened, and each release is written down (episode and
  time), so what's out never changes afterwards.
- **Phone:** the status line only, no buttons.
- Tests cover time zones, the clock changes in spring and fall, and
  weekdays.

Steps:
- Step 1 ✅ *done* (2026-11-22): Rolling feeds with a daily schedule: the
  choice when making a feed ("How episodes come out", the schedule
  folded away until Rolling is picked), release time, time zone, how
  many to start with; the status line, Release more now, and the feed's
  list (what's out, with the day it came out, then what's coming).
  Database version 26 (`feeds.rolling` and `roll_*`, `feed_releases`).
  Going back to a draft and publishing again carries on from then (the
  missed releases don't all come out). `app/rolling.py`.
- Step 2 ✅ *done* (2026-11-22): the other schedules: every weekday
  (Monday to Friday), **Weekend Warrior** (Friday, Saturday and Sunday;
  owner's idea), once a week on a chosen day, every few days (2 to
  365, counted from the day it was first published: `feeds.roll_since`,
  database version 27). The schedule can be changed after publishing.
- Step 3 ✅ *done* (2026-11-22): **Pause releases** (☰ Actions; what was
  due comes out first) and **Resume** (a button in the status while
  paused; carries on from then). Release more now still works while
  paused. **Let everything out (All at once)…** (☰ Actions, after a
  confirmation page): the waiting episodes come out now and it becomes
  an ordinary feed; episodes already out keep their dates (their
  `feed_releases` rows stay), later ones appear straight away.
- Step 4 ✅ *done* (owner's request, 2026-11-27): **Skip the first N
  episodes**, for a series already partly heard, here or on another
  platform (that's why it's always there, not only when episodes are
  marked played here). Rolling feeds only (owner's choice), on the form
  when making or editing one, any time.
  - The owner types a number; the line under it says, as it's typed,
    which episode the feed starts with ("Starts with: the 21st of 51,
    *Title* · 1952"), or once it's rolling, which comes out next. Only
    episodes with a recording are counted; an episode in parts counts
    once. Skipping every episode says so.
  - A hint when episodes of it were marked played here: "You've played
    up to the 5th here (*Title*)" with a **Skip 5** button that fills in
    the number. Not shown when the number already matches.
  - Skipped episodes are written down (`feed_skips`, database version
    30; `feeds.roll_skip` keeps the number as typed), so a recording
    added to the series later doesn't shift which ones are skipped. They
    never come out in this feed, even after **Let everything out**.
  - Changing the number only moves episodes not out yet: what's out
    stays out; a lower number puts skipped ones back in the queue, next
    in line. A draft switched to All at once skips nothing.
  - The feed's page says how many are skipped.

#### Your time zone ✅ *done* (owner's idea, 2026-11-22)
On the **Settings** page (below). It's the starting choice for new
rolling feeds and the "On this day" feed (US Central until it's set);
feeds that exist keep their own, changed on their own pages.

### Settings page ✅ *done* (owner's request, 2026-11-22)
A **cog** in the top bar, between the light / dark switch and the search
box (not on the phone: it's for listening), opens **Settings**
(`/settings`, `app/settings.py`, kept in the `settings` table):
- **Your time zone** (above).
- A red **Advanced Tools** button to the Advanced page, whose "← Settings"
  button leads back.
- Later: **a name setting** (for the feeds' default name or author, like
  "Ramsey's Airwave Archive"): the owner is still thinking about it.

#### "On this day" ✅ *done* (owner's idea and decisions, 2026-11-22)
A feed that's always there at the **top of the Feeds list**, made by the
app itself (`app/onthisday.py`; `feeds.kind = "on_this_day"`): each day
it brings the episodes of the chosen series first broadcast on that day,
in any year. Subscribe to it or not; it can't be deleted. It starts as a
draft like any feed (Publish to switch its address on).
- **Its own edit page** (☰ Actions → Choose series…): tick boxes for
  every series (with how many have a full air date), and when the day
  turns over. It starts with **no series ticked**. Ticks can change any
  time: a series ticked today brings its anniversaries from today (not
  earlier days); unticking takes its episodes out of the feed (a podcast
  app keeps what it downloaded). Kept in `feed_series` (series name and
  when it was ticked); renaming a series moves its tick.
- The day turns over at the **release time in its time zone** (3:00 AM US
  Central to start, like rolling feeds).
- It holds the **last 7 days**, so a phone that missed a day catches up.
- Items are titled with the **year first**: "1944 · Suspense: Donovan's
  Brain" (the series left out when the title starts with it). Dated when
  their day came out, newest first; the real air date is in the
  description.
- Only episodes with a **full air date** (day, month and year).
- **February 29th** broadcasts come out on February 28th in other years.
- Worked out whenever it's read; nothing runs in the background.
- **A warning when a day could bring too many** (owner's idea and
  decisions, 2026-11-22): if the ticked series could bring **more than 10
  episodes on one day** of the year (a show in parts counts once), a
  warning box appears **above both Save buttons** on the edit page,
  checked again **as boxes are ticked** (before saving). It names the
  series to blame, with its busiest day and years ("Coast to Coast AM
  alone has up to 15 on one day (November 22nd, from 1993 to 2007). It
  might be better as a feed of its own."), or, when no one series is
  too big but together they are, the busiest day and the series bringing
  the most. Only a warning: saving still works. No cap on the feed, and
  no "make it its own feed" button (owner's choices).

### Suggested groups (v1.1 and v1.2)
Owner's request, 2026-11-08: find files that are probably parts of one
broadcast and suggest grouping them. **Never group without approval.**

#### Step 1 (v1.1) — Find possible groups ✅ *done*
- **Library → ☰ Actions → Find possible groups** checks the whole
  library and opens the **Suggested groups** page (`/groups/suggested`).
- A set is suggested when its files are in the same folder (uploads are
  filed into their series' folder, so an upload's parts end up together),
  with names identical (ignoring capitals) except for one part marker:
  `Hour 1`, `Hr. 2`, `Part 3`, `Pt 4`, `Part 1 of 3`, `(1 of 2)`,
  `Side A` / `Side B` (or `Side 1`). The numbers must run 1, 2, 3… with
  none missing or doubled, match an "of N" total if there is one, and be
  24 or fewer. Files' date tags, where present, must agree. Files already
  in a group, or missing, are left out.
- Each suggestion has a tick box (ticked to start) and a **Dismiss**
  button; **Approve ticked** groups the ticked ones, the same as
  grouping by hand (the first part's episode and details are kept; a
  warning shows if a later part has details the owner typed). Dismissed
  sets are remembered (`group_dismissals` table, database version 17) by
  a fingerprint of folder and file names, so a set that later gains a
  new part is suggested again. The code is in `app/grouping.py`.
- **Try it:** split a grouped show (its page → Group with other files…,
  untick all but one), then Find possible groups, and approve it.

#### Step 2 (v1.2) — Suggestions after scans and in the inbox ✅ *done*
- After a scan, a notice on the Library page when there are new
  suggestions (leading to the Suggested groups page).
- In the inbox, files that look like parts of one broadcast are shown
  together in the review list, so an approved group goes into the
  library as one episode.
- Notes: "new" means not yet shown on the Suggested groups page (opening
  it counts as seeing them; `group_seen` table, database version 18). In
  the inbox the same rules apply, with the inbox counting as one folder
  and the dates worked out for each file (from its name or tags) having
  to agree; files from an Airwave export are left out (they know their
  own parts). Each suggested group sits in a box with a tick box
  (ticked to start) and **Dismiss**. While ticked, **Add all**, or
  **Add to library** on any of its files, adds the whole group: all go
  into the first part's folder, then they're grouped with part 1's
  details (a trailing "Hour 1" is dropped from its title). Unticked or
  dismissed, they go in one by one. A set dismissed in the inbox isn't
  suggested again once it's in the library.
- **Try it:** upload "Hour 1", "Hour 2", "Hour 3" of one show, leave the
  group ticked, press Add all: one 3-part episode.

### Phase 13 — Converting other formats with ffmpeg
Prompted by Lone Ranger episodes in `.mkv` (2026-11-07). The Mac's upload
window greys them out, because the inbox only accepts audio file types.

**Decisions (owner, 2026-11-08):**
- Converted: formats that can't be used or play badly: MKV/MKA, WebM,
  MP4 video, RealAudio (`.ra`, `.rm`), WMA, Ogg (`.ogg`, `.oga`), Opus.
  ~~Lossless FLAC, WAV and AIFF are left alone (they play nearly everywhere;
  converting would lose quality).~~ *Changed 2026-11-09 (13e):* FLAC, WAV
  and AIFF are converted too (podcast apps can't play them, and they're
  very big).
- Sound that's already MP3 or AAC is copied unchanged into `.mp3` /
  `.m4a`; everything else becomes MP3 (mono if the original is mono, at
  a bitrate with a little headroom over the original's, at most 128 kbps).
- The inbox deletes the uploaded original once its conversion succeeds.
- Scanning files added straight to the library is an advanced technique:
  odd formats found that way are converted in place and the originals
  deleted, after warnings and a confirmation page (see section 3).
- The upload window's file filter must let every one of these formats be
  picked (extensions plus the type names systems use; and a "Let me
  choose any file" box that turns the filter off as a fallback).
- Converting runs in the background, and the owner is told the files
  won't be available until it's done.

#### 13a — ffmpeg in the app, and what's inside each file ✅ *done*
- ffmpeg is in the Docker image (Debian's package: the image grew from
  about 277 MB to 905 MB). Where it is comes from `AIRWAVE_FFMPEG` (the
  program's full path) or the usual places; without it the app still
  runs and says converting isn't available.
- The inbox accepts the formats above (uploads, zips, and files copied
  into the inbox folder). For each, ffprobe looks inside and the inbox
  says what it is and what converting will do ("WebM file (a still
  picture with sound). Its sound is Opus, 40 kbps, mono. It will be
  converted to MP3 (mono, 56 kbps)."), or that it can't be read. Their
  tags and length are read with ffprobe when the usual reader can't.
- Until 13b they wait in the inbox: no Play or Add button, and Add all
  leaves them. The plan is kept on the inbox item (`convert_json`,
  database version 19). Code: `app/convert.py`.
- **Try it:** upload one of the Lone Ranger `.webm` files and read what
  the inbox says about it.

#### 13b — Converting in the inbox ✅ *done*
- A work queue (kept in the database, so it survives a restart) that
  converts one or two files at a time in the background; a notice on
  upload that the files need converting and will appear when ready
  (the page can be left); progress for each file; Cancel; plain error
  messages. The original is deleted once the new file has been checked.
  Converted files then join the usual inbox list (and group suggestions).
- Notes: several files at once since 2026-11-13 (owner's choice): one
  helper for each core the app may use, minus one, so a core stays free
  for the pages (`converting.helpers`; a 2-core machine still converts
  one at a time). Making an MP3 uses one core per file, so this is what
  speeds up a big batch. Taking the next file is done under a lock, so
  two helpers never take the same one; watching the inbox folder has a
  helper of its own. (Measured on the dev VM: about 32 seconds to
  re-encode 40 minutes of Opus to MP3, under a second to copy MP3 sound
  out of a container.) Files join the queue as soon as they're in the
  inbox (uploads, unpacked zips, and files copied into the folder: the
  helper looks there every 30 seconds). The queue is
  `inbox_items.convert_status` (waiting / converting / failed /
  cancelled), with progress and the error (database version 20); a
  restart puts a half-done file back to waiting and clears half-made
  files. The new file is made under a hidden name, checked (it opens,
  holds sound, and its length is within 2 seconds or 1% of the
  original's), then takes the original's name with the new extension (a
  number is added if taken); the original is deleted and the waiting
  file's details, including anything typed, move to the new file. The
  inbox shows a box that updates every 3 seconds; when it's done,
  "Show the converted files" saves what was typed and reloads. Each file
  has Cancel converting (or Try again after a failure or cancel); a
  failure keeps the original and shows why. Code: `app/converting.py`
  (the queue and helper) and `app/convert.py` (the ffmpeg command and
  the check).

#### 13c — Pictures from "videos" that are just a still image ✅ *done*
- That picture becomes the episode's artwork. Better still-picture
  detection (some files hold a picture as an unchanging video track).
- Notes: the picture is stored inside the new MP3 or M4A as its cover
  art (front cover), so the usual artwork reading shows it once the file
  is added; nothing else changes. A "still picture" is cover art, a
  one-frame track, or (checked just before converting) a video whose
  tiny grey snapshots at 10%, 50% and 90% of the way through differ by
  less than 1.5 out of 255 on average (about a second to check).
  Blank pictures (a black screen) are skipped; pictures wider than 1000
  dots are made smaller. Moving video is left out, as before. Lengths
  now come from the sound itself, not the whole file (a video track can
  run on longer than the sound, which made the length check fail).

#### 13d — Converting odd formats found by a scan (advanced) ✅ *done*
- A scan notices library files in these formats and offers to convert
  them; a confirmation page lists each file, what it becomes, and warns
  the original will be deleted. The same queue converts them beside the
  original under a hidden name; once checked, the new file takes its
  place and the original is deleted. Episode details, listening place,
  groups and feeds move to the new file. Failures leave the original.
- Notes: scans now include MKV/MKA, WebM, MP4 video, RealAudio, WMA, Ogg
  and Opus files (ffprobe reads their length and tags if the usual reader
  can't, and works out the plan: `audio_files.convert_json`). The Library
  page says how many there are, with **Review and convert…** (also
  **☰ Actions → Convert odd formats…**), leading to `/library/convert`:
  a red warning, then each file, what it becomes and what happens, with
  tick boxes (ticked to start) and **Convert the ticked files and delete
  the originals**. The queue is the `library_conversions` table
  (database version 21); the same helper works through it after the
  inbox's files, one at a time. The new file is made beside the original
  under a hidden name and checked; then, with the scan lock held (so a
  scan never sees it halfway), it takes the original's name with its new
  extension (a number is added if taken), the original is deleted, and
  the app's record of the file is updated to describe the new one. The
  record (and its number) stays the same, so the episode, its details,
  the listening place, the file's part in a group, and feeds (whose
  items are known by the file's number) all carry on. Nothing is
  replaced if the original changed meanwhile. The Library page shows
  progress (updating every 3 seconds) with **Stop converting**; failures
  are counted there and explained on the convert page, where they can be
  ticked to try again.

#### 13e — Lossless FLAC, WAV and AIFF are converted too ✅ *done*
- **Decisions (owner, 2026-11-09):** FLAC, WAV and AIFF join the
  converted formats: Apple Podcasts and many podcast apps can't play
  them, and they're several times bigger than they need to be. Not just
  old-time radio: modern broadcasts and music too, so lossless sound
  becomes MP3 at **96 kbps mono** or **192 kbps stereo** (a steady
  bitrate, so skipping and resuming land in the right place). MP3 and
  AAC are still never converted, and other lossy formats keep the rule
  above (a little over the original's, at most 128 kbps: more can't
  bring back what was lost).
- Notes: lossless means FLAC, Apple Lossless, WavPack, Monkey's Audio,
  TTA and uncompressed ("PCM") sound, in any container. WAV uploads are
  now converted in the inbox like the rest. Library files are offered
  by their file name, so ones scanned earlier (85 Amos and Andy FLACs on
  the dev VM, 2.4 GB) show up on the Library page without a rescan; they
  are only converted after the confirmation page. In the tests, small
  WAVs stand in for files that play fine, so WAV isn't converted there
  unless a test is marked `wav_converts` (`tests/conftest.py`).

**Background notes (2026-11-07):**

Why just allowing `.mkv` isn't enough: MKV is a *container* (video, audio,
or both). Safari, iPhones, and podcast apps can't play it, and mutagen
can't read its length or tags. The audio has to come out of the container.

The plan: **ffmpeg** (the standard free converter) inside the inbox.
- Uploads also accept `.mkv`, `.mka`, `.webm`, `.mp4` (video), and `.ra`
  (RealAudio, common on older OTR sites).
- The inbox pulls out the audio track. If it's already MP3 or AAC, it's
  **copied unchanged** (no quality loss, fast) into `.mp3` or `.m4a`.
  Otherwise it's converted to a format every browser, phone, and podcast app
  plays. The owner's suggested default is MP3, at a quality matching the
  original.
- If the "video" is just a still picture (typical of YouTube downloads),
  that picture can become the episode's artwork.
- What becomes of the original: *decided 2026-11-08, see above* (deleted
  from the inbox once conversion succeeds).
- ~~The ground rules stay intact: conversion happens only in the inbox.~~
  *Changed 2026-11-08:* files found by a scan can be converted in place
  (13d), as a second exception in section 3.
- ffmpeg goes into the Docker image (a few hundred MB). It also exists for
  Windows and Mac, so desktop packaging still works, and its licence is
  compatible with GPL v3.
- Meanwhile, a batch can be converted by hand with ffmpeg on the dev VM and
  then uploaded as normal.

### The Advanced page (`/advanced`) ✅ *done* (v2.0)
A page of **power-user tools** that work on the whole library at once
(owner's request, 2026-11-07). Examples:
- converting the entire library's odd formats (see ffmpeg above)
- writing tags into every file (Phase 10a)
- renaming and organising every file (Phase 10b)
- and similar bulk jobs added later

How it works:
- **Reached from Settings** (owner's choice, 2026-11-22): the red
  **Advanced Tools** button at the bottom of the Settings page (the cog in
  the top bar), or by typing `http://<server>:8000/advanced`. No other
  link to it in menus, the footer, or help text. (Until 2026-11-22 it
  was reached only by typing the address.)
- **A big red bar across the top** of the page saying, in effect: *"These
  tools change your library files. You're on your own: keep backups and
  take a snapshot first."*
- Each tool still follows the usual safety steps: a **preview** of exactly
  what will change, an explicit confirmation, progress shown, the ability to
  stop partway (files left either fully done or untouched), and an undo
  record where possible (e.g. renames).
- The everyday pages keep the small-scale versions (one episode, ticked
  episodes, a series). Whole-library versions live only here.
- **Ground rules:** these tools change existing library files, so each one
  is an owner-approved exception to "never change files in the library"
  (section 3).
- **Step 1 ✅ *done* (2026-11-10).** `/advanced`: the red bar, the totals,
  and two tools. **Write details into every file**: `/advanced/tags` is
  the preview (the totals, and the changes for the first 50 files as an
  example, since reading every file's tags first would take too long on a
  big library); confirming starts the background writer (Phase 10a),
  which checks every file and skips those already up to date.
  **Convert odd formats in the whole library** links to the existing
  confirmation page (Phase 13d).
- **Library off the top menu** (owner's choice, 2026-11-10, done with
  step 1): the Series page has **☰ Actions** with Rescan, Review file
  names, Find possible groups, Import spreadsheet, Convert odd formats,
  Past renames and **All files (Library)**, and shows the library's
  notices (files to convert, converting now, new possible groups). The
  Library page still exists, with its back button to Series; the menu
  highlights Series on it and on the tools' pages.
- **Step 2 ✅ *done*: rename and organize every file.** `/advanced/organize`
  previews it (the totals, and the first 300 old and new names; working
  out every name is quick, it only checks each file is there). Confirming
  runs it in the background (`renaming.start`, one run at a time), on
  `/advanced/renaming` (updating every 2 seconds, can be left) with **Stop
  renaming**: every file is then renamed or left as it was. The run is one
  batch in Past renames ("The whole library"), so it can be put back. A
  scan afterwards picks up moved folder pictures. Only one thing changes
  files at a time: while tags are being written or files renamed, the
  other tools' previews say so and their buttons wait. Note: a folder
  whose recordings go to several series folders keeps its picture (it's
  unclear whose it is), so it isn't removed.
- **Export chosen series ✅ *done* (owner's request, 2026-11-22).**
  `/advanced/export` lists every series (years, episodes, size) with tick
  boxes and "tick all"; **Export ticked…** opens the usual export summary
  (Phase 11a) for those series, and the zip holds a folder for each.
  Named after the series if one is ticked, else "<n> series". Episodes
  without a series aren't listed. It doesn't change library files: it's
  here because it's a behind-the-scenes job, not everyday use.
- Note: an unlinked address is a **"keep out of the way" measure, not a
  lock**. Anyone on the network who knows the address can open it. That's
  fine for a single household, but it isn't security.

### Join multi-part episodes (owner's request, 2026-11-22)
An Advanced page tool: join each episode's parts ("Hour 1", "Hour 2"...)
into **one file**, by series or for the whole library. Mainly for podcast
feeds (one item per broadcast instead of one per part) and other players.

Decisions (owner, 2026-11-22):
- **The parts are deleted** once the joined file has been checked (the
  owner keeps backups and snapshots). A ground-rule exception (the fifth).
- **Chapters** at each part, named from the part's own title when it says
  more than the episode's title and "Hour 2" (and the parts' titles
  aren't all the same); else "Hour 2" (from the file name or title), else
  "Part 2".
- **The least damage to the sound:** parts in the same format (MP3 or AAC,
  same sample rate and channels) are laid end to end without re-encoding.
  Otherwise the format most of the episode's time is in wins, and only the
  other parts are re-encoded, once, at the encoder's best quality and a
  bitrate a little above their own. Parts to convert first (WMA, FLAC...)
  wait until they've been converted.
- **Details:** the joined file gets the episode's details (as the app shows
  them). A part's comment missing from the episode's notes (notes typed by
  hand) is added, as "Part 2: ...". Other tags that disagree give way to
  the episode's details.
- **Title tidied** (owner's choice): a leftover part 1 marker at the end
  of the episode's title ("- Hour 1", "(part 1 of 4)") is taken off, shown
  on the preview. Real words ("Part 2 of the Mystery") stay. Tidying the
  titles of episodes that aren't joined belongs to messy-tag recognition.
- The joined file is named like part 1 without its "Hour 1", in part 1's
  folder (" (joined)" added if another file has that name). The episode
  keeps its record, so listening places, feeds and groups carry on.

Steps:
- Step 1 ✅ *done* (2026-11-22): Advanced → **Join multi-part episodes** →
  choose series (tick all for the whole library) → a **preview** of every
  episode: its parts, the new file, quick join or which part is
  re-encoded, chapter names, notes to add, and those that can't be joined
  yet (a part missing, to convert first, unreadable, in different
  folders). Changes nothing. `app/joining.py`.
- Step 2 ✅ *done* (2026-11-22): the preview's **Join** button. Joining
  runs in the background, one episode at a time, with progress and Stop:
  odd parts re-encoded (LAME's best setting), the parts laid end to end
  (ffmpeg, no re-encoding), chapters, part 1's cover picture and the
  episode's tags; the joined file is checked (it opens and is as long as
  the parts together) under a hidden name before it takes its name. Then
  part 1's record becomes the joined file, a place in a later part moves
  to the same moment of the joined file, and the parts are deleted.
  Anything wrong leaves the parts as they were, with the reason.

### Genres (owner's request, 2026-11-12)
The owner gives each **series** one or more genres ("Western", "Comedy"),
or none. Every series starts with none, and genre tags inside files are
not used to fill them in (they're often just "Old Time Radio"). Genres
belong to the series, not to episodes; episodes without a series have
none. Kept by series name (`series_genres` table, like uploaded
pictures), so renaming a series moves its genres, and joining two series
keeps the genres of both.
- **Free list** (owner's choice): the owner makes up a genre by typing
  it. Genres already in use are offered as tick boxes, and a typed genre
  that matches one apart from capitals takes its spelling. A genre no
  series uses any more drops off the list by itself.
- Set **one series at a time** (owner's choice), from the series page's
  ☰ Actions → "Edit genres…".
- **Step 1** ✅ *done*: setting genres; shown on the series' own page
  (labels under its totals) and under the name on the Series page's
  tiles and list.
- **Step 2** ✅ *done*: a page for each genre (`/genre?name=…`: its
  series as tiles, with totals); a "Genres" line on the Series page
  (both views) with a label per genre and how many series have it (in
  the mobile version a "Genres" drop-down instead, as the line grows
  too long for a phone: owner's choice, 2026-11-15); a
  series' genre labels link to their genre's page; search finds series
  by their genres too (every word must be in the name or the genres),
  and lists matching genres above the series. On tiles the genres are
  the bottom line, under the episode count (owner's choice).
- **Step 3** ✅ *done*: the home page gets up to three more rows, **below** "Recently
  added series" and "Most played" (owner's choice): "Recently added in
  [genre]" for the three genres whose series had a recording added most
  recently. Each heading links to the genre's page. Fewer genres in use
  means fewer rows. A genre's place is its series' newest recording
  (when the app first saw it); within a row, series go newest first,
  like "Recently added series".
- **Step 4** ✅ *done* (2026-11-13): genres in the files' tags. Exports
  write the series' genres into the copies' genre tag (several as
  separate values, shown as "Western; Drama") and an `AIRWAVE_GENRES`
  tag, and list them in the manifest (`series[].genres`). Importing an
  export (or a lone tagged copy) brings them back, shown in the inbox,
  and gives them to the series only if it has no genres yet (like
  pictures). "Write details into the files" (Phase 10a) writes them too
  (owner's choice), so they show in its preview. A series without
  genres leaves the file's own genre tag alone.

### About this series (owner's request, 2026-11-19) ✅ *done*
Each series can have a few sentences about it, written by the owner
(called **About**, owner's choice: "synopsis" in radio logs usually means
one episode's plot). Kept under the series name (`series_about` table,
database version 24), like genres: renaming a series moves it; joining two
keeps the one renamed into.
- **Edit about…** in a series' ☰ Actions: one text box, plain text with
  line breaks kept, up to 2,000 characters (1,000 at first; raised once
  the text was folded); empty takes it off.
- Shown on the series' page **under its genre labels**, folded (owner's
  choice): on a computer, two lines with **more** / **less** (only when
  it's longer than that; the source credit shows once it's opened); on a
  phone, just an **About this series** button that opens it. Editing is
  computer-only. A series without one shows an **Add a Description**
  link there instead (owner's request, 2026-11-19; not on phones), leading
  to the edit page.
- A new **podcast feed** of a series (or of ticked episodes all from one
  series) starts with it as the feed's description (still changeable).
- Its own Airwave tag, **`AIRWAVE_SERIES_ABOUT`** (no usual tag fits: the
  comment holds each episode's notes): written into export copies and by
  Write details into files, and listed in the export's manifest
  (`series[].about`). Importing an export (or a lone tagged copy) shows it
  in the inbox and gives it to the series only if it has none yet.
- Not searched (owner's choice, for now).
- **From Wikipedia** (owner's request, 2026-11-19): the edit page has a
  **Search Wikipedia ↗** button, opening Wikipedia's search results for
  the series' name plus "radio" (`…/w/index.php?search=…+radio&fulltext=1`)
  in a new tab, to copy a description from. The browser opens it; the app
  itself never contacts Wikipedia (and sends no address of its own along).
  Footnote marks pasted with the text (`[1]`, `[a]`, `[note 3]`,
  `[citation needed]`) are taken out on save. An optional **Source** box
  takes the web address the text came from (database version 25,
  `series_about.source`); the series page shows it as a small "Source:
  Wikipedia" credit (another site: its name, like "otrr.org"), opening in a
  new tab. Wikipedia asks to be credited when its words are used, so the
  source travels with the text: `AIRWAVE_SERIES_ABOUT_SOURCE` and the
  manifest's `series[].about_source`.

### Air times not shown (owner's choice, 2026-11-15)
The dates matter; the time of day doesn't, so pages show **dates only**:
the episode page ("Friday, April 14th, 1939", no "time unknown" or "until
about"), the calendar's lists, a calendar day as one list (in the order
they aired, unknown times last: no hour headings, no "continued from the
night before"), podcast feed descriptions, and the inbox's notes on
imported details. The times are **kept** and still used behind the
scenes: in the database, the edit form's Time and Time zone boxes (left
as they are, owner's choice), the order within a day, exports, Airwave
tags and spreadsheet imports. `format_air_date(..., with_time=True)`
still gives the time, if it's ever wanted again.

### Mobile version (owner's request, 2026-11-15)
**Equally important as the podcast feeds** (owner, 2026-11-27): keep it
robust and up to date, and make every new feature, for every kind of
media, work well on a phone. The two don't share your place (the browser
and Podcasts each remember their own), and that's accepted.

On a phone the app is for **listening, not curating**: "sitting in an
airport, noodling around and listening to a few episodes". Less clutter;
every tool that changes the library is left out. (Not a security
measure: the pages still exist, nothing on the phone leads to them.)
- **What's a phone** (owner's choice): the browser's own description
  (`Mobi` in its user agent: every phone, in either direction; an iPad
  says it's a Mac and gets the desktop version). A footer link
  **"Desktop version" / "Mobile version"** (owner's wording) overrides
  it, remembered in a cookie (`airwave-view`), via `/view`.
- **Step 1** ✅ *done*: the switch; the mobile menu is Home · Series ·
  Feeds (no Calendar, owner's choice, and no Inbox); an empty library
  just says there's nothing to listen to yet.
- **Step 2** ✅ *done*: Series page: tiles only, no Actions menu, no
  library notices. A series' page: no Actions menu, no tick boxes, no
  size total. An episode's page: listening only: Play, and **Mark
  played / Mark not played / Start over as buttons** (no ☰ menu: one or
  two items); "About this episode" with only the filled-in details
  (number, air date, station, host, cast, notes); parts as "Part 1",
  "Part 2" with play buttons; no editing, parts tools, delete, file
  details or raw tags; a missing recording "isn't available right
  now". Home, Search, genre pages and the player bar stay as they
  are; the calendar pages stay reachable from dates.
- **Step 3** ✅ *done*: Feeds read-only: the list shows only published
  feeds (a draft can't be opened in Podcasts); a feed's page has "Add it
  to Podcasts" (Open in Podcasts, the address with Copy, the three
  steps; no QR code, as you'd be scanning your own screen) and its
  episodes; no publishing, editing, deleting or tick boxes.
  Library-managing pages (`MANAGING_PAGES` in `app/main.py`) reached on
  a phone show "Use a computer for this" with ← Back (to the page you
  came from, else Home) and a link to the desktop version.

### Help (owner's request, 2026-12-24) — *in progress*

A help system inside the app, for **anyone who installs it** (not only
the owner): plain words, written as tasks ("Add a show") rather than a
tour of each screen, few screenshots (they go stale).

- **One Help area, a page per kind of media**: `/help` is Getting started
  (what the app is, finding your way, listening here and on the phone,
  feeds and addresses at home and away, Settings, room on the disk,
  backups, updating); `/help/podcasts`, then `/help/radio` and
  `/help/audiobooks`.
- **Opens in a new tab** (owner's choice), in its own plain frame: no menu
  or player bar, the list of help pages and their parts on the left.
- **The "?"** in the top bar (beside the cog) opens the help for the kind
  you're in; a small "?" beside a page's heading opens the help for that
  page (`_help.html`'s `help_link`).
- **Desktop only** (owner's choice): nobody uses the mobile version
  without starting on a computer, so the help is read there.
- The text lives in the app's templates (`help*.html`), so each server's
  help matches the version it runs, and works without internet. **A change
  that alters what Help says updates Help in the same change.**
- Step 1 (this one): Getting started and Podcasts, with the "?" on the
  podcast pages and Settings. Then radio, then audiobooks, once the owner
  is happy with the tone and depth.

### Later — Desktop installers (Windows and Mac)
For people who don't want Docker: package the app as a normal desktop
program (a Windows installer, a Mac `.dmg`). It starts in the background,
opens the browser to the Series page, and asks for the recordings folder
on first run. Built automatically by GitHub for each release.
- Open question: code signing. Without it, Windows and macOS show
  "unknown publisher" warnings; signing costs roughly $100–400/yr
  (Windows) plus $99/yr (Apple). The website explains how to get past
  the warnings either way.

### Later — Going public
- ✅ The GitHub repository is public (2026-11-10), with **Issues**,
  **Discussions** and the **Wiki** off, since there's no support channel.
- ✅ Finished versions are published on GitHub **Releases** (v1.0, v2.0, v26.11.0, v26.11.1, v26.11.2, v26.11.3, v26.12.0, v26.12.1, v26.12.2).
  Still to come there: the desktop installers and a ready-made Docker
  image.
- **airwavearchive.org** (in progress: its own public repository,
  `airwave-archive-website`, previewed on the dev VM): one static page covering what it is,
  screenshots, download links (pointing to GitHub Releases), how to get
  past install warnings, Docker instructions, GPL v3, and "provided as-is,
  no support." No contact info.
- Website: **v1.7** (2026-11-22) is the version the owner loves, kept to
  go back to. **v1.8** (2026-11-22, the website now) adds a "Radio, on a
  schedule." section on rolling feeds (tried first on a branch, previewed
  side by side). The **"Travel by date."** card
  (the calendar) is taken off the page for now (owner, 2026-11-22), and
  may come back: its wording and pictures are in v1.7, and the pictures
  (`images/desktop-calendar-*.webp`) stay in the repository.
- Hosted on a small, separate VM on the public-facing VLAN, using Caddy
  (automatic HTTPS), with only ports 80/443 open, SSH over Tailscale only,
  and automatic security updates.

### Later — Look up episode details online (after v1.0)
The dream: fill in air dates, titles, and cast from public OTR sources
instead of typing them. Research notes (2026-11-07): no ready-made "TV
guide for old radio" service exists, but these sources are worth knowing:

| Source | What it has | Can a program ask it? |
|--------|-------------|-----------------------|
| **Internet Archive** (archive.org) | Huge OTR holdings, including many OTRR-checked sets; series, titles, often dates (usually in file names) | **Yes**: free, documented metadata and search API. The best first source. |
| **Wikipedia / Wikidata** | Episode tables for major series (e.g. "List of The Shadow episodes"); Wikidata mostly whole series | Yes, but tables must be picked apart. Free with credit (CC BY-SA). |
| **OTRR episode database** (OTTER) | Aims to log every Golden Age episode | No API found. If they offer an export, it can come in through the CSV import (Phase 6c). |
| **RadioGOLDINdex** (UMKC Libraries) | The most detailed: cast, dates, notes | No API or download. Don't copy pages automatically; ask David Goldin / UMKC about an export. |

How it would work:
- A **"Look it up online"** action on a series or episode, used only when
  pressed. **Off by default**: this is an exception to the "no cloud
  services" ground rule, so it needs the owner's OK when it's built.
- It sends only a series name or episode title, never anything about the
  owner or their files.
- Results are shown as **suggestions with their source named**, side by side
  with what's already there. The owner accepts or rejects each one. Nothing
  is overwritten, and manual edits always win.
- Sources disagree (one *Suspense* episode has two different air dates in
  two logs), so the source shown on each suggestion matters.
- Partial dates stay partial. A lookup never "completes" a date unless a
  source actually gives the full date.

### Next — Better guessing from messy tags
The owner's main focus for the project (2026-11-19): there's no standard
way to fit old-time radio into music tags, so every collection does it
differently. The app already cleans up a lot (Phase 4b's clean titles,
4c's file names, and the inbox's warning when series names differ). The
owner is collecting examples of messy tags; the next round of
improvements starts from those.

### Next — Three kinds of media in one project (owner's decisions, 2026-11-27, revised 2026-11-30)
The owner wants the same model as radio (tags plus file names, no file
opened by hand) for **audiobooks** and for **archiving and playing
podcasts**. Nothing is built yet. A SWOT analysis (strengths, weaknesses,
opportunities, threats) of the idea was written on 2026-11-27.

**The aim, in the owner's words: "three different pieces of software,
but I don't want to split up my codebase."** Radio, audiobooks and
podcasts are **equally important**. Each should feel like an app of its
own. Any improvement to a shared part (reading tags, playback, feed
building, the inbox, safety tools) should benefit all three.

#### The decisions
- **One project, not forks.** The shared parts exist once, so a fix to
  them fixes all three. Getting there means carefully reorganising
  today's code into a **shared core** plus **one part per kind**,
  planned before it's done (see "Shared and separate" below).
- **All three kinds are always available; Settings puts them in order**
  (owner, 2026-11-30). Nothing is ever turned off or hidden: Settings
  lists Radio, Audiobooks and Podcasts, and the person moves them up or
  down. The order decides **which kind a new browser opens on** (the
  first) and **the order of the drop-down**. **A new install has Radio
  first** (the owner's own use), but nothing about radio is special
  after that: moving Audiobooks or Podcasts to the top makes the app an
  audiobook archive or a podcast archiver first.
  - This replaces two earlier ideas: "no setting for a main kind"
    (2026-11-27), and tick boxes to turn kinds on and off (briefly
    planned on 2026-11-30, dropped the same day: turning a kind off
    raised questions, such as whether its feeds keep working, that an
    order doesn't).
  - Settings also links to each kind's home page, so every kind can be
    reached from one place.
  - **Changed (owner's request, 2026-12-06): tick boxes to show or hide
    kinds.** Many people will use only one kind, so Settings has a tick
    box beside each (all ticked on a new install; the last one ticked
    can't be unticked). Hiding a kind only takes it out of the drop-down
    and the opening page: its pages and feeds keep working (podcast apps
    see no change), nothing is deleted, and Settings still lists it. With
    only one ticked there's **no drop-down**, and Settings says to come
    back there to get it back. A hidden kind reached by its address is
    added to the drop-down while you're in it, so you can get back.
- **A distinct experience for each kind. No blended library** (for
  now; the owner may revisit this). Each kind has its own home page,
  browsing, detail pages and words (radio: series, episodes, air dates;
  audiobooks: authors, narrators, books, chapters, "Book 3 of";
  podcasts: shows, episodes, release dates). "Continue listening" and
  search stay within one kind.
- **Elegant and clean.** The owner disliked AudioBookshelf's "libraries"
  drop-down, which makes each library a separate world. Tabs across the
  top were also turned down as too obtrusive.
- **Moving between the kinds: a drop-down** (owner's choice,
  2026-11-27). In the top bar, just left of the dark-mode switch, it
  shows the kind you're in ("Radio ▾") and lists all three, in the
  order set in Settings.
  - It's **always shown** (owner, 2026-11-30, for now). Earlier it was
    to appear only when more than one kind had media. A setting to hide
    it while only one kind is used was discussed and set aside: the
    owner will decide once more kinds are in use and other people have
    tried it. A kind with nothing in it yet opens on a home page that
    explains how to add some.
  - Three fixed choices, named for what they are.
  - The app opens on the kind **last used in that browser**, remembered
    like the dark-mode choice. A new browser opens on the first kind in
    the Settings order.
  - On the phone: the same drop-down in the same place is the first
    idea to try (the phone's top bar has room, with no Settings cog),
    using the browser's own drop-down so an iPhone shows its usual
    picker. To be settled when it's built. Not in the footer (owner,
    2026-11-27).
- **Each kind has its own inbox, with a nudge** (owner, 2026-12-01,
  replacing the shared inbox of 2026-11-30). "Three apps, one codebase"
  means shared *code*, not a shared *place*: Radio's menu has its own
  Inbox, Audiobooks' has its own (and Podcasts', for imported archives),
  each showing only its own uploads. **Where you upload says what it
  is**, so there's no "Is this a book or radio?" question in the normal
  case. The inbox code underneath stays one shared piece.
  - **The guessing becomes a nudge.** When a kind's inbox holds files
    that look like another kind (a LibriVox book uploaded to Radio's
    inbox, say), one quiet line says so, with **one click to move them
    to the right inbox**. Never moved without that click, never a
    question in the way otherwise. Uploads mixing *kinds* are expected
    to be rare; a batch of several radio series in Radio's inbox is
    normal and keeps working as it does now (see "Who it's for").
  - *Replaces (2026-11-30, built as step 3 below):* one shared inbox
    that guessed radio or audiobook for every upload and asked ("Yes,
    it's a book…" / "No, it's radio"). Its clues are kept for the nudge:
  - Signs of a book: `.m4b` files; a genre tag of "Audiobook"; LibriVox's
    own tags; author and narrator tags; a folder of numbered "Chapter 01,
    Chapter 02…" files.
  - Signs of radio: air dates in file names (`1947-03-12`), and the
    series names and episode patterns the app already recognizes.
  - Every kind is always offered, since none is ever turned off.
- **Podcasts: subscribe, download, and import old archives** (owner,
  2026-11-30).
  - Mostly added as **RSS subscriptions** that the app downloads. This
    is the first part that has to work on a schedule by itself
    (checking feeds, downloading), not only when the owner presses
    something or a feed is read (as rolling feeds do), and the first to
    reach the internet. It needs retries, disk-space limits and
    warnings, and handling of feeds that move or vanish.
  - **Settings → Storage** (owner, 2026-12-09; built 2026-12-23): podcasts get a line of
    their own, **"Archived Podcasts"**, right after Audiobooks (before
    "Podcast feed files", which are the files the app makes for podcast
    apps, a different thing). Add it to `ORDER` and `LABELS` in
    `app/storage.py`, with the next colour that passes the colour checks
    beside its neighbours (run the dataviz validator).
  - **Podcasts archived some other way can be added too**, with their
    details. Three ways, which can be mixed:
    - *Match files to the show's feed:* point the app at a folder and
      the show's RSS address, and it matches files to the feed's
      episodes by original file name, title or date, filling in the
      details. Many feeds only list the latest few hundred episodes,
      so old files may not match.
    - *A spreadsheet (CSV):* the existing CSV import (Phase 6c), with
      a preview before anything is saved, taught podcast columns.
    - *OPML:* the standard file podcast apps export subscriptions in,
      to bring in a list of shows in one go.
  - The archive keeps its own copy of each show, so it stays playable
    if the show vanishes, and episodes that drop out of the original
    feed stay in the private feeds the app serves back.
- **"More like AudioBookshelf" is accepted** (owner, 2026-11-30): the
  app ends up covering the same ground, but keeps what makes it
  different: no accounts, Apple Podcasts as the player, a drop-down that
  only appears when useful, and a separate experience per kind.
- **Apple Podcasts is the player for all three kinds,** on the iPhone and
  the Mac: "manage in the browser, listen in Podcasts". Feeds keep their
  secret addresses (no logins, a ground rule the owner wants to keep).
  Building feeds becomes the heart of the shared core. Podcasts gives
  speed, sleep timer, CarPlay, downloads and Mac↔iPhone place-keeping
  (through iCloud) for free.
- **The mobile web version is just as important** as the feeds, for all
  three kinds (see "Mobile version").
- **An iPhone / App Store app is shelved.** It would need logins and a
  way for an app to ask the server for things (an API), and the owner
  doesn't want logins. If it ever comes back: a TestFlight app for the
  household first, the public App Store only after.
- **Ground rules carry over** to the new kinds: no file touched without
  a preview, no invented dates, the project hosts no content. Archived
  podcasts are only ever served back to the owner through private
  feeds, never re-published.
- The name stays **Airwave Archive** for now, for all three kinds
  (owner's choice, 2026-11-27).

#### Shared and separate
The rule for every piece of code: **if two kinds could use it, it
belongs to the shared core**, and each kind only adds its own words,
pages and choices on top.
- **Shared core (built once):** reading tags and guessing from file
  names; the scanner; the inbox's code (each kind has its own inbox
  page and waiting files, 2026-12-01); the player bar and remembering your
  place; played marks and "Continue listening" (kept per kind on
  screen, one mechanism underneath); feed building, secret addresses
  and rolling feeds; converting and joining files (ffmpeg); search;
  CSV import; Settings; backups and the Advanced page's safety tools;
  the phone layout.
- **Separate for each kind:** its home page, browsing and detail pages;
  its inbox and its Feeds page (owner, 2026-12-01);
  its words; the details it keeps (radio: air date, station, cast;
  books: author, narrator, book series and number; podcasts: show,
  release date, original feed address); its feed choices; its
  guessing rules (how a radio file name differs from a book's).
- Today's code is radio-shaped (episodes, series, air dates throughout).
  It doesn't need rewriting first: each step below moves just the parts
  it needs into the shared core, with radio's tests showing nothing
  changed.

#### The order (owner, 2026-11-30: audiobooks second, podcasts third)
Each step is something to see and try on its own, on a branch with a
"how to try it" checklist, as usual.
1. **Kinds and the drop-down.** The order of the kinds in Settings, the
   drop-down, and a home page for each kind (empty, explaining how to
   add things, for audiobooks and podcasts). Nothing else about radio
   changes, and its tests prove it.
   - *Built, 2026-11-30 (waiting for the owner to try it).* `app/kinds.py`.
     Radio's home is also at `/radio`; `/audiobooks` and `/podcasts` say
     what's coming. "/" opens on the kind this browser used last (a
     cookie, `airwave-kind`), else the first in the order. Pages are
     sorted into kinds by address: feeds, the inbox, Settings and search
     are shared and stay in the kind you came from. Audiobooks and
     podcasts have their own menu (Home, Feeds, Inbox), and the search box
     is hidden there until they have something to search. The order is a
     list with ↑ and ↓ buttons in Settings, saved at once (`kind_order` in
     the settings table). The drop-down is the app's own action-menu
     style, not the browser's, on the phone too: its links keep the player
     playing with no tricks. To be judged on the iPhone.
2. **The audiobook library.** Books and their chapters, author and
   narrator pages, book series, playing and remembering your place, on
   the desktop and the phone. Books are filed from the inbox by hand
   ("This is an audiobook"). Built first for books as one file per
   chapter (as LibriVox gives them), but with a chapter stored as
   "its own file, or a stretch of time inside one file", so M4B fits
   later without a redesign. Owner's decisions (2026-11-30):
   - **Books live in their own folder,** `/srv/airwave/audiobooks`
     (`/audiobooks` in the container), next to the radio library, so the
     two never mix, and an existing collection (from AudioBookshelf, say)
     can be pointed at as it is.
   - **Folders: `Author/Title/`**, or `Author/Series/N - Title/` for a
     book in a series (AudioBookshelf's layout). No series is the usual
     case. A folder that directly holds audio files is a book; one folder
     between it and the author is its series, and a number at the start
     of its name ("1 - ", "Book 1 - ") its place in the series. Books the
     app files itself keep their details in the database; the folders
     are only tidy. "Various" for anthologies, "Unknown author" when none
     is known.
   - **The menu:** Home · Books · Authors · Series · Feeds · Inbox (each
     added when it's built).
   - **Playback speed: later** (it'll be in the shared player, for radio
     too).
   - What a real LibriVox book showed (*At the Earth's Core*, 16 MP3s):
     only three tags, title (the chapter, "01 - Toward the Eternal
     Fires"), artist (the author) and album (the book). No reader, genre,
     cover, description or track number. Names like
     `earthscore_01_burroughs_64kb.mp3`. So the reader is typed by hand
     when filing (LibriVox's site has it), the album is the key to
     gathering a book's files, and chapter order comes from the numbers.

   Built in four pieces, each tried on a trial copy:
   - **2a:** the audiobooks folder and its scan; in the inbox, waiting
     files that share an album are offered as a book ("File as an
     audiobook…"), with a form to check the title, author, reader and
     series, which moves them into the book's folder; the Books page
     (cover tiles) and a book's page (details and chapters), playing the
     whole book or from any chapter.
   - **2b:** keeping your place across a book's chapters; Continue
     listening; finished books.
     *Built, 2026-11-30.* `book_listening` (database version 32): a file
     and a time, as for radio. The player reports to
     `/audiobooks/listening/<book>` (a button's `data-save-to`). The
     book's Play button resumes anywhere in it; a chapter's button
     (`data-from-here`) starts at that chapter. Chapters before yours are
     ticked as heard. Audiobooks' home: Continue listening (four books,
     × to take one off), Recently added, Finished. Hearing the last
     chapter to its end finishes the book; "Mark as not finished" starts
     it again.
   - **2c:** Authors, Series and reader pages; editing a book's details
     and chapter titles; uploading a cover.
     *Built, 2026-11-30.* Menu: Home · Books · Authors · Series · Feeds ·
     Inbox (the phone keeps Home · Books · Feeds; a book's page links its
     author, reader and series). An author's page shows their series
     first, each in order, then their other books. Names match whatever
     the capitals. "Edit details…" (in the book's ☰ Actions) changes the
     details and chapter titles in the app only: the folder and files
     stay as they are, and rescans keep what was typed; an empty chapter
     title goes back to the file's. "Change cover…" uploads a picture
     (kept in the data folder, `books.cover_hash`, database version 33),
     used instead of the book's own.
     Then (owner's request): filing a book works like the radio inbox, a
     card per chapter with a Play button and boxes for its number
     ("Ch.") and title, and "Leave out" (the file stays in the inbox);
     other waiting files can be added. The numbers set the order ("Put in
     order" renumbers). A book's chapter order is kept from then on: a
     rescan only adds new files after the others. "Edit details…" has
     the same cards (without "Leave out").
     Chapter titles lose the numbers they start with ("01 - Kidnapped" ->
     "Kidnapped"; owner's choice), only when every chapter has one: the
     app numbers chapters itself, and feeds (step 4) can add numbers
     their own way. The files' tags are never changed. Books filed
     before lose them once, at start-up, unless a title was typed.
     Authors' own pictures (owner's request, 2026-12-01): "☰ Actions →
     Add a picture…" on an author's page uploads one (kept in the data
     folder, `author_pictures` by name in lower case, database version
     35), shown on the Authors tiles and at the top of their page.
     Without one, the tile shows a book's cover.
     Renaming an author (owner's request, 2026-12-09): "☰ Actions →
     Rename the author…" changes the author on all their books, in the
     app only (folders and files stay). Typing (or picking) another
     author's name joins the two, like renaming a radio series: that
     author's picture and biography are kept, the renamed one's fill in
     only where they have none (`audiobooks.rename_author`). Their book
     feeds' files are remade, since the author is in the files' tags.
   - **2d:** (later, owner's choice) playback speed.

   How it's stored (2a): new tables `books` (one per book folder, with
   its details), `book_files` (its audio files) and `book_chapters` (a
   file, or later a stretch of one: `start_seconds`, `end_seconds`).
   They're separate from radio's `episodes` and `audio_files`, so nothing
   about books can show up in radio's pages; what's shared is code
   (reading tags, pictures, moving files, the player), not tables.
3. **Guessing the kind in the inbox**, tuned on the owner's real
   LibriVox and M4B books rather than made-up test files.
   *Built, 2026-11-30.* A book the app recognises is one card in the
   inbox ("This looks like an audiobook: *title*, author · 21 chapters",
   and why), with "Yes, it's a book…" (the filing form) and "No, it's
   radio" (`inbox_items.kind`, database version 34: its files go back
   among the radio cards and aren't guessed again). Its files aren't
   among the radio cards, and "Add all" and "Series for all" leave them
   alone. Signs of a book: files sharing an album, LibriVox's file
   names, M4B, a genre of "Audiobook" (also "Spoken word", "Speech"); one
   file is a book only if it's M4B or has that genre. Signs of radio,
   which outweigh a shared album unless a strong book sign is there: air
   dates, an album that's just the series, an Airwave export. Checked
   against every folder of the owner's library: no radio folder was
   taken for a book, and both LibriVox books were found. Not yet: M4B
   books tried for real (none yet); podcasts.
   *M4B tried for real (2026-12-06, LibriVox's* The Adventures of
   Sherlock Holmes*, one 10-hour file with 12 chapters marked inside):*
   radio's inbox spotted it as a book, but the app didn't read the marks,
   so it would have been one 10-hour chapter. Now (database version 43,
   `book_chapters.own_title`) a file with chapters marked inside (M4B,
   M4A, MP4; LibriVox's MP3s are never looked inside, to keep filing
   quick) gets a chapter for each: a stretch of the file. The filing
   form lists them in the file's card, each with a title box (numbers
   taken off as usual); the book's page plays from any of them; the
   player's line under the title follows the chapter as the file plays;
   your place, "heard" ticks and the time left work as before; the edit
   page shows where each starts, and an emptied title goes back to the
   file's own. A file's chapters stay together in their order (it plays
   straight through). Books filed before get their marks from Rescan
   (which reads every file again), unless their one chapter's title was
   typed. Feeds already handled chapters inside a file.
   Tried the same day: a feed sending the original M4B as it is (to save
   the copy's space) played on the owner's iPhone, but Apple's Podcasts
   showed **no chapters**. So M4B books get the MP3 copy with chapter
   marks like any other book (owner's choice: keep the MP3s).
   **Publish when ready** (owner's request, 2026-12-06; database
   version 44, `feeds.publish_when_ready`): while an audiobook feed's
   files are being made, its button says "Publish when ready" instead of
   a greyed-out "Publish". Pressed, the feed publishes itself the moment
   the last file is made ("Publishes itself when ready", with Cancel); a
   book whose file failed doesn't hold the others up. Waiting on the page
   instead, it reloads when they're done and the button says "Publish".
   *To change (owner, 2026-12-01), before step 4:* **separate inboxes**,
   one per kind, with the guessing kept only as a nudge ("These look
   like an audiobook", one click moves them to the Audiobooks inbox).
   See "Each kind has its own inbox" above. Settled (owner,
   2026-12-01):
   - **The inbox folder splits into one per kind** (say `inbox/radio`,
     `inbox/audiobooks`). Uploading through the web page is the way in;
     copying files into the folders by hand isn't a concern (maybe one
     day for Windows and Mac installs, not now).
   - **Files already waiting don't need care:** the owner's development
     box can lose its inbox. Whatever's simplest is fine.
   - **Feeds are separate too:** each kind has its own Feeds page,
     showing only its own feeds (radio's, with "On this day", stay
     radio's). The feed-building code stays shared.
   *Separate inboxes built, 2026-12-01* (database version 36): files
   wait in `inbox/radio/` or `inbox/audiobooks/`, and `inbox_items.kind`
   says which (a name is free across both, so one list holds them).
   Radio's Inbox (`/inbox`) works as before, batches and all, plus a
   quiet line for files that look like an audiobook ("*Title* (Author)
   looks like an audiobook: 16 files below. Move to the Audiobooks
   inbox"); they stay radio's until moved. The Audiobooks inbox
   (`/audiobooks/inbox`, in its menu) has its own upload; one waiting
   book is open right on the page as its chapter cards, like radio's
   inbox (details, Ch. and Title boxes, "Leave out", "Update Chapter
   Order", "Add to audiobooks", "Reject (delete)"); other books waiting
   are listed above it to open instead, and files with no album can be
   added from "Other files waiting"; a
   quiet line offers to move files with air dates to radio's inbox.
   "Yes, it's a book / No, it's radio" is gone. Files left right in
   the inbox folder move into radio's at start-up. Podcasts have no
   inbox yet (none in their menu).
   *Separate Feeds pages built, 2026-12-01:* `/feeds` (and every feed's
   page under it) is radio's now, not shared: "On this day" and the
   series and hand-picked feeds. Audiobooks' menu links
   `/audiobooks/feeds` and podcasts' `/podcasts/feeds`; both say there
   are no feeds yet (book feeds come with step 4). No database change:
   every feed so far is a radio one.
4. **The Apple Podcasts test, then M4B and audiobook feeds.**
   *First test feed built, 2026-12-01* (database version 37,
   `feeds.book_id`; `app/bookfeeds.py`): a book's ☰ Actions → "Make a
   podcast feed" makes a draft feed of it, listed on audiobooks' Feeds
   page. One episode per file in chapter order, titled by the chapter,
   with Apple's episode numbers (1, 2, 3) in a "serial" show; the book's
   details and cover are read live, so editing the book changes the feed.
   Publish, new link and delete are the radio feeds' own.
   *Changed the same day, after trying it (owner):* one episode per
   chapter filled Podcasts' "latest" list, and Podcasts picked odd
   chapters to play next. Now a book feed's **one episode is the whole
   book**: one M4A (AAC) file, made by ffmpeg in the background from the
   book's files in chapter order, with the chapters marked inside, the
   book's details and cover. It's kept in the data folder
   (`book-feeds/`), never in the book's folder, and never shown in the
   app; the book's own files stay for playing in the app. A fingerprint
   in its name notes what went into it: editing the book makes a new
   one (the old one is sent meanwhile; the episode keeps its id).
   *Chapters in Apple's Podcasts, tried the same day on the owner's
   iPhone (a private feed over Tailscale):* the M4A's chapter marks
   didn't show, nor did a Podcasting 2.0 `podcast:chapters` list (the
   iPhone never even asked for it); **an MP3 with ID3 chapter tags did**,
   natively in the player. So the book's file is an MP3: MP3 files alike
   are joined as they are (lossless, seconds), others encoded once. The
   chapters list and chapter times in the notes stay, for other apps.
   **Next (owner, 2026-12-01):** a feed of a whole series (each book an
   episode, in order), and an overall feed, like "On this day", with the
   books ticked for it. One feed per book stays too.
   *Built the same day* (database version 38, `feed_books`): a series'
   ☰ Actions → "Make a podcast feed" (kind `book_series`: every book of
   it in series order, books added later too), and audiobooks' Feeds
   page → "Make a feed of chosen books…" (kind `book_picks`, default name
   "My audiobooks"; "Choose books…" changes them and the name). One
   episode per book, each its own MP3 with chapters, made once per book
   and shared by every feed it's in. Chosen books keep library order
   (author, series, title); a book added later is dated then, so it shows
   as new.
   *Also asked for (owner, 2026-12-02):* a book's **year first
   published** (database version 39, `books.year`: typed when filing or
   editing, shown on its page and in its feed episode's notes; never
   guessed from the files, whose dates are the recording's), and
   **deleting a whole book** (☰ Actions → "Delete the book…": a page
   lists every file in its folder first; its own feed goes too, and it
   leaves series and chosen-books feeds). Questions
   to answer with one book in a test feed, on the iPhone and the Mac:
   does Podcasts play M4B (probably, if sent as M4A), show chapters
   inside the file, group seasons as hoped, keep the place in a 20-hour
   book, and cope with very long feeds? Do new items arrive by
   themselves from a Tailscale address, or only when the app is opened?
   Feed ideas to weigh: a book as one long episode with chapters inside,
   or one episode per chapter; a feed per book series with each book a
   "season"; a rolling feed giving a chapter a night.
5. **Podcast subscriptions:** RSS, and downloading in the background.
   The owner's choices (2026-12-23): when subscribing, choose per show
   "Keep everything" (with how many episodes and roughly how much room)
   or "Only new episodes from now on" (the back episodes can be fetched
   later); check every 6 hours, with "Check now"; files named
   `Show/YYYY-MM-DD - Title.mp3` (the original name kept in the
   database); their own folder, `/srv/airwave/podcasts`. **Podcasts may
   have more choices in Settings than radio and audiobooks** (owner,
   2026-12-23: podcasts differ by nature), while their everyday pages
   stay as calm as the rest.
   - *Step 1 built (2026-12-23; database version 45, `app/podcasts.py`):*
     subscribing and looking. Podcasts' home lists the shows (tiles) and
     has **Add a show**: paste a feed address, an Apple Podcasts page
     (Apple's lookup gives the feed), or the show's web site (whose page
     names its feed). The show's page has its picture (the app's own
     copy), description, and every episode its feed lists, newest first
     (date, length, season and episode number, trailer/bonus, folded show
     notes). **Check for new episodes** fetches it again; episodes that
     drop out of the feed are kept, marked "No longer in the feed".
     ☰ Actions → Unsubscribe. The app reaches the internet only when a
     button is pressed. Nothing is downloaded yet, so no folder is needed.
   - *Step 2 built (2026-12-23; database version 46,
     `app/podcast_downloads.py`):* downloading and playing. A new show's
     page asks **What should the app keep of this show?**: **Keep
     everything** (all N episodes, about X GB, and how much the disk has
     free) or **Only new episodes from now on**; either way new episodes
     found by "Check for new episodes" download, and any episode has its
     own **Download**. One helper downloads, one at a time, newest first,
     under a hidden name, checks it's audio the app can read, then names it
     `Show/YYYY-MM-DD - Title.ext` ("Date unknown - Title" without a date;
     a number added if taken), keeping the server's name in the database
     and the file's real length. It pauses, saying why, when less than
     2 GB (now 25 GB by default) would be left, or when the podcasts folder is missing or can't be
     written (the page gives the two commands). A failed download keeps
     its reason, with **Try again**; **Stop downloading** empties the
     queue; a restart halfway starts that episode again. Downloaded
     episodes play in the player bar, remember your place (resume, "N min
     left", ✓ Played, Mark played / not played). ☰ Actions: "Download the
     other N (about X GB)", "Keep only new episodes from now on",
     Unsubscribe (now a page listing every downloaded file that will be
     deleted). Settings → Storage has **Archived Podcasts** (berry,
     #b83280 / #c94593 in dark, validated beside its neighbours). The
     podcasts folder is in `compose.yaml`, `install.sh` and INSTALL.md.
     *After trying it (owner, 2026-12-23):* the first download sat a
     minute before starting (the helper was woken before the request was
     saved, so it slept its 60 seconds), with no progress, and the
     episode's row never changed until a reload. Now the helper is woken
     after saving; each row is its own piece (`_podcast_episode.html`):
     its buttons swap just that row, and the downloads box (every 2 s)
     brings along the rows it watches as they change (Waiting → a
     progress bar → ▶ and "Downloaded · size"). Its actions are buttons.
   - *Step 3 built (2026-12-23; database version 47,
     `app/podcast_schedule.py`):* keeping up by itself. A helper looks
     every 5 minutes: shows whose last check is older than the owner's
     choice are checked one at a time, and new episodes of kept shows
     download. **Settings → Podcasts** (the first of podcasts' own
     choices): "Check shows for new episodes" (every 1, 3, 6 (default), 12
     or 24 hours, or only when I press Check) and "Keep free on the disk"
     (10, 25 (default), 50, 100 or 200 GB: made much more generous by the
     owner the same day, since the disk is shared with radio, audiobooks
     and uploads, which don't check for room yet; how to share the disk
     between the kinds is still to decide). The choices say "(default)". A failed download is tried again
     after 10 minutes, then an hour, 3 tries in all ("The app tries again
     in about 10 minutes"; then "after 3 tries", waiting for Try again,
     which starts afresh). A feed that says it moved
     (`<itunes:new-feed-url>`) or forwards for good (301/308) is followed
     (the page says so for 30 days; http→https quietly), unless the new
     address fails or another show has it. A feed that stops working is
     counted: after two failures in a row the page says since when ("The
     show may have ended or moved. Everything here stays"), and its home
     tile says "Feed not working"; it clears on the next good check. The
     show page says when it was checked and when it's next due. The
     "Podcast feeds" heading in Settings (the time zone) became "Feeds you
     make for podcast apps", so it isn't confused with Podcasts.
6. **Importing old podcast archives:** matching files to a feed, CSV,
   OPML. *On the back burner (owner, 2026-12-23): podcasts first catch up
   with the other kinds (item 7). The notes below are step 5's later
   work, done meanwhile.*
   - *Room on the disk (2026-12-23, owner's concern: people archive
     hundreds of GB of podcasts without thinking ahead):* "Keep free on
     the disk" became one setting for the whole app (Settings → Storage,
     10/25 (default)/50/100/200 GB), checked before every big write, with
     plain messages when there isn't room and when the disk fills anyway.
     A warning at the top of every page (not on the phone): 60%, 70%,
     80% full (a note), then under 100, 50 and 20 GB left before Keep
     free (a warning), then stopped (an error); a button to Settings'
     Storage and Dismiss (until the next step; freeing space resets it).
     compose.yaml now gives the app all of /srv/airwave as one folder, so
     adding to the library moves files instead of copying (which briefly
     needed their room twice); uploads are held on that disk while they
     arrive, and each one's held copy is let go as soon as it's saved.
   - *The download queue's order (2026-12-23, database version 48; the
     owner saw two shows' back catalogues take turns, and the second
     show's box flip to "Starting to download…" whenever it wasn't its
     episode):* still one download at a time, but in line: episodes asked
     for one by one (and "Try again") and new episodes found by a check
     go to the front; whole back catalogues follow one show at a time, in
     the order chosen, newest first (`queued_at`, `front`). A show's box
     says where it stands: downloading (then N more from this show, about
     X GB), or "N episodes waiting (about X GB). Their turn comes after
     <show> (K episodes ahead)" with "See what's downloading". The
     Podcasts home page has one box for everything (what's downloading,
     N episodes waiting from K shows, about X GB) and Downloading /
     Waiting to download tags on the tiles, all keeping up by themselves.
     No time estimate (owner: with many servers involved it would only
     frustrate).
   - *Pause, Stopped and the count (2026-12-23, same pull request):*
     **Pause downloading** / **Resume downloading** on the Podcasts home
     page's box (a setting, `podcast_downloads_paused`, so it lasts
     through restarts): pause means pause, new episodes included, but new
     ones still join the front of the line and go first on Resume (owner's
     choice). The episode downloading goes back to its place. Each show's
     box says it's paused, with Resume; tiles say "Downloads paused". A
     show kept in full whose episodes were stopped says "Stopped. N
     episodes aren't downloaded yet (about X GB)" with **Download them**
     (they join the end of the line). The details line says "27 of 329
     downloaded (1.4 GB)": of the episodes the feed lists now with audio,
     "plus N the feed no longer lists" for ones kept after a feed dropped
     them, "· N couldn't be downloaded" when some failed, "All 329
     downloaded" when done; it keeps up as downloads finish.
   - *Downloads at once (2026-12-23, owner's question: why only one?):*
     Settings → Podcasts → "Downloads at once": 1, 2 (default), 3 or 4,
     never two of the same show (many shows' files pass through the same
     tracking addresses, so "per server" can't be told reliably; per show
     keeps each back catalogue in order and no show's server gets several
     at once). Four helpers start; each takes an episode only while fewer
     than the choice are going. The disk check counts what the others
     still have to come. The home page box: a heading ("Downloading 2
     episodes at once"), one line per possible download (progress, title,
     show; an empty one stays as space), and the waiting summary, so it
     keeps one size for a given choice, paused or not. "Go to the show"
     went (with several downloading it was ambiguous; the tiles say which
     are downloading). A waiting show says "Ahead of them: A and B (N
     episodes). Downloads go 2 at a time, one per show."
     The same day the owner chose to let the box shrink as shows finish:
     one line per show still in line (waiting or downloading), up to
     Downloads at once. It shrinks only when a whole show is done, never
     between two episodes of a show; it grows only when something joins
     (the owner's click, or a new episode of a show that wasn't in line).
     Watched on a trial with five pretend shows at different speeds: 333
     looks over three minutes, 4 size changes, one per show finished.
7. **Podcasts like the other kinds** (owner, 2026-12-23), one pull
   request each, in this order:
   - *Continue listening and New episodes (database version 49,
     `podcast_listening.dismissed`):* the Podcasts home page starts with
     **Continue listening** (downloaded episodes started, 10 seconds or
     more, and not finished; the last 4 played) and **New episodes** (the
     owner: "this is important"): downloaded episodes out in the last 30
     days, not played nor started, newest first, at most 3 from one show,
     8 in all. Then the downloads box (the shows moved to their own page
     later, below). Each card has the
     picture, the episode (to its place on the show's page), show, date
     and length (or a progress bar and time left), Play, and × to take it
     off (the place is kept; playing it again puts it back). On the phone
     too. When a download finishes and the rows change, the downloads
     box brings them along (it sends what the page has).
   - *Search (no database change):* the top bar's search box on
     podcasts' pages searches podcasts only (`/podcasts/search`,
     `podcasts.search`): **Shows** whose name, host or description match,
     then **Episodes** whose title or show notes do (with the show's name,
     so "why files egypt" works), newest first, the newest 100 shown. Every
     word must match, in any order, cut short or not, accents and case
     ignored. Words that only name a show find the show, not all its
     episodes (their notes often name it). Each episode is its show-page
     row, naming its show and linking to its place there: Play if it's
     downloaded, Download if not; a row waiting or downloading asks for
     itself every 2 seconds (`/podcasts/episodes/{id}/row`), since there's
     no downloads box on the page. Episodes not in the library yet are
     found too. Tried on the owner's two shows: about 0.1 s a search.
   - *Private feeds (database version 50, `feeds.podcast_show_id`;
     `app/podcastfeeds.py`):* a show's ☰ Actions → **Make a podcast
     feed** (then "Its podcast feed"): an ordinary feed (`kind =
     "podcast_show"`), a draft until published, with radio's private
     address, New private link, Unpublish, QR code and Delete. It holds
     every episode of the show the app has downloaded (whose file is
     there), including ones the show took out of its own feed, newest
     first (`itunes:type` episodic), with the show's real release dates
     (an episode its feed gave no date: when it was downloaded, never a
     made-up one) and the show's own ids (guids); new downloads join by
     themselves. The show's name, host, picture and description are read
     live. Files are sent from the podcasts folder
     (`/feeds/<token>/podcast/<episode id>.mp3`), only a published
     feed's own downloaded episodes. Listed on podcasts' Feeds page (the
     phone: published ones only). Unsubscribing deletes the show's feed
     (the confirmation page says so); deleting the feed keeps the show.
     Tried on a trial copy: The Why Files' 329 episodes (41.3 GB) in
     0.15 s.
   - *All of radio's feed choices (owner, 2026-12-23: "so you can dole
     them out to your phone at whatever cadence you wish"; database
     version 51, `podcast_feed_releases` and `podcast_feed_skips`, as
     radio's `feed_releases` and `feed_skips` but for podcast episodes):*
     "Make a podcast feed…" opens radio's feed form: the name (the
     show's to start), description and author (left empty: the show's),
     the order, and how episodes come out (all at once, or rolling:
     on demand, every day, weekdays, Weekend Warrior, weekly, every N
     days, at a time in a time zone; start with N; skip the first N,
     with "you've played up to…"). Then Edit details, Change picture,
     Release more now, Pause, Let everything out, as radio's. The owner's
     choices: **oldest first** unless changed (for a podcast feed the
     order is also the order a rolling feed lets them out), and
     **brand-new episodes wait their turn at the end of the line**: these
     feeds are for reliving a show's archive, not keeping up with it.
     Rolling episodes are dated when they came out, with "First released
     <date>." at the top of their notes; all-at-once ones keep the show's
     dates. Episodes out the same moment go by the show's episode
     numbers, then its feed's order. `app/rolling.py` serves both kinds
     (`SOURCES` gives a podcast feed's episodes; `_tables` its own
     release and skip tables). The feed page says how many of the show's
     episodes aren't downloaded (so not in the feed), with Download them.
   - *A Shows page (owner, 2026-12-23; no database change):* podcasts'
     menu is Home · Shows · Feeds, like audiobooks' Home · Books. Home
     keeps Continue listening, New episodes and the downloads box; the
     show tiles and **Add a show** move to **Shows** (`/podcasts/shows`,
     with its own downloads box keeping the tiles' tags up to date). A
     show's page goes back to "← All shows", and unsubscribing lands
     there. Before any show is added, both pages say how to add one.
   - *Finding a show by name (owner, 2026-12-24; no database change):*
     **Add a show** starts with "Find it by name": Search asks Apple's
     podcast directory (free, no account or key; only when pressed,
     `podcasts.search_directory`), and lists up to 25 shows with a feed
     address: picture (loaded by the browser from Apple), name, host,
     genre, episode count, latest episode, and **Subscribe** (the same as
     pasting its feed), or **Subscribed** for one already kept. Pasting a
     feed's address stays below. Tried for real: about 0.2 s a search.
   - *Podcast Index too (owner: "I DEFINITELY want podcast index as
     well"; no database change):* the open directory, which lists
     independent and older shows Apple doesn't. It needs a free account's
     key and secret (api.podcastindex.org), entered in **Settings →
     Podcasts → Podcast Index** (never in the code, which is public),
     kept as settings `podcast_index_key` / `podcast_index_secret`. Save
     checks them with a small search first (turned down: not kept;
     unreachable: kept, and says so); the secret is never shown again
     (only the key's last 4 characters); Remove takes them out. With a
     key, Add a show searches both directories at once
     (`podcasts.find_shows`) and lists one list: Apple's shows first,
     then the ones only Podcast Index has (the same show once, by feed
     address, ignoring http/https, "www." and a final "/", or by its
     Apple number); feeds Podcast Index marks dead are left out. If one
     directory fails, the other's shows are still listed, with a notice.
     Only a fingerprint of key + secret + time is sent, never the secret.
   - *Maybe someday (owner: "I don't know if I'll ever want that"):* a
     feed mixing several shows, or of hand-picked episodes.

Radio's own open items (messy tags above) shouldn't stall meanwhile.

Still to decide:
- How the kind drop-down works on the phone (see above).
- ~~Whether the drop-down should hide while only one kind is used~~:
  yes, when only one is ticked in Settings (2026-12-06).

### Later ideas (not committed)
- Multiple library folders, playlists / "collections", backups of the
  database. (Online episode logs: see
  "Look up episode details online" above.)

