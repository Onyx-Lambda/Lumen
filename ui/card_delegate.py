"""Delegate editorial para la vista de tarjetas horizontales de Lumen (Opción 1)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

try:
    from theme import THEMES as _LUMEN_THEMES
except Exception:
    _LUMEN_THEMES = {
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

CARD_CELL_HEIGHT = 164   # 152 px de tarjeta + 6 px de margen arriba/abajo
CARD_MIN_CELL_W = 316    # ~304 px de tarjeta; acomoda 3 columnas en pantalla ancha
CARD_MAX_CELL_W = 420
COVER_BOX_W = 82
COVER_BOX_H = 124


class BookCardDelegate(QStyledItemDelegate):
    """Pinta tarjetas horizontales con portada a la izquierda y celda '+ Agregar'."""

    def __init__(self, theme: str = "night", parent=None):
        super().__init__(parent)
        self._theme = theme if theme in _LUMEN_THEMES else "night"
        self._cell_size = QSize(344, CARD_CELL_HEIGHT)

    def set_theme(self, theme: str):
        self._theme = theme if theme in _LUMEN_THEMES else "night"

    def set_cell_width(self, width: int):
        w = max(CARD_MIN_CELL_W, min(CARD_MAX_CELL_W, int(width)))
        self._cell_size = QSize(w, CARD_CELL_HEIGHT)

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        return self._cell_size

    def _palette(self) -> dict:
        return _LUMEN_THEMES.get(self._theme, _LUMEN_THEMES["night"])

    def _ensure_perf_caches(self):
        if not hasattr(self, "_rounded_covers"):
            from collections import OrderedDict
            self._rounded_covers = OrderedDict()
            self._elide_cache = OrderedDict()
            self._bg_cache = {}
            self._font_cache = {}
            self._color_cache = {}

    def _get_colors(self, pal: dict) -> dict:
        key = (self._theme, pal["bg"], pal["surface"], pal["surface_hover"], pal["border"], pal["accent"], pal["accent_fg"], pal["text"], pal["text_muted"])
        c = self._color_cache.get(key)
        if c is None:
            dark = self._theme != "day"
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
                "tex_bg": QColor(110, 20, 35, 70 if dark else 34),
                "img_only": QColor("#F2C46D" if dark else "#92400E"),
                "sel_tint": sel_tint,
                "pen_sel": QPen(QColor(pal["accent_fg"]), 2.0),
                "pen_hov": QPen(QColor(pal["text_muted"]), 1.0),
                "pen_norm": QPen(QColor(pal["border"]), 1.0),
                "pen_tex": QPen(QColor(pal["accent"]), 0.9),
                "pen_badge": QPen(QColor(pal["border"]), 0.9),
            }
            if len(self._color_cache) > 8:
                self._color_cache.clear()
            self._color_cache[key] = c
        return c

    def _get_fonts(self, base_font: QFont) -> dict:
        fam = base_font.family()
        f = self._font_cache.get(fam)
        if f is None:
            f_badge = QFont(base_font)
            f_badge.setPixelSize(10)
            f_badge.setWeight(QFont.DemiBold)
            f_title = QFont(base_font)
            f_title.setFamily("Space Grotesk")
            f_title.setPixelSize(13)
            f_title.setWeight(QFont.DemiBold)
            f_sub = QFont(base_font)
            f_sub.setPixelSize(11)
            f_sub.setWeight(QFont.Normal)
            f_foot = QFont(base_font)
            f_foot.setPixelSize(11)
            f_foot.setWeight(QFont.Normal)
            f = {
                "badge": f_badge,
                "fm_badge": QFontMetrics(f_badge),
                "title": f_title,
                "fm_title": QFontMetrics(f_title),
                "sub": f_sub,
                "foot": f_foot,
                "fm_foot": QFontMetrics(f_foot),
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
        val = fm.elidedText(text, Qt.ElideRight, width)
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
            bp.drawRoundedRect(card_r, 10.0, 10.0)
            if selected:
                bp.setBrush(c["sel_tint"])
                bp.drawRoundedRect(card_r, 10.0, 10.0)
            bp.setBrush(Qt.NoBrush)
            bp.setPen(c["pen_sel"] if selected else (c["pen_hov"] if hovered else c["pen_norm"]))
            bp.drawRoundedRect(card_r, 10.0, 10.0)
            bp.end()
            if len(self._bg_cache) > 24:
                self._bg_cache.clear()
            self._bg_cache[key] = pm
        return pm

    def _get_rounded_cover(self, cover: QPixmap, dw: float, dh: float, missing: bool, dpr: float, c: dict) -> QPixmap:
        pw = max(1, int(round(dw * dpr)))
        ph = max(1, int(round(dh * dpr)))
        key = (cover.cacheKey(), pw, ph, missing, self._theme, round(dpr, 2))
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
        clip_path.addRoundedRect(local, 4.0, 4.0)
        cp.save()
        cp.setClipPath(clip_path)
        if missing:
            cp.setOpacity(0.45)
        cp.drawPixmap(local, cover, QRectF(0.0, 0.0, cover.width(), cover.height()))
        cp.restore()
        cp.setPen(c["pen_norm"])
        cp.drawRoundedRect(QRectF(0.5, 0.5, max(1.0, lw - 1.0), max(1.0, lh - 1.0)), 4.0, 4.0)
        cp.end()
        self._rounded_covers[key] = out
        while len(self._rounded_covers) > 320:
            self._rounded_covers.popitem(last=False)
        return out

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index):
        self._ensure_perf_caches()
        painter.save()
        painter.setRenderHint(QPainter.SmoothPixmapTransform, False)

        pal = self._palette()
        card_rect = QRectF(option.rect).adjusted(6, 6, -6, -6)
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)

        if index.data(ROLE_IS_ADD_CARD):
            painter.setRenderHint(QPainter.Antialiasing, True)
            self._paint_add_card(painter, card_rect, pal, hovered)
        else:
            meta = index.data(ROLE_META) or {}
            cover = index.data(ROLE_COVER)
            self._paint_book_card(painter, card_rect, pal, meta, cover, hovered, selected)

        painter.restore()

    def _paint_add_card(self, painter: QPainter, rect: QRectF, pal: dict, hovered: bool):
        path = QPainterPath()
        path.addRoundedRect(rect, 10.0, 10.0)

        bg = QColor(pal["surface_hover"] if hovered else pal["bg"])
        if not hovered:
            bg.setAlpha(140)
        painter.fillPath(path, bg)

        pen = QPen(QColor(pal["accent_fg"] if hovered else pal["border"]), 1.4, Qt.DashLine)
        painter.setPen(pen)
        painter.drawPath(path)

        cx = rect.center().x()
        cy = rect.center().y() - 18.0
        arm = 9.0
        painter.setPen(QPen(QColor(pal["text"] if hovered else pal["text_muted"]), 1.8, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(int(cx - arm), int(cy), int(cx + arm), int(cy))
        painter.drawLine(int(cx), int(cy - arm), int(cx), int(cy + arm))

        f_title = QFont(painter.font())
        f_title.setPixelSize(13)
        f_title.setWeight(QFont.DemiBold)
        painter.setFont(f_title)
        painter.setPen(QColor(pal["text"]))
        title_rect = QRectF(rect.left() + 14, cy + 16, rect.width() - 28, 22)
        painter.drawText(title_rect, Qt.AlignHCenter | Qt.AlignVCenter, "+ Agregar archivos o carpeta")

        f_sub = QFont(painter.font())
        f_sub.setPixelSize(11)
        f_sub.setWeight(QFont.Normal)
        painter.setFont(f_sub)
        painter.setPen(QColor(pal["text_muted"]))
        sub_rect = QRectF(rect.left() + 14, cy + 39, rect.width() - 28, 18)
        painter.drawText(
            sub_rect,
            Qt.AlignHCenter | Qt.AlignVCenter,
            "PDF · EPUB · MOBI · FB2 · XPS · CBZ · TXT · .tex",
        )

    def _paint_book_card(
        self,
        painter: QPainter,
        rect: QRectF,
        pal: dict,
        meta: dict,
        cover: QPixmap | None,
        hovered: bool,
        selected: bool,
    ):
        missing = bool(meta.get("missing"))
        dark = self._theme != "day"

        c = self._get_colors(pal)
        dev = painter.device()
        dpr = float(dev.devicePixelRatioF()) if dev is not None else 1.0
        painter.setRenderHint(QPainter.Antialiasing, False)

        bg_pm = self._get_card_bg(
            max(1, int(round(rect.width()))),
            max(1, int(round(rect.height()))),
            dpr, hovered, selected, c,
        )
        painter.drawPixmap(int(round(rect.left())), int(round(rect.top())), bg_pm)

        # --- Portada a la izquierda (pre-escalada y pre-redondeada en caché) ---
        pad = 14.0
        slot = QRectF(rect.left() + pad, rect.top() + pad, COVER_BOX_W, rect.height() - pad * 2)
        if isinstance(cover, QPixmap) and not cover.isNull():
            cw, ch = cover.width(), cover.height()
            scale = min(slot.width() / max(1, cw), slot.height() / max(1, ch))
            dw, dh = cw * scale, ch * scale
            tx_cov = slot.left() + (slot.width() - dw) / 2.0
            ty_cov = slot.top() + (slot.height() - dh) / 2.0
            rounded_pm = self._get_rounded_cover(cover, dw, dh, missing, dpr, c)
            painter.drawPixmap(int(round(tx_cov)), int(round(ty_cov)), rounded_pm)
        else:
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setBrush(c["bg"])
            painter.setPen(c["pen_norm"])
            painter.drawRoundedRect(slot, 4.0, 4.0)
            painter.setBrush(Qt.NoBrush)

        # --- Columna derecha de metadatos ---
        painter.setRenderHint(QPainter.Antialiasing, True)
        tx = slot.right() + 14.0
        tw = max(40.0, rect.right() - pad - tx)
        base_font = painter.font()
        fam = base_font.family()
        fonts = self._get_fonts(base_font)

        # Fila 1: badge de tipo (izq) + estado/indicador (der)
        badge_text = str(meta.get("badge") or "DOC")
        is_tex = badge_text == "TEX"
        f_badge = fonts["badge"]
        fm_badge = fonts["fm_badge"]
        bw = fm_badge.horizontalAdvance(badge_text) + 14.0
        badge_rect = QRectF(tx, rect.top() + pad, bw, 20.0)

        if is_tex:
            painter.setBrush(c["tex_bg"])
            painter.setPen(c["pen_tex"])
            b_fg = c["accent_fg"]
        else:
            painter.setBrush(c["bg"])
            painter.setPen(c["pen_badge"])
            b_fg = c["text_muted"]
        painter.drawRoundedRect(badge_rect, 4.0, 4.0)
        painter.setBrush(Qt.NoBrush)
        painter.setFont(f_badge)
        painter.setPen(b_fg)
        painter.drawText(badge_rect, Qt.AlignCenter, badge_text)

        # Insignia discreta solo para defectos estructurales / de fuentes (no avisos menores)
        health_severe = bool(meta.get("health_severe"))
        used_left = bw
        if health_severe:
            warn_rect = QRectF(badge_rect.right() + 5.0, rect.top() + pad, 18.0, 20.0)
            w_path = QPainterPath()
            w_path.addRoundedRect(warn_rect, 4.0, 4.0)
            painter.fillPath(w_path, QColor(217, 68, 68, 48 if dark else 28))
            painter.setPen(QPen(QColor("#D94444"), 0.9))
            painter.drawPath(w_path)
            f_warn = QFont(base_font)
            f_warn.setPixelSize(11)
            f_warn.setWeight(QFont.Bold)
            painter.setFont(f_warn)
            painter.setPen(QColor("#F07171" if dark else "#B42318"))
            painter.drawText(warn_rect, Qt.AlignCenter, "!")
            used_left = bw + 23.0

        # Insignia discreta para PDFs escaneados / solo imagen sin capa de texto
        if bool(meta.get("image_only")):
            img_label = "IMG"
            f_img = QFont(base_font)
            f_img.setPixelSize(9)
            f_img.setWeight(QFont.DemiBold)
            fm_img = QFontMetrics(f_img)
            iw = fm_img.horizontalAdvance(img_label) + 10.0
            img_rect = QRectF(badge_rect.left() + used_left + 5.0, rect.top() + pad, iw, 20.0)
            i_path = QPainterPath()
            i_path.addRoundedRect(img_rect, 4.0, 4.0)
            painter.fillPath(i_path, QColor(232, 168, 56, 42 if dark else 30))
            painter.setPen(QPen(QColor("#E8A838" if dark else "#B45309"), 0.85))
            painter.drawPath(i_path)
            painter.setFont(f_img)
            painter.setPen(QColor("#F2C46D" if dark else "#92400E"))
            painter.drawText(img_rect, Qt.AlignCenter, img_label)
            used_left += 5.0 + iw

        # Indicador derecho superior: Tarea / Vencida / Salud / DOI detectado / Sin texto / archivo.tex
        status_text = str(meta.get("status_text") or "")
        status_kind = str(meta.get("status_kind") or "")  # "overdue" | "due_today" | "task" | "health_severe" | "image_only" | "muted"
        if status_text:
            f_st = QFont(base_font)
            f_st.setPixelSize(11)
            f_st.setWeight(QFont.Medium if status_kind in ("task", "due_today", "overdue", "health_severe") else QFont.Normal)
            fm_st = QFontMetrics(f_st)
            max_st_w = max(20.0, tw - used_left - 10.0)
            has_dot = status_kind in ("task", "due_today", "overdue")
            dot_space = 11.0 if has_dot else 0.0
            elided_st = fm_st.elidedText(status_text, Qt.ElideMiddle if is_tex else Qt.ElideRight, int(max_st_w - dot_space))
            sw = fm_st.horizontalAdvance(elided_st)
            st_rect = QRectF(rect.right() - pad - sw, rect.top() + pad, sw, 20.0)

            if status_kind == "overdue":
                st_col = QColor("#D94444")
            elif status_kind == "due_today":
                st_col = QColor("#E8A838")
            elif status_kind == "health_severe":
                st_col = QColor("#F07171" if dark else "#B42318")
            elif status_kind == "image_only":
                st_col = c["img_only"]
            elif status_kind == "task":
                st_col = c["accent_fg"]
            else:
                st_col = c["text_muted"]

            if has_dot:
                painter.setPen(Qt.NoPen)
                painter.setBrush(st_col)
                painter.drawEllipse(QRectF(st_rect.left() - 10.0, st_rect.center().y() - 3.0, 6.0, 6.0))
                painter.setBrush(Qt.NoBrush)

            painter.setFont(f_st)
            painter.setPen(st_col)
            painter.drawText(st_rect, Qt.AlignRight | Qt.AlignVCenter, elided_st)

        # Fila 2: Título (1 línea firme)
        f_title = fonts["title"]
        fm_title = fonts["fm_title"]
        title = self._elide_cached("title", fam, int(tw), str(meta.get("title") or ""), fm_title)
        painter.setFont(f_title)
        painter.setPen(c["text_muted"] if missing else c["text"])
        title_rect = QRectF(tx, rect.top() + 42.0, tw, 22.0)
        painter.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter, title)

        # Fila 3: Subtítulo (hasta 2 líneas recortadas limpio)
        subtitle = str(meta.get("subtitle") or "")
        if subtitle:
            painter.setFont(fonts["sub"])
            painter.setPen(c["text_muted"])
            sub_rect = QRectF(tx, rect.top() + 65.0, tw, 33.0)
            painter.save()
            painter.setClipRect(sub_rect)
            painter.drawText(sub_rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, subtitle)
            painter.restore()

        # Fila 4: Barra fina de progreso
        progress = max(0.0, min(1.0, float(meta.get("progress") or 0.0)))
        bar_rect = QRectF(tx, rect.bottom() - 45.0, tw, 4.0)
        painter.setPen(Qt.NoPen)
        painter.setBrush(c["border"])
        painter.drawRoundedRect(bar_rect, 2.0, 2.0)
        if progress > 0.0:
            fill_w = max(6.0, tw * progress)
            fill_rect = QRectF(bar_rect.left(), bar_rect.top(), min(tw, fill_w), bar_rect.height())
            painter.setBrush(c["accent"])
            painter.drawRoundedRect(fill_rect, 2.0, 2.0)
        painter.setBrush(Qt.NoBrush)

        # Fila 5: Pie de metadatos (izquierda y derecha)
        fm_foot = fonts["fm_foot"]
        painter.setFont(fonts["foot"])
        painter.setPen(c["text_muted"])

        left_meta = str(meta.get("left_meta") or "")
        right_meta = str(meta.get("right_meta") or "")
        foot_y = rect.bottom() - 33.0
        foot_h = 20.0

        if left_meta and right_meta:
            tw_i = int(tw)
            fkey = ("foot_both", fam, tw_i, left_meta, right_meta)
            fval = self._elide_cache.get(fkey)
            if fval is not None:
                self._elide_cache.move_to_end(fkey)
                rw, lw, l_elided, r_elided = fval
            else:
                rw = min(tw * 0.56, fm_foot.horizontalAdvance(right_meta) + 4.0)
                lw = max(30.0, tw - rw - 8.0)
                l_elided = fm_foot.elidedText(left_meta, Qt.ElideRight, int(lw))
                r_elided = fm_foot.elidedText(right_meta, Qt.ElideRight, int(rw))
                self._elide_cache[fkey] = (rw, lw, l_elided, r_elided)
                while len(self._elide_cache) > 2000:
                    self._elide_cache.popitem(last=False)
            painter.drawText(QRectF(tx, foot_y, lw, foot_h), Qt.AlignLeft | Qt.AlignVCenter, l_elided)
            painter.drawText(QRectF(rect.right() - pad - rw, foot_y, rw, foot_h), Qt.AlignRight | Qt.AlignVCenter, r_elided)
        elif left_meta:
            l_elided = self._elide_cached("foot", fam, int(tw), left_meta, fm_foot)
            painter.drawText(QRectF(tx, foot_y, tw, foot_h), Qt.AlignLeft | Qt.AlignVCenter, l_elided)
        elif right_meta:
            r_elided = self._elide_cached("foot", fam, int(tw), right_meta, fm_foot)
            painter.drawText(QRectF(tx, foot_y, tw, foot_h), Qt.AlignRight | Qt.AlignVCenter, r_elided)
