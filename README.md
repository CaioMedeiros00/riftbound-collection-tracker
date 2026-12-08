# Riftbound Collection Tracker

A desktop app for recording which Riftbound cards you own and how many copies you have.

- **Desktop app:** a native window (Qt/PySide6) running an HTML/JavaScript interface from `ui/`, backed by Python and a **SQLite** database at `data/riftbound.db`. No browser or server is involved.
- **Main sets only:** Origins, Spiritforged, Unleashed, Vendetta and Radiance. Proving Grounds and promo, judge and event cards are not tracked. New main sets are added automatically when they appear in Riot's official card gallery (to skip one, add its code to `EXCLUDED_SETS` in `sync.py`).
- **One count per card:** foil and non-foil copies count the same.
- **Card data** is merged from two sources:
  - The free [Riftcodex API](https://riftcodex.com) is the main source.
  - [Riot's official card gallery](https://playriftbound.com/en-us/card-gallery/) adds cards Riftcodex doesn't have yet.

## Run it

Double-click **Riftbound Collection** on your desktop.

The shortcut points into this folder, so keep the folder where it is. If you do move it, open the moved folder and run `.venv\Scripts\python install_shortcut.py` to recreate the shortcut. If `.venv` stopped working after the move, delete it and run `start.bat` once.

On a new computer, double-click **`start.bat`** once instead. It creates the `.venv` folder and installs PySide6, which takes about a minute. Then run `install_shortcut.py` to add the desktop shortcut.

To run it by hand:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

If the card database is empty, the app downloads it automatically on first launch.

## Using the app

| Action | How |
|---|---|
| Add / remove copies | Click **−** / **+** on a card |
| Keyboard (selected card) | **+** / **−** add or remove a copy, **0–9** set the count directly, arrow keys move between cards |
| Undo | **Ctrl+Z** undoes the last change |
| Quick logging | Press **/**, type part of a name, then **Shift+Enter** adds a copy of the top result. The search box stays focused, so you can log a stack of cards without touching the mouse. |
| Card details | Click a card. The right-hand panel shows the large art, rules text, stats and a big counter (type a number or use ↑/↓). |
| Filter | Set list (with completion bars), Owned / Missing / Need playset (fewer than 3) / Tradeable (more than 3), domain, rarity and type chips (combine several), base vs. special printings |
| View | Sort order, card size slider, and "Dim cards I don't own" |
| Menu (⋯) | Download all images for offline use, Import / Export CSV, keyboard shortcuts |
| New cards | **Sync** in the top bar, or run `python sync.py` |

Changes save instantly. Syncing never changes your collection, which is stored in a separate table.

## Sharing the app (Google Drive)

Each person gets their own private collection automatically, with no accounts. The app keeps every Windows user's collection, decks and locations on their own PC, in `%LOCALAPPDATA%\RiftboundCollection`, separate from the program folder.

**To build the shareable package:**

```
.venv\Scripts\python build.py
```

This creates `dist\Riftbound Collection - Windows.zip` (about 260 MB). It's a standalone app, so the other PC doesn't need Python. It includes the full card list and every card thumbnail, so it works offline from the first launch. It contains **none** of your collection, decks or locations.

**To share it:**
1. Upload the zip to Google Drive.
2. Right-click it → **Share** → under General access choose **Anyone with the link** → **Copy link**, and send the link.

**What your friends do:**
1. Download the zip and extract it (right-click → **Extract All**).
2. Double-click **Riftbound Collection.exe**. If Windows shows "Windows protected your PC", click **More info** → **Run anyway**. This appears because the app isn't signed by a registered publisher.
3. Optionally, use **⋯ → Create desktop shortcut**.

There's a `READ ME.txt` with these steps inside the zip.

**Updates:** rebuild and share a new zip. People delete their old app folder and extract the new one. Their collections live elsewhere, so they're kept.

**Don't share your data folder.** To copy a collection between PCs, use **Export / Import CSV**. **⋯ → Open my data folder** shows where your own collection is stored.

## Banned cards

Cards on Riot's ban list get a red **BANNED** badge on their tile and a "Banned since …" tag in the detail panel. Cards whose ban is announced but not yet in effect get an orange **BANNED 23 NOV**-style badge, which turns red on that date. **Show → Banned** lists them all, and the Decks tab warns when a decklist contains a banned card. Every printing of a banned card (alt art, overnumbered…) is marked.

The card sources don't publish bans, so the list lives in `bans.py`. When Riot announces new bans, add a line there (card name + date) and restart the app.

## Storage locations: where is each card?

Keep track of which binder, box or deck each card is in.

- **Create locations:** in the Collection sidebar, under **Locations**, click **+ Add** (e.g. *Binder 1*, *Red deck box*, *Trade binder*). Hover over a location to rename (✎) or delete (×) it. Deleting a location never removes cards: they simply become unsorted.
- **Store a card:** select it and use **Stored in** in the detail panel. The **Store in…** picker puts all of its unsorted copies in one place at once. A card's copies can be split across several locations: **+** moves an unsorted copy there (or adds a new copy if none are unsorted), and **−** takes a copy out, leaving it unsorted but still owned.
- **Find cards:** click a location in the sidebar to see only the cards stored there. **No location** shows copies you haven't put away yet.
- **Building a deck:** the Decks tab shows where your copies of each card are (e.g. *Binder 1 ×2 · Red deck box ×1*), so you know where to pull them from.
- **Lowering a card's count:** location counts adjust automatically, taking copies from the most recently created location first.
- **Backups:** **Export / Import CSV** includes a `locations` column (`Binder 1=2; Red deck box=1`), so a backup restores where everything is.

## Decks: what do I still need?

Open the **Decks** tab, click **New deck**, and paste a decklist copied from any website (or use **Paste from clipboard**). Then click **Check against my collection** (or press **Ctrl+Enter**).

**Accepted formats** (they can be mixed):
- **Name lists:** `3 Seal of Unity`, `3x Seal of Unity`, `Seal of Unity x3`, with or without section headers (`Legend:`, `Champion:`, `Main deck:`, `Battlefields:`, `Runes:`, `Sideboard:`). "Total: 40" lines are ignored.
- **Card codes:** `OGN-265`, `OGN-265/298`, or next to a name: `2 Hidden Blade (OGN-213)`
- **Tabletop Simulator lists:** `OGN-265-1 OGN-246-1 …`, one token per copy
- **Pixelborn deck codes**

**What you get:**
- **Still need:** each missing card with a red ×N badge, plus a completion bar. **Already have** lists the rest.
- **Every printing counts:** an alt-art, signature or overnumbered copy you own counts toward the deck.
- **Save image / Copy image:** a PNG of exactly what's missing, ready to send to a store or post in a chat. **Copy list** gives the same as text (`2 Seal of Unity` …).
- **Unrecognised lines:** shown with "did you mean…" suggestions. Click one and the deck remembers your choice.
- **Instant updates:** **+** / **−** on any card in the deck view changes your collection. **⋯ → I bought the missing cards** adds them all at once.
- **Saved decks:** decks are kept in the sidebar with their completion, and update automatically as your collection changes.

## Why it's fast

- Clicking a counter updates the screen right away (about 0.05 ms of work, visible on the next frame), and the save to SQLite happens in the background.
- The grid only creates elements for the cards on screen (about 20 tiles for 1,400 cards), so scrolling and filtering stay instant.
- Card images are about 25 KB thumbnails resized by Riot's image CDN, and the app's built-in browser caches them on disk after the first view. **Download all images** pre-fetches them all.

## Files

| File | Purpose |
|---|---|
| `app.py` | Desktop window and the Python side of the app (data loading and saving) |
| `ui/` | The interface (HTML / CSS / JavaScript). `ui/decks.js` holds the decklist parser and deck checker, and `ui/locations.js` holds the storage locations. |
| `deck_image.py` | Draws the "still need" PNG |
| `sync.py` | Downloads and merges card data |
| `images.py` | Image download and cache |
| `db.py` | SQLite schema |
| `bans.py` | Riot's ban list (edit when new bans are announced) |
| `build.py` | Builds the shareable standalone zip (`dist/`) |
| `%LOCALAPPDATA%\RiftboundCollection` | Your collection, decks, locations and image cache. Back it up, or use Export CSV. (The old `data/` folder is only used for the one-time move.) |

## Notes on card IDs

Each printing is keyed by its Riftbound ID (e.g. `ogn-042a-298`). The sources reuse some IDs, and sync handles that in three ways:

- Finish variants such as *Ultimate* get a suffix, e.g. `unl-238-219-ultimate`.
- Duplicate records are merged into one.
- Riot's `-star-` signature IDs are normalised to Riftcodex's `*` form.

If Riftcodex is unreachable, sync keeps your existing cards and only adds new ones from Riot.
