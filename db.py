"""SQLite storage for Riftbound card data and the user's collection.

Where things live:
  APP_DIR   the program and its read-only resources (ui/, seed/). Inside the packaged .exe this is
            PyInstaller's bundle folder; when running from source it's this folder.
  USER_DIR  this Windows user's own data: collection database, downloaded images, UI settings.
            %LOCALAPPDATA%\\RiftboundCollection - so every person who runs the app has their own
            private collection, and replacing the app folder never touches it.
"""
import os
import shutil
import sqlite3
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FROZEN = getattr(sys, "frozen", False)
APP_DIR = getattr(sys, "_MEIPASS", BASE_DIR)
SEED_DIR = os.path.join(APP_DIR, "seed")            # bundled card database + thumbnails (packaged app)
LEGACY_DATA_DIR = os.path.join(BASE_DIR, "data")    # where data lived before per-user storage

USER_DIR = os.environ.get("RIFTBOUND_HOME") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "RiftboundCollection")
# RIFTBOUND_DB lets tests run against a copy instead of your real collection.
DB_PATH = os.environ.get("RIFTBOUND_DB") or os.path.join(USER_DIR, "riftbound.db")
DATA_DIR = os.path.dirname(os.path.abspath(DB_PATH))  # images and UI settings are kept next to the DB


def _first_run_setup():
    """Give a new user a database: their old one (pre per-user storage) or the bundled card list."""
    if os.path.exists(DB_PATH) or os.environ.get("RIFTBOUND_DB"):
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    legacy = os.path.join(LEGACY_DATA_DIR, "riftbound.db")
    source = legacy if (not FROZEN and os.path.exists(legacy)) else os.path.join(SEED_DIR, "cards.db")
    if os.path.exists(source):
        # sqlite's backup API copies consistently even if the source has a pending WAL file.
        src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        dst = sqlite3.connect(DB_PATH)
        src.backup(dst)
        dst.close()
        src.close()
    # Bring along UI settings from the old location when migrating (remembered filters etc.).
    old_web = os.path.join(LEGACY_DATA_DIR, "webdata")
    if not FROZEN and os.path.isdir(old_web) and not os.path.exists(os.path.join(DATA_DIR, "webdata")):
        shutil.copytree(old_web, os.path.join(DATA_DIR, "webdata"), dirs_exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS sets (
    set_id        TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    card_count    INTEGER,
    published_on  TEXT
);

CREATE TABLE IF NOT EXISTS cards (
    riftbound_id      TEXT PRIMARY KEY,   -- e.g. "ogn-001-298", stable across syncs
    api_id            TEXT,
    name              TEXT NOT NULL,
    set_id            TEXT REFERENCES sets(set_id),
    collector_number  INTEGER,
    type              TEXT,
    supertype         TEXT,
    rarity            TEXT,
    domains           TEXT,               -- comma separated
    energy            INTEGER,
    might             INTEGER,
    power             INTEGER,
    text_plain        TEXT,
    text_rich         TEXT,
    flavour           TEXT,
    artist            TEXT,
    image_url         TEXT,
    tags              TEXT,               -- comma separated
    alternate_art     INTEGER DEFAULT 0,
    overnumbered      INTEGER DEFAULT 0,
    signature         INTEGER DEFAULT 0,
    tcgplayer_id      TEXT,
    updated_on        TEXT
);

CREATE INDEX IF NOT EXISTS idx_cards_set ON cards(set_id, collector_number);
CREATE INDEX IF NOT EXISTS idx_cards_name ON cards(name);

-- The collection is kept in its own table so re-syncing card data never touches it.
CREATE TABLE IF NOT EXISTS collection (
    riftbound_id  TEXT PRIMARY KEY,
    quantity      INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Where copies are kept. A card's copies can be split across locations; copies not assigned
-- anywhere are "unsorted". The sum here never exceeds collection.quantity.
CREATE TABLE IF NOT EXISTS locations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS card_locations (
    riftbound_id  TEXT NOT NULL,
    location_id   INTEGER NOT NULL REFERENCES locations(id) ON DELETE CASCADE,
    quantity      INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (riftbound_id, location_id)
);

CREATE TABLE IF NOT EXISTS decks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    list        TEXT NOT NULL,              -- the decklist exactly as pasted
    fixes       TEXT NOT NULL DEFAULT '{}', -- JSON: unrecognised line name -> chosen card name
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


def connect():
    _first_run_setup()
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")      # fast commits, readers don't block the writer
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn):
    """Older databases tracked foils separately; fold them into a single quantity."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(collection)")}
    if "foil_quantity" in cols:
        with conn:
            conn.execute("ALTER TABLE collection RENAME TO collection_old")
            conn.executescript(SCHEMA)
            conn.execute("INSERT INTO collection (riftbound_id, quantity, updated_at) "
                         "SELECT riftbound_id, quantity + foil_quantity, updated_at FROM collection_old "
                         "WHERE quantity + foil_quantity > 0")
            conn.execute("DROP TABLE collection_old")
