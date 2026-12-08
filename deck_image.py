"""Render a deck's "still need" list as a shareable PNG (runs off the UI thread)."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPainterPath, QPen

import images

CARD_W, CARD_H = 210, 293
GAP = 18
MARGIN = 36
HEADER_H = 112
LABEL_H = 50
BG = QColor("#0e1016")
PANEL = QColor("#151821")
TEXT = QColor("#e8eaf0")
MUTED = QColor("#8b91a3")
ACCENT = QColor("#d9ad4f")
NEED = QColor("#ef6b6b")


def _font(size, bold=False):
    f = QFont("Segoe UI")
    f.setPixelSize(size)
    f.setBold(bold)
    return f


def render(payload):
    """payload: {title, subtitle, cards: [{id, img, name, missing, need, have}]} -> QImage"""
    cards = payload["cards"]
    with ThreadPoolExecutor(max_workers=12) as pool:
        paths = list(pool.map(lambda c: images.fetch(c["id"], c.get("img"), "thumb"), cards))

    cols = max(1, min(6, len(cards)))
    rows = max(1, -(-len(cards) // cols))
    width = MARGIN * 2 + cols * CARD_W + (cols - 1) * GAP
    width = max(width, 640)
    height = HEADER_H + rows * (CARD_H + LABEL_H + GAP) - GAP + MARGIN + 30
    img = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    img.fill(BG)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)

    # Header
    p.setPen(ACCENT)
    p.setFont(_font(28, True))
    p.drawText(QRectF(MARGIN, 26, width - 2 * MARGIN, 38), Qt.AlignLeft | Qt.AlignVCenter, payload["title"])
    p.setPen(MUTED)
    p.setFont(_font(16))
    p.drawText(QRectF(MARGIN, 66, width - 2 * MARGIN, 26), Qt.AlignLeft | Qt.AlignVCenter, payload["subtitle"])

    x0 = (width - (cols * CARD_W + (cols - 1) * GAP)) / 2
    for i, (card, path) in enumerate(zip(cards, paths)):
        r, c = divmod(i, cols)
        x = x0 + c * (CARD_W + GAP)
        y = HEADER_H + r * (CARD_H + LABEL_H + GAP)
        art = QRectF(x, y, CARD_W, CARD_H)

        clip = QPainterPath()
        clip.addRoundedRect(art, 12, 12)
        p.fillPath(clip, PANEL)
        thumb = QImage(path) if path else QImage()
        if not thumb.isNull():
            scaled = thumb.scaled(int(CARD_W * 2), int(CARD_H * 2), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            sw, sh = scaled.width() / 2, scaled.height() / 2
            p.save()
            p.setClipPath(clip)
            p.drawImage(QRectF(x + (CARD_W - sw) / 2, y + (CARD_H - sh) / 2, sw, sh), scaled)
            p.restore()
        else:
            p.setPen(MUTED)
            p.setFont(_font(14))
            p.drawText(art.adjusted(12, 12, -12, -12), Qt.AlignCenter | Qt.TextWordWrap, card["name"])

        # "×N" badge
        badge = QRectF(x + CARD_W - 64, y + 8, 56, 34)
        p.setPen(Qt.NoPen)
        p.setBrush(NEED)
        p.drawRoundedRect(badge, 17, 17)
        p.setPen(QColor("#ffffff"))
        p.setFont(_font(19, True))
        p.drawText(badge, Qt.AlignCenter, f"×{card['missing']}")

        # Label
        p.setPen(TEXT)
        f = _font(14, True)
        p.setFont(f)
        name = QFontMetrics(f).elidedText(card["name"], Qt.ElideRight, CARD_W)
        p.drawText(QRectF(x, y + CARD_H + 6, CARD_W, 20), Qt.AlignLeft | Qt.AlignVCenter, name)
        p.setPen(MUTED)
        p.setFont(_font(12))
        p.drawText(QRectF(x, y + CARD_H + 26, CARD_W, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   f"need {card['missing']} more · have {card['have']} of {card['need']}")

    p.setPen(QPen(MUTED))
    p.setFont(_font(12))
    p.drawText(QRectF(MARGIN, height - 34, width - 2 * MARGIN, 20), Qt.AlignRight | Qt.AlignVCenter,
               f"Riftbound Collection · {date.today().isoformat()}")
    p.end()
    return img
