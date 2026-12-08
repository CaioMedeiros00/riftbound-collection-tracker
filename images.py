"""Local cache of card images.

Card art is served by Riot's Sanity CDN, which resizes on request, so we download small
JPEG thumbnails (~25 KB) for the grid and a larger JPEG only when a card is opened.
"""
import os
import re
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

import db

THUMB_DIR = os.path.join(db.DATA_DIR, "thumbs")     # writable, per user
LARGE_DIR = os.path.join(db.DATA_DIR, "images")
# Read-only places that may already hold thumbnails: the packaged app's bundle, and the
# pre-per-user data folder when running from source.
SEED_THUMB_DIRS = [d for d in (os.path.join(db.SEED_DIR, "thumbs"), os.path.join(db.LEGACY_DATA_DIR, "thumbs"))
                   if os.path.abspath(d) != os.path.abspath(THUMB_DIR)]
THUMB_WIDTH = 300
LARGE_WIDTH = 744
USER_AGENT = "riftbound-collection-tracker/1.0"


def _name(riftbound_id):
    return re.sub(r"[^A-Za-z0-9_-]", "_", riftbound_id) + ".jpg"


def path(riftbound_id, kind):
    """Existing file for this image if there is one anywhere, else where to save it."""
    name = _name(riftbound_id)
    if kind == "thumb":
        for d in [THUMB_DIR, *SEED_THUMB_DIRS]:
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
        return os.path.join(THUMB_DIR, name)
    return os.path.join(LARGE_DIR, name)


def thumb_index():
    """{file name: full path} for every thumbnail available locally (one directory scan each)."""
    index = {}
    for d in reversed([THUMB_DIR, *SEED_THUMB_DIRS]):  # user's own copies win
        if os.path.isdir(d):
            index.update({n: os.path.join(d, n) for n in os.listdir(d) if n.endswith(".jpg")})
    return index


def sized_url(url, kind):
    width = THUMB_WIDTH if kind == "thumb" else LARGE_WIDTH
    quality = 80 if kind == "thumb" else 90
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}w={width}&fm=jpg&q={quality}"


def fetch(riftbound_id, url, kind):
    """Return the cached file path, downloading it first if needed. None on failure."""
    dest = path(riftbound_id, kind)
    if os.path.exists(dest):
        return dest
    if not url:
        return None
    try:
        req = urllib.request.Request(sized_url(url, kind), headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
    except Exception:
        return None
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = f"{dest}.{os.getpid()}.{threading.get_ident()}.part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    return dest


def prefetch_thumbs(cards, workers=16, progress=None, on_item=None):
    """Download thumbnails for every (riftbound_id, url) pair that isn't cached yet.

    Downloads run in parallel but are submitted in the given order, so earlier cards arrive first.
    `on_item(riftbound_id, path)` is called for each thumbnail saved."""
    todo = [(rid, url) for rid, url in cards if url and not os.path.exists(path(rid, "thumb"))]
    done = failed = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch, rid, url, "thumb"): rid for rid, url in todo}
        for fut in as_completed(futures):
            done += 1
            result = fut.result()
            if result is None:
                failed += 1
            elif on_item:
                on_item(futures[fut], result)
            if progress:
                progress(done, len(todo))
    return len(todo), failed
