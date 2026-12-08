"""Constantes e widgets compartilhados entre a janela e as páginas."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPainter, QColor, QLinearGradient
from PySide6.QtWidgets import (QWidget, QLabel)

from .widgets import paint_logo


VERSION = "1.8.0"
# Repositório do GitHub de onde vêm as atualizações (Releases com o arquivo *-x86_64.AppImage).
UPDATE_REPO = os.environ.get("DISKSCOPE_UPDATE_REPO") or "samgomes-tools/DiskScope"
LOG_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "diskscope")
LOG_FILE = os.path.join(LOG_DIR, "diskscope.log")
try:
    os.makedirs(LOG_DIR, exist_ok=True)
    if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 2 * 1024 * 1024:
        os.replace(LOG_FILE, LOG_FILE + ".1")
except OSError:
    pass

IMMEDIATE = {"label", "flags", "ptype", "pname", "uuid", "check", "mount", "unmount", "table", "wipe", "swapon",
             "swapoff", "active", "unlock", "lock", "mountin", "unmountin", "pv", "clone", "iso", "fstab", "trim", "erase"}


class FuncThread(QThread):
    result = Signal(object)

    def __init__(self, fn, *a):
        super().__init__()
        self.fn, self.a = fn, a

    def run(self):
        try:
            self.result.emit(self.fn(*self.a))
        except Exception as e:
            self.result.emit(e)


class ColorDot(QWidget):
    def __init__(self, color="#66c0f4"):
        super().__init__()
        self.color = color
        self.setFixedSize(54, 54)

    def set_color(self, c, icon=None):
        self.color = c
        self.icon = icon
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 0, 54)
        c = QColor(self.color)
        g.setColorAt(0, c.lighter(130))
        g.setColorAt(1, c.darker(160))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(2, 2, 50, 50, 8, 8)
        if getattr(self, "icon", None):
            from scopekit import icons
            p.drawPixmap(12, 12, icons.pixmap(self.icon, "#ffffff", 30))
            return
        p.setBrush(QColor(255, 255, 255, 200))
        p.drawRoundedRect(12, 16, 30, 6, 2, 2)
        p.drawRoundedRect(12, 26, 22, 6, 2, 2)
        p.drawRoundedRect(12, 36, 26, 6, 2, 2)


class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(34, 34)

    def paintEvent(self, ev):
        paint_logo(QPainter(self), 34)


def caption(text):
    """Faixa de título de seção (como os cabeçalhos de seção do Plasma 6)."""
    lb = QLabel(text)
    lb.setObjectName("SectionBar")
    lb.setMinimumHeight(30)
    return lb
