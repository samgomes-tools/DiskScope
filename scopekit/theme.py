"""scopekit.theme — visual no padrão do KDE Plasma 6 (Breeze).

As cores, a cor de destaque e a fonte são lidas de ~/.config/kdeglobals, então o app acompanha o
esquema de cores do Plasma (claro ou escuro). Fora do KDE usa o Breeze Escuro/Claro padrão.

As constantes do módulo (WINDOW, VIEW, TEXT, ACCENT…) são preenchidas por apply() antes de a
interface ser montada; os nomes antigos (BG, PANEL, GREEN…) continuam existindo como apelidos.
"""
from __future__ import annotations

import configparser
import os

# ------------------------------------------------------------------ paletas de reserva (Plasma 6)
BREEZE_DARK = {
    "window": "#202326", "view": "#141618", "view_alt": "#1d1f22", "button": "#292c30", "header": "#2a2e32",
    "text": "#fcfcfc", "muted": "#a1a9b1", "accent": "#3daee9", "accent_text": "#fcfcfc",
    "positive": "#27ae60", "neutral": "#f67400", "negative": "#da4453", "link": "#1d99f3",
    "font": "Noto Sans", "font_pt": 10.0,
}
BREEZE_LIGHT = {
    "window": "#eff0f1", "view": "#ffffff", "view_alt": "#f7f7f7", "button": "#fcfcfc", "header": "#dee0e2",
    "text": "#232629", "muted": "#707d8a", "accent": "#3daee9", "accent_text": "#ffffff",
    "positive": "#27ae60", "neutral": "#f67400", "negative": "#da4453", "link": "#2980b9",
    "font": "Noto Sans", "font_pt": 10.0,
}

# ------------------------------------------------------------------ utilidades de cor
def _hex(c) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in c[:3])


def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a: str, b: str, t: float) -> str:
    """Mistura a→b (t = 0..1)."""
    ra, rb = _rgb(a), _rgb(b)
    return _hex([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def rgba(c: str, a: float) -> str:
    r, g, b = _rgb(c)
    return f"rgba({r},{g},{b},{a:.3f})"


def luma(c: str) -> float:
    r, g, b = _rgb(c)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


# ------------------------------------------------------------------ leitura do KDE
def _kde_files():
    home = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    users = [os.path.join(home, "kdeglobals")]
    # rodando como root (sudo), tenta o kdeglobals do usuário que chamou
    for var in ("SUDO_USER", "PKEXEC_UID"):
        v = os.environ.get(var)
        if v:
            try:
                import pwd
                pw = pwd.getpwuid(int(v)) if v.isdigit() else pwd.getpwnam(v)
                users.append(os.path.join(pw.pw_dir, ".config", "kdeglobals"))
            except (KeyError, ValueError):
                pass
    return ["/etc/xdg/kdeglobals"] + users


def read_kde() -> dict | None:
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    found = False
    for f in _kde_files():
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                cp.read_string(fh.read())
            found = True
        except (OSError, configparser.Error):
            continue
    if not found:
        return None

    def col(sec, key):
        try:
            v = cp.get(sec, key)
            parts = [int(x) for x in v.split(",")[:3]]
            return _hex(parts) if len(parts) == 3 else None
        except (configparser.Error, ValueError):
            return None

    win = col("Colors:Window", "BackgroundNormal")
    if not win:
        return None
    base = BREEZE_DARK if luma(win) < 0.5 else BREEZE_LIGHT
    pal = dict(base)
    pal["window"] = win
    for key, sec, name in (("view", "Colors:View", "BackgroundNormal"), ("view_alt", "Colors:View", "BackgroundAlternate"),
                           ("button", "Colors:Button", "BackgroundNormal"), ("header", "Colors:Header", "BackgroundNormal"),
                           ("text", "Colors:Window", "ForegroundNormal"), ("muted", "Colors:Window", "ForegroundInactive"),
                           ("accent", "Colors:Selection", "BackgroundNormal"),
                           ("accent_text", "Colors:Selection", "ForegroundNormal"),
                           ("positive", "Colors:View", "ForegroundPositive"),
                           ("neutral", "Colors:View", "ForegroundNeutral"),
                           ("negative", "Colors:View", "ForegroundNegative"), ("link", "Colors:View", "ForegroundLink")):
        v = col(sec, name)
        if v:
            pal[key] = v
    acc = col("General", "AccentColor")          # cor de destaque escolhida no Plasma
    if acc:
        pal["accent"] = acc
    try:
        font = cp.get("General", "font").split(",")
        pal["font"] = font[0].strip() or pal["font"]
        pal["font_pt"] = float(font[1]) if len(font) > 1 and float(font[1]) > 0 else pal["font_pt"]
    except (configparser.Error, ValueError, IndexError):
        pass
    pal["from_kde"] = True
    return pal


def resolve(mode: str | None = None) -> dict:
    """Paleta do KDE Plasma (sempre segue o sistema). Fora do KDE usa o Breeze Escuro padrão.
    `mode` é usado só pelas capturas de tela/testes ("dark" ou "light" sem KDE)."""
    pal = read_kde()
    if pal is None:
        pal = dict(BREEZE_LIGHT if (mode or os.environ.get("SCOPEKIT_THEME")) == "light" else BREEZE_DARK)
    pal["mode"] = "auto"
    return pal


# ------------------------------------------------------------------ tokens do módulo
PAL: dict = {}
IS_DARK = True
WINDOW = VIEW = VIEW_ALT = BUTTON = HEADER = SIDEBAR = TEXT = MUTED = DISABLED = ""
ACCENT = ACCENT_TEXT = POSITIVE = NEUTRAL = NEGATIVE = LINK = BORDER = BORDER_STRONG = ""
HOVER = SELECT = SURFACE = SURFACE2 = TRACK = ""
FONT_FAMILY, FONT_PT = "Noto Sans", 10.0
# apelidos usados pelo código antigo
BG = BG_DARK = PANEL = PANEL2 = INPUT = SEL = GREEN = RED = ""
FONT = ""


def apply(mode: str | None = None) -> dict:
    """Escolhe a paleta e preenche as constantes do módulo. Chamar antes de criar janelas."""
    global PAL, IS_DARK, WINDOW, VIEW, VIEW_ALT, BUTTON, HEADER, SIDEBAR, TEXT, MUTED, DISABLED, ACCENT, ACCENT_TEXT
    global POSITIVE, NEUTRAL, NEGATIVE, LINK, BORDER, BORDER_STRONG, HOVER, SELECT, SURFACE, SURFACE2, TRACK
    global FONT_FAMILY, FONT_PT, BG, BG_DARK, PANEL, PANEL2, INPUT, SEL, GREEN, RED, FONT
    p = resolve(mode)
    PAL = p
    IS_DARK = luma(p["window"]) < 0.5
    WINDOW, VIEW, VIEW_ALT, BUTTON = p["window"], p["view"], p["view_alt"], p["button"]
    HEADER = p.get("header") or mix(WINDOW, p["text"], 0.05)
    TEXT, MUTED = p["text"], p["muted"]
    DISABLED = mix(WINDOW, TEXT, 0.38)
    ACCENT, ACCENT_TEXT = p["accent"], p["accent_text"]
    POSITIVE, NEUTRAL, NEGATIVE, LINK = p["positive"], p["neutral"], p["negative"], p["link"]
    BORDER = mix(WINDOW, TEXT, 0.14 if IS_DARK else 0.18)
    BORDER_STRONG = mix(WINDOW, TEXT, 0.24 if IS_DARK else 0.30)
    HOVER = mix(VIEW, ACCENT, 0.16)
    SELECT = mix(VIEW, ACCENT, 0.32 if IS_DARK else 0.24)
    SIDEBAR = VIEW if IS_DARK else mix(WINDOW, VIEW, 0.5)
    SURFACE = mix(WINDOW, VIEW, 0.5)                 # cartões e caixas
    SURFACE2 = mix(SURFACE, TEXT, 0.05)              # cartão em destaque / hover
    TRACK = mix(VIEW, TEXT, 0.10)                    # fundo de barras de progresso
    FONT_FAMILY, FONT_PT = p["font"], float(p["font_pt"])
    FONT = f'"{FONT_FAMILY}", "Noto Sans", "Segoe UI", "Cantarell", sans-serif'
    BG, BG_DARK, PANEL, PANEL2, INPUT, SEL, GREEN, RED = (WINDOW, mix(WINDOW, VIEW, 0.6), VIEW, BUTTON, VIEW, SELECT,
                                                         POSITIVE, NEGATIVE)
    try:
        from . import icons
        icons.NORMAL, icons.ACTIVE, icons.DISABLED = mix(TEXT, WINDOW, 0.12), TEXT, DISABLED
        icons._cache.clear()
    except Exception:
        pass
    return p


def strong() -> str:
    """Texto de maior contraste (títulos)."""
    return "#ffffff" if IS_DARK else "#000000"


def tint(color: str, amount: float = 0.18, base: str | None = None) -> str:
    """Fundo suave de uma cor sobre a superfície (mensagens, etiquetas)."""
    return mix(base or VIEW, color, amount)


# ------------------------------------------------------------------ estilo (QSS)
def _qss(assets: str) -> str:
    a, t, w, v, bt = ACCENT, TEXT, WINDOW, VIEW, BUTTON
    pt = FONT_PT
    btn_hover = mix(bt, a, 0.12)
    primary = mix(bt, a, 0.24 if IS_DARK else 0.16)
    primary_h = mix(bt, a, 0.36 if IS_DARK else 0.26)
    danger = mix(bt, NEGATIVE, 0.22 if IS_DARK else 0.14)
    danger_h = mix(bt, NEGATIVE, 0.36 if IS_DARK else 0.24)
    pos = mix(bt, POSITIVE, 0.22 if IS_DARK else 0.14)
    pos_h = mix(bt, POSITIVE, 0.34 if IS_DARK else 0.24)
    msg = {k: (mix(w, c, 0.16 if IS_DARK else 0.12), mix(w, c, 0.55)) for k, c in
           (("info", a), ("warning", NEUTRAL), ("error", NEGATIVE), ("positive", POSITIVE))}
    return f"""
* {{ font-family: {FONT}; font-size: {pt}pt; }}
QMainWindow, QDialog {{ background: {w}; }}
QWidget {{ color: {t}; }}
QLabel {{ background: transparent; }}
QLabel[muted="true"] {{ color: {MUTED}; }}
QLabel[h1="true"] {{ font-size: {pt + 5}pt; font-weight: 400; }}
QLabel[h2="true"] {{ font-weight: 600; }}
QLabel[warn="true"] {{ color: {NEUTRAL}; }}
QLabel[danger="true"] {{ color: {NEGATIVE}; }}
QLabel[sidehead="true"] {{ color: {MUTED}; font-size: {pt - 1}pt; font-weight: 600; padding: 10px 10px 2px 10px; }}
QToolTip {{ background: {mix(w, v, 0.5)}; color: {t}; border: 1px solid {BORDER_STRONG}; border-radius: 5px;
    padding: 5px 8px; }}
QLabel[pagetitle="true"] {{ font-size: {pt + 2.5}pt; font-weight: 400; }}
QLabel[dlgtitle="true"] {{ font-size: {pt + 4}pt; font-weight: 400; }}
QLabel[apptitle="true"] {{ font-size: {pt + 1.5}pt; font-weight: 600; }}

/* ---------- botões (Breeze) ---------- */
QPushButton {{
    background: {bt}; color: {t}; border: 1px solid {BORDER_STRONG}; border-radius: 5px;
    padding: 5px 12px; min-height: 22px;
}}
QPushButton:hover {{ background: {btn_hover}; border-color: {a}; }}
QPushButton:pressed, QPushButton:checked {{ background: {mix(bt, a, 0.30)}; border-color: {a}; }}
QPushButton:pressed {{ padding-top: 6px; padding-bottom: 4px; }}
QPushButton:focus {{ border-color: {a}; }}
QPushButton:disabled {{ background: {mix(bt, w, 0.5)}; color: {DISABLED}; border-color: {BORDER}; }}
QPushButton[kind="green"], QPushButton[kind="blue"] {{ background: {primary}; border-color: {a}; }}
QPushButton[kind="green"]:hover, QPushButton[kind="blue"]:hover {{ background: {primary_h}; }}
QPushButton[kind="green"]:disabled, QPushButton[kind="blue"]:disabled {{
    background: {mix(bt, w, 0.5)}; border-color: {BORDER}; color: {DISABLED}; }}
QPushButton[kind="danger"] {{ background: {danger}; border-color: {NEGATIVE}; }}
QPushButton[kind="danger"]:hover {{ background: {danger_h}; }}
QPushButton[kind="danger"]:disabled {{ background: {mix(bt, w, 0.5)}; border-color: {BORDER}; color: {DISABLED}; }}
QPushButton[kind="cancel"] {{ }}
QPushButton[kind="tool"] {{
    background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 4px 9px; min-height: 24px;
}}
QPushButton[kind="tool"]:pressed {{ padding-top: 5px; padding-bottom: 3px; }}
QPushButton[kind="tool"]:hover {{ background: {btn_hover}; border-color: {mix(BORDER_STRONG, a, 0.5)}; }}
QPushButton[kind="tool"]:pressed {{ background: {mix(bt, a, 0.3)}; }}
QPushButton[kind="tool"]:disabled {{ background: transparent; border-color: transparent; color: {DISABLED}; }}

/* barra lateral (lista de seções) */
QFrame#Sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
QFrame#SideHead {{ background: {HEADER}; border-bottom: 1px solid {BORDER}; }}
QPushButton[kind="nav"] {{
    background: transparent; border: 1px solid transparent; border-radius: 5px; text-align: left;
    padding: 6px 9px; min-height: 24px;
}}
QPushButton[kind="nav"]:hover {{ background: {mix(SIDEBAR, t, 0.07)}; }}
QPushButton[kind="nav"]:pressed {{ background: {mix(SIDEBAR, a, 0.20)}; }}
QPushButton[kind="nav"][active="true"] {{ background: transparent; }}
QPushButton[kind="nav"][active="true"]:hover {{ background: transparent; }}
QPushButton[kind="headtool"] {{ background: transparent; border: 1px solid transparent; border-radius: 5px;
    padding: 4px; min-height: 22px; min-width: 22px; }}
QPushButton[kind="headtool"]:hover {{ background: {mix(HEADER, t, 0.08)}; border-color: {mix(HEADER, t, 0.14)}; }}

/* ações do painel lateral */
QPushButton[kind="action"], QPushButton[kind="action-danger"] {{
    background: {bt}; text-align: left; padding: 4px 10px; min-height: 26px;
}}
QPushButton[kind="action"]:hover {{ background: {btn_hover}; border-color: {a}; }}
QPushButton[kind="action-danger"] {{ color: {NEGATIVE}; }}
QPushButton[kind="action-danger"]:hover {{ background: {danger}; border-color: {NEGATIVE}; }}
QPushButton[kind="action"]:disabled, QPushButton[kind="action-danger"]:disabled {{
    background: {mix(bt, w, 0.5)}; color: {DISABLED}; border-color: {BORDER}; }}

/* filtros (chips) */
QPushButton[kind="filter"] {{ border-radius: 13px; padding: 3px 13px; min-height: 20px; }}
QPushButton[kind="filter"]:checked {{ background: {mix(bt, a, 0.32)}; border-color: {a}; font-weight: 600; }}
QPushButton[kind="pill"] {{ background: {msg['warning'][0]}; border-color: {msg['warning'][1]}; border-radius: 12px;
    padding: 2px 12px; min-height: 20px; }}
QPushButton[kind="pillok"] {{ background: {msg['positive'][0]}; border-color: {msg['positive'][1]}; border-radius: 12px;
    padding: 2px 12px; min-height: 20px; }}
QPushButton[kind="inline"], QPushButton[kind="inline-green"] {{ min-height: 0; padding: 2px 10px; }}
QPushButton[kind="inline-green"] {{ background: {pos}; border-color: {POSITIVE}; }}
QPushButton[kind="inline-green"]:hover {{ background: {pos_h}; }}

/* mensagens no estilo KMessageWidget */
QFrame[msg="info"] {{ background: {msg['info'][0]}; border: 1px solid {msg['info'][1]}; border-radius: 6px; }}
QFrame[msg="warning"] {{ background: {msg['warning'][0]}; border: 1px solid {msg['warning'][1]}; border-radius: 6px; }}
QFrame[msg="error"] {{ background: {msg['error'][0]}; border: 1px solid {msg['error'][1]}; border-radius: 6px; }}
QFrame[msg="positive"] {{ background: {msg['positive'][0]}; border: 1px solid {msg['positive'][1]}; border-radius: 6px; }}

/* superfícies */
QFrame#ToolBar, QFrame#Toolbar {{ background: transparent; border: none; }}
QFrame#HeaderBar {{ background: {HEADER}; border-bottom: 1px solid {BORDER}; }}
QFrame#DetailCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
QFrame#ModeCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; }}
QLabel#SectionBar {{ background: {HEADER}; color: {MUTED}; border-top: 1px solid {BORDER};
    border-bottom: 1px solid {BORDER}; padding: 0 12px; font-weight: 600; }}
QFrame#ModeCard:hover {{ border-color: {mix(BORDER, a, 0.6)}; }}
QFrame#ModeCard[selected="true"] {{ background: {mix(SURFACE, a, 0.20)}; border-color: {a}; }}
QLabel[chip="true"], QLabel[chip="ok"], QLabel[chip="warn"], QLabel[chip="info"] {{
    border-radius: 9px; padding: 1px 8px; font-size: {pt - 1.5}pt; }}
QLabel[chip="true"] {{ background: {mix(w, t, 0.10)}; }}
QLabel[chip="ok"] {{ background: {tint(POSITIVE, 0.22, w)}; }}
QLabel[chip="warn"] {{ background: {tint(NEUTRAL, 0.22, w)}; }}
QLabel[chip="info"] {{ background: {tint(a, 0.24, w)}; }}
QLabel[empty="true"] {{ color: {MUTED}; }}
#DlgBody {{ background: {w}; }}

/* listas e tabelas */
QTreeWidget, QTreeView, QTableWidget, QListWidget {{
    background: {v}; alternate-background-color: {VIEW_ALT}; border: 1px solid {BORDER}; border-radius: 6px;
    outline: 0;
}}
QTreeView {{ selection-background-color: transparent; selection-color: {t}; show-decoration-selected: 0; }}
QTreeWidget[flat="true"], QListWidget[flat="true"] {{ border: none; border-radius: 0; }}
QTreeView::item, QTableWidget::item {{ padding: 4px 2px; border: none; }}
/* seleção das árvores: desenhada como uma faixa arredondada na linha inteira (ver scopekit.ui.Tree) */
QTreeView::item:hover, QTreeView::item:selected, QTreeView::branch:selected, QTreeView::branch:hover {{
    background: transparent; color: {t}; }}
QListWidget::item {{ padding: 5px 6px; margin: 1px 4px; border-radius: 5px; }}
QListWidget::item:hover {{ background: {HOVER}; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {SELECT}; color: {t}; }}
QHeaderView {{ background: {v}; border: none; }}
QHeaderView::section {{
    background: {v}; color: {MUTED}; padding: 6px 8px; border: none; border-bottom: 1px solid {BORDER};
    border-right: 1px solid {mix(v, BORDER, 0.6)}; font-weight: 600;
}}
QHeaderView::section:last {{ border-right: none; }}
QTreeView::branch {{ background: transparent; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {rgba(t, 0.22)}; min-height: 30px; border-radius: 3px; margin: 2px 3px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {rgba(t, 0.42)}; }}
QScrollBar::handle:vertical:pressed, QScrollBar::handle:horizontal:pressed {{ background: {a}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {rgba(t, 0.22)}; min-width: 30px; border-radius: 3px; margin: 3px 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

/* campos */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {v}; border: 1px solid {BORDER_STRONG}; border-radius: 5px; padding: 4px 8px; color: {t};
    selection-background-color: {a}; selection-color: {ACCENT_TEXT}; min-height: 20px;
}}
QComboBox {{ background: {bt}; }}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover {{ border-color: {mix(BORDER_STRONG, a, 0.6)}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {a}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {DISABLED}; border-color: {BORDER}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url({assets}/down.png); width: 10px; height: 6px; margin-right: 6px; }}
QComboBox QAbstractItemView {{ background: {v}; color: {t}; border: 1px solid {BORDER_STRONG}; outline: 0;
    border-radius: 6px; padding: 3px; selection-background-color: {SELECT}; selection-color: {t}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    background: transparent; width: 16px; border: none; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({assets}/up.png); width: 8px; height: 5px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({assets}/down.png); width: 8px; height: 5px; }}

QSlider::groove:horizontal {{ height: 4px; background: {TRACK}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {a}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {bt}; border: 1px solid {BORDER_STRONG}; width: 16px; height: 16px;
    margin: -7px 0; border-radius: 9px; }}
QSlider::handle:horizontal:hover {{ border-color: {a}; }}

QProgressBar {{ background: {TRACK}; border: none; border-radius: 3px; height: 6px; text-align: center;
    color: transparent; }}
QProgressBar::chunk {{ background: {a}; border-radius: 3px; }}

QMenu {{ background: {mix(w, v, 0.35)}; color: {t}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
    padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::icon {{ padding-left: 8px; }}
QMenu::item:selected {{ background: {SELECT}; }}
QMenu::item:disabled {{ color: {DISABLED}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}

QCheckBox, QRadioButton {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator {{ image: url({assets}/cb0.png); }}
QCheckBox::indicator:hover {{ image: url({assets}/cb0h.png); }}
QCheckBox::indicator:checked {{ image: url({assets}/cb1.png); }}
QCheckBox::indicator:disabled {{ image: url({assets}/cbd.png); }}
QCheckBox::indicator:checked:disabled {{ image: url({assets}/cb1d.png); }}
QRadioButton::indicator {{ image: url({assets}/rb0.png); }}
QRadioButton::indicator:hover {{ image: url({assets}/rb0h.png); }}
QRadioButton::indicator:checked {{ image: url({assets}/rb1.png); }}
QRadioButton::indicator:disabled {{ image: url({assets}/rbd.png); }}
QTreeView::indicator {{ width: 16px; height: 16px; }}
QTreeView::indicator:unchecked {{ image: url({assets}/cb0.png); }}
QTreeView::indicator:checked {{ image: url({assets}/cb1.png); }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; font-weight: 600; }}

QStatusBar {{ background: {w}; color: {MUTED}; border-top: 1px solid {BORDER}; padding: 0 6px; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 3px 4px; }}
QStatusBar::item {{ border: none; }}
QSplitter::handle {{ background: {BORDER}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QScrollArea {{ border: none; background: transparent; }}
QTabWidget::pane {{ border: 1px solid {BORDER}; background: {v}; border-radius: 6px; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 7px 16px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t}; border-bottom: 2px solid {a}; }}
QTabBar::tab:hover {{ color: {t}; }}
"""


def _assets(d: str):
    """Setas, caixas de seleção e botões de opção desenhados no estilo Breeze."""
    from PySide6.QtGui import QPixmap, QPainter, QColor, QPolygonF, QPen
    from PySide6.QtCore import Qt, QPointF, QRectF

    def save(name, size, fn):
        dpr = 2
        pm = QPixmap(size[0] * dpr, size[1] * dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(dpr, dpr)
        fn(p)
        p.end()
        pm.save(f"{d}/{name}.png")

    def arrow(up):
        def f(p):
            pen = QPen(QColor(TEXT), 1.6)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            pts = [(1.5, 4.5), (5, 1.5), (8.5, 4.5)] if up else [(1.5, 1.5), (5, 4.5), (8.5, 1.5)]
            p.drawPolyline(QPolygonF([QPointF(x, y) for x, y in pts]))
        return f

    def box(checked, hover=False, disabled=False, radio=False):
        def f(p):
            r = QRectF(1, 1, 14, 14)
            frame = DISABLED if disabled else (ACCENT if (hover or checked) else BORDER_STRONG)
            fill = ACCENT if checked and not disabled else (VIEW if not disabled else WINDOW)
            if hover and not checked:
                fill = mix(VIEW, ACCENT, 0.14)
            p.setPen(QPen(QColor(frame), 1))
            p.setBrush(QColor(fill))
            if radio:
                p.drawEllipse(r)
            else:
                p.drawRoundedRect(r, 3, 3)
            if checked:
                c = QColor(DISABLED if disabled else ACCENT_TEXT)
                if radio:
                    p.setPen(Qt.NoPen)
                    p.setBrush(c)
                    p.drawEllipse(QRectF(4.5, 4.5, 7, 7))
                else:
                    pen = QPen(c, 2)
                    pen.setCapStyle(Qt.RoundCap)
                    pen.setJoinStyle(Qt.RoundJoin)
                    p.setPen(pen)
                    p.drawPolyline(QPolygonF([QPointF(4.2, 8.2), QPointF(7, 11), QPointF(12, 5)]))
        return f

    save("down", (10, 6), arrow(False))
    save("up", (10, 6), arrow(True))
    save("cb0", (16, 16), box(False))
    save("cb0h", (16, 16), box(False, True))
    save("cb1", (16, 16), box(True))
    save("cbd", (16, 16), box(False, disabled=True))
    save("cb1d", (16, 16), box(True, disabled=True))
    save("rb0", (16, 16), box(False, radio=True))
    save("rb0h", (16, 16), box(False, True, radio=True))
    save("rb1", (16, 16), box(True, radio=True))
    save("rbd", (16, 16), box(False, disabled=True, radio=True))


def palette():
    """QPalette coerente com o tema (para o estilo Fusion e widgets sem QSS)."""
    from PySide6.QtGui import QPalette, QColor
    pal = QPalette()
    roles = {QPalette.Window: WINDOW, QPalette.WindowText: TEXT, QPalette.Base: VIEW, QPalette.AlternateBase: VIEW_ALT,
             QPalette.ToolTipBase: VIEW, QPalette.ToolTipText: TEXT, QPalette.Text: TEXT, QPalette.Button: BUTTON,
             QPalette.ButtonText: TEXT, QPalette.BrightText: strong(), QPalette.Highlight: ACCENT,
             QPalette.HighlightedText: ACCENT_TEXT, QPalette.Link: LINK, QPalette.PlaceholderText: MUTED,
             QPalette.Mid: BORDER_STRONG, QPalette.Midlight: BORDER, QPalette.Dark: mix(WINDOW, "#000000", 0.4),
             QPalette.Light: mix(WINDOW, "#ffffff", 0.2), QPalette.Shadow: "#000000"}
    for r, c in roles.items():
        pal.setColor(r, QColor(c))
    for r in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, r, QColor(DISABLED))
    return pal


def build_qss() -> str:
    """Aplica o tema (se ainda não aplicado), gera os desenhos auxiliares e devolve o QSS final."""
    import tempfile, atexit, shutil
    if not PAL:
        apply()
    d = tempfile.mkdtemp(prefix="scopekit-")
    atexit.register(shutil.rmtree, d, True)
    _assets(d)
    return _qss(d)


def setup_app(app, mode: str | None = None):
    """Configura o QApplication inteiro: paleta, fonte do KDE e folha de estilo."""
    from PySide6.QtGui import QFont
    apply(mode)
    app.setStyle("Fusion")
    app.setPalette(palette())
    f = QFont(FONT_FAMILY)
    f.setPointSizeF(FONT_PT)
    app.setFont(f)
    app.setStyleSheet(build_qss())
    from . import anim
    anim.install(app)


# ------------------------------------------------------------------ textos no padrão do KDE
ACRONYMS = {"LVM", "RAID", "ISO", "GPT", "MBR", "UUID", "PARTUUID", "SMART", "TRIM", "EFI", "ESP", "USB", "SSD", "HDD",
            "NTFS", "FAT32", "FAT16", "FAT", "XFS", "LUKS", "MIB", "GIB", "GB", "MB", "TB", "KB", "ID", "PC", "KDE",
            "OK", "UEFI", "BIOS", "RPM", "IP", "CPU", "GPU", "PDF", "HD", "RAM", "S.M.A.R.T.", "PV", "VG", "LV", "F2FS",
            "S.M.A.R.T", "API", "URL", "DNS", "SSH", "VNC", "RDP", "NVME", "EXFAT", "BTRFS", "DISKSCOPE", "MD", "UID", "GID"}
SPECIAL = {"NVME": "NVMe", "EXFAT": "exFAT", "BTRFS": "Btrfs", "DISKSCOPE": "DiskScope", "MIB": "MiB", "GIB": "GiB",
           "S.M.A.R.T.": "S.M.A.R.T."}


def _is_upper_text(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 2 and all(c.isupper() for c in letters)


def label_case(s: str) -> str:
    """'IR PARA DIAGNÓSTICO' → 'Ir para diagnóstico' (siglas preservadas). Textos já mistos não mudam."""
    if not s or not _is_upper_text(s):
        return s
    import re
    out, first = [], True
    for tok in re.split(r"(\s+|[/()·—–\-:,])", s):
        core = tok.strip(".…!?\"'«»")
        if not core or not any(c.isalpha() for c in core):
            out.append(tok)
            continue
        up = core.upper()
        if up in SPECIAL:
            new = tok.replace(core, SPECIAL[up])
        elif up in ACRONYMS or re.fullmatch(r"[A-Z]{1,3}\d+[A-Z\d]*", core):
            new = tok
        else:
            low = tok.lower()
            new = (low[:1].upper() + low[1:]) if first else low
        out.append(new)
        first = False
    return "".join(out)


_patched = False


def patch_texts():
    """Faz botões, cabeçalhos de tabela e títulos de seção usarem letras normais (padrão KDE)
    sem precisar mudar cada texto no código."""
    global _patched
    if _patched:
        return
    _patched = True
    from PySide6.QtWidgets import QAbstractButton, QPushButton, QTreeWidget, QTreeWidgetItem

    orig_btn = QAbstractButton.setText

    def btn_set(self, text):
        orig_btn(self, label_case(text))
    QAbstractButton.setText = btn_set
    QPushButton.setText = btn_set
    orig_init = QPushButton.__init__

    def btn_init(self, *a, **k):
        if a and isinstance(a[0], str):
            a = (label_case(a[0]),) + tuple(a[1:])
        orig_init(self, *a, **k)
    QPushButton.__init__ = btn_init
    orig_hdr = QTreeWidget.setHeaderLabels

    def hdr(self, labels):
        orig_hdr(self, [label_case(x) for x in labels])
    QTreeWidget.setHeaderLabels = hdr
    _ = QTreeWidgetItem


def fix_captions(root):
    """Títulos de seção (h2) e cabeçalhos da barra lateral em letras normais."""
    from PySide6.QtWidgets import QLabel
    for lb in root.findChildren(QLabel):
        if lb.property("h2") or lb.property("sidehead"):
            t = lb.text()
            n = label_case(t)
            if n != t:
                lb.setText(n)
