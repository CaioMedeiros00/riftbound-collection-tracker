"""Download every Riftbound set and card into SQLite.

Two sources are merged:
  1. Riftcodex (https://riftcodex.com) - community API; includes promo sets and TCGplayer ids.
  2. Riot's official card gallery (playriftbound.com) - fills in sets/cards Riftcodex
     hasn't added yet (e.g. newly released sets like Radiance).

Usage:
    python sync.py            # sync sets + cards (your collection is never touched)
    python sync.py --images   # also pre-download all card thumbnails for offline use
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone

import db
import images

RIFTCODEX = "https://api.riftcodex.com"
RIFTCODEX_PAGE = 100  # API maximum
OFFICIAL = ("https://content.publishing.riotgames.com/publishing-content/v2.0/public/"
            "channel/riftbound_website/list")
OFFICIAL_PAGE = 200
HEADERS = {"User-Agent": "riftbound-collection-tracker/1.0", "Accept": "application/json"}

# Sets we never track even though the official gallery lists them.
EXCLUDED_SETS = {"OGS"}  # Origins: Proving Grounds (starter product)

# Name suffixes already encoded in the riftbound_id itself (e.g. "ogn-042a-298" is the alt art).
ID_ENCODED_SUFFIXES = {"", "alternate art", "overnumbered", "signature"}


def get_json(url, retries=3):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.load(resp)
        except Exception as exc:  # network hiccup / rate limit
            if attempt == retries - 1:
                raise RuntimeError(f"Failed to fetch {url}: {exc}") from exc
            time.sleep(2 ** attempt)


def to_int(value):
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def name_suffix(name):
    m = re.search(r"\(([^)]*)\)\s*$", name or "")
    return m.group(1).strip() if m else ""


# --------------------------------------------------------------------------- Riftcodex

def assign_keys(cards):
    """Return {key: card} with a unique, stable key per distinct printing.

    Riftcodex's riftbound_id is not unique:
      * some sets list the same card twice (one record has a TCGplayer id, one doesn't) -> merge
      * finish variants such as "(Metal)" reuse the base card's id -> give them their own key
    """
    out = {}
    score = lambda x: (bool(x.get("tcgplayer_id")), len(x.get("name") or ""))
    for c in cards:
        rid = c["riftbound_id"]
        suffix = name_suffix(c.get("name"))
        key = rid if suffix.lower() in ID_ENCODED_SUFFIXES else f"{rid}-{slug(suffix)}"
        prev = out.get(key)
        if prev is None or score(c) > score(prev):  # keep the more complete record
            out[key] = c
    return out


def riftcodex_row(key, c):
    attrs = c.get("attributes") or {}
    cls = c.get("classification") or {}
    text = c.get("text") or {}
    media = c.get("media") or {}
    meta = c.get("metadata") or {}
    return {
        "riftbound_id": key,
        "api_id": c.get("id"),
        "name": c.get("name") or "",
        "set_id": (c.get("set") or {}).get("set_id"),
        "collector_number": to_int(c.get("collector_number")),
        "type": cls.get("type"),
        "supertype": cls.get("supertype"),
        "rarity": cls.get("rarity"),
        "domains": ",".join(cls.get("domain") or []),
        "energy": to_int(attrs.get("energy")),
        "might": to_int(attrs.get("might")),
        "power": to_int(attrs.get("power")),
        "text_plain": text.get("plain"),
        "text_rich": text.get("rich"),
        "flavour": text.get("flavour"),
        "artist": media.get("artist"),
        "image_url": media.get("image_url"),
        "tags": ",".join(c.get("tags") or []),
        "alternate_art": int(bool(meta.get("alternate_art"))),
        "overnumbered": int(bool(meta.get("overnumbered"))),
        "signature": int(bool(meta.get("signature"))),
        "tcgplayer_id": c.get("tcgplayer_id"),
        "updated_on": meta.get("updated_on"),
    }


def fetch_riftcodex():
    """Returns (sets, rows, raw_ids). raw_ids are the un-suffixed ids, used to match the official data."""
    sets = [{"set_id": s["set_id"], "name": s["name"], "card_count": s.get("card_count"),
             "published_on": s.get("published_on")}
            for s in get_json(f"{RIFTCODEX}/sets?size=100")["items"]]

    first = get_json(f"{RIFTCODEX}/cards?size={RIFTCODEX_PAGE}&page=1")
    raw = list(first["items"])
    for page in range(2, first["pages"] + 1):
        print(f"  page {page}/{first['pages']}", end="\r")
        raw.extend(get_json(f"{RIFTCODEX}/cards?size={RIFTCODEX_PAGE}&page={page}")["items"])
    print()
    if len(raw) != first["total"]:
        print(f"  warning: API reported {first['total']} cards, received {len(raw)}")

    raw = [c for c in raw if c.get("riftbound_id")]
    keyed = assign_keys(raw)
    rows = [riftcodex_row(k, c) for k, c in keyed.items()]
    print(f"  {len(raw)} records -> {len(rows)} distinct printings (duplicates merged)")
    return sets, rows, {c["riftbound_id"] for c in raw}


# --------------------------------------------------------------------------- Official gallery

def labels(field, key="values"):
    return [v.get("label") for v in ((field or {}).get(key) or []) if v.get("label")]


def stat(card, name):
    return to_int(((card.get(name) or {}).get("value") or {}).get("id"))


def rich_to_plain(rich):
    text = re.sub(r"<br\s*/?>|</p>\s*<p[^>]*>", "\n", rich or "")
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip() or None


def official_id(card_id):
    """Riot writes signature printings as 'ogn-304-star-298'; Riftcodex uses 'ogn-304*-298'."""
    return card_id.replace("-star-", "*-")


def official_row(c, set_max):
    rid = official_id(c["id"])
    set_id = c["set"]["value"]["id"]
    number = to_int(c.get("collectorNumber"))
    types = labels(c.get("cardType"), "type")
    supertypes = labels(c.get("cardType"), "superType")
    tags = (c.get("tags") or {}).get("tags") or []
    code = rid.split("-")[1] if "-" in rid else ""

    signature = "*" in rid
    alternate_art = bool(re.fullmatch(r"[a-z]*\d+a", code))
    overnumbered = not signature and (code.startswith("sp") or bool(
        set_max.get(set_id) and number and number > set_max[set_id] and re.fullmatch(r"\d+a?", code)))
    if not types:
        # Some records lack cardType; the image alt text reads "Riftbound Spell: Name. ..."
        m = re.match(r"Riftbound (\w+)[:\s]", (c.get("cardImage") or {}).get("accessibilityText") or "")
        if m:
            types = [m.group(1)]

    # Match Riftcodex's naming style: "Champion - Title (Variant)".
    name = c.get("name") or ""
    subtitle = c.get("subtitle")
    variant = None
    if subtitle and subtitle.lower() in {"starter"}:
        variant, subtitle = subtitle, None
    if subtitle:
        name = f"{name} - {subtitle}"
    elif "Legend" in types and tags and not name.startswith(tags[0]):
        name = f"{tags[0]} - {name}"
    variant = variant or ("Signature" if signature else "Overnumbered" if overnumbered
                          else "Alternate Art" if alternate_art else None)
    if variant:
        name = f"{name} ({variant})"

    rich = (((c.get("text") or {}).get("richText")) or {}).get("body")
    image = c.get("cardImage") or {}
    return {
        "riftbound_id": rid,
        "api_id": c["id"],
        "name": name,
        "set_id": set_id,
        "collector_number": number,
        "type": types[0] if types else None,
        "supertype": supertypes[0] if supertypes else None,
        "rarity": (c.get("rarity") or {}).get("value", {}).get("label"),
        "domains": ",".join(labels(c.get("domain"))),
        "energy": stat(c, "energy"),
        "might": stat(c, "might"),
        "power": stat(c, "power"),
        "text_plain": rich_to_plain(rich),
        "text_rich": rich,
        "flavour": None,
        "artist": ", ".join(labels(c.get("illustrator"))) or None,
        "image_url": image.get("url"),
        "tags": ",".join(tags),
        "alternate_art": int(alternate_art),
        "overnumbered": int(overnumbered),
        "signature": int(signature),
        "tcgplayer_id": None,
        "updated_on": None,
    }


def fetch_official():
    """Returns (sets, rows) from Riot's official card gallery."""
    raw_sets = get_json(f"{OFFICIAL}/riftbound_gallery_sets?locale=en_US&from=0&limit=200")["data"]
    set_max = {s["id"]: s.get("collectorNumberMax") for s in raw_sets}

    cards, start = [], 0
    while True:
        page = get_json(f"{OFFICIAL}/riftbound_gallery_cards?locale=en_US&from={start}&limit={OFFICIAL_PAGE}")
        cards.extend(page["data"])
        total = page["metadata"]["totalItems"]
        start += OFFICIAL_PAGE
        print(f"  {min(start, total)}/{total}", end="\r")
        if start >= total or not page["data"]:
            break
    print()

    rows = {}
    for c in cards:
        try:
            r = official_row(c, set_max)
            rows[r["riftbound_id"]] = r
        except (KeyError, TypeError, AttributeError):
            pass  # skip malformed records rather than failing the whole sync
    counts = {}
    for r in rows.values():
        counts[r["set_id"]] = counts.get(r["set_id"], 0) + 1
    sets = [{"set_id": s["id"], "name": s["name"], "card_count": counts.get(s["id"]), "published_on": None}
            for s in raw_sets]
    return sets, list(rows.values())


# --------------------------------------------------------------------------- Images

def download_images(rows):
    print("Downloading card thumbnails...")
    total, failed = images.prefetch_thumbs(
        [(r["riftbound_id"], r["image_url"]) for r in rows],
        progress=lambda d, t: print(f"  {d}/{t}", end=chr(13)))
    print()
    print(f"  {total - failed} downloaded, {failed} failed, {len(rows) - total} already cached")


# --------------------------------------------------------------------------- Sync

def sync(with_images=False):
    sets, rows, errors = {}, {}, []
    rc_raw_ids, official_set_ids = set(), set()

    print("Fetching from Riftcodex...")
    try:
        rc_sets, rc_rows, rc_raw_ids = fetch_riftcodex()
        sets.update({s["set_id"]: s for s in rc_sets})
        rows.update({r["riftbound_id"]: r for r in rc_rows})
    except RuntimeError as e:
        errors.append(str(e))
        print(f"  skipped: {e}")

    print("Fetching from the official Riftbound card gallery...")
    try:
        off_sets, off_rows = fetch_official()
        official_set_ids = {s["set_id"] for s in off_sets}
        known = set(rows) | rc_raw_ids
        if not rc_raw_ids:
            # Riftcodex unavailable: keep the cards we already have rather than overwriting
            # them, and treat "ogs-019-024" as known when "ogs-019-024-starter" exists.
            conn = db.connect()
            existing = [rid for (rid,) in conn.execute("SELECT riftbound_id FROM cards")]
            conn.close()
            for rid in existing:
                parts = rid.split("-")
                known.update("-".join(parts[:i]) for i in range(2, len(parts) + 1))
        added = [r for r in off_rows if r["riftbound_id"] not in known]
        rows.update({r["riftbound_id"]: r for r in added})
        for s in off_sets:
            if s["set_id"] not in sets:
                sets[s["set_id"]] = s
        by_set = {}
        for r in added:
            by_set[r["set_id"]] = by_set.get(r["set_id"], 0) + 1
        print(f"  {len(off_rows)} cards; {len(added)} not in Riftcodex added "
              f"({', '.join(f'{k}: {v}' for k, v in sorted(by_set.items())) or 'none'})")
    except RuntimeError as e:
        errors.append(str(e))
        print(f"  skipped: {e}")

    if not rows:
        raise RuntimeError("No card data could be downloaded:\n  " + "\n  ".join(errors))

    # Track main sets only. The official gallery lists exactly the main sets; if it was
    # unreachable, fall back to excluding anything Riftcodex labels as a promo set.
    if official_set_ids:
        allowed = set(official_set_ids)
    else:
        allowed = {sid for sid, s in sets.items() if "promo" not in (s["name"] or "").lower()}
    allowed -= EXCLUDED_SETS
    skipped = sorted(set(sets) - allowed)
    sets = {sid: s for sid, s in sets.items() if sid in allowed}
    rows = [r for r in rows.values() if r["set_id"] in allowed]
    if skipped:
        print(f"Skipping promo / non-main sets: {', '.join(skipped)}")
    conn = db.connect()
    cols = list(rows[0].keys())
    updates = ", ".join(f"{c}=excluded.{c}" for c in cols if c != "riftbound_id")
    sql = (f"INSERT INTO cards ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)}) "
           f"ON CONFLICT(riftbound_id) DO UPDATE SET {updates}")
    with conn:
        for s in sets.values():
            conn.execute(
                """INSERT INTO sets (set_id, name, card_count, published_on)
                   VALUES (:set_id, :name, :card_count, :published_on)
                   ON CONFLICT(set_id) DO UPDATE SET name=excluded.name, card_count=excluded.card_count,
                       published_on=COALESCE(excluded.published_on, sets.published_on)""", s)
        for sid in {r["set_id"] for r in rows if r["set_id"]} - set(sets):
            conn.execute("INSERT OR IGNORE INTO sets (set_id, name) VALUES (?, ?)", (sid, sid))
        conn.executemany(sql, rows)

        # Drop cards we no longer track (unless owned). Cards from excluded sets are always
        # dropped; other stale cards only when every source succeeded, so a temporary outage
        # can't wipe out a set.
        current = {r["riftbound_id"] for r in rows}
        owned = {rid for (rid,) in conn.execute("SELECT riftbound_id FROM collection")}
        stale = [(rid, sid) for rid, sid in conn.execute("SELECT riftbound_id, set_id FROM cards")
                 if rid not in current and (sid not in allowed or not errors)]
        conn.executemany("DELETE FROM cards WHERE riftbound_id=?",
                         [(rid,) for rid, _ in stale if rid not in owned])
        kept = sorted(rid for rid, _ in stale if rid in owned)
        if kept:
            print(f"  note: kept {len(kept)} owned cards no longer tracked: {', '.join(kept)}")
        conn.execute("DELETE FROM sets WHERE set_id NOT IN (SELECT DISTINCT set_id FROM cards "
                     "WHERE set_id IS NOT NULL)")
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('last_sync', ?)",
                     (datetime.now(timezone.utc).isoformat(timespec="seconds"),))
    print(f"{len(rows)} cards across {len(sets)} sets saved to {db.DB_PATH}")
    if errors:
        print("Warning: one source failed, so this sync may be incomplete. Run it again later.")

    if with_images:
        download_images(rows)
    conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--images", action="store_true", help="also pre-download all card thumbnails")
    args = parser.parse_args()
    try:
        sync(with_images=args.images)
    except RuntimeError as e:
        sys.exit(str(e))
