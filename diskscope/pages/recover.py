"""Página Recuperar: arquivos apagados (estilo Recuva), busca profunda por assinatura (PhotoRec)
e partições perdidas (estilo DiskGenius/TestDisk)."""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QComboBox,
                               QStackedWidget, QFrame, QCheckBox, QLineEdit, QRadioButton, QFileDialog,
                               QHeaderView, QGridLayout, QTreeWidgetItemIterator)
from scopekit.ui import Tree

from .. import backend as B
from .. import recovery as R
from .. import dialogs as D
from .. import theme as T
from scopekit import icons as ICONS
from scopekit.ui import EmptyState, FlowLayout


class ModeCard(QFrame):
    """Cartão clicável de escolha de modo (ícone, título e descrição)."""
    clicked = Signal()

    def __init__(self, icon, title, text):
        super().__init__()
        self.setObjectName("ModeCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("selected", False)
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 12, 14, 12)
        h.setSpacing(12)
        self.icon_key = icon
        self.ic = QLabel()
        self.ic.setFixedSize(40, 40)
        self.ic.setAlignment(Qt.AlignCenter)
        h.addWidget(self.ic, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(3)
        self.t = QLabel(title)
        f = self.t.font()
        f.setPointSizeF(T.FONT_PT + 1)
        f.setBold(True)
        self.t.setFont(f)
        self.d = QLabel(text)
        self.d.setWordWrap(True)
        self.d.setProperty("muted", True)
        v.addWidget(self.t)
        v.addWidget(self.d)
        h.addLayout(v, 1)
        self.set_selected(False)

    def set_selected(self, on):
        self.setProperty("selected", on)
        self.ic.setPixmap(ICONS.pixmap(self.icon_key, "#ffffff" if on else T.ACCENT, 28))
        self.ic.setStyleSheet("border-radius:6px; background:%s" % (T.ACCENT if on else T.tint(T.ACCENT, 0.16)))
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class StateDot(QWidget):
    def __init__(self, color):
        super().__init__()
        self.c = color
        self.setFixedSize(10, 10)

    def paintEvent(self, e):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.c))
        p.drawEllipse(1, 1, 8, 8)


class SizeItem(QTreeWidgetItem):
    """Ordena as colunas de tamanho pelo valor em bytes."""

    def __lt__(self, other):
        col = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(col, Qt.UserRole + 1), other.data(col, Qt.UserRole + 1)
        if a is not None and b is not None:
            return a < b
        return self.text(col).lower() < other.text(col).lower()


STATE_COLOR = {"ok": T.GREEN, "warn": T.NEUTRAL, "bad": T.NEGATIVE}


class RecoverPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    # ================================================================== construção
    def _build_recover_page(self):
        self.rc_files: list = []
        self.rc_source = None          # (dev, offset, rótulo, caminho de bloqueio)
        self.rc_lost: list = []
        self.rc_cat = "Todos"
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(14, 12, 14, 8)
        v.setSpacing(10)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        self.rc_cards = {
            "files": ModeCard("restore", "Arquivos apagados",
                              "Recupera arquivos excluídos com o nome e a pasta originais (NTFS, FAT32, exFAT)."),
            "carve": ModeCard("smart", "Busca profunda",
                              "Procura fotos, vídeos e documentos pela assinatura, em qualquer sistema de arquivos — "
                              "mesmo depois de formatar."),
            "lost": ModeCard("disk", "Partições perdidas",
                             "Encontra partições excluídas ou de tabela apagada e as coloca de volta, com os dados."),
        }
        for k, c in self.rc_cards.items():
            c.clicked.connect(lambda k=k: self._rc_mode(k))
            cards.addWidget(c, 1)
        v.addLayout(cards)
        # aviso de dependências → Diagnóstico
        self.rc_dep = QFrame()
        self.rc_dep.setProperty("msg", "warning")
        dh = QHBoxLayout(self.rc_dep)
        dh.setContentsMargins(12, 6, 8, 6)
        self.rc_dep_lbl = QLabel("")
        self.rc_dep_lbl.setWordWrap(True)
        self.rc_dep_lbl.setTextFormat(Qt.RichText)
        dh.addWidget(self.rc_dep_lbl, 1)
        dh.addWidget(D.btn("IR PARA DIAGNÓSTICO", "blue", lambda: self.go("diag")))
        v.addWidget(self.rc_dep)
        self.rc_stack = QStackedWidget()
        self.rc_stack.addWidget(self._rc_files_page())
        self.rc_stack.addWidget(self._rc_carve_page())
        self.rc_stack.addWidget(self._rc_lost_page())
        v.addWidget(self.rc_stack, 1)
        tip = QLabel("Dica: pare de usar o disco assim que perceber a perda — cada arquivo novo gravado nele pode "
                     "ocupar o espaço dos apagados. Salve sempre os arquivos recuperados em OUTRO disco.")
        tip.setWordWrap(True)
        tip.setProperty("muted", True)
        v.addWidget(tip)
        self._rc_mode("files")
        return w

    def _rc_row(self):
        h = QHBoxLayout()
        h.setSpacing(8)
        return h

    def _rc_files_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        h = self._rc_row()
        h.addWidget(QLabel("Local:"))
        self.rc_part = QComboBox()
        self.rc_part.setMinimumWidth(320)
        self.rc_part.currentIndexChanged.connect(self._rc_part_changed)
        h.addWidget(self.rc_part, 1)
        self.rc_all = QCheckBox("Mostrar também arquivos existentes")
        h.addWidget(self.rc_all)
        self.rc_scan_btn = D.btn("VERIFICAR", "blue", self.rc_scan)
        ICONS.decorate(self.rc_scan_btn)
        self.rc_scan_btn.setIcon(ICONS.icon("smart", T.TEXT, T.TEXT))
        self.rc_scan_btn.setMinimumWidth(130)
        h.addWidget(self.rc_scan_btn)
        v.addLayout(h)
        self.rc_part_note = QLabel("")
        self.rc_part_note.setWordWrap(True)
        self.rc_part_note.setStyleSheet(f"color:{T.NEUTRAL}")
        v.addWidget(self.rc_part_note)
        # filtros
        fw = QWidget()
        self.rc_filters = FlowLayout(fw, spacing=6)
        self.rc_filters.setContentsMargins(0, 0, 0, 0)
        self.rc_cat_btns = {}
        for c in ["Todos"] + list(R.CATEGORIES) + ["Outros"]:
            b = D.btn(c, "filter", lambda _=False, c=c: self._rc_set_cat(c))
            b.setCheckable(True)
            self.rc_cat_btns[c] = b
            self.rc_filters.addWidget(b)
        fh = QHBoxLayout()
        fh.addWidget(fw, 1)
        self.rc_search = QLineEdit()
        self.rc_search.setPlaceholderText("Procurar por nome…")
        self.rc_search.setClearButtonEnabled(True)
        self.rc_search.setMinimumWidth(200)
        self.rc_search.setMaximumWidth(280)
        self.rc_search.textChanged.connect(lambda _: self._rc_apply_filter())
        fh.addWidget(self.rc_search)
        self.rc_hide_bad = QCheckBox("Ocultar vazios e sobrescritos")
        self.rc_hide_bad.setChecked(True)
        self.rc_hide_bad.toggled.connect(lambda _: self._rc_apply_filter())
        fh.addWidget(self.rc_hide_bad)
        v.addLayout(fh)
        t = self.rc_tree = Tree()
        t.setHeaderLabels(["NOME", "PASTA", "TAMANHO", "MODIFICADO", "ESTADO"])
        t.setRootIsDecorated(False)
        t.setAlternatingRowColors(True)
        t.setSortingEnabled(True)
        t.setUniformRowHeights(True)
        hd = t.header()
        hd.setSectionResizeMode(0, QHeaderView.Interactive)
        hd.resizeSection(0, 300)
        hd.resizeSection(1, 280)
        hd.resizeSection(2, 100)
        hd.resizeSection(3, 150)
        t.itemChanged.connect(lambda *_: self._rc_update_sel())
        self.rc_empty = EmptyState(t, "Escolha um local e clique em “Verificar”",
                                   "O DiskScope só lê o disco durante a verificação — nada é alterado.", "restore")
        v.addWidget(t, 1)
        b = QHBoxLayout()
        b.addWidget(D.btn("MARCAR TODOS", "cancel", lambda: self._rc_check_all(True)))
        b.addWidget(D.btn("DESMARCAR", "cancel", lambda: self._rc_check_all(False)))
        self.rc_sel_lbl = QLabel("")
        self.rc_sel_lbl.setProperty("muted", True)
        b.addSpacing(10)
        b.addWidget(self.rc_sel_lbl, 1)
        self.rc_tree_chk = QCheckBox("Manter as pastas")
        self.rc_tree_chk.setChecked(True)
        b.addWidget(self.rc_tree_chk)
        self.rc_go = D.btn("RECUPERAR…", "green", self.rc_recover)
        self.rc_go.setIcon(ICONS.icon("restore", T.TEXT, T.TEXT))
        self.rc_go.setMinimumWidth(160)
        b.addWidget(self.rc_go)
        v.addLayout(b)
        self._rc_set_cat("Todos")
        return w

    def _rc_carve_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(10)
        g.addWidget(QLabel("Procurar em:"), 0, 0)
        self.cv_src = QComboBox()
        self.cv_src.currentIndexChanged.connect(self._cv_src_changed)
        g.addWidget(self.cv_src, 0, 1, 1, 2)
        g.addWidget(QLabel("Salvar em:"), 1, 0)
        self.cv_dest = QLineEdit()
        self.cv_dest.setPlaceholderText("Pasta em outro disco (pendrive, HD externo…)")
        self.cv_dest.textChanged.connect(lambda _: self._cv_check())
        g.addWidget(self.cv_dest, 1, 1)
        g.addWidget(D.btn("ESCOLHER…", "cancel", self._cv_pick), 1, 2)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        cap = QLabel("Tipos de arquivo")
        cap.setProperty("h2", True)
        v.addWidget(cap)
        tw = QWidget()
        tl = FlowLayout(tw, spacing=16)
        tl.setContentsMargins(0, 0, 0, 0)
        self.cv_types = {}
        for name, exts in R.CARVE_GROUPS.items():
            c = QCheckBox(f"{name}  ({', '.join(e for e in exts if e not in ('riff', 'raw'))})")
            c.setChecked(name in ("Imagens", "Vídeos", "Documentos"))
            c.toggled.connect(lambda _: self._cv_check())
            self.cv_types[name] = c
            tl.addWidget(c)
        self.cv_every = QCheckBox("Todos os tipos conhecidos (mais de 400 formatos)")
        self.cv_every.toggled.connect(lambda on: [c.setEnabled(not on) for c in self.cv_types.values()])
        self.cv_every.toggled.connect(lambda _: self._cv_check())
        tl.addWidget(self.cv_every)
        v.addWidget(tw)
        self.cv_free = QCheckBox("Somente o espaço livre — encontra só o que foi apagado, sem repetir os arquivos que "
                                 "ainda existem (recomendado)")
        self.cv_free.setChecked(True)
        v.addWidget(self.cv_free)
        info = QFrame()
        info.setObjectName("DetailCard")
        il = QVBoxLayout(info)
        il.setContentsMargins(14, 10, 14, 10)
        self.cv_info = QLabel("")
        self.cv_info.setWordWrap(True)
        self.cv_info.setTextFormat(Qt.RichText)
        il.addWidget(self.cv_info)
        v.addWidget(info)
        self.cv_warn = QLabel("")
        self.cv_warn.setWordWrap(True)
        self.cv_warn.setStyleSheet(f"color:{T.NEGATIVE}")
        v.addWidget(self.cv_warn)
        v.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        self.cv_go = D.btn("INICIAR BUSCA", "green", self.cv_start)
        self.cv_go.setIcon(ICONS.icon("smart", T.TEXT, T.TEXT))
        self.cv_go.setMinimumWidth(180)
        h.addWidget(self.cv_go)
        v.addLayout(h)
        return w

    def _rc_lost_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        h = self._rc_row()
        h.addWidget(QLabel("Disco:"))
        self.lp_disk = QComboBox()
        self.lp_disk.setMinimumWidth(320)
        self.lp_disk.currentIndexChanged.connect(self._lp_disk_changed)
        h.addWidget(self.lp_disk, 1)
        self.lp_quick = QRadioButton("Busca rápida")
        self.lp_quick.setToolTip("Procura nos pontos onde as partições costumam começar. Leva segundos.")
        self.lp_deep = QRadioButton("Busca completa")
        self.lp_deep.setToolTip("Lê o disco inteiro. Encontra mais, mas pode levar horas em discos grandes.")
        self.lp_quick.setChecked(True)
        h.addWidget(self.lp_quick)
        h.addWidget(self.lp_deep)
        self.lp_btn = D.btn("PROCURAR", "blue", self.lp_scan)
        self.lp_btn.setIcon(ICONS.icon("smart", T.TEXT, T.TEXT))
        self.lp_btn.setMinimumWidth(130)
        h.addWidget(self.lp_btn)
        v.addLayout(h)
        self.lp_map_box = QVBoxLayout()
        v.addLayout(self.lp_map_box)
        t = self.lp_tree = Tree()
        t.setHeaderLabels(["PARTIÇÃO ENCONTRADA", "SISTEMA", "RÓTULO", "INÍCIO", "TAMANHO", "SITUAÇÃO"])
        t.setRootIsDecorated(False)
        t.setAlternatingRowColors(True)
        for i, wd in ((0, 230), (1, 100), (2, 160), (3, 120), (4, 110)):
            t.header().resizeSection(i, wd)
        t.itemChanged.connect(lambda *_: self._lp_update())
        t.itemSelectionChanged.connect(self._lp_update)
        self.lp_empty = EmptyState(t, "Escolha um disco e clique em “Procurar”",
                                   "A busca só lê o disco. Depois você escolhe o que recolocar na tabela ou abre os "
                                   "arquivos de uma partição encontrada sem alterar nada.", "disk")
        v.addWidget(t, 1)
        b = QHBoxLayout()
        self.lp_note = QLabel("")
        self.lp_note.setWordWrap(True)
        self.lp_note.setProperty("muted", True)
        b.addWidget(self.lp_note, 1)
        self.lp_files = D.btn("VER ARQUIVOS", "cancel", self.lp_browse)
        self.lp_files.setIcon(ICONS.icon("open"))
        b.addWidget(self.lp_files)
        self.lp_restore = D.btn("RECOLOCAR NA TABELA", "green", self.lp_do_restore)
        self.lp_restore.setIcon(ICONS.icon("restore", T.TEXT, T.TEXT))
        b.addWidget(self.lp_restore)
        v.addLayout(b)
        return w

    # ================================================================== geral
    def _rc_mode(self, key):
        self.rc_mode = key
        for k, c in self.rc_cards.items():
            c.set_selected(k == key)
        self.rc_stack.setCurrentIndex(["files", "carve", "lost"].index(key))
        self._rc_deps()

    def _rc_deps(self):
        miss = R.missing_tools(self.rc_mode)
        names = {"fls": "Sleuth Kit", "icat": "Sleuth Kit", "photorec": "PhotoRec", "testdisk": "TestDisk"}
        if miss:
            what = ", ".join(sorted({names[m] for m in miss}))
            self.rc_dep_lbl.setText(f"Para usar esta função falta instalar: <b>{what}</b>. Instale pela página "
                                    "Diagnóstico (o pacote certo para a sua distribuição é escolhido "
                                    "automaticamente).")
        self.rc_dep.setVisible(bool(miss))
        for b in (self.rc_scan_btn, self.cv_go, self.lp_btn):
            b.setProperty("deps_ok", True)
        ok = not miss
        {"files": self.rc_scan_btn, "carve": self.cv_go, "lost": self.lp_btn}[self.rc_mode].setEnabled(ok)
        if self.rc_mode == "files":
            self._rc_update_sel()
        elif self.rc_mode == "carve":
            self._cv_check()

    def refresh_recover(self):
        """Atualiza as listas de discos/partições (chamado ao abrir a página e após cada leitura)."""
        if not hasattr(self, "rc_part"):
            return
        # arquivos apagados
        cur = self.rc_part.currentData()
        self.rc_part.blockSignals(True)
        self.rc_part.clear()
        for d in self.real:
            for p in sorted(d.parts, key=lambda x: x.start):
                if p.kind == "extended":
                    continue
                sup = R.deleted_support(p.fstype)
                txt = (f"Disco {d.index} · {p.name} · {p.label or B.fs_display(p.fstype)} · {B.fs_display(p.fstype)} · "
                       f"{B.human(p.size)}")
                self.rc_part.addItem(txt, (p.path, 0, txt, p.path, p.fstype))
                if sup != "names":
                    self.rc_part.setItemData(self.rc_part.count() - 1, "Sem nomes de arquivos apagados neste "
                                             "sistema de arquivos — use a Busca profunda", Qt.ToolTipRole)
        if self.rc_source and self.rc_source[1]:
            self.rc_part.insertItem(0, self.rc_source[2], self.rc_source)
        i = self.rc_part.findData(cur) if cur else -1
        self.rc_part.setCurrentIndex(i if i >= 0 else 0)
        self.rc_part.blockSignals(False)
        self._rc_part_changed()
        # busca profunda
        cur = self.cv_src.currentData()
        self.cv_src.blockSignals(True)
        self.cv_src.clear()
        for d in self.real:
            self.cv_src.addItem(f"Disco {d.index} inteiro · {d.model or d.kind_text} · {B.human(d.size)}",
                                (d.path, None, d.path, d.size))
            for p in sorted(d.parts, key=lambda x: x.start):
                if p.kind == "extended":
                    continue
                self.cv_src.addItem(f"      {p.name} · {p.label or '—'} · {B.fs_display(p.fstype)} · {B.human(p.size)}",
                                    (p.path, p.fstype, p.path, p.size))
        i = self.cv_src.findData(cur) if cur else -1
        self.cv_src.setCurrentIndex(i if i >= 0 else min(1, self.cv_src.count() - 1))
        self.cv_src.blockSignals(False)
        self._cv_src_changed()
        # partições perdidas
        cur = self.lp_disk.currentData()
        self.lp_disk.blockSignals(True)
        self.lp_disk.clear()
        for d in self.real:
            self.lp_disk.addItem(f"Disco {d.index} · {d.path} · {d.model or d.kind_text} · {B.human(d.size)} · "
                                 f"{d.table_text}", d.path)
        i = self.lp_disk.findData(cur) if cur else -1
        self.lp_disk.setCurrentIndex(max(0, i))
        self.lp_disk.blockSignals(False)
        self._lp_disk_changed(keep=True)
        self._rc_deps()

    def _open_folder(self, path):
        env = B.clean_env()
        for k in ("LC_ALL", "LANG", "DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        try:
            subprocess.Popen(["xdg-open", path], env=env, start_new_session=True)
        except Exception as e:
            D.message(self, "Abrir pasta", str(e), "error")

    def _pick_dest(self, title, start=""):
        d = QFileDialog.getExistingDirectory(self, title, start or os.path.expanduser("~"))
        return d or ""

    def _finish_msg(self, title, text, folder):
        if folder and os.path.isdir(folder):
            if D.ask(self, title, text, [("FECHAR", "cancel", False), ("ABRIR PASTA", "green", True)], "info"):
                self._open_folder(folder)
        else:
            D.message(self, title, text, "info")

    # ================================================================== arquivos apagados
    def _rc_part_changed(self, *_):
        data = self.rc_part.currentData()
        note = ""
        if self.rc_files and data != self.rc_source:     # outro local: a lista antiga não vale mais
            self.rc_files = []
            self.rc_tree.clear()
            self._rc_count_cats()
            self.rc_empty.set_text("Escolha um local e clique em “Verificar”",
                                   "O DiskScope só lê o disco durante a verificação — nada é alterado.", "restore")
            self.rc_empty.force(None)
            self._rc_update_sel()
        if data:
            sup = R.deleted_support(data[4]) if len(data) > 4 else "names"
            if data[1]:
                note = ("Partição encontrada pela busca de partições perdidas: os arquivos são lidos direto do disco, "
                        "sem alterar a tabela.")
                self.rc_all.setChecked(True)
            elif not B.fs_key(data[4]) or B.fs_key(data[4]) == "none":
                note = ("Nenhum sistema de arquivos reconhecido nesta partição (formatada, danificada ou criptografada). "
                        "Use a Busca profunda para recuperar os arquivos pelo conteúdo, ou Partições perdidas se a "
                        "tabela foi alterada.")
            elif sup != "names":
                k = B.fs_display(data[4])
                note = (f"{k}: o sistema apaga o nome e a localização dos arquivos excluídos, então eles não aparecem "
                        "aqui. Use a Busca profunda para encontrá-los pelo conteúdo. (Arquivos existentes podem ser "
                        "listados marcando “Mostrar também arquivos existentes”.)")
        self.rc_part_note.setText(note)
        self.rc_part_note.setVisible(bool(note))

    def rc_scan(self):
        data = self.rc_part.currentData()
        if not data or not self.need_root():
            return
        dev, offset = data[0], data[1]
        deleted_only = not self.rc_all.isChecked()
        self.rc_source = data
        self.rc_tree.clear()
        self.rc_files = []
        self.rc_empty.set_text("Verificando…", "Lendo a estrutura do sistema de arquivos. Em discos grandes isso pode "
                               "levar alguns minutos.", "smart")
        self.rc_empty.force(True)
        self.rc_scan_btn.setEnabled(False)
        self.status_lbl.setText(f"Verificando {dev}…")

        def done(res):
            self.rc_scan_btn.setEnabled(True)
            self.rc_empty.force(None)
            if isinstance(res, Exception):
                self.rc_empty.set_text("Não foi possível verificar", str(res), "info")
                self.rc_empty.force(True)
                self.status_lbl.setText("")
                return
            self.rc_files = res
            self._rc_fill()
            n = sum(1 for f in res if f.deleted)
            self.status_lbl.setText(f"{n} arquivo(s) apagado(s) encontrado(s) em {dev}.")
            if not res:
                hint = ("Nenhum arquivo apagado com nome foi encontrado. Tente a Busca profunda, que procura pelo "
                        "conteúdo dos arquivos.")
                self.rc_empty.set_text("Nada encontrado", hint, "check")
        self._start_thread(R.scan_files, dev, offset, deleted_only, on_done=done)

    def _rc_fill(self):
        t = self.rc_tree
        t.setSortingEnabled(False)
        t.blockSignals(True)
        t.clear()
        for i, f in enumerate(self.rc_files):
            st, lvl = f.state
            it = SizeItem([f.name, "/" + f.folder if f.folder else "/", B.human(f.size), f.mtime[:16], st])
            it.setData(0, Qt.UserRole, i)
            it.setData(2, Qt.UserRole + 1, f.size)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Unchecked)
            it.setForeground(4, QColor(STATE_COLOR[lvl]))
            it.setToolTip(0, f.path)
            if f.deleted:
                it.setForeground(0, QColor(T.TEXT))
            else:
                it.setForeground(0, QColor(T.MUTED))
            t.addTopLevelItem(it)
        t.blockSignals(False)
        t.setSortingEnabled(True)
        t.sortByColumn(1, Qt.AscendingOrder)
        self._rc_count_cats()
        self._rc_apply_filter()

    def _rc_count_cats(self):
        counts = {"Todos": 0}
        for f in self.rc_files:
            counts["Todos"] += 1
            counts[f.category] = counts.get(f.category, 0) + 1
        for c, b in self.rc_cat_btns.items():
            n = counts.get(c, 0)
            b.setText(f"{c}  {n}" if self.rc_files else c)

    def _rc_set_cat(self, c):
        self.rc_cat = c
        for k, b in self.rc_cat_btns.items():
            b.setChecked(k == c)
        self._rc_apply_filter()

    def _rc_apply_filter(self):
        if not hasattr(self, "rc_tree"):
            return
        q = self.rc_search.text().strip().lower()
        hide_bad = self.rc_hide_bad.isChecked()
        it = QTreeWidgetItemIterator(self.rc_tree)
        shown = 0
        while it.value():
            item = it.value()
            f = self.rc_files[item.data(0, Qt.UserRole)]
            vis = (self.rc_cat == "Todos" or f.category == self.rc_cat) and (not q or q in f.path.lower()) and \
                not (hide_bad and f.state[1] in ("bad", "warn"))
            item.setHidden(not vis)
            shown += vis
            it += 1
        if self.rc_files and shown == 0:
            self.rc_empty.set_text("Nenhum arquivo neste filtro", "Mude a categoria ou o texto da busca.", "info")
            self.rc_empty.force(True)
        elif self.rc_files:
            self.rc_empty.force(None)
        self._rc_update_sel()

    def _rc_checked(self):
        out = []
        it = QTreeWidgetItemIterator(self.rc_tree)
        while it.value():
            item = it.value()
            if item.checkState(0) == Qt.Checked and not item.isHidden():
                out.append(self.rc_files[item.data(0, Qt.UserRole)])
            it += 1
        return out

    def _rc_check_all(self, on):
        self.rc_tree.blockSignals(True)
        it = QTreeWidgetItemIterator(self.rc_tree)
        while it.value():
            if not it.value().isHidden():
                it.value().setCheckState(0, Qt.Checked if on else Qt.Unchecked)
            it += 1
        self.rc_tree.blockSignals(False)
        self._rc_update_sel()

    def _rc_update_sel(self):
        if not hasattr(self, "rc_go"):
            return
        sel = self._rc_checked()
        size = sum(f.size for f in sel)
        self.rc_sel_lbl.setText(f"{len(sel)} selecionado(s) · {B.human(size)}" if sel else
                                ("Marque os arquivos que deseja recuperar." if self.rc_files else ""))
        self.rc_go.setEnabled(bool(sel) and not R.missing_tools("files"))

    def rc_recover(self):
        sel = self._rc_checked()
        if not sel or not self.rc_source or not self.need_root():
            return
        dev, offset, block = self.rc_source[0], self.rc_source[1], self.rc_source[3]
        dest = self._pick_dest(f"Salvar {len(sel)} arquivo(s) recuperado(s) em…")
        if not dest:
            return
        prob = R.dest_problem(dest, [block])
        if prob:
            D.message(self, "Escolha outro destino", prob, "warn")
            return
        stop = R.new_stop()
        bad = sum(1 for f in sel if f.state[1] == "bad")
        steps = [B.Step(f"Recuperar {len(sel)} arquivo(s) ({B.human(sum(f.size for f in sel))}) para {dest}",
                        lambda ctx: R.recover_files(ctx, dev, sel, dest, offset, stop, self.rc_tree_chk.isChecked()))]
        try:
            ok = self.run_plan("Recuperar arquivos", steps, skip_confirm=True, stop=lambda: R.request_stop(stop),
                               subtitle="Lendo da origem e gravando no destino — a origem não é alterada.")
        finally:
            R.clear_stop(stop)
        msg = (f"Os arquivos foram salvos em {dest}." if ok else "A recuperação terminou com falhas; veja o registro.")
        if bad:
            msg += f" {bad} arquivo(s) estavam marcados como sobrescritos e podem vir corrompidos."
        self._finish_msg("Recuperar arquivos", msg, dest)

    # ================================================================== busca profunda
    def _cv_src_changed(self, *_):
        d = self.cv_src.currentData()
        whole = bool(d) and d[1] is None
        known = bool(d) and not whole and B.fs_key(d[1]) in ("ext2", "ext3", "ext4", "ntfs", "vfat", "exfat")
        self.cv_free.setEnabled(known)
        if not known:
            self.cv_free.setChecked(False)
        elif not self.cv_free.isChecked():
            self.cv_free.setChecked(True)
        self._cv_check()

    def _cv_pick(self):
        p = self._pick_dest("Pasta onde salvar os arquivos encontrados", self.cv_dest.text())
        if p:
            self.cv_dest.setText(p)

    def _cv_groups(self):
        return [] if self.cv_every.isChecked() else [k for k, c in self.cv_types.items() if c.isChecked()]

    def _cv_check(self):
        if not hasattr(self, "cv_go"):
            return
        d = self.cv_src.currentData()
        size = d[3] if d else 0
        hdd = 120 * 1024 ** 2
        mins = size / hdd / 60 if size else 0
        est = (f"cerca de {mins / 60:.1f} h" if mins > 90 else f"cerca de {max(1, round(mins))} min") if size else "—"
        self.cv_info.setText(
            f"<b>Como funciona:</b> o PhotoRec lê o disco do começo ao fim procurando o início de cada tipo de arquivo. "
            f"Funciona mesmo com o disco formatado ou com a tabela de partições apagada, mas os nomes originais se "
            f"perdem (os arquivos voltam como <i>f1234567.jpg</i>, separados em pastas).<br><br>"
            f"<b>Tempo estimado:</b> {est} para {B.human(size)} num HD (SSDs e pendrives podem ser mais rápidos). "
            f"Você pode parar a qualquer momento e ficar com o que já foi encontrado.")
        warn = ""
        dest = self.cv_dest.text().strip()
        if dest and d:
            warn = R.dest_problem(dest, [d[2]]) or ""
        self.cv_warn.setText(warn)
        ok = bool(d) and bool(dest) and not warn and (self.cv_every.isChecked() or bool(self._cv_groups())) and \
            not R.missing_tools("carve")
        self.cv_go.setEnabled(ok)

    def cv_start(self):
        d = self.cv_src.currentData()
        dest = self.cv_dest.text().strip()
        if not d or not dest or not self.need_root():
            return
        prob = R.dest_problem(dest, [d[2]])
        if prob:
            D.message(self, "Escolha outro destino", prob, "warn")
            return
        stop = R.new_stop()
        groups, free = self._cv_groups(), self.cv_free.isChecked() and self.cv_free.isEnabled()
        res = {}

        def step(ctx):
            rc, base = R.carve(ctx, d[0], dest, groups, free, stop)
            res["base"] = base
            return rc
        what = "todos os tipos" if not groups else ", ".join(groups).lower()
        steps = [B.Step(f"Procurar {what} em {d[0]}" + (" (só espaço livre)" if free else ""), step)]
        try:
            self.run_plan("Busca profunda", steps, skip_confirm=True, stop=lambda: R.request_stop(stop),
                          subtitle="Lendo o disco inteiro — pode levar bastante tempo. “Parar” mantém o que já foi achado.")
        finally:
            R.clear_stop(stop)
        dirs = R.carve_results(res.get("base", ""))
        n = 0
        for dd in dirs:
            try:
                n += sum(1 for x in os.listdir(dd) if x != "report.xml")
            except OSError:
                pass
        if n:
            self._finish_msg("Busca profunda", f"{n} arquivo(s) recuperado(s) em {len(dirs)} pasta(s) dentro de "
                             f"{dest}.", dirs[0] if len(dirs) == 1 else dest)
        else:
            D.message(self, "Busca profunda", "Nenhum arquivo dos tipos escolhidos foi encontrado.", "info")

    # ================================================================== partições perdidas
    def _lp_disk(self):
        return next((d for d in self.real if d.path == self.lp_disk.currentData()), None)

    def _lp_disk_changed(self, *_, keep=False):
        d = self._lp_disk()
        self._clear_grid(self.lp_map_box)
        if d:
            from ..widgets import DiskMap
            m = DiskMap(d)
            m.editable = False
            self.lp_map_box.addWidget(m)
        if not keep or not d or not self.rc_lost or getattr(self, "_lp_for", None) != (d.path if d else None):
            self.rc_lost = []
            self.lp_tree.clear()
            self.lp_empty.set_text("Escolha um disco e clique em “Procurar”",
                                   "A busca só lê o disco. Depois você escolhe o que recolocar na tabela ou abre os "
                                   "arquivos de uma partição encontrada sem alterar nada.", "disk")
        self._lp_update()

    def lp_scan(self):
        d = self._lp_disk()
        if not d or not self.need_root():
            return
        deep = self.lp_deep.isChecked()
        stop = R.new_stop()
        res = {}

        def step(ctx):
            res["found"] = R.scan_lost(ctx, d, deep, stop)
            ctx.log(f"{len(res['found'])} partição(ões) encontrada(s).")
            return 0
        if deep:
            ok = self.run_plan("Procurar partições perdidas", [B.Step(f"Busca completa em {d.path}", step)],
                               skip_confirm=True, stop=lambda: R.request_stop(stop),
                               subtitle="Lendo o disco inteiro — somente leitura, nada é alterado.")
        else:
            QGuiApp = __import__("PySide6.QtGui", fromlist=["QGuiApplication"]).QGuiApplication
            QGuiApp.setOverrideCursor(Qt.WaitCursor)
            try:
                logs = []
                ok = step(B.StepContext(logs.append)) == 0
            except Exception as e:
                ok = False
                D.message(self, "Partições perdidas", str(e), "error")
            finally:
                QGuiApp.restoreOverrideCursor()
        R.clear_stop(stop)
        if not ok and "found" not in res:
            return
        self.rc_lost = res.get("found", [])
        self._lp_for = d.path
        self._lp_fill()

    def _lp_fill(self):
        d = self._lp_disk()
        t = self.lp_tree
        t.blockSignals(True)
        t.clear()
        for i, lp in enumerate(self.rc_lost):
            if lp.exists:
                sit, col = "Já está na tabela", T.MUTED
            else:
                o = R.restore_overlaps(d, lp)
                sit, col = (f"Sobrepõe {o}", T.NEUTRAL) if o else ("Perdida — pode ser recolocada", T.GREEN)
            it = QTreeWidgetItem([f"Partição em {B.human(lp.start * d.ss)}", lp.fs or lp.kind, lp.label or "—",
                                  f"setor {lp.start:,}".replace(",", "."), B.human(lp.size(d.ss)), sit])
            it.setData(0, Qt.UserRole, i)
            it.setForeground(5, QColor(col))
            it.setToolTip(0, lp.note)
            if not lp.exists and col == T.GREEN:
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(0, Qt.Checked)
            t.addTopLevelItem(it)
        t.blockSignals(False)
        if not self.rc_lost:
            self.lp_empty.set_text("Nenhuma partição encontrada",
                                   "Tente a Busca completa. Se o disco foi formatado por cima, use a Busca profunda "
                                   "para recuperar os arquivos pelo conteúdo.", "check")
        elif t.topLevelItemCount():
            t.setCurrentItem(t.topLevelItem(0))
        self._lp_update()

    def _lp_checked(self):
        out = []
        for i in range(self.lp_tree.topLevelItemCount()):
            it = self.lp_tree.topLevelItem(i)
            if it.flags() & Qt.ItemIsUserCheckable and it.checkState(0) == Qt.Checked:
                out.append(self.rc_lost[it.data(0, Qt.UserRole)])
        return out

    def _lp_update(self):
        if not hasattr(self, "lp_restore"):
            return
        sel = self._lp_checked()
        cur = self.lp_tree.currentItem()
        self.lp_restore.setEnabled(bool(sel))
        lp = self.rc_lost[cur.data(0, Qt.UserRole)] if cur and self.rc_lost else None
        self.lp_files.setEnabled(bool(lp) and lp.fskey in ("ntfs", "vfat", "exfat", "ext2", "ext3", "ext4")
                                 and not R.missing_tools("files"))
        n_lost = sum(1 for p in self.rc_lost if not p.exists)
        self.lp_note.setText("" if not self.rc_lost else
                             f"{len(self.rc_lost)} encontrada(s), {n_lost} fora da tabela atual. “Ver arquivos” "
                             "mostra o conteúdo da partição selecionada sem alterar o disco.")

    def lp_browse(self):
        cur = self.lp_tree.currentItem()
        d = self._lp_disk()
        if not cur or not d:
            return
        lp = self.rc_lost[cur.data(0, Qt.UserRole)]
        if lp.exists:
            part = next((p for p in d.parts if abs(p.start // d.ss - lp.start) <= 8), None)
            if part:
                txt = (f"Disco {d.index} · {part.name} · {part.label or B.fs_display(part.fstype)} · "
                       f"{B.fs_display(part.fstype)} · {B.human(part.size)}")
                self.rc_source = (part.path, 0, txt, part.path, part.fstype)
        else:
            txt = f"Partição encontrada em Disco {d.index} · {lp.fs} {lp.label} · {B.human(lp.size(d.ss))}"
            self.rc_source = (d.path, lp.start, txt, d.path, lp.fskey)
        self._rc_mode("files")
        self.refresh_recover()
        i = self.rc_part.findData(self.rc_source)
        if i >= 0:
            self.rc_part.setCurrentIndex(i)
        self.rc_all.setChecked(True)
        self.rc_scan()

    def lp_do_restore(self):
        d = self._lp_disk()
        sel = self._lp_checked()
        if not d or not sel or not self.need_root():
            return
        try:
            steps = R.plan_restore(d, sel)
        except ValueError as e:
            D.message(self, "Recolocar partições", str(e), "warn")
            return
        if self.run_plan("Recolocar partições na tabela", steps, danger=True):
            D.message(self, "Recolocar partições", f"{len(sel)} partição(ões) de volta em {d.path}. Abra a aba "
                      "Discos para montar e conferir os arquivos.", "info")
            self.rc_lost = []
            self.lp_tree.clear()
