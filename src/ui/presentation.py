"""Modo presentación a pantalla completa para PDFs en ArfeX.

Uso independiente para probarlo al instante:
    python ui/presentation.py ruta/a/presentacion.pdf [--page 1]
"""
from __future__ import annotations

import argparse
from collections import OrderedDict
import math
from pathlib import Path
import sys
import time

import pymupdf
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


_DEFAULT_PAL: dict[str, str] = {
    "bg": "#111214",
    "surface": "#181A1D",
    "surface_hover": "#22252A",
    "border": "#2E3238",
    "text": "#F4F1EA",
    "text_muted": "#A8A39B",
    "accent": "#6E1423",
    "accent_hover": "#84192B",
    "accent_pressed": "#570F1B",
    "accent_fg": "#D06073",
    "on_accent": "#F4F1EA",
}
try:
    from theme import THEMES as _ARFEX_THEMES
    _PAL: dict[str, str] = {**_DEFAULT_PAL, **_ARFEX_THEMES.get("night", {})}
except Exception:
    _PAL = dict(_DEFAULT_PAL)


def _fmt_qss(template: str) -> str:
    for key, val in _PAL.items():
        template = template.replace(f"__{key.upper()}__", val)
    return template


COLOR_PALETTE: tuple[tuple[str, str], ...] = (
    ("Rojo", "#FF3B30"),
    ("Amarillo", "#FFD60A"),
    ("Cian", "#38BDF8"),
    ("Verde", "#4ADE80"),
    ("Blanco", "#F4F1EA"),
    ("Burdeos", "#D06073"),
)

WIDTH_PRESETS: tuple[float, ...] = (2.5, 4.5, 7.5, 11.5)
LASER_TTL_SEC = 0.45
HUD_AUTO_HIDE_MS = 2600
HUD_REVEAL_ZONE_PX = 86
WHEEL_COOLDOWN_SEC = 0.18
SLIDE_CACHE_MAX = 12
THUMB_BATCH_SIZE = 6


def _compute_fit_rect(
    container_w: float,
    container_h: float,
    page_w: float,
    page_h: float,
) -> QRectF:
    """Rectángulo centrado que mantiene la proporción de la página."""
    cw = max(1.0, float(container_w))
    ch = max(1.0, float(container_h))
    pw = max(1.0, float(page_w))
    ph = max(1.0, float(page_h))
    scale = min(cw / pw, ch / ph)
    rw = pw * scale
    rh = ph * scale
    return QRectF((cw - rw) * 0.5, (ch - rh) * 0.5, rw, rh)


def _point_to_segment_dist(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    """Distancia euclidiana mínima entre un punto P y el segmento AB."""
    dx = bx - ax
    dy = by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _build_smooth_path(points: list[QPointF]) -> QPainterPath:
    """Construye un trazo suave usando curvas cuadráticas por puntos medios."""
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(points[0])
    if len(points) == 1:
        return path
    if len(points) == 2:
        path.lineTo(points[1])
        return path
    for i in range(1, len(points) - 1):
        mid = QPointF(
            (points[i].x() + points[i + 1].x()) * 0.5,
            (points[i].y() + points[i + 1].y()) * 0.5,
        )
        path.quadTo(points[i], mid)
    path.lineTo(points[-1])
    return path


def _prune_laser_trail(
    trail: list[tuple[float, float, float]],
    now: float,
    ttl: float = LASER_TTL_SEC,
) -> list[tuple[float, float, float]]:
    """Conserva únicamente los puntos del láser más recientes que ttl."""
    cutoff = now - ttl
    return [pt for pt in trail if pt[2] >= cutoff]


def _render_fitz_page(
    doc: pymupdf.Document,
    page_index: int,
    max_w_px: int,
    max_h_px: int,
    max_side_px: int = 8192,
) -> QImage:
    """Renderiza una página de PyMuPDF a QImage independiente en memoria."""
    page = doc.load_page(page_index)
    rect = page.rect
    pw = max(1.0, float(rect.width))
    ph = max(1.0, float(rect.height))
    scale = min(max(1, max_w_px) / pw, max(1, max_h_px) / ph)
    max_scale = min(6.0, max_side_px / max(pw, ph))
    scale = max(0.05, min(scale, max_scale))
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(scale, scale),
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    if pix.width <= 0 or pix.height <= 0:
        return QImage()
    img = QImage(
        pix.samples,
        pix.width,
        pix.height,
        pix.stride,
        QImage.Format_RGB888,
    )
    return img.copy()


def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _make_swatch_icon(hex_color: str, size: int = 14) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor(hex_color))
    p.setPen(QPen(QColor(255, 255, 255, 160), 1.0))
    p.drawEllipse(QRectF(1.5, 1.5, size - 3.0, size - 3.0))
    p.end()
    return QIcon(pm)


def _draw_strokes_on_painter(
    painter: QPainter,
    strokes: list[dict],
    target_rect: QRectF,
) -> None:
    """Dibuja una lista de trazos normalizados sobre target_rect."""
    if not strokes:
        return
    scale = max(0.25, target_rect.width() / 1280.0)
    rx, ry, rw, rh = (
        target_rect.x(),
        target_rect.y(),
        target_rect.width(),
        target_rect.height(),
    )
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setClipRect(target_rect)
    for st in strokes:
        raw_pts = st.get("points") or []
        if not raw_pts:
            continue
        pts = [QPointF(rx + nx * rw, ry + ny * rh) for nx, ny in raw_pts]
        col = QColor(st.get("color", "#FF3B30"))
        col.setAlpha(int(st.get("alpha", 255)))
        width_px = max(1.5, float(st.get("width_ref", 4.5)) * scale)
        if len(pts) == 1:
            painter.setPen(Qt.NoPen)
            painter.setBrush(col)
            r = width_px * 0.5
            painter.drawEllipse(pts[0], r, r)
        else:
            pen = QPen(col, width_px, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(_build_smooth_path(pts))
    painter.restore()


class _SlideGridOverlay(QWidget):
    """Cuadrícula translúcida de miniaturas con carga progresiva."""

    slideChosen = Signal(int)
    closed = Signal()

    def __init__(self, parent: "PresentationWindow"):
        super().__init__(parent)
        self._owner = parent
        self._items_initialized = False
        self._loaded_set: set[int] = set()
        self._pending_indices: list[int] = []
        self._thumb_timer = QTimer(self)
        self._thumb_timer.setSingleShot(True)
        self._thumb_timer.timeout.connect(self._load_next_batch)

        ph_pm = QPixmap(240, 135)
        ph_pm.fill(QColor(_PAL["surface_hover"]))
        self._placeholder_icon = QIcon(ph_pm)

        self.setObjectName("slideGridOverlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            _fmt_qss(
                """
                #slideGridOverlay {
                    background-color: rgba(17, 18, 20, 234);
                }
                QLabel#gridTitle {
                    background: transparent;
                    color: __TEXT__;
                    font-size: 16px;
                    font-weight: bold;
                }
                QListWidget#slideGrid {
                    background: transparent;
                    border: none;
                    color: __TEXT__;
                    font-size: 12px;
                }
                QListWidget#slideGrid > QWidget {
                    background: transparent;
                }
                QListWidget#slideGrid::item {
                    padding: 8px;
                    border-radius: 8px;
                    border: 2px solid transparent;
                }
                QListWidget#slideGrid::item:hover {
                    background-color: rgba(255, 255, 255, 18);
                }
                QListWidget#slideGrid::item:selected {
                    background-color: rgba(110, 20, 35, 120);
                    border-color: __ACCENT_FG__;
                }
                QListWidget#slideGrid QScrollBar:vertical {
                    background: transparent;
                    width: 10px;
                    margin: 2px;
                }
                QListWidget#slideGrid QScrollBar::handle:vertical {
                    background-color: __BORDER__;
                    border-radius: 4px;
                    min-height: 28px;
                }
                QListWidget#slideGrid QScrollBar::handle:vertical:hover {
                    background-color: __ACCENT_FG__;
                }
                QListWidget#slideGrid QScrollBar::add-line:vertical,
                QListWidget#slideGrid QScrollBar::sub-line:vertical,
                QListWidget#slideGrid QScrollBar::add-page:vertical,
                QListWidget#slideGrid QScrollBar::sub-page:vertical {
                    background: transparent;
                    height: 0px;
                }
                QPushButton#gridCloseBtn {
                    background-color: __SURFACE_HOVER__;
                    color: __TEXT__;
                    border: 1px solid __BORDER__;
                    border-radius: 6px;
                    padding: 5px 14px;
                }
                QPushButton#gridCloseBtn:hover {
                    background-color: __ACCENT__;
                    color: __ON_ACCENT__;
                }
                """
            )
        )

        hdr = QHBoxLayout()
        title = QLabel("Ir a diapositiva (clic para saltar · Esc para cerrar)")
        title.setObjectName("gridTitle")
        b_close = QPushButton("Cerrar")
        b_close.setObjectName("gridCloseBtn")
        b_close.setFocusPolicy(Qt.NoFocus)
        b_close.clicked.connect(self.closed.emit)
        hdr.addWidget(title, 1)
        hdr.addWidget(b_close)

        self.list_w = QListWidget()
        self.list_w.setObjectName("slideGrid")
        self.list_w.setViewMode(QListWidget.IconMode)
        self.list_w.setResizeMode(QListWidget.Adjust)
        self.list_w.setMovement(QListWidget.Static)
        self.list_w.setIconSize(QSize(240, 150))
        self.list_w.setGridSize(QSize(268, 198))
        self.list_w.setSpacing(10)
        self.list_w.setUniformItemSizes(True)
        self.list_w.setWordWrap(True)
        self.list_w.viewport().setAutoFillBackground(False)
        self.list_w.itemClicked.connect(self._on_item_clicked)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(14)
        lay.addLayout(hdr)
        lay.addWidget(self.list_w, 1)

    def _init_items(self, doc: pymupdf.Document) -> None:
        self.list_w.clear()
        self._loaded_set.clear()
        for i in range(doc.page_count):
            mark = " •" if self._owner._strokes.get(i) else ""
            it = QListWidgetItem(self._placeholder_icon, f"{i + 1}{mark}")
            it.setData(Qt.UserRole, i)
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.list_w.addItem(it)
        self._items_initialized = True

    def open_overlay(self, current_index: int) -> None:
        doc = self._owner._doc
        if doc is not None and not self._items_initialized:
            self._init_items(doc)
        else:
            self._refresh_badges()
        if 0 <= current_index < self.list_w.count():
            self.list_w.setCurrentRow(current_index)
            self.list_w.scrollToItem(self.list_w.item(current_index))
        self.setGeometry(self._owner.rect())
        self.show()
        self.raise_()
        self.list_w.setFocus(Qt.ActiveWindowFocusReason)
        if doc is not None and len(self._loaded_set) < doc.page_count:
            self._pending_indices = sorted(
                (i for i in range(doc.page_count) if i not in self._loaded_set),
                key=lambda i: abs(i - current_index),
            )
            self._thumb_timer.start(0)

    def _load_next_batch(self) -> None:
        doc = self._owner._doc
        if not self.isVisible() or doc is None or not self._pending_indices:
            return
        batch = self._pending_indices[:THUMB_BATCH_SIZE]
        del self._pending_indices[:THUMB_BATCH_SIZE]
        for i in batch:
            if i in self._loaded_set or i >= self.list_w.count():
                continue
            img = _render_fitz_page(doc, i, 240, 150, max_side_px=480)
            if not img.isNull():
                pm = QPixmap.fromImage(img)
                icon = QIcon(pm)
            else:
                icon = self._placeholder_icon
            it = self.list_w.item(i)
            if it is not None:
                it.setIcon(icon)
            self._loaded_set.add(i)
        if self._pending_indices and self.isVisible():
            self._thumb_timer.start(0)

    def stop_loading(self) -> None:
        self._thumb_timer.stop()

    def _refresh_badges(self) -> None:
        for i in range(self.list_w.count()):
            it = self.list_w.item(i)
            mark = " •" if self._owner._strokes.get(i) else ""
            it.setText(f"{i + 1}{mark}")

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        idx = item.data(Qt.UserRole)
        if idx is not None:
            self.slideChosen.emit(int(idx))

    def hideEvent(self, event) -> None:
        self.stop_loading()
        super().hideEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key_Escape, Qt.Key_G):
            self.closed.emit()
            event.accept()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter):
            row = self.list_w.currentRow()
            if row >= 0:
                self.slideChosen.emit(row)
                event.accept()
                return
        super().keyPressEvent(event)


class _HelpOverlay(QWidget):
    """Tarjeta translúcida con el resumen de atajos."""

    closed = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("helpOverlay")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            _fmt_qss(
                """
                #helpOverlay { background-color: rgba(0, 0, 0, 165); }
                QFrame#helpCard {
                    background-color: __SURFACE__;
                    border: 1px solid __BORDER__;
                    border-radius: 12px;
                }
                QLabel {
                    background: transparent;
                    color: __TEXT__;
                    font-size: 13px;
                }
                QLabel#helpTitle {
                    font-size: 16px;
                    font-weight: bold;
                    color: __TEXT__;
                }
                QLabel#helpHint {
                    color: __TEXT_MUTED__;
                    font-size: 12px;
                }
                """
            )
        )
        card = QFrame()
        card.setObjectName("helpCard")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(24, 20, 24, 18)
        c_lay.setSpacing(10)

        t = QLabel("Atajos del modo presentación")
        t.setObjectName("helpTitle")
        body = QLabel(
            "<table cellspacing='6'>"
            "<tr><td><b>Clic izq. / → / ↓ / Espacio / AvPág</b></td><td>Siguiente diapositiva (navegar / láser)</td></tr>"
            "<tr><td><b>Clic der. / ← / ↑ / Retroceso / RePág</b></td><td>Diapositiva anterior (deshace en lápiz o resaltador)</td></tr>"
            "<tr><td><b>Inicio / Fin</b></td><td>Primera / última diapositiva</td></tr>"
            "<tr><td><b>G</b> (o clic en contador)</td><td>Cuadrícula de miniaturas</td></tr>"
            "<tr><td><b>N</b></td><td>Volver a modo navegar</td></tr>"
            "<tr><td><b>L</b></td><td>Activar / desactivar puntero láser</td></tr>"
            "<tr><td><b>P</b> o <b>D</b></td><td>Lápiz de dibujo libre</td></tr>"
            "<tr><td><b>H</b></td><td>Resaltador semitransparente</td></tr>"
            "<tr><td><b>E</b></td><td>Borrador de trazos</td></tr>"
            "<tr><td><b>1 – 6</b></td><td>Cambiar color rápido (lápiz o láser)</td></tr>"
            "<tr><td><b>+ / -</b></td><td>Subir / bajar grosor de trazo</td></tr>"
            "<tr><td><b>Ctrl+Z / Ctrl+Y</b></td><td>Deshacer / rehacer trazo</td></tr>"
            "<tr><td><b>C</b></td><td>Limpiar trazos de la vista actual</td></tr>"
            "<tr><td><b>B</b> o <b>.</b></td><td>Pantalla negra (admite dibujo)</td></tr>"
            "<tr><td><b>W</b> o <b>,</b></td><td>Pizarra blanca (admite dibujo)</td></tr>"
            "<tr><td><b>T / Shift+T</b></td><td>Pausar / reiniciar temporizador</td></tr>"
            "<tr><td><b>S</b></td><td>Guardar vista actual anotada como PNG</td></tr>"
            "<tr><td><b>Esc</b></td><td>Cerrar ayuda / cuadrícula / pizarra / salir</td></tr>"
            "<tr><td><b>Q</b></td><td>Salir de presentación</td></tr>"
            "</table>"
        )
        body.setTextFormat(Qt.RichText)
        hint = QLabel("Haz clic o pulsa Esc / ? para volver a la presentación.")
        hint.setObjectName("helpHint")
        hint.setAlignment(Qt.AlignCenter)

        c_lay.addWidget(t)
        c_lay.addWidget(body)
        c_lay.addWidget(hint)

        outer = QVBoxLayout(self)
        outer.addStretch(1)
        outer.addWidget(card, 0, Qt.AlignCenter)
        outer.addStretch(1)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.closed.emit()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        self.closed.emit()
        event.accept()


class PresentationWindow(QWidget):
    """Ventana independiente a pantalla completa para presentar archivos PDF."""

    finished = Signal(int)  # emite el índice de la última diapositiva (0-indexed)

    def __init__(
        self,
        path: str,
        start_page: int = 0,
        password: str = "",
        parent: QWidget | None = None,
    ):
        super().__init__(None)
        self.path = str(Path(path).resolve())
        self._source_parent = parent
        self._doc: pymupdf.Document | None = None
        self._page_count = 0
        self.current_page = 0
        self._page_size: tuple[float, float] = (1280.0, 720.0)
        self._emitted_finish = False
        self._hud_stacked: bool | None = None

        doc = pymupdf.open(self.path)  # [arfex-hardening-4c]
        try:
            if doc.needs_pass and not doc.authenticate(password or ""):
                raise RuntimeError("El PDF requiere contraseña para abrirse en modo presentación.")
            if doc.page_count <= 0:
                raise RuntimeError("El documento no tiene páginas para presentar.")
        except Exception:
            doc.close()
            raise
        self._doc = doc
        self._page_count = doc.page_count
        self.current_page = max(0, min(int(start_page), self._page_count - 1))
        self._cache_current_page_size()

        self._tool = "navigate"  # navigate | laser | pen | highlighter | eraser
        self._screen_mode = "normal"  # normal | black | white
        self._draw_color = COLOR_PALETTE[0][1]
        self._laser_color = "#FF2D2D"
        self._width_idx = 1

        self._strokes: dict[object, list[dict]] = {}
        self._undo: dict[object, list[tuple]] = {}
        self._redo: dict[object, list[tuple]] = {}
        self._active_stroke: dict | None = None
        self._active_stroke_key: object | None = None
        self._erasing = False

        self._slide_cache: OrderedDict[tuple[int, int, int, float], QPixmap] = OrderedDict()

        self._laser_pos: tuple[float, float] | None = None
        self._laser_trail: list[tuple[float, float, float]] = []
        self._laser_timer = QTimer(self)
        self._laser_timer.setInterval(16)
        self._laser_timer.timeout.connect(self._tick_laser)

        self._wheel_accum = 0
        self._last_wheel_ts = 0.0

        self._timer_elapsed = 0.0
        self._timer_started_at: float | None = time.monotonic()
        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_timer_label)
        self._clock_timer.start()

        self._hud_hide_timer = QTimer(self)
        self._hud_hide_timer.setSingleShot(True)
        self._hud_hide_timer.setInterval(HUD_AUTO_HIDE_MS)
        self._hud_hide_timer.timeout.connect(self._maybe_hide_hud)

        self._init_window()
        self._build_hud()
        self._grid = _SlideGridOverlay(self)
        self._grid.hide()
        self._grid.slideChosen.connect(self._jump_from_grid)
        self._grid.closed.connect(self._hide_overlays)

        self._help = _HelpOverlay(self)
        self._help.hide()
        self._help.closed.connect(self._hide_overlays)

        self._sync_ui_state()
        self._update_cursor()

    def _cache_current_page_size(self) -> None:
        if self._doc is None:
            return
        pr = self._doc.load_page(self.current_page).rect
        self._page_size = (max(1.0, float(pr.width)), max(1.0, float(pr.height)))

    def _init_window(self) -> None:
        self.setWindowTitle(f"Presentación — {Path(self.path).name}")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setWindowFlags(Qt.Window)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        if self._source_parent is not None and self._source_parent.screen() is not None:
            scr = self._source_parent.screen()
            self.setScreen(scr)
            self.setGeometry(scr.geometry())

    def start(self) -> None:
        """Muestra la presentación a pantalla completa y enfoca el teclado."""
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.ActiveWindowFocusReason)
        self._show_hud_temporarily()
        self._schedule_preload()

    def _build_hud(self) -> None:
        self._hud = QFrame(self)
        self._hud.setObjectName("presenterHud")
        self._hud.setAttribute(Qt.WA_StyledBackground, True)
        self._hud.setMouseTracking(True)

        self._hud_root_lay = QBoxLayout(QBoxLayout.LeftToRight, self._hud)
        self._hud_root_lay.setContentsMargins(8, 5, 8, 5)
        self._hud_root_lay.setSpacing(4)

        self._hud_group_a = QWidget(self._hud)
        self._hud_group_a.setObjectName("hudGroup")
        lay_a = QHBoxLayout(self._hud_group_a)
        lay_a.setContentsMargins(0, 0, 0, 0)
        lay_a.setSpacing(2)

        self._hud_group_b = QWidget(self._hud)
        self._hud_group_b.setObjectName("hudGroup")
        lay_b = QHBoxLayout(self._hud_group_b)
        lay_b.setContentsMargins(0, 0, 0, 0)
        lay_b.setSpacing(2)

        def make_btn(
            parent_w: QWidget,
            text: str,
            tip: str,
            cb=None,
            checkable: bool = False,
        ) -> QToolButton:
            b = QToolButton(parent_w)
            b.setText(text)
            b.setToolTip(tip)
            b.setCheckable(checkable)
            b.setFocusPolicy(Qt.NoFocus)
            if cb is not None:
                b.clicked.connect(cb)
            return b

        def add_sep(target_lay: QHBoxLayout, parent_w: QWidget) -> QLabel:
            sep = QLabel("│", parent_w)
            sep.setObjectName("hudSep")
            target_lay.addWidget(sep)
            return sep

        self._b_prev = make_btn(self._hud_group_a, "‹", "Anterior (←)", self.prev_slide)
        self._b_page = make_btn(self._hud_group_a, "1 / 1", "Ir a diapositiva (G)", self.toggle_grid)
        self._b_next = make_btn(self._hud_group_a, "›", "Siguiente (→)", self.next_slide)
        lay_a.addWidget(self._b_prev)
        lay_a.addWidget(self._b_page)
        lay_a.addWidget(self._b_next)
        add_sep(lay_a, self._hud_group_a)

        self._tool_group = QButtonGroup(self._hud)
        self._tool_group.setExclusive(True)
        self._tool_buttons: dict[str, QToolButton] = {}
        for key, label, tip in (
            ("navigate", "Nav.", "Clic para avanzar/retroceder (N)"),
            ("laser", "Láser", "Puntero láser (L)"),
            ("pen", "Lápiz", "Dibujo libre (P / D)"),
            ("highlighter", "Resalt.", "Resaltador (H)"),
            ("eraser", "Borrar", "Borrador de trazos (E)"),
        ):
            b = make_btn(
                self._hud_group_a,
                label,
                tip,
                lambda _c=False, k=key: self.set_tool(k),
                checkable=True,
            )
            self._tool_group.addButton(b)
            self._tool_buttons[key] = b
            lay_a.addWidget(b)

        self._hud_mid_sep = QLabel("│", self._hud)
        self._hud_mid_sep.setObjectName("hudSep")

        self._color_buttons: dict[str, QToolButton] = {}
        for idx, (cname, hex_col) in enumerate(COLOR_PALETTE, 1):
            b = make_btn(
                self._hud_group_b,
                "",
                f"{cname} ({idx})",
                lambda _c=False, h=hex_col: self.set_color(h),
                checkable=True,
            )
            b.setProperty("swatch", True)
            b.setIcon(_make_swatch_icon(hex_col, 14))
            b.setIconSize(QSize(14, 14))
            b.setFixedSize(22, 22)
            self._color_buttons[hex_col] = b
            lay_b.addWidget(b)

        self._b_w_minus = make_btn(self._hud_group_b, "−", "Grosor menor (-)", lambda: self.step_width(-1))
        self._width_lbl = QLabel("M", self._hud_group_b)
        self._width_lbl.setObjectName("hudInfo")
        self._b_w_plus = make_btn(self._hud_group_b, "+", "Grosor mayor (+)", lambda: self.step_width(1))
        lay_b.addWidget(self._b_w_minus)
        lay_b.addWidget(self._width_lbl)
        lay_b.addWidget(self._b_w_plus)
        add_sep(lay_b, self._hud_group_b)

        self._b_undo = make_btn(self._hud_group_b, "Desh.", "Deshacer (Ctrl+Z)", self.undo)
        self._b_clear = make_btn(self._hud_group_b, "Limp.", "Limpiar trazos (C)", self.clear_strokes)
        self._b_black = make_btn(
            self._hud_group_b,
            "Negro",
            "Pantalla negra (B)",
            lambda: self.toggle_screen_mode("black"),
            checkable=True,
        )
        self._b_white = make_btn(
            self._hud_group_b,
            "Blanco",
            "Pizarra blanca (W)",
            lambda: self.toggle_screen_mode("white"),
            checkable=True,
        )
        self._b_png = make_btn(self._hud_group_b, "PNG", "Guardar vista anotada (S)", self.export_annotated_png)
        lay_b.addWidget(self._b_undo)
        lay_b.addWidget(self._b_clear)
        lay_b.addWidget(self._b_black)
        lay_b.addWidget(self._b_white)
        lay_b.addWidget(self._b_png)
        add_sep(lay_b, self._hud_group_b)

        self._b_timer = make_btn(
            self._hud_group_b,
            "00:00",
            "Clic: pausar/reanudar (T) · Shift+T: reiniciar",
            self.toggle_timer,
        )
        self._b_help = make_btn(self._hud_group_b, "?", "Ayuda de atajos (?)", self.toggle_help)
        self._b_exit = make_btn(self._hud_group_b, "Salir", "Salir de presentación (Esc / Q)", self.close)
        self._b_exit.setObjectName("exitBtn")
        lay_b.addWidget(self._b_timer)
        lay_b.addWidget(self._b_help)
        lay_b.addWidget(self._b_exit)

        self._hud_root_lay.addWidget(self._hud_group_a)
        self._hud_root_lay.addWidget(self._hud_mid_sep)
        self._hud_root_lay.addWidget(self._hud_group_b)

        self._hud.setStyleSheet(
            _fmt_qss(
                """
                QFrame#presenterHud {
                    background-color: rgba(24, 26, 29, 232);
                    border: 1px solid __BORDER__;
                    border-radius: 13px;
                }
                QWidget#hudGroup {
                    background: transparent;
                }
                QToolButton {
                    background-color: transparent;
                    color: __TEXT__;
                    border: 1px solid transparent;
                    border-radius: 6px;
                    padding: 3px 6px;
                    font-size: 12px;
                }
                QToolButton:hover {
                    background-color: __SURFACE_HOVER__;
                }
                QToolButton:checked {
                    background-color: __ACCENT__;
                    border-color: __ACCENT_FG__;
                    color: __ON_ACCENT__;
                }
                QToolButton:disabled {
                    color: __TEXT_MUTED__;
                }
                QToolButton[swatch="true"] {
                    background-color: transparent;
                    border: 1.5px solid transparent;
                    border-radius: 11px;
                    padding: 0px;
                }
                QToolButton[swatch="true"]:hover {
                    background-color: __SURFACE_HOVER__;
                }
                QToolButton[swatch="true"]:checked {
                    background-color: __SURFACE_HOVER__;
                    border: 2px solid __TEXT__;
                }
                QToolButton#exitBtn:hover {
                    background-color: __ACCENT_HOVER__;
                    color: __ON_ACCENT__;
                }
                QLabel#hudSep {
                    background: transparent;
                    color: __BORDER__;
                    padding: 0 2px;
                }
                QLabel#hudInfo {
                    background: transparent;
                    color: __TEXT_MUTED__;
                    font-size: 12px;
                    padding: 0 2px;
                }
                """
            )
        )

        self._position_hud()
        self._hud.installEventFilter(self)

    def _position_hud(self) -> None:
        self._hud_group_a.adjustSize()
        self._hud_group_b.adjustSize()
        single_w = (
            self._hud_group_a.sizeHint().width()
            + self._hud_mid_sep.sizeHint().width()
            + self._hud_group_b.sizeHint().width()
            + 28
        )
        stacked = self.width() > 0 and self.width() < single_w + 16
        if stacked != self._hud_stacked:
            self._hud_stacked = stacked
            self._hud_root_lay.setDirection(
                QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight
            )
            self._hud_mid_sep.setVisible(not stacked)
            align = Qt.AlignHCenter if stacked else Qt.AlignVCenter
            self._hud_root_lay.setAlignment(self._hud_group_a, align)
            self._hud_root_lay.setAlignment(self._hud_group_b, align)
        self._hud_root_lay.activate()
        self._hud.adjustSize()
        x = max(8, (self.width() - self._hud.width()) // 2)
        y = max(8, self.height() - self._hud.height() - 18)
        self._hud.move(x, y)
        self._hud.raise_()

    def _show_hud_temporarily(self) -> None:
        self._update_timer_label()
        if not self._hud.isVisible():
            self._position_hud()
            self._hud.show()
            self._hud.raise_()
        self._hud_hide_timer.start()

    def _maybe_hide_hud(self) -> None:
        if self._grid.isVisible() or self._help.isVisible():
            return
        if self._hud.underMouse():
            self._hud_hide_timer.start()
            return
        self._hud.hide()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._hud and event.type() in (QEvent.Enter, QEvent.MouseMove):
            self._hud_hide_timer.start()
            self.setCursor(Qt.ArrowCursor)
        elif obj is self._hud and event.type() == QEvent.Leave:
            self._hud_hide_timer.start()
            self._update_cursor()
        return super().eventFilter(obj, event)

    def _canvas_key(self) -> object:
        if self._screen_mode == "black":
            return "__black__"
        if self._screen_mode == "white":
            return "__white__"
        return self.current_page

    def _active_rect(self) -> QRectF:
        if self._screen_mode in ("black", "white"):
            return QRectF(0.0, 0.0, float(self.width()), float(self.height()))
        pw, ph = self._page_size
        return _compute_fit_rect(self.width(), self.height(), pw, ph)

    def _to_norm(self, pt: QPointF, rect: QRectF) -> tuple[float, float]:
        nx = (pt.x() - rect.x()) / max(1.0, rect.width())
        ny = (pt.y() - rect.y()) / max(1.0, rect.height())
        return (max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))

    def _get_slide_pixmap(self, page_index: int) -> QPixmap:
        if self._doc is None:
            return QPixmap()
        dpr = float(self.devicePixelRatioF() or 1.0)
        max_w = max(1, int(round(self.width() * dpr)))
        max_h = max(1, int(round(self.height() * dpr)))
        key = (page_index, max_w, max_h, round(dpr, 2))
        cached = self._slide_cache.get(key)
        if cached is not None:
            self._slide_cache.move_to_end(key)
            return cached
        img = _render_fitz_page(self._doc, page_index, max_w, max_h)
        pm = QPixmap.fromImage(img)
        self._slide_cache[key] = pm
        while len(self._slide_cache) > SLIDE_CACHE_MAX:
            self._slide_cache.popitem(last=False)
        return pm

    def _schedule_preload(self) -> None:
        idx = self.current_page

        def _preload() -> None:
            if self._doc is None or not self.isVisible():
                return
            for neighbor in (idx + 1, idx - 1):
                if 0 <= neighbor < self._page_count:
                    self._get_slide_pixmap(neighbor)

        QTimer.singleShot(30, _preload)

    def go_to(self, index: int) -> None:
        if self._doc is None:
            return
        new_idx = max(0, min(int(index), self._page_count - 1))
        if self._active_stroke is not None:
            self._finish_active_stroke()
        self.current_page = new_idx
        self._cache_current_page_size()
        self._screen_mode = "normal"
        self._sync_ui_state()
        self.update()
        self._schedule_preload()

    def next_slide(self) -> None:
        if self.current_page < self._page_count - 1:
            self.go_to(self.current_page + 1)

    def prev_slide(self) -> None:
        if self.current_page > 0:
            self.go_to(self.current_page - 1)

    def set_tool(self, tool: str) -> None:
        if self._active_stroke is not None:
            self._finish_active_stroke()
        self._tool = tool
        if tool != "laser":
            self._laser_pos = None
            self._laser_trail.clear()
            self._laser_timer.stop()
        self._sync_ui_state()
        self._update_cursor()
        self.update()

    def toggle_tool(self, tool: str) -> None:
        self.set_tool("navigate" if self._tool == tool else tool)

    def set_color(self, hex_color: str) -> None:
        if self._tool == "laser":
            self._laser_color = hex_color
        else:
            self._draw_color = hex_color
        self._sync_ui_state()
        self.update()

    def step_width(self, delta: int) -> None:
        self._width_idx = max(0, min(len(WIDTH_PRESETS) - 1, self._width_idx + delta))
        self._sync_ui_state()

    def toggle_screen_mode(self, mode: str) -> None:
        if self._active_stroke is not None:
            self._finish_active_stroke()
        self._screen_mode = "normal" if self._screen_mode == mode else mode
        self._sync_ui_state()
        self.update()

    def toggle_grid(self) -> None:
        if self._grid.isVisible():
            self._hide_overlays()
        else:
            self._help.hide()
            self._hud.hide()
            self.setCursor(Qt.ArrowCursor)
            self._grid.open_overlay(self.current_page)

    def toggle_help(self) -> None:
        if self._help.isVisible():
            self._hide_overlays()
        else:
            self._grid.hide()
            self._hud.hide()
            self.setCursor(Qt.ArrowCursor)
            self._help.setGeometry(self.rect())
            self._help.show()
            self._help.raise_()
            self._help.setFocus(Qt.ActiveWindowFocusReason)

    def _hide_overlays(self) -> None:
        self._grid.hide()
        self._help.hide()
        self.setFocus(Qt.ActiveWindowFocusReason)
        self._update_cursor()
        self._show_hud_temporarily()

    def _jump_from_grid(self, index: int) -> None:
        self._hide_overlays()
        self.go_to(index)

    def toggle_timer(self) -> None:
        now = time.monotonic()
        if self._timer_started_at is not None:
            self._timer_elapsed += now - self._timer_started_at
            self._timer_started_at = None
        else:
            self._timer_started_at = now
        self._update_timer_label()

    def reset_timer(self) -> None:
        self._timer_elapsed = 0.0
        self._timer_started_at = time.monotonic()
        self._update_timer_label()

    def _update_timer_label(self) -> None:
        old_w = self._hud.sizeHint().width() if self._hud.isVisible() else None
        elapsed = self._timer_elapsed
        if self._timer_started_at is not None:
            elapsed += time.monotonic() - self._timer_started_at
        suffix = "" if self._timer_started_at is not None else " ⏸"
        self._b_timer.setText(f"{_format_elapsed(elapsed)}{suffix}")
        if self._hud.isVisible() and old_w is not None and self._hud.sizeHint().width() != old_w:
            self._position_hud()

    def _sync_ui_state(self) -> None:
        self._b_prev.setEnabled(self.current_page > 0)
        self._b_next.setEnabled(self.current_page < self._page_count - 1)
        self._b_page.setText(f"{self.current_page + 1} / {self._page_count}")
        if self._tool in self._tool_buttons:
            self._tool_buttons[self._tool].setChecked(True)
        active_col = self._laser_color if self._tool == "laser" else self._draw_color
        for hex_col, btn in self._color_buttons.items():
            btn.setChecked(hex_col.lower() == active_col.lower())
        w_labels = ("F", "M", "G", "XG")
        self._width_lbl.setText(w_labels[self._width_idx])
        self._b_black.setChecked(self._screen_mode == "black")
        self._b_white.setChecked(self._screen_mode == "white")
        key = self._canvas_key()
        self._b_undo.setEnabled(bool(self._undo.get(key)))
        self._b_clear.setEnabled(bool(self._strokes.get(key)))
        self._position_hud()

    def _update_cursor(self) -> None:
        if self._grid.isVisible() or self._help.isVisible():
            self.setCursor(Qt.ArrowCursor)
        elif self._tool == "laser":
            self.setCursor(Qt.BlankCursor)
        elif self._tool in ("pen", "highlighter", "eraser"):
            self.setCursor(Qt.CrossCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    def _finish_active_stroke(self) -> None:
        if self._active_stroke is None or self._active_stroke_key is None:
            return
        st = self._active_stroke
        key = self._active_stroke_key
        self._active_stroke = None
        self._active_stroke_key = None
        if st.get("points"):
            self._strokes.setdefault(key, []).append(st)
            self._undo.setdefault(key, []).append(("add", st))
            self._redo.setdefault(key, []).clear()
            self._sync_ui_state()

    def _erase_at(self, pt: QPointF) -> None:
        key = self._canvas_key()
        strokes = self._strokes.get(key)
        if not strokes:
            return
        rect = self._active_rect()
        scale = max(0.25, rect.width() / 1280.0)
        rx, ry, rw, rh = rect.x(), rect.y(), rect.width(), rect.height()
        removed = False
        for idx in range(len(strokes) - 1, -1, -1):
            st = strokes[idx]
            pts = st.get("points") or []
            if not pts:
                continue
            half_w = max(2.0, float(st.get("width_ref", 4.5)) * scale * 0.5)
            thresh = max(12.0, half_w + 8.0)
            hit = False
            if len(pts) == 1:
                ax, ay = rx + pts[0][0] * rw, ry + pts[0][1] * rh
                hit = math.hypot(pt.x() - ax, pt.y() - ay) <= thresh
            else:
                for i in range(len(pts) - 1):
                    ax, ay = rx + pts[i][0] * rw, ry + pts[i][1] * rh
                    bx, by = rx + pts[i + 1][0] * rw, ry + pts[i + 1][1] * rh
                    if _point_to_segment_dist(pt.x(), pt.y(), ax, ay, bx, by) <= thresh:
                        hit = True
                        break
            if hit:
                popped = strokes.pop(idx)
                self._undo.setdefault(key, []).append(("remove", idx, popped))
                self._redo.setdefault(key, []).clear()
                removed = True
        if removed:
            self._sync_ui_state()
            self.update()

    def undo(self) -> None:
        if self._active_stroke is not None:
            self._finish_active_stroke()
        key = self._canvas_key()
        stack = self._undo.get(key)
        if not stack:
            return
        action = stack.pop()
        kind = action[0]
        strokes = self._strokes.setdefault(key, [])
        if kind == "add":
            if strokes:
                strokes.pop()
        elif kind == "remove":
            _, idx, st = action
            strokes.insert(min(idx, len(strokes)), st)
        elif kind == "clear":
            self._strokes[key] = list(action[1])
        self._redo.setdefault(key, []).append(action)
        self._sync_ui_state()
        self.update()

    def redo(self) -> None:
        if self._active_stroke is not None:
            self._finish_active_stroke()
        key = self._canvas_key()
        stack = self._redo.get(key)
        if not stack:
            return
        action = stack.pop()
        kind = action[0]
        strokes = self._strokes.setdefault(key, [])
        if kind == "add":
            strokes.append(action[1])
        elif kind == "remove":
            _, idx, _st = action
            if 0 <= idx < len(strokes):
                strokes.pop(idx)
        elif kind == "clear":
            self._strokes[key] = []
        self._undo.setdefault(key, []).append(action)
        self._sync_ui_state()
        self.update()

    def clear_strokes(self) -> None:
        if self._active_stroke is not None:
            self._finish_active_stroke()
        key = self._canvas_key()
        existing = self._strokes.get(key)
        if not existing:
            return
        self._undo.setdefault(key, []).append(("clear", list(existing)))
        self._redo.setdefault(key, []).clear()
        self._strokes[key] = []
        self._sync_ui_state()
        self.update()

    def export_annotated_png(self) -> None:
        if self._doc is None:
            return
        p = Path(self.path)
        if self._screen_mode == "black":
            default_name = f"{p.stem}_pizarra_negra.png"
        elif self._screen_mode == "white":
            default_name = f"{p.stem}_pizarra_blanca.png"
        else:
            default_name = f"{p.stem}_diapo_{self.current_page + 1}.png"
        self._hud_hide_timer.stop()
        self.setCursor(Qt.ArrowCursor)
        try:
            out_path, _ = QFileDialog.getSaveFileName(
                self,
                "Guardar vista anotada",
                str(p.parent / default_name),
                "Imagen PNG (*.png)",
            )
        finally:
            self._update_cursor()
            self.raise_()
            self.activateWindow()
            self.setFocus(Qt.ActiveWindowFocusReason)
            self._show_hud_temporarily()
        if not out_path:
            return
        if not out_path.lower().endswith(".png"):
            out_path += ".png"

        if self._screen_mode in ("black", "white"):
            w, h = max(1280, self.width()), max(720, self.height())
            pm = QPixmap(w, h)
            pm.fill(QColor("#000000" if self._screen_mode == "black" else "#FFFFFF"))
        else:
            img = _render_fitz_page(self._doc, self.current_page, 2560, 2560, max_side_px=3840)
            pm = QPixmap.fromImage(img)
        if pm.isNull():
            QMessageBox.warning(self, "Presentación", "No se pudo generar la imagen.")
            return
        painter = QPainter(pm)
        _draw_strokes_on_painter(
            painter,
            self._strokes.get(self._canvas_key(), []),
            QRectF(0.0, 0.0, float(pm.width()), float(pm.height())),
        )
        painter.end()
        if not pm.save(out_path, "PNG"):
            QMessageBox.warning(self, "Presentación", f"No se pudo guardar en:\n{out_path}")

    def _tick_laser(self) -> None:
        self._laser_trail = _prune_laser_trail(self._laser_trail, time.monotonic())
        if not self._laser_trail:
            self._laser_timer.stop()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if self._screen_mode == "white":
            painter.fillRect(self.rect(), QColor("#FFFFFF"))
        else:
            painter.fillRect(self.rect(), QColor("#000000"))

        rect = self._active_rect()
        if self._screen_mode == "normal" and self._doc is not None:
            pm = self._get_slide_pixmap(self.current_page)
            if not pm.isNull():
                painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
                painter.drawPixmap(rect, pm, QRectF(pm.rect()))

        key = self._canvas_key()
        strokes = self._strokes.get(key, [])
        if strokes:
            _draw_strokes_on_painter(painter, strokes, rect)
        if self._active_stroke is not None and self._active_stroke_key == key:
            _draw_strokes_on_painter(painter, [self._active_stroke], rect)

        if self._tool == "laser":
            now = time.monotonic()
            trail = _prune_laser_trail(self._laser_trail, now)
            base_col = QColor(self._laser_color)
            painter.setRenderHint(QPainter.Antialiasing, True)
            if len(trail) >= 2:
                for i in range(1, len(trail)):
                    x0, y0, _t0 = trail[i - 1]
                    x1, y1, t1 = trail[i]
                    frac = max(0.0, 1.0 - (now - t1) / LASER_TTL_SEC)
                    c = QColor(base_col)
                    c.setAlpha(int(180 * frac * frac))
                    pen = QPen(c, 2.0 + 5.5 * frac, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
                    painter.setPen(pen)
                    painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))
            if self._laser_pos is not None:
                lx, ly = self._laser_pos
                grad = QRadialGradient(QPointF(lx, ly), 20.0)
                c_inner = QColor(base_col)
                c_inner.setAlpha(235)
                c_mid = QColor(base_col)
                c_mid.setAlpha(95)
                c_outer = QColor(base_col)
                c_outer.setAlpha(0)
                grad.setColorAt(0.0, c_inner)
                grad.setColorAt(0.32, c_mid)
                grad.setColorAt(1.0, c_outer)
                painter.setPen(Qt.NoPen)
                painter.setBrush(grad)
                painter.drawEllipse(QPointF(lx, ly), 20.0, 20.0)
                painter.setBrush(QColor(255, 255, 255, 240))
                painter.drawEllipse(QPointF(lx, ly), 3.6, 3.6)

        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._grid.isVisible() or self._help.isVisible():
            return
        pt = event.position()
        btn = event.button()
        if self._tool in ("pen", "highlighter"):
            if btn == Qt.LeftButton:
                rect = self._active_rect()
                nx, ny = self._to_norm(pt, rect)
                is_hl = self._tool == "highlighter"
                base_w = WIDTH_PRESETS[self._width_idx]
                self._active_stroke_key = self._canvas_key()
                self._active_stroke = {
                    "color": self._draw_color,
                    "alpha": 95 if is_hl else 255,
                    "width_ref": base_w * (3.8 if is_hl else 1.0),
                    "points": [(nx, ny)],
                }
                self.update()
                event.accept()
                return
            if btn == Qt.RightButton:
                self.undo()
                event.accept()
                return
        elif self._tool == "eraser":
            if btn == Qt.LeftButton:
                self._erasing = True
                self._erase_at(pt)
                event.accept()
                return
        else:
            if btn == Qt.LeftButton:
                self.next_slide()
                event.accept()
                return
            if btn == Qt.RightButton:
                self.prev_slide()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pt = event.position()
        if pt.y() >= self.height() - HUD_REVEAL_ZONE_PX:
            self._show_hud_temporarily()
        elif self._tool == "navigate" and self._hud.isVisible():
            self._hud_hide_timer.start()

        if self._tool == "laser":
            now = time.monotonic()
            self._laser_pos = (pt.x(), pt.y())
            self._laser_trail.append((pt.x(), pt.y(), now))
            self._laser_trail = _prune_laser_trail(self._laser_trail, now)
            if not self._laser_timer.isActive():
                self._laser_timer.start()
            self.update()
            event.accept()
            return

        if self._active_stroke is not None and self._tool in ("pen", "highlighter"):
            rect = self._active_rect()
            nx, ny = self._to_norm(pt, rect)
            pts = self._active_stroke["points"]
            if not pts or math.hypot(nx - pts[-1][0], ny - pts[-1][1]) >= 0.0012:
                pts.append((nx, ny))
                self.update()
            event.accept()
            return

        if self._erasing and self._tool == "eraser":
            self._erase_at(pt)
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._active_stroke is not None and event.button() == Qt.LeftButton:
            self._finish_active_stroke()
            self.update()
            event.accept()
            return
        if self._erasing and event.button() == Qt.LeftButton:
            self._erasing = False
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._tool == "laser":
            self._laser_pos = None
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if self._grid.isVisible() or self._help.isVisible():
            return
        now = time.monotonic()
        dy = event.angleDelta().y()
        if dy == 0:
            dy = event.pixelDelta().y() * 3
        self._wheel_accum += dy
        if abs(self._wheel_accum) >= 120 and (now - self._last_wheel_ts) >= WHEEL_COOLDOWN_SEC:
            if self._wheel_accum < 0:
                self.next_slide()
            else:
                self.prev_slide()
            self._wheel_accum = 0
            self._last_wheel_ts = now
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        mods = event.modifiers()
        txt = event.text()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)
        repeat = event.isAutoRepeat()

        if self._help.isVisible():
            if not repeat:
                self._hide_overlays()
            event.accept()
            return
        if self._grid.isVisible():
            if not repeat and key in (Qt.Key_Escape, Qt.Key_G):
                self._hide_overlays()
                event.accept()
            return

        if ctrl and key == Qt.Key_Z:
            self.redo() if shift else self.undo()
            event.accept()
            return
        if ctrl and key == Qt.Key_Y:
            self.redo()
            event.accept()
            return

        if key == Qt.Key_Escape:
            if self._screen_mode != "normal":
                self._screen_mode = "normal"
                self._sync_ui_state()
                self.update()
            else:
                self.close()
            event.accept()
            return
        if key == Qt.Key_Q:
            self.close()
            event.accept()
            return

        if key in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Space, Qt.Key_PageDown, Qt.Key_Return, Qt.Key_Enter):
            self.next_slide()
            event.accept()
            return
        if key in (Qt.Key_Left, Qt.Key_Up, Qt.Key_PageUp, Qt.Key_Backspace):
            self.prev_slide()
            event.accept()
            return
        if key == Qt.Key_Home:
            self.go_to(0)
            event.accept()
            return
        if key == Qt.Key_End:
            self.go_to(self._page_count - 1)
            event.accept()
            return

        if not repeat:
            if key == Qt.Key_N:
                self.set_tool("navigate")
                event.accept()
                return
            if key == Qt.Key_L:
                self.toggle_tool("laser")
                event.accept()
                return
            if key in (Qt.Key_P, Qt.Key_D):
                self.toggle_tool("pen")
                event.accept()
                return
            if key == Qt.Key_H:
                self.toggle_tool("highlighter")
                event.accept()
                return
            if key == Qt.Key_E:
                self.toggle_tool("eraser")
                event.accept()
                return
            if key == Qt.Key_C:
                self.clear_strokes()
                event.accept()
                return
            if key in (Qt.Key_B, Qt.Key_Period) or txt == ".":
                self.toggle_screen_mode("black")
                event.accept()
                return
            if key in (Qt.Key_W, Qt.Key_Comma) or txt == ",":
                self.toggle_screen_mode("white")
                event.accept()
                return
            if key == Qt.Key_G:
                self.toggle_grid()
                event.accept()
                return
            if key in (Qt.Key_Question, Qt.Key_F1) or txt == "?":
                self.toggle_help()
                event.accept()
                return
            if key == Qt.Key_T:
                self.reset_timer() if shift else self.toggle_timer()
                event.accept()
                return
            if key == Qt.Key_S:
                self.export_annotated_png()
                event.accept()
                return

        if key in (Qt.Key_Plus, Qt.Key_Equal) or txt == "+":
            self.step_width(1)
            event.accept()
            return
        if key in (Qt.Key_Minus, Qt.Key_Underscore) or txt == "-":
            self.step_width(-1)
            event.accept()
            return

        digit_keys = {
            Qt.Key_1: 0, Qt.Key_2: 1, Qt.Key_3: 2,
            Qt.Key_4: 3, Qt.Key_5: 4, Qt.Key_6: 5,
        }
        if key in digit_keys:
            idx = digit_keys[key]
            if idx < len(COLOR_PALETTE):
                self.set_color(COLOR_PALETTE[idx][1])
            event.accept()
            return

        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._slide_cache.clear()
        self._position_hud()
        if self._grid.isVisible():
            self._grid.setGeometry(self.rect())
        if self._help.isVisible():
            self._help.setGeometry(self.rect())

    def closeEvent(self, event) -> None:
        self._laser_timer.stop()
        self._clock_timer.stop()
        self._hud_hide_timer.stop()
        self._grid.stop_loading()
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
        if not self._emitted_finish:
            self._emitted_finish = True
            self.finished.emit(self.current_page)
        super().closeEvent(event)


def _main() -> int:
    parser = argparse.ArgumentParser(description="Modo presentación PDF de ArfeX")
    parser.add_argument("pdf", help="Ruta al archivo PDF")
    parser.add_argument("--page", type=int, default=1, help="Diapositiva inicial (1-indexed)")
    parser.add_argument("--password", default="", help="Contraseña del PDF si está cifrado")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    try:
        win = PresentationWindow(args.pdf, start_page=max(0, args.page - 1), password=args.password)
    except Exception as ex:
        QMessageBox.critical(None, "Presentación", str(ex))
        return 1
    win.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(_main())
