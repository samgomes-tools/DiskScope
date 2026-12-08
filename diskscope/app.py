"""Janela principal do DiskScope: cabeçalho, navegação, autenticação, leitura dos discos e execução."""
from __future__ import annotations

import datetime
import os
import sys

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtGui import QFont, QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QFrame, QStatusBar, QStackedWidget)

from . import backend as B
from . import theme as T
from . import dialogs as D
from .widgets import DiskMap, app_icon

from scopekit.ui import fit_to_screen
from scopekit import ui as SKUI
from scopekit import icons as ICONS
from scopekit import anim as ANIM
from .app_common import VERSION, LOG_FILE, FuncThread, UPDATE_REPO
from scopekit import updater as UP
from .pages.disks import DisksPage
from .pages.lvm import LvmPage
from .pages.fstab import FstabPage
from .pages.diag import DiagPage
from .pages.console import ConsolePage
from .pages.btrfs import BtrfsPage
from .pages.raid import RaidPage
from .pages.recover import RecoverPage


HEADER_H = 48        # altura do cabeçalho (barra lateral e página alinhadas)
SIDE_W, SIDE_W_MIN = 220, 50


class MainWindow(DisksPage, RecoverPage, LvmPage, BtrfsPage, RaidPage, FstabPage, DiagPage, ConsolePage,
                 QMainWindow):
    def __init__(self, show_loop=False, auth=True):
        super().__init__()
        self.setWindowTitle("DiskScope — Gerenciamento de Disco")
        self.setWindowIcon(app_icon())
        self.setMinimumSize(760, 480)
        fit_to_screen(self, 1400, 900)
        self._bars = []
        self._hdr_full_need = None
        self._hdr_compact = False
        self.real: list[B.Disk] = []
        self.disks: list[B.Disk] = []
        self.queue: list[B.QOp] = []
        self.clip: dict = {}
        self.smart: dict = {}
        self.selected: tuple = ()
        self.busy = False
        self.show_loop = show_loop or os.environ.get("DISKSCOPE_LOOP") == "1"
        self.maps: list[DiskMap] = []
        self._sig = None
        self._threads = []
        self._main_action = None
        self.vgs: list[B.VG] = []
        self.fs_text, self.fs_entries, self.fs_removed, self.fs_dirty = "", [], set(), False

        central = QWidget()
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())
        rightw = QWidget()
        outer.addWidget(rightw, 1)
        root = QVBoxLayout(rightw)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        self.banner = self._build_banner()
        root.addWidget(self.banner)
        self.dep_banner = self._build_dep_banner()
        root.addWidget(self.dep_banner)
        self.upd_banner = self._build_update_banner()
        root.addWidget(self.upd_banner)
        self.toolbar = self._build_toolbar()
        self.pages = ANIM.FadeStack()
        root.addWidget(self.pages, 1)
        self.pages.addWidget(self._build_main_page())
        self.pages.addWidget(self._build_lvm_page())
        self.pages.addWidget(self._build_fstab_page())
        self.pages.addWidget(self._build_console_page())
        self.pages.addWidget(self._build_diag_page())
        self.pages.addWidget(self._build_btrfs_page())
        self.pages.addWidget(self._build_raid_page())
        self.pages.addWidget(self._build_recover_page())
        self._adopt_toolbars()
        self.setCentralWidget(central)
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.status_lbl = QLabel("")
        sb.addWidget(self.status_lbl, 1)
        self.sel_lbl = QLabel("")
        sb.addPermanentWidget(self.sel_lbl)

        self._shortcuts()
        T.fix_captions(self)
        self.go("main")
        QTimer.singleShot(600, self.run_diag)
        QTimer.singleShot(5000, lambda: self.check_updates(False))
        self.refresh()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.timer.start(2000)
        if auth:
            QTimer.singleShot(350, self.authenticate)
        else:
            self._update_auth()

    # ============================================================ construção
    def _build_sidebar(self):
        """Barra lateral de seções, como nas Configurações do Sistema do KDE."""
        w = QFrame()
        w.setObjectName("Sidebar")
        self._sidebar = w
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # cabeçalho da barra lateral: mesma altura e cor do cabeçalho da página (faixa contínua)
        head = QFrame()
        head.setObjectName("SideHead")
        head.setFixedHeight(HEADER_H)
        top = QHBoxLayout(head)
        self._side_head_lay = top
        top.setContentsMargins(12, 0, 7, 0)
        top.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(24, 24))
        self._logo_lbl = logo
        top.addWidget(logo)
        t = QLabel("DiskScope")
        t.setProperty("apptitle", True)
        self._title_lbl = t
        top.addWidget(t, 1)
        tg = QPushButton()
        tg.setProperty("kind", "headtool")
        tg.setIcon(ICONS.icon("sidebar"))
        tg.setIconSize(QSize(18, 18))
        tg.setCursor(Qt.PointingHandCursor)
        tg.setToolTip("Recolher/expandir a barra lateral")
        tg.clicked.connect(self.toggle_sidebar)
        self._side_toggle = tg
        top.addWidget(tg)
        outer.addWidget(head)
        body = QWidget()
        outer.addWidget(body, 1)
        v = QVBoxLayout(body)
        v.setContentsMargins(7, 6, 7, 8)
        v.setSpacing(2)
        self._nav_body = body
        self.nav = {}
        self._side_heads = []
        sections = (("Armazenamento", (("main", "Discos e partições", "disk"), ("recover", "Recuperar dados", "restore"),
                                       ("lvm", "LVM", "golvm"), ("btrfs", "Btrfs", "camera"), ("raid", "RAID", "raid"),
                                       ("fstab", "Montagem automática", "boot"))),
                    ("Ferramentas", (("diag", "Diagnóstico", "check"), ("console", "Registro de atividades",
                                                                          "terminal"))))
        for head, items in sections:
            hl = QLabel(head)
            hl.setProperty("sidehead", True)
            hl.setProperty("full", head)
            self._side_heads.append(hl)
            v.addWidget(hl)
            for key, text, icon in items:
                b = QPushButton(text)
                b.setProperty("kind", "nav")
                b.setProperty("full", text)
                b.setIcon(ICONS.icon(icon))
                b.setIconSize(QSize(18, 18))
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _=False, k=key: self.go(k))
                self.nav[key] = b
                v.addWidget(b)
        v.addStretch(1)
        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet(f"background:{T.BORDER}")
        v.addWidget(sep)
        v.addSpacing(4)
        self.auth_btn = QPushButton("")
        self.auth_btn.setProperty("kind", "nav")
        self.auth_btn.setIconSize(QSize(18, 18))
        self.auth_btn.setCursor(Qt.PointingHandCursor)
        self.auth_btn.clicked.connect(self.authenticate)
        v.addWidget(self.auth_btn)
        ab = QPushButton("Sobre o DiskScope")
        ab.setProperty("kind", "nav")
        ab.setProperty("full", "Sobre o DiskScope")
        ab.setIcon(ICONS.icon("info"))
        ab.setIconSize(QSize(18, 18))
        ab.setCursor(Qt.PointingHandCursor)
        ab.clicked.connect(self.show_about)
        self.nav["_about"] = ab
        v.addWidget(ab)
        self._side_collapsed = False
        self._side_user = None          # None = automático pela largura; True/False = escolha do usuário
        self._nav_hl = ANIM.NavHighlight(body, T.mix(T.SIDEBAR, T.ACCENT, 0.30 if T.IS_DARK else 0.22),
                                         T.mix(T.SIDEBAR, T.ACCENT, 0.70))
        w.setFixedWidth(SIDE_W)
        return w

    def _build_header(self):
        """Cabeçalho da página no estilo do Plasma 6: título da seção + ações da página, numa faixa só."""
        hb = QFrame()
        hb.setObjectName("HeaderBar")
        hb.setFixedHeight(HEADER_H)
        h = QHBoxLayout(hb)
        h.setContentsMargins(16, 0, 6, 0)
        h.setSpacing(10)
        self.page_title = QLabel("")
        self.page_title.setProperty("pagetitle", True)
        h.addWidget(self.page_title)
        self.head_tools = QStackedWidget()
        self.head_tools.setStyleSheet("QStackedWidget { background: transparent; }")
        h.addWidget(self.head_tools, 1)
        self.header = hb
        return hb

    def _adopt_toolbars(self):
        """Leva a barra de ferramentas de cada página para o cabeçalho (como o Kirigami faz)."""
        for i in range(self.pages.count()):
            page = self.pages.widget(i)
            tb = self.toolbar if i == 0 else None
            if tb is None:
                for fr in page.findChildren(QFrame, "Toolbar"):
                    tb = fr
                    break
            if tb is None:
                self.head_tools.addWidget(QWidget())
                continue
            lay = tb.parentWidget().layout() if tb.parentWidget() is not None else None
            if lay is not None:
                lay.removeWidget(tb)
            tb.layout().setContentsMargins(0, 0, 0, 0)
            self.head_tools.addWidget(tb)

    def toggle_sidebar(self):
        self._side_user = not self._side_collapsed
        self._set_side_collapsed(self._side_user)

    def _message(self, kind, icon, text_widget, button, extra=()):
        """Mensagem no estilo KMessageWidget (faixa colorida com ícone e botão)."""
        outer = QWidget()
        ov = QVBoxLayout(outer)
        ov.setContentsMargins(10, 8, 10, 0)
        box = QFrame()
        box.setProperty("msg", kind)
        h = QHBoxLayout(box)
        h.setContentsMargins(10, 6, 6, 6)
        h.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(ICONS.pixmap(icon, {"warning": T.NEUTRAL, "error": T.NEGATIVE}.get(kind, T.ACCENT), 20))
        h.addWidget(ic, 0, Qt.AlignVCenter)
        h.addWidget(text_widget, 1)
        for b in tuple(extra) + ((button,) if button else ()):
            h.addWidget(b)
        ov.addWidget(box)
        return outer

    def _build_banner(self):
        lb = QLabel("Modo somente leitura — autentique-se como administrador para alterar discos e partições.")
        lb.setWordWrap(True)
        return self._message("warning", "lock", lb, D.btn("Autenticar…", "blue", self.authenticate))

    def _build_dep_banner(self):
        self.dep_lbl = QLabel("")
        self.dep_lbl.setWordWrap(True)
        w = self._message("error", "info", self.dep_lbl, D.btn("Abrir diagnóstico", None, lambda: self.go("diag")))
        w.setVisible(False)
        return w

    # ============================================================ atualizações (GitHub Releases)
    def _build_update_banner(self):
        self.upd_lbl = QLabel("")
        self.upd_lbl.setWordWrap(True)
        self.upd_lbl.setTextFormat(Qt.RichText)
        self.upd_lbl.setOpenExternalLinks(True)
        self.upd_later = D.btn("Agora não", None, self._update_later)
        self.upd_btn = D.btn("Atualizar agora", "blue", self._update_go)
        w = self._message("info", "refresh", self.upd_lbl, self.upd_btn, extra=(self.upd_later,))
        w.setVisible(False)
        self._upd_info = None
        self._upd_state = "idle"     # idle | available | downloading | ready
        return w

    def check_updates(self, manual: bool = False):
        """Consulta o GitHub em segundo plano. Automático: no máximo uma vez por dia e em silêncio."""
        if self._upd_state in ("downloading", "ready"):
            return
        if not manual and not UP.due("diskscope"):
            return
        if manual:
            self.status_lbl.setText("Procurando atualizações…")

        def done(res):
            if isinstance(res, Exception):
                self.log(f"[atualização] {res}")
                if manual:
                    D.message(self, "Atualizações", str(res), "warn")
                return
            if res is None:
                self.log(f"[atualização] DiskScope {VERSION} é a versão mais recente.")
                if manual:
                    self.status_lbl.setText("")
                    D.message(self, "Atualizações", f"Você já está usando a versão mais recente ({VERSION}).", "ok")
                return
            self._upd_info = res
            self._upd_state = "available"
            ok, why = UP.can_self_update()
            self.upd_lbl.setText(f"<b>DiskScope {res['version']}</b> está disponível (você usa a {VERSION}). "
                                 f"<a href='{res['page']}'>Ver novidades</a>" +
                                 ("" if ok and res.get("asset") else f"<br><small>{why or 'Baixe pela página.'}"
                                                                      "</small>"))
            self.upd_btn.setText("Atualizar agora" if ok and res.get("asset") else "Abrir página")
            self.upd_btn.setEnabled(True)
            self.upd_later.setVisible(True)
            ANIM.set_visible(self.upd_banner, True)

        self._start_thread(UP.check, UPDATE_REPO, VERSION, "diskscope", manual, on_done=done)

    def _update_later(self):
        """Esconde o aviso; a verificação automática volta a avisar no dia seguinte."""
        ANIM.set_visible(self.upd_banner, False)

    def _update_go(self):
        info = self._upd_info
        if not info:
            return
        if self._upd_state == "ready":
            if not self.queue or D.ask(self, "Reiniciar", "Há operações pendentes que serão descartadas. Reiniciar?",
                                       [("CANCELAR", "cancel", None), ("REINICIAR", "danger", True)], "warn"):
                self.queue = []
                UP.restart(self._upd_path, sys.argv[1:])
                self.close()
            return
        ok, _ = UP.can_self_update()
        if not ok or not info.get("asset"):
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(info["page"]))
            return
        self._upd_state = "downloading"
        self.upd_btn.setEnabled(False)
        self.upd_later.setVisible(False)
        self._upd_prog = (0, 0)
        tick = QTimer(self)

        def show():
            d, t = self._upd_prog
            pct = f" — {d * 100 // t}%" if t else ""
            self.upd_lbl.setText(f"Baixando DiskScope {info['version']}… {B.human(d)}"
                                 f"{' de ' + B.human(t) if t else ''}{pct}")
        tick.timeout.connect(show)
        tick.start(200)

        def prog(d, t):
            self._upd_prog = (d, t)

        def done(res):
            tick.stop()
            if isinstance(res, Exception):
                self._upd_state = "available"
                self.log(f"[atualização] falhou: {res}")
                self.upd_lbl.setText(f"Não foi possível atualizar: {res}")
                self.upd_btn.setText("Tentar de novo")
                self.upd_btn.setEnabled(True)
                self.upd_later.setVisible(True)
                return
            self._upd_state, self._upd_path = "ready", res
            self.log(f"[atualização] DiskScope {info['version']} instalado em {res}.")
            self.upd_lbl.setText(f"<b>DiskScope {info['version']}</b> foi instalado. Reinicie para usar a nova versão.")
            self.upd_btn.setText("Reiniciar agora")
            self.upd_btn.setEnabled(True)
            self.upd_later.setText("Depois")
            self.upd_later.setVisible(True)

        self._start_thread(UP.install, info, prog, on_done=done)

    def _shortcuts(self):
        for seq, fn in (("F5", self.refresh), ("Delete", lambda: self.do("delete")),
                        ("Ctrl+N", lambda: self.do("new")), ("Ctrl+R", lambda: self.do("resize")),
                        ("Ctrl+C", lambda: self.do("copy")), ("Ctrl+V", lambda: self.do("paste")),
                        ("Ctrl+Z", self.undo_last), ("Ctrl+Return", self.apply_queue),
                        ("Alt+Return", lambda: self.do("props")), ("Ctrl+Q", self.close),
                        ("Ctrl+L", lambda: self.go("console"))):
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.triggered.connect(fn)
            self.addAction(a)

    def go(self, key):
        idx = {"main": 0, "lvm": 1, "fstab": 2, "console": 3, "diag": 4, "btrfs": 5, "raid": 6, "recover": 7}[key]
        if key == "recover":
            self.refresh_recover()
        if key == "btrfs":
            self.bt_refresh()
        if key == "raid":
            self.refresh_raid()
        if key == "diag":
            self.run_diag()
        if key == "fstab" and self.fs_text == "" and not self.fs_entries:
            self.load_fstab()
        if key == "lvm":
            self.refresh_lvm()
        self.pages.setCurrentIndex(idx)
        self.head_tools.setCurrentIndex(idx)
        # na página de discos a barra de ações é larga: o título fica só na barra lateral
        self.page_title.setText(self.nav[key].property("full") or "")
        self.page_title.setVisible(key != "main")
        QTimer.singleShot(0, self._fit_bars)
        if hasattr(self, "dep_banner"):
            self._update_dep_banner()
        for k, b in self.nav.items():
            b.setProperty("active", k == key)
            b.style().unpolish(b)
            b.style().polish(b)
        self._nav_hl.follow(self.nav[key])

    def log(self, s: str):
        self.console.appendPlainText(s)
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(s + "\n")
        except OSError:
            pass

    # ============================================================ autenticação
    def authenticate(self):
        if B.ROOT.alive:
            self._update_auth()
            return
        self.auth_btn.setText("Aguardando senha…")
        self.auth_btn.setEnabled(False)
        self._start_thread(B.ROOT.start, on_done=self._auth_done)

    def _auth_done(self, res):
        self.auth_btn.setEnabled(True)
        if isinstance(res, Exception):
            self.log(f"[auth] {res}")
            self.status_lbl.setText(str(res))
        else:
            self.log(f"[auth] Sessão de administrador iniciada (ajudante {B.ROOT.mode}).")
        self._update_auth()
        self.refresh()
        self.run_diag()

    def _update_auth(self):
        ok = B.ROOT.alive
        full = "Administrador" if ok else "Somente leitura"
        self.auth_btn.setProperty("full", full)
        self.auth_btn.setText("" if self._side_collapsed else full)
        self.auth_btn.setIcon(ICONS.icon("unlock" if ok else "lock", T.POSITIVE if ok else T.NEUTRAL,
                                         T.POSITIVE if ok else T.NEUTRAL))
        self.auth_btn.setToolTip(f"Sessão de administrador ativa ({B.ROOT.mode})" if ok else
                                 "Clique para se autenticar como administrador")
        ANIM.set_visible(self.banner, not ok)
        self._update_actions()

    def need_root(self) -> bool:
        if B.ROOT.alive:
            return True
        D.message(self, "Administrador necessário",
                  "Esta operação exige privilégios de administrador. Digite sua senha na janela que vai abrir.", "warn")
        self.authenticate()
        return False

    # ============================================================ dados
    def _signature(self):
        out = []
        for f in ("/proc/partitions", "/proc/mounts", "/proc/swaps"):
            try:
                with open(f) as fh:
                    out.append(fh.read())
            except Exception:
                pass
        return hash(tuple(out))

    def _poll(self):
        if self.busy:
            return
        s = self._signature()
        if s != self._sig:
            self.refresh()

    def refresh(self, sync: bool = False):
        """Relê os discos. Por padrão em segundo plano, para a janela não travar com discos lentos;
        pedidos feitos durante uma leitura são agrupados numa nova leitura ao final."""
        if self.busy:
            return
        self._sig = self._signature()
        if sync:
            try:
                self.real = B.scan(self.show_loop)
            except Exception as e:
                self.log(f"[scan] erro: {e}")
                self.real = []
            self.rebuild()
            return
        if getattr(self, "_scanning", False):
            self._rescan = True
            return
        self._scanning, self._rescan = True, False
        if not self.real:
            self.status_lbl.setText("Lendo discos…")

        def done(res):
            self._scanning = False
            if isinstance(res, Exception):
                self.log(f"[scan] erro: {res}")
            else:
                self.real = res
            if not self.busy:
                self.rebuild()
            if self._rescan:
                self.refresh()

        self._start_thread(B.scan, self.show_loop, on_done=done)

    def _clear_grid(self, g):
        while g.count():
            it = g.takeAt(0)
            w = it.widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    # ============================================================ execução imediata
    def run_plan(self, title, steps, danger=False, skip_confirm=False, stop=None, subtitle=None):
        if not steps:
            return False
        if not skip_confirm:
            if not D.PlanDialog(self, title, steps, danger).exec():
                return False
        self.busy = True
        self.log(f"\n===== {title} · {datetime.datetime.now():%d/%m/%Y %H:%M:%S} =====")
        pd = D.ProgressDialog(self, title, steps, self.log, stop=stop, subtitle=subtitle)
        pd.exec()
        self.busy = False
        self.refresh()
        if self.pages.currentIndex() == 1:
            self.refresh_lvm()
        return pd.ok_result

    def _start_thread(self, fn, *a, on_done):
        th = FuncThread(fn, *a)
        th.result.connect(on_done)
        th.finished.connect(lambda: self._threads.remove(th) if th in self._threads else None)
        th.finished.connect(th.deleteLater)
        self._threads.append(th)
        th.start()
        return th

    def _set_busy(self, busy: bool, msg: str = ""):
        self.busy = busy
        if msg:
            self.status_lbl.setText(msg)
        self._update_actions()
        for i in range(self.side_btns.count()):
            w = self.side_btns.itemAt(i).widget()
            if w:
                w.setEnabled(not busy and bool(w.property("action")) and self._enabled(w.property("action")))
        self.side_main.setEnabled(not busy and self._enabled(self._main_action or ""))

    def _user_call(self, fn, *a, title="DiskScope", done_msg=""):
        if self.busy:
            return
        self._set_busy(True, "Executando…")

        def fin(res):
            self._set_busy(False)
            if isinstance(res, B.BusyError):
                self._handle_busy(fn, a, str(res))
                return
            if isinstance(res, Exception):
                rc, out = 1, str(res)
            else:
                rc, out = res
            self.log(f"[{title.lower()}] {out}")
            if rc != 0:
                D.message(self, title, out.strip() or "A operação falhou.", "error")
            else:
                last = out.strip().splitlines()[-1] if out.strip() else ""
                self.status_lbl.setText(done_msg or last)
            self.refresh()
            if self.pages.currentIndex() == 1:
                self.refresh_lvm()

        self._start_thread(fn, *a, on_done=fin)

    def _handle_busy(self, fn, args, mp):
        procs = B.busy_processes(mp)
        self.log(f"[desmontar] {mp} ocupado\n{procs}")
        r = D.ask(self, "Volume em uso",
                  f"Não foi possível desmontar {mp} porque há programas usando arquivos dele "
                  "(um terminal aberto na pasta, o gerenciador de arquivos, um vídeo tocando…).\n\n"
                  "Feche esses programas e tente de novo, ou force a desmontagem: ela tira o volume da árvore "
                  "agora e conclui quando os programas soltarem os arquivos.",
                  [("CANCELAR", "cancel", None), ("TENTAR DE NOVO", "blue", "retry"),
                   ("FORÇAR DESMONTAGEM", "danger", "lazy")],
                  "warn", detail=("Processos usando o volume:\n" + procs) if procs else "")
        if r == "retry":
            self._user_call(fn, *args, title="Desmontar")
        elif r == "lazy" and fn is B.unmount and self.need_root():
            p = args[0]
            path = args[2] if len(args) > 2 else None
            self._user_call(B.unmount, p, True, path, title="Desmontar")

    # ============================================================ outros
    def _integrate(self, install: bool):
        if not self.need_root():
            return
        rc, out = B.ROOT.integrate(install)
        self.log(f"[integração] {out}")
        D.message(self, "Integração com o sistema", out or ("Concluído." if rc == 0 else "Falhou."),
                  "ok" if rc == 0 else "error")

    # ============================================================ layout adaptável
    def register_bar(self, frame, buttons):
        """Barra de ferramentas que vira “só ícones” quando a janela fica estreita."""
        for b in buttons:
            if b.property("full") is None:
                b.setProperty("full", b.text())
        self._bars.append((frame, list(buttons)))
        for b in buttons:
            self._tool_text(b)

    def _tool_text(self, b, text=None):
        if text is not None:
            b.setProperty("full", text)
        full = b.property("full") or b.text()
        compact = bool(b.property("compact_mode")) or (bool(b.property("mid_mode")) and not b.property("prio"))
        key, label = ICONS.split_glyph(full)
        if key:
            b.setIcon(ICONS.icon(key))
            b.setIconSize(QSize(18, 18))
            b.setText("" if compact else label)
            b.setToolTip(label if compact else "")
            return
        icon = full.split(" ", 1)[0] if " " in full else full
        b.setText(icon if compact else full)
        b.setToolTip(full if compact else "")

    def _fit_bars(self):
        for frame, bar in self._bars:
            if not bar:
                continue
            fm = bar[0].fontMetrics()
            seps = sum(1 for c in frame.children() if isinstance(c, QFrame) and c.width() <= 2)

            def wid(b, labels=True):
                key, label = ICONS.split_glyph(b.property("full") or "")
                # ícone 18 + preenchimento 18 + borda 2 + espaçamento; texto + 4 entre ícone e texto
                return (fm.horizontalAdvance(label) + 4 if labels else 0) + (22 if key else 0) + 22

            extra = 14 * seps + 30
            for c in frame.children():
                if isinstance(c, QPushButton) and c not in bar and c.isVisible():
                    extra += c.sizeHint().width() + 6
            full_need = sum(wid(b) for b in bar) + extra
            mid_need = sum(wid(b, bool(b.property("prio"))) for b in bar) + extra
            avail = frame.width()
            has_prio = any(b.property("prio") for b in bar)
            compact = avail > 0 and (full_need > avail and (not has_prio or mid_need > avail))
            mid = avail > 0 and has_prio and not compact and full_need > avail
            for b in bar:
                if bool(b.property("compact_mode")) != compact or bool(b.property("mid_mode")) != mid \
                        or b.text() == "":
                    b.setProperty("compact_mode", compact)
                    b.setProperty("mid_mode", mid)
                    self._tool_text(b)
        collapse = self.width() < 1000 if self._side_user is None else self._side_user
        if collapse != self._side_collapsed:
            self._set_side_collapsed(collapse)

    def _set_side_collapsed(self, collapse: bool):
        """Recolhe (só ícones) ou expande a barra lateral, com animação da largura."""
        self._side_collapsed = collapse
        texts = list(self.nav.values()) + [self.auth_btn]

        def labels(show):
            for b in texts:
                full = b.property("full") or ""
                b.setText(full if show else "")
                b.setToolTip("" if show else full) if b is not self.auth_btn else None
            for hl in self._side_heads:      # o título some, mas o espaço fica (nada pula)
                hl.setText(hl.property("full") if show else "")
            self._title_lbl.setVisible(show)
            self._logo_lbl.setVisible(show)
            self._side_head_lay.setContentsMargins(*((12, 0, 7, 0) if show else (9, 0, 9, 0)))
            self._update_auth()

        if not collapse:
            labels(True)
        def anim_end():
            # ao recolher, os textos somem só quando a barra chega à largura mínima
            if collapse and self._sidebar.width() <= SIDE_W_MIN:
                labels(False)
        ANIM.animate_width(self._sidebar, SIDE_W_MIN if collapse else SIDE_W, on_step=anim_end)
        if collapse and not ANIM.enabled():
            labels(False)

    def resizeEvent(self, ev):  # noqa: N802
        super().resizeEvent(ev)
        self._fit_bars()

    def showEvent(self, ev):  # noqa: N802
        super().showEvent(ev)
        self._fit_bars()

    def show_about(self):
        D.AboutDialog(self, VERSION).exec()

    def closeEvent(self, ev):
        if self.queue and D.ask(self, "Sair", f"Há {len(self.queue)} operação(ões) pendente(s) que não foram "
                                "aplicadas. Sair e descartá-las?",
                                [("CANCELAR", "cancel", None), ("SAIR", "danger", True)], "warn") is None:
            ev.ignore()
            return
        if self.fs_dirty and D.ask(self, "Sair", "As alterações no /etc/fstab não foram salvas. Sair mesmo assim?",
                                   [("CANCELAR", "cancel", None), ("SAIR", "danger", True)], "warn") is None:
            ev.ignore()
            return
        if getattr(self, "bt_part", None):
            B.btrfs_close(self.bt_part)
        B.ROOT.close()
        super().closeEvent(ev)


def main():
    import argparse
    ap = argparse.ArgumentParser(prog="diskscope")
    ap.add_argument("--loop", action="store_true", help="mostrar dispositivos loop")
    ap.add_argument("--no-auth", action="store_true", help="não pedir senha ao iniciar")
    ap.add_argument("--screenshot", help=argparse.SUPPRESS)
    args = ap.parse_args()
    QApplication.setApplicationName("DiskScope")
    SKUI.APP_NAME = "DiskScope"
    QApplication.setDesktopFileName("diskscope")
    app = QApplication(sys.argv)
    T.setup_app(app)
    T.patch_texts()
    w = MainWindow(show_loop=args.loop, auth=not args.no_auth)
    w.show()
    if args.screenshot:
        def snap():
            w.grab().save(args.screenshot)
            app.quit()
        QTimer.singleShot(2500, snap)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
