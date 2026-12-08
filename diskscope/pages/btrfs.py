"""Página BTRFS: subvolumes e snapshots."""
from __future__ import annotations

import datetime

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QComboBox
from scopekit.ui import Tree

from .. import backend as B
from .. import theme as T
from .. import dialogs as D


class BtrfsPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _build_btrfs_page(self):
        self.bt_part, self.bt_root, self.bt_subs = None, None, []
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar, self.bt_tb, h = self._page_toolbar([
            ("new", "＋ Novo subvolume", self.bt_new), ("snap", "📸 Snapshot", self.bt_snapshot),
            ("restore", "↺ Restaurar cópia gravável", self.bt_restore), ("del", "✕ Apagar", self.bt_delete),
            (None, None, None), ("default", "★ Definir como padrão", self.bt_default),
            ("ro", "🔒 Somente leitura", self.bt_toggle_ro), (None, None, None),
            ("ref", "⟳ Atualizar", self.bt_refresh)])
        v.addWidget(bar)
        row = QHBoxLayout()
        row.setContentsMargins(14, 10, 14, 10)
        row.addWidget(QLabel("Sistema de arquivos Btrfs:"))
        self.bt_combo = QComboBox()
        self.bt_combo.setMinimumWidth(420)
        row.addWidget(self.bt_combo)
        self.bt_open_btn = D.btn("ABRIR", "blue", self.bt_open)
        self.bt_open_btn.setMinimumHeight(32)
        row.addWidget(self.bt_open_btn)
        self.bt_close_btn = D.btn("FECHAR", "cancel", self.bt_close)
        self.bt_close_btn.setMinimumHeight(32)
        row.addWidget(self.bt_close_btn)
        self.bt_info = QLabel("")
        self.bt_info.setProperty("muted", True)
        row.addWidget(self.bt_info, 1)
        v.addLayout(row)
        self.bt_tree = Tree()
        self.bt_tree.setProperty("flat", True)
        self.bt_tree.setHeaderLabels(["SUBVOLUME", "ID", "TIPO", "SOMENTE LEITURA", "PADRÃO", "MONTADO EM"])
        self.bt_tree.setRootIsDecorated(False)
        self.bt_tree.setAlternatingRowColors(True)
        self.bt_tree.header().resizeSection(0, 360)
        for i, wdt in ((1, 70), (2, 110), (3, 130), (4, 80)):
            self.bt_tree.header().resizeSection(i, wdt)
        self.bt_tree.itemSelectionChanged.connect(self._bt_update)
        from scopekit.ui import EmptyState
        self.bt_empty = EmptyState(self.bt_tree, "Nenhum Btrfs aberto",
                                   "Escolha um volume Btrfs acima e clique em “Abrir” para ver e gerenciar os subvolumes "
                                   "e snapshots.", "camera")
        v.addWidget(self.bt_tree, 1)
        tip = QLabel("  Snapshots guardam o estado de um subvolume num instante, quase sem ocupar espaço. "
                     "“Abrir” monta o topo do Btrfs em /mnt/diskscope para administrar os subvolumes.")
        tip.setWordWrap(True)
        tip.setProperty("muted", True)
        v.addWidget(tip)
        return w

    def _bt_parts(self):
        return [p for d in self.real for p in d.parts if B.fs_key(p.fstype) == "btrfs"]

    def refresh_btrfs_list(self):
        cur = self.bt_part.path if self.bt_part else self.bt_combo.currentData()
        self.bt_combo.blockSignals(True)
        self.bt_combo.clear()
        for p in self._bt_parts():
            self.bt_combo.addItem(f"{p.path} · {p.label or 'sem rótulo'} · {B.human(p.size)}" +
                                  (f" · montado em {p.mountpoints[0]}" if p.mountpoints else ""), p.path)
        if self.bt_combo.count() == 0:
            self.bt_combo.addItem("Nenhum Btrfs encontrado", None)
            self.bt_empty.set_text("Nenhum volume Btrfs", "Formate uma partição como Btrfs na aba Discos para usar "
                                   "subvolumes e snapshots.")
        else:
            self.bt_empty.set_text("Nenhum Btrfs aberto", "Escolha um volume Btrfs acima e clique em “Abrir” para ver "
                                   "e gerenciar os subvolumes e snapshots.")
        i = self.bt_combo.findData(cur)
        if i >= 0:
            self.bt_combo.setCurrentIndex(i)
        self.bt_combo.blockSignals(False)
        self._bt_update()

    def _bt_selected_part(self):
        path = self.bt_combo.currentData()
        return next((p for p in self._bt_parts() if p.path == path), None)

    def bt_open(self):
        p = self._bt_selected_part()
        if not p or not self.need_root():
            return
        if self.bt_part and self.bt_part.path != p.path:
            B.btrfs_close(self.bt_part)
        rc, root = B.btrfs_open(p)
        if rc:
            D.message(self, "Btrfs", f"Não foi possível abrir {p.path}.", "error", detail=root)
            return
        self.bt_part, self.bt_root = p, root
        self.log(f"[btrfs] {p.path} aberto em {root}")
        self.bt_refresh()

    def bt_close(self):
        if self.bt_part:
            rc, out = B.btrfs_close(self.bt_part)
            if rc:
                D.message(self, "Btrfs", "Não foi possível fechar (algum programa usa a pasta).", "warn", detail=out)
                return
        self.bt_part, self.bt_root, self.bt_subs = None, None, []
        self.bt_tree.clear()
        self.bt_info.setText("")
        self._bt_update()

    def bt_refresh(self):
        self.refresh_btrfs_list()
        if not (self.bt_part and self.bt_root and B.ROOT.alive):
            return
        try:
            self.bt_subs = B.btrfs_list(self.bt_part, self.bt_root)
            u = B.btrfs_usage(self.bt_root)
        except B.AuthError as e:
            D.message(self, "Btrfs", str(e), "error")
            return
        t = self.bt_tree
        t.clear()
        top = QTreeWidgetItem(["(topo do sistema de arquivos)", "5", "raiz", "—", "★" if not any(s.default for s in
                                                                                             self.bt_subs) else "",
                               ""])
        top.setForeground(0, QColor(T.MUTED))
        t.addTopLevelItem(top)
        for s in sorted(self.bt_subs, key=lambda x: x.path):
            it = QTreeWidgetItem([s.path, str(s.id), "snapshot" if s.snapshot else "subvolume",
                                  "Sim" if s.readonly else "Não", "★" if s.default else "", ", ".join(s.mounts) or "—"])
            if s.snapshot:
                it.setForeground(2, QColor(T.ACCENT))
            if s.default:
                it.setForeground(4, QColor(T.NEUTRAL))
            it.setData(0, Qt.UserRole, s.id)
            t.addTopLevelItem(it)
        if u:
            self.bt_info.setText(f"Aberto em {self.bt_root} · usado {B.human(u.get('used'))} de "
                                 f"{B.human(u.get('size'))} · livre ≈ {B.human(u.get('free'))}")
        self._bt_update()

    def _bt_sel(self):
        its = self.bt_tree.selectedItems()
        sid = its[0].data(0, Qt.UserRole) if its else None
        return next((s for s in self.bt_subs if s.id == sid), None)

    def _bt_update(self):
        opened = bool(self.bt_root)
        s = self._bt_sel()
        has = self.bt_combo.currentData() is not None
        self.bt_open_btn.setEnabled(has and not (opened and self.bt_part and
                                                 self.bt_part.path == self.bt_combo.currentData()))
        self.bt_close_btn.setEnabled(opened)
        en = {"new": opened, "snap": opened and bool(s), "restore": opened and bool(s) and s.snapshot,
              "del": opened and bool(s) and not s.mounts and not s.default, "default": opened and bool(s),
              "ro": opened and bool(s) and not s.mounts, "ref": True}
        for k, b in self.bt_tb.items():
            b.setEnabled(en.get(k, False) and not self.busy)
        if s and "ro" in self.bt_tb:
            self._tool_text(self.bt_tb["ro"], "🔓 Tornar gravável" if s.readonly else "🔒 Somente leitura")

    def _bt_run(self, title, steps):
        self.run_plan(title, steps, skip_confirm=True)
        self.bt_refresh()

    def bt_new(self):
        dlg = D.SubvolDialog(self, "Novo subvolume", self.bt_part.path, "Nome do subvolume:", "@novo")
        if dlg.exec():
            self._bt_run("Criar subvolume", B.plan_subvol_create(self.bt_root, dlg.text()))

    def bt_snapshot(self):
        s = self._bt_sel()
        name = f".snapshots/{s.path.replace('/', '_')}-{datetime.datetime.now():%Y%m%d-%H%M}"
        dlg = D.SubvolDialog(self, "Criar snapshot", f"Origem: {s.path}", "Nome do snapshot:", name, readonly_opt=True)
        if dlg.exec():
            self._bt_run("Criar snapshot", B.plan_snapshot(self.bt_root, s, dlg.text(), dlg.ro.isChecked()))

    def bt_restore(self):
        s = self._bt_sel()
        base = s.path.split("/")[-1].rsplit("-", 2)[0] or "restaurado"
        dlg = D.SubvolDialog(self, "Restaurar snapshot", f"Snapshot: {s.path}",
                             "Cria um subvolume gravável com o conteúdo do snapshot. Nome:",
                             f"{base}-restaurado-{datetime.datetime.now():%Y%m%d}")
        dlg.body.insertWidget(dlg.body.count() - 1, D.label(
            "Para voltar o sistema a este ponto, depois você pode definir o novo subvolume como padrão ou ajustar a "
            "opção subvol= no fstab/carregador de boot.", muted=True))
        if dlg.exec():
            self._bt_run("Restaurar snapshot", B.plan_snapshot(self.bt_root, s, dlg.text(), False))

    def bt_delete(self):
        s = self._bt_sel()
        if D.ask(self, "Apagar subvolume", f"Apagar {'o snapshot' if s.snapshot else 'o subvolume'} {s.path} e todo "
                 "o seu conteúdo?", [("CANCELAR", "cancel", None), ("APAGAR", "danger", True)], "warn"):
            self._bt_run("Apagar subvolume", B.plan_subvol_delete(self.bt_root, s))

    def bt_default(self):
        s = self._bt_sel()
        if D.ask(self, "Subvolume padrão", f"Definir {s.path} como subvolume padrão? Ele passa a ser montado quando "
                 "nenhuma opção subvol= for informada (pode mudar o que o sistema monta na inicialização).",
                 [("CANCELAR", "cancel", None), ("DEFINIR", "blue", True)], "warn"):
            self._bt_run("Definir subvolume padrão", B.plan_subvol_default(self.bt_root, s))

    def bt_toggle_ro(self):
        s = self._bt_sel()
        self._bt_run("Alterar somente leitura", B.plan_subvol_ro(self.bt_root, s, not s.readonly))
