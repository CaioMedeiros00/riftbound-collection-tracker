"""Create a "Riftbound Collection" shortcut (with icon) on the Windows desktop.

The shortcut points at this folder, so the app keeps working from wherever the folder lives.
If you ever move the project folder, run this again to refresh the shortcut:

    .venv\\Scripts\\python install_shortcut.py
"""
import os
import struct
import subprocess
import sys

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

BASE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(BASE, "ui", "icon.svg")
ICO = os.path.join(BASE, "ui", "icon.ico")
NAME = "Riftbound Collection"


def make_ico(svg_path, ico_path, sizes=(16, 24, 32, 48, 64, 128, 256)):
    """Render the SVG at several sizes and pack them into a .ico (PNG-compressed entries)."""
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    renderer = QSvgRenderer(svg_path)
    images = []
    for s in sizes:
        img = QImage(s, s, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        renderer.render(p)
        p.end()
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.WriteOnly)
        img.save(buf, "PNG")
        images.append((s, bytes(data)))
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for s, png in images:
        dim = 0 if s >= 256 else s  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset + len(blobs))
        blobs += png
    with open(ico_path, "wb") as f:
        f.write(header + entries + blobs)
    del app


def create_shortcut():
    pythonw = os.path.join(BASE, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pythonw):
        sys.exit("The app isn't set up yet - run start.bat once first.")
    ps = r"""
$desktop = [Environment]::GetFolderPath('Desktop')
$path = Join-Path $desktop ($env:RB_NAME + '.lnk')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$s.TargetPath = $env:RB_TARGET
$s.Arguments = '"' + $env:RB_SCRIPT + '"'
$s.WorkingDirectory = $env:RB_DIR
$s.IconLocation = $env:RB_ICON + ',0'
$s.Description = 'Track your Riftbound card collection and decks'
$s.Save()
Write-Output $path
"""
    env = dict(os.environ, RB_NAME=NAME, RB_TARGET=pythonw, RB_SCRIPT=os.path.join(BASE, "app.py"),
               RB_DIR=BASE, RB_ICON=ICO)
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                         env=env, capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"Couldn't create the shortcut:\n{out.stderr.strip()}")
    return out.stdout.strip()


if __name__ == "__main__":
    make_ico(SVG, ICO)
    print(f"Icon:     {ICO}")
    print(f"Shortcut: {create_shortcut()}")
