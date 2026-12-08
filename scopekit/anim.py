"""scopekit.anim — animações no estilo do Plasma 6 (Kirigami/Breeze).

Todas as durações passam por duration(), que respeita a velocidade de animação escolhida nas
Configurações do Sistema do KDE ([KDE] AnimationDurationFactor no kdeglobals; 0 = desligadas) e a
variável SCOPEKIT_NO_ANIM=1.
"""
from __future__ import annotations

import configparser
import os

from PySide6.QtCore import (Qt, QObject, QEvent, QEasingCurve, QPropertyAnimation, QVariantAnimation,
                            QParallelAnimationGroup, QPoint, QRect, QTimer, QAbstractAnimation)
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (QApplication, QGraphicsOpacityEffect, QStackedWidget, QWidget, QMenu)

# durações do Kirigami: shortDuration 100, longDuration 250, veryLongDuration 400
SHORT, LONG, VERY_LONG = 120, 250, 400
EASE = QEasingCurve.OutCubic
_factor = None


def factor() -> float:
    global _factor
    if _factor is None:
        _factor = 1.0
        if os.environ.get("SCOPEKIT_NO_ANIM") == "1":
            _factor = 0.0
        else:
            try:
                from . import theme as T
                cp = configparser.ConfigParser(interpolation=None, strict=False)
                cp.optionxform = str
                for f in T._kde_files():
                    try:
                        with open(f, encoding="utf-8", errors="replace") as fh:
                            cp.read_string(fh.read())
                    except (OSError, configparser.Error):
                        pass
                _factor = max(0.0, float(cp.get("KDE", "AnimationDurationFactor")))
            except (configparser.Error, ValueError, ImportError):
                pass
    return _factor


def duration(ms: int) -> int:
    return int(ms * factor())


def enabled() -> bool:
    return factor() > 0


def _keep(owner, anim):
    """Guarda a animação no dono (senão o coletor de lixo do Python a interrompe)."""
    lst = owner.__dict__.setdefault("_sk_anims", []) if hasattr(owner, "__dict__") else []
    lst.append(anim)
    anim.finished.connect(lambda: anim in lst and lst.remove(anim))
    return anim


# ------------------------------------------------------------------ troca de página
class FadeStack(QStackedWidget):
    """QStackedWidget que troca de página com um leve deslize vertical + esmaecimento (Kirigami)."""

    def setCurrentIndex(self, idx):  # noqa: N802
        old = self.currentIndex()
        super().setCurrentIndex(idx)
        if old == idx or old < 0 or not enabled() or not self.isVisible():
            return
        w = self.currentWidget()
        if w is None:
            return
        eff = QGraphicsOpacityEffect(w)
        eff.setOpacity(0.0)
        w.setGraphicsEffect(eff)
        g = QParallelAnimationGroup(self)
        fa = QPropertyAnimation(eff, b"opacity", g)
        fa.setDuration(duration(LONG))
        fa.setStartValue(0.0)
        fa.setEndValue(1.0)
        fa.setEasingCurve(EASE)
        g.addAnimation(fa)
        end = w.pos()
        pa = QPropertyAnimation(w, b"pos", g)
        pa.setDuration(duration(LONG))
        pa.setStartValue(end + QPoint(0, 18))
        pa.setEndValue(end)
        pa.setEasingCurve(EASE)
        g.addAnimation(pa)

        def done(w=w):
            w.setGraphicsEffect(None)       # efeitos gráficos deixam a página mais lenta: remove ao fim
            w.move(0, 0)
        g.finished.connect(done)
        g.start(QAbstractAnimation.DeleteWhenStopped)


# ------------------------------------------------------------------ destaque deslizante
class NavHighlight(QWidget):
    """Fundo arredondado do item ativo da barra lateral; desliza até o item escolhido."""

    def __init__(self, parent, fill: str, border: str, radius: float = 5):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.fill, self.border, self.radius = QColor(fill), QColor(border), radius
        self._target = None
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.hide()
        parent.installEventFilter(self)

    def follow(self, w: QWidget | None, animate: bool = True):
        self._target = w
        if w is None or not w.isVisible():
            self.hide()
            return
        geo = QRect(w.mapTo(self.parentWidget(), QPoint(0, 0)), w.size())
        if self.isVisible() and animate and enabled() and self.geometry() != geo:
            self._anim.stop()
            self._anim.setDuration(duration(LONG))
            self._anim.setStartValue(self.geometry())
            self._anim.setEndValue(geo)
            self._anim.start()
        else:
            self._anim.stop()
            self.setGeometry(geo)
        self.show()
        self.lower()

    def eventFilter(self, obj, ev):  # noqa: N802
        if ev.type() in (QEvent.Resize, QEvent.LayoutRequest) and self._target is not None:
            QTimer.singleShot(0, lambda: self.follow(self._target, animate=False))
        return False

    def paintEvent(self, ev):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        r = self.rect().adjusted(0, 0, -1, -1)
        path.addRoundedRect(r.adjusted(0.5, 0.5, 0.5, 0.5), self.radius, self.radius)
        p.fillPath(path, self.fill)
        p.setPen(self.border)
        p.drawPath(path)


# ------------------------------------------------------------------ mostrar/ocultar com altura
def set_visible(w: QWidget, show: bool, ms: int = LONG):
    """Mostra/oculta deslizando a altura (como o KMessageWidget animatedShow/animatedHide)."""
    if getattr(w, "_sk_target_visible", None) == show and (w.isVisible() == show or getattr(w, "_sk_anim", None)):
        return
    w._sk_target_visible = show
    old = getattr(w, "_sk_anim", None)
    if old is not None:
        old.stop()
        w._sk_anim = None
    top = w.window()
    if not enabled() or not top.isVisible():
        w.setMaximumHeight(16777215)
        w.setVisible(show)
        return
    if show:
        w.setMaximumHeight(0)
        w.setVisible(True)
        end = w.sizeHint().height() if not w.hasHeightForWidth() else max(w.sizeHint().height(),
                                                                          w.heightForWidth(w.width()))
        start = 0
    else:
        start, end = w.height(), 0
    a = QVariantAnimation(w)
    a.setDuration(duration(ms))
    a.setStartValue(start)
    a.setEndValue(end)
    a.setEasingCurve(EASE)
    eff = QGraphicsOpacityEffect(w)
    w.setGraphicsEffect(eff)

    def step(v):
        w.setMaximumHeight(int(v))
        span = max(1, abs(end - start))
        eff.setOpacity(min(1.0, abs(int(v) - 0) / span if show else int(v) / span))

    def done():
        w._sk_anim = None
        w.setGraphicsEffect(None)
        w.setMaximumHeight(16777215)
        w.setVisible(show)
    a.valueChanged.connect(step)
    a.finished.connect(done)
    w._sk_anim = a
    a.start()


# ------------------------------------------------------------------ largura (barra lateral)
def animate_width(w: QWidget, width: int, ms: int = LONG, on_step=None):
    old = getattr(w, "_sk_wanim", None)
    if old is not None:
        old.stop()
    if not enabled() or not w.isVisible():
        w.setFixedWidth(width)
        if on_step:
            on_step()
        return
    a = QVariantAnimation(w)
    a.setDuration(duration(ms))
    a.setStartValue(w.width())
    a.setEndValue(width)
    a.setEasingCurve(EASE)

    def step(v):
        w.setFixedWidth(int(v))
        if on_step:
            on_step()
    a.valueChanged.connect(step)
    w._sk_wanim = a
    a.start()


# ------------------------------------------------------------------ esmaecer conteúdo
def fade_in(w: QWidget, ms: int = SHORT * 2, start: float = 0.35):
    """Esmaece um bloco de conteúdo que acabou de mudar (ex.: painel de detalhes)."""
    if not enabled() or not w.isVisible():
        return
    eff = w.graphicsEffect()
    if not isinstance(eff, QGraphicsOpacityEffect):
        eff = QGraphicsOpacityEffect(w)
        w.setGraphicsEffect(eff)
    old = getattr(w, "_sk_fade", None)
    if old is not None:
        old.stop()
    a = QPropertyAnimation(eff, b"opacity", w)
    a.setDuration(duration(ms))
    a.setStartValue(start)
    a.setEndValue(1.0)
    a.setEasingCurve(EASE)

    def done():
        w._sk_fade = None
        w.setGraphicsEffect(None)
    a.finished.connect(done)
    w._sk_fade = a
    a.start()


class Tween(QObject):
    """Valor numérico animado para widgets desenhados à mão (barras de uso, mapas)."""

    def __init__(self, widget: QWidget, value: float = 0.0, ms: int = VERY_LONG):
        super().__init__(widget)
        self.w, self.value, self.ms = widget, value, ms
        self._a = QVariantAnimation(self)
        self._a.setEasingCurve(QEasingCurve.OutCubic)
        self._a.valueChanged.connect(self._set)

    def _set(self, v):
        self.value = float(v)
        self.w.update()

    def to(self, target: float, start: float | None = None):
        self._a.stop()
        if not enabled() or not self.w.isVisible():
            self.value = target
            self.w.update()
            return
        self._a.setDuration(duration(self.ms))
        self._a.setStartValue(float(self.value if start is None else start))
        self._a.setEndValue(float(target))
        self._a.start()


# ------------------------------------------------------------------ janelas, menus e listas suspensas
def _fade_windows() -> bool:
    """No Wayland a opacidade de janela não existe para o cliente (e o KWin já anima menus e
    diálogos sozinho); no X11 o esmaecimento é feito aqui."""
    return QApplication.platformName() not in ("wayland", "wayland-egl", "offscreen", "minimal")


class _PopupAnimator(QObject):
    """Filtro global: menus e listas suspensas com cantos arredondados e esmaecimento ao abrir;
    diálogos aparecem com esmaecimento (como o efeito “Esmaecer janelas” do KWin)."""

    def eventFilter(self, obj, ev):  # noqa: N802
        t = ev.type()
        if t == QEvent.Polish and isinstance(obj, QMenu):
            obj.setAttribute(Qt.WA_TranslucentBackground)
            obj.setWindowFlag(Qt.FramelessWindowHint)
            obj.setWindowFlag(Qt.NoDropShadowWindowHint)
        elif t == QEvent.Show and _fade_windows() and isinstance(obj, QWidget) and obj.isWindow() and enabled():
            if isinstance(obj, QMenu) or obj.inherits("QComboBoxPrivateContainer"):
                self._fade(obj, SHORT)
            elif obj.inherits("QDialog") and not obj.property("_sk_shown"):
                obj.setProperty("_sk_shown", True)
                self._fade(obj, SHORT + 60)
        return False

    @staticmethod
    def _fade(w, ms):
        w.setWindowOpacity(0.0)
        a = QPropertyAnimation(w, b"windowOpacity", w)
        a.setDuration(duration(ms))
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(EASE)
        a.start(QAbstractAnimation.DeleteWhenStopped)


_installed = None


def install(app: QApplication):
    global _installed
    if _installed is None:
        _installed = _PopupAnimator(app)
        app.installEventFilter(_installed)
