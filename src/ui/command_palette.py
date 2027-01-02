"""Diálogo flotante para la paleta rápida de acciones (Ctrl+K) de ArfeX."""
from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from command_palette import PaletteAction, filter_palette_actions
from theme import THEMES


def _palette_tokens(theme_name: str | None) -> dict[str, str]:
    if theme_name and theme_name in THEMES:
        return THEMES[theme_name]
    return THEMES.get("night") or next(iter(THEMES.values()))


class _PaletteItemDelegate(QStyledItemDelegate):
    """Dibuja cada acción con categoría, título, subtítulo y pill de atajo."""

    def __init__(self, tokens: dict[str, str], parent: QWidget | None = None):
        super().__init__(parent)
        self._p = tokens

    def set_tokens(self, tokens: dict[str, str]) -> None:
        self._p = tokens

    def sizeHint(self, option, index) -> QSize:
        action = index.data(Qt.ItemDataRole.UserRole)
        has_sub = bool(isinstance(action, PaletteAction) and action.subtitle)
        return QSize(0, 52 if has_sub else 38)

    def paint(self, painter: QPainter, option, index) -> None:
        action = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(action, PaletteAction):
            super().paint(painter, option, index)
            return

        p = self._p
        rect = QRectF(option.rect).adjusted(4, 2, -4, -2)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if selected or hovered:
            bg_path = QPainterPath()
            bg_path.addRoundedRect(rect, 7.0, 7.0)
            fill = QColor(p["surface_hover"])
            if selected:
                painter.fillPath(bg_path, fill)
                bar = QRectF(rect.left() + 1.0, rect.top() + 7.0, 3.0, rect.height() - 14.0)
                bar_path = QPainterPath()
                bar_path.addRoundedRect(bar, 1.5, 1.5)
                painter.fillPath(bar_path, QColor(p["accent_fg"]))
            else:
                fill.setAlpha(155)
                painter.fillPath(bg_path, fill)

        pad_x = 12.0
        left = rect.left() + pad_x
        right = rect.right() - pad_x

        base_font = QFont(option.font)

        # Atajo a la derecha (si existe)
        if action.shortcut:
            f_sc = QFont(base_font)
            f_sc.setPixelSize(max(10, base_font.pixelSize() - 2 if base_font.pixelSize() > 0 else 10))
            f_sc.setWeight(QFont.Weight.Medium)
            fm_sc = QFontMetrics(f_sc)
            sc_text = action.shortcut
            sc_w = fm_sc.horizontalAdvance(sc_text) + 12.0
            sc_h = 20.0
            sc_rect = QRectF(right - sc_w, rect.center().y() - sc_h / 2.0, sc_w, sc_h)
            sc_path = QPainterPath()
            sc_path.addRoundedRect(sc_rect, 4.0, 4.0)
            painter.fillPath(sc_path, QColor(p["bg"] if selected else p["surface"]))
            painter.setPen(QPen(QColor(p["border"]), 0.9))
            painter.drawPath(sc_path)
            painter.setFont(f_sc)
            painter.setPen(QColor(p["text_muted"]))
            painter.drawText(sc_rect, Qt.AlignmentFlag.AlignCenter, sc_text)
            right = sc_rect.left() - 10.0

        # Etiqueta de categoría
        cat_text = (action.category or "").strip()
        f_cat = QFont(base_font)
        f_cat.setPixelSize(max(10, base_font.pixelSize() - 2 if base_font.pixelSize() > 0 else 10))
        f_cat.setWeight(QFont.Weight.DemiBold)
        fm_cat = QFontMetrics(f_cat)
        cat_w = 0.0
        if cat_text:
            cat_w = min(92.0, fm_cat.horizontalAdvance(cat_text) + 12.0)
            cat_h = 19.0
            cat_y = rect.top() + (9.0 if action.subtitle else (rect.height() - cat_h) / 2.0)
            cat_rect = QRectF(left, cat_y, cat_w, cat_h)
            cat_path = QPainterPath()
            cat_path.addRoundedRect(cat_rect, 4.0, 4.0)
            painter.fillPath(cat_path, QColor(p["bg"] if selected else p["surface_hover"]))
            painter.setPen(QPen(QColor(p["border"]), 0.7))
            painter.drawPath(cat_path)
            painter.setFont(f_cat)
            painter.setPen(QColor(p["accent_fg"] if selected else p["text_muted"]))
            painter.drawText(
                cat_rect.adjusted(4, 0, -4, 0),
                Qt.AlignmentFlag.AlignCenter,
                fm_cat.elidedText(cat_text, Qt.TextElideMode.ElideRight, int(cat_w - 8.0)),
            )
            left = cat_rect.right() + 9.0

        avail_w = max(40.0, right - left)

        # Título principal
        f_title = QFont(base_font)
        f_title.setPixelSize(max(12, base_font.pixelSize() if base_font.pixelSize() > 0 else 13))
        f_title.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        fm_title = QFontMetrics(f_title)
        painter.setFont(f_title)
        painter.setPen(QColor(p["text"]))
        elided_title = fm_title.elidedText(action.title, Qt.TextElideMode.ElideRight, int(avail_w))

        if action.subtitle:
            title_rect = QRectF(left, rect.top() + 6.0, avail_w, 22.0)
            painter.drawText(
                title_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_title,
            )

            f_sub = QFont(base_font)
            f_sub.setPixelSize(max(10, base_font.pixelSize() - 2 if base_font.pixelSize() > 0 else 11))
            fm_sub = QFontMetrics(f_sub)
            painter.setFont(f_sub)
            painter.setPen(QColor(p["text_muted"]))
            sub_rect = QRectF(left, rect.top() + 27.0, avail_w, 18.0)
            elided_sub = fm_sub.elidedText(action.subtitle, Qt.TextElideMode.ElideRight, int(avail_w))
            painter.drawText(
                sub_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_sub,
            )
        else:
            title_rect = QRectF(left, rect.top(), avail_w, rect.height())
            painter.drawText(
                title_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                elided_title,
            )

        painter.restore()


class CommandPaletteDialog(QDialog):
    """Paleta rápida de comandos, filtros y documentos recientes."""

    def __init__(
        self,
        parent: QWidget | None,
        actions: Sequence[PaletteAction],
        *,
        theme: str = "night",
        limit: int = 50,
    ):
        super().__init__(parent)
        self._actions = list(actions)
        self._limit = limit
        self._theme_name = theme
        self._tokens = _palette_tokens(theme)
        self.selected_action: PaletteAction | None = None
        self._accepted_once = False

        self.setObjectName("commandPalette")
        self.setWindowTitle("Paleta rápida")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setFixedWidth(620)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 8)
        outer.setSpacing(6)

        self.search_edit = QLineEdit(self)
        self.search_edit.setObjectName("paletteSearch")
        self.search_edit.setPlaceholderText("Buscar acción, módulo, filtro o libro…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.installEventFilter(self)
        outer.addWidget(self.search_edit)

        self.list_view = QListWidget(self)
        self.list_view.setObjectName("paletteList")
        self.list_view.setUniformItemSizes(False)
        self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_view.setMouseTracking(True)
        self.list_view.setMinimumHeight(120)
        self.list_view.setMaximumHeight(370)
        self._delegate = _PaletteItemDelegate(self._tokens, self.list_view)
        self.list_view.setItemDelegate(self._delegate)
        self.list_view.installEventFilter(self)
        outer.addWidget(self.list_view)

        self.empty_lbl = QLabel("Sin coincidencias para tu búsqueda.", self)
        self.empty_lbl.setObjectName("paletteEmpty")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setMinimumHeight(76)
        self.empty_lbl.setVisible(False)
        outer.addWidget(self.empty_lbl)

        footer = QHBoxLayout()
        footer.setContentsMargins(4, 2, 4, 0)
        footer.setSpacing(10)
        hint_lbl = QLabel("↑↓ Navegar  ·  Enter Ejecutar  ·  Esc Cerrar", self)
        hint_lbl.setObjectName("paletteHint")
        self.count_lbl = QLabel("", self)
        self.count_lbl.setObjectName("paletteHint")
        footer.addWidget(hint_lbl)
        footer.addStretch(1)
        footer.addWidget(self.count_lbl)
        outer.addLayout(footer)

        self.search_edit.textChanged.connect(self._refresh_results)
        self.list_view.itemClicked.connect(self._on_item_clicked)

        self._apply_theme_styles()
        self._refresh_results("")
        self._center_on_parent()

    def _apply_theme_styles(self) -> None:
        p = self._tokens
        self.setStyleSheet(
            f"""
            QDialog#commandPalette {{
                background-color: {p['bg']};
                border: 1px solid {p['border']};
                border-radius: 10px;
            }}
            QLineEdit#paletteSearch {{
                background-color: {p['surface']};
                color: {p['text']};
                border: 1px solid {p['border']};
                border-radius: 7px;
                padding: 9px 12px;
                font-size: 14px;
            }}
            QLineEdit#paletteSearch:focus {{
                border-color: {p['accent_fg']};
            }}
            QListWidget#paletteList {{
                background-color: transparent;
                border: none;
                outline: none;
            }}
            QLabel#paletteEmpty {{
                color: {p['text_muted']};
                font-size: 13px;
                background: transparent;
            }}
            QLabel#paletteHint {{
                color: {p['text_muted']};
                font-size: 11px;
                background: transparent;
            }}
            """
        )

    def _center_on_parent(self) -> None:
        self.adjustSize()
        parent = self.parentWidget()
        if parent is not None:
            pg = parent.frameGeometry()
            x = pg.center().x() - self.width() // 2
            y = pg.top() + max(48, int(pg.height() * 0.14))
            self.move(x, y)

    def _refresh_results(self, query: str) -> None:
        matches = filter_palette_actions(self._actions, query, limit=self._limit)
        self.list_view.clear()
        for act in matches:
            item = QListWidgetItem(act.title)
            item.setData(Qt.ItemDataRole.UserRole, act)
            self.list_view.addItem(item)
        has_rows = bool(matches)
        self.list_view.setVisible(has_rows)
        self.empty_lbl.setVisible(not has_rows)
        if has_rows:
            self.list_view.setCurrentRow(0)
            self.list_view.scrollToTop()
            self.count_lbl.setText(f"{len(matches)} resultado(s)")
        else:
            self.empty_lbl.setText(f"Sin resultados para «{query.strip()}»." if query.strip() else "Sin acciones disponibles.")
            self.count_lbl.setText("0 resultados")
        self.adjustSize()

    def _move_selection(self, delta: int) -> None:
        count = self.list_view.count()
        if count <= 0:
            return
        cur = self.list_view.currentRow()
        if cur < 0:
            nxt = 0
        else:
            nxt = max(0, min(count - 1, cur + delta))
        self.list_view.setCurrentRow(nxt)
        item = self.list_view.item(nxt)
        if item is not None:
            self.list_view.scrollToItem(item)

    def _accept_item(self, item: QListWidgetItem | None) -> None:
        if self._accepted_once or item is None:
            return
        action = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(action, PaletteAction):
            return
        self._accepted_once = True
        self.selected_action = action
        self.accept()

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        self._accept_item(item)

    def accept_current(self) -> None:
        self._accept_item(self.list_view.currentItem())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._center_on_parent()
        self.search_edit.setFocus(Qt.FocusReason.PopupFocusReason)
        self.search_edit.selectAll()

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and obj in (self.search_edit, self.list_view):
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.reject()
                return True
            if key == Qt.Key.Key_Down:
                self._move_selection(1)
                return True
            if key == Qt.Key.Key_Up:
                self._move_selection(-1)
                return True
            if key == Qt.Key.Key_PageDown:
                self._move_selection(6)
                return True
            if key == Qt.Key.Key_PageUp:
                self._move_selection(-6)
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.accept_current()
                return True
        return super().eventFilter(obj, event)
