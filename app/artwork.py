"""Pictures for episodes and series ("artwork").

Pictures come from two places in the library, which are only ever read:

- a picture stored inside an audio file (most tag formats can hold one);
- a picture file in a folder, such as ``cover.jpg`` or ``folder.jpg``.

The app keeps its own smaller copy of each picture in the data folder
(``artwork/``), so pages load quickly, even on a phone. Each copy is named
after a fingerprint of the picture (a "hash"), so a picture shared by many
files, like a show's logo, is stored only once.

Pictures can also be uploaded for a series. Those are kept in the data
folder (``uploaded-artwork/``), never in the library, and can't be made
again by a scan, so they belong in backups. Instead of a file, the owner
can give a picture's web address (``fetch_picture``: the app downloads
it, only then) or paste a copied picture (pages.js).

Which picture is shown:

- for a series: an uploaded one, else its folder's, else one from inside
  its files;
- for an episode: the one inside its (first) file, else its series'
  uploaded one, else its folder's.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import re
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote_to_bytes, urljoin, urlsplit

from PIL import Image, ImageOps

log = logging.getLogger(__name__)

# Picture files recognised in a folder, best first ("cover.jpg" beats
# "folder.png"). Any capitals are fine.
FOLDER_IMAGE_NAMES = ("cover", "folder", "front", "poster", "album", "artwork")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")

ART_SIZE = 600                     # longest side of the saved copy, in pixels
MAX_PICTURE_BYTES = 30_000_000     # bigger "pictures" are ignored
HASH_PATTERN = re.compile(r"^[0-9a-f]{20}$")

# Refuse absurdly large images (a damaged or hostile file could claim to be
# enormous and use up all the memory).
Image.MAX_IMAGE_PIXELS = 100_000_000


def folder_image_rank(filename: str) -> int | None:
    """How good a folder picture this file name is (0 = best), or None if
    it isn't one."""
    path = PurePosixPath(filename.lower())
    if path.suffix not in IMAGE_EXTENSIONS or path.stem not in FOLDER_IMAGE_NAMES:
        return None
    return FOLDER_IMAGE_NAMES.index(path.stem) * 10 + IMAGE_EXTENSIONS.index(path.suffix)


def embedded_picture(audio) -> bytes | None:
    """The picture stored inside an audio file (opened with mutagen), if
    any. The front cover is preferred when there are several."""
    tags = getattr(audio, "tags", None)
    try:
        # MP3, WAV, AIFF (ID3 tags)
        if tags is not None and hasattr(tags, "getall"):
            pictures = tags.getall("APIC")
            if pictures:
                best = next((p for p in pictures if p.type == 3), pictures[0])   # 3 = front cover
                return bytes(best.data)
        # FLAC
        pictures = getattr(audio, "pictures", None)
        if pictures:
            best = next((p for p in pictures if p.type == 3), pictures[0])
            return bytes(best.data)
        if tags is None:
            return None
        # M4A / M4B
        if "covr" in tags and tags["covr"]:
            return bytes(tags["covr"][0])
        # Ogg and Opus keep FLAC-style pictures, written as text
        if "metadata_block_picture" in tags:
            from mutagen.flac import Picture
            return bytes(Picture(base64.b64decode(tags["metadata_block_picture"][0])).data)
    except Exception:
        pass   # a damaged picture just means no picture
    return None


def art_path(art_dir: Path, art_hash: str) -> Path:
    """Where the saved copy of a picture lives (in folders of 256, so no
    folder gets too full)."""
    return art_dir / art_hash[:2] / f"{art_hash}.jpg"


def save_picture(data: bytes | None, art_dir: Path) -> str | None:
    """Save a smaller copy of a picture, unless one is saved already.
    Returns its fingerprint, or None if it isn't a usable picture."""
    if not data or len(data) > MAX_PICTURE_BYTES:
        return None
    art_hash = hashlib.sha1(data).hexdigest()[:20]
    target = art_path(art_dir, art_hash)
    if target.exists():
        return art_hash
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.draft("RGB", (ART_SIZE, ART_SIZE))   # quicker for big JPEGs
            # Phone photos are often stored sideways, with a note saying
            # which way is up: turn them the right way round.
            image = ImageOps.exif_transpose(image).convert("RGBA")
            image.thumbnail((ART_SIZE, ART_SIZE))
            # JPEG has no see-through parts: put the picture on white.
            flat = Image.new("RGB", image.size, "white")
            flat.paste(image, mask=image.getchannel("A"))
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(".part")
            flat.save(temporary, "JPEG", quality=85, optimize=True)
            temporary.replace(target)   # appears all at once, never half-written
    except Exception as error:
        log.info("Not a usable picture (%s)", error)
        return None
    return art_hash


def folder_and_parents(folder: str) -> list[str]:
    """'Shows/Suspense/1943' -> ['Shows/Suspense/1943', 'Shows/Suspense', 'Shows'].
    The top of the library only counts for files that are right there: a
    picture there isn't taken as the picture of every series."""
    found = [folder]
    while "/" in folder:
        folder = folder.rpartition("/")[0]
        found.append(folder)
    return found


def folder_art(folder_pictures: dict[str, str], folder: str) -> str | None:
    """The picture for a folder: its own, or the nearest folder above it
    that has one. ``folder_pictures`` maps folder -> picture fingerprint."""
    for candidate in folder_and_parents(folder):
        if candidate in folder_pictures:
            return folder_pictures[candidate]
    return None


# ------------------------------------------------- a picture from the web
#
# The owner pastes a picture's address and presses Fetch: the app downloads
# it (nothing else ever goes to the internet). Some sites turn away
# programs, so it asks the way a browser would. An address of a web page
# rather than a picture is followed to the page's own main picture (the
# one shown when it's shared), else a picture on it called a cover. "data:" addresses, which
# hold the picture itself (Google Images gives those), need no download.

FETCH_TIMEOUT = 15        # seconds
BROWSER = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
           "Chrome/130.0 Safari/537.36")
PAGE_BYTES = 2_000_000    # enough of a web page to find its picture


class CantFetch(Exception):
    """The picture couldn't be downloaded: the message says why, plainly."""


class _PagePicture(HTMLParser):
    """Finds a web page's main picture (og:image, twitter:image), else the
    first picture on it called a cover (LibriVox's book pages)."""

    def __init__(self):
        super().__init__()
        self.main: str | None = None
        self.cover: str | None = None

    @property
    def found(self) -> str | None:
        return self.main or self.cover

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "meta" and self.main is None:
            if (a.get("property") or a.get("name") or "").lower() in (
                    "og:image", "og:image:url", "og:image:secure_url", "twitter:image"):
                self.main = a.get("content", "").strip() or None
        elif tag == "img" and self.cover is None and a.get("src", "").strip():
            if "cover" in " ".join((a.get("alt", ""), a.get("class", ""), a.get("id", ""))).lower():
                self.cover = a["src"].strip()


def _open(url: str):
    """(Tests replace this.)"""
    request = urllib.request.Request(url, headers={
        "User-Agent": BROWSER, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"})
    return urllib.request.urlopen(request, timeout=FETCH_TIMEOUT)


def _data_address(url: str) -> bytes:
    head, _, body = url.partition(",")
    if not head.lower().startswith("data:image/"):
        raise CantFetch("That address doesn't hold a picture.")
    try:
        return base64.b64decode(body) if head.lower().endswith(";base64") else unquote_to_bytes(body)
    except ValueError:
        raise CantFetch("That picture's address is damaged. Try copying it again.") from None


def fetch_picture(url: str, follow_page: bool = True) -> bytes:
    """Download a picture from its web address (http, https, or data:).
    Raises CantFetch with a plain reason."""
    url = url.strip()
    if url.lower().startswith("data:"):
        return _data_address(url)
    parts = urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise CantFetch("That isn't a web address: it should start with https:// (or http://).")
    try:
        with _open(url) as response:
            kind = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if kind in ("text/html", "application/xhtml+xml"):
                page = response.read(PAGE_BYTES).decode(
                    response.headers.get_content_charset() or "utf-8", "replace")
                finder = _PagePicture()
                finder.feed(page)
                if follow_page and finder.found:
                    return fetch_picture(urljoin(response.geturl(), finder.found), follow_page=False)
                raise CantFetch("That address is a web page, not a picture. Right-click the picture "
                                "itself and choose “Copy Image Address” (or “Copy Image”, then paste it here).")
            data = response.read(MAX_PICTURE_BYTES + 1)
    except CantFetch:
        raise
    except urllib.error.HTTPError as error:
        refused = " Some sites turn the app away: copy the picture itself and paste it here instead." \
            if error.code in (401, 403, 429) else ""
        raise CantFetch(f"The site said no (error {error.code}).{refused}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        reason = getattr(error, "reason", None) or error
        if "timed out" in str(reason):
            raise CantFetch("The site took too long to answer.") from None
        raise CantFetch(f"The app couldn't reach that address ({reason}).") from None
    if len(data) > MAX_PICTURE_BYTES:
        raise CantFetch(f"That picture is too big (the limit is {MAX_PICTURE_BYTES // 1_000_000} MB).")
    return data
