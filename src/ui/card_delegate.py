"""Delegate editorial para la vista de tarjetas verticales de ArfeX."""
from __future__ import annotations

try:
    from theme import is_dark_theme as _is_dark_theme
except Exception:
    def _is_dark_theme(theme: str) -> bool:
        return theme in ("night", "catppuccin_mocha", "catppuccin_macchiato", "catppuccin_frappe")

from collections import OrderedDict

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

try:
    from theme import THEMES as _ARFEX_THEMES
except Exception:
    _ARFEX_THEMES = {
        "night": {
            "bg": "#111214",
            "surface": "#181A1D",
            "surface_hover": "#22252A",
            "border": "#2E3238",
            "text": "#F4F1EA",
            "text_muted": "#A8A39B",
            "accent": "#6E1423",
            "accent_fg": "#D06073",
            "highlight_bg": "rgba(110, 20, 35, 56)",
        },
        "day": {
            "bg": "#F4F1EA",
            "surface": "#EAE5DA",
            "surface_hover": "#E0D9CB",
            "border": "#CEC5B3",
            "text": "#111214",
            "text_muted": "#57534E",
            "accent": "#6E1423",
            "accent_fg": "#6E1423",
            "highlight_bg": "rgba(110, 20, 35, 31)",
        },
    }

# Roles compartidos con ui/library.py
ROLE_PATH = Qt.UserRole
ROLE_IS_ADD_CARD = Qt.UserRole + 1
ROLE_META = Qt.UserRole + 2
ROLE_COVER = Qt.UserRole + 3

CARD_CELL_HEIGHT = 342   # 330 px de tarjeta + 6 px de margen arriba/abajo
CARD_MIN_CELL_W = 228    # 4 columnas limpias en ~920 px útiles
CARD_MAX_CELL_W = 296
COVER_BOX_W = 192
COVER_BOX_H = 184
_CARD_INSET = 6.0
_CARD_PAD = 12.0


class BookCardDelegate(QStyledItemDelegate):
    """Pinta tarjetas verticales editoriales, portadas limpias para image_only y celda '+ Agregar'."""

    copyBibRequested = Signal(str)

    def __init__(self, theme: str = "night", parent=None):
        super().__init__(parent)
        self._theme = theme if theme in _ARFEX_THEMES else "night"
        self._cell_size = QSize(244, CARD_CELL_HEIGHT)
        self._bib_hover_row: int | None = None

    def set_theme(self, theme: str):
        self._theme = theme if theme in _ARFEX_THEMES else "night"

    def set_cell_width(self, width: int):
        w = max(CARD_MIN_CELL_W, min(CARD_MAX_CELL_W, int(width)))
        self._cell_size = QSize(w, CARD_CELL_HEIGHT)

    def clear_bib_hover(self, viewport=None):
        if self._bib_hover_row is not None:
            self._bib_hover_row = None
            if viewport is not None:
                viewport.unsetCursor()
                viewport.update()

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        return self._cell_size

    def _palette(self) -> dict:
        return _ARFEX_THEMES.get(self._theme, _ARFEX_THEMES["night"])

    def _ensure_perf_caches(self):
        if not hasattr(self, "_rounded_covers"):
            self._rounded_covers = OrderedDict()
            self._typo_covers = OrderedDict()
            self._elide_cache = OrderedDict()
            self._bg_cache = {}
            self._font_cache = {}
            self._color_cache = {}

    def _get_colors(self, pal: dict) -> dict:
        key = (
            self._theme, pal["bg"], pal["surface"], pal["surface_hover"],
            pal["border"], pal["accent"], pal["accent_fg"], pal["text"], pal["text_muted"],
        )
        c = self._color_cache.get(key)
        if c is None:
            dark = _is_dark_theme(self._theme)
            sel_tint = QColor(pal["accent_fg"])
            sel_tint.setAlpha(38 if QColor(pal["surface"]).lightness() < 128 else 26)
            c = {
                "bg": QColor(pal["bg"]),
                "surface": QColor(pal["surface"]),
                "surface_hover": QColor(pal["surface_hover"]),
                "border": QColor(pal["border"]),
                "accent": QColor(pal["accent"]),
                "accent_fg": QColor(pal["accent_fg"]),
                "text": QColor(pal["text"]),
                "text_muted": QColor(pal["text_muted"]),
                "warn_bg": QColor(217, 68, 68, 200 if dark else 225),
                "warn_fg": QColor("#F4F1EA"),
                "overdue": QColor("#D94444"),
                "due_today": QColor("#E8A838"),
                "severe": QColor("#F07171" if dark else "#B42318"),
                "sel_tint": sel_tint,
                "pen_sel": QPen(QColor(pal["accent_fg"]), 2.0),
                "pen_hov": QPen(QColor(pal["text_muted"]), 1.0),
                "pen_norm": QPen(QColor(pal["border"]), 1.0),
            }
            if len(self._color_cache) > 8:
                self._color_cache.clear()
            self._color_cache[key] = c
        return c

    def _get_fonts(self, base_font: QFont) -> dict:
        fam = base_font.family()
        f = self._font_cache.get(fam)
        if f is None:
            f_title = QFont(base_font)
            f_title.setFamilies(["Space Grotesk", "Plus Jakarta Sans", "Inter", "sans-serif"])
            f_title.setPixelSize(13)
            f_title.setWeight(QFont.DemiBold)

            f_meta = QFont(base_font)
            f_meta.setPixelSize(11)
            f_meta.setWeight(QFont.Normal)

            f_status = QFont(base_font)
            f_status.setPixelSize(11)
            f_status.setWeight(QFont.Medium)

            f_foot = QFont(base_font)
            f_foot.setPixelSize(11)
            f_foot.setWeight(QFont.Normal)

            f_foot_btn = QFont(base_font)
            f_foot_btn.setPixelSize(11)
            f_foot_btn.setWeight(QFont.Medium)

            f_foot_btn_hov = QFont(f_foot_btn)
            f_foot_btn_hov.setUnderline(True)

            f_cover_badge = QFont(base_font)
            f_cover_badge.setFamilies(["JetBrains Mono", "Inter", "monospace"])
            f_cover_badge.setPixelSize(11)
            f_cover_badge.setWeight(QFont.Medium)

            f_cover_title = QFont(base_font)
            f_cover_title.setFamilies(["Literata", "Georgia", "serif"])
            f_cover_title.setPixelSize(15)
            f_cover_title.setWeight(QFont.DemiBold)

            f_warn = QFont(base_font)
            f_warn.setPixelSize(11)
            f_warn.setWeight(QFont.Bold)

            f = {
                "title": f_title,
                "fm_title": QFontMetrics(f_title),
                "meta": f_meta,
                "fm_meta": QFontMetrics(f_meta),
                "status": f_status,
                "fm_status": QFontMetrics(f_status),
                "foot": f_foot,
                "fm_foot": QFontMetrics(f_foot),
                "foot_btn": f_foot_btn,
                "foot_btn_hov": f_foot_btn_hov,
                "fm_foot_btn": QFontMetrics(f_foot_btn),
                "cover_badge": f_cover_badge,
                "cover_title": f_cover_title,
                "warn": f_warn,
            }
            if len(self._font_cache) > 8:
                self._font_cache.clear()
            self._font_cache[fam] = f
        return f

    def _elide_cached(self, kind: str, fam: str, width: int, text: str, fm: QFontMetrics) -> str:
        key = (kind, fam, width, text)
        val = self._elide_cache.get(key)
        if val is not None:
            self._elide_cache.move_to_end(key)
            return val
        val = fm.elidedText(text, Qt.ElideRight, max(10, width))
        self._elide_cache[key] = val
        while len(self._elide_cache) > 2000:
            self._elide_cache.popitem(last=False)
        return val

    def _get_card_bg(self, w: int, h: int, dpr: float, hovered: bool, selected: bool, c: dict) -> QPixmap:
        state = 2 if selected else (1 if hovered else 0)
        key = (w, h, round(dpr, 2), self._theme, state)
        pm = self._bg_cache.get(key)
        if pm is None:
            pw = max(1, int(round(w * dpr)))
            ph = max(1, int(round(h * dpr)))
            pm = QPixmap(pw, ph)
            pm.fill(Qt.transparent)
            pm.setDevicePixelRatio(dpr)
            bp = QPainter(pm)
            bp.setRenderHint(QPainter.Antialiasing, True)
            lw = pw / dpr
            lh = ph / dpr
            inset = 1.5 if selected else 1.0
            card_r = QRectF(inset, inset, max(1.0, lw - inset * 2.0), max(1.0, lh - inset * 2.0))
            bp.setBrush(c["surface_hover"] if (hovered or selected) else c["surface"])
            bp.setPen(Qt.NoPen)
            bp.drawRoundedRect(card_r, 12.0, 12.0)
            if selected:
                bp.setBrush(c["sel_tint"])
                bp.drawRoundedRect(card_r, 12.0, 12.0)
            bp.setBrush(Qt.NoBrush)
            bp.setPen(c["pen_sel"] if selected else (c["pen_hov"] if hovered else c["pen_norm"]))
            bp.drawRoundedRect(card_r, 12.0, 12.0)
            bp.end()
            if len(self._bg_cache) > 24:
                self._bg_cache.clear()
            self._bg_cache[key] = pm
        return pm

    def _get_rounded_cover(
        self,
        cover: QPixmap,
        dw: float,
        dh: float,
        missing: bool,
        dpr: float,
        c: dict,
        radius: float = 6.0,
    ) -> QPixmap:
        pw = max(1, int(round(dw * dpr)))
        ph = max(1, int(round(dh * dpr)))
        key = (cover.cacheKey(), pw, ph, missing, self._theme, round(dpr, 2), round(radius, 1))
        cached = self._rounded_covers.get(key)
        if cached is not None:
            self._rounded_covers.move_to_end(key)
            return cached
        lw = pw / dpr
        lh = ph / dpr
        out = QPixmap(pw, ph)
        out.fill(Qt.transparent)
        out.setDevicePixelRatio(dpr)
        cp = QPainter(out)
        cp.setRenderHint(QPainter.Antialiasing, True)
        cp.setRenderHint(QPainter.SmoothPixmapTransform, True)
        local = QRectF(0.0, 0.0, lw, lh)
        clip_path = QPainterPath()
        clip_path.addRoundedRect(local, radius, radius)
        cp.save()
        cp.setClipPath(clip_path)
        if missing:
            cp.setOpacity(0.45)
        # Recorta 1 px perimetral del borde plano que dibuja library.py al cachear el QPixmap
        src = (
            QRectF(1.0, 1.0, cover.width() - 2.0, cover.height() - 2.0)
            if cover.width() > 4 and cover.height() > 4
            else QRectF(0.0, 0.0, cover.width(), cover.height())
        )
        cp.drawPixmap(local, cover, src)
        cp.restore()
        cp.setPen(c["pen_norm"])
        cp.drawRoundedRect(QRectF(0.5, 0.5, max(1.0, lw - 1.0), max(1.0, lh - 1.0)), radius, radius)
        cp.end()
        self._rounded_covers[key] = out
        while len(self._rounded_covers) > 320:
            self._rounded_covers.popitem(last=False)
        return out

    def _get_typo_cover(
        self,
        label: str,
        title: str,
        dw: float,
        dh: float,
        missing: bool,
        dpr: float,
        c: dict,
        fonts: dict,
        loading: bool = False,
    ) -> QPixmap:
        pw = max(1, int(round(dw * dpr)))
        ph = max(1, int(round(dh * dpr)))
        key = (label, title, pw, ph, missing, loading, self._theme, round(dpr, 2))
        cached = self._typo_covers.get(key)
        if cached is not None:
            self._typo_covers.move_to_end(key)
            return cached

        lw = pw / dpr
        lh = ph / dpr
        out = QPixmap(pw, ph)
        out.fill(Qt.transparent)
        out.setDevicePixelRatio(dpr)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        local = QRectF(0.5, 0.5, max(1.0, lw - 1.0), max(1.0, lh - 1.0))

        clip = QPainterPath()
        clip.addRoundedRect(local, 8.0, 8.0)
        p.save()
        p.setClipPath(clip)
        p.fillRect(local, c["bg"])
        if missing:
            p.setOpacity(0.48)

        if loading:
            p.setFont(fonts["cover_badge"])
            p.setPen(c["text_muted"])
            p.drawText(local, Qt.AlignCenter, label)
        else:
            # Lomo editorial burdeos a la izquierda
            p.fillRect(QRectF(0.0, 0.0, 4.5, lh), c["accent"])

            # Extensión / tipo arriba a la derecha
            p.setFont(fonts["cover_badge"])
            p.setPen(c["accent_fg"])
            p.drawText(QRectF(14.0, 10.0, max(10.0, lw - 26.0), 18.0), Qt.AlignRight | Qt.AlignVCenter, label)

            # Título en serif abajo a la izquierda (recortado para no chocar con el badge)
            p.setFont(fonts["cover_title"])
            p.setPen(c["text_muted"] if missing else c["text"])
            title_box = QRectF(14.0, 34.0, max(10.0, lw - 24.0), max(10.0, lh - 46.0))
            p.save()
            p.setClipRect(title_box)
            p.drawText(title_box, Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap, title)
            p.restore()

        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(c["pen_norm"])
        p.drawRoundedRect(local, 8.0, 8.0)
        p.end()

        self._typo_covers[key] = out
        while len(self._typo_covers) > 320:
            self._typo_covers.popitem(last=False)
        return out

    def _bib_button_rect(self, card_rect: QRectF, base_font: QFont, meta: dict) -> QRectF:
        right_meta = str(meta.get("right_meta") or "")
        if not right_meta or not meta.get("can_copy_bib"):
            return QRectF()
        self._ensure_perf_caches()
        fonts = self._get_fonts(base_font)
        inner_w = max(40.0, card_rect.width() - _CARD_PAD * 2.0)
        rw = min(inner_w * 0.56, fonts["fm_foot_btn"].horizontalAdvance(right_meta) + 4.0)
        foot_y = card_rect.bottom() - _CARD_PAD - 18.0
        return QRectF(card_rect.right() - _CARD_PAD - rw, foot_y, rw, 18.0)

    def editorEvent(self, event, model, option: QStyleOptionViewItem, index) -> bool:
        if index.data(ROLE_IS_ADD_CARD):
            return super().editorEvent(event, model, option, index)

        etype = event.type()
        if etype not in (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick):
            return super().editorEvent(event, model, option, index)

        w = option.widget
        target = w.viewport() if (w is not None and hasattr(w, "viewport")) else w

        meta = index.data(ROLE_META) or {}
        if meta.get("image_only") or not meta.get("can_copy_bib"):
            if self._bib_hover_row == index.row():
                self._bib_hover_row = None
                if target is not None:
                    target.unsetCursor()
                    target.update(option.rect)
            return super().editorEvent(event, model, option, index)

        card_rect = QRectF(option.rect).adjusted(_CARD_INSET, _CARD_INSET, -_CARD_INSET, -_CARD_INSET)
        bib_rect = self._bib_button_rect(card_rect, option.font, meta).adjusted(-4.0, -3.0, 4.0, 3.0)
        inside = bib_rect.contains(event.position())

        if etype == QEvent.MouseMove:
            row = index.row()
            prev = self._bib_hover_row
            if inside and prev != row:
                self._bib_hover_row = row
                if target is not None:
                    target.setCursor(Qt.PointingHandCursor)
                    target.update(option.rect)
            elif not inside and prev == row:
                self._bib_hover_row = None
                if target is not None:
                    target.unsetCursor()
                    target.update(option.rect)
            return False

        if event.button() == Qt.LeftButton and inside:
            if etype == QEvent.MouseButtonRelease:
                path = index.data(ROLE_PATH)
                if path:
                    self.copyBibRequested.emit(path)
            return True

        return super().editorEvent(event, model, option, index)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        self._ensure_perf_caches()
        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)

        pal = self._palette()
        card_rect = QRectF(option.rect).adjusted(_CARD_INSET, _CARD_INSET, -_CARD_INSET, -_CARD_INSET)
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)

        if index.data(ROLE_IS_ADD_CARD):
            painter.setRenderHint(QPainter.Antialiasing, True)
            self._paint_add_card(painter, card_rect, pal, hovered)
        else:
            meta = index.data(ROLE_META) or {}
            cover = index.data(ROLE_COVER)
            bib_hovered = self._bib_hover_row == index.row()
            self._paint_book_card(
                painter, card_rect, option.font, pal, meta, cover, hovered, selected, bib_hovered
            )

        painter.restore()

    def _paint_add_card(self, painter: QPainter, rect: QRectF, pal: dict, hovered: bool):
        path = QPainterPath()
        path.addRoundedRect(rect, 12.0, 12.0)

        bg = QColor(pal["surface_hover"] if hovered else pal["bg"])
        if not hovered:
            bg.setAlpha(140)
        painter.fillPath(path, bg)

        pen = QPen(QColor(pal["accent_fg"] if hovered else pal["border"]), 1.4, Qt.DashLine)
        painter.setPen(pen)
        painter.drawPath(path)

        cx = rect.center().x()
        cy = rect.center().y() - 32.0
        arm = 11.0
        painter.setPen(QPen(QColor(pal["text"] if hovered else pal["text_muted"]), 1.8, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(int(cx - arm), int(cy), int(cx + arm), int(cy))
        painter.drawLine(int(cx), int(cy - arm), int(cx), int(cy + arm))

        f_title = QFont(painter.font())
        f_title.setPixelSize(13)
        f_title.setWeight(QFont.DemiBold)
        painter.setFont(f_title)
        painter.setPen(QColor(pal["text"]))
        title_rect = QRectF(rect.left() + 16, cy + 20, rect.width() - 32, 42)
        painter.drawText(title_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, "+ Agregar archivos o carpeta")

        f_sub = QFont(painter.font())
        f_sub.setPixelSize(11)
        f_sub.setWeight(QFont.Normal)
        painter.setFont(f_sub)
        painter.setPen(QColor(pal["text_muted"]))
        sub_rect = QRectF(rect.left() + 16, cy + 64, rect.width() - 32, 36)
        painter.drawText(
            sub_rect,
            Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
            "PDF · EPUB · MOBI · FB2\nXPS · CBZ · TXT · .tex",
        )

    def _draw_warn_pill(self, painter: QPainter, stage_rect: QRectF, c: dict, fonts: dict):
        wr = QRectF(stage_rect.right() - 26.0, stage_rect.top() + 8.0, 18.0, 18.0)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setBrush(c["warn_bg"])
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(wr, 5.0, 5.0)
        painter.setFont(fonts["warn"])
        painter.setPen(c["warn_fg"])
        painter.drawText(wr, Qt.AlignCenter, "!")
        painter.setBrush(Qt.NoBrush)

    def _paint_book_card(
        self,
        painter: QPainter,
        rect: QRectF,
        base_font: QFont,
        pal: dict,
        meta: dict,
        cover: QPixmap | None,
        hovered: bool,
        selected: bool,
        bib_hovered: bool = False,
    ):
        missing = bool(meta.get("missing"))
        health_severe = bool(meta.get("health_severe"))
        image_only = bool(meta.get("image_only"))
        cover_kind = str(meta.get("cover_kind") or "")
        title_text = str(meta.get("title") or "")
        cover_label = str(meta.get("cover_label") or meta.get("badge") or "DOC")

        c = self._get_colors(pal)
        fonts = self._get_fonts(base_font)
        fam = base_font.family()
        dev = painter.device()
        dpr = float(dev.devicePixelRatioF()) if dev is not None else 1.0
        painter.setRenderHint(QPainter.Antialiasing, False)

        bg_pm = self._get_card_bg(
            max(1, int(round(rect.width()))),
            max(1, int(round(rect.height()))),
            dpr, hovered, selected, c,
        )
        painter.drawPixmap(int(round(rect.left())), int(round(rect.top())), bg_pm)

        # --- Caso 1: PDF solo imagen -> únicamente la portada limpia tal como antes ---
        if image_only:
            slot = rect.adjusted(10.0, 10.0, -10.0, -10.0)
            if isinstance(cover, QPixmap) and not cover.isNull() and cover_kind != "loading":
                cw, ch = cover.width(), cover.height()
                scale = min(slot.width() / max(1, cw), slot.height() / max(1, ch))
                dw, dh = cw * scale, ch * scale
                tx_cov = slot.left() + (slot.width() - dw) / 2.0
                ty_cov = slot.top() + (slot.height() - dh) / 2.0
                rounded_pm = self._get_rounded_cover(cover, dw, dh, missing, dpr, c, radius=6.0)
                painter.drawPixmap(int(round(tx_cov)), int(round(ty_cov)), rounded_pm)
            else:
                ph_pm = self._get_typo_cover(
                    cover_label, title_text, slot.width(), slot.height(),
                    missing, dpr, c, fonts, loading=(cover_kind == "loading"),
                )
                painter.drawPixmap(int(round(slot.left())), int(round(slot.top())), ph_pm)
            if health_severe:
                self._draw_warn_pill(painter, slot, c, fonts)
            return

        # --- Caso 2: Tarjeta vertical editorial (portada arriba + pie limpio) ---
        pad = _CARD_PAD
        tx = rect.left() + pad
        tw = max(40.0, rect.width() - pad * 2.0)
        stage_rect = QRectF(tx, rect.top() + pad, tw, COVER_BOX_H)

        has_real_image = (
            cover_kind == "image"
            and isinstance(cover, QPixmap)
            and not cover.isNull()
        )
        if has_real_image:
            # Escenario oscuro sutil para enmarcar la portada real sin recortarla
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setBrush(c["bg"])
            painter.setPen(c["pen_norm"])
            painter.drawRoundedRect(stage_rect, 8.0, 8.0)
            painter.setBrush(Qt.NoBrush)
            painter.setRenderHint(QPainter.Antialiasing, False)

            inner = stage_rect.adjusted(6.0, 6.0, -6.0, -6.0)
            cw, ch = cover.width(), cover.height()
            scale = min(inner.width() / max(1, cw), inner.height() / max(1, ch))
            dw, dh = cw * scale, ch * scale
            tx_cov = inner.left() + (inner.width() - dw) / 2.0
            ty_cov = inner.top() + (inner.height() - dh) / 2.0
            rounded_pm = self._get_rounded_cover(cover, dw, dh, missing, dpr, c, radius=4.0)
            painter.drawPixmap(int(round(tx_cov)), int(round(ty_cov)), rounded_pm)
        else:
            typo_pm = self._get_typo_cover(
                cover_label, title_text, stage_rect.width(), stage_rect.height(),
                missing, dpr, c, fonts, loading=(cover_kind == "loading"),
            )
            painter.drawPixmap(int(round(stage_rect.left())), int(round(stage_rect.top())), typo_pm)

        if health_severe:
            self._draw_warn_pill(painter, stage_rect, c, fonts)

        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)

        # Título en 1 línea bajo la portada
        title_y = stage_rect.bottom() + 10.0
        title_elided = self._elide_cached("title", fam, int(tw), title_text, fonts["fm_title"])
        painter.setFont(fonts["title"])
        painter.setPen(c["text_muted"] if missing else c["text"])
        painter.drawText(QRectF(tx, title_y, tw, 18.0), Qt.AlignLeft | Qt.AlignVCenter, title_elided)

        # Línea de metadatos tenue (revista/autor · DOI detectado · año, o archivo.tex)
        meta_line = str(meta.get("meta_line") or meta.get("subtitle") or "")
        if meta_line:
            meta_elided = self._elide_cached("meta", fam, int(tw), meta_line, fonts["fm_meta"])
            painter.setFont(fonts["meta"])
            painter.setPen(c["text_muted"])
            painter.drawText(QRectF(tx, title_y + 20.0, tw, 17.0), Qt.AlignLeft | Qt.AlignVCenter, meta_elided)

        # Línea de estado destacada (accent_fg / urgencia de tarea / salud)
        status_text = str(meta.get("status_text") or "")
        status_kind = str(meta.get("status_kind") or "")
        if status_text:
            st_elided = self._elide_cached("status", fam, int(tw), status_text, fonts["fm_status"])
            if status_kind == "overdue":
                st_col = c["overdue"]
            elif status_kind == "due_today":
                st_col = c["due_today"]
            elif status_kind == "health_severe":
                st_col = c["severe"]
            elif status_kind in ("task", "accent"):
                st_col = c["accent_fg"]
            else:
                st_col = c["text_muted"]
            painter.setFont(fonts["status"])
            painter.setPen(st_col)
            painter.drawText(QRectF(tx, title_y + 41.0, tw, 17.0), Qt.AlignLeft | Qt.AlignVCenter, st_elided)

        # Barra fina de progreso
        progress = max(0.0, min(1.0, float(meta.get("progress") or 0.0)))
        bar_y = rect.bottom() - pad - 34.0
        bar_rect = QRectF(tx, bar_y, tw, 4.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(c["border"])
        painter.drawRoundedRect(bar_rect, 2.0, 2.0)
        if progress > 0.0:
            fill_w = max(6.0, tw * progress)
            fill_rect = QRectF(bar_rect.left(), bar_rect.top(), min(tw, fill_w), bar_rect.height())
            painter.setBrush(c["accent_fg"])
            painter.drawRoundedRect(fill_rect, 2.0, 2.0)
        painter.setBrush(Qt.NoBrush)

        # Pie: % leído (izq) + 'Copiar .bib' clicable o metadato secundario (der)
        left_meta = str(meta.get("left_meta") or "")
        right_meta = str(meta.get("right_meta") or "")
        can_copy_bib = bool(meta.get("can_copy_bib"))
        foot_y = rect.bottom() - pad - 18.0
        foot_h = 18.0

        if left_meta and right_meta:
            fm_r = fonts["fm_foot_btn"] if can_copy_bib else fonts["fm_foot"]
            rw = min(tw * 0.56, fm_r.horizontalAdvance(right_meta) + 4.0)
            lw = max(30.0, tw - rw - 8.0)
            l_elided = self._elide_cached("foot", fam, int(lw), left_meta, fonts["fm_foot"])
            painter.setFont(fonts["foot"])
            painter.setPen(c["text_muted"])
            painter.drawText(QRectF(tx, foot_y, lw, foot_h), Qt.AlignLeft | Qt.AlignVCenter, l_elided)

            if can_copy_bib:
                painter.setFont(fonts["foot_btn_hov"] if bib_hovered else fonts["foot_btn"])
                painter.setPen(c["accent_fg"] if bib_hovered else c["text"])
                r_text = self._elide_cached("foot_btn", fam, int(rw), right_meta, fonts["fm_foot_btn"])
            else:
                painter.setFont(fonts["foot"])
                painter.setPen(c["text_muted"])
                r_text = self._elide_cached("foot", fam, int(rw), right_meta, fonts["fm_foot"])
            painter.drawText(QRectF(rect.right() - pad - rw, foot_y, rw, foot_h), Qt.AlignRight | Qt.AlignVCenter, r_text)
        elif left_meta:
            l_elided = self._elide_cached("foot", fam, int(tw), left_meta, fonts["fm_foot"])
            painter.setFont(fonts["foot"])
            painter.setPen(c["text_muted"])
            painter.drawText(QRectF(tx, foot_y, tw, foot_h), Qt.AlignLeft | Qt.AlignVCenter, l_elided)
        elif right_meta:
            if can_copy_bib:
                painter.setFont(fonts["foot_btn_hov"] if bib_hovered else fonts["foot_btn"])
                painter.setPen(c["accent_fg"] if bib_hovered else c["text"])
                r_text = self._elide_cached("foot_btn", fam, int(tw), right_meta, fonts["fm_foot_btn"])
            else:
                painter.setFont(fonts["foot"])
                painter.setPen(c["text_muted"])
                r_text = self._elide_cached("foot", fam, int(tw), right_meta, fonts["fm_foot"])
            painter.drawText(QRectF(tx, foot_y, tw, foot_h), Qt.AlignRight | Qt.AlignVCenter, r_text)
