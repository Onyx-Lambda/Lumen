"""Paletas, tokens visuales, carga de iconos y hoja QSS de Lumen."""
from __future__ import annotations

import os
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from paths import ICONS_DIR


UI_FONT_PX = int(os.environ.get("LUMEN_FONT_PX", "13"))

# Paleta centralizada (regla 60-30-10; sin #FFFFFF ni #000000).
# accent_fg se usa en trazos finos y enlaces (borde :focus, pestaña activa, QPalette.Link)
# donde #6E1423 pierde legibilidad sobre fondo oscuro (#181A1D -> 1.48:1).
THEMES = {
    "night": {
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
    },
    "day": {
        "bg": "#F4F1EA",
        "surface": "#EAE5DA",
        "surface_hover": "#E0D9CB",
        "border": "#CEC5B3",
        "text": "#111214",
        "text_muted": "#57534E",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_pressed": "#570F1B",
        "accent_fg": "#6E1423",
        "on_accent": "#F4F1EA",
    },
}

BACKGROUNDS = {"day": THEMES["day"]["bg"], "sepia": "#85755a", "night": THEMES["night"]["bg"]}
THEME_NAMES = {"night": "Noche", "day": "Día", "sepia": "Sepia"}
THEME_ORDER = ["night", "day"]  # "sepia" desactivado temporalmente


def load_icon(name: str, theme: str = "day") -> QIcon:
    """Carga un SVG desde lumen_icons_svg/night/ o day/ (con respaldo en la raíz)."""
    folder = "night" if theme == "night" else "day"
    candidate = ICONS_DIR / folder / name
    if candidate.exists():
        return QIcon(str(candidate))
    fallback = ICONS_DIR / name
    if fallback.exists():
        return QIcon(str(fallback))
    return QIcon()


LUMEN_QSS_TEMPLATE = """
/* Base (60% fondo, 30% texto) */
QMainWindow, QDialog, QWidget {{
    background-color: {bg};
    color: {text};
    font-family: "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_px}px;
}}

/* Barra superior de lectura */
QToolBar {{
    background-color: {surface};
    border: none;
    border-bottom: 1px solid {border};
    spacing: 4px;
    padding: 6px 10px;
}}
QToolBar::separator {{
    background-color: {border};
    width: 1px;
    margin: 5px 6px;
}}
QToolBar QToolButton {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 5px 8px;
}}
QToolBar QToolButton:hover {{
    background-color: {surface_hover};
}}
QToolBar QToolButton:checked {{
    background-color: {accent};
    color: {on_accent};
}}
QToolBar QToolButton:checked:hover {{
    background-color: {accent_hover};
}}
QToolBar QToolButton:pressed {{
    background-color: {accent_pressed};
    color: {on_accent};
}}
QToolBar QToolButton:disabled {{
    color: {text_muted};
}}

/* Menús desplegables y tooltips */
QMenu {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background-color: {surface_hover};
    color: {text};
}}
QMenu::item:disabled {{
    color: {text_muted};
}}
QMenu::separator {{
    height: 1px;
    background: {border};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    padding: 4px 8px;
}}

/* Panel lateral (Dock) */
QDockWidget {{
    color: {text};
    font-weight: 600;
}}
QDockWidget::title {{
    background-color: {surface};
    padding: 7px 10px;
    border-bottom: 1px solid {border};
}}

/* Pestañas del panel */
QTabWidget::pane {{
    border: none;
    border-right: 1px solid {border};
    background-color: {surface};
}}
QTabBar::tab {{
    background-color: transparent;
    color: {text_muted};
    padding: 7px 11px;
    border: none;
    border-bottom: 2px solid transparent;
    font-size: {font_sm}px;
}}
QTabBar::tab:selected {{
    color: {text};
    border-bottom: 2px solid {accent_fg};
    font-weight: 600;
}}
QTabBar::tab:hover:!selected {{
    color: {text};
}}

/* Listas, árbol de contenido y encabezados */
QTreeWidget, QListWidget {{
    background-color: {surface};
    color: {text};
    border: none;
    outline: none;
    padding: 4px;
}}
QTreeWidget::item, QListWidget::item {{
    padding: 5px 7px;
    border-radius: 6px;
}}
QTreeWidget::item:hover, QListWidget::item:hover {{
    background-color: {surface_hover};
}}
QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: {accent};
    color: {on_accent};
}}
QHeaderView::section {{
    background-color: {surface};
    color: {text_muted};
    border: none;
    border-bottom: 1px solid {border};
    padding: 5px 8px;
    font-size: {font_sm}px;
    font-weight: 600;
}}

/* Campos de texto, selectores y spinbox */
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QDateEdit {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: {accent};
    selection-color: {on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus {{
    border: 1px solid {accent_fg};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDateEdit:disabled {{
    color: {text_muted};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {accent};
    selection-color: {on_accent};
    outline: none;
}}

/* Casillas y barras de progreso */
QCheckBox {{
    spacing: 7px;
}}
QCheckBox:disabled {{
    color: {text_muted};
}}
QProgressBar {{
    background-color: {bg};
    border: 1px solid {border};
    border-radius: 5px;
    text-align: center;
    color: {text};
    min-height: 12px;
    font-size: {font_xs}px;
}}
QProgressBar::chunk {{
    background-color: {accent};
    border-radius: 4px;
}}

/* Botones (acento reservado al botón principal :default) */
QPushButton {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 6px 13px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {surface_hover};
}}
QPushButton:pressed {{
    background-color: {border};
}}
QPushButton:disabled {{
    color: {text_muted};
}}
QPushButton:default {{
    background-color: {accent};
    border: 1px solid {accent};
    color: {on_accent};
}}
QPushButton:default:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton:default:pressed {{
    background-color: {accent_pressed};
    border-color: {accent_pressed};
}}

/* Etiquetas auxiliares y marcos centralizados */
#noteQuote {{
    color: {text_muted};
    font-style: italic;
}}
#mutedSmall {{
    color: {text_muted};
    font-size: {font_xs}px;
}}
#mutedInfo {{
    color: {text_muted};
}}
#latexPreview {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 6px;
}}
#coverFrame {{
    border: 1px solid {border};
    border-radius: 6px;
}}

/* Barra flotante de anotaciones */
#annotbar {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
}}
#annotbar QToolButton[swatch="true"] {{
    border: 1px solid {border};
    border-radius: 11px;
}}

/* Barra de estado */
QStatusBar {{
    background-color: {surface};
    color: {text_muted};
    border-top: 1px solid {border};
    font-size: {font_sm}px;
}}

/* Splitters y scrollbars minimalistas */
QSplitter::handle {{
    background-color: {border};
    width: 1px;
    height: 1px;
}}
QAbstractScrollArea::corner {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {border};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {accent_fg};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: {border};
    border-radius: 4px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {accent_fg};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
"""


def build_qss(theme: str) -> str:
    pal = THEMES.get(theme, THEMES["night"])
    font_sm = max(10, UI_FONT_PX - 1)
    font_xs = max(9, UI_FONT_PX - 2)
    return LUMEN_QSS_TEMPLATE.format(
        font_px=UI_FONT_PX,
        font_sm=font_sm,
        font_xs=font_xs,
        **pal,
    )


def apply_palette(app: QApplication, theme: str):
    pal = THEMES.get(theme, THEMES["night"])
    qpal = QPalette()
    qpal.setColor(QPalette.Window, QColor(pal["bg"]))
    qpal.setColor(QPalette.WindowText, QColor(pal["text"]))
    qpal.setColor(QPalette.Base, QColor(pal["surface"]))
    qpal.setColor(QPalette.AlternateBase, QColor(pal["surface_hover"]))
    qpal.setColor(QPalette.ToolTipBase, QColor(pal["surface"]))
    qpal.setColor(QPalette.ToolTipText, QColor(pal["text"]))
    qpal.setColor(QPalette.Text, QColor(pal["text"]))
    qpal.setColor(QPalette.Button, QColor(pal["surface"]))
    qpal.setColor(QPalette.ButtonText, QColor(pal["text"]))
    qpal.setColor(QPalette.Highlight, QColor(pal["accent"]))
    qpal.setColor(QPalette.HighlightedText, QColor(pal["on_accent"]))
    qpal.setColor(QPalette.Link, QColor(pal["accent_fg"]))
    qpal.setColor(QPalette.LinkVisited, QColor(pal["text_muted"]))
    qpal.setColor(QPalette.PlaceholderText, QColor(pal["text_muted"]))

    muted = QColor(pal["text_muted"])
    qpal.setColor(QPalette.Disabled, QPalette.WindowText, muted)
    qpal.setColor(QPalette.Disabled, QPalette.Text, muted)
    qpal.setColor(QPalette.Disabled, QPalette.ButtonText, muted)

    app.setPalette(qpal)
    app.setStyleSheet(build_qss(theme))