"""Paletas, tokens visuales, carga de iconos y hoja QSS de ArfeX."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication


def _parse_font_px(raw: str | None, default: int = 13, lo: int = 9, hi: int = 24) -> int:
    try:
        val = int((raw or "").strip())
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


UI_FONT_PX = _parse_font_px(os.environ.get("ARFEX_FONT_PX"))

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
        "highlight_bg": "rgba(110, 20, 35, 31)",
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
        "highlight_bg": "rgba(110, 20, 35, 31)",
    },
    "sepia": {
        "bg": "#ECE2CE",
        "surface": "#E2D6BE",
        "surface_hover": "#D7C8AC",
        "border": "#C4B49A",
        "text": "#2B2118",
        "text_muted": "#5A4B3A",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_pressed": "#570F1B",
        "accent_fg": "#6E1423",
        "on_accent": "#F4F1EA",
        "highlight_bg": "rgba(110, 20, 35, 31)",
    },
}

# --- Catppuccin (modo Mangas / Novelas / Literatura) ---
CLASSIC_THEME_ORDER = ["night", "day", "sepia"]
CATPPUCCIN_THEME_ORDER = [
    "catppuccin_mocha",
    "catppuccin_macchiato",
    "catppuccin_frappe",
    "catppuccin_latte",
]
CATPPUCCIN_ACCENT_ORDER = ["mauve", "maroon", "peach", "burgundy"]
CATPPUCCIN_ACCENT_NAMES = {
    "mauve": "Mauve",
    "maroon": "Maroon",
    "peach": "Peach",
    "burgundy": "Borgoña",
}
DEFAULT_CATPPUCCIN_ACCENT = "mauve"

_CATPPUCCIN_BASES: dict[str, dict[str, str]] = {
    "catppuccin_mocha": {
        "bg": "#1e1e2e",
        "surface": "#181825",
        "surface_hover": "#313244",
        "border": "#45475a",
        "text": "#cdd6f4",
        "text_muted": "#a6adc8",
        "crust": "#11111b",
    },
    "catppuccin_macchiato": {
        "bg": "#24273a",
        "surface": "#1e2030",
        "surface_hover": "#363a4f",
        "border": "#494d64",
        "text": "#cad3f5",
        "text_muted": "#a5adcb",
        "crust": "#181926",
    },
    "catppuccin_frappe": {
        "bg": "#303446",
        "surface": "#292c3c",
        "surface_hover": "#414559",
        "border": "#51576d",
        "text": "#c6d0f5",
        "text_muted": "#a5adce",
        "crust": "#232634",
    },
    "catppuccin_latte": {
        "bg": "#eff1f5",
        "surface": "#e6e9ef",
        "surface_hover": "#ccd0da",
        "border": "#bcc0cc",
        "text": "#4c4f69",
        "text_muted": "#6c6f85",
        "crust": "#dce0e8",
    },
}

_CATPPUCCIN_ACCENTS: dict[str, dict[str, str]] = {
    "catppuccin_mocha": {
        "mauve": "#cba6f7",
        "maroon": "#eba0ac",
        "peach": "#fab387",
        "burgundy": "#6E1423",
    },
    "catppuccin_macchiato": {
        "mauve": "#c6a0f6",
        "maroon": "#ee99a0",
        "peach": "#f5a97f",
        "burgundy": "#6E1423",
    },
    "catppuccin_frappe": {
        "mauve": "#ca9ee6",
        "maroon": "#ea999c",
        "peach": "#ef9f76",
        "burgundy": "#6E1423",
    },
    "catppuccin_latte": {
        "mauve": "#8839ef",
        "maroon": "#e64553",
        "peach": "#fe640b",
        "burgundy": "#6E1423",
    },
}

_current_catppuccin_accent = DEFAULT_CATPPUCCIN_ACCENT


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    h = hx.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _mix_hex(a: str, b: str, t: float) -> str:
    ra, ga, ba = _hex_to_rgb(a)
    rb, gb, bb = _hex_to_rgb(b)
    r = round(ra + (rb - ra) * t)
    g = round(ga + (gb - ga) * t)
    bl = round(ba + (bb - ba) * t)
    return f"#{r:02x}{g:02x}{bl:02x}"


def _rel_lum(hx: str) -> float:
    def _ch(c: int) -> float:
        v = c / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _hex_to_rgb(hx)
    return 0.2126 * _ch(r) + 0.7152 * _ch(g) + 0.0722 * _ch(b)


def _contrast_ratio(a: str, b: str) -> float:
    la, lb = _rel_lum(a), _rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _build_catppuccin_palette(theme_key: str, accent_key: str) -> dict[str, str]:
    base = _CATPPUCCIN_BASES[theme_key]
    acc = _CATPPUCCIN_ACCENTS[theme_key][accent_key]
    dark = _rel_lum(base["bg"]) < 0.35
    if dark:
        hover = _mix_hex(acc, base["text"], 0.14)
        pressed = _mix_hex(acc, base["crust"], 0.18)
        light_fg, dark_fg = "#F4F1EA", base["crust"]
    else:
        hover = _mix_hex(acc, "#1e1e2e", 0.12)
        pressed = _mix_hex(acc, "#1e1e2e", 0.22)
        light_fg, dark_fg = "#eff1f5", "#11111b"
    on_acc = light_fg if _contrast_ratio(acc, light_fg) >= _contrast_ratio(acc, dark_fg) else dark_fg
    acc_fg = acc
    if _contrast_ratio(acc_fg, base["bg"]) < 4.5:
        for step in (0.15, 0.30, 0.45, 0.60, 0.75):
            cand = _mix_hex(acc, base["text"], step)
            if _contrast_ratio(cand, base["bg"]) >= 4.5:
                acc_fg = cand
                break
        else:
            acc_fg = base["text"]
    ar, ag, ab = _hex_to_rgb(acc)
    return {
        "bg": base["bg"],
        "surface": base["surface"],
        "surface_hover": base["surface_hover"],
        "border": base["border"],
        "text": base["text"],
        "text_muted": base["text_muted"],
        "accent": acc,
        "accent_hover": hover,
        "accent_pressed": pressed,
        "accent_fg": acc_fg,
        "on_accent": on_acc,
        "highlight_bg": f"rgba({ar}, {ag}, {ab}, 42)",
    }


for _cat_key in CATPPUCCIN_THEME_ORDER:
    THEMES[_cat_key] = _build_catppuccin_palette(_cat_key, DEFAULT_CATPPUCCIN_ACCENT)

BACKGROUNDS = {
    "day": THEMES["day"]["bg"],
    "sepia": "#85755a",
    "night": THEMES["night"]["bg"],
    "catppuccin_mocha": _CATPPUCCIN_BASES["catppuccin_mocha"]["crust"],
    "catppuccin_macchiato": _CATPPUCCIN_BASES["catppuccin_macchiato"]["crust"],
    "catppuccin_frappe": _CATPPUCCIN_BASES["catppuccin_frappe"]["crust"],
    "catppuccin_latte": _CATPPUCCIN_BASES["catppuccin_latte"]["crust"],
}
THEME_NAMES = {
    "night": "Noche",
    "day": "Día",
    "sepia": "Sepia",
    "catppuccin_mocha": "Catppuccin Mocha",
    "catppuccin_macchiato": "Catppuccin Macchiato",
    "catppuccin_frappe": "Catppuccin Frappé",
    "catppuccin_latte": "Catppuccin Latte",
}
NEVERMORE_THEME = "nevermore"
THEMES[NEVERMORE_THEME] = {
    "bg": "#0e0b12",
    "surface": "#16111c",
    "surface_hover": "#221b2b",
    "border": "#342942",
    "text": "#ece4d9",
    "text_muted": "#a89db3",
    "accent": "#6E1423",
    "accent_hover": "#84192B",
    "accent_pressed": "#570F1B",
    "accent_fg": "#d46b7e",
    "on_accent": "#F4F1EA",
    "highlight_bg": "rgba(110, 20, 35, 58)",
}
BACKGROUNDS[NEVERMORE_THEME] = "#09070d"
THEME_NAMES[NEVERMORE_THEME] = "Nevermore"
THEME_ORDER = CLASSIC_THEME_ORDER + CATPPUCCIN_THEME_ORDER


def get_theme_palette(theme: str = "night") -> dict[str, str]:
    """Devuelve una copia de la paleta del tema solicitado (respaldo: 'night')."""
    key = str(theme or "night").strip().lower()
    return dict(THEMES.get(key, THEMES["night"]))


SYNTAX_TOKEN_KEYS: tuple[str, ...] = (
    "heading",
    "bold",
    "italic",
    "code",
    "success",
    "comment",
    "link",
    "command",
    "math",
    "keyword",
    "brace",
    "strike",
)


def _hue_dist(a: float, b: float) -> float:
    d = abs((a % 1.0) - (b % 1.0))
    return min(d, 1.0 - d)


def _shift_hex(hx: str, *, dh: float = 0.0, dl: float = 0.0, ds: float = 0.0) -> str:
    import colorsys

    r, g, b = _hex_to_rgb(hx)
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    nr, ng, nb = colorsys.hls_to_rgb(
        (h + dh) % 1.0,
        max(0.0, min(1.0, l + dl)),
        max(0.0, min(1.0, s + ds)),
    )
    return f"#{round(nr * 255):02x}{round(ng * 255):02x}{round(nb * 255):02x}"


def _hex_hue(hx: str) -> float:
    import colorsys

    r, g, b = _hex_to_rgb(hx)
    return colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)[0]


def _ensure_contrast(hx: str, bg: str, fg: str, min_ratio: float) -> str:
    if _contrast_ratio(hx, bg) >= min_ratio:
        return hx
    for step in range(1, 21):
        cand = _mix_hex(hx, fg, step / 20.0)
        if _contrast_ratio(cand, bg) >= min_ratio:
            return cand
    return fg


def get_syntax_palette(
    theme: str = "night",
    palette: dict[str, str] | None = None,
) -> dict[str, str]:
    """Devuelve colores de sintaxis (LaTeX/Markdown) derivados del tema activo.

    Garantiza contraste >= 4.5 para tokens principales y >= 3.6 para tokens
    secundarios (comment/brace/strike) contra el fondo del tema.
    """
    key = str(theme or "night").strip().lower()
    if key == "dark":
        key = "night"
    elif key == "light":
        key = "day"

    pal = dict(palette) if palette is not None else get_theme_palette(key)
    bg = pal["bg"]
    fg = pal["text"]
    muted = pal["text_muted"]
    accent_fg = pal.get("accent_fg", pal.get("accent", fg))
    dark = _rel_lum(bg) < 0.35

    if key == "night":
        raw = {
            "heading": accent_fg,
            "keyword": "#E07A8A",
            "command": "#E09AA6",
            "bold": "#E6C48C",
            "italic": "#C9B3D6",
            "code": "#9FC9A2",
            "math": "#E5B286",
            "link": "#8FB4DC",
            "comment": _mix_hex(muted, bg, 0.16),
            "brace": _mix_hex(muted, fg, 0.08),
        }
    elif key == "day":
        raw = {
            "heading": accent_fg,
            "keyword": "#570F1B",
            "command": "#8F2638",
            "bold": "#6E4715",
            "italic": "#5D3B6E",
            "code": "#1F5E3B",
            "math": "#8A4414",
            "link": "#1D4F7A",
            "comment": _mix_hex(muted, bg, 0.06),
            "brace": _mix_hex(muted, fg, 0.08),
        }
    elif key == "sepia":
        raw = {
            "heading": accent_fg,
            "keyword": "#4E121B",
            "command": "#872B36",
            "bold": "#6B410F",
            "italic": "#5B385C",
            "code": "#265336",
            "math": "#8C4115",
            "link": "#224E69",
            "comment": _mix_hex(muted, bg, 0.05),
            "brace": _mix_hex(muted, fg, 0.10),
        }
    elif key == NEVERMORE_THEME:
        raw = {
            "heading": accent_fg,
            "keyword": "#C792EA",
            "command": "#E39CB0",
            "bold": "#E2BE8A",
            "italic": "#B8A9D6",
            "code": "#8EC4A8",
            "math": "#E5A77E",
            "link": "#93B4E0",
            "comment": _mix_hex(muted, bg, 0.16),
            "brace": _mix_hex(muted, fg, 0.06),
        }
    else:
        # Catppuccin (4 bases x 4 acentos) y cualquier tema futuro en THEMES.
        import colorsys

        h_head = _hex_hue(accent_fg)
        def _tone(hue: float, lum: float, sat: float) -> str:
            r, g, b = colorsys.hls_to_rgb(hue % 1.0, lum, sat)
            return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"

        if dark:
            # Tono pastel suave armonizado con el fondo de cada flavor oscuro
            bg_l = colorsys.rgb_to_hls(*[c / 255.0 for c in _hex_to_rgb(bg)])[1]
            syn_l = min(0.80, max(0.70, bg_l + 0.58))
            syn_s = 0.62
            math_h = 0.50 if _hue_dist(h_head, 0.07) < 0.09 else 0.07
            italic_h = 0.87 if _hue_dist(h_head, 0.76) < 0.08 else 0.76
            link_h = 0.59 if _hue_dist(h_head, 0.59) >= 0.07 else 0.52
            raw = {
                "heading": accent_fg,
                "keyword": _shift_hex(accent_fg, dh=-0.07, dl=0.03),
                "command": _mix_hex(_shift_hex(accent_fg, dh=0.08, dl=0.04), fg, 0.18),
                "bold": _tone(0.11, syn_l + 0.02, syn_s),
                "italic": _tone(italic_h, syn_l + 0.01, 0.52),
                "code": _tone(0.34, syn_l - 0.01, 0.45),
                "math": _tone(math_h, syn_l, syn_s),
                "link": _tone(link_h, syn_l - 0.01, 0.60),
                "comment": _mix_hex(muted, bg, 0.14),
                "brace": _mix_hex(muted, fg, 0.12),
            }
        else:
            # Tinta de alto contraste para Latte u otros temas claros
            math_h = 0.50 if _hue_dist(h_head, 0.07) < 0.09 else 0.07
            italic_h = 0.86 if _hue_dist(h_head, 0.76) < 0.08 else 0.76
            link_h = 0.59 if _hue_dist(h_head, 0.59) >= 0.07 else 0.52
            raw = {
                "heading": accent_fg,
                "keyword": _shift_hex(accent_fg, dh=-0.07, dl=-0.04),
                "command": _mix_hex(_shift_hex(accent_fg, dh=0.08, dl=-0.03), fg, 0.15),
                "bold": _tone(0.09, 0.30, 0.72),
                "italic": _tone(italic_h, 0.38, 0.55),
                "code": _tone(0.36, 0.27, 0.58),
                "math": _tone(math_h, 0.33, 0.70),
                "link": _tone(link_h, 0.34, 0.66),
                "comment": _mix_hex(muted, bg, 0.04),
                "brace": _mix_hex(muted, fg, 0.10),
            }

    out: dict[str, str] = {}
    for k in ("heading", "keyword", "command", "bold", "italic", "code", "math", "link"):
        out[k] = _ensure_contrast(raw[k], bg, fg, 4.5)
    out["success"] = out["code"]
    out["comment"] = _ensure_contrast(raw["comment"], bg, fg, 3.8)
    out["brace"] = _ensure_contrast(raw["brace"], bg, fg, 3.6)
    out["strike"] = out["comment"]
    return out


def is_dark_theme(theme: str) -> bool:
    """Devuelve True si el fondo del tema es oscuro (derivado de su luminancia)."""
    pal = THEMES.get(theme, THEMES["night"])
    return _rel_lum(pal["bg"]) < 0.35


def theme_family(theme: str) -> str:
    return "catppuccin" if theme in CATPPUCCIN_THEME_ORDER else "classic"


def next_theme_in_family(theme: str) -> str:
    if theme == NEVERMORE_THEME:
        return "night"
    seq = CATPPUCCIN_THEME_ORDER if theme in CATPPUCCIN_THEME_ORDER else CLASSIC_THEME_ORDER
    cur = theme if theme in seq else seq[0]
    return seq[(seq.index(cur) + 1) % len(seq)]


def get_catppuccin_accent() -> str:
    return _current_catppuccin_accent


def set_catppuccin_accent(accent: str) -> str:
    """Actualiza el acento de las 4 paletas Catppuccin en sitio y sincroniza iconos."""
    global _current_catppuccin_accent
    chosen = accent if accent in CATPPUCCIN_ACCENT_ORDER else DEFAULT_CATPPUCCIN_ACCENT
    _current_catppuccin_accent = chosen
    for cat_key in CATPPUCCIN_THEME_ORDER:
        THEMES[cat_key].update(_build_catppuccin_palette(cat_key, chosen))
    try:
        import icon_loader as _il  # noqa: PLC0415
        if hasattr(_il, "set_catppuccin_accent"):
            _il.set_catppuccin_accent(chosen)
    except Exception:
        pass
    return chosen


# Nombres semánticos históricos de ArfeX (p. ej. "add_files.svg") que no
# coinciden con el set de íconos actual de assets/icons/ (nombres estilo
# Lucide). Cuando no hay entrada aquí, se intenta name.replace("_", "-")
# antes de darse por vencido — así un ícono nuevo que ya nazca en kebab-case
# no necesita entrada en este diccionario.
# NOTA: font_dec/font_inc no tienen un equivalente claro en el set actual
# (no hay íconos de A-/A+); quedaron con un ícono neutro como placeholder.
_SEMANTIC_ICON_MAP = {
    "add_files": "file-plus",
    "add_folder": "folder-plus",
    "annotations": "message-square",
    "back_library": "arrow-left",
    "category_folder": "folder",
    "delete": "trash",
    "double_page": "columns-2",
    "export_bib": "download",
    "export_file": "save",
    "font_dec": "text-cursor",
    "font_inc": "text-cursor",
    "goto_page": "arrow-up-down",
    "highlight": "highlighter",
    "import_file": "folder-open",
    "metadata": "info",
    "nav_back": "chevron-left",
    "nav_forward": "chevron-right",
    "note_latex": "pencil",
    "ocr": "file-search",
    "pending_task": "clock",
    "reindex": "refresh-cw",
    "search_library": "search",
    "sidebar_panel": "panel-left",
    "strike": "strikethrough",
    "study_review": "book-open",
    "theme_day": "sun",
    "theme_night": "moon",
    "theme_sepia": "contrast",
    "toc_index": "list-tree",
}


def load_icon(name: str, theme: str = "day") -> QIcon:
    """Recolorea en tiempo real un SVG de assets/icons/ para el tema dado
    (ver icon_loader.py). Sigue aceptando los nombres semánticos históricos
    de ArfeX (p. ej. "add_files.svg") vía _SEMANTIC_ICON_MAP."""
    stem = name.strip().removesuffix(".svg")
    import icon_loader  # noqa: PLC0415
    mapped = _SEMANTIC_ICON_MAP.get(stem, stem.replace("_", "-"))
    return icon_loader.get_icon(mapped, theme)


ARFEX_QSS_TEMPLATE = """
/* Base (60% fondo, 30% texto) */
QWidget {{
    color: {text};
    font-family: "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_px}px;
}}
QMainWindow, QDialog, QMessageBox, QStackedWidget {{
    background-color: {bg};
}}
QLabel, QCheckBox, QRadioButton {{
    background-color: transparent;
}}
QScrollArea {{
    background-color: transparent;
    border: none;
}}

/* Barra de menú superior */
QMenuBar {{
    background-color: {surface};
    color: {text};
    border-bottom: 1px solid {border};
    padding: 2px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 4px 8px;
    border-radius: 5px;
}}
QMenuBar::item:selected {{
    background-color: {surface_hover};
    color: {text};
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
QMenu::indicator {{
    width: 14px;
    height: 14px;
    margin-left: 6px;
    border: 1px solid {border};
    border-radius: 3px;
    background-color: {bg};
}}
QMenu::indicator:checked {{
    background-color: {accent};
    border-color: {accent_fg};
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

/* Pestañas del panel y diálogos */
QTabWidget::pane {{
    border: none;
    border-right: 1px solid {border};
    background-color: {surface};
}}
QTabWidget#dialogTabs::pane {{
    border: none;
    border-top: 1px solid {border};
    background-color: {bg};
}}
QTabBar {{
    background-color: {surface};
    qproperty-drawBase: 0;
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

/* Listas, árbol de contenido, tablas y encabezados */
QTreeWidget, QListWidget, QTreeView, QListView {{
    background-color: {surface};
    color: {text};
    border: none;
    outline: none;
    padding: 4px;
}}
QTreeWidget::item, QListWidget::item, QTreeView::item, QListView::item {{
    padding: 5px 7px;
    border-radius: 6px;
}}
QTreeWidget::item:hover, QListWidget::item:hover,
QTreeView::item:hover, QListView::item:hover {{
    background-color: {surface_hover};
}}
QTreeWidget::item:selected, QListWidget::item:selected,
QTreeView::item:selected, QListView::item:selected {{
    background-color: {accent};
    color: {on_accent};
}}
QTableWidget, QTableView {{
    background-color: {surface};
    alternate-background-color: {bg};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    gridline-color: {border};
    outline: none;
}}
QTableWidget::item:hover, QTableView::item:hover {{
    background-color: {surface_hover};
}}
QTableWidget::item:selected, QTableView::item:selected {{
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
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser,
QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: {accent};
    selection-color: {on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QTextBrowser:focus,
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus {{
    border: 1px solid {accent_fg};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled,
QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateEdit:disabled {{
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

/* Grupos, casillas, radios y barras de progreso */
QGroupBox {{
    border: 1px solid {border};
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 10px;
    font-weight: 600;
    color: {text_muted};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}}
QCheckBox, QRadioButton {{
    spacing: 7px;
}}
QCheckBox:disabled, QRadioButton:disabled {{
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
QProgressBar#bookProgress {{
    background-color: {surface};
    border: none;
    border-radius: 2px;
    min-height: 4px;
    max-height: 4px;
}}
QProgressBar#bookProgress::chunk {{
    background-color: {accent};
    border-radius: 2px;
}}

/* Botones (acento reservado al botón principal :default o variant="primary") */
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
QPushButton:default, QPushButton#primaryBtn, QPushButton[variant="primary"] {{
    background-color: {accent};
    border: 1px solid {accent};
    color: {on_accent};
}}
QPushButton:default:hover, QPushButton#primaryBtn:hover, QPushButton[variant="primary"]:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton:default:pressed, QPushButton#primaryBtn:pressed, QPushButton[variant="primary"]:pressed {{
    background-color: {accent_pressed};
    border-color: {accent_pressed};
}}
QPushButton:default:disabled, QPushButton#primaryBtn:disabled, QPushButton[variant="primary"]:disabled {{
    background-color: {surface_hover};
    border-color: {border};
    color: {text_muted};
}}
QPushButton#pillBtn, QPushButton[variant="pill"] {{
    background-color: transparent;
    color: {text_muted};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 4px 11px;
    font-size: {font_sm}px;
    font-weight: 500;
}}
QPushButton#pillBtn:hover, QPushButton[variant="pill"]:hover {{
    background-color: {surface_hover};
    color: {text};
}}
QPushButton#pillBtn:checked, QPushButton[variant="pill"]:checked {{
    background-color: {accent};
    border-color: {accent};
    color: {on_accent};
}}
QPushButton#pillBtn:checked:hover, QPushButton[variant="pill"]:checked:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton#ghostBtn, QPushButton[variant="ghost"] {{
    background-color: transparent;
    color: {text_muted};
    border: none;
    border-radius: 5px;
    padding: 4px 8px;
    font-weight: 500;
}}
QPushButton#ghostBtn:hover, QPushButton[variant="ghost"]:hover {{
    background-color: {surface_hover};
    color: {text};
}}

/* Etiquetas auxiliares y marcos editoriales centralizados */
#pageTitle {{
    font-family: "Space Grotesk", "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_lg}px;
    font-weight: 600;
    color: {text};
}}
#cardTitle {{
    font-family: "Space Grotesk", "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_px}px;
    font-weight: 600;
    color: {text};
}}
#sectionKicker {{
    font-family: "Space Grotesk", "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_xs}px;
    font-weight: 600;
    color: {text_muted};
}}
#readingBody {{
    font-family: "Literata", Georgia, serif;
    color: {text};
}}
#noteQuote {{
    font-family: "Literata", Georgia, serif;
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
#badge {{
    background-color: {bg};
    color: {text};
    border: 1px solid {border};
    border-radius: 5px;
    padding: 2px 7px;
    font-size: {font_xs}px;
    font-weight: 500;
}}
#accentBadge {{
    background-color: {highlight_bg};
    color: {accent_fg};
    border: 1px solid {accent};
    border-radius: 5px;
    padding: 2px 7px;
    font-size: {font_xs}px;
    font-weight: 600;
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
QFrame#card, QFrame[card="true"] {{
    background-color: {bg};
    border: 1px solid {border};
    border-radius: 10px;
}}
QFrame#card:hover, QFrame[card="true"]:hover {{
    background-color: {surface};
    border-color: {text_muted};
}}
QFrame#noteCard {{
    background-color: {bg};
    border: 1px solid {border};
    border-radius: 8px;
}}
QFrame#equationBox {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 6px;
}}
QFrame#slideStage {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
}}

/* Barra flotante de anotaciones */
#annotbar {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
}}
#annotbar QToolButton {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 2px;
}}
#annotbar QToolButton:hover {{
    background-color: {surface_hover};
}}
#annotbar QToolButton:checked {{
    background-color: {accent};
    border-color: {accent_fg};
    color: {on_accent};
}}
#annotbar QToolButton:checked:hover {{
    background-color: {accent_hover};
    border-color: {accent_fg};
    color: {on_accent};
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
QSplitter::handle:hover {{
    background-color: {accent_fg};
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
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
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
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
    width: 0;
}}

/* Vista de biblioteca y barra lateral */
#librarySidebar {{
    background-color: {surface};
    border-right: 1px solid {border};
}}
#sidebarHeader {{
    background: transparent;
    color: {text_muted};
    font-size: {font_xs}px;
    font-weight: 700;
}}
#libraryFilters {{
    background-color: {surface};
    border: none;
    padding: 2px 6px;
}}
#sidebarFooter {{
    background-color: {surface};
    border-top: 1px solid {border};
}}
#sidebarFooter QToolButton {{
    background: transparent;
    color: {text_muted};
    border: none;
    border-radius: 6px;
    padding: 5px 18px 5px 8px;
    font-size: {font_sm}px;
    font-weight: 500;
}}
#sidebarFooter QToolButton:hover {{
    background-color: {surface_hover};
    color: {text};
}}
#sidebarFooter QToolButton::menu-indicator {{
    subcontrol-position: right center;
    right: 6px;
    width: 8px;
}}
#sidebarFooter QToolButton#sidebarIconBtn {{
    padding: 4px;
    font-size: {font_px}px;
}}
#sidebarFooter QToolButton#sidebarTextBtn {{
    padding: 5px 8px;
}}
#libraryTopBar {{
    background: transparent;
    border: none;
}}
#iconToolBtn {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 4px;
}}
#iconToolBtn:hover {{
    background-color: {surface_hover};
}}
#iconToolBtn:disabled {{
    color: {text_muted};
}}
#primaryToolBtn {{
    background-color: {accent};
    color: {on_accent};
    border: 1px solid {accent};
    border-radius: 6px;
    padding: 6px 22px 6px 12px;
    font-weight: 600;
}}
#primaryToolBtn:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
#primaryToolBtn:disabled {{
    background-color: {surface_hover};
    border-color: {border};
    color: {text_muted};
}}
#primaryToolBtn::menu-indicator {{
    subcontrol-position: right center;
    right: 7px;
    width: 8px;
}}
#libraryTitle {{
    background: transparent;
    color: {text};
    font-family: "Space Grotesk", "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_lg}px;
    font-weight: 600;
    padding: 2px 0;
}}
#libraryGrid {{
    background-color: {bg};
    border: none;
    padding: 4px;
}}
#libraryGrid::item {{
    background: transparent;
    border-radius: 8px;
    padding: 6px;
}}
#libraryGrid::item:hover {{
    background-color: {surface};
}}
#libraryGrid::item:selected {{
    background-color: {accent};
    color: {on_accent};
}}

/* Barra superior de lectura sin encimamiento */
QToolBar#readerToolbar {{
    spacing: 3px;
    padding: 4px 8px;
}}
QToolBar#readerToolbar::separator {{
    margin: 5px 5px;
}}
QToolBar#readerToolbar QToolButton {{
    padding: 4px 6px;
    min-height: 24px;
}}
QToolBar#readerToolbar QToolButton:checked:hover {{
    background-color: {accent_hover};
}}
QToolBar#readerToolbar QToolButton#toolbarMenuBtn {{
    padding: 4px 20px 4px 8px;
    font-size: {font_sm}px;
}}
QToolBar#readerToolbar QToolButton#toolbarMenuBtn::menu-indicator {{
    subcontrol-position: right center;
    right: 6px;
    width: 8px;
}}
QToolBar#readerToolbar QToolButton#toolbarTextBtn {{
    padding: 4px 9px;
    border: 1px solid {border};
    background-color: {bg};
    font-size: {font_sm}px;
}}
QToolBar#readerToolbar QToolButton#toolbarTextBtn:hover {{
    background-color: {surface_hover};
}}
QToolBar#readerToolbar QToolButton#toolbarMoreBtn {{
    padding: 4px 8px;
    font-size: {font_lg}px;
}}
QToolBar#readerToolbar QToolButton#toolbarMoreBtn::menu-indicator {{
    image: none;
    width: 0;
}}
#pageSpin {{
    padding: 3px 6px;
    min-height: 22px;
}}
#pageTotalLabel {{
    background: transparent;
    color: {text_muted};
    padding: 0 6px 0 2px;
}}
#readerSpacer {{
    background: transparent;
}}

/* Chips de filtro por tipo de archivo */
#typeFilterBar {{
    background: transparent;
}}
QToolButton#typeChip {{
    background-color: {surface};
    color: {text_muted};
    border: 1px solid {border};
    border-radius: 12px;
    padding: 3px 11px;
    font-size: {font_sm}px;
}}
QToolButton#typeChip:hover {{
    background-color: {surface_hover};
    color: {text};
}}
QToolButton#typeChip:checked {{
    background-color: {accent};
    color: {on_accent};
    border-color: {accent};
}}
QToolButton#typeChip:checked:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
/* Barra superior de pestañas (híbrido Opción 1) */
#topNavBar {{
    background-color: {surface};
    border-bottom: 1px solid {border};
}}
#navBrand {{
    background: transparent;
    color: {text};
    font-family: "Space Grotesk", "Plus Jakarta Sans", "Inter", "Noto Sans", sans-serif;
    font-size: {font_px}px;
    font-weight: 600;
}}
QToolButton#sidebarToggleBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px;
}}
QToolButton#sidebarToggleBtn:hover {{
    background-color: {surface_hover};
    border-color: {border};
}}
QToolButton#navTabBtn {{
    background: transparent;
    color: {text_muted};
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 0;
    padding: 10px 10px 8px 10px;
    font-size: {font_sm}px;
    font-weight: 500;
}}
QToolButton#navTabBtn:hover {{
    color: {text};
}}
QToolButton#navTabBtn:checked {{
    color: {text};
    font-weight: 600;
    border-bottom: 2px solid {accent_fg};
}}
QToolButton#navTabBtn::menu-indicator {{
    image: none;
    width: 0;
}}

/* Subtítulo y toggle Tarjetas / Portadas */
#librarySubtitle {{
    background: transparent;
    color: {text_muted};
    font-size: {font_sm}px;
}}
#viewModeToggle {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 7px;
}}
QToolButton#viewModeBtn {{
    background: transparent;
    color: {text_muted};
    border: none;
    border-radius: 5px;
    padding: 4px 10px;
    font-size: {font_sm}px;
    font-weight: 500;
}}
QToolButton#viewModeBtn:hover {{
    color: {text};
}}
QToolButton#viewModeBtn:checked {{
    background-color: {surface_hover};
    color: {text};
    font-weight: 600;
}}

/* En modo tarjetas el delegate pinta fondo/borde/hover */
#libraryGrid[viewMode="cards"]::item,
#libraryGrid[viewMode="cards"]::item:hover,
#libraryGrid[viewMode="cards"]::item:selected {{
    background: transparent;
    border: none;
    padding: 0;
}}

/* Panel lateral del lector (cabecera única desplegable) */
#sidebarDock {{
    background-color: {surface};
}}
#dockHeader {{
    background-color: {surface};
    border-bottom: 1px solid {border};
    border-right: 1px solid {border};
}}
#dockContainer {{
    background-color: {surface};
    border-right: 1px solid {border};
}}
QToolButton#dockSectionBtn {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 20px 4px 8px;
    font-size: {font_px}px;
    font-weight: 600;
    text-align: left;
}}
QToolButton#dockSectionBtn:hover {{
    background-color: {surface_hover};
}}
QToolButton#dockSectionBtn:pressed {{
    background-color: {surface_hover};
    border-color: {border};
}}
QToolButton#dockSectionBtn::menu-indicator {{
    subcontrol-position: right center;
    right: 6px;
    width: 8px;
}}
QToolButton#dockCloseBtn {{
    background: transparent;
    color: {text_muted};
    border: none;
    border-radius: 6px;
    padding: 0;
    font-size: 16px;
    font-weight: 500;
}}
QToolButton#dockCloseBtn:hover {{
    background-color: {surface_hover};
    color: {text};
}}

/* === DOCK HEADER BAR (ArfeX) === */
#dockHeaderBar {{
    background-color: {surface};
    border-bottom: 1px solid {border};
}}
#dockStack {{
    background-color: {bg};
    border: none;
}}
QToolButton#dockTabBtn {{
    background-color: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    border-bottom-left-radius: 0px;
    border-bottom-right-radius: 0px;
    padding: 4px;
    min-width: 28px;
    min-height: 26px;
}}
QToolButton#dockTabBtn:hover:!checked {{
    background-color: {surface_hover};
}}
QToolButton#dockTabBtn:checked {{
    background-color: {surface_hover};
    border-bottom: 2px solid {accent};
}}
QToolButton#dockCloseBtn {{
    background-color: transparent;
    color: {text_muted};
    border: none;
    border-radius: 4px;
    font-size: 15px;
    font-weight: 500;
    padding: 0px 4px;
    min-width: 24px;
    min-height: 24px;
}}
QToolButton#dockCloseBtn:hover {{
    color: {text};
    background-color: {surface_hover};
}}
"""


def build_qss(theme: str) -> str:
    pal = THEMES.get(theme, THEMES["night"])
    font_sm = max(10, UI_FONT_PX - 1)
    font_xs = max(9, UI_FONT_PX - 2)
    return ARFEX_QSS_TEMPLATE.format(
        font_px=UI_FONT_PX,
        font_sm=font_sm,
        font_xs=font_xs,
        font_lg=UI_FONT_PX + 4,
        **pal,
    )


def apply_palette(app: QApplication | None, theme: str):
    if app is None:
        return
    from PySide6.QtGui import QColor, QPalette  # noqa: PLC0415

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
    qpal.setColor(QPalette.BrightText, QColor(pal["on_accent"]))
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
