"""Página LVM: grupos e volumes lógicos."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt

from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem,
                               QFrame, QComboBox)
from scopekit.ui import Tree

from .. import backend as B
from .. import theme as T
from .. import dialogs as D


SECONDARY = {"vgadd", "vgdel", "lvdel", "lvact", "lvref", "ref", "reload", "stop", "remove", "conf", "restore",
             "ro", "default"}


class LvmPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _page_toolbar(self, buttons):
        bar = QFrame()
        bar.setObjectName("Toolbar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 4, 10, 4)
        h.setSpacing(2)
        out = {}
        for key, text, slot in buttons:
            if key is None:
                sep = QFrame()
                sep.setFixedSize(1, 22)
                sep.setStyleSheet(f"background:{T.BORDER}")
                h.addSpacing(5)
                h.addWidget(sep)
                h.addSpacing(5)
                continue
            b = D.btn(text, "tool", slot)
            b.setMinimumHeight(32)
            b.setProperty("prio", key not in SECONDARY)
            out[key] = b
            h.addWidget(b)
        h.addStretch(1)
        self.register_bar(bar, out.values())
        return bar, out, h

    def _build_lvm_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar, self.lvm_tb, _ = self._page_toolbar([
            ("vgnew", "＋ Novo grupo", self.lvm_vg_new), ("vgadd", "⊕ Adicionar partição", self.lvm_vg_add),
            ("vgdel", "✕ Remover grupo", self.lvm_vg_del), (None, None, None),
            ("lvnew", "⊞ Novo volume lógico", self.lvm_lv_new), ("lvext", "⇔ Estender", self.lvm_lv_ext),
            ("lvdel", "⊟ Remover volume", self.lvm_lv_del), ("lvact", "⏻ Ativar/Desativar", self.lvm_lv_act),
            ("lvmnt", "⏏ Montar/Desmontar", self.lvm_lv_mount), (None, None, None),
            ("lvref", "⟳ Atualizar", self.refresh_lvm)])
        v.addWidget(bar)
        self.lvm_note = QLabel("")
        self.lvm_note.setWordWrap(True)
        self.lvm_note.setContentsMargins(14, 8, 14, 8)
        self.lvm_note.setStyleSheet(f"color:{T.NEUTRAL}")
        v.addWidget(self.lvm_note)
        self.lvm_tree = Tree()
        self.lvm_tree.setProperty("flat", True)
        from scopekit.ui import EmptyState
        self.lvm_empty = EmptyState(self.lvm_tree, "Nenhum grupo de volumes",
                                    "Um grupo junta uma ou mais partições num espaço único, onde você cria volumes "
                                    "lógicos que podem crescer depois.", "golvm",
                                    ("NOVO GRUPO", "blue", lambda: self.lvm_vg_new()))
        self.lvm_tree.setHeaderLabels(["GRUPO / VOLUME", "TAMANHO", "LIVRE", "SISTEMA DE ARQUIVOS", "MONTAGEM",
                                       "ESTADO", "CAMINHO / PARTIÇÕES"])
        self.lvm_tree.setAlternatingRowColors(True)
        self.lvm_tree.header().resizeSection(0, 260)
        for i, wdt in ((1, 100), (2, 100), (3, 150), (4, 160), (5, 90)):
            self.lvm_tree.header().resizeSection(i, wdt)
        self.lvm_tree.itemSelectionChanged.connect(self._lvm_update)
        v.addWidget(self.lvm_tree, 1)
        v.addWidget(QLabel("  O LVM junta partições em grupos e permite criar volumes lógicos flexíveis, que "
                           "podem ser estendidos depois. Crie partições sem formatação na aba Discos para usar aqui."))
        return w

    # ============================================================ LVM
    def refresh_lvm(self):
        notes = []
        if not B.which("lvm"):
            notes.append("O pacote lvm2 não está instalado (Ferramentas → Instalar ausentes).")
        elif not B.ROOT.alive:
            notes.append("Autentique-se como administrador para ver e gerenciar os grupos LVM.")
        if not B.dm_available():
            notes.append("O kernel não tem device-mapper disponível: volumes lógicos não podem ser ativados.")
        self.lvm_note.setText("\n".join(notes))
        self.lvm_note.setVisible(bool(notes))
        try:
            self.vgs = B.lvm_scan()
        except Exception as e:
            self.log(f"[lvm] {e}")
            self.vgs = []
        t = self.lvm_tree
        t.clear()
        for vg in self.vgs:
            it = QTreeWidgetItem([f"▣  {vg.name}", B.human(vg.size), B.human(vg.free), "", "", "",
                                  ", ".join(p for p, _, _ in vg.pvs)])
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
            it.setData(0, Qt.UserRole, ("vg", vg.name))
            t.addTopLevelItem(it)
            for lv in vg.lvs:
                c = QTreeWidgetItem([f"   {lv.name}", B.human(lv.size), "", B.fs_display(lv.fstype) if lv.fstype
                                     else "—", ", ".join(lv.mountpoints) or "—", "Ativo" if lv.active else "Inativo",
                                     lv.path])
                c.setData(0, Qt.UserRole, ("lv", vg.name, lv.name))
                it.addChild(c)
        t.expandAll()
        self._lvm_update()

    def _lvm_sel(self):
        its = self.lvm_tree.selectedItems()
        data = its[0].data(0, Qt.UserRole) if its else None
        if not data:
            return None, None
        vg = next((v for v in self.vgs if v.name == data[1]), None)
        lv = next((x for x in vg.lvs if x.name == data[2]), None) if vg and data[0] == "lv" else None
        return vg, lv

    def _lvm_update(self):
        vg, lv = self._lvm_sel()
        ok = B.ROOT.alive and bool(B.which("lvm"))
        dm = B.dm_available()
        en = {"vgnew": ok, "vgadd": ok and bool(vg), "vgdel": ok and bool(vg) and not lv,
              "lvnew": ok and dm and bool(vg) and vg.free > 4 * B.MiB, "lvext": ok and dm and bool(lv) and vg.free > 0,
              "lvdel": ok and bool(lv) and not lv.mountpoints, "lvact": ok and dm and bool(lv),
              "lvmnt": bool(lv) and lv.active and bool(lv.fstype), "lvref": True}
        for k, b in self.lvm_tb.items():
            b.setEnabled(en.get(k, False) and not self.busy)

    def _lvm_candidates(self):
        cands = []
        for pv in B.free_pvs():
            cands.append((pv, "volume físico livre", True))
        known = {c[0] for c in cands}
        for d in self.real:
            for p in d.parts:
                if p.path in known or p.kind == "extended" or p.in_use or p.is_pv or p.is_system or p.is_boot:
                    continue
                cands.append((p.path, f"{B.human(p.size)} · {B.fs_display(p.fstype)}" +
                              (" (dados serão apagados)" if p.fstype else ""), False))
        return cands

    def lvm_vg_new(self):
        if not self.need_root():
            return
        dlg = D.VGCreateDialog(self, self._lvm_candidates())
        if not dlg.exec():
            return
        name, chosen = dlg.values()
        steps = []
        for path, is_pv in chosen:
            if not is_pv:
                p = next(p for d in self.real for p in d.parts if p.path == path)
                steps += B.plan_pvcreate(p)
        steps += B.plan_vgcreate(name, [p for p, _ in chosen])
        self.run_plan("Criar grupo de volumes", steps, danger=True)
        self.refresh_lvm()

    def lvm_vg_add(self):
        vg, _ = self._lvm_sel()
        cands = self._lvm_candidates()
        if not vg or not cands:
            D.message(self, "LVM", "Não há partições livres para adicionar.", "info")
            return
        holder = {}

        def extra(dlg):
            cb = QComboBox()
            for path, desc, is_pv in cands:
                cb.addItem(f"{path} — {desc}", (path, is_pv))
            holder["cb"] = cb
            dlg.body.addWidget(cb)

        dlg = D.SimpleConfirm(self, "Adicionar partição ao grupo", f"Grupo {vg.name}",
                              "Escolha a partição. Ela passa a fazer parte do grupo (os dados nela serão perdidos).",
                              "ADICIONAR", "danger", extra=extra)
        if not dlg.exec():
            return
        path, is_pv = holder["cb"].currentData()
        steps = []
        if not is_pv:
            p = next(p for d in self.real for p in d.parts if p.path == path)
            steps += B.plan_pvcreate(p)
        steps += B.plan_vgextend(vg.name, path)
        self.run_plan("Estender grupo de volumes", steps, skip_confirm=True)
        self.refresh_lvm()

    def lvm_vg_del(self):
        vg, _ = self._lvm_sel()
        if not vg:
            return
        dlg = D.TypedConfirm(self, "Remover grupo", vg.name, f"Remove o grupo {vg.name} e TODOS os seus "
                             f"{len(vg.lvs)} volume(s) lógico(s). Os dados serão perdidos.", vg.name, "REMOVER")
        if dlg.exec():
            self.run_plan("Remover grupo de volumes", B.plan_vgremove(vg), skip_confirm=True)
            self.refresh_lvm()

    def lvm_lv_new(self):
        vg, _ = self._lvm_sel()
        if not vg:
            return
        dlg = D.LVDialog(self, vg)
        if dlg.exec():
            self.run_plan("Criar volume lógico", B.plan_lvcreate(vg.name, dlg.name.text().strip(),
                                                                  dlg.size.value() * B.MiB, dlg.fs.currentData(),
                                                                  dlg.lbl.text().strip()), skip_confirm=True)
            self.refresh_lvm()

    def lvm_lv_ext(self):
        vg, lv = self._lvm_sel()
        if not lv:
            return
        dlg = D.LVDialog(self, vg, lv)
        if dlg.exec():
            self.run_plan("Estender volume lógico", B.plan_lvextend(lv, dlg.size.value() * B.MiB), skip_confirm=True)
            self.refresh_lvm()

    def lvm_lv_del(self):
        vg, lv = self._lvm_sel()
        if not lv:
            return
        dlg = D.SimpleConfirm(self, "Remover volume lógico", lv.path, "Os dados deste volume lógico serão perdidos.",
                              "REMOVER", check="Entendo que os dados serão perdidos")
        if dlg.exec():
            self.run_plan("Remover volume lógico", B.plan_lvremove(lv), skip_confirm=True)
            self.refresh_lvm()

    def lvm_lv_act(self):
        vg, lv = self._lvm_sel()
        if lv:
            if lv.active and lv.mountpoints:
                D.message(self, "LVM", "Desmonte o volume lógico antes de desativá-lo.", "warn")
                return
            self.run_plan("Ativar/desativar volume", B.plan_lvactivate(lv, not lv.active), skip_confirm=True)
            self.refresh_lvm()

    def lvm_lv_mount(self):
        vg, lv = self._lvm_sel()
        if not lv:
            return
        path = os.path.realpath(lv.path)
        if lv.mountpoints:
            self._user_call(B.unmount, None, False, path, title="Desmontar")
        else:
            self._user_call(B.mount, None, path, title="Montar")
