"""Cargador de íconos SVG e identidad visual para ArfeX (PySide6).

- Íconos UI (assets/icons/*.svg): monocromáticos recoloreados con
  QPainter.CompositionMode_SourceIn según tema Noche (por defecto) o Día.
- Logotipo (arfex_desktop / arfex_task / arfex_launcher, SVG o PNG):
  cuervo geométrico con ojo en rojo borgoña (#6E1423), cargado SIN SourceIn
  para preservar colores.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import sys
from typing import Iterable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

DEFAULT_THEME = "night"

THEMES: dict[str, dict[str, str]] = {
    "night": {
        "icon": "#F4F1EA",
        "icon_muted": "#A8A39B",
        "icon_active": "#6E1423",
        "primary_bg": "#6E1423",
        "primary_fg": "#F4F1EA",
    },
    "day": {
        "icon": "#111214",
        "icon_muted": "#57534E",
        "icon_active": "#6E1423",
        "primary_bg": "#6E1423",
        "primary_fg": "#F4F1EA",
    },
    "sepia": {
        "icon": "#2B2118",
        "icon_muted": "#5A4B3A",
        "icon_active": "#6E1423",
        "primary_bg": "#6E1423",
        "primary_fg": "#F4F1EA",
    },
    "catppuccin_mocha": {
        "icon": "#cdd6f4",
        "icon_muted": "#a6adc8",
        "icon_active": "#cba6f7",
        "primary_bg": "#cba6f7",
        "primary_fg": "#11111b",
    },
    "catppuccin_macchiato": {
        "icon": "#cad3f5",
        "icon_muted": "#a5adcb",
        "icon_active": "#c6a0f6",
        "primary_bg": "#c6a0f6",
        "primary_fg": "#181926",
    },
    "catppuccin_frappe": {
        "icon": "#c6d0f5",
        "icon_muted": "#a5adce",
        "icon_active": "#ca9ee6",
        "primary_bg": "#ca9ee6",
        "primary_fg": "#232634",
    },
    "catppuccin_latte": {
        "icon": "#4c4f69",
        "icon_muted": "#6c6f85",
        "icon_active": "#8839ef",
        "primary_bg": "#8839ef",
        "primary_fg": "#eff1f5",
    },
    "nevermore": {
        "icon": "#ece4d9",
        "icon_muted": "#a89db3",
        "icon_active": "#d46b7e",
        "primary_bg": "#6E1423",
        "primary_fg": "#F4F1EA",
    },
}

_CAT_ICON_ACCENTS: dict[str, dict[str, tuple[str, str]]] = {
    "catppuccin_mocha": {
        "mauve": ("#cba6f7", "#11111b"),
        "maroon": ("#eba0ac", "#11111b"),
        "peach": ("#fab387", "#11111b"),
        "burgundy": ("#6E1423", "#F4F1EA"),
    },
    "catppuccin_macchiato": {
        "mauve": ("#c6a0f6", "#181926"),
        "maroon": ("#ee99a0", "#181926"),
        "peach": ("#f5a97f", "#181926"),
        "burgundy": ("#6E1423", "#F4F1EA"),
    },
    "catppuccin_frappe": {
        "mauve": ("#ca9ee6", "#232634"),
        "maroon": ("#ea999c", "#232634"),
        "peach": ("#ef9f76", "#232634"),
        "burgundy": ("#6E1423", "#F4F1EA"),
    },
    "catppuccin_latte": {
        "mauve": ("#8839ef", "#eff1f5"),
        "maroon": ("#e64553", "#11111b"),
        "peach": ("#fe640b", "#11111b"),
        "burgundy": ("#6E1423", "#eff1f5"),
    },
}


def set_catppuccin_accent(accent: str) -> None:
    """Sincroniza el color activo/primario de iconos Catppuccin con theme.py."""
    for cat_key, opts in _CAT_ICON_ACCENTS.items():
        if cat_key not in THEMES:
            continue
        acc, fg = opts.get(accent, opts["mauve"])
        THEMES[cat_key]["icon_active"] = acc
        THEMES[cat_key]["primary_bg"] = acc
        THEMES[cat_key]["primary_fg"] = fg

# Íconos que usan rojo borgoña (#6E1423) por defecto en estado normal/activo
ACTIVE_ICON_NAMES: frozenset[str] = frozenset({
    "star-filled",
    "bookmark-filled",
    "target",
})

# Variantes de marca (se cargan SIEMPRE sin CompositionMode_SourceIn)
BRAND_FILES = {
    "full": ("arfex_desktop.svg", "arfex_desktop.png"),
    "head": ("arfex_task.svg", "arfex_task.png"),
    "desktop": ("arfex_desktop.svg", "arfex_desktop.png"),
    "task": ("arfex_task.svg", "arfex_task.png"),
    "launcher": ("arfex_launcher.svg",),
}


def _project_root() -> Path:
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    here = Path(__file__).resolve().parent
    if (here / "assets").is_dir():
        return here
    if (here.parent / "assets").is_dir():
        return here.parent
    return here


def _icons_dir() -> Path:
    return _project_root() / "assets" / "icons"


def _find_brand_svg(variant: str = "full") -> Path | None:
    root = _project_root() / "assets"
    candidates = BRAND_FILES.get(variant, BRAND_FILES["full"])
    for folder in (root, root / "brand", root / "icons"):
        for filename in candidates:
            path = folder / filename
            if path.is_file():
                return path
    return None


def _current_dpr(dpr: float | None) -> float:
    if dpr is not None and dpr > 0:
        return round(float(dpr), 2)
    app = QGuiApplication.instance()
    if app is not None:
        return round(float(app.devicePixelRatio() or 1.0), 2)
    return 1.0


def _palette(theme: str) -> dict[str, str]:
    if theme not in THEMES:
        return THEMES[DEFAULT_THEME]
    return THEMES[theme]


def resolve_icon_color(
    name: str,
    theme: str = DEFAULT_THEME,
    state: str = "normal",
    *,
    on_primary: bool = False,
) -> str:
    """Devuelve el color exacto de paleta según tema, estado e ícono."""
    pal = _palette(theme)
    clean_name = name.removesuffix(".svg")

    if state in ("muted", "disabled", "secondary"):
        return pal["icon_muted"]
    if on_primary:
        # Sobre botón principal #6E1423 se usa #F4F1EA para mantener contraste
        return pal["primary_fg"]
    if state == "active" or clean_name in ACTIVE_ICON_NAMES:
        return pal["icon_active"]
    return pal["icon"]


@lru_cache(maxsize=512)
def _render_tinted_pixmap(name: str, color: str, size: int, dpr: float) -> QPixmap:
    svg_path = _icons_dir() / f"{name}.svg"
    if not svg_path.is_file():
        return QPixmap()

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        return QPixmap()

    px_size = max(1, round(size * dpr))
    pixmap = QPixmap(QSize(px_size, px_size))
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    painter.fillRect(pixmap.rect(), QColor(color))
    painter.end()

    pixmap.setDevicePixelRatio(dpr)
    return pixmap


@lru_cache(maxsize=64)
def _render_brand_pixmap(asset_path_str: str, size: int, dpr: float) -> QPixmap:
    px_size = max(1, round(size * dpr))
    pixmap = QPixmap(QSize(px_size, px_size))
    pixmap.fill(Qt.GlobalColor.transparent)

    if Path(asset_path_str).suffix.lower() == ".svg":
        renderer = QSvgRenderer(asset_path_str)
        if not renderer.isValid():
            return QPixmap()
        renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter)  # Sin SourceIn: preserva #6E1423 del destello
        painter.end()
    else:
        raw = QPixmap(asset_path_str)
        if raw.isNull():
            return QPixmap()
        scaled = raw.scaled(
            px_size,
            px_size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (px_size - scaled.width()) // 2
        y = (px_size - scaled.height()) // 2

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(x, y, scaled)  # Sin SourceIn: preserva colores originales
        painter.end()

    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def load_icon(
    name: str,
    color: str,
    size: int = 20,
    dpr: float | None = None,
) -> QIcon:
    """Compatible con el helper base: recolorea con SourceIn al color dado."""
    clean_name = name.removesuffix(".svg")
    pm = _render_tinted_pixmap(clean_name, color, size, _current_dpr(dpr))
    return QIcon(pm) if not pm.isNull() else QIcon()


def get_icon(
    name: str,
    theme: str = DEFAULT_THEME,
    state: str = "normal",
    size: int = 20,
    *,
    on_primary: bool = False,
    dpr: float | None = None,
) -> QIcon:
    """Carga un ícono monocromático aplicando los colores de Noche o Día."""
    clean_name = name.removesuffix(".svg")
    color = resolve_icon_color(clean_name, theme, state, on_primary=on_primary)
    return load_icon(clean_name, color, size=size, dpr=dpr)


def get_stateful_icon(
    name: str,
    theme: str = DEFAULT_THEME,
    size: int = 20,
    *,
    checked_name: str | None = None,
    on_primary: bool = False,
    dpr: float | None = None,
) -> QIcon:
    """Construye un QIcon con modos Normal/Disabled y estados Off/On (:checked).

    Ejemplo:
        btn_star.setIcon(get_stateful_icon("star", theme, checked_name="star-filled"))
    """
    pal = _palette(theme)
    scale = _current_dpr(dpr)
    off_name = name.removesuffix(".svg")
    on_name = (checked_name or off_name).removesuffix(".svg")

    normal_color = pal["primary_fg"] if on_primary else (
        pal["icon_active"] if off_name in ACTIVE_ICON_NAMES else pal["icon"]
    )
    muted_color = pal["icon_muted"]
    active_color = pal["primary_fg"] if on_primary else pal["icon_active"]

    pm_off = _render_tinted_pixmap(off_name, normal_color, size, scale)
    pm_off_dis = _render_tinted_pixmap(off_name, muted_color, size, scale)
    pm_on = _render_tinted_pixmap(on_name, active_color, size, scale)
    pm_on_dis = _render_tinted_pixmap(on_name, muted_color, size, scale)

    icon = QIcon()
    if not pm_off.isNull():
        icon.addPixmap(pm_off, QIcon.Mode.Normal, QIcon.State.Off)
        icon.addPixmap(pm_off, QIcon.Mode.Active, QIcon.State.Off)
    if not pm_off_dis.isNull():
        icon.addPixmap(pm_off_dis, QIcon.Mode.Disabled, QIcon.State.Off)
    if not pm_on.isNull():
        icon.addPixmap(pm_on, QIcon.Mode.Normal, QIcon.State.On)
        icon.addPixmap(pm_on, QIcon.Mode.Active, QIcon.State.On)
    if not pm_on_dis.isNull():
        icon.addPixmap(pm_on_dis, QIcon.Mode.Disabled, QIcon.State.On)
    return icon


def load_brand_icon(
    variant: str = "full",
    sizes: Iterable[int] = (16, 24, 32, 48, 64, 128, 256),
    dpr: float | None = None,
) -> QIcon:
    """Carga el cuervo geométrico SIN CompositionMode_SourceIn.

    Busca primero en assets/ (y como respaldo en assets/brand/ y assets/icons/).
    variant:
        "full" / "desktop" -> arfex_desktop.svg (fallback arfex_desktop.png)
        "head" / "task"    -> arfex_task.svg (fallback arfex_task.png)
        "launcher"         -> arfex_launcher.svg
    """
    asset_path = _find_brand_svg(variant)
    if asset_path is None:
        return QIcon()

    scale = _current_dpr(dpr)
    icon = QIcon()
    for sz in sizes:
        pm = _render_brand_pixmap(str(asset_path), int(sz), scale)
        if not pm.isNull():
            icon.addPixmap(pm)
    return icon


def clear_cache() -> None:
    _render_tinted_pixmap.cache_clear()
    _render_brand_pixmap.cache_clear()
