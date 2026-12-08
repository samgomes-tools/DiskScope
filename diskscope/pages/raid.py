"""Página RAID: arrays de RAID por software (mdadm)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem, QComboBox
from scopekit.ui import Tree

from .. import backend as B
from .. import theme as T
from .. import dialogs as D


class RaidPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _build_raid_page(self):
        self.md_arrays = []
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar, self.md_tb, _ = self._page_toolbar([
            ("new", "＋ Novo RAID", self.md_new), ("assemble", "⏵ Ativar RAIDs", self.md_assemble),
            ("stop", "⏹ Parar", self.md_stop), (None, None, None),
            ("add", "⊕ Adicionar partição", self.md_add), ("remove", "⊖ Retirar membro", self.md_remove),
            ("destroy", "✕ Apagar RAID", self.md_destroy), (None, None, None),
            ("conf", "⧉ Copiar configuração", self.md_conf), ("ref", "⟳ Atualizar", self.refresh_raid)])
        v.addWidget(bar)
        self.md_note = QLabel("")
        self.md_note.setWordWrap(True)
        self.md_note.setContentsMargins(14, 8, 14, 8)
        self.md_note.setStyleSheet(f"color:{T.NEUTRAL}")
        v.addWidget(self.md_note)
        self.md_tree = Tree()
        self.md_tree.setProperty("flat", True)
        from scopekit.ui import EmptyState
        self.md_empty = EmptyState(self.md_tree, "Nenhum RAID ativo",
                                   "Combine partições de discos diferentes para ganhar velocidade (RAID 0) ou proteção "
                                   "contra falha de um disco (RAID 1, 5, 6, 10).", "layers",
                                   ("NOVO RAID", "blue", lambda: self.md_new()))
        self.md_tree.setHeaderLabels(["RAID / MEMBRO", "NÍVEL", "ESTADO", "TAMANHO", "DISCOS", "SINCRONIZAÇÃO"])
        self.md_tree.setAlternatingRowColors(True)
        self.md_tree.header().resizeSection(0, 280)
        for i, wdt in ((1, 90), (2, 170), (3, 110), (4, 90)):
            self.md_tree.header().resizeSection(i, wdt)
        self.md_tree.itemSelectionChanged.connect(self._md_update)
        v.addWidget(self.md_tree, 1)
        tip = QLabel("  RAID 1 espelha os dados em dois ou mais discos; se um falhar, o outro continua funcionando. "
                     "RAID não substitui backup.")
        tip.setWordWrap(True)
        tip.setProperty("muted", True)
        v.addWidget(tip)
        return w

    def refresh_raid(self):
        notes = []
        if not B.which("mdadm"):
            notes.append("O pacote mdadm não está instalado (aba Diagnóstico → Instalar opcionais).")
        if not B.md_available():
            notes.append("O kernel não está com o driver de RAID (md) carregado — ele é carregado ao criar ou ativar "
                         "um RAID.")
        if not B.ROOT.alive:
            notes.append("Autentique-se como administrador para gerenciar RAIDs.")
        self.md_note.setText("\n".join(notes))
        self.md_note.setVisible(bool(notes))
        self.md_arrays = B.md_scan()
        t = self.md_tree
        t.clear()
        for a in self.md_arrays:
            state = "inativo" if not a.active else ("DEGRADADO" if a.degraded else ("sincronizando" if a.sync
                                                                                   else "íntegro"))
            it = QTreeWidgetItem([f"▣  {a.path}", a.level.upper(), state, B.human(a.blocks * 1024) if a.blocks else "—",
                                  f"{len(a.members)} {a.status}", a.sync or "—"])
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
            it.setForeground(2, QColor(T.NEGATIVE if a.degraded or not a.active else
                                       (T.NEUTRAL if a.sync else T.POSITIVE)))
            it.setData(0, Qt.UserRole, ("md", a.name))
            t.addTopLevelItem(it)
            for dev, st in a.members:
                c = QTreeWidgetItem([f"   {dev}", "", st, "", "", ""])
                if st != "ativo":
                    c.setForeground(2, QColor(T.NEGATIVE if st == "com defeito" else T.MUTED))
                c.setData(0, Qt.UserRole, ("dev", a.name, dev))
                it.addChild(c)
        t.expandAll()
        self._md_update()

    def _md_sel(self):
        its = self.md_tree.selectedItems()
        data = its[0].data(0, Qt.UserRole) if its else None
        if not data:
            return None, None
        a = next((x for x in self.md_arrays if x.name == data[1]), None)
        return a, (data[2] if data[0] == "dev" else None)

    def _md_update(self):
        a, dev = self._md_sel()
        ok = B.ROOT.alive and bool(B.which("mdadm"))
        en = {"new": ok, "assemble": ok, "stop": ok and bool(a) and a.active, "add": ok and bool(a),
              "remove": ok and bool(dev), "destroy": ok and bool(a), "conf": ok and bool(self.md_arrays), "ref": True}
        for k, b in self.md_tb.items():
            b.setEnabled(en.get(k, False) and not self.busy)

    def _md_candidates(self):
        return [p for d in self.real for p in d.parts
                if p.kind != "extended" and not p.in_use and not p.is_system and not p.is_boot
                and p.fstype != "linux_raid_member"]

    def _md_run(self, title, steps, danger=False):
        self.run_plan(title, steps, danger=danger, skip_confirm=not danger)
        self.refresh_raid()

    def md_new(self):
        if not self.need_root():
            return
        dlg = D.RaidCreateDialog(self, self._md_candidates())
        if dlg.exec():
            name, level, paths, fs, lbl = dlg.values()
            parts = [p for d in self.real for p in d.parts if p.path in paths]
            self._md_run("Criar RAID", B.plan_md_create(name, level, parts, fs, lbl), danger=True)

    def md_assemble(self):
        self._md_run("Ativar RAIDs", B.plan_md_assemble())

    def md_stop(self):
        a, _ = self._md_sel()
        self._md_run("Parar RAID", B.plan_md_stop(a))

    def md_add(self):
        a, _ = self._md_sel()
        cands = self._md_candidates()
        if not cands:
            D.message(self, "RAID", "Não há partições livres para adicionar.", "info")
            return
        holder = {}

        def extra(dlg):
            cb = QComboBox()
            for p in cands:
                cb.addItem(f"{p.path} — {B.human(p.size)} · {B.fs_display(p.fstype)}", p.path)
            holder["cb"] = cb
            dlg.body.addWidget(cb)

        dlg = D.SimpleConfirm(self, "Adicionar ao RAID", a.path, "A partição entra no RAID (como reserva ou para "
                              "substituir um disco com defeito). Os dados nela serão apagados.", "ADICIONAR", "danger",
                              extra=extra)
        if dlg.exec():
            p = next(x for x in cands if x.path == holder["cb"].currentData())
            self._md_run("Adicionar ao RAID", B.plan_md_add(a, p))

    def md_remove(self):
        a, dev = self._md_sel()
        if D.ask(self, "Retirar membro", f"Marcar {dev} como com defeito e retirá-lo do {a.name}? O RAID continua "
                 "funcionando se ainda tiver redundância.", [("CANCELAR", "cancel", None), ("RETIRAR", "danger", True)],
                 "warn"):
            self._md_run("Retirar membro do RAID", B.plan_md_remove(a, dev))

    def md_destroy(self):
        a, _ = self._md_sel()
        dlg = D.TypedConfirm(self, "Apagar RAID", a.path, f"Para o {a.name} e apaga os metadados RAID de "
                             f"{len(a.members)} partição(ões). Os dados do RAID ficarão inacessíveis.", a.name,
                             "APAGAR RAID")
        if dlg.exec():
            self._md_run("Apagar RAID", B.plan_md_destroy(a))

    def md_conf(self):
        txt = B.md_config_text()
        QGuiApplication.clipboard().setText(txt)
        D.message(self, "Configuração do RAID", "As linhas abaixo foram copiadas. Para montar os RAIDs sempre na "
                  "inicialização, adicione-as ao /etc/mdadm.conf (Arch, Fedora, openSUSE) ou "
                  "/etc/mdadm/mdadm.conf (Debian/Ubuntu) e atualize o initramfs.", "info", detail=txt or "(vazio)")
