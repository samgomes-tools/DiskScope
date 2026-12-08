"""Ícones vetoriais desenhados com QPainter (traço fino, mesmo estilo em qualquer distro/tema)."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap, QColor

NORMAL = "#b8c6d3"
ACTIVE = "#ffffff"
DISABLED = "#45505c"

_cache: dict = {}


def _pen(p: QPainter, color: str, w: float = 1.7):
    pen = QPen(QColor(color), w)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)


def _drive(p, x=4, y=7, w=16, h=10):
    p.drawRoundedRect(QRectF(x, y, w, h), 2, 2)


def _arc_arrow(p, c, r, start, span, color, ccw=False):
    """Seta circular (atualizar/restaurar/desfazer) com a ponta na direção do movimento."""
    rect = QRectF(c[0] - r, c[1] - r, 2 * r, 2 * r)
    p.drawArc(rect, int(start * 16), int(span * 16))
    a = math.radians(start + span)
    ex, ey = c[0] + r * math.cos(a), c[1] - r * math.sin(a)
    tx, ty = (-math.sin(a), -math.cos(a)) if span > 0 else (math.sin(a), math.cos(a))
    for ang in (math.radians(150), math.radians(-150)):
        dx = tx * math.cos(ang) - ty * math.sin(ang)
        dy = tx * math.sin(ang) + ty * math.cos(ang)
        p.drawLine(QPointF(ex, ey), QPointF(ex + 4 * dx, ey + 4 * dy))


def _lock(p, open_=False):
    p.drawRoundedRect(QRectF(6, 11, 12, 9), 1.5, 1.5)
    path = QPainterPath()
    if open_:
        path.moveTo(9, 11)
        path.lineTo(9, 7.5)
        path.arcTo(QRectF(9, 3.5, 8, 8), 180, -180)
        path.lineTo(17, 8)
    else:
        path.moveTo(9, 11)
        path.lineTo(9, 7.5)
        path.arcTo(QRectF(9, 3.5, 6, 8), 180, -180)
        path.lineTo(15, 11)
    p.drawPath(path)
    p.drawPoint(QPointF(12, 15.5))


def _draw(p: QPainter, key: str, c: str):
    L = p.drawLine
    P = QPointF
    if key == "new":
        L(P(12, 5), P(12, 19)); L(P(5, 12), P(19, 12))
    elif key == "delete":
        L(P(6.5, 6.5), P(17.5, 17.5)); L(P(17.5, 6.5), P(6.5, 17.5))
    elif key == "resize":
        L(P(4, 6), P(4, 18)); L(P(20, 6), P(20, 18)); L(P(7, 12), P(17, 12))
        L(P(7, 12), P(10, 9)); L(P(7, 12), P(10, 15)); L(P(17, 12), P(14, 9)); L(P(17, 12), P(14, 15))
    elif key == "format":
        _drive(p, 3, 11, 18, 8)
        p.drawPoint(P(17, 15))
        L(P(8, 4), P(8, 8)); L(P(12, 3), P(12, 8)); L(P(16, 4), P(16, 8))
    elif key == "copy":
        p.drawRoundedRect(QRectF(8, 8, 11, 12), 1.5, 1.5)
        path = QPainterPath(P(5, 16)); path.lineTo(5, 5.5); path.quadTo(5, 4, 6.5, 4); path.lineTo(15, 4)
        p.drawPath(path)
    elif key == "paste":
        p.drawRoundedRect(QRectF(5, 5, 14, 16), 1.5, 1.5)
        p.drawRoundedRect(QRectF(9, 3, 6, 4), 1, 1)
        L(P(8.5, 12), P(15.5, 12)); L(P(8.5, 16), P(13.5, 16))
    elif key in ("mount", "eject", "poweroff"):
        path = QPainterPath(P(12, 5)); path.lineTo(19, 13); path.lineTo(5, 13); path.closeSubpath()
        p.drawPath(path); L(P(5, 18), P(19, 18))
    elif key == "check":
        p.drawEllipse(QRectF(4, 4, 16, 16)); L(P(8.5, 12.5), P(11, 15)); L(P(11, 15), P(16, 9.5))
    elif key in ("apply", "ok"):
        L(P(5, 12.5), P(10, 17.5)); L(P(10, 17.5), P(19.5, 7))
    elif key == "label":
        path = QPainterPath(P(4, 5)); path.lineTo(12, 5); path.lineTo(20, 13); path.lineTo(13, 20)
        path.lineTo(4, 12); path.closeSubpath(); p.drawPath(path)
        p.drawEllipse(QRectF(7.3, 8.3, 2.4, 2.4))
    elif key == "edit":
        path = QPainterPath(P(5, 19)); path.lineTo(6, 15); path.lineTo(15.5, 5.5); path.lineTo(18.5, 8.5)
        path.lineTo(9, 18); path.closeSubpath(); p.drawPath(path); L(P(13.5, 7.5), P(16.5, 10.5))
    elif key == "flags":
        L(P(6, 4), P(6, 20))
        path = QPainterPath(P(6, 5)); path.lineTo(18, 5); path.lineTo(15, 9); path.lineTo(18, 13)
        path.lineTo(6, 13); p.drawPath(path)
    elif key == "table":
        p.drawRoundedRect(QRectF(4, 5, 16, 14), 1.5, 1.5); L(P(4, 10), P(20, 10)); L(P(10, 10), P(10, 19))
    elif key == "iso":
        p.drawEllipse(QRectF(4, 4, 16, 16)); p.drawEllipse(QRectF(10, 10, 4, 4))
        p.drawArc(QRectF(6.5, 6.5, 11, 11), 100 * 16, 60 * 16)
    elif key in ("props", "info"):
        p.drawEllipse(QRectF(4, 4, 16, 16)); L(P(12, 11), P(12, 16)); p.drawPoint(P(12, 8))
    elif key == "clone":
        _drive(p, 2, 4, 12, 7); _drive(p, 10, 13, 12, 7)
        L(P(6, 13), P(6, 16.5)); L(P(6, 16.5), P(8.5, 16.5)); L(P(8.5, 16.5), P(7, 15)); L(P(8.5, 16.5), P(7, 18))
    elif key == "smart":
        path = QPainterPath(P(3, 13)); path.lineTo(7.5, 13); path.lineTo(10, 7); path.lineTo(14, 18)
        path.lineTo(16.5, 12); path.lineTo(21, 12); p.drawPath(path)
    elif key == "trim":
        p.drawEllipse(QRectF(4, 13, 5, 5)); p.drawEllipse(QRectF(4, 6, 5, 5))
        L(P(8.5, 9.5), P(20, 16)); L(P(8.5, 14.5), P(20, 8))
    elif key == "erase":
        path = QPainterPath(P(12, 3.5)); path.lineTo(19, 6.5); path.lineTo(19, 11)
        path.quadTo(19, 17.5, 12, 20.5); path.quadTo(5, 17.5, 5, 11); path.lineTo(5, 6.5); path.closeSubpath()
        p.drawPath(path); L(P(9.5, 9.5), P(14.5, 14.5)); L(P(14.5, 9.5), P(9.5, 14.5))
    elif key == "wipe":
        L(P(4, 7), P(20, 7)); L(P(10, 7), P(10, 4.5)); L(P(10, 4.5), P(14, 4.5)); L(P(14, 4.5), P(14, 7))
        path = QPainterPath(P(6, 7)); path.lineTo(7, 20); path.lineTo(17, 20); path.lineTo(18, 7); p.drawPath(path)
        L(P(10, 11), P(10, 16)); L(P(14, 11), P(14, 16))
    elif key in ("fstab", "power", "boot"):
        p.drawArc(QRectF(5, 5.5, 14, 14), 120 * 16, 300 * 16); L(P(12, 3.5), P(12, 11))
    elif key == "open":
        path = QPainterPath(P(3.5, 18)); path.lineTo(3.5, 6); path.lineTo(9, 6); path.lineTo(11, 8)
        path.lineTo(18, 8); path.lineTo(18, 10.5); p.drawPath(path)
        path = QPainterPath(P(3.5, 18)); path.lineTo(6.5, 10.5); path.lineTo(21, 10.5); path.lineTo(18, 18)
        path.closeSubpath(); p.drawPath(path)
    elif key == "hwscope":
        p.drawRoundedRect(QRectF(7, 7, 10, 10), 1.5, 1.5)
        for t in (10, 14):
            L(P(t, 4), P(t, 7)); L(P(t, 17), P(t, 20)); L(P(4, t), P(7, t)); L(P(17, t), P(20, t))
    elif key == "lock":
        _lock(p)
    elif key == "unlock":
        _lock(p, True)
    elif key in ("golvm", "layers"):
        path = QPainterPath(P(12, 4)); path.lineTo(20, 8.5); path.lineTo(12, 13); path.lineTo(4, 8.5)
        path.closeSubpath(); p.drawPath(path)
        path = QPainterPath(P(4, 12.5)); path.lineTo(12, 17); path.lineTo(20, 12.5); p.drawPath(path)
        path = QPainterPath(P(4, 16)); path.lineTo(12, 20.5); path.lineTo(20, 16); p.drawPath(path)
    elif key == "layers-add":
        _draw(p, "golvm", c)
    elif key == "refresh":
        _arc_arrow(p, (12, 12.5), 7, 100, -300, c)
    elif key == "restore":
        _arc_arrow(p, (12, 12.5), 7, 80, 300, c)
    elif key == "undo":
        path = QPainterPath(P(8, 9)); path.lineTo(15, 9); path.quadTo(20, 9, 20, 14); path.quadTo(20, 19, 15, 19)
        path.lineTo(10, 19); p.drawPath(path); L(P(8, 9), P(11, 6)); L(P(8, 9), P(11, 12))
    elif key == "camera":
        path = QPainterPath(P(4, 8)); path.lineTo(8, 8); path.lineTo(9.5, 5.5); path.lineTo(14.5, 5.5)
        path.lineTo(16, 8); path.lineTo(20, 8); path.lineTo(20, 18); path.lineTo(4, 18); path.closeSubpath()
        p.drawPath(path); p.drawEllipse(QRectF(9, 9.5, 6, 6))
    elif key == "star":
        path = QPainterPath()
        for i in range(10):
            r = 8 if i % 2 == 0 else 3.6
            a = math.radians(-90 + i * 36)
            pt = P(12 + r * math.cos(a), 12.5 + r * math.sin(a))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        path.closeSubpath(); p.drawPath(path)
    elif key == "play":
        path = QPainterPath(P(8, 5.5)); path.lineTo(18, 12); path.lineTo(8, 18.5); path.closeSubpath(); p.drawPath(path)
    elif key == "stop":
        p.drawRoundedRect(QRectF(6.5, 6.5, 11, 11), 1.5, 1.5)
    elif key == "plus-circle":
        p.drawEllipse(QRectF(4, 4, 16, 16)); L(P(12, 8), P(12, 16)); L(P(8, 12), P(16, 12))
    elif key == "minus-circle":
        p.drawEllipse(QRectF(4, 4, 16, 16)); L(P(8, 12), P(16, 12))
    elif key == "square-plus":
        p.drawRoundedRect(QRectF(4, 4, 16, 16), 2, 2); L(P(12, 8), P(12, 16)); L(P(8, 12), P(16, 12))
    elif key == "square-minus":
        p.drawRoundedRect(QRectF(4, 4, 16, 16), 2, 2); L(P(8, 12), P(16, 12))
    elif key == "disk":
        _drive(p, 3, 7, 18, 10); p.drawPoint(P(17, 12)); L(P(6, 12), P(12, 12))
    elif key == "raid":
        _drive(p, 3, 4, 18, 6); _drive(p, 3, 14, 18, 6); p.drawPoint(P(17, 7)); p.drawPoint(P(17, 17))
        L(P(7, 10), P(7, 14)); L(P(11, 10), P(11, 14))
    elif key == "warning":
        path = QPainterPath(P(12, 3.5)); path.lineTo(21, 19.5); path.lineTo(3, 19.5); path.closeSubpath()
        p.drawPath(path); L(P(12, 9.5), P(12, 14)); p.drawPoint(P(12, 16.8))
    elif key == "error":
        p.drawEllipse(QRectF(4, 4, 16, 16)); L(P(9, 9), P(15, 15)); L(P(15, 9), P(9, 15))
    elif key == "question":
        p.drawEllipse(QRectF(4, 4, 16, 16))
        path = QPainterPath(P(9.6, 10)); path.quadTo(9.6, 7.5, 12, 7.5); path.quadTo(14.5, 7.5, 14.5, 9.8)
        path.quadTo(14.5, 11.4, 12, 12.4); path.lineTo(12, 13.6); p.drawPath(path); p.drawPoint(P(12, 16.4))
    elif key == "terminal":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2, 2); L(P(7, 9.5), P(10, 12)); L(P(10, 12), P(7, 14.5))
        L(P(12, 15), P(16.5, 15))
    elif key == "more":
        for x in (6, 12, 18):
            p.drawEllipse(QRectF(x - 1, 11, 2, 2))
    elif key == "chevron-down":
        L(P(7, 10), P(12, 15)); L(P(12, 15), P(17, 10))
    elif key == "sidebar":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2.5, 2.5)
        L(P(9.5, 5), P(9.5, 19))
        L(P(5.8, 8.5), P(7.3, 8.5)); L(P(5.8, 11), P(7.3, 11)); L(P(5.8, 13.5), P(7.3, 13.5))
    else:
        p.drawEllipse(QRectF(6, 6, 12, 12))


KEYS = {"new", "delete", "resize", "format", "copy", "paste", "mount", "eject", "poweroff", "check", "apply",
        "label", "edit", "flags", "table", "iso", "props", "info", "clone", "smart", "trim", "erase", "wipe",
        "fstab", "power", "open", "hwscope", "lock", "unlock", "golvm", "layers", "refresh", "restore", "undo",
        "camera", "star", "play", "stop", "plus-circle", "minus-circle", "square-plus", "square-minus", "disk",
        "more", "chevron-down", "sidebar", "ok", "boot", "terminal", "warning", "error", "question", "raid"}

# símbolos de texto usados nos rótulos antigos → ícone desenhado
GLYPHS = {"＋": "new", "+": "new", "✕": "delete", "⇔": "resize", "⌫": "format", "⧉": "copy", "📋": "paste",
          "⏏": "mount", "✓": "check", "✔": "apply", "✎": "edit", "⚑": "flags", "▦": "table", "💿": "iso",
          "ⓘ": "props", "⊕": "plus-circle", "⊖": "minus-circle", "⊞": "square-plus", "⊟": "square-minus",
          "⏻": "power", "⟳": "refresh", "📸": "camera", "↺": "restore", "★": "star", "🔒": "lock",
          "🔓": "unlock", "⏵": "play", "⏹": "stop", "↶": "undo"}


def pixmap(key: str, color: str | None = None, size: int = 18, dpr: float = 2.0) -> QPixmap:
    color = color or NORMAL
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size * dpr / 24.0, size * dpr / 24.0)
    _pen(p, color, 1.8 if size <= 18 else 1.6)
    _draw(p, key, color)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(key: str, color: str | None = None, active: str | None = None, disabled: str | None = None,
         size: int = 18) -> QIcon:
    color, active, disabled = color or NORMAL, active or ACTIVE, disabled or DISABLED
    ck = (key, color, active, disabled, size)
    if ck in _cache:
        return _cache[ck]
    ic = QIcon()
    ic.addPixmap(pixmap(key, color, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(key, active, size), QIcon.Active, QIcon.Off)
    ic.addPixmap(pixmap(key, disabled, size), QIcon.Disabled, QIcon.Off)
    _cache[ck] = ic
    return ic


def split_glyph(text: str):
    """'⟳ Atualizar' → ('refresh', 'Atualizar'); sem símbolo conhecido → (None, text)."""
    t = (text or "").strip()
    if " " in t:
        g, rest = t.split(" ", 1)
        if g in GLYPHS:
            return GLYPHS[g], rest.strip()
    return None, text


def decorate(button, color: str | None = None, active: str | None = None, size: int = 18):
    """Troca o símbolo de texto do início do rótulo por um ícone desenhado."""
    from PySide6.QtCore import QSize
    key, label = split_glyph(button.text())
    if key:
        button.setIcon(icon(key, color, active))
        button.setIconSize(QSize(size, size))
        button.setText(label)
    return button
