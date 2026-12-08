"""Página DIAGNÓSTICO: dependências por distribuição e ambiente."""
from __future__ import annotations

import os


from PySide6.QtCore import QSize
from PySide6.QtGui import QGuiApplication, QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTreeWidget, QTreeWidgetItem,
                               QFrame)
from scopekit.ui import Tree

from .. import backend as B
from .. import system as S
from .. import theme as T
from .. import dialogs as D
from ..app_common import VERSION


class DiagPage:
    """Mixin de MainWindow — usa os atributos e utilidades da janela (self)."""

    def _build_diag_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        head = QFrame()
        head.setObjectName("DlgHead")
        outer = QVBoxLayout(head)
        outer.setContentsMargins(22, 16, 22, 14)
        outer.setSpacing(10)
        hl = QHBoxLayout()
        tv = QVBoxLayout()
        self.diag_title = QLabel(S.DISTRO.name)
        self.diag_title.setProperty("h1", True)
        self.diag_sub = QLabel("")
        self.diag_sub.setProperty("muted", True)
        self.diag_sub.setWordWrap(True)
        self.diag_sum = QLabel("")
        tv.addWidget(self.diag_title)
        tv.addWidget(self.diag_sub)
        tv.addWidget(self.diag_sum)
        hl.addLayout(tv, 1)
        outer.addLayout(hl)
        brow = QHBoxLayout()
        brow.setSpacing(8)
        for text, kind, slot, attr in (("VERIFICAR NOVAMENTE", "cancel", self.run_diag, "diag_again"),
                                       ("COPIAR RELATÓRIO", "cancel", self.diag_copy_report, "diag_rep"),
                                       ("COPIAR COMANDO", "cancel", self.diag_copy_cmd, "diag_cmd"),
                                       ("INSTALAR OPCIONAIS", "blue", lambda: self.diag_fix_all(True), "diag_opt"),
                                       ("✔ CORRIGIR TUDO", "green", lambda: self.diag_fix_all(False), "diag_fix_btn")):
            b = D.btn(text, kind, slot)
            b.setMinimumHeight(34)
            setattr(self, attr, b)
            brow.addWidget(b)
        brow.addStretch(1)
        outer.addLayout(brow)
        v.addWidget(head)
        self.diag_tree = Tree()
        self.diag_tree.setProperty("flat", True)
        self.diag_tree.setHeaderLabels(["ITEM", "STATUS", "DETALHES", "AÇÃO"])
        self.diag_tree.setAlternatingRowColors(True)
        self.diag_tree.header().resizeSection(0, 380)
        self.diag_tree.header().resizeSection(1, 120)
        self.diag_tree.header().resizeSection(2, 560)
        self.diag_tree.setUniformRowHeights(False)
        v.addWidget(self.diag_tree, 1)
        self.diag_checks = []
        return w

    # ============================================================ diagnóstico
    def run_diag(self, quiet=False):
        def done(res):
            if isinstance(res, Exception):
                self.log(f"[diagnóstico] erro: {res}")
                return
            self.diag_checks = res
            self._fill_diag()
            self._update_dep_banner()
        self._start_thread(S.run_diagnostics, on_done=done)

    def _update_dep_banner(self):
        errs = [c for c in self.diag_checks if c.level == "error"]
        if errs:
            pk = S.missing_packages(errs)
            self.dep_lbl.setText("Faltam componentes necessários para o DiskScope funcionar: " +
                                 ", ".join(c.name.split(":")[0] for c in errs) +
                                 (f"  (pacotes: {', '.join(pk)})" if pk else ""))
        from scopekit import anim as ANIM
        ANIM.set_visible(self.dep_banner, bool(errs) and self.pages.currentIndex() != 4)

    def _fill_diag(self):
        t = self.diag_tree
        t.clear()
        sym = {"ok": ("✓  OK", T.GREEN), "info": ("•  Info", T.MUTED), "warn": ("!  Atenção", T.NEUTRAL),
               "error": ("✗  Problema", T.NEGATIVE)}
        cats = {}
        for c in self.diag_checks:
            if c.cat not in cats:
                top = QTreeWidgetItem([c.cat])
                f = top.font(0)
                f.setBold(True)
                top.setFont(0, f)
                t.addTopLevelItem(top)
                cats[c.cat] = top
            txt, col = sym[c.level]
            it = QTreeWidgetItem([c.name, txt, c.detail, ""])
            it.setForeground(1, QColor(col))
            it.setToolTip(2, c.detail)
            cats[c.cat].addChild(it)
            if c.fix:
                b = D.btn(c.fix_label or "Corrigir", "inline-green" if c.level == "error" else "inline",
                          lambda _=False, c=c: self.diag_fix([c]))
                b.setMinimumWidth(190)
                holder = QWidget()
                hl = QHBoxLayout(holder)
                hl.setContentsMargins(4, 0, 4, 0)
                hl.addWidget(b)
                hl.addStretch(1)
                t.setItemWidget(it, 3, holder)
                # a linha precisa ter a altura do botão (medido já com o tema), senão ele é cortado embaixo
                b.ensurePolished()
                bh = b.sizeHint().height()
                b.setMinimumHeight(bh)          # nunca espremer o botão
                hgt = bh + 14                   # + espaçamento interno das linhas do tema (4px em cima/embaixo)
                for col in range(4):
                    it.setSizeHint(col, QSize(10, hgt))
        t.expandAll()
        s = S.summary(self.diag_checks)
        d = S.DISTRO
        self.diag_title.setText(d.name)
        self.diag_sub.setText((f"Família: {S.FAMILY_NAME[d.family]} · gerenciador de pacotes: {d.pm}"
                               if d.family else "Família não reconhecida — instalação automática indisponível") +
                              (" · sistema imutável" if d.immutable else ""))
        self.diag_sum.setText(f"<span style='color:{T.GREEN}'>✓ {s['ok']} ok</span> &nbsp;&nbsp; "
                              f"<span style='color:{T.NEUTRAL}'>! {s['warn']} atenção</span> &nbsp;&nbsp; "
                              f"<span style='color:{T.NEGATIVE}'>✗ {s['error']} problema(s)</span> &nbsp;&nbsp; "
                              f"<span style='color:{T.MUTED}'>• {s['info']} informativo(s)</span>")
        fixable = [c for c in self.diag_checks if c.fix and c.level in ("error", "warn")]
        self.diag_fix_btn.setEnabled(bool(fixable))
        self.diag_opt.setEnabled(any(c.fix and c.fix[0] == "install" and c.level == "info"
                                     for c in self.diag_checks))
        self.diag_cmd.setEnabled(bool(S.missing_packages(self.diag_checks, True)))

    def diag_copy_report(self):
        QGuiApplication.clipboard().setText(S.report(self.diag_checks, VERSION))
        self.status_lbl.setText("Relatório de diagnóstico copiado.")

    def diag_copy_cmd(self):
        cmd = S.install_command(S.missing_packages(self.diag_checks, True))
        QGuiApplication.clipboard().setText(cmd)
        D.message(self, "Comando copiado", "Cole no terminal para instalar tudo o que falta:", "info", detail=cmd)

    def diag_fix_all(self, optional: bool):
        if optional:
            sel = [c for c in self.diag_checks if c.fix and c.fix[0] == "install" and c.level == "info"]
        else:
            sel = [c for c in self.diag_checks if c.fix and c.level in ("error", "warn") and c.fix[0] != "integrate"]
        self.diag_fix(sel)

    def diag_fix(self, checks):
        pkgs, steps = [], []
        for c in checks:
            if c.fix[0] == "install":
                pkgs += [p for p in c.fix[1] if p not in pkgs]
        manual = not B.which("pkexec") and os.geteuid() != 0
        if pkgs and (manual or S.DISTRO.immutable or not S.DISTRO.pm):
            cmd = S.install_command(pkgs)
            QGuiApplication.clipboard().setText(cmd)
            why = ("o pkexec (que pede a senha) não está instalado" if manual else
                   "este sistema é imutável" if S.DISTRO.immutable else "a distribuição não foi reconhecida")
            D.message(self, "Instalar manualmente", f"Não dá para instalar pelo DiskScope porque {why}. O comando "
                      "abaixo foi copiado — cole no terminal e depois clique em “Verificar novamente”.", "warn",
                      detail=cmd)
            return
        if not self.need_root():
            return
        if pkgs:
            pm = S.DISTRO.pm

            def inst(ctx, pm=pm, pkgs=list(pkgs)):
                ctx.log(f"$ instalar via {pm}: {' '.join(pkgs)}")
                return B.ROOT.install(pm, pkgs, lambda line, cr=False: None if cr else ctx.log(line))[0]
            steps.append(B.Step(f"Instalar pacotes ({S.DISTRO.pm}): {', '.join(pkgs)}", inst))
        for c in checks:
            if c.fix[0] == "modprobe":
                steps.append(B.Step("Carregar módulos do kernel: " + ", ".join(c.fix[1]), [B.C("modprobe", *c.fix[1])]))
            elif c.fix[0] == "udisks":
                steps.append(B.Step("Iniciar e ativar o serviço udisks2",
                                    [B.C("systemctl", "enable", "--now", "udisks2.service")]))
            elif c.fix[0] == "trimtimer":
                steps += B.plan_trim_timer(True)
            elif c.fix[0] == "integrate":
                steps.append(B.Step("Instalar integração com o polkit",
                                    lambda ctx: B.ROOT.integrate(True, lambda l, cr=False: ctx.log(l))[0]))
        if steps:
            self.run_plan("Corrigir dependências", steps, skip_confirm=False)
            self.run_diag()
