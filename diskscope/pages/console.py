"""Página CONSOLE: histórico das operações."""
from __future__ import annotations


from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit)

from .. import dialogs as D
from ..app_common import LOG_FILE


class ConsolePage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _build_console_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(12, 12, 12, 12)
        h = QHBoxLayout()
        t = QLabel("Registro de atividades")
        t.setProperty("h2", True)
        h.addWidget(t)
        h.addStretch(1)
        h.addWidget(D.btn("LIMPAR", "cancel", lambda: self.console.clear()))
        h.addWidget(D.btn("COPIAR", "cancel", lambda: QGuiApplication.clipboard().setText(self.console.toPlainText())))
        v.addLayout(h)
        self.console = QPlainTextEdit()
        self.console.setObjectName("Console")
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(20000)
        v.addWidget(self.console, 1)
        info = QLabel(f"O histórico completo também fica salvo em {LOG_FILE}")
        info.setProperty("muted", True)
        v.addWidget(info)
        return w
