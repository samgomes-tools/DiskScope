"""Página MONTAGEM: editor do /etc/fstab."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem)
from scopekit.ui import Tree

from .. import backend as B
from .. import theme as T
from .. import dialogs as D


class FstabPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _build_fstab_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar, self.fs_tb, h = self._page_toolbar([
            ("add", "＋ Adicionar", self.fstab_add), ("edit", "✎ Editar", self.fstab_edit),
            ("del", "✕ Remover", self.fstab_del), (None, None, None), ("reload", "⟳ Recarregar", self.load_fstab)])
        self.fs_discard = D.btn("DESCARTAR", "cancel", self.load_fstab)
        self.fs_save = D.btn("Salvar /etc/fstab", "green", self.fstab_save)
        for b in (self.fs_discard, self.fs_save):
            b.setMinimumHeight(32)
            h.addWidget(b)
        v.addWidget(bar)
        info = QLabel("  Volumes montados automaticamente ao iniciar o sistema. Antes de salvar, o DiskScope valida o "
                      "arquivo com findmnt --verify e guarda um backup em /etc/fstab.diskscope-<data>.bak.")
        info.setWordWrap(True)
        info.setContentsMargins(6, 8, 6, 8)
        info.setProperty("muted", True)
        v.addWidget(info)
        self.fs_tree = Tree()
        self.fs_tree.setProperty("flat", True)
        from scopekit.ui import EmptyState
        self.fs_empty = EmptyState(self.fs_tree, "Nenhuma montagem automática",
                                   "Adicione um volume para que ele seja montado sempre que o computador iniciar.",
                                   "boot", ("ADICIONAR VOLUME", "blue", lambda: self.fstab_add()))
        self.fs_tree.setHeaderLabels(["VOLUME", "DISPOSITIVO", "PONTO DE MONTAGEM", "TIPO", "OPÇÕES", "PASS",
                                      "STATUS"])
        self.fs_tree.setAlternatingRowColors(True)
        self.fs_tree.setRootIsDecorated(False)
        self.fs_tree.header().resizeSection(0, 330)
        for i, wdt in ((1, 130), (2, 170), (3, 80), (4, 280), (5, 50)):
            self.fs_tree.header().resizeSection(i, wdt)
        self.fs_tree.itemSelectionChanged.connect(self._fstab_update)
        self.fs_tree.itemDoubleClicked.connect(lambda *_: self.fstab_edit())
        v.addWidget(self.fs_tree, 1)
        return w

    # ============================================================ fstab
    def load_fstab(self):
        self.fs_text = B.read_text("/etc/fstab") or ""
        self.fs_entries = B.parse_fstab(self.fs_text)
        self.fs_removed = set()
        self.fs_dirty = False
        self._fill_fstab()

    def _fill_fstab(self):
        t = self.fs_tree
        t.clear()
        mounted = {}
        try:
            with open("/proc/self/mountinfo") as f:
                for line in f:
                    left = line.partition(" - ")[0].split()
                    mounted[left[4].replace("\\040", " ")] = True
        except OSError:
            pass
        swaps = set()
        try:
            with open("/proc/swaps") as f:
                swaps = {os.path.realpath(l.split()[0]) for l in f.readlines()[1:]}
        except OSError:
            pass
        table = B.spec_table(self.real)
        for i, e in enumerate(self.fs_entries):
            if e.line in self.fs_removed:
                continue
            dev = B.resolve_spec(e.spec, table)
            if e.vfstype == "swap":
                st = "Ativa" if dev in swaps else "Inativa"
            elif e.file in mounted:
                st = "Montado"
            elif dev is None and not e.spec.startswith(("/", "UUID", "LABEL", "PART")):
                st = "—"
            elif dev is None:
                st = "Dispositivo não encontrado"
            else:
                st = "Não montado"
            if e.line < 0:
                st += " · novo"
            it = QTreeWidgetItem([e.spec, dev or "—", e.file, e.vfstype, e.mntops, e.passno, st])
            if st.startswith("Dispositivo não"):
                it.setForeground(6, QColor(T.NEGATIVE))
            if e.line < 0 or getattr(e, "_edited", False):
                it.setForeground(0, QColor(T.NEUTRAL))
            it.setData(0, Qt.UserRole, i)
            t.addTopLevelItem(it)
        self.fs_save.setEnabled(self.fs_dirty)
        self.fs_discard.setEnabled(self.fs_dirty)
        self._fstab_update()

    def _fstab_update(self):
        sel = bool(self.fs_tree.selectedItems())
        self.fs_tb["edit"].setEnabled(sel)
        self.fs_tb["del"].setEnabled(sel)

    def _fstab_devices(self):
        out = []
        for d in self.real:
            for p in d.parts:
                if p.kind == "extended" or not p.uuid or p.fstype in ("crypto_LUKS", "LVM2_member"):
                    continue
                out.append((f"UUID={p.uuid}", f"{p.path} · {B.fs_display(p.fstype)} · {p.label or 'sem rótulo'} · "
                            f"{B.human(p.size)}", p.fstype))
                h = p.luks_open
                if h and h.get("uuid"):
                    out.append((f"UUID={h['uuid']}", f"{h['path']} (dentro de {p.path}) · "
                                f"{B.fs_display(h.get('fstype'))}", h.get("fstype")))
        for vg in self.vgs:
            for lv in vg.lvs:
                if lv.fstype:
                    out.append((lv.path, f"LVM {vg.name}/{lv.name} · {B.fs_display(lv.fstype)}", lv.fstype))
        return out

    def fstab_add(self, preset: B.FstabEntry = None):
        if not self.fs_text and not self.fs_entries:
            self.load_fstab()
        e = preset or B.FstabEntry("", "/mnt/", "auto", "defaults,nofail", "0", "0")
        dlg = D.FstabEntryDialog(self, e, self._fstab_devices(), new=True)
        if dlg.exec():
            v = dlg.value()
            v.line = -1
            if any(x.file == v.file and x.line not in self.fs_removed and v.file != "none" for x in self.fs_entries):
                D.message(self, "Montagem", f"Já existe uma entrada para {v.file}.", "warn")
                return
            self.fs_entries.append(v)
            self.fs_dirty = True
            self._fill_fstab()
            self.status_lbl.setText("Entrada adicionada — clique em “Salvar /etc/fstab” para gravar.")

    def fstab_edit(self):
        its = self.fs_tree.selectedItems()
        if not its:
            return
        i = its[0].data(0, Qt.UserRole)
        e = self.fs_entries[i]
        dlg = D.FstabEntryDialog(self, e, self._fstab_devices(), new=False)
        if dlg.exec():
            v = dlg.value()
            v._edited = True
            self.fs_entries[i] = v
            self.fs_dirty = True
            self._fill_fstab()

    def fstab_del(self):
        its = self.fs_tree.selectedItems()
        if not its:
            return
        i = its[0].data(0, Qt.UserRole)
        e = self.fs_entries[i]
        if e.file in ("/", "/boot", "/boot/efi", "/efi", "/home", "/usr", "/var"):
            if not D.ask(self, "Remover montagem", f"{e.file} é um ponto de montagem do sistema. Removê-lo pode "
                         "impedir o computador de iniciar. Remover mesmo assim?",
                         [("CANCELAR", "cancel", None), ("REMOVER", "danger", True)], "warn"):
                return
        if e.line < 0:
            self.fs_entries.pop(i)
        else:
            self.fs_removed.add(e.line)
        self.fs_dirty = True
        self._fill_fstab()

    def fstab_save(self):
        if not self.fs_dirty or not self.need_root():
            return
        new = B.build_fstab(self.fs_text, [e for e in self.fs_entries if e.line not in self.fs_removed],
                            self.fs_removed)
        dirs = sorted({e.file for e in self.fs_entries if e.line not in self.fs_removed and e.file.startswith("/")
                       and e.vfstype != "swap" and not os.path.exists(e.file)})
        import difflib
        diff = "".join(difflib.unified_diff(self.fs_text.splitlines(True), new.splitlines(True),
                                            "/etc/fstab (atual)", "/etc/fstab (novo)"))
        if D.ask(self, "Salvar /etc/fstab", "Revise as mudanças. O arquivo será validado antes de ser gravado e um "
                 "backup do atual será guardado." + (f"\n\nPastas que serão criadas: {', '.join(dirs)}" if dirs else ""),
                 [("CANCELAR", "cancel", None), ("SALVAR", "green", True)], "question", detail=diff) is None:
            return
        self.log("\n===== Salvar /etc/fstab =====")
        rc, out = B.ROOT.write_fstab(new, dirs, lambda l, cr=False: self.log(l))
        if rc == 0:
            D.message(self, "Montagem automática", "/etc/fstab salvo com sucesso.", "ok", detail=out)
            self.load_fstab()
        else:
            D.message(self, "Montagem automática", "O fstab não foi alterado.", "error", detail=out)
