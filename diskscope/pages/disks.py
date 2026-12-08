"""Página DISCOS: árvore de volumes, mapa, painel lateral, fila de operações e ações."""
from __future__ import annotations

import datetime
import os
import subprocess

from PySide6.QtCore import Qt, QTimer, QEvent
from PySide6.QtGui import QGuiApplication, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QScrollArea, QFrame, QMenu, QGridLayout, QSizePolicy,
                               QListWidget, QListWidgetItem, QLayout)
from scopekit.ui import Tree

from .. import backend as B
from .. import theme as T
from .. import dialogs as D
from scopekit.ui import FlowLayout
from scopekit import icons as ICONS
from PySide6.QtCore import QSize
from ..app_common import IMMEDIATE, ColorDot, caption
from ..widgets import DiskMap, UsageBar, seg_key, seg_title, seg_status, seg_color


MAIN_ICON = {"open": "open", "mount": "mount", "mountin": "mount", "unlock": "unlock", "lock": "lock",
             "swapon": "power", "swapoff": "power", "new": "new", "table": "table", "undo": "undo"}
ACTION_ICON = {"unmount": "mount", "unmountin": "mount", "fstab": "boot", "dprops": "props", "poweroff": "eject",
               "golvm": "golvm"}


class DisksPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _build_toolbar(self):
        w = QFrame()
        w.setObjectName("Toolbar")
        h = QHBoxLayout(w)
        h.setContentsMargins(10, 4, 10, 4)
        h.setSpacing(2)
        self.tb = {}
        items = [("new", "＋ Novo"), ("delete", "✕ Excluir"), ("resize", "⇔ Redimensionar"),
                 ("format", "⌫ Formatar"), (None, None), ("copy", "⧉ Copiar"), ("paste", "📋 Colar"), (None, None),
                 ("mount", "⏏ Montar"), ("check", "✓ Verificar"), ("label", "✎ Rótulo"), ("flags", "⚑ Flags"),
                 (None, None), ("table", "▦ Tabela"), ("iso", "💿 Gravar ISO"), ("props", "ⓘ Propriedades")]
        for key, text in items:
            if key is None:
                sep = QFrame()
                sep.setFixedSize(1, 22)
                sep.setStyleSheet(f"background:{T.BORDER}")
                h.addSpacing(5)
                h.addWidget(sep)
                h.addSpacing(5)
                continue
            b = D.btn(text, "tool", lambda _=False, k=key: self.do(self._toolbar_action(k)))
            b.setMinimumHeight(32)
            b.setProperty("prio", key in ("new", "delete", "resize", "format", "mount", "props"))
            self.tb[key] = b
            h.addWidget(b)
        h.addStretch(1)
        rb = D.btn("⟳ Atualizar", "tool", self.refresh)
        rb.setToolTip("Atualizar a lista de discos (F5)")
        rb.setMinimumHeight(32)
        self.tb["refresh"] = rb
        h.addWidget(rb)
        self.register_bar(w, self.tb.values())
        return w

    def _build_main_page(self):
        split = QSplitter(Qt.Horizontal)
        left = QSplitter(Qt.Vertical)
        self.tree = Tree()
        self.tree.setHeaderLabels(["VOLUME", "TIPO", "SISTEMA DE ARQUIVOS", "STATUS", "CAPACIDADE",
                                   "LIVRE", "% LIVRE", "MONTAGEM"])
        self.tree.setProperty("flat", True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMouseTracking(True)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemSelectionChanged.connect(self._tree_sel)
        self.tree.itemDoubleClicked.connect(lambda it, c: self._activate(it.data(0, Qt.UserRole)))
        hdr = self.tree.header()
        hdr.resizeSection(0, 250)
        for i, wdt in ((1, 110), (2, 150), (3, 220), (4, 95), (5, 95), (6, 70)):
            hdr.resizeSection(i, wdt)
        hdr.setStretchLastSection(True)
        left.addWidget(self.tree)

        mapwrap = QWidget()
        mv = QVBoxLayout(mapwrap)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(0)
        mv.addWidget(caption("Mapa dos discos  ·  arraste as bordas de uma partição para redimensionar ou mover"))
        self.map_area = QScrollArea()
        self.map_area.setWidgetResizable(True)
        self.map_host = QWidget()
        self.map_host.setStyleSheet(f"background:{T.PANEL}")
        self.map_lay = QVBoxLayout(self.map_host)
        self.map_lay.setContentsMargins(10, 10, 10, 10)
        self.map_lay.setSpacing(10)
        self.map_lay.setSizeConstraint(QLayout.SetMinimumSize)   # nunca espremer as faixas: rolar
        self.map_area.setWidget(self.map_host)
        mv.addWidget(self.map_area, 1)
        lw = QWidget()
        self.legend = FlowLayout(lw, spacing=10)
        self.legend.setContentsMargins(12, 5, 10, 6)
        lw.setStyleSheet(f"background:{T.PANEL}")
        mv.addWidget(lw)
        left.addWidget(mapwrap)
        left.addWidget(self._build_queue_panel())
        left.setSizes([300, 450, 160])
        split.addWidget(left)
        split.addWidget(self._build_side())
        split.setSizes([1000, 372])
        split.setStretchFactor(0, 1)
        return split

    def _build_queue_panel(self):
        w = QFrame()
        w.setObjectName("Card")
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 8)
        v.setSpacing(6)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 10, 0)
        self.q_caption = caption("Operações pendentes")
        head.addWidget(self.q_caption, 1)
        v.addLayout(head)
        self.q_list = QListWidget()
        self.q_list.setProperty("flat", True)
        self.q_list.setMinimumHeight(60)
        v.addWidget(self.q_list, 1)
        row = QHBoxLayout()
        row.setContentsMargins(10, 0, 10, 0)
        self.q_hint = QLabel("As mudanças só são gravadas no disco ao clicar em “Aplicar”.")
        self.q_hint.setProperty("muted", True)
        row.addWidget(self.q_hint, 1)
        self.q_undo = D.btn("↶ DESFAZER ÚLTIMA", "cancel", self.undo_last)
        self.q_clear = D.btn("LIMPAR TUDO", "cancel", self.clear_queue)
        self.q_apply = D.btn("✔ APLICAR TUDO", "green", self.apply_queue)
        ICONS.decorate(self.q_undo, T.TEXT)
        ICONS.decorate(self.q_apply, T.TEXT, T.TEXT)
        for b in (self.q_undo, self.q_clear, self.q_apply):
            b.setMinimumHeight(34)
            b.setMinimumWidth(130)
            row.addWidget(b)
        v.addLayout(row)
        self.q_panel = w
        w.setVisible(False)
        return w

    def _build_side(self):
        side = QFrame()
        side.setObjectName("Side")
        side.setMinimumWidth(330)
        side.setMaximumWidth(440)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        # o painel inteiro rola quando a janela é baixa (nada fica escondido)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        inner = QWidget()
        scroll.setWidget(inner)
        sl.addWidget(scroll)
        self._side_inner, self._side_scroll = inner, scroll
        scroll.viewport().installEventFilter(self)
        v = QVBoxLayout(inner)
        self._side_layout = v
        v.setContentsMargins(20, 22, 20, 16)
        v.setSpacing(10)
        top = QHBoxLayout()
        self.side_dot = ColorDot()
        top.addWidget(self.side_dot)
        tv = QVBoxLayout()
        tv.setSpacing(2)
        self.side_title = QLabel("Selecione um volume")
        self.side_title.setProperty("h1", True)
        self.side_title.setWordWrap(True)
        self.side_sub = QLabel("")
        self.side_sub.setProperty("muted", True)
        self.side_sub.setWordWrap(True)
        tv.addWidget(self.side_title)
        tv.addWidget(self.side_sub)
        top.addLayout(tv, 1)
        v.addLayout(top)
        cw = QWidget()
        self.side_chips = FlowLayout(cw, spacing=5)
        self.side_chips.setContentsMargins(0, 0, 0, 0)
        v.addWidget(cw)
        self._side_chips_w = cw
        uh = QHBoxLayout()
        self.side_usage_cap = QLabel("Espaço")
        self.side_usage_cap.setProperty("h2", True)
        self.side_usage_pct = QLabel("")
        self.side_usage_pct.setStyleSheet("font-weight:600")
        uh.addWidget(self.side_usage_cap)
        uh.addStretch(1)
        uh.addWidget(self.side_usage_pct)
        v.addSpacing(4)
        v.addLayout(uh)
        self.side_usage = UsageBar()
        self.side_usage.setFixedHeight(10)
        v.addWidget(self.side_usage)
        self.side_usage_lbl = QLabel("")
        self.side_usage_lbl.setProperty("muted", True)
        self.side_usage_lbl.setWordWrap(True)
        v.addWidget(self.side_usage_lbl)
        self.side_main = D.btn("", "green", lambda: self.do(self._main_action))
        self.side_main.setMinimumHeight(34)
        self.side_main.setIconSize(QSize(18, 18))
        v.addWidget(self.side_main)
        self.side_act_cap = QLabel("Ações")
        self.side_act_cap.setProperty("h2", True)
        v.addSpacing(4)
        v.addWidget(self.side_act_cap)
        self.side_btns = QGridLayout()
        self.side_btns.setSpacing(6)
        v.addLayout(self.side_btns)
        cap = QLabel("Detalhes")
        cap.setProperty("h2", True)
        v.addSpacing(6)
        v.addWidget(cap)
        self.side_grid = QGridLayout()
        self.side_grid.setContentsMargins(12, 10, 12, 10)
        self.side_grid.setHorizontalSpacing(12)
        self.side_grid.setVerticalSpacing(7)
        gw = QFrame()
        gw.setObjectName("DetailCard")
        gw.setLayout(self.side_grid)
        v.addWidget(gw)
        v.addStretch(1)
        return side

    def _fit_side(self):
        """Altura do painel = altura real do conteúdo (com quebras de linha); o resto vira rolagem."""
        inner, v = getattr(self, "_side_inner", None), getattr(self, "_side_layout", None)
        if inner is None:
            return
        w = self._side_scroll.viewport().width()
        h = v.totalHeightForWidth(w) if v.hasHeightForWidth() else v.totalSizeHint().height()
        inner.setMinimumHeight(max(h, v.totalMinimumSize().height()))

    def eventFilter(self, obj, ev):  # noqa: N802
        if getattr(self, "_side_scroll", None) is not None and obj is self._side_scroll.viewport() \
                and ev.type() == QEvent.Resize:
            QTimer.singleShot(0, self._fit_side)
        return False

    def rebuild(self):
        if hasattr(self, "pages") and self.pages.currentIndex() == 7 and not self.busy:
            self.refresh_recover()
        self._rebuild_main()

    def _rebuild_main(self):
        """Recalcula o layout previsto (com a fila) e redesenha tudo."""
        try:
            self.disks = B.simulate(self.real, self.queue) if self.queue else self.real
        except Exception as e:
            self.log(f"[fila] erro na simulação: {e}")
            self.disks = self.real
        self._fill_tree()
        self._fill_maps()
        self._fill_queue()
        if not self.find_obj(self.selected):
            self.selected = ()
            if self.disks:
                segs = self.disks[0].parts
                self.selected = seg_key(segs[0]) if segs else seg_key(self.disks[0])
        self.select(self.selected, force=True)
        n = sum(len(d.parts) for d in self.real)
        self.status_lbl.setText(f"{len(self.real)} disco(s) · {n} partição(ões)" +
                                (f" · {len(self.queue)} operação(ões) pendente(s)" if self.queue else ""))

    def find_obj(self, key, disks=None):
        if not key:
            return None
        for d in disks or self.disks:
            if key == seg_key(d):
                return d
            for p in d.parts:
                if key == seg_key(p):
                    return p
            for s in d.segments:
                if key == seg_key(s):
                    return s
            for s in d.inner_segments(d.extended):
                if key == seg_key(s):
                    return s
        return None

    def real_part(self, p):
        """Partição correspondente no estado real (sem fila)."""
        if not isinstance(p, B.Partition) or p.pending == "new":
            return None
        return self.find_obj(seg_key(p), self.real)

    def _fill_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        self.items = {}
        for d in self.disks:
            di = QTreeWidgetItem([f"Disco {d.index}  ·  {d.model or d.name}", d.kind_text, d.table_text,
                                  ("Online" + (" (somente leitura)" if d.ro else "")) +
                                  (" · alterações pendentes" if d.pending else ""), B.human(d.size), "", "", d.path])
            f = di.font(0)
            f.setBold(True)
            for c in range(8):
                di.setFont(c, f)
            di.setIcon(0, ICONS.icon("disk", T.TEXT))
            di.setData(0, Qt.UserRole, seg_key(d))
            self.tree.addTopLevelItem(di)
            self.items[seg_key(d)] = di

            def add(parent, seg, d=d):
                if isinstance(seg, B.Free):
                    it = QTreeWidgetItem(["   " + seg_title(seg), "—", "—", seg_status(seg), B.human(seg.size),
                                          B.human(seg.size), "100%", ""])
                    for c in range(8):
                        it.setForeground(c, QColor(T.MUTED))
                else:
                    kind = {"primary": "Primária" if d.pttype == "dos" else "GPT", "extended": "Estendida",
                            "logical": "Lógica"}[seg.kind]
                    free = seg.fsavail
                    pct = f"{free * 100 // seg.fssize}%" if (free is not None and seg.fssize) else ""
                    st = seg_status(seg)
                    ft = ", ".join(x for x in seg.flags_text().split(", ") if x and x not in st)
                    it = QTreeWidgetItem([seg_title(seg), kind, B.fs_display(seg.fstype) if seg.kind != "extended"
                                          else "—", st + (f" · {ft}" if ft else ""),
                                          B.human(seg.size), B.human(free) if free is not None else "",
                                          pct, ", ".join(seg.mountpoints)])
                    it.setForeground(0, QColor(T.NEUTRAL) if seg.pending else QColor(T.TEXT))
                it.setData(0, Qt.UserRole, seg_key(seg))
                parent.addChild(it)
                self.items[seg_key(seg)] = it
                for inner in getattr(seg, "_inner", []) if isinstance(seg, B.Partition) else []:
                    add(it, inner)

            for s in d.segments:
                add(di, s)
        self.tree.expandAll()
        self.tree.blockSignals(False)

    def _fill_maps(self):
        self._clear_grid(self.map_lay)
        self.maps = []
        for d in self.disks:
            m = DiskMap(d)
            m.clicked.connect(self.select)
            m.context.connect(self._map_menu)
            m.activated.connect(self._activate)
            m.resizeDrag.connect(self._drag_resize)
            self.map_lay.addWidget(m)
            self.maps.append(m)
        self._fill_legend()
        if not self.disks:
            lb = QLabel("Nenhum disco encontrado.")
            lb.setProperty("muted", True)
            self.map_lay.addWidget(lb)
        self.map_lay.addStretch(1)

    def _fill_legend(self):
        """Legenda só com os tipos que aparecem nos discos (em vez da lista fixa)."""
        self._clear_grid(self.legend)
        seen, free, ext, pend = {}, False, False, False
        for d in self.disks:
            for s in list(d.segments) + list(d.inner_segments(d.extended)):
                if isinstance(s, B.Free):
                    free = True
                elif s.kind == "extended":
                    ext = True
                else:
                    name = B.fs_display(s.fstype) if s.fstype else "Sem sistema de arquivos"
                    seen.setdefault(name, seg_color(s))
                    pend = pend or bool(s.pending)
        items = sorted(seen.items())
        if ext:
            items.append(("Estendida", T.GREEN))
        if free:
            items.append(("Não alocado", T.mix(T.WINDOW, T.TEXT, 0.30)))
        if pend:
            items.append(("Pendente", T.NEUTRAL))
        items.append(("● montada", T.GREEN))
        for txt, col in items:
            if txt.startswith("● "):
                lb = QLabel(f"<span style='color:{col}'>●</span>&nbsp;{txt[2:]}")
            else:
                lb = QLabel(f"<span style='color:{col}; font-size:11pt'>■</span>&nbsp;{txt}")
            lb.setStyleSheet(f"color:{T.MUTED}")
            self.legend.addWidget(lb)

    # ============================================================ seleção
    def _tree_sel(self):
        its = self.tree.selectedItems()
        if its:
            self.select(its[0].data(0, Qt.UserRole), from_tree=True)

    def select(self, key, from_tree=False, force=False):
        key = key or ()
        if key == self.selected and not force and getattr(self, "_side_built", None) == key:
            return
        if key != getattr(self, "_side_built", None) and not force:
            from scopekit import anim as ANIM
            ANIM.fade_in(self._side_inner)
        self._side_built = key
        self.selected = key
        for m in self.maps:
            m.set_selected(self.selected)
        if not from_tree and self.selected in getattr(self, "items", {}):
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(self.items[self.selected])
            self.tree.blockSignals(False)
        self._update_side()
        self._update_actions()

    def _activate(self, key):
        self.select(key)
        obj = self.find_obj(key)
        if isinstance(obj, B.Free):
            self.do("paste" if self._enabled("paste") else "new")
        elif isinstance(obj, B.Partition):
            act = self._toolbar_action("mount")
            if obj.mounted or (obj.luks_open and obj.luks_open.get("mountpoints")):
                self.do("open")
            elif self._enabled(act):
                self.do(act)
            else:
                self.do("props")
        else:
            self.do("props")

    def _drag_resize(self, key, start, size):
        self.select(key)
        p = self.find_obj(key)
        if not isinstance(p, B.Partition) or not self._enabled("resize"):
            return
        self.do("resize", preset=(start, size))

    # ============================================================ painel lateral
    def _side_rows_disk(self, d):
        rows = [("Dispositivo", d.path), ("Modelo", d.model or "—"), ("Fabricante", d.vendor or "—"),
                ("Série", d.serial or "—"), ("Tipo", d.kind_text), ("Interface", (d.tran or "—").upper()),
                ("Tabela", d.table_text), ("Setor lóg./fís.", f"{d.ss} / {d.pss} bytes"),
                ("Partições", str(len(d.parts))),
                ("Não alocado", B.human(sum(s.size for s in d.segments if isinstance(s, B.Free))))]
        sm = self.smart.get(d.path)
        if sm is None and B.which("smartctl") and not d.name.startswith("loop"):
            if B.ROOT.alive:
                self.smart[d.path] = {"loading": True}
                self._start_thread(B.smart_info, d, on_done=lambda r, p=d.path: self._smart_done(p, r))
                rows.insert(0, ("Saúde (SMART)", "lendo…"))
            else:
                rows.insert(0, ("Saúde (SMART)", "autentique-se para ler"))
        elif sm and not sm.get("loading"):
            rows.insert(0, ("Saúde (SMART)", self._smart_text(sm)))
        return rows

    @staticmethod
    def _smart_text(sm):
        if sm.get("passed") is None:
            return sm.get("error") or "indisponível"
        st = "Boa" if sm["passed"] and not sm.get("warn") else ("Atenção" if sm["passed"] else "FALHANDO")
        t = f" · {sm['temp']} °C" if sm.get("temp") is not None else ""
        return st + t

    def _smart_done(self, path, res):
        self.smart[path] = res if isinstance(res, dict) else {"error": str(res), "passed": None}
        obj = self.find_obj(self.selected)
        if isinstance(obj, B.Disk) and obj.path == path:
            self._update_side()

    def _update_side(self):
        obj = self.find_obj(self.selected)
        self._clear_grid(self.side_grid)
        self._clear_grid(self.side_btns)
        rows, btns, main, chips = [], [], None, []
        self.side_usage.set_frac(None)
        self.side_usage_lbl.setText("")
        self.side_usage_pct.setText("")
        self.side_usage_cap.setVisible(False)
        if obj is None:
            self.side_title.setText("Selecione um volume")
            self.side_sub.setText("")
            self.side_dot.set_color(T.mix(T.WINDOW, T.TEXT, 0.30))
        elif isinstance(obj, B.Disk):
            self.side_dot.set_color(T.ACCENT, "disk")
            chips = [(obj.kind_text, "info"), (obj.table_text, "true")]
            if any(p.is_system for p in obj.parts):
                chips.append(("Sistema em uso", "warn"))
            if obj.removable:
                chips.append(("Removível", "true"))
            if obj.ro:
                chips.append(("Somente leitura", "warn"))
            alloc = sum(p.size for p in obj.parts if p.kind != "logical")
            if obj.size and obj.pttype:
                self.side_usage_cap.setText("Alocado")
                self.side_usage_cap.setVisible(True)
                self.side_usage.set_frac(min(1.0, alloc / obj.size), neutral=True)
                self.side_usage_pct.setText(f"{alloc * 100 // obj.size}%")
                self.side_usage_lbl.setText(f"{B.human(alloc)} em partições · "
                                            f"{B.human(sum(s.size for s in obj.segments if isinstance(s, B.Free)))}"
                                            " não alocados")
            self.side_title.setText(f"Disco {obj.index}")
            self.side_sub.setText(f"{obj.model or obj.name} · {B.human(obj.size)}")
            rows = self._side_rows_disk(obj)
            main = ("table", "CRIAR TABELA") if not obj.pttype else None
            btns = [("table", "Nova tabela"), ("wipe", "Limpar disco"), ("clone", "Clonar disco"),
                    ("smart", "Saúde (SMART)"), ("trim", "TRIM (SSD)"), ("erase", "Destruir dados"),
                    ("iso", "Gravar ISO"), ("dprops", "Propriedades")]
            if B.find_hwscope():
                btns.append(("hwscope", "Abrir no HWScope"))
            if obj.removable:
                btns.append(("poweroff", "Ejetar"))
        elif isinstance(obj, B.Free):
            self.side_dot.set_color(T.mix(T.WINDOW, T.TEXT, 0.30), "new")
            chips = [("Não alocado", "true")]
            self.side_title.setText(seg_title(obj))
            self.side_sub.setText(f"Disco {obj.disk.index} · {B.human(obj.size)}")
            rows = [("Disco", obj.disk.path), ("Tamanho", B.human(obj.size)),
                    ("Início", f"{obj.start // B.MiB} MiB"), ("Fim", f"{obj.end // B.MiB} MiB"),
                    ("Local", "dentro da estendida" if obj.in_extended else "nível primário")]
            if self.clip:
                rows.append(("Área de transferência", f"{self.clip['path']} ({B.human(self.clip['size'])})"))
            main = ("new", "NOVO VOLUME")
            if self.clip:
                btns = [("paste", "Colar partição")]
        else:
            p = obj
            self.side_dot.set_color(seg_color(p))
            if p.pending:
                chips.append(("Pendente", "warn"))
            if p.kind != "extended":
                chips.append((B.fs_display(p.fstype), "true"))
            if p.is_system:
                chips.append(("Sistema em uso", "warn"))
            if p.mounted or p.swap_active:
                chips.append(("Ativa" if p.swap_active else "Montada", "ok"))
            elif p.is_crypt:
                chips.append(("Desbloqueada" if p.luks_open else "Bloqueada", "info"))
            elif p.kind != "extended" and not p.pending:
                chips.append(("Não montada", "true"))
            if p.is_esp:
                chips.append(("EFI", "info"))
            if p.is_pv:
                chips.append(("LVM", "info"))
            self.side_title.setText(p.label or p.partlabel or p.name)
            fsname = B.fs_display(p.fstype) if p.kind != "extended" else "Estendida"
            self.side_sub.setText(f"{p.path if p.pending != 'new' else 'Nova partição (pendente)'} · {fsname}"
                                  f" · {B.human(p.size)}")
            fu = (p.fsused, p.fssize, p.fsavail)
            h = p.luks_open
            if h and h.get("fssize"):
                fu = (h.get("fsused"), h.get("fssize"), h.get("fsavail"))
            if fu[0] is not None and fu[1]:
                self.side_usage_cap.setText("Espaço")
                self.side_usage_cap.setVisible(True)
                self.side_usage.set_frac(fu[0] / fu[1])
                pct = fu[0] * 100 / fu[1]
                self.side_usage_pct.setText(f"{pct:.0f}% usado" if pct >= 1 else "<1% usado")
                self.side_usage_lbl.setText(f"{B.human(fu[0])} usados de {B.human(fu[1])} · {B.human(fu[2])} livres")
            rows = [("Dispositivo", p.path if p.pending != "new" else "(será criada)"), ("Número", str(p.number or "—")),
                    ("Tipo", {"primary": "Primária", "extended": "Estendida", "logical": "Lógica"}[p.kind]
                     if p.disk.pttype == "dos" else "GPT"),
                    ("Sistema arq.", fsname + (f" {p.fsver}" if p.fsver and p.fsver.lower() not in fsname.lower()
                                               else "")),
                    ("Rótulo", p.label or "—"), ("Nome (GPT)", p.partlabel or "—"),
                    ("Tipo de partição", p.parttypename or p.parttype or "—"),
                    ("UUID", p.uuid or "—"), ("PARTUUID", p.partuuid or "—"),
                    ("Início", f"{p.start // B.MiB} MiB"), ("Tamanho", B.human(p.size)),
                    ("Montagem", ", ".join(p.mountpoints) or "—"), ("Status", seg_status(p))]
            if h:
                rows.insert(4, ("Conteúdo", f"{B.fs_display(h.get('fstype'))} em {h['path']}"))
                if h.get("mountpoints"):
                    rows.insert(5, ("Conteúdo montado", ", ".join(h["mountpoints"])))
            if p.is_pv:
                vg = next((x["name"] for x in p.holders if x.get("type") == "lvm"), None)
                rows.insert(4, ("LVM", "Membro de um grupo de volumes" + (f" ({vg})" if vg else "")))
            if p.flags_text():
                rows.append(("Observações", p.flags_text()))
            act = self._toolbar_action("mount")
            if p.pending == "new":
                main = ("undo", "DESFAZER CRIAÇÃO") if self.queue and self.queue[-1].kind in ("create", "paste") \
                    else None
            elif p.kind == "extended":
                main = None
            elif act in ("unlock", "lock", "mountin", "swapon", "swapoff", "mount") and self._enabled(act):
                main = (act, {"unlock": "🔓 DESBLOQUEAR", "lock": "🔒 BLOQUEAR", "mountin": "MONTAR CONTEÚDO",
                              "swapon": "ATIVAR SWAP", "swapoff": "DESATIVAR SWAP", "mount": "MONTAR"}[act])
            elif p.mounted or (h and h.get("mountpoints")):
                main = ("open", "ABRIR")
            btns = [("resize", "Redimensionar"), ("format", "Formatar"), ("delete", "Excluir"),
                    ("copy", "Copiar"), ("check", "Verificar"), ("label", "Rótulo"), ("flags", "Flags"),
                    ("fstab", "Montar no boot")]
            if p.mounted:
                btns.insert(0, ("unmount", "Desmontar"))
            if h:
                btns.insert(0, ("unmountin", "Desmontar conteúdo") if h.get("mountpoints") else ("lock", "Bloquear"))
            if p.is_pv:
                btns.append(("golvm", "Abrir no LVM"))
        has_usage = self.side_usage.frac is not None
        self.side_usage.setVisible(has_usage)
        self.side_usage_pct.setVisible(has_usage)
        self.side_usage_lbl.setVisible(bool(self.side_usage_lbl.text()))
        self._clear_grid(self.side_chips)
        for t, kind in chips:
            if t:
                lb = QLabel(t)
                lb.setProperty("chip", kind)
                self.side_chips.addWidget(lb)
        self._side_chips_w.setVisible(bool(chips))
        if main:
            self._main_action = main[0]
            self.side_main.setText(main[1].replace("🔓 ", "").replace("🔒 ", ""))
            self.side_main.setIcon(ICONS.icon(MAIN_ICON.get(main[0], "ok"), T.TEXT, T.TEXT))
            self.side_main.setVisible(True)
            self.side_main.setEnabled(not self.busy and self._enabled(main[0]))
        else:
            self._main_action = None
            self.side_main.setVisible(False)
        self.side_act_cap.setVisible(bool(btns))
        for i, (k, t) in enumerate(btns):
            danger = k in ("delete", "wipe", "erase")
            b = D.btn(t, "action-danger" if danger else "action", lambda _=False, k=k: self.do(k), elide=True)
            ik = ACTION_ICON.get(k, k)
            b.setIcon(ICONS.icon(ik, T.NEGATIVE if danger else ICONS.NORMAL, disabled=T.DISABLED))
            b.setIconSize(QSize(17, 17))
            b.setText(t)
            b.setProperty("action", k)
            b.setMinimumHeight(34)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.setEnabled(not self.busy and self._enabled(k))
            self.side_btns.addWidget(b, i // 2, i % 2)
        self.side_btns.setColumnStretch(0, 1)
        self.side_btns.setColumnStretch(1, 1)
        for i, (k, v) in enumerate(rows):
            kl = QLabel(k)
            kl.setProperty("muted", True)
            vl = QLabel(v.replace("-", "-​").replace("/", "/​") if len(v) > 22 else v)
            vl.setWordWrap(True)
            if k in ("UUID", "PARTUUID", "Tipo de partição", "Série") and len(v) > 20:
                vl.setStyleSheet(f"font-family: monospace; color:{T.MUTED}")
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.side_grid.addWidget(kl, i, 0, Qt.AlignTop)
            self.side_grid.addWidget(vl, i, 1)
        self.side_grid.setRowStretch(len(rows), 1)
        self.side_grid.setColumnStretch(1, 1)
        QTimer.singleShot(0, self._fit_side)
        if isinstance(obj, B.Partition):
            self.sel_lbl.setText(f"{obj.path if obj.pending != 'new' else obj.name}  ·  {B.human(obj.size)}  ")
        elif obj is not None:
            self.sel_lbl.setText(f"{obj.path if isinstance(obj, B.Disk) else seg_title(obj)}  ")
        else:
            self.sel_lbl.setText("")

    # ============================================================ habilitação
    def _enabled(self, key) -> bool:
        obj = self.find_obj(self.selected)
        P = isinstance(obj, B.Partition)
        disk = obj if isinstance(obj, B.Disk) else getattr(obj, "disk", None)
        k = B.fs_key(obj.fstype) if P else None
        new = P and obj.pending == "new"
        if key in IMMEDIATE and disk is not None and disk.pending:
            return False          # aplique/descarte as pendentes deste disco antes
        if new and key not in ("undo",):
            return False
        h = obj.luks_open if P else None
        if key == "undo":
            return bool(self.queue)
        if key == "new":
            return isinstance(obj, B.Free)
        if key == "paste":
            return isinstance(obj, B.Free) and bool(self.clip) and obj.size >= self.clip["size"]
        if key == "copy":
            return P and obj.kind != "extended" and obj.pending == "" and bool(obj.fstype)
        if key == "delete":
            return P and not obj.is_system and not (obj.kind == "extended" and obj.disk.logicals()) and \
                not any(x.get("type") not in ("crypt",) for x in obj.holders)
        if key == "resize":
            return P and (obj.kind == "extended" or B.can_grow(obj.fstype) or B.can_shrink(obj.fstype) or
                          B.can_move(obj)[0] or obj.pending == "fmt")
        if key == "format":
            return P and obj.kind != "extended" and not obj.is_system and \
                not any(x.get("type") not in ("crypt",) for x in obj.holders)
        if key == "mount":
            return P and bool(obj.fstype) and k not in ("swap", "crypto_LUKS", "LVM2_member") and \
                not obj.mounted and not obj.holders and obj.kind != "extended"
        if key in ("unmount", "open"):
            if key == "open" and h and h.get("mountpoints"):
                return True
            return P and obj.mounted
        if key == "swapon":
            return P and k == "swap" and not obj.swap_active
        if key == "swapoff":
            return P and obj.swap_active
        if key == "unlock":
            return P and obj.is_crypt and not h and bool(B.which("cryptsetup"))
        if key == "lock":
            return P and bool(h) and not obj.is_system
        if key == "mountin":
            return bool(h) and bool(h.get("fstype")) and not h.get("mountpoints") and \
                h.get("fstype") not in ("LVM2_member", "swap")
        if key == "unmountin":
            return bool(h) and bool(h.get("own_mounts")) and not obj.is_system
        if key == "check":
            return P and k in ("ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "ntfs", "vfat", "exfat") and \
                (not obj.mounted or k == "btrfs")
        if key == "label":
            return P and k in ("ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "ntfs", "vfat", "exfat", "swap",
                               "crypto_LUKS")
        if key == "flags":
            return P
        if key == "ptype":
            return P and obj.kind != "extended"
        if key == "pname":
            return P and obj.disk.pttype == "gpt"
        if key == "uuid":
            return P and k in ("ext2", "ext3", "ext4", "xfs", "btrfs", "ntfs", "swap", "crypto_LUKS") and \
                not obj.is_system
        if key == "active":
            return P and obj.disk.pttype == "dos" and obj.kind == "primary"
        if key == "pv":
            return P and obj.kind != "extended" and not obj.in_use and not obj.is_pv and bool(B.which("lvm"))
        if key == "golvm":
            return P and obj.is_pv
        if key == "fstab":
            return P and bool(obj.uuid) and k not in ("crypto_LUKS", "LVM2_member") and obj.kind != "extended"
        if key in ("props", "copyuuid", "copypath"):
            return obj is not None and not isinstance(obj, B.Free)
        if key in ("table", "wipe"):
            return disk is not None and not disk.in_use
        if key in ("dprops", "smart"):
            return disk is not None
        if key == "clone":
            return isinstance(obj, B.Disk) and len(self.real) > 1
        if key == "iso":
            return True
        if key == "hwscope":
            return bool(B.find_hwscope())
        if key == "poweroff":
            return isinstance(obj, B.Disk) and obj.removable
        if key == "trim":
            return isinstance(obj, B.Disk) and B.trim_supported(obj)
        if key == "erase":
            return isinstance(obj, B.Disk) and not obj.in_use and not any(p.is_system for p in obj.parts)
        return False

    def _toolbar_action(self, key: str) -> str:
        """O botão Montar vira Desmontar / swap / Desbloquear… conforme o volume."""
        if key != "mount":
            return key
        obj = self.find_obj(self.selected)
        if isinstance(obj, B.Partition):
            h = obj.luks_open
            if obj.is_crypt:
                if not h:
                    return "unlock"
                if h.get("mountpoints"):
                    return "unmountin"
                if self._enabled("mountin"):
                    return "mountin"
                return "lock"
            if obj.swap_active:
                return "swapoff"
            if B.fs_key(obj.fstype) == "swap":
                return "swapon"
            if obj.mounted:
                return "unmount"
        return "mount"

    def _update_actions(self):
        labels = {"mount": "⏏ Montar", "unmount": "⏏ Desmontar", "swapon": "⏻ Ativar swap",
                  "swapoff": "⏻ Desativar swap", "unlock": "🔓 Desbloquear", "lock": "🔒 Bloquear",
                  "mountin": "⏏ Montar conteúdo", "unmountin": "⏏ Desmontar conteúdo"}
        for k, b in self.tb.items():
            act = self._toolbar_action(k)
            if k == "mount":
                self._tool_text(b, labels[act])
            b.setEnabled(k == "refresh" or (not self.busy and self._enabled(act)))

    # ============================================================ menus
    def _menu_for(self, key):
        self.select(key)
        obj = self.find_obj(key)
        m = QMenu(self)

        def add(k, text):
            a = m.addAction(text)
            a.setEnabled(not self.busy and self._enabled(k))
            a.triggered.connect(lambda _=False, k=k: self.do(k))

        if isinstance(obj, B.Free):
            add("new", "Novo volume…")
            add("paste", "Colar partição aqui…" + (f" ({self.clip['path']})" if self.clip else ""))
            m.addSeparator()
            add("table", "Criar nova tabela de partições…")
        elif isinstance(obj, B.Disk):
            add("table", "Criar tabela de partições (GPT/MBR)…")
            add("wipe", "Limpar disco (apagar tudo)…")
            m.addSeparator()
            add("clone", "Clonar disco para outro disco…")
            add("iso", "Gravar imagem ISO neste disco…")
            m.addSeparator()
            add("smart", "Saúde do disco (SMART)…")
            add("trim", "TRIM (SSD)…")
            add("erase", "Apagar com segurança…")
            if B.find_hwscope():
                add("hwscope", "Abrir no HWScope")
            if obj.removable:
                add("poweroff", "Ejetar / desligar dispositivo")
            m.addSeparator()
            add("dprops", "Propriedades do disco")
        elif isinstance(obj, B.Partition):
            if obj.pending == "new":
                add("undo", "Desfazer última operação")
                return m
            h = obj.luks_open
            if obj.is_crypt:
                if not h:
                    add("unlock", "Desbloquear (senha ou chave de recuperação)…" if obj.fstype == "BitLocker"
                        else "Desbloquear (senha)…")
                else:
                    if h.get("mountpoints"):
                        add("open", "Abrir conteúdo no gerenciador de arquivos")
                        add("unmountin", "Desmontar conteúdo")
                    else:
                        add("mountin", "Montar conteúdo")
                    add("lock", "Bloquear")
            elif obj.mounted:
                add("open", "Abrir no gerenciador de arquivos")
                add("unmount", "Desmontar")
            elif B.fs_key(obj.fstype) == "swap":
                add("swapoff" if obj.swap_active else "swapon", "Desativar swap" if obj.swap_active else "Ativar swap")
            else:
                add("mount", "Montar")
            m.addSeparator()
            add("resize", "Redimensionar / mover…")
            add("format", "Formatar…")
            add("delete", "Excluir volume")
            add("copy", "Copiar partição")
            m.addSeparator()
            add("label", "Alterar rótulo…")
            if obj.disk.pttype == "gpt":
                add("pname", "Alterar nome da partição…")
            add("ptype", "Alterar tipo da partição…")
            add("flags", "Gerenciar flags…")
            if obj.disk.pttype == "dos":
                add("active", "Marcar como ativa (boot)")
            add("uuid", "Gerar novo UUID…")
            add("check", "Verificar e reparar…")
            add("fstab", "Montar automaticamente ao iniciar…")
            add("pv", "Usar no LVM (criar PV)…")
            if obj.is_pv:
                add("golvm", "Abrir na página LVM")
            m.addSeparator()
            add("copypath", "Copiar caminho do dispositivo")
            add("copyuuid", "Copiar UUID")
            add("props", "Propriedades")
            m.addSeparator()
            add("dprops", "Propriedades do disco")
        return m

    def _map_menu(self, key, pos):
        self._menu_for(key).exec(pos)

    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it:
            self._menu_for(it.data(0, Qt.UserRole)).exec(self.tree.viewport().mapToGlobal(pos))

    # ============================================================ fila
    def enqueue(self, op: B.QOp):
        self.queue.append(op)
        self.log(f"[fila] + {op.desc}")
        sel = self.selected
        self.rebuild()
        if op.kind in ("create", "paste"):
            for d in self.disks:
                for p in d.parts:
                    if p.pending == "new" and p.start == op.args["start"] and d.path == op.disk:
                        sel = seg_key(p)
        if op.kind == "resize":
            d = next((x for x in self.disks if x.path == op.disk), None)
            p = B._find_at(d, op.args["start"]) if d else None
            if p:
                sel = seg_key(p)
        self.select(sel, force=True)

    def _fill_queue(self):
        self.q_list.clear()
        for i, op in enumerate(self.queue, 1):
            icon = {"create": "＋", "delete": "✕", "resize": "⇔", "format": "⌫", "paste": "📋"}.get(op.kind, "•")
            self.q_list.addItem(QListWidgetItem(f"{i}.  {icon}  {op.desc}"))
        self.q_caption.setText(f"Operações pendentes ({len(self.queue)})")
        self.q_panel.setVisible(bool(self.queue))

    def undo_last(self):
        if self.queue and not self.busy:
            op = self.queue.pop()
            self.log(f"[fila] desfeito: {op.desc}")
            self.rebuild()

    def clear_queue(self):
        if not self.queue or self.busy:
            return
        if D.ask(self, "Limpar operações", f"Descartar as {len(self.queue)} operação(ões) pendente(s)?",
                 [("CANCELAR", "cancel", None), ("DESCARTAR", "danger", True)], "warn"):
            self.queue.clear()
            self.log("[fila] todas as operações descartadas")
            self.rebuild()

    def apply_queue(self):
        if not self.queue or self.busy or not self.need_root():
            return
        warns = []
        for op in self.queue:
            if op.kind in ("delete", "format"):
                d = next((x for x in self.real if x.path == op.disk), None)
                p = B._find_at(d, op.target) if d else None
                if p:
                    refs = B.find_refs(p)
                    if refs:
                        warns.append(f"{p.path} é citada em: " + ", ".join(sorted({f for f, _, _ in refs})))
                    if p.is_boot:
                        warns.append(f"{p.path} é uma partição de inicialização.")
        n = len(self.queue)

        def extra(dlg):
            lst = QListWidget()
            lst.setMinimumHeight(min(260, 30 + 28 * n))
            for i, op in enumerate(self.queue, 1):
                lst.addItem(f"{i}.  {op.desc}")
            dlg.body.addWidget(lst)
            if warns:
                dlg.body.addWidget(D.label("⚠  " + "\n⚠  ".join(warns), warn=True))
            dlg.body.addWidget(D.label("Recomenda-se ter backup dos dados importantes. Não desligue o computador "
                                       "durante a aplicação.", muted=True))

        dlg = D.SimpleConfirm(self, "Aplicar operações", f"{n} operação(ões) serão gravadas nos discos, na ordem:",
                              "", "APLICAR", "green", extra=extra)
        if not dlg.exec():
            return
        ops = list(self.queue)
        self.busy = True
        self.log(f"\n===== Aplicar {n} operação(ões) · {datetime.datetime.now():%d/%m/%Y %H:%M:%S} =====")
        pd = D.ProgressDialog(self, "Aplicando operações", log_cb=self.log, queue=ops, show_loop=self.show_loop)
        pd.exec()
        self.busy = False
        self.queue.clear()
        if not pd.ok_result:
            D.message(self, "Operações", "Uma operação falhou e as seguintes foram descartadas. Os discos foram "
                      "relidos; confira o estado atual antes de continuar. Detalhes no console.", "error")
        self.refresh()

    # ============================================================ ações
    def do(self, key, preset=None):
        if not key or self.busy or not self._enabled(key):
            if key and self.find_obj(self.selected) is not None and key in IMMEDIATE:
                obj = self.find_obj(self.selected)
                disk = obj if isinstance(obj, B.Disk) else getattr(obj, "disk", None)
                if disk is not None and disk.pending and not self.busy:
                    D.message(self, "Operações pendentes", "Este disco tem operações pendentes. Aplique ou "
                              "descarte a fila antes de fazer esta alteração.", "warn")
            return
        obj = self.find_obj(self.selected)
        disk = obj if isinstance(obj, B.Disk) else getattr(obj, "disk", None)
        try:
            self._do(key, obj, disk, preset)
        except ValueError as e:
            D.message(self, "Operação não permitida", str(e), "warn")
        except B.AuthError as e:
            D.message(self, "Sem privilégios", str(e), "error")
            self._update_auth()

    def _do(self, key, obj, disk, preset=None):
        root_ops = {"label", "flags", "ptype", "pname", "uuid", "check", "active", "table", "wipe", "swapon",
                    "swapoff", "unlock", "lock", "pv", "clone", "iso", "trim", "erase"}
        if key in root_ops and not self.need_root():
            return
        rp = self.real_part(obj) if isinstance(obj, B.Partition) else None
        # ---- operações da fila
        if key == "new":
            dlg = D.NewVolumeDialog(self, disk, obj)
            if dlg.exec():
                self.enqueue(dlg.op())
        elif key == "delete":
            def extra(dlg, p=obj):
                if p.pending != "new":
                    D.add_refs_warning(dlg, rp or p, "Excluir")
            dlg = D.SimpleConfirm(self, "Excluir volume", f"{obj.path} · {B.human(obj.size)}",
                                  "Excluir este volume apagará todos os dados nele quando a fila for aplicada.",
                                  "ADICIONAR À FILA", check="Entendo que os dados serão perdidos", extra=extra)
            if dlg.exec():
                if obj.is_system:
                    raise ValueError("Esta partição está em uso pelo sistema e não pode ser excluída.")
                self.enqueue(B.QOp("delete", disk.path, f"Excluir {obj.name} ({B.human(obj.size)}, "
                                   f"{B.fs_display(obj.fstype)})", target=obj.start))
        elif key == "resize":
            if obj.pending == "" and B.ROOT.alive is False and B.can_shrink(obj.fstype):
                self.status_lbl.setText("Dica: autentique-se para calcular o tamanho mínimo exato.")
            dlg = D.ResizeMoveDialog(self, obj, *(preset or (None, None)))
            if dlg.exec():
                self.enqueue(dlg.op())
        elif key == "format":
            dlg = D.FormatDialog(self, obj)
            if dlg.exec():
                self.enqueue(dlg.op())
        elif key == "copy":
            self.clip = {"path": obj.path, "size": obj.size, "fstype": obj.fstype, "label": obj.label,
                         "uuid": obj.uuid}
            self.status_lbl.setText(f"Copiado: {obj.path} ({B.human(obj.size)}). Selecione um espaço não alocado e "
                                    "use Colar.")
            self._update_actions()
        elif key == "paste":
            if any(p.path == self.clip["path"] and p.mounted for d in self.real for p in d.parts):
                raise ValueError("Desmonte a partição de origem antes de colar a cópia.")
            dlg = D.PasteDialog(self, disk, obj, self.clip)
            if dlg.exec():
                self.enqueue(dlg.op())
        elif key == "undo":
            self.undo_last()
        # ---- imediatas
        elif key == "check":
            r = D.ask(self, "Verificar volume", f"Como deseja verificar {obj.path}?\n\n"
                      "• Somente verificar: apenas leitura, não altera nada.\n"
                      "• Verificar e reparar: corrige os erros encontrados.",
                      [("CANCELAR", "cancel", None), ("SOMENTE VERIFICAR", "blue", "ro"),
                       ("VERIFICAR E REPARAR", "green", "fix")])
            if r is not None:
                self.run_plan("Verificar sistema de arquivos", B.plan_check(rp, r == "fix"), skip_confirm=True)
        elif key == "label":
            k = B.fs_key(rp.fstype)
            info = B.FILESYSTEMS.get(k)
            dlg = D.TextDialog(self, "Alterar rótulo", rp.path, "Novo rótulo do volume:", rp.label or "",
                               info.label_max if info else 48)
            if dlg.exec():
                self.run_plan("Alterar rótulo", B.plan_label(rp, dlg.text()), skip_confirm=True)
        elif key == "pname":
            dlg = D.TextDialog(self, "Nome da partição", rp.path, "Nome da partição (GPT):", rp.partlabel or "", 36)
            if dlg.exec():
                self.run_plan("Alterar nome da partição", B.plan_partname(rp, dlg.text()), skip_confirm=True)
        elif key == "ptype":
            dlg = D.TypeDialog(self, rp)
            if dlg.exec() and dlg.code():
                self.run_plan("Alterar tipo da partição", B.plan_type(rp, dlg.code()), skip_confirm=True)
        elif key == "flags":
            cur = B.read_flags(rp)
            dlg = D.FlagsDialog(self, rp, cur)
            if dlg.exec():
                st = B.plan_flags(rp, cur, dlg.selected())
                if st:
                    self.run_plan("Gerenciar flags", st, skip_confirm=True)
        elif key == "active":
            cur = B.read_flags(rp)
            self.run_plan("Marcar como ativa", B.plan_flags(rp, cur, cur | {"boot"}), skip_confirm=True)
        elif key == "uuid":
            dlg = D.SimpleConfirm(self, "Novo UUID", rp.path, "Um novo UUID aleatório será gerado.", "GERAR UUID",
                                  "blue", extra=lambda d: D.add_refs_warning(d, rp, "Trocar o UUID"))
            if dlg.exec():
                self.run_plan("Gerar novo UUID", B.plan_uuid(rp), skip_confirm=True)
        elif key == "table":
            dlg = D.TableDialog(self, disk)
            if dlg.exec():
                self.run_plan("Criar tabela de partições", B.plan_table(disk, dlg.label_name()), skip_confirm=True)
        elif key == "wipe":
            dlg = D.TypedConfirm(self, "Limpar disco", f"Disco {disk.index} · {disk.path} · {B.human(disk.size)}",
                                 "Isto apaga a tabela de partições e as assinaturas de TODOS os volumes do disco. "
                                 "Os dados ficarão inacessíveis.", disk.name, "LIMPAR DISCO")
            if dlg.exec():
                self.run_plan("Limpar disco", B.plan_wipe(disk), skip_confirm=True)
        elif key == "swapon":
            self.run_plan("Ativar swap", [B.Step("Ativar swap", [B.C("swapon", rp.path)])], skip_confirm=True)
        elif key == "swapoff":
            self.run_plan("Desativar swap", [B.Step("Desativar swap", [B.C("swapoff", rp.path)])], skip_confirm=True)
        elif key == "mount":
            self._user_call(B.mount, rp, title="Montar")
        elif key == "unmount":
            if rp.is_system:
                D.message(self, "Desmontar", "Esta partição é usada pelo sistema em execução e não pode ser "
                          "desmontada.", "warn")
                return
            self._user_call(B.unmount, rp, title="Desmontar")
        elif key == "unlock":
            bl = rp.fstype == "BitLocker"
            dlg = D.PasswordDialog(self, "Desbloquear BitLocker" if bl else "Desbloquear volume", rp.path,
                                   "Senha do BitLocker ou chave de recuperação (48 dígitos, com os hífens):" if bl
                                   else "Senha do volume criptografado:")
            if dlg.exec():
                pw = dlg.text()
                self._user_call(B.crypt_unlock, rp, pw, title="Desbloquear")
        elif key == "lock":
            self._user_call(B.luks_lock, rp, title="Bloquear")
        elif key == "mountin":
            h = rp.luks_open
            self._user_call(B.mount, rp, h["path"], title="Montar")
        elif key == "unmountin":
            h = rp.luks_open
            self._user_call(B.unmount, rp, False, h["path"], title="Desmontar")
        elif key == "open":
            h = obj.luks_open
            target = (h["mountpoints"][0] if h and h.get("mountpoints") else obj.mountpoints[0])
            env = B.clean_env()
            for k in ("LC_ALL", "LANG"):
                env.pop(k, None)
                if os.environ.get(k):
                    env[k] = os.environ[k]
            try:
                subprocess.Popen(["xdg-open", target], env=env, start_new_session=True)
            except Exception as e:
                D.message(self, "Abrir", str(e), "error")
        elif key == "pv":
            dlg = D.SimpleConfirm(self, "Usar no LVM", rp.path, "A partição será preparada como volume físico (PV) do "
                                  "LVM. Os dados nela serão perdidos.", "CRIAR PV", "danger",
                                  check="Entendo que os dados serão perdidos")
            if dlg.exec() and self.run_plan("Criar volume físico (PV)", B.plan_pvcreate(rp), skip_confirm=True):
                self.go("lvm")
        elif key == "golvm":
            self.go("lvm")
        elif key == "fstab":
            self.go("fstab")
            typ, opts, passno = B.fstab_defaults(rp.fstype)
            mp = "none" if typ == "swap" else "/mnt/" + "".join(
                c for c in (rp.label or rp.name) if c.isalnum() or c in "-_").lower()
            self.fstab_add(B.FstabEntry(f"UUID={rp.uuid}", mp, typ, opts, "0", passno))
        elif key == "clone":
            dlg = D.CloneWizard(self, disk, self.real)
            if dlg.exec() and dlg.steps:
                self.run_plan("Clonar disco", dlg.steps, skip_confirm=True)
        elif key == "iso":
            dlg = D.IsoDialog(self, self.real, disk.path if isinstance(obj, B.Disk) else None)
            if dlg.exec():
                iso, dpath, verify = dlg.values()
                d = next(x for x in self.real if x.path == dpath)
                self.run_plan("Gravar imagem", B.plan_iso(iso, d, verify), skip_confirm=True)
        elif key == "smart":
            if not B.ROOT.alive:
                self.need_root()
                return
            info = B.smart_info(disk)
            self.smart[disk.path] = info
            hw = B.find_hwscope()
            if D.SmartDialog(self, disk, info, hw).exec() == 2:
                self._open_hwscope()
        elif key == "trim":
            r = D.TrimDialog(self, disk).exec()
            if r == 1:
                self.run_plan("TRIM", B.plan_trim(disk), skip_confirm=True)
            elif r in (2, 3):
                self.run_plan("TRIM semanal", B.plan_trim_timer(r == 2), skip_confirm=True)
                self.run_diag()
        elif key == "erase":
            dlg = D.EraseDialog(self, disk)
            if dlg.exec():
                self.run_plan("Apagar com segurança", B.plan_erase(disk, dlg.method()), skip_confirm=True)
        elif key == "hwscope":
            self._open_hwscope()
        elif key == "poweroff":
            self._user_call(B.power_off, disk, title="Ejetar", done_msg="O dispositivo pode ser removido com segurança.")
        elif key == "copypath":
            QGuiApplication.clipboard().setText(obj.path)
            self.status_lbl.setText(f"Copiado: {obj.path}")
        elif key == "copyuuid":
            QGuiApplication.clipboard().setText(getattr(obj, "uuid", "") or "")
            self.status_lbl.setText("UUID copiado")
        elif key == "props":
            if isinstance(obj, B.Disk):
                self._disk_props(obj)
            else:
                self._part_props(rp or obj)
        elif key == "dprops":
            self._disk_props(disk)

    def _open_hwscope(self):
        hw = B.find_hwscope()
        if not hw:
            D.message(self, "HWScope", "HWScope não encontrado (procurei em ~/Applications, ~/Downloads e na pasta "
                      "pessoal).", "warn")
            return
        env = B.clean_env()
        for k in ("LC_ALL", "LANG"):
            env.pop(k, None)
            if os.environ.get(k):
                env[k] = os.environ[k]
        subprocess.Popen([hw], env=env, start_new_session=True)

    def _part_props(self, p: B.Partition):
        rows = [("Dispositivo", p.path), ("Disco", p.disk.path), ("Número", p.number),
                ("Tipo", p.kind), ("Início", f"{p.start} bytes ({p.start // p.disk.ss} setores)"),
                ("Fim", f"{p.end} bytes"), ("Tamanho", f"{B.human(p.size, 2)} ({p.size} bytes)"),
                ("Setores", p.size // p.disk.ss), ("Alinhamento 1 MiB", "Sim" if p.start % B.MiB == 0 else "Não"),
                ("Sistema de arquivos", B.fs_display(p.fstype)), ("Versão do FS", p.fsver),
                ("Rótulo", p.label), ("UUID", p.uuid), ("Nome da partição", p.partlabel),
                ("PARTUUID", p.partuuid), ("Tipo de partição", f"{p.parttypename or ''} {p.parttype or ''}"),
                ("Montagem", ", ".join(p.mountpoints) or "—"), ("Swap ativa", "Sim" if p.swap_active else "Não"),
                ("Tamanho do FS", B.human(p.fssize)), ("Usado", B.human(p.fsused)), ("Livre", B.human(p.fsavail)),
                ("Somente leitura", "Sim" if p.ro else "Não"),
                ("Dispositivos dependentes", ", ".join(f"{h['name']} ({h['type']})" for h in p.holders) or "—")]
        if B.ROOT.alive and p.pending != "new":
            try:
                rows.append(("Flags", ", ".join(sorted(B.read_flags(p))) or "—"))
            except Exception:
                pass
        refs = B.find_refs(p) if p.pending != "new" else []
        for f, n, txt in refs:
            rows.append((f"Referência ({os.path.basename(f)}:{n})", txt))
        D.PropsDialog(self, "Propriedades do volume", p.path, rows).exec()

    def _disk_props(self, d: B.Disk):
        raw = d.raw
        rows = [("Dispositivo", d.path), ("Modelo", d.model), ("Fabricante", d.vendor), ("Série", d.serial),
                ("Tamanho", f"{B.human(d.size, 2)} ({d.size} bytes)"), ("Tipo", d.kind_text),
                ("Interface", d.tran), ("Rotacional", "Sim" if d.rota else "Não"),
                ("Removível", "Sim" if d.removable else "Não"), ("Somente leitura", "Sim" if d.ro else "Não"),
                ("Tabela", d.table_text), ("ID da tabela", d.ptuuid), ("Setor lógico", f"{d.ss} bytes"),
                ("Setor físico", f"{d.pss} bytes"), ("Partições", len(d.parts)),
                ("Primeiro setor utilizável", d.first_usable // d.ss),
                ("Último setor utilizável", d.last_usable_end // d.ss - 1),
                ("Revisão firmware", raw.get("rev")), ("WWN", raw.get("wwn")), ("Escalonador", raw.get("sched")),
                ("Estado", raw.get("state"))]
        sm = self.smart.get(d.path)
        if sm and not sm.get("loading"):
            rows.insert(0, ("Saúde (SMART)", self._smart_text(sm)))
        D.PropsDialog(self, "Propriedades do disco", f"Disco {d.index}", rows).exec()
