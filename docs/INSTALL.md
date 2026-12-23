# Installing Airwave Archive

This guide sets up Airwave Archive on an **Ubuntu Server** machine, such as a
virtual machine (VM) on Proxmox. Every command goes in the server's terminal,
either at the console or over SSH. Type or paste each command block, press
**Enter**, and wait for it to finish before going on.

> Commands starting with `sudo` run as the administrator. Ubuntu will ask for
> your password the first time. Nothing appears while you type it; that's
> normal.

Recommended machine: 2 CPU cores, 4 GB RAM, and a disk with room for the
operating system (about 32 GB) plus your recordings and room to grow. See
"Recommended server" in [`PLAN.md`](PLAN.md).

## The quick way: one command

If you'd rather not go through the steps below, one command does all of
them for you (it makes the folders, installs Docker if needed, downloads
the app and starts it):

1. Log in to the server as your everyday user (not `root`).
2. Paste this and press **Enter**:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/cainram/airwave-archive/main/install.sh | bash
   ```

3. Type your password when asked. The first time takes a few minutes.
   It asks which **port** to use (see "Change the port" below): press
   **Enter** to take 80, so the address needs no port.
4. At the end it prints the address to open in a browser, like
   `http://192.168.1.50`. Then carry on at **Step 4** below to add
   recordings.

Running the same command again later updates the app (or changes the
port: type a new one when asked). It never touches
your recordings, audiobooks or the app's database. (To use `docker`
commands yourself without `sudo`, log out and back in once.)

---

## Step 1 — Create the app's folders

The app keeps everything in `/srv/airwave`: your recordings (`library`),
your audiobooks (`audiobooks`), the podcast episodes it downloads
(`podcasts`), uploads waiting for review (`inbox`), and
its own information (`data`).

1. Create the folders:

   ```bash
   sudo mkdir -p /srv/airwave/library /srv/airwave/audiobooks /srv/airwave/podcasts /srv/airwave/inbox /srv/airwave/data
   ```

2. Make them yours:

   ```bash
   sudo chown -R 1000:1000 /srv/airwave
   ```

   (`1000` is the user number the app runs as. On a fresh Ubuntu install, the
   first user you created is also `1000`, so your files and the app's files
   match.)

3. Check it worked:

   ```bash
   ls /srv/airwave
   ```

   You should see `data  inbox  library`.

## Step 2 — Install Docker

Docker runs the app in a sealed container. Install it from Docker's own
source, **not** the Ubuntu "snap" version.

1. Add Docker's package source:

   ```bash
   sudo apt-get update && sudo apt-get install -y ca-certificates curl git
   ```

   ```bash
   sudo install -m 0755 -d /etc/apt/keyrings
   ```

   ```bash
   sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
   ```

   ```bash
   sudo chmod a+r /etc/apt/keyrings/docker.asc
   ```

   ```bash
   printf 'Types: deb\nURIs: https://download.docker.com/linux/ubuntu\nSuites: %s\nComponents: stable\nSigned-By: /etc/apt/keyrings/docker.asc\n' "$(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")" | sudo tee /etc/apt/sources.list.d/docker.sources
   ```

   It prints five lines. The `Suites:` line should show your Ubuntu
   version's codename (like `noble`).

2. Install Docker:

   ```bash
   sudo apt-get update && sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
   ```

3. Let your user run Docker without `sudo`:

   ```bash
   sudo usermod -aG docker $USER
   ```

   Then **log out and log back in** (or reboot) for this to take effect.

4. Check it worked:

   ```bash
   docker run --rm hello-world
   ```

   You should see "Hello from Docker!".

## Step 3 — Download and start Airwave Archive

1. Download the project into your home folder:

   ```bash
   cd ~ && git clone https://github.com/cainram/airwave-archive.git
   ```

   If it says `git: command not found`, install it with
   `sudo apt-get install -y git` and try again.

2. Build and start it:

   ```bash
   cd ~/airwave-archive && docker compose up -d --build
   ```

   The first time takes a minute or two while it downloads and builds.
   `-d` means "keep running in the background."

3. Open it in a browser: `http://<server-address>:8000`

   Replace `<server-address>` with the server's IP address, or its Tailscale
   name if you use Tailscale. To find the IP, run `hostname -I` on the server.

   You should see the **Series** page. It will say there are no episodes
   until you add some recordings.

## Step 4 — Add some recordings

Copy audio files into `/srv/airwave/library/`, in any folder structure you
like. For example, from another Linux or Mac computer:

```bash
scp -r "/path/to/Suspense" youruser@<server-address>:/srv/airwave/library/
```

Then click **Library** in the menu at the top and press **Rescan**. The first scan reads every
file; later scans only look at files that are new or have changed, so they
are much faster.

For a few files at a time, you can also upload them in the app: click
**Inbox** in the menu. Uploads wait in `/srv/airwave/inbox/radio/`
(separate from the library) until you add or reject them. Files copied into
that folder by hand show up there too. (Audiobooks have an inbox of their
own, in `/srv/airwave/inbox/audiobooks/`.) **Add to library** moves a file next to the
other recordings of its series (or into a new folder named after the
series, or `Unsorted` if it has none). A file with the same name is never
replaced: a number is added instead.

The inbox also takes **zips**: an export from another Airwave Archive (its
episodes arrive with all their details) or any zip of recordings. An
uploaded zip is unpacked straight away; a zip copied into the inbox folder
by hand gets an **Unpack** button (faster for very big zips). Unpacking
needs free disk space for the recordings, as well as the zip itself.

### Audiobooks

Choose **Audiobooks** in the drop-down at the top. Books live in
`/srv/airwave/audiobooks/`, apart from the radio library, one folder per
book: `Author/Title/`, or `Author/Series/1 - Title/` for a book in a series.

- **From the Audiobooks inbox** (**Inbox** in the audiobooks menu): upload
  a book's files (or its zip, as LibriVox gives them). Files that share an
  album are one book. It opens right there as a card for each chapter:
  check the details and the chapters (type a number to reorder them), then
  **Add to audiobooks**, and they move into the book's folder.
- **A collection you already have** (laid out that way, as AudioBookshelf
  does): copy it into the folder, or add a line under `- /srv/airwave:/airwave`
  in `compose.yaml` such as `- /path/to/your/audiobooks:/airwave/audiobooks`
  (files you add then copy into it rather than move). Then press
  **Rescan** on the Books page.

**Updating from a version before audiobooks?** Make the folder first, so
it's yours rather than Docker's:

```bash
mkdir -p /srv/airwave/audiobooks
sudo chown 1000:1000 /srv/airwave/audiobooks
docker compose up -d --build
```

### Podcasts

Choose **Podcasts** in the drop-down at the top, then **Add a show** and
paste the show's feed address (an Apple Podcasts page's address works too).
The show's page lists every episode its feed has. Choose **Keep
everything** (the page says how much room that takes) or **Only new
episodes from now on**; any episode can also be downloaded on its own.
Episodes download in the background, two at a time unless changed in
Settings ("Downloads at once"), into
`/srv/airwave/podcasts/`, one folder per show
(`Show/2026-12-20 - Title.mp3`), and play in the app. The app checks each
show for new episodes by itself (every 6 hours unless changed in
Settings).

The Podcasts menu has **Home** (Continue listening and New episodes),
**Shows** and **Feeds**. A show's ☰ Actions → **Make a podcast feed…**
makes a private feed of its downloaded episodes for your phone, oldest
first, all at once or on a rolling schedule, as radio's feeds do.

### Room on the disk

Podcasts and audiobooks take a lot of room, so the app watches the disk:

- A notice at the top of the pages says when the disk is 60%, 70% and 80%
  full, and again as it gets close to full, with a button to the Storage
  readout in Settings and a Dismiss button.
- It never fills the disk past **Keep free on the disk** (Settings, under
  Storage: 25 GB unless changed). Uploads, adding to the library,
  converting and podcast downloads stop and say so first.

**Updating from a version before 26.12.2?** The app now uses all of
`/srv/airwave` as one folder (so files move into the library instantly
instead of being copied), and makes any folders it needs inside it. If
you changed `compose.yaml`, put your changes back after updating. Make
sure the folder is yours rather than Docker's, then update:

```bash
sudo chown 1000:1000 /srv/airwave
cd ~/airwave-archive && git pull && docker compose up -d --build
```

## Back up the data folder

The app keeps its database in `/srv/airwave/data`. It's small, and it will
hold all the information you add, so include it in your backups. (The app
only changes the recordings in `/srv/airwave/library` when you ask it to,
after a page showing exactly what will happen: adding the files you
approve in the inbox, deleting, converting odd formats, writing details
into files, or renaming and organizing them. Back up your recordings too.)

The `artwork` folder inside it holds the app's small copies of pictures
from your library. It doesn't need backing up: a scan makes the copies
again. The `uploaded-artwork` folder holds pictures you uploaded in the
app; those can't be made again, so keep them in your backups.

To give a series a picture, either open the series and press **Change
picture…** to upload one, or put a picture file named `cover.jpg` (or
`folder.jpg`, or `.png`) in its folder in the library and press
**Rescan**. An uploaded picture wins over one from the library.

When a new version of the app needs to change how its database is laid
out, it first saves a copy named like `airwave.db.before-v2` in the same
folder. Once the new version is working, you can delete these copies.

---

## Change the port

A **port** is like an apartment number for the app on the server: the
address `http://192.168.1.50:8080` means "the app at number 8080 on that
server". Browsers use 80 when an address names no number, so the install
script suggests **80** for a new install (`http://192.168.1.50` is then
enough), or 8000 if another program already has 80. An install that has
a port keeps it unless you type another.

1. Log in to the server and run the install command again:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/cainram/airwave-archive/main/install.sh | bash
   ```

   (Or, from inside `~/airwave-archive`: `bash install.sh`.)
2. When it asks `Port for Airwave Archive [8000]:` (the brackets show the
   port it has now), type the new number
   (for example `8080`) and press **Enter**. If another program is using
   that number, it says so and asks again.
3. At the end it prints the new address. Open that one from now on, and
   update any bookmarks.
4. **Feeds on your phone use the old address**, so add each one again:
   open the app's **Feeds** page, open the feed, and scan its QR code.

The answer is kept in a small file, `~/airwave-archive/.env`, so updates
keep your port. Without that file (an install done by hand, as in Step 3
above), the app uses 8000. To set the port by hand, put this
line in that file, then run `docker compose up -d`:

```
AIRWAVE_PORT=80
```

## Everyday commands

Run these from inside the `~/airwave-archive` folder.

| To… | Run |
|-----|-----|
| Update to the newest version | `git pull && docker compose up -d --build` |
| Change the port | `bash install.sh` (it asks; see above) |
| Stop the app | `docker compose down` |
| Start it again | `docker compose up -d` |
| See its log (for troubleshooting) | `docker compose logs --tail 50` |

## Troubleshooting

- **The page won't load.** Check that it's running with `docker compose ps`.
  The status should say "running" or "healthy". If not, look at
  `docker compose logs --tail 50`.
- **Some files are missing or show "unknown" length.** The app can only see
  files your user can read. Fix the permissions with:

  ```bash
  sudo chmod -R a+rX /srv/airwave/library
  ```

  Then press **Rescan**.
