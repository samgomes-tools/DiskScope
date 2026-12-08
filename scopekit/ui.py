"""scopekit.ui — componentes de interface comuns aos apps Scope."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QSize, QRect, QRectF, QPoint, QEvent
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication, QPainter, QColor, QPainterPath, QPen, QCursor
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QWidget, QFrame,
                               QLineEdit, QCheckBox, QGridLayout, QPlainTextEdit, QTreeWidget, QTreeWidgetItem,
                               QHeaderView, QScrollArea, QSizePolicy, QLayout)

APP_NAME = "Scope"     # cada app define: scopekit.ui.APP_NAME = "DiskScope"


def screen_area(widget=None):
    """Área livre da tela (sem painéis) onde o widget está, ou da tela principal."""
    scr = None
    if widget is not None and widget.screen() is not None:
        scr = widget.screen()
    scr = scr or QGuiApplication.primaryScreen()
    return scr.availableGeometry() if scr else None


def fit_to_screen(widget, width: int, height: int, margin: float = 0.94):
    """Redimensiona sem passar do tamanho da tela; em telas pequenas, maximiza."""
    geo = screen_area(widget)
    if geo is None:
        widget.resize(width, height)
        return
    w = min(width, int(geo.width() * margin))
    h = min(height, int(geo.height() * margin))
    widget.resize(w, h)
    widget.move(geo.x() + (geo.width() - w) // 2, geo.y() + (geo.height() - h) // 2)
    if width > geo.width() or height > geo.height():
        widget.setWindowState(widget.windowState() | Qt.WindowMaximized)


class FlowLayout(QLayout):
    """Layout que quebra os itens em várias linhas quando falta largura (legendas, etiquetas)."""

    def __init__(self, parent=None, spacing=8):
        super().__init__(parent)
        self._items = []
        self.setSpacing(spacing)

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, w):  # noqa: N802
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        s = QSize()
        for it in self._items:
            s = s.expandedTo(it.minimumSize())
        m = self.contentsMargins()
        return s + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, rect, test):
        m = self.contentsMargins()
        x, y = rect.x() + m.left(), rect.y() + m.top()
        line = 0
        right = rect.right() - m.right()
        for it in self._items:
            sz = it.sizeHint()
            if x + sz.width() > right and line > 0:
                x = rect.x() + m.left()
                y += line + self.spacing() // 2
                line = 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), sz))
            x += sz.width() + self.spacing()
            line = max(line, sz.height())
        return y + line - rect.y() + m.bottom()


class ElideButton(QPushButton):
    """Botão que abrevia o texto com “…” quando falta espaço (o texto completo vai para a dica)."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self._full = text
        self._tip = ""

    def setText(self, text):  # noqa: N802 (API Qt)
        self._full = text
        self._apply()

    def fullText(self):  # noqa: N802
        return self._full

    def setToolTip(self, tip):  # noqa: N802
        self._tip = tip
        super().setToolTip(tip)

    def minimumSizeHint(self):  # noqa: N802
        h = super().minimumSizeHint().height()
        return QSize(48, h)

    def sizeHint(self):  # noqa: N802
        hint = super().sizeHint()
        fm = self.fontMetrics()
        extra = self.iconSize().width() + 8 if not self.icon().isNull() else 0
        return QSize(max(hint.width(), fm.horizontalAdvance(self._full) + 36 + extra), hint.height())

    def resizeEvent(self, ev):  # noqa: N802
        super().resizeEvent(ev)
        self._apply()

    def _apply(self):
        self.ensurePolished()          # fonte final do estilo (negrito etc.) antes de medir
        avail = max(12, self.width() - 34 - (self.iconSize().width() + 8 if not self.icon().isNull() else 0))
        txt = QFontMetrics(self.font()).elidedText(self._full, Qt.ElideRight, avail)
        QPushButton.setText(self, txt)
        QPushButton.setToolTip(self, self._tip or (self._full if txt != self._full else ""))


from . import theme as T


# ================================================================= básicos
class Tree(QTreeWidget):
    """Árvore com a seleção do Plasma 6: uma faixa arredondada, recuada das bordas, que cobre a
    linha inteira (em vez de um retângulo por coluna); o realce de passagem do mouse é igual, mais suave."""

    def __init__(self, *a):
        super().__init__(*a)
        self.setMouseTracking(True)

    def drawRow(self, p, opt, idx):  # noqa: N802
        sm = self.selectionModel()
        sel = sm is not None and sm.isSelected(idx)
        hov = False
        if not sel and self.viewport().underMouse():
            h = self.indexAt(self.viewport().mapFromGlobal(QCursor.pos()))
            hov = h.isValid() and h.row() == idx.row() and h.parent() == idx.parent()
        if sel or hov:
            r = QRectF(3, opt.rect.top() + 1, self.viewport().width() - 6, opt.rect.height() - 2)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            if sel:
                p.fillPath(path, QColor(T.mix(T.VIEW, T.ACCENT, 0.30 if T.IS_DARK else 0.22)))
                p.setPen(QPen(QColor(T.mix(T.VIEW, T.ACCENT, 0.75)), 1))
                p.drawPath(path)
            else:
                p.fillPath(path, QColor(T.mix(T.VIEW, T.ACCENT, 0.12 if T.IS_DARK else 0.09)))
            p.restore()
        super().drawRow(p, opt, idx)

    def mouseMoveEvent(self, ev):  # noqa: N802
        super().mouseMoveEvent(ev)
        self.viewport().update()

    def leaveEvent(self, ev):  # noqa: N802
        super().leaveEvent(ev)
        self.viewport().update()


def btn(text, kind=None, slot=None, elide=False):
    b = ElideButton(text) if elide else QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    return b


def label(text, **props):
    lb = QLabel(text)
    for k, v in props.items():
        lb.setProperty(k, v)
    lb.setWordWrap(True)
    return lb


class _FitScroll(QScrollArea):
    """Área de rolagem cujo tamanho preferido é o do conteúdo, limitado à tela."""

    def __init__(self, dlg):
        super().__init__(dlg)
        self._dlg = dlg
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def sizeHint(self):  # noqa: N802
        w = self.widget()
        if w is None:
            return super().sizeHint()
        hint = w.sizeHint()
        geo = screen_area(self._dlg)
        cap = int(geo.height() * 0.94) - 190 if geo is not None else hint.height()
        return QSize(hint.width(), max(120, min(hint.height() + 2, cap)))

    def minimumSizeHint(self):  # noqa: N802
        w = self.widget()
        return QSize(w.minimumSizeHint().width() if w else 100, 80)


class ScopeDialog(QDialog):
    def __init__(self, parent, title: str, subtitle: str = "", width: int = 520):
        super().__init__(parent)
        self.setWindowTitle(f"{title} — {APP_NAME}")
        self.setMinimumWidth(width)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QFrame()
        head.setObjectName("DlgHead")
        hl = QVBoxLayout(head)
        hl.setContentsMargins(20, 16, 20, 6)
        t = QLabel(title)
        t.setProperty("dlgtitle", True)      # tamanho pelo QSS (o QSS global sobrepõe setFont)
        hl.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setProperty("muted", True)
            s.setWordWrap(True)
            hl.addWidget(s)
        outer.addWidget(head)
        # Corpo com rolagem: em telas pequenas o conteúdo rola e o rodapé (botões) continua visível.
        self._scroll = _FitScroll(self)
        inner = QWidget()
        inner.setObjectName("DlgBody")
        self.body = QVBoxLayout(inner)
        self.body.setContentsMargins(20, 10, 20, 10)
        self.body.setSpacing(10)
        self._scroll.setWidget(inner)
        outer.addWidget(self._scroll, 1)
        self.buttons = QHBoxLayout()
        self.buttons.setContentsMargins(20, 10, 20, 14)
        self.buttons.setSpacing(6)
        self._reordered = False
        self.buttons.addStretch(1)
        outer.addLayout(self.buttons)

    def showEvent(self, ev):  # noqa: N802
        super().showEvent(ev)
        if not self._reordered:
            # ordem do KDE: o botão de cancelar fica por último (à direita)
            self._reordered = True
            for b in [self.buttons.itemAt(i).widget() for i in range(self.buttons.count())]:
                if b is not None and b.property("reject"):
                    self.buttons.removeWidget(b)
                    self.buttons.addWidget(b, 0, Qt.AlignVCenter)
            try:
                T.fix_captions(self)
            except Exception:
                pass
        geo = screen_area(self)
        if geo is not None:
            self.setMaximumSize(int(geo.width() * 0.96), int(geo.height() * 0.94))
            if self.height() > geo.height() * 0.94 or self.width() > geo.width() * 0.96:
                self.resize(min(self.width(), int(geo.width() * 0.96)), min(self.height(), int(geo.height() * 0.94)))
            fr = self.frameGeometry()
            if not geo.contains(fr):
                self.move(geo.x() + max(0, (geo.width() - fr.width()) // 2),
                          geo.y() + max(0, (geo.height() - fr.height()) // 2))

    def add_button(self, text, kind="cancel", slot=None) -> QPushButton:
        """Botão do rodapé: todos com a mesma altura e largura mínima, alinhados à direita."""
        b = btn(text, kind, slot)
        b.setMinimumWidth(96)
        b.setAutoDefault(False)
        if T.label_case(text) in ("Cancelar", "Não", "Descartar"):
            b.setProperty("reject", True)
        self.buttons.addWidget(b, 0, Qt.AlignVCenter)
        return b

    def add_buttons(self, ok_text="OK", ok_kind="green", cancel=True):
        if cancel:
            self.cancel = self.add_button("CANCELAR", "cancel", self.reject)
        self.ok = self.add_button(ok_text, ok_kind, self.accept)
        self.ok.setDefault(True)
        self.ok.setAutoDefault(True)
        return self.ok


class PasswordBox(QWidget):
    """Senha + confirmação (opcional) com botão mostrar."""
    changed = Signal()

    def __init__(self, confirm=True):
        super().__init__()
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        self.p1 = QLineEdit()
        self.p1.setEchoMode(QLineEdit.Password)
        self.p1.setPlaceholderText("senha")
        g.addWidget(QLabel("Senha:"), 0, 0)
        g.addWidget(self.p1, 0, 1)
        self.show_b = QCheckBox("mostrar")
        self.show_b.toggled.connect(self._show)
        g.addWidget(self.show_b, 0, 2)
        self.p2 = None
        if confirm:
            self.p2 = QLineEdit()
            self.p2.setEchoMode(QLineEdit.Password)
            self.p2.setPlaceholderText("repita a senha")
            g.addWidget(QLabel("Confirmar:"), 1, 0)
            g.addWidget(self.p2, 1, 1)
            self.p2.textChanged.connect(self.changed)
        self.msg = label("", danger=True)
        g.addWidget(self.msg, 2, 0, 1, 3)
        self.p1.textChanged.connect(self.changed)
        self.changed.connect(self._check)

    def _show(self, on):
        for e in (self.p1, self.p2):
            if e:
                e.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password)

    def _check(self):
        self.msg.setText(self.problem() or "")

    def problem(self) -> str:
        t = self.p1.text()
        if not t:
            return "Digite uma senha."
        if self.p2 is not None:
            if len(t) < 8:
                return "Use pelo menos 8 caracteres."
            if t != self.p2.text():
                return "As senhas não conferem."
        return ""

    def text(self) -> str:
        return self.p1.text()


class PropsDialog(ScopeDialog):
    def __init__(self, parent, title, subtitle, rows: list):
        super().__init__(parent, title, subtitle, 640)
        tree = Tree()
        tree.setHeaderLabels(["PROPRIEDADE", "VALOR"])
        tree.setRootIsDecorated(False)
        tree.setAlternatingRowColors(True)
        for k, v in rows:
            tree.addTopLevelItem(QTreeWidgetItem([k, "" if v is None else str(v)]))
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        tree.setMinimumHeight(440)
        self.body.addWidget(tree)
        text = "\n".join(f"{k}: {v}" for k, v in rows)
        self.add_button("COPIAR TUDO", "cancel", lambda: QGuiApplication.clipboard().setText(text))
        self.add_buttons("FECHAR", "blue", cancel=False)


class MessageDialog(ScopeDialog):
    """Substitui QMessageBox mantendo o tema. choices: [(texto, kind, valor)]."""


    def __init__(self, parent, title, text, level="info", choices=None, detail=""):
        super().__init__(parent, title, "", 480)
        self.value = None
        row = QHBoxLayout()
        row.setSpacing(14)
        from . import icons as _ic
        key, col = {"info": ("info", T.ACCENT), "warn": ("warning", T.NEUTRAL), "error": ("error", T.NEGATIVE),
                    "ok": ("check", T.POSITIVE), "question": ("question", T.ACCENT)}.get(level, ("info", T.ACCENT))
        ic = QLabel()
        ic.setFixedSize(40, 40)
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(_ic.pixmap(key, col, 36))
        row.addWidget(ic, 0, Qt.AlignTop)
        msg = label(text)
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(msg, 1)
        self.body.addLayout(row)
        if detail:
            box = QPlainTextEdit(detail)
            box.setObjectName("Console")
            box.setReadOnly(True)
            box.setMaximumHeight(160)
            self.body.addWidget(box)
        for text_, kind, val in (choices or [("OK", "blue", True)]):
            b = self.add_button(text_, kind)
            b.clicked.connect(lambda _=False, v=val: self._pick(v))
        self.buttons.itemAt(self.buttons.count() - 1).widget().setDefault(True)

    def _pick(self, v):
        self.value = v
        self.accept()


def message(parent, title, text, level="info", detail=""):
    MessageDialog(parent, title, text, level, detail=detail).exec()


def ask(parent, title, text, choices, level="question", detail=""):
    """Retorna o valor da escolha, ou None se a janela for fechada."""
    d = MessageDialog(parent, title, text, level, choices, detail)
    d.exec()
    return d.value


class EmptyState(QWidget):
    """Mensagem centralizada (ícone + título + dica) sobre uma lista vazia."""

    def __init__(self, view, title: str, hint: str = "", icon: str = "", action=None):
        super().__init__(view.viewport())
        from PySide6.QtWidgets import QVBoxLayout as _V
        self.view = view
        self.setAttribute(Qt.WA_TransparentForMouseEvents, action is None)
        v = _V(self)
        v.setAlignment(Qt.AlignCenter)
        v.setSpacing(8)
        self.ic = QLabel()
        self.ic.setAlignment(Qt.AlignCenter)
        self.title = QLabel(title)
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet(f"font-size:{T.FONT_PT + 3}pt")
        self.hint = QLabel(hint)
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color:{T.MUTED}")
        v.addWidget(self.ic)
        v.addWidget(self.title)
        v.addWidget(self.hint)
        self.btn = None
        if action:
            self.btn = btn(action[0], action[1], action[2])
            self.btn.setMinimumWidth(170)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.btn)
            row.addStretch(1)
            v.addSpacing(6)
            v.addLayout(row)
        self.set_icon(icon)
        m = view.model()
        for sig in (m.rowsInserted, m.rowsRemoved, m.modelReset, m.layoutChanged):
            sig.connect(self.refresh)
        view.viewport().installEventFilter(self)
        self.forced = None
        self.refresh()

    def set_icon(self, icon):
        from . import icons
        if icon:
            self.ic.setPixmap(icons.pixmap(icon, T.mix(T.WINDOW, T.TEXT, 0.35), 56))
        self.ic.setVisible(bool(icon))

    def set_text(self, title=None, hint=None, icon=None):
        if title is not None:
            self.title.setText(title)
        if hint is not None:
            self.hint.setText(hint)
        if icon is not None:
            self.set_icon(icon)

    def force(self, show):
        """None = automático (mostra quando a lista está vazia)."""
        self.forced = show
        self.refresh()

    def eventFilter(self, obj, ev):  # noqa: N802
        if ev.type() in (QEvent.Resize, QEvent.Show):
            self.refresh()
        return False

    def refresh(self, *_):
        vp = self.view.viewport()
        w = min(520, vp.width() - 40)
        self.setGeometry((vp.width() - w) // 2, 0, max(100, w), vp.height())
        empty = self.view.model().rowCount() == 0 if self.forced is None else self.forced
        self.setVisible(bool(empty))
        if empty:
            self.raise_()
