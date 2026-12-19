"""Vista de página PDF con selección, subrayado y barra de anotación."""
from __future__ import annotations

import html
from bisect import bisect_right
from collections import OrderedDict

import pymupdf as fitz
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea, QApplication, QFrame, QHBoxLayout, QToolButton,
    QToolTip,
)

from annotations import COLORS, COLOR_NAMES, join_words, union_rect
from theme import BACKGROUNDS, load_icon


class AnnotBar(QFrame):
    colorPicked = Signal(str)
    kindPicked = Signal(str)
    noteClicked = Signal()
    copyClicked = Signal()
    deleteClicked = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("annotbar")
        self.setAutoFillBackground(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 5, 7, 5)
        lay.setSpacing(5)
        self._swatch_btns: list[tuple[QToolButton, str]] = []
        for name, (r, g, b) in COLORS.items():
            btn = QToolButton()
            btn.setFixedSize(22, 22)
            btn.setToolTip(f"Color {COLOR_NAMES[name].lower()}")
            btn.setProperty("swatch", True)
            btn.setStyleSheet(f"background: rgb({r},{g},{b});")
            btn.clicked.connect(lambda _=False, n=name: self.colorPicked.emit(n))
            self._swatch_btns.append((btn, name))
            lay.addWidget(btn)
        self._icon_btns: list[tuple[QToolButton, str, str]] = []
        self.hl_btn = QToolButton()
        self.hl_btn.setToolTip("Marcatextos (resaltar fondo)")
        self.hl_btn.setAutoRaise(True)
        self.hl_btn.setCheckable(True)
        self.hl_btn.clicked.connect(lambda: self.kindPicked.emit("highlight"))
        self._icon_btns.append((self.hl_btn, "highlight.svg", "M"))
        lay.addWidget(self.hl_btn)

        self.ul_btn = QToolButton()
        self.ul_btn.setToolTip("Subrayar (línea debajo del texto)")
        self.ul_btn.setAutoRaise(True)
        self.ul_btn.setCheckable(True)
        self.ul_btn.clicked.connect(lambda: self.kindPicked.emit("underline"))
        self._icon_btns.append((self.ul_btn, "underline.svg", "S̲"))
        lay.addWidget(self.ul_btn)

        self.st_btn = QToolButton()
        self.st_btn.setToolTip("Tachar")
        self.st_btn.setAutoRaise(True)
        self.st_btn.setCheckable(True)
        self.st_btn.clicked.connect(lambda: self.kindPicked.emit("strike"))
        self._icon_btns.append((self.st_btn, "strike.svg", "S̶"))
        lay.addWidget(self.st_btn)

        for tip, svg, fallback, sig in [
            ("Añadir o editar nota", "note_latex.svg", "✎", self.noteClicked.emit),
            ("Copiar texto", "copy.svg", "⧉", self.copyClicked.emit),
        ]:
            b = QToolButton()
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, f=sig: f())
            self._icon_btns.append((b, svg, fallback))
            lay.addWidget(b)
        self.del_btn = QToolButton()
        self.del_btn.setToolTip("Eliminar anotación")
        self.del_btn.setAutoRaise(True)
        self.del_btn.clicked.connect(lambda: self.deleteClicked.emit())
        self._icon_btns.append((self.del_btn, "delete.svg", "✕"))
        lay.addWidget(self.del_btn)
        self.hide()

    def set_theme(self, theme: str):
        for btn, svg, fallback in self._icon_btns:
            ic = load_icon(svg, theme)
            btn.setIcon(ic)
            btn.setText("" if not ic.isNull() else fallback)

    def show_at(self, pos: QPoint, existing: bool, active_kind: str = "highlight"):
        self.del_btn.setVisible(existing)
        self.hl_btn.setChecked(active_kind == "highlight")
        self.ul_btn.setChecked(active_kind == "underline")
        self.st_btn.setChecked(active_kind == "strike")
        self.adjustSize()
        par = self.parentWidget()
        x = min(max(4, pos.x() - self.width() // 2), max(4, par.width() - self.width() - 4))
        y = pos.y() - self.height() - 14
        if y < 4:
            y = pos.y() + 20
        self.move(x, y)
        self.show()
        self.raise_()

class PageView(QAbstractScrollArea):
    """Desplazamiento continuo con renderizado perezoso, caché y vista doble."""

    pageChanged = Signal(int)
    selectionFinished = Signal(object)   # QPoint (coords. del viewport)
    annotationClicked = Signal(object, object)  # Ann, QPoint
    barHide = Signal()
    linkActivated = Signal(dict)
    undoRequested = Signal()
    redoRequested = Signal()
    GAP = 14
    SPREAD_GAP = 16
    REFLOW_W, REFLOW_H = 540, 780  # tamaño de página para EPUB/MOBI/FB2/TXT

    def __init__(self):
        super().__init__()
        self.doc = None
        self.n = 0
        self.base: list[tuple[float, float]] = []
        self.offsets: list[float] = []
        self.row_offsets: list[float] = []
        self.total = 0
        self.maxw = 0.0
        self.zoom = 1.0
        self.fit_mode = "width"   # "width" | "page" | "none"
        self.double_page = False
        self.cover_offset = True  # en vista doble, la portada (pág. 1) va sola
        self.theme = "night"
        self.fontsize = 12.0
        self.cache: OrderedDict = OrderedDict()
        self.hits: dict[int, list] = {}
        self.current_hit: tuple[int, int] | None = None
        self.layout_id = 0
        self._last_page = -1
        self._quiet = False
        self._words: dict[int, list] = {}
        self._links: dict[int, list[dict]] = {}
        self.ann_by_page: dict[int, list] = {}
        self.sel_spans: dict = {}
        self.sel_text = ""
        self._sel_a = self._sel_b = None
        self._press = None
        self._press_word = None
        self._dragging = False
        self._hover_ann = None
        self._hover_link = None
        self.viewport().setMouseTracking(True)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.verticalScrollBar().setSingleStep(70)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self.viewport().update())

    # --- documento ---
    def set_document(self, doc):
        self.doc = doc
        self.relayout()

    def clear(self):
        self.doc = None
        self.n = 0
        self.base, self.offsets, self.row_offsets = [], [], []
        self.cache.clear()
        self.hits.clear()
        self._words.clear()
        self.ann_by_page = {}
        self.clear_selection(update=False)
        self.viewport().update()

    def refresh(self):
        """Recalcula el layout (p. ej. al cambiar entre vista única y vista doble)."""
        if self.doc:
            self._apply_zoom(page=self.current_page())
        else:
            self.viewport().update()

    def relayout(self):
        """Recalcula tamaños de página (también tras cambiar la fuente)."""
        d = self.doc
        self._quiet = True
        self.offsets = []
        self.row_offsets = []
        if d.is_reflowable:
            d.layout(width=self.REFLOW_W, height=self.REFLOW_H, fontsize=self.fontsize)
            self.n = d.page_count
            self.base = [(float(self.REFLOW_W), float(self.REFLOW_H))] * self.n
        else:
            self.n = d.page_count
            self.base = []
            for i in range(self.n):
                r = d.load_page(i).rect
                self.base.append((r.width, r.height))
        self.layout_id += 1
        self.cache.clear()
        self.hits.clear()
        self.current_hit = None
        self._words.clear()
        self.ann_by_page = {}
        self.clear_selection(update=False)
        self._apply_zoom(page=0)
        self._quiet = False
        self._last_page = -1

    def _row_count(self) -> int:
        if not self.n:
            return 0
        if not self.double_page:
            return self.n
        if self.cover_offset:
            return 1 + self.n // 2
        return (self.n + 1) // 2

    def _row_pages(self, row: int) -> list[int]:
        if not self.double_page:
            return [row]
        if self.cover_offset:
            if row == 0:
                return [0]
            p0 = 1 + (row - 1) * 2
            return [p0, p0 + 1] if p0 + 1 < self.n else [p0]
        p0 = row * 2
        return [p0, p0 + 1] if p0 + 1 < self.n else [p0]

    def _row_for_page(self, page: int) -> int:
        if not self.double_page:
            return page
        if self.cover_offset:
            return 0 if page == 0 else 1 + (page - 1) // 2
        return page // 2

    def _apply_zoom(self, page=None):
        if not self.base:
            return
        vp = self.viewport()
        if vp.width() < 60:
            return
        if page is None:
            page = self.current_page()
        if self.fit_mode in ("width", "page"):
            widths = sorted(w for w, _ in self.base)
            heights = sorted(h for _, h in self.base)
            med_w = widths[len(widths) // 2]
            med_h = heights[len(heights) // 2]
            any_spread = self.double_page and (
                self.n > 2 or (self.n == 2 and not self.cover_offset)
            )
            if any_spread:
                avail_w = max(80.0, vp.width() - 2 * self.GAP - self.SPREAD_GAP)
                zw = avail_w / (2.0 * med_w)
            else:
                zw = max(80.0, vp.width() - 2 * self.GAP) / med_w
            if self.fit_mode == "page":
                zh = max(80.0, vp.height() - 2 * self.GAP) / med_h
                self.zoom = max(0.2, min(zw, zh))
            else:
                self.zoom = max(0.2, zw)

        y = float(self.GAP)
        self.offsets = [0.0] * self.n
        self.row_offsets = []
        max_row_w = 0.0
        for row in range(self._row_count()):
            ps = self._row_pages(row)
            self.row_offsets.append(y)
            row_h = max(self.base[p][1] for p in ps) * self.zoom
            row_w = sum(self.base[p][0] for p in ps) * self.zoom + (self.SPREAD_GAP if len(ps) == 2 else 0)
            max_row_w = max(max_row_w, row_w)
            for p in ps:
                self.offsets[p] = y
            y += row_h + self.GAP

        self.total = int(y)
        self.maxw = max_row_w
        vb, hb = self.verticalScrollBar(), self.horizontalScrollBar()
        vb.setRange(0, max(0, self.total - vp.height()))
        vb.setPageStep(vp.height())
        hb.setRange(0, max(0, int(self.maxw) + 2 * self.GAP - vp.width()))
        hb.setPageStep(vp.width())
        self.go_to(page)
        self.viewport().update()

    def _page_left(self, i: int, vw: float, sx: float) -> float:
        """Coordenada X izquierda de la página `i` en el viewport."""
        z = self.zoom
        canvas_w = max(vw, self.maxw + 2 * self.GAP)
        if not self.double_page:
            pw = self.base[i][0] * z
            return (canvas_w - pw) / 2 - sx
        row = self._row_for_page(i)
        ps = self._row_pages(row)
        if len(ps) == 1:
            pw = self.base[i][0] * z
            return (canvas_w - pw) / 2 - sx
        p_left, p_right = ps
        wl = self.base[p_left][0] * z
        wr = self.base[p_right][0] * z
        spread_w = wl + self.SPREAD_GAP + wr
        x0 = (canvas_w - spread_w) / 2 - sx
        return x0 if i == p_left else x0 + wl + self.SPREAD_GAP

    # --- navegación ---
    def current_page(self) -> int:
        if not self.row_offsets:
            return 0
        y = self.verticalScrollBar().value() + self.viewport().height() // 3
        row = min(len(self.row_offsets) - 1, max(0, bisect_right(self.row_offsets, y) - 1))
        return self._row_pages(row)[0]

    def go_to(self, page: int):
        if not self.offsets:
            return
        page = max(0, min(self.n - 1, page))
        self.verticalScrollBar().setValue(int(self.offsets[page]) - self.GAP)

    def go_to_rect(self, page: int, rect):
        if not self.offsets:
            return
        page = max(0, min(self.n - 1, page))
        y = int(self.offsets[page] + rect.y0 * self.zoom) - self.viewport().height() // 3
        self.verticalScrollBar().setValue(max(0, y))
        self.viewport().update()

    def _on_scroll(self, _):
        self.viewport().update()
        if self._quiet:
            return
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.pageChanged.emit(p)

    def set_zoom(self, z: float):
        self.fit_mode = "none"
        self.zoom = min(6.0, max(0.2, z))
        self._apply_zoom()

    def fit_width(self):
        self.fit_mode = "width"
        self._apply_zoom()

    def fit_page(self):
        self.fit_mode = "page"
        self._apply_zoom()

    def set_theme(self, theme: str):
        self.theme = theme
        self.cache.clear()
        self.viewport().update()

    # --- eventos ---
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.doc:
            self._apply_zoom()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1))
            e.accept()
        else:
            super().wheelEvent(e)

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Undo):
            self.undoRequested.emit()
            return
        if e.matches(QKeySequence.Redo):
            self.redoRequested.emit()
            return
        if e.matches(QKeySequence.Copy) and self.sel_text:
            QApplication.clipboard().setText(self.sel_text)
            return
        vb = self.verticalScrollBar()
        k, shift = e.key(), bool(e.modifiers() & Qt.ShiftModifier)
        if k == Qt.Key_Space:
            vb.setValue(vb.value() + (-1 if shift else 1) * int(vb.pageStep() * 0.9))
        elif k in (Qt.Key_Right, Qt.Key_N) and self.horizontalScrollBar().maximum() == 0:
            if self._row_count():
                target_row = min(self._row_count() - 1, self._row_for_page(self.current_page()) + 1)
                self.go_to(self._row_pages(target_row)[0])
        elif k in (Qt.Key_Left, Qt.Key_P) and self.horizontalScrollBar().maximum() == 0:
            if self._row_count():
                target_row = max(0, self._row_for_page(self.current_page()) - 1)
                self.go_to(self._row_pages(target_row)[0])
        else:
            super().keyPressEvent(e)

    # --- texto, selección y anotaciones ---
    def words(self, i: int):
        w = self._words.get(i)
        if w is None:
            raw = self.doc.load_page(i).get_text("words")
            w = [(fitz.Rect(t[:4]), t[4], t[5], t[6]) for t in raw]
            self._words[i] = w
        return w

    def nearest_word(self, i: int, pt):
        best, bd = None, 1e18
        for k, (r, _t, _b, _l) in enumerate(self.words(i)):
            dx = max(r.x0 - pt.x, 0, pt.x - r.x1)
            dy = max(r.y0 - pt.y, 0, pt.y - r.y1)
            d = dx * dx + 4 * dy * dy
            if d < bd:
                best, bd = k, d
        return best, bd ** 0.5

    def locate(self, pos):
        if not self.row_offsets:
            return 0, fitz.Point(0, 0)
        sy = self.verticalScrollBar().value()
        sx = self.horizontalScrollBar().value()
        vw = self.viewport().width()
        y = pos.y() + sy
        row = min(len(self.row_offsets) - 1, max(0, bisect_right(self.row_offsets, y) - 1))
        ps = self._row_pages(row)
        i = ps[0]
        if len(ps) == 2:
            left0 = self._page_left(ps[0], vw, sx)
            left1 = self._page_left(ps[1], vw, sx)
            pw0 = self.base[ps[0]][0] * self.zoom
            mid = (left0 + pw0 + left1) / 2
            if pos.x() >= mid:
                i = ps[1]
        left = self._page_left(i, vw, sx)
        return i, fitz.Point((pos.x() - left) / self.zoom, (y - self.offsets[i]) / self.zoom)

    def range_spans(self, a, b):
        if b < a:
            a, b = b, a
        spans, parts = {}, []
        for p in range(a[0], b[0] + 1):
            ws = self.words(p)
            if not ws:
                continue
            lo = a[1] if p == a[0] else 0
            hi = b[1] if p == b[0] else len(ws) - 1
            lines: OrderedDict = OrderedDict()
            for k in range(lo, hi + 1):
                r, t, blk, ln = ws[k]
                key = (blk, ln)
                lines[key] = union_rect(lines[key], r) if key in lines else fitz.Rect(r)
                parts.append(t)
            if lines:
                spans[p] = list(lines.values())
        return spans, join_words(parts)

    def has_selection(self) -> bool:
        return bool(self.sel_text.strip())

    def clear_selection(self, update=True):
        self.sel_spans, self.sel_text = {}, ""
        self._sel_a = self._sel_b = None
        if update:
            self.viewport().update()

    def set_annotations(self, anns):
        self.ann_by_page = {}
        for a in anns:
            for p in a.spans:
                self.ann_by_page.setdefault(p, []).append(a)
        self.viewport().update()

    def ann_at(self, pos):
        p, pt = self.locate(pos)
        for a in self.ann_by_page.get(p, []):
            for r in a.spans.get(p, []):
                if r.x0 - 1 <= pt.x <= r.x1 + 1 and r.y0 - 1 <= pt.y <= r.y1 + 1:
                    return a
        return None
    
    def links(self, i: int) -> list[dict]:
        cached = self._links.get(i)
        if cached is not None:
            return cached
        items: list[dict] = []
        try:
            for lk in self.doc.load_page(i).get_links() or []:
                rect_raw = lk.get("from")
                if not rect_raw:
                    continue
                entry = dict(lk)
                entry["rect"] = fitz.Rect(rect_raw)
                items.append(entry)
        except Exception:
            items = []
        self._links[i] = items
        return items

    def link_at(self, pos) -> dict | None:
        if not self.doc or not self.offsets:
            return None
        p, pt = self.locate(pos)
        for lk in self.links(p):
            if lk["rect"].contains(pt):
                return lk
        return None

    def _find(self, snippet, pages, last):
        for size in (30, 16):
            sn = snippet[-size:] if last else snippet[:size]
            if len(sn) < 3:
                continue
            for p in pages:
                rects = self.doc.load_page(p).search_for(sn)
                if rects:
                    r = rects[-1] if last else rects[0]
                    pt = fitz.Point(r.x1 - 1 if last else r.x0 + 1, (r.y0 + r.y1) / 2)
                    k, _ = self.nearest_word(p, pt)
                    if k is not None:
                        return (p, k)
        return None

    def reanchor(self, ann):
        if self.n == 0 or not ann.text:
            return None
        exp = round(ann.frac * (self.n - 1))
        win = max(4, int(self.n * 0.03))
        pages = sorted(range(max(0, exp - win), min(self.n, exp + win + 1)),
                       key=lambda p: abs(p - exp))
        s0 = self._find(ann.text, pages, False)
        if not s0:
            return None
        e0 = self._find(ann.text, range(s0[0], min(self.n, s0[0] + 40)), True)
        if not e0 or e0 < s0:
            e0 = s0
        spans, _ = self.range_spans(s0, e0)
        return spans or None

    # --- ratón ---
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.doc or not self.offsets:
            return super().mousePressEvent(e)
        self.barHide.emit()
        self._press = e.position().toPoint()
        p, pt = self.locate(self._press)
        k, _ = self.nearest_word(p, pt)
        self._press_word = (p, k) if k is not None else None
        self._dragging = False
        self.clear_selection()
        self.setFocus()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if (e.buttons() & Qt.LeftButton) and self._press is not None:
            if not self._dragging and (pos - self._press).manhattanLength() < 5:
                return
            self._dragging = True
            vb, vh = self.verticalScrollBar(), self.viewport().height()
            if pos.y() < 16:
                vb.setValue(vb.value() - 35)
            elif pos.y() > vh - 16:
                vb.setValue(vb.value() + 35)
            p, pt = self.locate(pos)
            k, _ = self.nearest_word(p, pt)
            if k is not None and self._press_word and (p, k) != self._sel_b:
                self._sel_a, self._sel_b = self._press_word, (p, k)
                self.sel_spans, self.sel_text = self.range_spans(self._sel_a, self._sel_b)
                self.viewport().update()
            return
        if not self.doc or not self.offsets:
            return
        ann = self.ann_at(pos)
        lnk = None if ann is not None else self.link_at(pos)
        if ann is not self._hover_ann or lnk is not self._hover_link:
            self._hover_ann = ann
            self._hover_link = lnk
            if ann is not None and ann.note:
                QToolTip.showText(
                    e.globalPosition().toPoint(),
                    "<qt><div style='white-space:pre-wrap'>" + html.escape(ann.note) + "</div></qt>",
                    self.viewport(),
                )
            elif lnk is not None:
                tip = ""
                kind = lnk.get("kind")
                if kind in (fitz.LINK_GOTO, fitz.LINK_NAMED) and isinstance(lnk.get("page"), int):
                    tip = f"Ir a página {lnk['page'] + 1}"
                elif kind == fitz.LINK_URI and lnk.get("uri"):
                    tip = str(lnk["uri"])
                if tip:
                    QToolTip.showText(e.globalPosition().toPoint(), tip, self.viewport())
                else:
                    QToolTip.hideText()
            else:
                QToolTip.hideText()
        if ann is not None or lnk is not None:
            self.viewport().setCursor(Qt.PointingHandCursor)
        else:
            p, pt = self.locate(pos)
            k, d = self.nearest_word(p, pt)
            self.viewport().setCursor(Qt.IBeamCursor if k is not None and d < 5 else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._press is None:
            return super().mouseReleaseEvent(e)
        pos = e.position().toPoint()
        self._press = None
        if self._dragging:
            self._dragging = False
            if self.has_selection():
                self.selectionFinished.emit(pos)
            return
        ann = self.ann_at(pos)
        if ann is not None:
            self.annotationClicked.emit(ann, pos)
            return
        lnk = self.link_at(pos)
        if lnk is not None:
            self.linkActivated.emit(lnk)

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.LeftButton or not self.doc or not self.offsets:
            return super().mouseDoubleClickEvent(e)
        pos = e.position().toPoint()
        p, pt = self.locate(pos)
        k, d = self.nearest_word(p, pt)
        if k is None or d > 8:
            return
        self._sel_a = self._sel_b = (p, k)
        self.sel_spans, self.sel_text = self.range_spans(self._sel_a, self._sel_b)
        self.viewport().update()
        if self.has_selection():
            self.selectionFinished.emit(pos)

    def _draw_annotations(self, p, i, left, top):
        z = self.zoom
        night = self.theme == "night"
        for a in self.ann_by_page.get(i, []):
            r, g, b = COLORS.get(a.color, COLORS["yellow"])
            rects = a.spans.get(i, [])
            for rc in rects:
                rf = QRectF(left + rc.x0 * z, top + rc.y0 * z, rc.width * z, rc.height * z)
                if a.kind == "highlight":
                    if night:
                        p.fillRect(rf, QColor(r, g, b, 110))
                    else:
                        p.setCompositionMode(QPainter.CompositionMode_Multiply)
                        p.fillRect(rf, QColor(r, g, b))
                        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                else:
                    if night:
                        col = QColor(r, g, b)
                    elif a.color == "yellow":
                        col = QColor(185, 138, 0)
                    else:
                        col = QColor(int(r * 0.72), int(g * 0.68), int(b * 0.68))
                    y = rf.bottom() - 0.5 if a.kind == "underline" else rf.center().y()
                    pen = QPen(col, max(1.8, z * 1.5))
                    pen.setCapStyle(Qt.RoundCap)
                    p.setPen(pen)
                    p.drawLine(QPointF(rf.left(), y), QPointF(rf.right(), y))
            if a.note and rects and i == max(a.spans):
                lr = rects[-1]
                ic = QRectF(left + lr.x1 * z + 3, top + lr.y0 * z - 2, 15, 15)
                p.setPen(QPen(QColor(110, 80, 0), 1))
                p.setBrush(QColor(r, g, b))
                p.drawRoundedRect(ic, 3, 3)
                p.setBrush(Qt.NoBrush)
                for dy in (4, 7.5, 11):
                    p.drawLine(int(ic.left() + 3), int(ic.top() + dy), int(ic.right() - 3), int(ic.top() + dy))

    # --- dibujo ---
    def _pixmap(self, i: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (i, round(self.zoom, 3), self.theme, self.layout_id, dpr)
        pm = self.cache.get(key)
        if pm is not None:
            self.cache.move_to_end(key)
            return pm
        s = self.zoom * dpr
        pix = self.doc.load_page(i).get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride,
                     QImage.Format_RGB888).convertToFormat(QImage.Format_RGB32)
        if self.theme == "night":
            img.invertPixels()
        elif self.theme == "sepia":
            q = QPainter(img)
            q.setCompositionMode(QPainter.CompositionMode_Multiply)
            q.fillRect(img.rect(), QColor(246, 230, 196))
            q.end()
        pm = QPixmap.fromImage(img)
        self.cache[key] = pm
        while len(self.cache) > 36:
            self.cache.popitem(last=False)
        return pm

    def paintEvent(self, _):
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.viewport().rect(), QColor(BACKGROUNDS[self.theme]))
        if not self.doc or not self.row_offsets:
            return
        sy = self.verticalScrollBar().value()
        sx = self.horizontalScrollBar().value()
        vw, vh = self.viewport().width(), self.viewport().height()
        z = self.zoom
        row = max(0, bisect_right(self.row_offsets, sy) - 1)
        rc = len(self.row_offsets)
        while row < rc:
            top = self.row_offsets[row] - sy
            if top > vh:
                break
            ps = self._row_pages(row)
            row_h = max(self.base[i][1] for i in ps) * z
            if top + row_h >= 0:
                for i in ps:
                    w, h = self.base[i]
                    pw, ph = w * z, h * z
                    left = self._page_left(i, vw, sx)
                    pm = self._pixmap(i)
                    p.drawPixmap(QRectF(left, top, pw, ph), pm, QRectF(pm.rect()))
                    self._draw_annotations(p, i, left, top)
                    for k, r in enumerate(self.hits.get(i, [])):
                        cur = self.current_hit == (i, k)
                        p.fillRect(
                            QRectF(left + r.x0 * z, top + r.y0 * z, r.width * z, r.height * z),
                            QColor(255, 140, 0, 140) if cur else QColor(255, 225, 0, 110),
                        )
                    for r in self.sel_spans.get(i, []):
                        p.fillRect(
                            QRectF(left + r.x0 * z, top + r.y0 * z, r.width * z, r.height * z),
                            QColor(70, 130, 255, 95),
                        )
            row += 1
