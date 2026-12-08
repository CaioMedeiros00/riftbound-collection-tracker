"""Build a shareable, standalone copy of the app (no Python needed on the other PC).

    .venv\\Scripts\\python build.py

Produces  dist\\Riftbound Collection - Windows.zip  - upload it to Google Drive and share the link.

The package contains the card list and every card thumbnail, but NOT your collection, decks or
storage locations: each person who runs it starts with an empty collection of their own, stored in
their Windows profile (%LOCALAPPDATA%\\RiftboundCollection). No accounts needed.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import db
import images

BASE = db.BASE_DIR
BUILD = os.path.join(BASE, "build")
SEED = os.path.join(BUILD, "seed")
DIST = os.path.join(BASE, "dist")
APP_NAME = "Riftbound Collection"

README = """RIFTBOUND COLLECTION
====================

1. Extract this zip somewhere permanent, e.g. Documents
   (right-click > Extract All). Don't run it from inside the zip.
2. Open the folder and double-click "Riftbound Collection.exe".
   If Windows shows "Windows protected your PC", click "More info" > "Run anyway"
   (the app isn't signed by a publisher, which is normal for a personal project).
3. Optional: in the app, open the ... menu > "Create desktop shortcut".

Your collection is yours alone: it's saved on your own computer, in
%LOCALAPPDATA%\\RiftboundCollection. No account, no internet needed after the first start
(the card list and images are included). To back it up, use ... > Export collection CSV.

Getting a newer version: delete this folder and extract the new zip.
Your collection, decks and locations are kept.
"""


def source_db():
    """The card data to ship: the user's current database, opened read-only (never migrated/changed)."""
    for p in (os.environ.get("RIFTBOUND_DB"), os.path.join(db.USER_DIR, "riftbound.db"),
              os.path.join(db.LEGACY_DATA_DIR, "riftbound.db")):
        if p and os.path.exists(p):
            return p
    sys.exit("No card database found - run the app (or sync.py) once first.")


def make_seed_db():
    os.makedirs(SEED, exist_ok=True)
    out = os.path.join(SEED, "cards.db")
    if os.path.exists(out):
        os.remove(out)
    src = sqlite3.connect(f"file:{source_db()}?mode=ro", uri=True)
    dst = sqlite3.connect(out)
    src.backup(dst)
    src.close()
    # Strip everything personal - only the card list ships.
    for table in ("collection", "card_locations", "locations", "decks"):
        dst.execute(f"DELETE FROM {table}") if dst.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() else None
    dst.execute("PRAGMA journal_mode=DELETE")
    dst.commit()
    dst.execute("VACUUM")
    n = dst.execute("SELECT COUNT(*) FROM cards").fetchone()[0]
    personal = sum(dst.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                   for t in ("collection", "card_locations", "locations", "decks")
                   if dst.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone())
    dst.close()
    assert personal == 0, "personal data left in the seed database"
    print(f"Seed database: {n} cards, no personal data")
    return out


def gather_thumbs(seed_db):
    out = os.path.join(SEED, "thumbs")
    os.makedirs(out, exist_ok=True)
    conn = sqlite3.connect(seed_db)
    cards = conn.execute("SELECT riftbound_id, image_url FROM cards").fetchall()
    conn.close()
    have = images.thumb_index()
    missing = []
    for rid, url in cards:
        name = images._name(rid)
        dest = os.path.join(out, name)
        if os.path.exists(dest):
            continue
        if name in have:
            shutil.copy2(have[name], dest)
        else:
            missing.append((rid, url, dest))
    print(f"Thumbnails: {len(cards) - len(missing)} local, downloading {len(missing)}…")

    def dl(item):
        rid, url, dest = item
        p = images.fetch(rid, url, "thumb")  # saved to the per-user cache, then copied
        if p:
            shutil.copy2(p, dest)
        return p is not None
    with ThreadPoolExecutor(max_workers=16) as pool:
        ok = sum(pool.map(dl, missing))
    print(f"Thumbnails: {len(os.listdir(out))} in package ({len(missing) - ok} failed)")


def pyinstaller():
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("Installing PyInstaller…")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "pyinstaller"])
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
           "--name", APP_NAME, "--icon", os.path.join(BASE, "ui", "icon.ico"),
           "--add-data", f"{os.path.join(BASE, 'ui')}{os.pathsep}ui",
           "--add-data", f"{SEED}{os.pathsep}seed",
           "--exclude-module", "tkinter", "--exclude-module", "unittest",
           "--distpath", DIST, "--workpath", os.path.join(BUILD, "pyinstaller"), "--specpath", BUILD,
           os.path.join(BASE, "app.py")]
    print("Packaging with PyInstaller (takes a few minutes)…")
    subprocess.check_call(cmd)


def make_zip():
    folder = os.path.join(DIST, APP_NAME)
    with open(os.path.join(folder, "READ ME.txt"), "w", encoding="utf-8") as f:
        f.write(README)
    zip_base = os.path.join(DIST, f"{APP_NAME} - Windows")
    if os.path.exists(zip_base + ".zip"):
        os.remove(zip_base + ".zip")
    shutil.make_archive(zip_base, "zip", DIST, APP_NAME)
    size = os.path.getsize(zip_base + ".zip") / 1024 / 1024
    print(f"\nDone: {zip_base}.zip ({size:.0f} MB)")


if __name__ == "__main__":
    seed = make_seed_db()
    gather_thumbs(seed)
    pyinstaller()
    make_zip()
