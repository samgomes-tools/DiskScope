"""Diálogos do DiskScope."""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QWidget,
                               QSpinBox, QSlider, QComboBox, QLineEdit, QCheckBox, QGridLayout,
                               QPlainTextEdit, QProgressBar, QTreeWidget, QTreeWidgetItem, QListWidget,
                               QListWidgetItem, QRadioButton, QHeaderView, QFileDialog)
from scopekit.ui import Tree

from scopekit.ui import (btn, label, ScopeDialog, PasswordBox, PropsDialog, MessageDialog,  # noqa: F401
                         message, ask)
from . import backend as B
from . import system as S
from . import theme as T
from .widgets import SplitPreview


_REEXPORTS = (PropsDialog, MessageDialog, message, ask)   # usados pela janela principal via D.*


def mib(b: int) -> int:
    return int(b // B.MiB)



class SizeEditor(QWidget):
    """Spinbox + slider em MiB."""
    changed = Signal(int)

    def __init__(self, lo: int, hi: int, val: int, slider=True):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.spin = QSpinBox()
        self.spin.setRange(lo, max(lo, hi))
        self.spin.setSuffix(" MiB")
        self.spin.setValue(val)
        self.spin.setMinimumWidth(150)
        self.gib = QLabel()
        self.gib.setProperty("muted", True)
        row.addWidget(self.spin)
        row.addWidget(self.gib)
        row.addStretch(1)
        lay.addLayout(row)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(lo, max(lo, hi))
        self.slider.setValue(val)
        self.slider.setVisible(slider)
        lay.addWidget(self.slider)
        self.spin.valueChanged.connect(self._spin)
        self.slider.valueChanged.connect(self.spin.setValue)
        self._spin(val)

    def _spin(self, v):
        self.slider.blockSignals(True)
        self.slider.setValue(v)
        self.slider.blockSignals(False)
        self.gib.setText(f"= {B.human(v * B.MiB, 2)}")
        self.changed.emit(v)

    def set_range(self, lo, hi):
        self.spin.setRange(lo, max(lo, hi))
        self.slider.setRange(lo, max(lo, hi))

    def value(self) -> int:
        return self.spin.value()


def fs_combo(include_none=True, current=None) -> QComboBox:
    cb = QComboBox()
    for key, info in B.FILESYSTEMS.items():
        if key == "none" and not include_none:
            continue
        ok = all(B.which(t) for t in info.tools)
        text = info.name if ok else f"{info.name}  (instale {S.pkg_for_tool(info.tools[0])})"
        cb.addItem(text, key)
        if not ok:
            cb.model().item(cb.count() - 1).setEnabled(False)
    if current:
        i = cb.findData(current)
        if i >= 0:
            cb.setCurrentIndex(i)
    return cb


def refs_text(refs) -> str:
    if not refs:
        return ""
    lines = [f"• {f} (linha {n}): {txt}" for f, n, txt in refs[:8]]
    more = f"\n… e mais {len(refs) - 8}" if len(refs) > 8 else ""
    return "\n".join(lines) + more


def add_refs_warning(dlg: ScopeDialog, p: B.Partition, verb: str):
    """Aviso de partição de boot e de referências em fstab/crypttab/carregador de boot."""
    try:
        refs = B.find_refs(p)
    except Exception:
        refs = []
    if p.is_boot:
        dlg.body.addWidget(label(f"⚠  Esta é uma partição de inicialização (EFI//boot). {verb} pode impedir o "
                                 "computador de iniciar.", danger=True))
    if refs:
        dlg.body.addWidget(label(f"Esta partição é citada em arquivos de montagem/boot. Depois de {verb.lower()}, "
                                 "atualize essas linhas:", warn=True))
        box = QPlainTextEdit(refs_text(refs))
        box.setObjectName("Console")
        box.setReadOnly(True)
        box.setMaximumHeight(110)
        dlg.body.addWidget(box)
    return refs


# ================================================================= novo volume
class NewVolumeDialog(ScopeDialog):
    def __init__(self, parent, disk: B.Disk, seg: B.Free):
        super().__init__(parent, "Novo volume",
                         f"Disco {disk.index} ({disk.name}) · espaço não alocado de {B.human(seg.size)}", 580)
        self.disk, self.seg = disk, seg
        maxm = max(1, mib(seg.size) - (2 if seg.in_extended else 1))
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(10)
        r = 0
        g.addWidget(label("Tamanho do volume", h2=True), r, 0, 1, 2)
        r += 1
        self.size = SizeEditor(1, maxm, maxm)
        g.addWidget(self.size, r, 0, 1, 2)
        r += 1
        g.addWidget(QLabel("Espaço livre antes:"), r, 0)
        self.before = QSpinBox()
        self.before.setRange(0, maxm - 1)
        self.before.setSuffix(" MiB")
        g.addWidget(self.before, r, 1)
        r += 1
        g.addWidget(QLabel("Tipo de partição:"), r, 0)
        self.kind = QComboBox()
        if disk.pttype == "gpt":
            self.kind.addItem("Partição GPT", "primary")
        elif seg.in_extended:
            self.kind.addItem("Unidade lógica", "logical")
        elif disk.primaries_count() < 4:
            self.kind.addItem("Partição primária", "primary")
            if not disk.extended:
                self.kind.addItem("Partição estendida", "extended")
        g.addWidget(self.kind, r, 1)
        r += 1
        g.addWidget(label("Formatação", h2=True), r, 0, 1, 2)
        r += 1
        g.addWidget(QLabel("Sistema de arquivos:"), r, 0)
        self.fs = fs_combo(current="ext4")
        g.addWidget(self.fs, r, 1)
        r += 1
        g.addWidget(QLabel("Rótulo do volume:"), r, 0)
        self.lbl = QLineEdit()
        self.lbl.setPlaceholderText("ex.: Dados")
        g.addWidget(self.lbl, r, 1)
        r += 1
        self.name_lbl = QLabel("Nome da partição (GPT):")
        self.name = QLineEdit()
        self.name.setPlaceholderText("opcional")
        g.addWidget(self.name_lbl, r, 0)
        g.addWidget(self.name, r, 1)
        self.name_lbl.setVisible(disk.pttype == "gpt")
        self.name.setVisible(disk.pttype == "gpt")
        self.body.addLayout(g)
        self.enc = QCheckBox("Criptografar o volume (LUKS2) — pede a senha para abrir")
        self.enc.setEnabled(bool(B.which("cryptsetup")))
        if not B.which("cryptsetup"):
            self.enc.setText(self.enc.text() + f"  (instale {S.pkg_for_tool('cryptsetup')})")
        self.body.addWidget(self.enc)
        self.pw = PasswordBox()
        self.pw.setVisible(False)
        self.body.addWidget(self.pw)
        self.preview = SplitPreview()
        self.body.addWidget(self.preview)
        self.err = label("", danger=True)
        self.body.addWidget(self.err)
        self.add_buttons("ADICIONAR À FILA")
        if self.kind.count() == 0:
            self.err.setText("O disco MBR já possui 4 partições primárias. Exclua uma ou use GPT.")
            self.ok.setEnabled(False)
        for sig in (self.size.changed, self.before.valueChanged, self.fs.currentIndexChanged,
                    self.kind.currentIndexChanged, self.enc.toggled, self.pw.changed):
            sig.connect(self._upd)
        self._upd()

    def _upd(self, *_):
        maxm = self.size.spin.maximum()
        self.before.setMaximum(max(0, maxm - 1))
        if self.size.value() + self.before.value() > maxm:
            self.size.spin.setValue(maxm - self.before.value())
        ext = self.kind.currentData() == "extended"
        for w in (self.fs, self.lbl, self.enc):
            w.setEnabled(not ext and (w is not self.enc or bool(B.which("cryptsetup"))))
        self.pw.setVisible(self.enc.isChecked() and not ext)
        fs = self.fs.currentData() or "none"
        info = B.FILESYSTEMS[fs]
        self.lbl.setMaxLength(info.label_max if info.mkfs else 32)
        b = self.before.value() * B.MiB
        s = self.size.value() * B.MiB
        rest = max(0, self.seg.size - b - s)
        parts = []
        if b:
            parts.append((b, "free", "livre"))
        tag = "Estendida" if ext else (("🔒 " if self.enc.isChecked() else "") + info.name)
        parts.append((s, T.GREEN if ext else info.color, f"Novo: {B.human(s)} {tag}"))
        if rest > B.MiB:
            parts.append((rest, "free", f"livre {B.human(rest)}"))
        self.preview.set_parts(parts)
        if self.kind.count():
            prob = self.pw.problem() if (self.enc.isChecked() and not ext) else ""
            self.err.setText(prob)
            self.ok.setEnabled(not prob)

    def op(self) -> B.QOp:
        kind = self.kind.currentData()
        fs = "none" if kind == "extended" else (self.fs.currentData() or "none")
        start, end = B.create_range(self.disk, self.seg, self.size.value() * B.MiB,
                                    self.before.value() * B.MiB, kind)
        luks = self.pw.text() if (self.enc.isChecked() and kind != "extended") else None
        desc = f"Criar {('estendida' if kind == 'extended' else B.FILESYSTEMS[fs].name)} de {B.human(end - start)}" + \
            (" criptografada" if luks else "") + f" em {self.disk.name}" + \
            (f" «{self.lbl.text().strip()}»" if self.lbl.text().strip() else "")
        return B.QOp("create", self.disk.path, desc, args={
            "start": start, "end": end, "kind": kind, "fs": fs, "label": self.lbl.text().strip(),
            "name": self.name.text().strip(), "luks": luks})


# ================================================================= redimensionar / mover
class ResizeMoveDialog(ScopeDialog):
    """Livre antes · tamanho · livre depois (como no GParted)."""

    def __init__(self, parent, p: B.Partition, preset_start=None, preset_size=None):
        super().__init__(parent, "Redimensionar / mover",
                         f"{p.path if p.pending != 'new' else p.name} · {B.fs_display(p.fstype)} · "
                         f"atual {B.human(p.size)}", 620)
        self.p = p
        d = p.disk
        fb, fa = d.neighbors(p)
        self.movable, why = B.can_move(p)
        k = B.fs_key(p.fstype)
        if p.kind == "extended":
            grow_ok = shrink_ok = True
            lg = d.logicals()
            mn = (lg[-1].end - p.start + B.MiB) if lg else B.MiB
            note = "Partição estendida: deve conter todas as unidades lógicas."
        else:
            grow_ok, shrink_ok = B.can_grow(p.fstype), B.can_shrink(p.fstype)
            if p.pending == "fmt":
                grow_ok = shrink_ok = True
            mn, note = B.min_size(p) if shrink_ok else (p.size, f"{B.fs_display(p.fstype)} não pode ser reduzido.")
        if p.is_system and k not in ("btrfs",):
            mn, note = p.size, "Partição do sistema em uso: apenas estender (online)."
            self.movable = False
        self.lo = (fb.start if (fb and self.movable) else p.start)
        self.hi = (fa.end if fa else p.end)
        if not grow_ok and not self.movable:
            self.hi = p.end
        self.total = mib(self.hi - self.lo)
        self.minm = max(1, -(-mn // B.MiB))
        self.maxm = self.total if grow_ok else mib(p.size)
        self.maxm = max(self.minm, self.maxm)
        self.cur_before = mib(p.start - self.lo)
        info = QGridLayout()
        info.setHorizontalSpacing(18)
        rows = [("Tamanho atual", B.human(p.size)), ("Mínimo", B.human(self.minm * B.MiB)),
                ("Máximo", B.human(self.maxm * B.MiB)),
                ("Pode mover", "Sim" if self.movable else f"Não — {why}" if why else "Não")]
        for i, (a, b_) in enumerate(rows):
            info.addWidget(label(a, muted=True), i, 0)
            lb = QLabel(b_)
            lb.setWordWrap(True)
            info.addWidget(lb, i, 1)
        info.setColumnStretch(1, 1)
        self.body.addLayout(info)
        self.body.addWidget(label(note, muted=True))
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        self.sp_before = QSpinBox()
        self.sp_size = QSpinBox()
        self.sp_after = QSpinBox()
        for sp in (self.sp_before, self.sp_size, self.sp_after):
            sp.setSuffix(" MiB")
            sp.setRange(0, self.total)
            sp.setMinimumWidth(140)
        self.sp_size.setRange(self.minm, self.maxm)
        g.addWidget(QLabel("Espaço livre antes:"), 0, 0)
        g.addWidget(self.sp_before, 0, 1)
        g.addWidget(QLabel("Novo tamanho:"), 1, 0)
        g.addWidget(self.sp_size, 1, 1)
        self.size_h = label("", muted=True)
        g.addWidget(self.size_h, 1, 2)
        g.addWidget(QLabel("Espaço livre depois:"), 2, 0)
        g.addWidget(self.sp_after, 2, 1)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(self.minm, self.maxm)
        g.addWidget(self.slider, 3, 0, 1, 3)
        self.body.addLayout(g)
        self.sp_before.setEnabled(self.movable)
        self.preview = SplitPreview()
        self.body.addWidget(self.preview)
        self.pw = None
        if p.is_luks and p.luks_open:
            self.body.addWidget(label("Para estender um volume criptografado aberto, digite a senha dele:", muted=True))
            self.pw = PasswordBox(confirm=False)
            self.body.addWidget(self.pw)
        elif p.is_luks:
            self.body.addWidget(label("Volume bloqueado: só a partição será estendida. Desbloqueie antes para "
                                      "estender também o conteúdo.", warn=True))
        self.move_warn = label("Mover copia todos os dados para a nova posição e pode demorar bastante. "
                               "Não desligue o computador durante a operação.", warn=True)
        self.body.addWidget(self.move_warn)
        if p.is_boot:
            self.body.addWidget(label("⚠  Partição de inicialização: mover pode exigir reinstalar o carregador "
                                      "de boot (GRUB em modo BIOS).", danger=True))
        self.body.addWidget(label("Recomenda-se ter backup dos dados. Não interrompa a operação.", muted=True))
        self.add_buttons("ADICIONAR À FILA", "blue")
        self._lock = False
        self.sp_before.valueChanged.connect(lambda v: self._changed("before"))
        self.sp_size.valueChanged.connect(lambda v: self._changed("size"))
        self.sp_after.valueChanged.connect(lambda v: self._changed("after"))
        self.slider.valueChanged.connect(self.sp_size.setValue)
        if self.pw:
            self.pw.changed.connect(lambda: self._changed("pw"))
        start = preset_start if preset_start is not None else p.start
        size = preset_size if preset_size is not None else p.size
        self._lock = True
        self.sp_before.setValue(max(0, mib(start - self.lo)) if self.movable else self.cur_before)
        self.sp_size.setValue(min(max(mib(size), self.minm), self.maxm))
        self._lock = False
        self._changed("size")

    def _changed(self, src):
        if self._lock:
            return
        self._lock = True
        b, s, a = self.sp_before.value(), self.sp_size.value(), self.sp_after.value()
        if not self.movable:
            b = self.cur_before
        if src == "after":
            s = min(max(self.total - b - a, self.minm), self.maxm)
            if b + s + a > self.total:
                b = max(0, self.total - s - a) if self.movable else b
        elif src == "before":
            if b + s > self.total:
                s = max(self.minm, self.total - b)
                b = self.total - s
        else:
            if b + s > self.total:
                b = max(0, self.total - s) if self.movable else b
                s = min(s, self.total - b)
        a = self.total - b - s
        self.sp_before.setValue(b)
        self.sp_size.setValue(s)
        self.sp_after.setValue(a)
        self.slider.setValue(s)
        self.size_h.setText("= " + B.human(s * B.MiB, 2))
        col = T.GREEN if self.p.kind == "extended" else B.fs_color(self.p.fstype)
        parts = []
        if b:
            parts.append((b * B.MiB, "free", f"livre {B.human(b * B.MiB)}"))
        parts.append((s * B.MiB, col, f"{self.p.name}: {B.human(s * B.MiB)}"))
        if a:
            parts.append((a * B.MiB, "free", f"livre {B.human(a * B.MiB)}"))
        self.preview.set_parts(parts)
        new_start = self.lo + b * B.MiB
        moved = new_start != self.p.start and abs(new_start - self.p.start) >= B.MiB
        self.move_warn.setVisible(moved)
        changed = moved or abs(s * B.MiB - self.p.size) >= B.MiB
        pw_ok = (not self.pw) or s * B.MiB <= self.p.size or bool(self.pw.text())
        self.ok.setEnabled(changed and pw_ok)
        self._lock = False

    def new_geometry(self) -> tuple[int, int]:
        start = self.lo + self.sp_before.value() * B.MiB
        if abs(start - self.p.start) < B.MiB:
            start = self.p.start
        size = self.sp_size.value() * B.MiB
        if abs(size - self.p.size) < B.MiB:
            size = self.p.size
        return start, size

    def op(self) -> B.QOp:
        start, size = self.new_geometry()
        verb = []
        if start != self.p.start:
            verb.append(f"mover para {start // B.MiB} MiB")
        if size != self.p.size:
            verb.append(("estender" if size > self.p.size else "reduzir") + f" para {B.human(size)}")
        desc = f"{self.p.name}: " + " e ".join(verb)
        return B.QOp("resize", self.p.disk.path, desc, target=self.p.start,
                     args={"start": start, "size": size, "luks": self.pw.text() if self.pw else None})


# ================================================================= formatar
class FormatDialog(ScopeDialog):
    def __init__(self, parent, p: B.Partition):
        super().__init__(parent, "Formatar volume", f"{p.path} · {B.human(p.size)}", 520)
        self.p = p
        g = QGridLayout()
        g.addWidget(QLabel("Sistema de arquivos:"), 0, 0)
        cur = B.fs_key(p.fstype) if B.fs_key(p.fstype) in B.FILESYSTEMS else "ext4"
        self.fs = fs_combo(current=cur)
        g.addWidget(self.fs, 0, 1)
        g.addWidget(QLabel("Rótulo do volume:"), 1, 0)
        self.lbl = QLineEdit(p.label or "")
        g.addWidget(self.lbl, 1, 1)
        self.body.addLayout(g)
        self.enc = QCheckBox("Criptografar (LUKS2)")
        self.enc.setEnabled(bool(B.which("cryptsetup")))
        self.body.addWidget(self.enc)
        self.pw = PasswordBox()
        self.pw.setVisible(False)
        self.body.addWidget(self.pw)
        add_refs_warning(self, p, "Formatar")
        self.body.addWidget(label("⚠  Formatar apaga TODOS os dados deste volume e gera um UUID novo.", danger=True))
        self.confirm = QCheckBox("Entendo que os dados serão perdidos")
        self.body.addWidget(self.confirm)
        self.add_buttons("ADICIONAR À FILA", "danger")
        for sig in (self.confirm.toggled, self.enc.toggled, self.pw.changed):
            sig.connect(self._upd)
        self._upd()

    def _upd(self, *_):
        self.pw.setVisible(self.enc.isChecked())
        self.ok.setEnabled(self.confirm.isChecked() and (not self.enc.isChecked() or not self.pw.problem()))
        self.adjustSize()

    def op(self) -> B.QOp:
        fs = self.fs.currentData()
        luks = self.pw.text() if self.enc.isChecked() else None
        return B.QOp("format", self.p.disk.path,
                     f"Formatar {self.p.name} como {B.FILESYSTEMS[fs].name}" + (" criptografado" if luks else ""),
                     target=self.p.start, args={"fs": fs, "label": self.lbl.text().strip(), "luks": luks})


# ================================================================= colar (copiar partição)
class PasteDialog(ScopeDialog):
    def __init__(self, parent, disk: B.Disk, seg: B.Free, src: dict):
        super().__init__(parent, "Colar partição",
                         f"Copiar {src['path']} ({B.human(src['size'])}, {B.fs_display(src['fstype'])}) "
                         f"para o disco {disk.index}", 560)
        self.disk, self.seg, self.src = disk, seg, src
        minm = -(-src["size"] // B.MiB)
        maxm = mib(seg.size) - (2 if seg.in_extended else 1)
        self.body.addWidget(label("Tamanho da cópia", h2=True))
        self.size = SizeEditor(minm, max(minm, maxm), minm)
        self.body.addWidget(self.size)
        row = QHBoxLayout()
        row.addWidget(QLabel("Espaço livre antes:"))
        self.before = QSpinBox()
        self.before.setSuffix(" MiB")
        self.before.setRange(0, max(0, maxm - minm))
        row.addWidget(self.before)
        row.addStretch(1)
        self.body.addLayout(row)
        self.newid = QCheckBox("Gerar novo UUID para a cópia (recomendado — evita dois volumes iguais no sistema)")
        self.newid.setChecked(True)
        self.body.addWidget(self.newid)
        if B.fs_key(src["fstype"]) in ("vfat", "exfat", "fat16"):
            self.body.addWidget(label("FAT/exFAT: a cópia mantém o mesmo ID e não é estendida além do tamanho "
                                      "original.", muted=True))
        self.err = label("", danger=True)
        self.body.addWidget(self.err)
        self.add_buttons("ADICIONAR À FILA")
        if maxm < minm:
            self.err.setText("O espaço livre selecionado é menor que a partição copiada.")
            self.ok.setEnabled(False)
        self.size.changed.connect(lambda v: self.before.setMaximum(max(0, maxm - v)))

    def op(self) -> B.QOp:
        kind = "logical" if self.seg.in_extended else "primary"
        start, end = B.create_range(self.disk, self.seg, self.size.value() * B.MiB, self.before.value() * B.MiB, kind)
        return B.QOp("paste", self.disk.path, f"Colar cópia de {self.src['path']} ({B.human(end - start)}) "
                     f"em {self.disk.name}",
                     args={"start": start, "end": end, "src": self.src, "new_uuid": self.newid.isChecked(),
                           "kind": kind})


# ================================================================= textos e escolhas
class TextDialog(ScopeDialog):
    def __init__(self, parent, title, subtitle, prompt, value="", maxlen=0, placeholder=""):
        super().__init__(parent, title, subtitle, 440)
        self.body.addWidget(QLabel(prompt))
        self.edit = QLineEdit(value)
        if maxlen:
            self.edit.setMaxLength(maxlen)
        self.edit.setPlaceholderText(placeholder)
        self.body.addWidget(self.edit)
        self.add_buttons("APLICAR", "blue")

    def text(self):
        return self.edit.text().strip()


class PasswordDialog(ScopeDialog):
    def __init__(self, parent, title, subtitle, prompt):
        super().__init__(parent, title, subtitle, 440)
        self.body.addWidget(QLabel(prompt))
        self.pw = PasswordBox(confirm=False)
        self.body.addWidget(self.pw)
        self.add_buttons("DESBLOQUEAR", "green")
        self.ok.setEnabled(False)
        self.pw.changed.connect(lambda: self.ok.setEnabled(bool(self.pw.text())))

    def text(self):
        return self.pw.text()


class TypeDialog(ScopeDialog):
    def __init__(self, parent, p: B.Partition):
        super().__init__(parent, "Alterar tipo da partição", f"{p.path} · atual: {p.parttypename or p.parttype}", 480)
        self.cb = QComboBox()
        types = B.PART_TYPES_GPT if p.disk.pttype == "gpt" else B.PART_TYPES_DOS
        for name, code in types:
            self.cb.addItem(f"{name}   [{code}]", code)
        self.cb.addItem("Personalizado...", "")
        cur = (p.parttype or "").upper().replace("0X", "")
        for i in range(self.cb.count()):
            if (self.cb.itemData(i) or "").upper() == cur:
                self.cb.setCurrentIndex(i)
        self.body.addWidget(self.cb)
        self.custom = QLineEdit()
        self.custom.setPlaceholderText("GUID (GPT) ou código hexadecimal (MBR)")
        self.custom.setVisible(False)
        self.body.addWidget(self.custom)
        self.cb.currentIndexChanged.connect(lambda: self.custom.setVisible(self.cb.currentData() == ""))
        self.body.addWidget(label("O tipo indica ao sistema o uso da partição; não altera os dados.", muted=True))
        self.add_buttons("APLICAR", "blue")

    def code(self):
        return self.cb.currentData() or self.custom.text().strip()


class FlagsDialog(ScopeDialog):
    DESC = {"boot": "inicializável / ativa", "esp": "partição de sistema EFI", "bios_grub": "GRUB em BIOS+GPT",
            "legacy_boot": "boot legado (BIOS)", "msftdata": "dados Microsoft", "msftres": "reservada Microsoft",
            "hidden": "oculta", "lvm": "LVM", "raid": "RAID", "swap": "swap", "diag": "diagnóstico/recuperação",
            "lba": "LBA", "linux-home": "/home do Linux", "no_automount": "não montar automaticamente",
            "irst": "Intel RST", "prep": "PReP boot", "palo": "PALO"}

    def __init__(self, parent, p: B.Partition, current: set):
        super().__init__(parent, "Gerenciar flags", f"{p.path} · tabela {p.disk.table_text}", 440)
        self.current = set(current)
        flags = B.GPT_FLAGS if p.disk.pttype == "gpt" else B.DOS_FLAGS
        g = QGridLayout()
        self.checks = {}
        for i, f in enumerate(flags):
            c = QCheckBox(f"{f}  —  {self.DESC.get(f, '')}")
            c.setChecked(f in current)
            self.checks[f] = c
            g.addWidget(c, i, 0)
        self.body.addLayout(g)
        self.add_buttons("APLICAR", "blue")

    def selected(self):
        return {f for f, c in self.checks.items() if c.isChecked()} | (self.current - set(self.checks))


class TableDialog(ScopeDialog):
    def __init__(self, parent, d: B.Disk):
        super().__init__(parent, "Criar tabela de partições", f"Disco {d.index} · {d.path} · {B.human(d.size)}", 520)
        self.gpt = QRadioButton("GPT (GUID) — recomendado, UEFI, discos > 2 TB, até 128 partições")
        self.mbr = QRadioButton("MBR (msdos) — compatibilidade com BIOS antigos, até 4 primárias")
        self.gpt.setChecked(True)
        self.body.addWidget(self.gpt)
        self.body.addWidget(self.mbr)
        if d.pttype:
            self.body.addWidget(label(f"⚠  O disco já possui uma tabela {d.table_text} com {len(d.parts)} "
                                      "partição(ões). TODAS serão perdidas.", danger=True))
        self.body.addWidget(QLabel(f"Digite <b>{d.name}</b> para confirmar:"))
        self.edit = QLineEdit()
        self.body.addWidget(self.edit)
        self.add_buttons("CRIAR TABELA", "danger")
        self.ok.setEnabled(False)
        self.edit.textChanged.connect(lambda t: self.ok.setEnabled(t.strip() == d.name))

    def label_name(self):
        return "gpt" if self.gpt.isChecked() else "msdos"


class TypedConfirm(ScopeDialog):
    def __init__(self, parent, title, subtitle, text, word, ok_text="CONFIRMAR", extra=None):
        super().__init__(parent, title, subtitle, 500)
        self.body.addWidget(label(text, danger=True))
        if extra:
            extra(self)
        self.body.addWidget(QLabel(f"Digite <b>{word}</b> para confirmar:"))
        self.edit = QLineEdit()
        self.body.addWidget(self.edit)
        self.add_buttons(ok_text, "danger")
        self.ok.setEnabled(False)
        self.edit.textChanged.connect(lambda t: self.ok.setEnabled(t.strip() == word))


class SimpleConfirm(ScopeDialog):
    def __init__(self, parent, title, subtitle, text, ok_text="CONFIRMAR", kind="danger", check=None, extra=None):
        super().__init__(parent, title, subtitle, 500)
        self.body.addWidget(label(text))
        if extra:
            extra(self)
        self.add_buttons(ok_text, kind)
        if check:
            c = QCheckBox(check)
            self.body.addWidget(c)
            self.ok.setEnabled(False)
            c.toggled.connect(self.ok.setEnabled)


# ================================================================= clonar / ISO / SMART
class CloneDiskDialog(ScopeDialog):
    def __init__(self, parent, src: B.Disk, disks: list):
        super().__init__(parent, "Clonar disco",
                         f"Origem: Disco {src.index} · {src.path} · {B.human(src.size)}", 560)
        self.src = src
        self.cb = QComboBox()
        for d in disks:
            if d.path == src.path:
                continue
            ok = d.size >= src.size and not d.in_use and not d.ro
            why = "" if ok else (" — pequeno demais" if d.size < src.size else " — em uso")
            self.cb.addItem(f"Disco {d.index} · {d.path} · {d.model or d.kind_text} · {B.human(d.size)}{why}", d.path)
            if not ok:
                self.cb.model().item(self.cb.count() - 1).setEnabled(False)
        self.body.addWidget(QLabel("Disco de destino:"))
        self.body.addWidget(self.cb)
        self.newid = QCheckBox("Gerar novos IDs de disco e de partição (GPT) para a cópia")
        self.newid.setChecked(True)
        self.body.addWidget(self.newid)
        self.body.addWidget(label("Os sistemas de arquivos da cópia mantêm o mesmo UUID. Se for usar os dois discos "
                                  "no mesmo computador, gere UUIDs novos nas partições da cópia depois "
                                  "(botão direito → Gerar novo UUID).", muted=True))
        self.body.addWidget(label("⚠  TODO o conteúdo do disco de destino será substituído.", danger=True))
        self.body.addWidget(QLabel("Digite <b>CLONAR</b> para confirmar:"))
        self.edit = QLineEdit()
        self.body.addWidget(self.edit)
        self.add_buttons("CLONAR", "danger")
        self.ok.setEnabled(False)
        self.edit.textChanged.connect(self._upd)
        self.cb.currentIndexChanged.connect(self._upd)
        first = next((i for i in range(self.cb.count()) if self.cb.model().item(i).isEnabled()), -1)
        self.cb.setCurrentIndex(first)

    def _upd(self, *_):
        self.ok.setEnabled(self.edit.text().strip() == "CLONAR" and self.cb.currentIndex() >= 0 and
                           self.cb.model().item(self.cb.currentIndex()).isEnabled())

    def target(self):
        return self.cb.currentData()


class IsoDialog(ScopeDialog):
    def __init__(self, parent, disks: list, preset=None):
        super().__init__(parent, "Criar pendrive bootável", "Grava uma imagem ISO/IMG diretamente no dispositivo", 600)
        self.disks = disks
        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText("Escolha a imagem (.iso / .img)")
        self.path.setReadOnly(True)
        row.addWidget(self.path, 1)
        row.addWidget(btn("Procurar…", "cancel", self._pick))
        self.body.addWidget(label("Imagem", h2=True))
        self.body.addLayout(row)
        self.info = label("", muted=True)
        self.body.addWidget(self.info)
        self.body.addWidget(label("Dispositivo de destino", h2=True))
        self.cb = QComboBox()
        self.body.addWidget(self.cb)
        self.all = QCheckBox("Mostrar também discos internos (cuidado)")
        self.all.toggled.connect(self._fill)
        self.body.addWidget(self.all)
        self.verify = QCheckBox("Conferir a gravação byte a byte ao final")
        self.verify.setChecked(True)
        self.body.addWidget(self.verify)
        self.warn = label("", danger=True)
        self.body.addWidget(self.warn)
        self.body.addWidget(QLabel("Digite <b>GRAVAR</b> para confirmar:"))
        self.edit = QLineEdit()
        self.body.addWidget(self.edit)
        self.add_buttons("GRAVAR", "danger")
        self.ok.setEnabled(False)
        self.edit.textChanged.connect(self._upd)
        self.cb.currentIndexChanged.connect(self._upd)
        self.preset = preset
        self._fill()

    def _fill(self, *_):
        self.cb.clear()
        for d in self.disks:
            if not (self.all.isChecked() or d.removable or d.tran == "usb" or (self.preset and d.path == self.preset)):
                continue
            self.cb.addItem(f"Disco {d.index} · {d.path} · {d.model or d.kind_text} · {B.human(d.size)}", d.path)
            if self.preset and d.path == self.preset:
                self.cb.setCurrentIndex(self.cb.count() - 1)
        if self.cb.count() == 0:
            self.cb.addItem("Nenhum pendrive/cartão encontrado — conecte um dispositivo", None)
        self._upd()

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Escolher imagem", os.path.expanduser("~/Downloads"),
                                           "Imagens (*.iso *.img *.raw);;Todos os arquivos (*)")
        if f:
            self.path.setText(f)
            i = B.iso_info(f)
            self.iso = i
            txt = f"{B.human(i['size'])}" + (f" · rótulo: {i['label']}" if i["label"] else "") + \
                (" · imagem híbrida (inicializável em USB)" if i["hybrid"] else "")
            self.info.setText(txt)
            self._upd()

    def _upd(self, *_):
        dpath = self.cb.currentData()
        d = next((x for x in self.disks if x.path == dpath), None)
        warn = []
        i = getattr(self, "iso", None)
        if i and i["windows"]:
            warn.append("Esta parece ser uma ISO do Windows: gravada assim ela normalmente NÃO inicia. "
                        "Use uma ferramenta específica para Windows (ex.: WoeUSB/Ventoy).")
        if i and d and i["size"] > d.size:
            warn.append("A imagem é maior que o dispositivo.")
        if d and d.in_use:
            warn.append("O dispositivo tem volumes montados. Desmonte-os antes de gravar.")
        if d:
            warn.append(f"TODO o conteúdo de {d.path} ({B.human(d.size)}) será apagado.")
        self.warn.setText("\n".join(warn))
        ok = bool(i and d and i["size"] <= d.size and not d.in_use and self.edit.text().strip() == "GRAVAR")
        self.ok.setEnabled(ok)

    def values(self):
        return self.path.text(), self.cb.currentData(), self.verify.isChecked()


class SmartDialog(ScopeDialog):
    def __init__(self, parent, d: B.Disk, info: dict, hwscope=None):
        super().__init__(parent, "Saúde do disco (SMART)", f"Disco {d.index} · {d.path} · {d.model or d.name}", 640)
        if info.get("error") and info.get("passed") is None:
            self.body.addWidget(label(info["error"], warn=True))
        else:
            ok = info.get("passed")
            st = "BOA" if ok and not info.get("warn") else ("ATENÇÃO" if ok else "FALHANDO")
            col = T.GREEN if st == "BOA" else (T.NEUTRAL if st == "ATENÇÃO" else T.NEGATIVE)
            h = QLabel(f"Saúde: <b style='color:{col}'>{st}</b>")
            h.setStyleSheet("font-size:14pt")
            self.body.addWidget(h)
            facts = []
            if info.get("temp") is not None:
                facts.append(f"Temperatura: {info['temp']} °C")
            if info.get("hours") is not None:
                facts.append(f"Ligado por: {info['hours']} h")
            if info.get("cycles") is not None:
                facts.append(f"Ciclos: {info['cycles']}")
            self.body.addWidget(label(" · ".join(facts), muted=True))
            for w in info.get("warn") or []:
                self.body.addWidget(label("⚠  " + w, warn=True))
            tree = Tree()
            tree.setHeaderLabels(["ID", "ATRIBUTO", "BRUTO", "VALOR", "LIMITE", "FALHOU"])
            tree.setRootIsDecorated(False)
            tree.setAlternatingRowColors(True)
            for a in info.get("attrs") or []:
                tree.addTopLevelItem(QTreeWidgetItem(["" if v is None else str(v) for v in a]))
            tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
            tree.setMinimumHeight(300)
            self.body.addWidget(tree)
        if hwscope:
            self.add_button("ABRIR NO HWSCOPE", "cancel", lambda: self.done(2))
        self.add_buttons("FECHAR", "blue", cancel=False)


# ================================================================= LVM
class VGCreateDialog(ScopeDialog):
    def __init__(self, parent, candidates: list):
        super().__init__(parent, "Novo grupo de volumes (LVM)",
                         "Junte uma ou mais partições num grupo; depois crie volumes lógicos dentro dele.", 540)
        g = QGridLayout()
        g.addWidget(QLabel("Nome do grupo:"), 0, 0)
        self.name = QLineEdit("vg_dados")
        g.addWidget(self.name, 0, 1)
        self.body.addLayout(g)
        self.body.addWidget(label("Partições (as marcadas serão preparadas para LVM — os dados nelas serão perdidos):",
                                  muted=True))
        self.checks = []
        for path, desc, is_pv in candidates:
            c = QCheckBox(f"{path}  —  {desc}")
            c.setProperty("path", path)
            c.setProperty("pv", is_pv)
            self.checks.append(c)
            self.body.addWidget(c)
        if not candidates:
            self.body.addWidget(label("Nenhuma partição livre disponível. Crie uma partição sem formatação (ou "
                                      "desmontada) na aba Discos primeiro.", warn=True))
        self.add_buttons("CRIAR GRUPO", "green")
        self.ok.setEnabled(False)
        for c in self.checks:
            c.toggled.connect(self._upd)
        self.name.textChanged.connect(self._upd)

    def _upd(self, *_):
        self.ok.setEnabled(B.valid_lvm_name(self.name.text().strip()) and any(c.isChecked() for c in self.checks))

    def values(self):
        return self.name.text().strip(), [(c.property("path"), c.property("pv")) for c in self.checks if c.isChecked()]


class LVDialog(ScopeDialog):
    def __init__(self, parent, vg: B.VG, lv: B.LV = None):
        ext = lv is not None
        super().__init__(parent, "Estender volume lógico" if ext else "Novo volume lógico",
                         f"Grupo {vg.name} · livre {B.human(vg.free)}", 520)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        r = 0
        if not ext:
            g.addWidget(QLabel("Nome:"), r, 0)
            self.name = QLineEdit("dados")
            g.addWidget(self.name, r, 1)
            r += 1
        cur = mib(lv.size) if ext else 0
        maxm = cur + mib(vg.free)
        g.addWidget(QLabel("Tamanho:"), r, 0)
        self.size = SizeEditor(max(cur + 1 if ext else 4, 4), maxm, maxm)
        g.addWidget(self.size, r, 1)
        r += 1
        if not ext:
            g.addWidget(QLabel("Sistema de arquivos:"), r, 0)
            self.fs = fs_combo(current="ext4")
            g.addWidget(self.fs, r, 1)
            r += 1
            g.addWidget(QLabel("Rótulo:"), r, 0)
            self.lbl = QLineEdit()
            g.addWidget(self.lbl, r, 1)
        self.body.addLayout(g)
        if ext:
            self.body.addWidget(label("O sistema de arquivos é estendido junto, quando suportado.", muted=True))
        self.add_buttons("ESTENDER" if ext else "CRIAR", "green")
        if maxm <= (cur if ext else 4):
            self.ok.setEnabled(False)
            self.body.addWidget(label("Não há espaço livre no grupo.", warn=True))


# ================================================================= fstab
class FstabEntryDialog(ScopeDialog):
    def __init__(self, parent, entry: B.FstabEntry, devices: list, new=True):
        super().__init__(parent, "Montagem automática" if new else "Editar montagem",
                         "Monta o volume sempre que o computador iniciar (/etc/fstab)", 600)
        self.devices = devices
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.addWidget(QLabel("Volume:"), 0, 0)
        self.dev = QComboBox()
        self.dev.setEditable(True)
        for spec, desc, fstype in devices:
            self.dev.addItem(f"{spec}   ({desc})", (spec, fstype))
        i = next((n for n, (s, _, _) in enumerate(devices) if s == entry.spec), -1)
        if i >= 0:
            self.dev.setCurrentIndex(i)
        else:
            self.dev.setEditText(entry.spec)
        g.addWidget(self.dev, 0, 1)
        self.dev.lineEdit().setCursorPosition(0)
        g.addWidget(QLabel("Ponto de montagem:"), 1, 0)
        self.mp = QLineEdit(entry.file)
        self.mp.setPlaceholderText("/mnt/dados")
        g.addWidget(self.mp, 1, 1)
        g.addWidget(QLabel("Tipo:"), 2, 0)
        self.typ = QLineEdit(entry.vfstype)
        g.addWidget(self.typ, 2, 1)
        g.addWidget(QLabel("Opções:"), 3, 0)
        self.opts = QLineEdit(entry.mntops)
        g.addWidget(self.opts, 3, 1)
        g.addWidget(QLabel("Verificação (pass):"), 4, 0)
        self.passno = QComboBox()
        for v, t in (("0", "0 — não verificar"), ("1", "1 — raiz (/)"), ("2", "2 — demais volumes")):
            self.passno.addItem(t, v)
        self.passno.setCurrentIndex(max(0, self.passno.findData(entry.passno)))
        g.addWidget(self.passno, 4, 1)
        self.body.addLayout(g)
        self.nofail = QCheckBox("Não travar a inicialização se o volume estiver ausente (nofail)")
        self.nofail.setChecked("nofail" in entry.mntops.split(","))
        self.nofail.toggled.connect(self._nofail)
        self.body.addWidget(self.nofail)
        self.body.addWidget(label("Dica: use UUID= para que a montagem continue funcionando mesmo se a ordem dos "
                                  "discos mudar. A pasta do ponto de montagem é criada se não existir.", muted=True))
        self.err = label("", danger=True)
        self.body.addWidget(self.err)
        self.add_buttons("OK", "green")
        self.dev.currentIndexChanged.connect(self._dev)
        for w in (self.mp, self.typ):
            w.textChanged.connect(self._upd)
        self.entry = entry
        self._upd()

    def _nofail(self, on):
        o = [x for x in self.opts.text().split(",") if x and x != "nofail"]
        if on:
            o.append("nofail")
        self.opts.setText(",".join(o) or "defaults")

    def _dev(self, *_):
        self.dev.lineEdit().setCursorPosition(0)
        data = self.dev.currentData()
        if data:
            typ, opts, passno = B.fstab_defaults(data[1])
            self.typ.setText(typ)
            self.opts.setText(opts)
            self.passno.setCurrentIndex(max(0, self.passno.findData(passno)))
            self.nofail.setChecked("nofail" in opts)
            if typ == "swap":
                self.mp.setText("none")
        self._upd()

    def _upd(self, *_):
        mp = self.mp.text().strip()
        bad = ""
        if self.typ.text().strip() != "swap" and not mp.startswith("/"):
            bad = "O ponto de montagem deve ser um caminho absoluto (ex.: /mnt/dados)."
        elif mp in ("/etc", "/usr", "/bin", "/sbin", "/proc", "/sys", "/dev", "/run", "/lib", "/var/lib"):
            bad = "Esse ponto de montagem esconderia arquivos do sistema."
        elif " " in self.typ.text().strip() or not self.typ.text().strip():
            bad = "Informe o tipo do sistema de arquivos."
        self.err.setText(bad)
        self.ok.setEnabled(not bad)

    def value(self) -> B.FstabEntry:
        data = self.dev.currentData()
        txt = self.dev.currentText().split("   (")[0].strip()
        spec = data[0] if data and self.dev.currentText().startswith(data[0]) else txt
        return B.FstabEntry(spec, self.mp.text().strip(), self.typ.text().strip(),
                            self.opts.text().strip() or "defaults", self.entry.freq,
                            self.passno.currentData(), self.entry.line)


# ================================================================= execução
class PlanDialog(ScopeDialog):
    def __init__(self, parent, title, steps: list, danger=False, ok_text="APLICAR", extra=None):
        super().__init__(parent, title, "Revise as operações que serão aplicadas:", 640)
        lst = QListWidget()
        lst.setMinimumHeight(min(280, 40 + 30 * len(steps)))
        for i, s in enumerate(steps, 1):
            it = QListWidgetItem(f"{i}.  {s.desc}")
            it.setToolTip(s.show())
            lst.addItem(it)
        self.body.addWidget(lst)
        if extra:
            extra(self)
        cmds = QPlainTextEdit()
        cmds.setObjectName("Console")
        cmds.setReadOnly(True)
        cmds.setPlainText("\n\n".join(f"# {s.desc}\n{s.show()}" for s in steps))
        cmds.setVisible(False)
        cmds.setMinimumHeight(170)
        tog = btn("Mostrar comandos", "tool")
        tog.clicked.connect(lambda: (cmds.setVisible(not cmds.isVisible()),
                                     tog.setText("Ocultar comandos" if cmds.isVisible() else "Mostrar comandos"),
                                     self.adjustSize()))
        self.body.addWidget(tog, 0, Qt.AlignLeft)
        self.body.addWidget(cmds)
        if danger:
            self.body.addWidget(label("As alterações são aplicadas imediatamente no disco.", warn=True))
        self.add_buttons(ok_text, "danger" if danger else "green")


class Runner(QThread):
    line = Signal(str)
    step = Signal(int, str)
    op = Signal(int, str)
    prog = Signal(object, object)
    done = Signal(bool, str)

    def __init__(self, steps=None, queue=None, show_loop=True):
        super().__init__()
        self.steps, self.queue, self.show_loop = steps, queue, show_loop

    def run(self):
        try:
            if self.queue is not None:
                ok, msg = B.run_queue(self.queue, self.line.emit, self.op.emit, self.step.emit, self.prog.emit,
                                      self.show_loop)
            else:
                ok, msg = B.run_steps(self.steps, self.line.emit, self.step.emit, self.prog.emit)
            self.done.emit(ok, msg)
        except Exception as e:
            self.done.emit(False, str(e))


class ProgressDialog(ScopeDialog):
    """Executa uma lista de etapas (steps) ou a fila de operações (queue)."""

    def __init__(self, parent, title, steps=None, log_cb=None, queue=None, show_loop=True, stop=None,
                 subtitle=None):
        super().__init__(parent, title, subtitle or "Aplicando — não desligue o computador nem remova os discos.",
                         680)
        self.setWindowFlag(Qt.WindowCloseButtonHint, False)
        self.items = [o.desc for o in queue] if queue is not None else [s.desc for s in steps]
        self.log_cb = log_cb
        self.list = QListWidget()
        self.list.setMinimumHeight(min(240, 30 + 30 * len(self.items)))
        for d in self.items:
            self.list.addItem(QListWidgetItem("○   " + d))
        self.body.addWidget(self.list)
        self.status = QLabel("Iniciando…")
        self.status.setWordWrap(True)
        self.body.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(8)
        self.body.addWidget(self.bar)
        self.speed = label("", muted=True)
        self.body.addWidget(self.speed)
        self.log = QPlainTextEdit()
        self.log.setObjectName("Console")
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(180)
        self.log.setMaximumBlockCount(5000)
        self.body.addWidget(self.log)
        self.stop_btn = None
        if stop:
            def _stop():
                stop()
                self.stop_btn.setEnabled(False)
                self.stop_btn.setText("PARANDO…")
            self.stop_btn = self.add_button("PARAR", "cancel", _stop)
        self.close_btn = self.add_button("FECHAR", "blue", self.accept)
        self.close_btn.setEnabled(False)
        self.ok_result = False
        self.queue_mode = queue is not None
        self.runner = Runner(steps, queue, show_loop)
        self.runner.line.connect(self._line)
        self.runner.step.connect(self._step)
        self.runner.op.connect(self._op)
        self.runner.prog.connect(self._prog)
        self.runner.done.connect(self._done)
        self.runner.start()

    def reject(self):
        if self.close_btn.isEnabled():
            super().reject()

    def _line(self, s):
        self.log.appendPlainText(s)
        if s.startswith("▶ "):
            self.status.setText(s[2:])
            self.bar.setRange(0, 0)
            self.speed.setText("")
        if self.log_cb:
            self.log_cb(s)

    def _mark(self, i, st):
        icon = {"run": "●", "ok": "✓", "fail": "✗", "warn": "!"}[st]
        it = self.list.item(i)
        if it:
            it.setText(f"{icon}   {self.items[i]}")
            it.setForeground(QColor({"run": T.TEXT, "ok": T.GREEN, "fail": T.NEGATIVE, "warn": T.NEUTRAL}[st]))
            self.list.scrollToItem(it)

    def _step(self, i, st):
        if not self.queue_mode:
            self._mark(i, st)

    def _op(self, i, st):
        self._mark(i, st)

    def _prog(self, done, total):
        if not total:
            return
        self.bar.setRange(0, 1000)
        self.bar.setValue(int(1000 * done / total))
        self.speed.setText(f"{B.human(done)} de {B.human(total)} ({100 * done / total:.0f}%)")

    def _done(self, ok, msg):
        self.ok_result = ok
        self.bar.setRange(0, 1)
        self.bar.setValue(1 if ok else 0)
        self.status.setText(msg)
        self.status.setStyleSheet("color:%s; font-weight:600" % (T.GREEN if ok else T.NEGATIVE))
        self.close_btn.setEnabled(True)
        if self.stop_btn:
            self.stop_btn.hide()
        if self.log_cb:
            self.log_cb(("✓ " if ok else "✗ ") + msg)


# ================================================================= info
class AboutDialog(ScopeDialog):
    def __init__(self, parent, version):
        super().__init__(parent, "Sobre o DiskScope", f"Versão {version}  ·  Desenvolvido por Samuel Gomes", 480)
        self.body.addWidget(label(
            "Gerenciador de discos e partições para Linux, inspirado no Gerenciamento de Disco do Windows.<br><br>"
            "Cria, exclui, move, redimensiona, copia e formata partições com fila de operações; gerencia "
            "tabelas GPT/MBR, flags, rótulos, UUIDs, montagem, fstab, swap, criptografia LUKS e BitLocker, LVM, "
            "subvolumes e snapshots Btrfs, RAID (mdadm), SMART, TRIM, apagamento seguro, clonagem de discos e "
            "gravação de pendrives bootáveis.<br><br>Funciona em Arch, Debian/Ubuntu, Fedora e openSUSE e instala "
            "as dependências pela aba Diagnóstico.<br><br>"
            "Usa apenas ferramentas dos repositórios oficiais das distribuições.<br><br>"
            "<b>Desenvolvido por Samuel Gomes</b>"))
        self.body.addWidget(label("O visual segue sempre o KDE Plasma: cores, cor de destaque, fonte e "
                                  "tema claro/escuro vêm das Configurações do Sistema.", muted=True))
        # atualizações pelo GitHub
        from scopekit import updater as UP
        cap = label("Atualizações", h2=True)
        self.body.addWidget(cap)
        self.auto_upd = QCheckBox("Procurar atualizações automaticamente (uma vez por dia)")
        self.auto_upd.setChecked(UP.auto_enabled("diskscope"))
        self.auto_upd.toggled.connect(lambda on: UP.set_auto("diskscope", on))
        self.body.addWidget(self.auto_upd)
        if hasattr(parent, "check_updates"):
            b = self.add_button("Procurar atualizações", "cancel", lambda: (self.accept(), parent.check_updates(True)))
            b.setProperty("reject", False)
        self.add_buttons("Fechar", "blue", cancel=False)




# ================================================================= SSD / apagar
class TrimDialog(ScopeDialog):
    """Retorna 1 = executar TRIM agora, 2 = ativar semanal, 3 = desativar semanal."""

    def __init__(self, parent, d: B.Disk):
        super().__init__(parent, "TRIM (SSD)", f"Disco {d.index} · {d.path} · {d.model or d.kind_text}", 560)
        sup = B.trim_supported(d)
        en, act = B.trim_timer_state()
        mps = B.disk_mountpoints(d)
        g = QGridLayout()
        g.setHorizontalSpacing(16)
        rows = [("Suporte a TRIM", "Sim" if sup else "Não (HD ou dispositivo sem descarte)"),
                ("TRIM semanal (fstrim.timer)", "indisponível (sem systemd)" if en is None else
                 ("Ativado" if en else "Desativado") + (" · em execução" if act else "")),
                ("Volumes montados", ", ".join(mps) or "nenhum")]
        for i, (a, b_) in enumerate(rows):
            g.addWidget(label(a, muted=True), i, 0)
            g.addWidget(label(b_), i, 1)
        g.setColumnStretch(1, 1)
        self.body.addLayout(g)
        self.body.addWidget(label("O TRIM avisa o SSD quais blocos estão livres, mantendo o desempenho e a "
                                  "durabilidade. O TRIM semanal automático é o recomendado para a maioria dos "
                                  "sistemas.", muted=True))
        self.add_button("FECHAR", "cancel", self.reject)
        if en is not None:
            if en:
                self.add_button("DESATIVAR SEMANAL", "cancel", lambda: self.done(3))
            else:
                self.add_button("ATIVAR TRIM SEMANAL", "green", lambda: self.done(2))
        b = self.add_button("EXECUTAR AGORA", "blue", lambda: self.done(1))
        b.setEnabled(sup and bool(mps))


class EraseDialog(ScopeDialog):
    def __init__(self, parent, d: B.Disk):
        super().__init__(parent, "Apagar com segurança", f"Disco {d.index} · {d.path} · {d.model or d.kind_text} · "
                         f"{B.human(d.size)}", 600)
        self.body.addWidget(label("Use antes de vender, doar ou descartar um disco. Depois disso os dados não "
                                  "podem ser recuperados.", muted=True))
        self.radios = {}
        first = None
        for key, title, desc, ok in B.erase_methods(d):
            r = QRadioButton(title + ("" if ok else "  (indisponível neste disco)"))
            r.setEnabled(ok)
            self.radios[key] = r
            self.body.addWidget(r)
            self.body.addWidget(label("      " + desc, muted=True))
            if ok and first is None:
                first = r
        if first:
            first.setChecked(True)
        if d.name.startswith("nvme") and not B.which("nvme"):
            self.body.addWidget(label(f"Para a formatação segura NVMe, instale {S.pkg_for_tool('nvme')} "
                                      "(aba Diagnóstico).", muted=True))
        self.body.addWidget(label(f"⚠  TODO o conteúdo de {d.path} será destruído, incluindo a tabela de partições.",
                                  danger=True))
        self.body.addWidget(QLabel(f"Digite <b>{d.name}</b> para confirmar:"))
        self.edit = QLineEdit()
        self.body.addWidget(self.edit)
        self.add_buttons("APAGAR DISCO", "danger")
        self.ok.setEnabled(False)
        self.edit.textChanged.connect(lambda t: self.ok.setEnabled(t.strip() == d.name and first is not None))

    def method(self):
        return next(k for k, r in self.radios.items() if r.isChecked())


# ================================================================= Btrfs / RAID
class SubvolDialog(ScopeDialog):
    def __init__(self, parent, title, subtitle, prompt, value="", readonly_opt=False):
        super().__init__(parent, title, subtitle, 480)
        self.body.addWidget(QLabel(prompt))
        self.edit = QLineEdit(value)
        self.body.addWidget(self.edit)
        self.ro = QCheckBox("Somente leitura (recomendado para snapshots de backup)")
        self.ro.setChecked(True)
        self.ro.setVisible(readonly_opt)
        self.body.addWidget(self.ro)
        self.body.addWidget(label("Use / para colocar dentro de uma pasta (ex.: .snapshots/@home-antes).", muted=True))
        self.err = label("", danger=True)
        self.body.addWidget(self.err)
        self.add_buttons("CRIAR", "green")
        self.edit.textChanged.connect(self._upd)
        self._upd()

    def _upd(self, *_):
        ok = B.valid_subvol_name(self.edit.text().strip())
        self.err.setText("" if ok else "Nome inválido.")
        self.ok.setEnabled(ok)

    def text(self):
        return self.edit.text().strip()


class RaidCreateDialog(ScopeDialog):
    def __init__(self, parent, candidates: list):
        super().__init__(parent, "Novo RAID", "Combina várias partições num único volume (mdadm)", 580)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.addWidget(QLabel("Nome:"), 0, 0)
        self.name = QLineEdit("dados")
        g.addWidget(self.name, 0, 1)
        g.addWidget(QLabel("Nível:"), 1, 0)
        self.level = QComboBox()
        for k, (t, n) in B.RAID_LEVELS.items():
            self.level.addItem(f"{t} — mín. {n}", k)
        self.level.setCurrentIndex(1)
        g.addWidget(self.level, 1, 1)
        g.addWidget(QLabel("Sistema de arquivos:"), 2, 0)
        self.fs = fs_combo(current="ext4")
        g.addWidget(self.fs, 2, 1)
        g.addWidget(QLabel("Rótulo:"), 3, 0)
        self.lbl = QLineEdit()
        g.addWidget(self.lbl, 3, 1)
        self.body.addLayout(g)
        self.body.addWidget(label("Partições (os dados nelas serão apagados; use partições de discos diferentes e "
                                  "de tamanhos parecidos):", muted=True))
        self.checks = []
        for p in candidates:
            c = QCheckBox(f"{p.path}  —  {B.human(p.size)} · {B.fs_display(p.fstype)} · disco {p.disk.name}")
            c.setProperty("path", p.path)
            self.checks.append(c)
            self.body.addWidget(c)
            c.toggled.connect(self._upd)
        if not candidates:
            self.body.addWidget(label("Nenhuma partição livre. Crie partições sem formatação na aba Discos.", warn=True))
        self.err = label("", danger=True)
        self.body.addWidget(self.err)
        self.add_buttons("CRIAR RAID", "danger")
        self.level.currentIndexChanged.connect(self._upd)
        self.name.textChanged.connect(self._upd)
        self._upd()

    def _upd(self, *_):
        need = B.RAID_LEVELS[self.level.currentData()][1]
        n = sum(c.isChecked() for c in self.checks)
        msg = "" if n >= need else f"Selecione pelo menos {need} partições ({n} selecionada(s))."
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", self.name.text().strip()):
            msg = "Nome inválido (letras, números, _ e -)."
        self.err.setText(msg)
        self.ok.setEnabled(not msg)

    def values(self):
        return (self.name.text().strip(), self.level.currentData(),
                [c.property("path") for c in self.checks if c.isChecked()], self.fs.currentData(),
                self.lbl.text().strip())


# ================================================================= assistente de clonagem
def _preview_disk(dst: B.Disk, lay: list, label: str) -> B.Disk:
    d = B.Disk(index=dst.index, path=dst.path, name=dst.name, size=dst.size, model=dst.model, tran=dst.tran,
               rota=dst.rota, removable=dst.removable, pttype=label, ss=dst.ss)
    d.first_usable, d.last_usable_end = B.clone_span(dst, label)
    sep = "p" if dst.name[-1:].isdigit() else ""
    for i, (cp, start, size) in enumerate(lay, 1):
        d.parts.append(B.Partition(d, f"{dst.path}{sep}{i}·clone", f"{dst.name}{sep}{i}", i, start, size,
                                   fstype=cp.src.fstype, label=cp.src.label, partlabel=cp.src.partlabel,
                                   pending="new"))
    B._compute_segments(d)
    return d


class CloneWizard(ScopeDialog):
    """Clonagem em etapas: origem/destino → partições → opções → resumo."""

    TITLES = ["1 · Origem e destino", "2 · Partições a copiar", "3 · Opções", "4 · Resumo"]

    def __init__(self, parent, src: B.Disk, disks: list):
        super().__init__(parent, "Clonar disco", "Copia um disco inteiro para outro — inclusive para um disco menor "
                         "(por exemplo, do HD para um SSD)", 900)
        from PySide6.QtWidgets import QStackedWidget
        from .widgets import DiskMap
        self.DiskMap = DiskMap
        self.disks = [d for d in disks if d.size > 0]
        self.src = src
        self.parts: list = []
        self.steps = None
        self.step_lbl = label("", h2=True)
        self.body.addWidget(self.step_lbl)
        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        self.stack.addWidget(self._page_disks())
        self.stack.addWidget(self._page_parts())
        self.stack.addWidget(self._page_options())
        self.stack.addWidget(self._page_summary())
        self.add_button("CANCELAR", "cancel", self.reject)
        self.back = self.add_button("VOLTAR", "cancel", self._back)
        self.next = self.add_button("AVANÇAR", "blue", self._next)
        self._go(0)

    # ----------------------------------------------------------------- páginas
    def _map(self, d, holder_layout):
        while holder_layout.count():
            w = holder_layout.takeAt(0).widget()
            if w:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        m = self.DiskMap(d)
        m.editable = False
        holder_layout.addWidget(m)
        return m

    def _page_disks(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.addWidget(QLabel("Disco de origem:"), 0, 0)
        self.cb_src = QComboBox()
        g.addWidget(self.cb_src, 0, 1)
        g.addWidget(QLabel("Disco de destino:"), 1, 0)
        self.cb_dst = QComboBox()
        g.addWidget(self.cb_dst, 1, 1)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        v.addWidget(label("Origem", h2=True))
        self.src_holder = QVBoxLayout()
        v.addLayout(self.src_holder)
        v.addWidget(label("Destino (o conteúdo atual será apagado)", h2=True))
        self.dst_holder = QVBoxLayout()
        v.addLayout(self.dst_holder)
        self.mode_smart = QRadioButton("Clonagem inteligente — escolhe as partições e ajusta os tamanhos para caber "
                                       "(recomendado; permite destino menor)")
        self.mode_exact = QRadioButton("Cópia setor a setor — cópia idêntica do disco inteiro (destino precisa ser "
                                       "igual ou maior)")
        self.mode_smart.setChecked(True)
        v.addWidget(self.mode_smart)
        v.addWidget(self.mode_exact)
        self.disk_msg = label("", danger=True)
        v.addWidget(self.disk_msg)
        for d in self.disks:
            self.cb_src.addItem(f"Disco {d.index} · {d.path} · {d.model or d.kind_text} · {B.human(d.size)}", d.path)
        self.cb_src.setCurrentIndex(max(0, self.cb_src.findData(self.src.path)))
        self.cb_src.currentIndexChanged.connect(self._src_changed)
        self.cb_dst.currentIndexChanged.connect(self._dst_changed)
        self._src_changed()
        return w

    def _page_parts(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(label("Marque as partições a copiar e ajuste o tamanho de cada uma no destino. Partições Linux "
                          "(ext4, Btrfs, XFS…) podem ficar menores que a original, desde que caibam os dados.",
                          muted=True))
        self.tree = Tree()
        self.tree.setHeaderLabels(["PARTIÇÃO", "SISTEMA", "ORIGINAL", "USADO", "NOVO TAMANHO", "MÉTODO"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        for i, wd in ((0, 190), (1, 110), (2, 90), (3, 90), (4, 170)):
            self.tree.header().resizeSection(i, wd)
        self.tree.setMinimumHeight(180)
        self.tree.itemChanged.connect(self._item_changed)
        v.addWidget(self.tree)
        row = QHBoxLayout()
        row.addWidget(btn("AJUSTAR AO DESTINO", "blue", self._autofit))
        row.addWidget(btn("TAMANHOS ORIGINAIS", "cancel", self._original))
        row.addStretch(1)
        self.fit_lbl = QLabel("")
        row.addWidget(self.fit_lbl)
        v.addLayout(row)
        v.addWidget(label("Resultado no destino", h2=True))
        self.prev_holder = QVBoxLayout()
        v.addLayout(self.prev_holder)
        return w

    def _page_options(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        self.keep_ids = QCheckBox("Manter os mesmos identificadores (UUID e PARTUUID) — o disco novo inicia o sistema "
                                  "sem ajustes no fstab e no carregador de boot")
        self.keep_ids.setChecked(True)
        v.addWidget(self.keep_ids)
        v.addWidget(label("      Com identificadores iguais, não deixe os dois discos conectados ao iniciar o "
                          "computador: o sistema pode montar o disco errado. Depois de clonar, remova o disco antigo "
                          "ou formate-o.", muted=True))
        self.snaps = QCheckBox("Copiar também os snapshots do Btrfs (ocupam mais espaço no destino)")
        v.addWidget(self.snaps)
        self.verify = QCheckBox("Verificar a cópia ao final")
        self.verify.setChecked(True)
        v.addWidget(self.verify)
        self.live_lbl = label("", warn=True)
        v.addWidget(self.live_lbl)
        v.addStretch(1)
        return w

    def _page_summary(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(label("Operações que serão executadas:", muted=True))
        self.sum_list = QListWidget()
        self.sum_list.setMinimumHeight(200)
        v.addWidget(self.sum_list)
        self.sum_warn = label("", danger=True)
        v.addWidget(self.sum_warn)
        v.addWidget(QLabel("Digite <b>CLONAR</b> para confirmar:"))
        self.confirm = QLineEdit()
        self.confirm.textChanged.connect(lambda t: self._buttons())
        v.addWidget(self.confirm)
        return w

    # ----------------------------------------------------------------- lógica
    def _disk(self, path):
        return next((d for d in self.disks if d.path == path), None)

    def _src_changed(self, *_):
        self.src = self._disk(self.cb_src.currentData())
        self.cb_dst.blockSignals(True)
        self.cb_dst.clear()
        for d in self.disks:
            if d.path == self.src.path:
                continue
            why = " — em uso" if (d.in_use or any(p.is_system for p in d.parts)) else ""
            self.cb_dst.addItem(f"Disco {d.index} · {d.path} · {d.model or d.kind_text} · {B.human(d.size)}{why}",
                                d.path)
            if why:
                self.cb_dst.model().item(self.cb_dst.count() - 1).setEnabled(False)
        first = next((i for i in range(self.cb_dst.count()) if self.cb_dst.model().item(i).isEnabled()), -1)
        self.cb_dst.setCurrentIndex(first)
        self.cb_dst.blockSignals(False)
        self._map(self.src, self.src_holder)
        self.parts = []
        self._dst_changed()

    def _dst_changed(self, *_):
        self.dst = self._disk(self.cb_dst.currentData())
        if self.dst:
            self._map(self.dst, self.dst_holder)
        exact_ok = bool(self.dst) and self.dst.size >= self.src.size
        self.mode_exact.setEnabled(exact_ok)
        if not exact_ok:
            self.mode_smart.setChecked(True)
        smart_ok = self.src.pttype in ("gpt", "dos") and not any(p.kind == "logical" for p in self.src.parts)
        self.mode_smart.setEnabled(smart_ok)
        if not smart_ok and exact_ok:
            self.mode_exact.setChecked(True)
        msg = ""
        if not self.dst:
            msg = "Nenhum disco de destino disponível (conecte outro disco ou desmonte o destino)."
        elif not smart_ok and not exact_ok:
            msg = "Este disco só pode ser clonado setor a setor, e o destino é menor que a origem."
        self.disk_msg.setText(msg)
        self.parts = []
        self._buttons()

    def _label(self):
        return "gpt" if self.src.pttype == "gpt" else "dos"

    def _load_parts(self):
        if self.parts:
            return
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.parts = B.clone_parts(self.src)
        finally:
            QGuiApplication.restoreOverrideCursor()
        B.clone_autofit(self.parts, self.dst, self._label())
        self._fill_tree()

    def _fill_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        self.spins = []
        for i, cp in enumerate(self.parts):
            p = cp.src
            it = QTreeWidgetItem([f"{p.name}" + (f" «{p.label}»" if p.label else ""), B.fs_display(p.fstype),
                                  B.human(p.size), B.human(cp.used) if cp.used is not None else "—", "", ""])
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if cp.selected else Qt.Unchecked)
            it.setData(0, Qt.UserRole, i)
            if cp.note:
                it.setToolTip(0, cp.note)
            self.tree.addTopLevelItem(it)
            sp = QSpinBox()
            sp.setSuffix(" MiB")
            sp.setRange(max(1, -(-cp.minimum // B.MiB)), max(-(-cp.minimum // B.MiB), mib(self.dst.size)))
            if cp.kind == "raw":
                sp.setRange(-(-p.size // B.MiB), max(-(-p.size // B.MiB), mib(self.dst.size)))
            sp.setValue(-(-cp.size // B.MiB))
            sp.valueChanged.connect(lambda v, i=i: self._size_changed(i, v))
            self.tree.setItemWidget(it, 4, sp)
            self.spins.append(sp)
        self.tree.blockSignals(False)
        self._refresh_preview()

    def _item_changed(self, it, col):
        if col == 0:
            i = it.data(0, Qt.UserRole)
            self.parts[i].selected = it.checkState(0) == Qt.Checked
            self._refresh_preview()

    def _size_changed(self, i, v):
        self.parts[i].size = v * B.MiB
        self._refresh_preview()

    def _autofit(self):
        ok = B.clone_autofit(self.parts, self.dst, self._label())
        self._fill_tree()
        if not ok:
            message(self, "Ajustar ao destino", "Mesmo no tamanho mínimo, as partições selecionadas não cabem no "
                    "destino. Desmarque alguma partição ou libere espaço nelas.", "warn")

    def _original(self):
        for cp in self.parts:
            cp.size = cp.src.size
        self._fill_tree()

    def _refresh_preview(self):
        lay, end, last = B.clone_layout(self.parts, self.dst, self._label())
        for i, cp in enumerate(self.parts):
            it = self.tree.topLevelItem(i)
            if it:
                it.setText(5, cp.method_text() if cp.selected else "não copiar")
        fits = end <= last + B.MiB
        used = end - B.MiB
        self.fit_lbl.setText(f"Ocupado: {B.human(max(0, used))} de {B.human(last - B.MiB)}" +
                             ("" if fits else f"  —  faltam {B.human(end - last)}"))
        self.fit_lbl.setStyleSheet(f"color:{T.POSITIVE if fits else T.NEGATIVE}; font-weight:600")
        self._map(_preview_disk(self.dst, lay if fits else [], self._label()), self.prev_holder)
        self._fits = fits and bool(lay)
        self._buttons()

    # ----------------------------------------------------------------- navegação
    def _smart(self):
        return self.mode_smart.isChecked()

    def _go(self, i):
        self.stack.setCurrentIndex(i)
        self.step_lbl.setText(self.TITLES[i] if self._smart() or i in (0, 3) else
                              ["1 · Origem e destino", "", "2 · Opções", "3 · Resumo"][i])
        if i == 1:
            self._load_parts()
        if i == 2:
            live = [cp.src for cp in self.parts if cp.selected and cp.src.mounted] if self._smart() else []
            has_bt = any(cp.selected and B.fs_key(cp.src.fstype) == "btrfs" for cp in self.parts)
            self.snaps.setVisible(self._smart() and has_bt)
            self.live_lbl.setText("Partições montadas serão copiadas com o sistema em uso: " +
                                  ", ".join(p.mountpoints[0] for p in live) + ". Feche os programas abertos antes "
                                  "de continuar para a cópia ficar consistente." if live else "")
        if i == 3:
            self._summary()
        self._buttons()

    def _summary(self):
        self.sum_list.clear()
        self.steps = None
        try:
            if self._smart():
                self.steps = B.plan_smart_clone(self.src, self.dst, self.parts, self.keep_ids.isChecked(),
                                                self.snaps.isChecked(), self.verify.isChecked())
            else:
                self.steps = B.plan_clone_disk(self.src, self.dst, not self.keep_ids.isChecked())
            for n, s in enumerate(self.steps, 1):
                self.sum_list.addItem(f"{n}.  {s.desc}")
            self.sum_warn.setText(f"⚠  TODO o conteúdo de {self.dst.path} ({self.dst.model or self.dst.kind_text}, "
                                  f"{B.human(self.dst.size)}) será apagado.")
        except ValueError as e:
            self.sum_warn.setText(str(e))
        self.confirm.clear()

    def _back(self):
        i = self.stack.currentIndex()
        i = i - 1 if not (i == 2 and not self._smart()) else 0
        self._go(max(0, i))

    def _next(self):
        i = self.stack.currentIndex()
        if i == 3:
            if self.steps:
                self.accept()
            return
        i = i + 1 if not (i == 0 and not self._smart()) else 2
        self._go(i)

    def _buttons(self):
        if not hasattr(self, "next"):
            return
        i = self.stack.currentIndex()
        self.back.setEnabled(i > 0)
        ok = True
        if i == 0:
            ok = bool(self.dst) and (self.mode_smart.isEnabled() or self.mode_exact.isEnabled()) and \
                not self.disk_msg.text()
        elif i == 1:
            ok = getattr(self, "_fits", False)
        elif i == 3:
            ok = bool(self.steps) and self.confirm.text().strip() == "CLONAR"
        self.next.setText("CLONAR" if i == 3 else "AVANÇAR")
        self.next.setProperty("kind", "danger" if i == 3 else "blue")
        self.next.style().unpolish(self.next)
        self.next.style().polish(self.next)
        self.next.setEnabled(ok)
