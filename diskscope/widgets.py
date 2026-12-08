"""Widgets desenhados: mapa de disco estilo Gerenciamento de Disco, barras e logotipo."""
from __future__ import annotations

from PySide6.QtCore import Qt, QRectF, Signal, QPointF
from PySide6.QtGui import (QPainter, QColor, QBrush, QPen, QFont, QFontMetrics, QLinearGradient,
                           QPainterPath, QIcon, QPixmap)
from PySide6.QtWidgets import QWidget, QSizePolicy

from . import backend as B
from . import theme as T

INFO_W = 178
ROW_H = 112


def seg_key(seg) -> tuple:
    if isinstance(seg, B.Partition):
        return ("part", seg.path)
    if isinstance(seg, B.Free):
        return ("free", seg.disk.path, seg.start)
    if isinstance(seg, B.Disk):
        return ("disk", seg.path)
    return ("none",)


def layout(segs, x0: float, width: float, gap: float = 3, minw: float = 70):
    n = len(segs)
    if n == 0:
        return []
    avail = max(10.0, width - gap * (n - 1))
    mins = []
    for s in segs:
        inner = getattr(s, "_inner", None) if getattr(s, "kind", "") == "extended" else None
        mins.append(minw * max(1, len(inner)) + 8 if inner else minw)
    if sum(mins) >= avail:
        widths = [avail * m / sum(mins) for m in mins]
    else:
        fixed = [False] * n
        while True:
            free_w = avail - sum(mins[i] for i in range(n) if fixed[i])
            tot = sum(max(1, segs[i].size) for i in range(n) if not fixed[i]) or 1
            changed = False
            for i in range(n):
                if not fixed[i] and free_w * max(1, segs[i].size) / tot < mins[i]:
                    fixed[i] = True
                    changed = True
            if not changed or all(fixed):
                break
        widths = [mins[i] if fixed[i] else free_w * max(1, segs[i].size) / tot for i in range(n)]
    out, x = [], x0
    for s, w in zip(segs, widths):
        out.append((s, x, w))
        x += w + gap
    return out


def seg_title(seg) -> str:
    if isinstance(seg, B.Free):
        return "Não alocado" if not seg.in_extended else "Espaço livre"
    if seg.kind == "extended":
        return f"Estendida ({seg.name})"
    if seg.label:
        return f"{seg.label} ({seg.name})"
    if seg.partlabel:
        return f"{seg.partlabel} ({seg.name})"
    return seg.name


def seg_status(seg) -> str:
    if isinstance(seg, B.Free):
        return "Pode criar um novo volume"
    if seg.pending == "new":
        return "Pendente: será criada"
    if seg.pending == "fmt":
        return "Pendente: será formatada"
    if seg.pending == "changed":
        return "Pendente: será alterada"
    if seg.is_crypt:
        h = seg.luks_open
        if not h:
            return "🔒 Bloqueado (" + ("BitLocker" if seg.fstype == "BitLocker" else "LUKS") + ")"
        return "🔓 Desbloqueado" + (f" → {h['mountpoints'][0]}" if h.get("mountpoints") else "")
    if seg.swap_active:
        return "Swap ativa"
    if seg.mountpoints:
        return "Montado em " + seg.mountpoints[0]
    if seg.holders:
        h = seg.holders[0]
        if h.get("mountpoints"):
            return f"{h.get('type', '').upper()} → {h['mountpoints'][0]}"
        return f"Em uso ({h.get('type', '')})"
    if seg.is_esp:
        return "Íntegro (Partição EFI)"
    return "Íntegro"


def seg_color(seg) -> str:
    if isinstance(seg, B.Free):
        return T.mix(T.WINDOW, T.TEXT, 0.30)
    if seg.kind == "extended":
        return T.GREEN
    return B.fs_color(seg.fstype)


class DiskMap(QWidget):
    clicked = Signal(tuple)
    context = Signal(tuple, object)
    activated = Signal(tuple)
    resizeDrag = Signal(tuple, object, object)   # chave, novo início, novo tamanho (bytes)

    def __init__(self, disk: B.Disk, parent=None):
        super().__init__(parent)
        self.disk = disk
        self.selected: tuple = ()
        self.hover: tuple = ()
        self._rects: list = []
        self._drag = None
        self._ghost = None
        self.editable = True
        self.setMouseTracking(True)
        self._metrics()
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumWidth(self.info_w + 300)

    def _metrics(self):
        """Mede as fontes reais (a do sistema pode ser bem maior) e calcula a altura das faixas
        para que nenhuma linha de texto fique sobre outra."""
        self.ensurePolished()
        base = QFont(self.font())
        self.f_title = QFont(base)
        self.f_title.setBold(True)
        self.f_title.setPointSizeF(10.5)
        self.f_small = QFont(base)
        self.f_small.setPointSizeF(8.5)
        self.f_block = QFont(base)
        self.f_block.setBold(True)
        self.f_block.setPointSizeF(9.5)
        self.lt = QFontMetrics(self.f_title).height()
        self.ls = QFontMetrics(self.f_small).height()
        self.lb = QFontMetrics(self.f_block).height()
        self.k = max(1.0, self.ls / 15.0)
        self.info_w = int(INFO_W * min(self.k, 1.35))
        head = max(10 + self.lt + self.ls, 12 + 34) + 6          # título + subtítulo (ou ícone)
        info_need = head + 4 * (self.ls + 1) + 8                  # tamanho, tabela, estado, modelo
        block_need = 11 + self.lb + 2 + 2 * (self.ls + 1) + 6 + 16  # título, 2 linhas, barra de uso
        self.row_h = max(ROW_H, info_need, block_need) + 6
        self.setMinimumHeight(self.row_h)
        self.setMaximumHeight(self.row_h)

    def set_selected(self, key):
        self.selected = key
        self.update()

    # --------------------------------------------------------- desenho
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        W, H = self.width(), self.height() - 6
        self._rects = []
        d = self.disk

        # caixa do disco
        IW = self.info_w
        box = QRectF(0, 0, IW, H)
        dk = seg_key(d)
        path = QPainterPath()
        path.addRoundedRect(box, 5, 5)
        p.fillPath(path, QColor(T.SURFACE))
        p.setPen(QPen(QColor(T.BORDER), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 5, 5)
        self._draw_disk_icon(p, QRectF(10, 12, 28, 34), d)
        p.setFont(self.f_title)
        p.setPen(QColor(T.TEXT))
        y = 10
        p.drawText(QRectF(46, y, IW - 50, self.lt), Qt.AlignLeft | Qt.AlignVCenter, f"Disco {d.index}")
        y += self.lt + 2
        # etiqueta do tipo (SSD, HDD, USB…)
        fpill = QFont(self.f_small)
        fpill.setBold(True)
        fpill.setPointSizeF(7.5)
        fmp = QFontMetrics(fpill)
        kind = (d.kind_text or "").upper()
        pw = fmp.horizontalAdvance(kind) + 12
        pr = QRectF(46, y, pw, fmp.height() + 2)
        kcol = {"SSD": T.ACCENT, "NVME": "#b48cff", "HDD": "#d9a45b", "USB": T.POSITIVE, "REMOVÍVEL": T.POSITIVE}.get(kind.split()[0] if kind
                                                                                          else "", T.MUTED)
        p.setPen(Qt.NoPen)
        c2 = QColor(kcol)
        c2.setAlpha(45)
        p.setBrush(c2)
        p.drawRoundedRect(pr, pr.height() / 2, pr.height() / 2)
        p.setFont(fpill)
        p.setPen(QColor(kcol))
        p.drawText(pr, Qt.AlignCenter, kind)
        p.setFont(self.f_small)
        fm = QFontMetrics(self.f_small)
        p.setPen(QColor(T.MUTED))
        p.drawText(QRectF(pr.right() + 6, y, IW - pr.right() - 10, pr.height()), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(d.name, Qt.ElideRight, int(IW - pr.right() - 10)))
        y = max(y + pr.height(), 12 + 34) + 6
        fsz = QFont(self.f_block)
        p.setFont(fsz)
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(12, y, IW - 16, self.lb), Qt.AlignLeft | Qt.AlignVCenter,
                   B.human(d.size) + ("" if not d.ro else "  ·  somente leitura"))
        y += self.lb + 1
        p.setFont(self.f_small)
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(12, y, IW - 16, self.ls), Qt.AlignLeft | Qt.AlignVCenter, d.table_text)
        y += self.ls + 1
        if d.model:
            p.setPen(QColor(T.MUTED))
            p.drawText(QRectF(12, y, IW - 16, self.ls), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(d.model, Qt.ElideRight, IW - 18))
        # barra de espaço alocado
        if d.pttype and d.size:
            alloc = sum(x.size for x in d.parts if x.kind != "logical")
            br = QRectF(12, H - 11, IW - 24, 4)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.TRACK))
            p.drawRoundedRect(br, 2, 2)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(br.left(), br.top(), max(2.0, br.width() * min(1.0, alloc / d.size)), 4), 2, 2)
        if self.selected == dk:
            p.setPen(QPen(QColor(T.ACCENT), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(box.adjusted(1, 1, -1, -1), 5, 5)
        self._rects.append((box, d, dk))

        area = QRectF(self.info_w + 5, 0, W - self.info_w - 6, H)
        if not d.pttype:
            r = area
            k = seg_key(d)
            p.fillRect(r, QColor(T.VIEW))
            p.fillRect(r, QBrush(QColor(T.BORDER), Qt.BDiagPattern))
            p.fillRect(QRectF(r.left(), r.top(), r.width(), 4),
                       QColor(B.fs_color(d.whole_fs) if d.whole_fs else T.mix(T.WINDOW, T.TEXT, 0.30)))
            f = QFont(self.f_title)
            p.setFont(f)
            p.setPen(QColor(T.TEXT))
            title = (f"Sistema de arquivos sem tabela ({B.fs_display(d.whole_fs)})" if d.whole_fs
                     else "Disco não inicializado")
            p.drawText(r.adjusted(10, 14, -6, 0), Qt.AlignLeft | Qt.AlignTop, title)
            p.setFont(self.f_small)
            p.setPen(QColor(T.MUTED))
            sub = ("Montado em " + d.whole_mounts[0]) if d.whole_mounts else \
                "Clique com o botão direito → Criar tabela de partições"
            p.drawText(r.adjusted(10, 18 + self.lt, -6, 0), Qt.AlignLeft | Qt.AlignTop, sub)
            if self.selected == k:
                p.setPen(QPen(QColor(T.ACCENT), 2))
                p.drawRect(r.adjusted(1, 1, -1, -1))
            return

        for seg, x, w in layout(d.segments, area.left(), area.width()):
            r = QRectF(x, area.top(), w, area.height())
            if isinstance(seg, B.Partition) and seg.kind == "extended":
                k = seg_key(seg)
                p.fillRect(r, QColor(T.tint(T.POSITIVE, 0.06, T.VIEW)))
                pen = QPen(QColor(T.GREEN), 3 if self.selected == k else 2)
                p.setPen(pen)
                p.drawRect(r.adjusted(1, 1, -1, -1))
                self._rects.append((r, seg, k))
                inner = getattr(seg, "_inner", [])
                ir = r.adjusted(5, 5, -5, -5)
                if not inner:
                    p.setPen(QColor(T.MUTED))
                    p.drawText(ir, Qt.AlignCenter, "Estendida vazia")
                for s2, x2, w2 in layout(inner, ir.left(), ir.width(), minw=66):
                    self._draw_block(p, QRectF(x2, ir.top(), w2, ir.height()), s2)
            else:
                self._draw_block(p, r, seg)
        self._paint_ghost(p)

    def _draw_disk_icon(self, p: QPainter, r: QRectF, d: B.Disk):
        p.save()
        path = QPainterPath()
        path.addRoundedRect(r, 4, 4)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(T.mix(T.WINDOW, T.TEXT, 0.42)))
        g.setColorAt(1, QColor(T.mix(T.WINDOW, T.TEXT, 0.26)))
        p.fillPath(path, g)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(T.ACCENT))
        if d.rota:
            c = QPointF(r.center().x(), r.center().y() - 3)
            p.setBrush(QColor(T.mix(T.WINDOW, T.TEXT, 0.75)))
            p.drawEllipse(c, 9, 9)
            p.setBrush(QColor(T.mix(T.WINDOW, T.TEXT, 0.26)))
            p.drawEllipse(c, 2.5, 2.5)
        else:
            p.drawRoundedRect(QRectF(r.left() + 6, r.top() + 7, r.width() - 12, 4), 1, 1)
            p.drawRoundedRect(QRectF(r.left() + 6, r.top() + 14, r.width() - 12, 4), 1, 1)
        p.setBrush(QColor(T.GREEN))
        p.drawEllipse(QPointF(r.right() - 6, r.bottom() - 6), 2.2, 2.2)
        p.restore()

    def _draw_block(self, p: QPainter, r: QRectF, seg):
        k = seg_key(seg)
        sel = self.selected == k
        hov = self.hover == k
        self._rects.append((r, seg, k))
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(r, 4, 4)
        p.setClipPath(clip)
        if isinstance(seg, B.Free):
            p.fillRect(r, QColor(T.VIEW if not hov else T.HOVER))
            p.fillRect(r, QBrush(QColor(T.BORDER), Qt.BDiagPattern))
        else:
            fc = seg_color(seg)
            p.fillRect(r, QColor(T.mix(T.SURFACE, fc, 0.16 if hov else 0.08)))
        col = QColor(seg_color(seg))
        p.fillRect(QRectF(r.left(), r.top(), r.width(), 4), col)

        p.setFont(self.f_block)
        fm = QFontMetrics(self.f_block)
        tw = r.width() - 14
        tx = r.left() + 8
        y = r.top() + 11
        reserve = 0
        frame = QPainterPath()
        frame.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        p.strokePath(frame, QPen(QColor(T.BORDER), 1))
        if isinstance(seg, B.Partition) and seg.pending:
            ftag = QFont(self.font())
            ftag.setPointSizeF(7)
            ftag.setBold(True)
            tagw = QFontMetrics(ftag).horizontalAdvance("NOVA" if seg.pending == "new" else "PENDENTE") + 10
            if r.width() > tagw + 50:
                reserve = tagw + 6
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(tx, y, tw - reserve, self.lb), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(seg_title(seg), Qt.ElideRight, int(tw - reserve)))
        y += self.lb + 2
        p.setFont(self.f_small)
        fm = QFontMetrics(self.f_small)
        if isinstance(seg, B.Free):
            l2 = B.human(seg.size)
        else:
            l2 = f"{B.human(seg.size)} {B.fs_display(seg.fstype)}"
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(tx, y, tw, self.ls), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(l2, Qt.ElideRight, int(tw)))
        y += self.ls + 1
        # estado com indicador colorido
        dot = None
        if isinstance(seg, B.Partition) and not seg.pending:
            if seg.mounted or seg.swap_active or (seg.luks_open and seg.luks_open.get("mountpoints")):
                dot = T.GREEN
            elif seg.is_crypt:
                dot = T.NEUTRAL
            elif seg.kind != "extended":
                dot = T.DISABLED
        sx = tx
        if dot and tw > 40:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(dot))
            p.drawEllipse(QPointF(tx + 3.5, y + self.ls / 2), 3.2, 3.2)
            sx = tx + 11
        st = seg_status(seg).replace("🔒 ", "").replace("🔓 ", "")
        p.setPen(QColor(T.MUTED))
        p.drawText(QRectF(sx, y, tw - (sx - tx), self.ls), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(st, Qt.ElideRight, int(tw - (sx - tx))))
        if isinstance(seg, B.Partition) and seg.fsused is not None and seg.fssize:
            frac = max(0.0, min(1.0, seg.fsused / seg.fssize))
            br = QRectF(tx, r.bottom() - 13, tw, 6)
            pct = f"{frac * 100:.0f}%"
            pw = fm.horizontalAdvance(pct) + 6
            if tw > pw + 40:
                br.setWidth(tw - pw)
                p.setPen(QColor(T.TEXT))
                p.drawText(QRectF(br.right() + 4, br.center().y() - self.ls / 2, pw, self.ls),
                           Qt.AlignRight | Qt.AlignVCenter, pct)
            hot = frac > 0.9
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T.TRACK))
            p.drawRoundedRect(br, 3, 3)
            p.setBrush(QColor(T.NEGATIVE if hot else T.ACCENT))
            p.drawRoundedRect(QRectF(br.left(), br.top(), max(3.0, br.width() * frac), br.height()), 3, 3)
        if isinstance(seg, B.Partition) and seg.pending:
            pen = QPen(QColor(T.NEUTRAL), 2, Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
            tag = "NOVA" if seg.pending == "new" else "PENDENTE"
            f2 = QFont(self.font())
            f2.setPointSizeF(7)
            f2.setBold(True)
            p.setFont(f2)
            tw2 = QFontMetrics(f2).horizontalAdvance(tag) + 10
            if r.width() > tw2 + 50:
                tr = QRectF(r.right() - tw2 - 4, r.top() + 10, tw2, QFontMetrics(f2).height() + 2)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(T.tint(T.NEUTRAL, 0.30, T.SURFACE)))
                p.drawRoundedRect(tr, 3, 3)
                p.setPen(QColor(T.TEXT))
                p.drawText(tr, Qt.AlignCenter, tag)
        if sel:
            sc = QColor(T.ACCENT)
            sc.setAlpha(36)
            p.fillRect(r, sc)
            p.setPen(QPen(QColor(T.ACCENT), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 4, 4)
        p.restore()

    # ---------------------------------------------------------- mouse
    EDGE = 6

    def _hit(self, pos):
        for r, obj, k in reversed(self._rects):
            if r.contains(pos):
                return k
        if not self.disk.pttype and pos.x() > self.info_w:
            return seg_key(self.disk)
        return None

    def _rect_of(self, seg):
        k = seg_key(seg)
        for r, obj, kk in self._rects:
            if kk == k:
                return r
        return None

    def _edge_at(self, pos):
        """Retorna (partição, 'left'|'right') se o mouse estiver sobre uma borda arrastável."""
        if not self.editable:
            return None
        for r, obj, k in reversed(self._rects):
            if not isinstance(obj, B.Partition) or obj.kind == "extended" or obj.pending == "new":
                continue
            if not (r.top() <= pos.y() <= r.bottom()):
                continue
            before, after = self.disk.neighbors(obj)
            if abs(pos.x() - r.right()) <= self.EDGE and (after or B.can_shrink(obj.fstype) or
                                                           obj.pending == "fmt"):
                return obj, "right"
            if abs(pos.x() - r.left()) <= self.EDGE and before and B.can_move(obj)[0]:
                return obj, "left"
        return None

    def _pieces(self, p):
        """Trechos (px0, px1, b0, b1) dos blocos envolvidos no arrasto, da esquerda para a direita."""
        before, after = self.disk.neighbors(p)
        out = []
        for seg in (before, p, after):
            if seg is None:
                continue
            r = self._rect_of(seg)
            if r is not None:
                out.append((r.left(), r.right(), seg.start, seg.end))
        return out

    def _x_to_bytes(self, pieces, x):
        if x <= pieces[0][0]:
            return pieces[0][2]
        for px0, px1, b0, b1 in pieces:
            if x <= px1:
                return int(b0 + (max(x, px0) - px0) / max(1.0, px1 - px0) * (b1 - b0))
        return pieces[-1][3]

    def _bytes_to_x(self, pieces, v):
        for px0, px1, b0, b1 in pieces:
            if v <= b1:
                return px0 + (max(v, b0) - b0) / max(1, b1 - b0) * (px1 - px0)
        return pieces[-1][1]

    def _drag_geometry(self, x):
        p, side = self._drag
        before, after = self.disk.neighbors(p)
        pieces = self._pieces(p)
        v = self._x_to_bytes(pieces, x)
        if side == "right":
            hi = after.end if after else p.end
            end = min(max(B.align_down(v, B.MiB), p.start + B.MiB), hi)
            return p.start, end - p.start
        lo = before.start if before else p.start
        start = max(min(B.align_up(v, B.MiB), p.end - B.MiB), lo)
        return start, p.end - start

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._drag:
            self._ghost = self._drag_geometry(pos.x())
            st, sz = self._ghost
            self.setToolTip("")
            from PySide6.QtWidgets import QToolTip
            QToolTip.showText(ev.globalPosition().toPoint(),
                              f"{B.human(sz)}  ·  início {st // B.MiB} MiB", self)
            self.update()
            return
        edge = self._edge_at(pos)
        self.setCursor(Qt.SizeHorCursor if edge else Qt.ArrowCursor)
        k = self._hit(pos) or ()
        if k != self.hover:
            self.hover = k
            self.update()

    def leaveEvent(self, ev):
        self.hover = ()
        self.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            edge = self._edge_at(ev.position())
            if edge:
                self._drag = edge
                self._ghost = None
                self.clicked.emit(seg_key(edge[0]))
                return
        k = self._hit(ev.position())
        if not k:
            return
        self.clicked.emit(k)
        if ev.button() == Qt.RightButton:
            self.context.emit(k, ev.globalPosition().toPoint())

    def mouseReleaseEvent(self, ev):
        if self._drag:
            p = self._drag[0]
            g = self._ghost
            self._drag = None
            self._ghost = None
            self.update()
            if g and (abs(g[0] - p.start) >= B.MiB or abs(g[1] - p.size) >= B.MiB):
                self.resizeDrag.emit(seg_key(p), g[0], g[1])

    def mouseDoubleClickEvent(self, ev):
        k = self._hit(ev.position())
        if k:
            self.activated.emit(k)

    def _paint_ghost(self, p: QPainter):
        if not (self._drag and self._ghost):
            return
        part = self._drag[0]
        st, sz = self._ghost
        pieces = self._pieces(part)
        r = self._rect_of(part)
        x0, x1 = self._bytes_to_x(pieces, st), self._bytes_to_x(pieces, st + sz)
        g = QRectF(x0, r.top(), max(4.0, x1 - x0), r.height())
        gc = QColor(T.ACCENT)
        gc.setAlpha(60)
        p.fillRect(g, gc)
        p.setPen(QPen(QColor(T.TEXT), 2, Qt.DashLine))
        p.setBrush(Qt.NoBrush)
        p.drawRect(g.adjusted(1, 1, -1, -1))


class UsageBar(QWidget):
    """Barra de uso; o preenchimento cresce/encolhe animado ao trocar de volume."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from scopekit.anim import Tween
        self.frac = None
        self.neutral = False
        self._tw = Tween(self, 0.0)
        self.setFixedHeight(8)

    def set_frac(self, f, neutral=False):
        changed = f != self.frac
        self.frac = f
        self.neutral = neutral
        self.setVisible(f is not None)
        if f is not None and changed:
            self._tw.to(f)
        self.update()

    def paintEvent(self, ev):
        if self.frac is None:
            return
        frac = self._tw.value
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, 0, self.width(), self.height())
        rad = r.height() / 2
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(T.INPUT))
        p.drawRoundedRect(r, rad, rad)
        hot = self.frac > 0.9 and not self.neutral
        p.setBrush(QColor(T.NEGATIVE if hot else T.ACCENT))
        if frac > 0.002:
            p.drawRoundedRect(QRectF(0, 0, max(r.height(), r.width() * frac), r.height()), rad, rad)


class SplitPreview(QWidget):
    """Barra de pré-visualização: [usado/partição | livre] usada nos diálogos."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parts: list = []  # (bytes, color, label)
        self.setFixedHeight(54)

    def set_parts(self, parts):
        self.parts = parts
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        total = sum(max(0, b) for b, _, _ in self.parts) or 1
        x = 0.0
        W, H = self.width(), self.height()
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        p.setFont(f)
        fm = QFontMetrics(f)
        for b, color, label in self.parts:
            w = W * max(0, b) / total
            if w <= 0:
                continue
            r = QRectF(x, 0, w - 2 if w > 3 else w, H)
            if color == "free":
                p.fillRect(r, QColor(T.VIEW))
                p.fillRect(r, QBrush(QColor(T.BORDER), Qt.BDiagPattern))
                p.fillRect(QRectF(r.left(), 0, r.width(), 4), QColor(T.mix(T.WINDOW, T.TEXT, 0.30)))
            else:
                p.fillRect(r, QColor(T.mix(T.SURFACE, color, 0.10)))
                p.fillRect(QRectF(r.left(), 0, r.width(), 4), QColor(color))
            p.setPen(QColor(T.TEXT))
            txt = fm.elidedText(label, Qt.ElideRight, int(max(0, r.width() - 10)))
            p.drawText(r.adjusted(6, 8, -4, 0), Qt.AlignLeft | Qt.AlignVCenter, txt)
            x += w


def app_icon() -> QIcon:
    """Ícone do app desenhado em cada tamanho (fica nítido no painel, no menu e na janela)."""
    ic = QIcon()
    for sz in (16, 22, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(sz, sz)
        pm.fill(Qt.transparent)
        paint_logo(QPainter(pm), sz)
        ic.addPixmap(pm)
    return ic


def paint_logo(p: QPainter, s: int):
    """Ícone no estilo Breeze (Plasma 6): SSD de 2,5" com etiqueta mostrando a barra de partições.
    Nos tamanhos pequenos a palavra "SSD" sai e a barra de partições cresce."""
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    FR, PART = (0.42, 0.26, 0.18, 0.14), ("#3daee9", "#27ae60", "#f67400", "#9b59b6")

    def lin_v(r, a, b):
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(a))
        g.setColorAt(1, QColor(b))
        return g

    def rounded(r, rad):
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        return path

    body = QRectF(s * 0.06, s * 0.16, s * 0.88, s * 0.68)
    p.setPen(Qt.NoPen)
    for i in range(7):                               # sombra suave
        p.setBrush(QColor(0, 0, 0, 9))
        p.drawRoundedRect(body.adjusted(-i * s / 600, i * s / 260, i * s / 600, i * s / 150), s * 0.07, s * 0.07)
    p.fillPath(rounded(body, s * 0.07), lin_v(body, "#4b5259", "#2a2e32"))
    p.strokePath(rounded(body.adjusted(s * 0.018, s * 0.018, -s * 0.018, -s * 0.018), s * 0.055),
                 QPen(QColor(255, 255, 255, 28), max(0.6, s * 0.006)))
    # etiqueta
    lab = QRectF(body.left() + s * 0.07, body.top() + s * 0.08, body.width() - s * 0.14, body.height() - s * 0.20)
    p.fillPath(rounded(lab, s * 0.035), lin_v(lab, "#fcfcfc", "#e3e6e8"))

    def bar(x, y, w, h):
        p.setPen(Qt.NoPen)
        for f, c in zip(FR, PART):
            p.setBrush(QColor(c))
            p.drawRoundedRect(QRectF(x, y, w * f - s * 0.016, h), s * 0.018, s * 0.018)
            x += w * f

    if s >= 48:
        f = QFont("Noto Sans")
        f.setBold(True)
        f.setPixelSize(max(6, int(s * 0.085)))
        p.setFont(f)
        p.setPen(QColor("#31363b"))
        p.drawText(QRectF(lab.left() + s * 0.045, lab.top() + s * 0.03, lab.width(), s * 0.11),
                   Qt.AlignLeft | Qt.AlignVCenter, "SSD")
        bar(lab.left() + s * 0.045, lab.top() + s * 0.17, lab.width() - s * 0.09, s * 0.14)
    else:
        bar(lab.left() + s * 0.045, lab.top() + s * 0.10, lab.width() - s * 0.09, s * 0.22)
    # conector SATA e LED
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#1b1e20"))
    p.drawRoundedRect(QRectF(body.left() + s * 0.14, body.bottom() - s * 0.07, s * 0.26, s * 0.04), s * 0.01, s * 0.01)
    p.drawRoundedRect(QRectF(body.left() + s * 0.44, body.bottom() - s * 0.07, s * 0.16, s * 0.04), s * 0.01, s * 0.01)
    p.setBrush(QColor("#27ae60"))
    p.drawEllipse(QPointF(body.right() - s * 0.09, body.bottom() - s * 0.05), s * 0.022, s * 0.022)
    p.end()
