"""Vista de página PDF con selección, subrayado y barra de anotación."""
from __future__ import annotations

import html
from bisect import bisect_right
from collections import OrderedDict

import pymupdf
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractScrollArea, QApplication, QFrame, QHBoxLayout, QToolButton,
    QToolTip,
)

from annotations import COLORS, COLOR_NAMES, join_words, union_rect
from render_worker import Renderer
from theme import BACKGROUNDS, THEMES, load_icon


class AnnotBar(QFrame):
    colorPicked = Signal(str)
    kindPicked = Signal(str)
    noteClicked = Signal()
    copyClicked = Signal()
    deleteClicked = Signal()
    defineClicked = Signal()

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
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"Color {COLOR_NAMES.get(name, name).lower()}")
            btn.setProperty("swatch", True)
            btn.setStyleSheet(f"background-color: rgb({r},{g},{b});")
            btn.clicked.connect(lambda _=False, n=name: self.colorPicked.emit(n))
            self._swatch_btns.append((btn, name))
            lay.addWidget(btn)

        def _make_action_btn(tip: str, svg: str, fallback: str, cb, checkable: bool = False) -> QToolButton:
            b = QToolButton()
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.setCheckable(checkable)
            b.setIconSize(QSize(16, 16))
            b.setFixedSize(26, 26)
            b.clicked.connect(cb)
            self._icon_btns.append((b, svg, fallback))
            lay.addWidget(b)
            return b

        self._icon_btns: list[tuple[QToolButton, str, str]] = []
        self.hl_btn = _make_action_btn(
            "Marcatextos (resaltar fondo)", "highlight.svg", "M",
            lambda: self.kindPicked.emit("highlight"), checkable=True,
        )
        self.ul_btn = _make_action_btn(
            "Subrayar (línea debajo del texto)", "underline.svg", "S̲",
            lambda: self.kindPicked.emit("underline"), checkable=True,
        )
        self.st_btn = _make_action_btn(
            "Tachar", "strike.svg", "S̶",
            lambda: self.kindPicked.emit("strike"), checkable=True,
        )
        _make_action_btn("Añadir o editar nota", "note_latex.svg", "✎", lambda: self.noteClicked.emit())
        _make_action_btn("Copiar texto", "copy.svg", "⧉", lambda: self.copyClicked.emit())
        self.del_btn = _make_action_btn("Eliminar anotación", "delete.svg", "✕", lambda: self.deleteClicked.emit())
        self._define_btn = QToolButton()
        self._define_btn.setText("Definir")
        self._define_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._define_btn.setIconSize(QSize(14, 14))
        self._define_btn.setCursor(Qt.PointingHandCursor)
        self._define_btn.setToolTip("Buscar selección en el diccionario offline")
        self._define_btn.clicked.connect(self.defineClicked.emit)
        lay.addWidget(self._define_btn)
        self.set_theme("night")
        self.hide()

    def set_theme(self, theme: str):
        for btn, svg, fallback in self._icon_btns:
            ic = load_icon(svg, theme)
            btn.setIcon(ic)
            btn.setText("" if not ic.isNull() else fallback)
        if hasattr(self, "_define_btn"):
            self._define_btn.setIcon(load_icon("dictionary.svg", theme))

    def show_at(self, pos: QPoint, existing: bool, active_kind: str = "highlight"):
        par = self.parentWidget()
        if par is None:
            return
        self.del_btn.setVisible(existing)
        self.hl_btn.setChecked(active_kind == "highlight")
        self.ul_btn.setChecked(active_kind == "underline")
        self.st_btn.setChecked(active_kind == "strike")
        self.adjustSize()
        x = min(max(4, pos.x() - self.width() // 2), max(4, par.width() - self.width() - 4))
        y = pos.y() - self.height() - 14
        if y < 4:
            y = pos.y() + 20
        y = min(max(4, y), max(4, par.height() - self.height() - 4))
        self.move(x, y)
        self.show()
        self.raise_()


class PageView(QAbstractScrollArea):
    """Desplazamiento continuo con renderizado perezoso, caché y vista doble."""

    pageChanged = Signal(int)
    selectionFinished = Signal(object)          # QPoint (coords. del viewport)
    annotationClicked = Signal(object, object)  # Ann, QPoint
    barHide = Signal()
    linkActivated = Signal(dict)
    undoRequested = Signal()
    redoRequested = Signal()
    GAP = 14
    SPREAD_GAP = 16
    REFLOW_W, REFLOW_H = 540, 780  # tamaño de página para EPUB/MOBI/FB2/TXT
    MAX_CACHE_BYTES = 192 * 1024 * 1024
    PREFETCH_AHEAD = 3
    PREFETCH_BEHIND = 1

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
        self._renderer = Renderer()
        self._poll = QTimer(self)
        self._poll.setInterval(8)
        self._poll.timeout.connect(self._collect)
        self._password = ""
        self._failed: set = set()
        self._sync_failed: set = set()
        self._crashes: dict[tuple, int] = {}
        self._direction = 1
        self._last_scroll = 0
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
        self.horizontalScrollBar().valueChanged.connect(self._on_hscroll)

    # --- documento ---
    def _reset_interaction(self):
        self._press = None
        self._press_word = None
        self._dragging = False
        self._hover_ann = None
        self._hover_link = None
        QToolTip.hideText()
        self.viewport().setCursor(Qt.ArrowCursor)

    def set_document(self, doc, password: str = ""):
        self.doc = doc
        self._password = password
        self._renderer.failures = 0
        self.relayout()

    def clear(self):
        self.doc = None
        self.n = 0
        self.base, self.offsets, self.row_offsets = [], [], []
        self.total = 0
        self.maxw = 0.0
        self.current_hit = None
        self._last_page = -1
        self._poll.stop()
        self.cache.clear()
        self._failed.clear()
        self._sync_failed.clear()
        self._crashes.clear()
        self._renderer.close_document()
        self.hits.clear()
        self._words.clear()
        self._links.clear()
        self.ann_by_page = {}
        self.clear_selection(update=False)
        self._reset_interaction()
        self.verticalScrollBar().setRange(0, 0)
        self.horizontalScrollBar().setRange(0, 0)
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
        if d is None:
            self.clear()
            return
        self._quiet = True
        try:
            self.offsets = []
            self.row_offsets = []
            self.total = 0
            self.maxw = 0.0
            if d.is_reflowable:
                d.layout(width=self.REFLOW_W, height=self.REFLOW_H, fontsize=self.fontsize)
                self.n = d.page_count
                self.base = [(float(self.REFLOW_W), float(self.REFLOW_H))] * self.n
            else:
                self.n = d.page_count
                self.base = []
                for i in range(self.n):
                    r = d.load_page(i).rect
                    self.base.append((max(1.0, float(r.width)), max(1.0, float(r.height))))
            self.layout_id += 1
            self.cache.clear()
            self._failed.clear()
            self._sync_failed.clear()
            self._crashes.clear()
            self.hits.clear()
            self.current_hit = None
            self._words.clear()
            self._links.clear()
            self.ann_by_page = {}
            self.clear_selection(update=False)
            self._reset_interaction()
            if self.n == 0:
                self.verticalScrollBar().setRange(0, 0)
                self.horizontalScrollBar().setRange(0, 0)
                self.viewport().update()
            else:
                self._apply_zoom(page=0)
            self._last_page = -1
        finally:
            self._quiet = False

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
        old_zoom = self.zoom
        preserve_rel = False
        rel_y = 0.0
        if page is None:
            page = self.current_page()
            if self.offsets and 0 <= page < len(self.offsets) and old_zoom > 0:
                ps_old = self._row_pages(self._row_for_page(page))
                row_h_old = max(1.0, max(self.base[p][1] for p in ps_old) * old_zoom)
                sy_old = self.verticalScrollBar().value()
                raw_rel = (sy_old - (self.offsets[page] - self.GAP)) / row_h_old
                if 0.0 < raw_rel < 1.0:
                    rel_y = raw_rel
                    preserve_rel = True

        if self.fit_mode in ("width", "page"):
            widths = sorted(w for w, _ in self.base)
            heights = sorted(h for _, h in self.base)
            med_w = max(1.0, widths[len(widths) // 2])
            med_h = max(1.0, heights[len(heights) // 2])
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
        if preserve_rel:
            page = max(0, min(self.n - 1, page))
            ps_new = self._row_pages(self._row_for_page(page))
            row_h_new = max(self.base[p][1] for p in ps_new) * self.zoom
            vb.setValue(int(self.offsets[page] - self.GAP + rel_y * row_h_new))
        else:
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

    def _on_scroll(self, value):
        if value != self._last_scroll:
            self._direction = 1 if value > self._last_scroll else -1
            self._last_scroll = value
        self.viewport().update()
        if self._quiet:
            return
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.pageChanged.emit(p)

    def _on_hscroll(self, _):
        self.barHide.emit()
        self.viewport().update()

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

    def leaveEvent(self, e):
        self._hover_ann = None
        self._hover_link = None
        QToolTip.hideText()
        super().leaveEvent(e)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            dy = e.angleDelta().y()
            if dy:
                self.set_zoom(self.zoom * (1.1 if dy > 0 else 1 / 1.1))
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
        if not self.doc or not (0 <= i < self.n):
            return []
        w = self._words.get(i)
        if w is None:
            raw = self.doc.load_page(i).get_text("words")
            w = [(pymupdf.Rect(t[:4]), t[4], t[5], t[6]) for t in raw]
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
            return 0, pymupdf.Point(0, 0)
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
        return i, pymupdf.Point((pos.x() - left) / self.zoom, (y - self.offsets[i]) / self.zoom)

    def range_spans(self, a, b):
        if not self.doc or not self.n:
            return {}, ""
        if b < a:
            a, b = b, a
        if a[0] < 0 or b[0] >= self.n:
            return {}, ""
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
                lines[key] = union_rect(lines[key], r) if key in lines else pymupdf.Rect(r)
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
            if not a.spans:
                continue
            for p in a.spans:
                self.ann_by_page.setdefault(p, []).append(a)
        self.viewport().update()

    def ann_at(self, pos):
        if not self.doc or not self.offsets:
            return None
        p, pt = self.locate(pos)
        for a in reversed(self.ann_by_page.get(p, [])):
            for r in a.spans.get(p, []):
                if r.x0 - 1 <= pt.x <= r.x1 + 1 and r.y0 - 1 <= pt.y <= r.y1 + 1:
                    return a
        return None

    def links(self, i: int) -> list[dict]:
        if not self.doc or not (0 <= i < self.n):
            return []
        cached = self._links.get(i)
        if cached is not None:
            return cached
        items: list[dict] = []
        try:
            for lk in self.doc.load_page(i).get_links() or []:
                rect_raw = lk.get("from")
                if not rect_raw:
                    continue
                rect = pymupdf.Rect(rect_raw)
                if rect.is_empty:
                    continue
                entry = dict(lk)
                entry["rect"] = rect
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
                    pt = pymupdf.Point(r.x1 - 1 if last else r.x0 + 1, (r.y0 + r.y1) / 2)
                    k, _ = self.nearest_word(p, pt)
                    if k is not None:
                        return (p, k)
        return None

    def reanchor(self, ann):
        text = (ann.text or "").strip()
        if not self.doc or self.n == 0 or not text:
            return None
        exp = round(ann.frac * (self.n - 1))
        win = max(4, int(self.n * 0.03))
        pages = sorted(
            range(max(0, exp - win), min(self.n, exp + win + 1)),
            key=lambda p: abs(p - exp),
        )
        s0 = self._find(text, pages, False)
        if not s0:
            return None
        e0 = self._find(text, range(s0[0], min(self.n, s0[0] + 40)), True)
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
                if kind in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED) and isinstance(lnk.get("page"), int):
                    tip = f"Ir a página {lnk['page'] + 1}"
                elif kind == pymupdf.LINK_URI and lnk.get("uri"):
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
        anns = self.ann_by_page.get(i)
        if not anns:
            return
        p.save()
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            z = self.zoom
            night = self.theme == "night"
            for a in anns:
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
                if a.note and rects:
                    last_page = max((pg for pg, rs in a.spans.items() if rs), default=None)
                    if i == last_page:
                        lr = rects[-1]
                        ic = QRectF(left + lr.x1 * z + 3, top + lr.y0 * z - 2, 15, 15)
                        p.setPen(QPen(QColor(110, 80, 0), 1))
                        p.setBrush(QColor(r, g, b))
                        p.drawRoundedRect(ic, 3, 3)
                        p.setBrush(Qt.NoBrush)
                        for dy in (4.0, 7.5, 11.0):
                            p.drawLine(
                                QPointF(ic.left() + 3.0, ic.top() + dy),
                                QPointF(ic.right() - 3.0, ic.top() + dy),
                            )
        finally:
            p.restore()

    # --- dibujo ---
    def _key(self, i: int) -> tuple:
        return (i, round(self.zoom, 3), self.theme, self.layout_id,
                round(self.devicePixelRatioF(), 2))

    def _source(self) -> tuple | None:
        """Datos para que el proceso de render abra el mismo documento."""
        d = self.doc
        if d is None or not d.name:
            return None
        reflow = (self.REFLOW_W, self.REFLOW_H, self.fontsize) if d.is_reflowable else None
        return (self.layout_id, d.name, self._password, reflow)

    def _store(self, key: tuple, samples, w: int, h: int, stride: int):
        if w <= 0 or h <= 0:
            return
        img = QImage(
            samples, w, h, stride, QImage.Format_RGB888
        ).convertToFormat(QImage.Format_RGB32)
        theme = key[2]
        if theme == "night":
            img.invertPixels()
        elif theme == "sepia":
            q = QPainter(img)
            if q.isActive():
                try:
                    q.setCompositionMode(QPainter.CompositionMode_Multiply)
                    q.fillRect(img.rect(), QColor(246, 230, 196))
                finally:
                    q.end()
        self.cache[key] = QPixmap.fromImage(img)

    def _render_now(self, i: int):
        """Respaldo síncrono si el proceso de render no está disponible."""
        key = self._key(i)
        try:
            s = self.zoom * self.devicePixelRatioF()
            pix = self.doc.load_page(i).get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False)
            if pix.width > 0 and pix.height > 0:
                self._store(key, pix.samples, pix.width, pix.height, pix.stride)
                return
        except Exception:
            pass
        self._sync_failed.add(key)

    def shutdown(self):
        """Detiene el timer de sondeo y el proceso hijo de render."""
        self._poll.stop()
        self._renderer.stop()

    def _placeholder(self, i: int) -> QPixmap | None:
        """Versión de la misma página a otro zoom, mientras llega la nítida."""
        key = self._key(i)
        for k in reversed(self.cache):
            if k[0] == i and k[2:4] == key[2:4]:
                return self.cache[k]
        return None

    def _schedule(self, visible: list[int]):
        """Pide la siguiente página útil: primero lo visible, luego lo adelantado."""
        if not visible:
            return
        first, last = min(visible), max(visible)
        ahead = [last + k for k in range(1, self.PREFETCH_AHEAD + 1)]
        behind = [first - k for k in range(1, self.PREFETCH_BEHIND + 1)]
        if self._direction < 0:
            ahead = [first - k for k in range(1, self.PREFETCH_AHEAD + 1)]
            behind = [last + k for k in range(1, self.PREFETCH_BEHIND + 1)]

        scale = self.zoom * self.devicePixelRatioF()
        wanted, used = [], 0
        for i in visible + ahead + behind:
            if not 0 <= i < self.n:
                continue
            w, h = self.base[i]
            used += int(w * scale) * int(h * scale) * 4
            # No adelantar más de lo que cabe: se expulsaría y se volvería a pedir.
            if used > self.MAX_CACHE_BYTES and i not in visible:
                break
            wanted.append(i)

        keys = {self._key(i) for i in wanted}
        total = sum(pm.width() * pm.height() * 4 for pm in self.cache.values())
        for k in list(self.cache):
            if total <= self.MAX_CACHE_BYTES:
                break
            if k not in keys:
                pm = self.cache.pop(k)
                total -= pm.width() * pm.height() * 4

        source = self._source()
        if source is None:
            return
        for i in wanted:
            key = self._key(i)
            if key in self.cache or key in self._failed:
                continue
            if self._renderer.request(key, source, i, scale):
                self._poll.start()
            break

    def _collect(self):
        reply = self._renderer.poll()
        if reply is None:
            if self._renderer.pending is None:
                self._poll.stop()
            return
        self._poll.stop()
        key, data = reply
        if self.doc is not None and key[3] == self.layout_id:
            if data:
                self._crashes.pop(key, None)
                self._store(key, *data)
            elif data is None:
                self._failed.add(key)
            elif data is False:
                hits = self._crashes.get(key, 0) + 1
                self._crashes[key] = hits
                if hits >= 2:
                    self._failed.add(key)
                    self._sync_failed.add(key)
        self.viewport().update()

    def paintEvent(self, _):
        p = QPainter(self.viewport())
        if not p.isActive():
            return
        try:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            bg = BACKGROUNDS.get(self.theme, BACKGROUNDS["night"])
            p.fillRect(self.viewport().rect(), QColor(bg))
            if not self.doc or not self.row_offsets:
                return
            sy = self.verticalScrollBar().value()
            sx = self.horizontalScrollBar().value()
            vw, vh = self.viewport().width(), self.viewport().height()
            z = self.zoom
            pal = THEMES.get(self.theme, THEMES["night"])
            edge = QColor("#6E5F47") if self.theme == "sepia" else QColor(pal["border"])
            visible: list[int] = []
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
                        page_rect = QRectF(left, top, pw, ph)
                        visible.append(i)
                        key = self._key(i)
                        if key not in self.cache and key not in self._sync_failed and (
                            not self._renderer.available or self._source() is None
                            or key in self._failed
                        ):
                            self._render_now(i)
                        pm = self.cache.get(key)
                        if pm is not None:
                            self.cache.move_to_end(key)
                        else:
                            pm = self._placeholder(i)
                        if pm is not None:
                            p.drawPixmap(page_rect, pm, QRectF(pm.rect()))
                        else:
                            blank = {"night": "#000000", "sepia": "#F6E6C4"}
                            p.fillRect(page_rect, QColor(blank.get(self.theme, "#FFFFFF")))
                        p.setPen(QPen(edge, 1))
                        p.setBrush(Qt.NoBrush)
                        p.drawRect(page_rect)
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
            self._schedule(visible)
        finally:
            p.end()
