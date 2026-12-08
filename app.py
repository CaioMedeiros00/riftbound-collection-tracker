"""Riftbound Collection - desktop app.

A native window (Qt) hosting an HTML/JS interface (ui/). JavaScript talks to Python through
QWebChannel: the UI updates instantly and saves are sent in the background.

Run:  start.bat   (or  .venv\\Scripts\\python app.py)
"""
import contextlib
import csv
import io
import json
import os
import sys
import time

from PySide6.QtCore import QFile, QIODevice, QObject, Qt, QThread, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,
                                     QWebEngineSettings)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow

import bans
import db
import images

APP_TITLE = "Riftbound Collection"
UI_DIR = os.path.join(db.APP_DIR, "ui")
CSV_FIELDS = ["riftbound_id", "name", "set_id", "collector_number", "rarity", "quantity", "locations"]


# =============================================================================== data

class Store:
    def __init__(self):
        self.conn = db.connect()

    def load(self):
        sets = [dict(r) for r in self.conn.execute(
            "SELECT s.set_id AS id, s.name, COUNT(c.riftbound_id) AS total FROM sets s "
            "JOIN cards c USING (set_id) GROUP BY s.set_id "
            "ORDER BY s.published_on IS NULL, s.published_on, s.set_id")]
        order = {s["id"]: i for i, s in enumerate(sets)}
        thumbs = images.thumb_index()
        locs = {}
        for r in self.conn.execute("SELECT riftbound_id, location_id, quantity FROM card_locations"):
            locs.setdefault(r["riftbound_id"], {})[str(r["location_id"])] = r["quantity"]
        cards = []
        for r in self.conn.execute(
                """SELECT c.*, COALESCE(col.quantity, 0) AS q
                   FROM cards c LEFT JOIN collection col USING (riftbound_id)"""):
            thumb = thumbs.get(images._name(r["riftbound_id"]))
            cards.append({
                "id": r["riftbound_id"], "name": r["name"], "set": r["set_id"], "num": r["collector_number"],
                "type": r["type"], "supertype": r["supertype"], "rarity": r["rarity"],
                "domains": [d for d in (r["domains"] or "").split(",") if d],
                "tags": [t for t in (r["tags"] or "").split(",") if t],
                "energy": r["energy"], "might": r["might"], "power": r["power"],
                "text": r["text_rich"] or r["text_plain"], "plain": r["text_plain"], "flavour": r["flavour"],
                "artist": r["artist"], "img": r["image_url"],
                "thumb": QUrl.fromLocalFile(thumb).toString() if thumb else None,
                "alt": r["alternate_art"], "sig": r["signature"], "over": r["overnumbered"],
                "ban": bans.banned_from(r["name"]),
                "q": r["q"], "locs": locs.get(r["riftbound_id"], {}),
                "order": [order.get(r["set_id"], 99), r["collector_number"] or 0, r["riftbound_id"]],
            })
        cards.sort(key=lambda c: c["order"])
        last = self.conn.execute("SELECT value FROM meta WHERE key='last_sync'").fetchone()
        return {"sets": sets, "cards": cards, "locations": self.locations(),
                "lastSync": last[0] if last else None}

    # ---------------------------------------------------------------- counts
    def _write_total(self, rid, q):
        if q == 0:
            self.conn.execute("DELETE FROM collection WHERE riftbound_id=?", (rid,))
        else:
            self.conn.execute(
                """INSERT INTO collection (riftbound_id, quantity, updated_at)
                   SELECT riftbound_id, ?, datetime('now') FROM cards WHERE riftbound_id = ?
                   ON CONFLICT(riftbound_id) DO UPDATE SET quantity=excluded.quantity,
                       updated_at=excluded.updated_at""",
                (q, rid))

    def _trim_locations(self, rid, q):
        """If the total dropped below what's assigned to locations, take copies away from the
        newest locations first (the UI applies exactly the same rule)."""
        rows = self.conn.execute("SELECT location_id, quantity FROM card_locations WHERE riftbound_id=? "
                                 "ORDER BY location_id DESC", (rid,)).fetchall()
        excess = sum(r["quantity"] for r in rows) - q
        for r in rows:
            if excess <= 0:
                break
            take = min(excess, r["quantity"])
            excess -= take
            if take == r["quantity"]:
                self.conn.execute("DELETE FROM card_locations WHERE riftbound_id=? AND location_id=?",
                                  (rid, r["location_id"]))
            else:
                self.conn.execute("UPDATE card_locations SET quantity=quantity-? WHERE riftbound_id=? "
                                  "AND location_id=?", (take, rid, r["location_id"]))

    def set_count(self, rid, q):
        q = max(0, min(999, int(q)))
        self._write_total(rid, q)
        self._trim_locations(rid, q)
        self.conn.commit()

    def set_location_count(self, rid, loc_id, qty):
        """Copies of a card kept at one location. Raises the total if more are placed than owned."""
        qty = max(0, min(999, int(qty)))
        if qty == 0:
            self.conn.execute("DELETE FROM card_locations WHERE riftbound_id=? AND location_id=?", (rid, loc_id))
        else:
            self.conn.execute(
                """INSERT INTO card_locations (riftbound_id, location_id, quantity)
                   SELECT ?, id, ? FROM locations WHERE id = ?
                   ON CONFLICT(riftbound_id, location_id) DO UPDATE SET quantity=excluded.quantity""",
                (rid, qty, loc_id))
        placed = self.conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM card_locations WHERE riftbound_id=?",
                                   (rid,)).fetchone()[0]
        total = self.conn.execute("SELECT COALESCE(MAX(quantity), 0) FROM collection WHERE riftbound_id=?",
                                  (rid,)).fetchone()[0]
        if placed > total:
            self._write_total(rid, placed)
        self.conn.commit()

    # ---------------------------------------------------------------- locations
    @staticmethod
    def clean_name(name):
        # ";" and "=" are reserved for the CSV "locations" column.
        return " ".join(str(name or "").replace(";", " ").replace("=", " ").split())[:40]

    def locations(self):
        return [{"id": r["id"], "name": r["name"]} for r in
                self.conn.execute("SELECT id, name FROM locations ORDER BY id")]

    def add_location(self, name):
        name = self.clean_name(name)
        if not name:
            raise ValueError("Give the location a name.")
        existing = self.conn.execute("SELECT id FROM locations WHERE name=?", (name,)).fetchone()
        if existing:
            return existing[0]
        with self.conn:
            return self.conn.execute("INSERT INTO locations (name) VALUES (?)", (name,)).lastrowid

    def rename_location(self, loc_id, name):
        name = self.clean_name(name)
        if not name:
            raise ValueError("Give the location a name.")
        clash = self.conn.execute("SELECT id FROM locations WHERE name=? AND id<>?", (name, loc_id)).fetchone()
        if clash:
            raise ValueError(f"There's already a location called “{name}”.")
        with self.conn:
            self.conn.execute("UPDATE locations SET name=? WHERE id=?", (name, loc_id))
        return name

    def delete_location(self, loc_id):
        with self.conn:  # card_locations rows go with it (ON DELETE CASCADE); copies become unsorted
            self.conn.execute("DELETE FROM locations WHERE id=?", (loc_id,))

    # ---------------------------------------------------------------- CSV
    def export_csv(self, path):
        names = {r["id"]: r["name"] for r in self.locations()}
        where = {}
        for r in self.conn.execute("SELECT riftbound_id, location_id, quantity FROM card_locations "
                                   "ORDER BY location_id"):
            where.setdefault(r["riftbound_id"], []).append(f"{names[r['location_id']]}={r['quantity']}")
        rows = self.conn.execute(
            """SELECT c.riftbound_id, c.name, c.set_id, c.collector_number, c.rarity, col.quantity
               FROM collection col JOIN cards c USING (riftbound_id)
               ORDER BY c.set_id, c.collector_number""").fetchall()
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(CSV_FIELDS)
            for r in rows:
                w.writerow((*tuple(r), "; ".join(where.get(r["riftbound_id"], []))))
        return len(rows)

    def import_csv(self, path):
        with open(path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or "riftbound_id" not in reader.fieldnames:
                raise ValueError("The CSV needs a 'riftbound_id' column.")
            known = {r[0] for r in self.conn.execute("SELECT riftbound_id FROM cards")}
            imported = skipped = 0
            with self.conn:
                for row in reader:
                    rid = (row.get("riftbound_id") or "").strip()
                    try:
                        # Older exports had a separate foil column; count those copies too.
                        q = int(row.get("quantity") or 0) + int(row.get("foil_quantity") or 0)
                    except ValueError:
                        q = -1
                    if rid not in known or q < 0:
                        skipped += 1
                        continue
                    self._write_total(rid, q)
                    if "locations" in reader.fieldnames:
                        self.conn.execute("DELETE FROM card_locations WHERE riftbound_id=?", (rid,))
                        for part in (row.get("locations") or "").split(";"):
                            name, _, n = part.rpartition("=")
                            if name.strip() and n.strip().isdigit() and int(n) > 0:
                                loc = self.conn.execute("SELECT id FROM locations WHERE name=?",
                                                        (self.clean_name(name),)).fetchone()
                                loc_id = loc[0] if loc else self.conn.execute(
                                    "INSERT INTO locations (name) VALUES (?)", (self.clean_name(name),)).lastrowid
                                self.conn.execute(
                                    "INSERT OR REPLACE INTO card_locations (riftbound_id, location_id, quantity) "
                                    "VALUES (?, ?, ?)", (rid, loc_id, int(n)))
                    self._trim_locations(rid, q)
                    imported += 1
                self.conn.execute("DELETE FROM collection WHERE quantity=0")
        return imported, skipped


# =============================================================================== JS bridge

class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn())
        except Exception as e:  # surfaced to the UI as a toast
            self.failed.emit(str(e))


class ThumbPrefetcher(QThread):
    """Saves every card thumbnail to disk in the background, emitting finished ones in batches."""
    batch = Signal(str, int, int)  # JSON [[riftbound_id, file_url], ...], done, total

    def __init__(self, pairs):
        super().__init__()
        self.pairs = pairs

    def run(self):
        buf, state = [], {"done": 0, "total": 0, "last": 0.0}

        def flush():
            items = buf[:]
            buf.clear()
            self.batch.emit(json.dumps(items), state["done"], state["total"])

        def on_item(rid, path):
            buf.append([rid, QUrl.fromLocalFile(path).toString()])

        def progress(done, total):
            state.update(done=done, total=total)
            now = time.monotonic()
            if now - state["last"] > 0.4:
                state["last"] = now
                flush()

        images.prefetch_thumbs(self.pairs, workers=16, progress=progress, on_item=on_item)
        flush()


class Bridge(QObject):
    """Methods callable from JavaScript as `bridge.<name>(...)`."""
    status = Signal(str, str)   # message, kind ("info" | "busy" | "ok" | "error")
    reloaded = Signal()         # card data changed on disk - JS should call getData() again
    thumbsReady = Signal(str, int, int)  # newly saved thumbnails: JSON pairs, done, total

    def __init__(self, window):
        super().__init__()
        self.prefetcher = None
        self.window = window
        self.store = Store()
        self.worker = None

    @Slot(result=str)
    def getData(self):
        return json.dumps(self.store.load(), separators=(",", ":"))

    @Slot(str, int)
    def setCount(self, rid, q):
        try:
            self.store.set_count(rid, q)
        except Exception as e:
            self.status.emit(f"Couldn't save: {e}", "error")

    @Slot(str, int, int)
    def setLocationCount(self, rid, loc_id, qty):
        try:
            self.store.set_location_count(rid, loc_id, qty)
        except Exception as e:
            self.status.emit(f"Couldn't save: {e}", "error")

    @Slot(str, result=int)
    def addLocation(self, name):
        try:
            return self.store.add_location(name)
        except ValueError as e:
            self.status.emit(str(e), "error")
            return -1

    @Slot(int, str, result=str)
    def renameLocation(self, loc_id, name):
        try:
            return self.store.rename_location(loc_id, name)
        except ValueError as e:
            self.status.emit(str(e), "error")
            return ""

    @Slot(int)
    def deleteLocation(self, loc_id):
        self.store.delete_location(loc_id)

    def _run(self, busy_msg, fn, on_done):
        if self.worker and self.worker.isRunning():
            self.status.emit("Please wait - another task is still running.", "info")
            return
        self.status.emit(busy_msg, "busy")
        self.worker = Worker(fn)
        self.worker.done.connect(on_done)
        self.worker.failed.connect(lambda err: self.status.emit(err, "error"))
        self.worker.start()

    @Slot()
    def sync(self):
        import sync

        def job():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                sync.sync()
            lines = [ln for ln in buf.getvalue().replace("\r", "\n").splitlines() if "saved to" in ln]
            return lines[-1].split(" saved")[0].strip() if lines else ""

        def done(summary):
            self.store = Store()  # fresh connection sees the new data
            self.reloaded.emit()
            self.status.emit(f"Card data updated - {summary}." if summary else "Card data updated.", "ok")
        self._run("Syncing card data…", job, done)

    @Slot()
    def openDataFolder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(db.DATA_DIR))

    @Slot()
    def createShortcut(self):
        """Put a "Riftbound Collection" shortcut on this user's desktop."""
        import subprocess
        if db.FROZEN:
            target, args, workdir = sys.executable, "", os.path.dirname(sys.executable)
            icon = sys.executable
        else:
            target = os.path.join(db.BASE_DIR, ".venv", "Scripts", "pythonw.exe")
            args, workdir = f'"{os.path.join(db.BASE_DIR, "app.py")}"', db.BASE_DIR
            icon = os.path.join(UI_DIR, "icon.ico")
        ps = (r"$p = Join-Path ([Environment]::GetFolderPath('Desktop')) ($env:RB_NAME + '.lnk');"
              r"$s = (New-Object -ComObject WScript.Shell).CreateShortcut($p);"
              r"$s.TargetPath = $env:RB_TARGET; $s.Arguments = $env:RB_ARGS; $s.WorkingDirectory = $env:RB_DIR;"
              r"$s.IconLocation = $env:RB_ICON + ',0'; $s.Save()")
        env = dict(os.environ, RB_NAME=APP_TITLE, RB_TARGET=target, RB_ARGS=args, RB_DIR=workdir, RB_ICON=icon)
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], env=env,
                           capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode == 0:
            self.status.emit("Shortcut added to your desktop.", "ok")
        else:
            self.status.emit("Couldn't create the shortcut.", "error")

    @Slot(str)
    def prefetchThumbs(self, ids_json):
        """Save all missing thumbnails locally; `ids_json` lists cards in the order to fetch them
        (the UI sends what's on screen first)."""
        if self.prefetcher and self.prefetcher.isRunning():
            return
        urls = dict(self.store.conn.execute("SELECT riftbound_id, image_url FROM cards").fetchall())
        first = [i for i in json.loads(ids_json or "[]") if i in urls]
        seen = set(first)
        order = first + [i for i in urls if i not in seen]
        self.prefetcher = ThumbPrefetcher([(i, urls[i]) for i in order])
        self.prefetcher.batch.connect(self.thumbsReady.emit)
        self.prefetcher.start()

    @Slot()
    def downloadImages(self):
        if self.prefetcher and self.prefetcher.isRunning():
            self.status.emit("Card images are already downloading in the background.", "info")
            return
        missing = sum(1 for (rid,) in self.store.conn.execute("SELECT riftbound_id FROM cards")
                      if not os.path.exists(images.path(rid, "thumb")))
        if not missing:
            self.status.emit("All card images are already saved for offline use.", "ok")
            return
        self.prefetchThumbs("[]")
        self.status.emit(f"Downloading {missing} card images in the background…", "info")

    @Slot()
    def exportCsv(self):
        path, _ = QFileDialog.getSaveFileName(self.window, "Export collection", "riftbound_collection.csv",
                                              "CSV (*.csv)")
        if path:
            try:
                n = self.store.export_csv(path)
                self.status.emit(f"Exported {n} cards to {os.path.basename(path)}.", "ok")
            except OSError as e:
                self.status.emit(f"Export failed: {e}", "error")

    @Slot()
    def importCsv(self):
        path, _ = QFileDialog.getOpenFileName(self.window, "Import collection", "", "CSV (*.csv)")
        if not path:
            return
        try:
            imported, skipped = self.store.import_csv(path)
        except (ValueError, OSError, csv.Error) as e:
            self.status.emit(f"Import failed: {e}", "error")
            return
        self.reloaded.emit()
        self.status.emit(f"Imported {imported} cards" + (f", skipped {skipped}" if skipped else "") + ".", "ok")

    # ---------------------------------------------------------------- decks
    @Slot(result=str)
    def getDecks(self):
        rows = self.store.conn.execute(
            "SELECT id, name, list, fixes, updated_at FROM decks ORDER BY updated_at DESC, id DESC")
        return json.dumps([{"id": r["id"], "name": r["name"], "list": r["list"],
                            "fixes": json.loads(r["fixes"] or "{}"), "updated": r["updated_at"]} for r in rows])

    @Slot(str, result=int)
    def saveDeck(self, payload):
        d = json.loads(payload)
        name = (d.get("name") or "").strip() or "Untitled deck"
        fixes = json.dumps(d.get("fixes") or {})
        conn = self.store.conn
        with conn:
            if d.get("id"):
                conn.execute("UPDATE decks SET name=?, list=?, fixes=?, updated_at=datetime('now') WHERE id=?",
                             (name, d["list"], fixes, int(d["id"])))
                return int(d["id"])
            return conn.execute("INSERT INTO decks (name, list, fixes) VALUES (?, ?, ?)",
                                (name, d["list"], fixes)).lastrowid

    @Slot(int)
    def deleteDeck(self, deck_id):
        with self.store.conn:
            self.store.conn.execute("DELETE FROM decks WHERE id=?", (deck_id,))

    @Slot(result=str)
    def clipboardText(self):
        return QApplication.clipboard().text()

    @Slot(str)
    def copyText(self, text):
        QApplication.clipboard().setText(text)
        self.status.emit("Copied the list to the clipboard.", "ok")

    @Slot(str, str)
    def deckImage(self, payload, action):
        """Render the "still need" image; action is "save" or "copy"."""
        import deck_image
        data = json.loads(payload)

        def done(img):
            if action == "copy":
                QApplication.clipboard().setImage(img)
                self.status.emit("Image copied - paste it anywhere (Discord, WhatsApp, a store chat…).", "ok")
                return
            safe = "".join(ch for ch in data.get("title", "deck") if ch.isalnum() or ch in " -_").strip() or "deck"
            path, _ = QFileDialog.getSaveFileName(self.window, "Save image", f"{safe} - still need.png", "PNG (*.png)")
            if path:
                if img.save(path, "PNG"):
                    self.status.emit(f"Saved {os.path.basename(path)}.", "ok")
                else:
                    self.status.emit("Couldn't save the image.", "error")
            else:
                self.status.emit("Image not saved.", "info")
        self._run("Building image…", lambda: deck_image.render(data), done)


# =============================================================================== window

class Page(QWebEnginePage):
    def javaScriptConsoleMessage(self, level, message, line, source):
        print(f"[js] {message} ({os.path.basename(source)}:{line})", file=sys.stderr)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1500, 950)
        db.connect().close()  # first-run setup (per-user data folder) before anything uses it

        # Persistent profile: Chromium's disk cache keeps every card image after the first view.
        self.profile = QWebEngineProfile("riftbound", self)
        # Stored next to the database, so a test copy (RIFTBOUND_DB) never touches your real UI settings.
        data_dir = os.path.dirname(os.path.abspath(db.DB_PATH))
        self.profile.setPersistentStoragePath(os.path.join(data_dir, "webdata"))
        self.profile.setCachePath(os.path.join(data_dir, "webcache"))
        self.profile.setHttpCacheType(QWebEngineProfile.DiskHttpCache)
        self.profile.setHttpCacheMaximumSize(1024 * 1024 * 1024)

        self.page = Page(self.profile, self)
        self.page.setBackgroundColor(QColor("#0e1016"))
        s = self.page.settings()
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessFileUrls, True)

        self.bridge = Bridge(self)
        self.channel = QWebChannel(self.page)
        self.channel.registerObject("bridge", self.bridge)
        self.page.setWebChannel(self.channel)
        self._inject_webchannel_js()

        self.view = QWebEngineView(self)
        self.view.setPage(self.page)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.setCentralWidget(self.view)
        self.page.load(QUrl.fromLocalFile(os.path.join(UI_DIR, "index.html")))

    def _inject_webchannel_js(self):
        f = QFile(":/qtwebchannel/qwebchannel.js")
        f.open(QIODevice.ReadOnly)
        script = QWebEngineScript()
        script.setSourceCode(bytes(f.readAll()).decode("utf-8"))
        script.setName("qwebchannel")
        script.setWorldId(QWebEngineScript.MainWorld)
        script.setInjectionPoint(QWebEngineScript.DocumentCreation)
        script.setRunsOnSubFrames(False)
        self.page.scripts().insert(script)
        f.close()


def main():
    if sys.platform == "win32":
        # Own taskbar identity, so Windows shows our icon instead of Python's.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RiftboundCollection.App")
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_TITLE)
    for name in ("icon.ico", "icon.svg"):
        icon = os.path.join(UI_DIR, name)
        if os.path.exists(icon):
            app.setWindowIcon(QIcon(icon))
            break
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
