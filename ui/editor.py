"""Editor de texto y LaTeX ligero para ArfeX (PySide6).

Uso independiente:
    python ui/editor.py
    python ui/editor.py "notas.md"
    python ui/editor.py "articulo.tex"

Uso integrado en ArfeX:
    from ui.editor import TextEditorWidget, EditorWindow
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import OrderedDict
import re
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QRect,
    QSettings,
    QSize,
    QStringListModel,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QImage,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QTextEdit,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# Permitir importar theme.py y latex.py también al ejecutar `python ui/editor.py`
_PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# ---------------------------------------------------------------------------
# Paletas de color (claro / oscuro) alineadas con theme.py y la landing web
# ---------------------------------------------------------------------------
try:
    from theme import (
        THEMES as _ARFEX_THEMES,
        THEME_NAMES as _ARFEX_THEME_NAMES,
        get_theme_palette as _get_arfex_palette,
        is_dark_theme as _is_arfex_dark,
        next_theme_in_family as _next_arfex_theme,
    )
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
    _ARFEX_THEME_NAMES = {"night": "Noche", "day": "Día"}

    def _get_arfex_palette(theme: str = "night") -> dict[str, str]:
        key = str(theme or "night").strip().lower()
        return dict(_ARFEX_THEMES.get(key, _ARFEX_THEMES["night"]))

    def _is_arfex_dark(theme: str) -> bool:
        return str(theme or "night").strip().lower() != "day"

    def _next_arfex_theme(theme: str) -> str:
        return "day" if _is_arfex_dark(theme) else "night"

try:
    from latex import compile_tex_file as _compile_tex_file
except Exception:
    _compile_tex_file = None


def _derive_editor_theme(pal: dict[str, str], syntax: dict[str, str]) -> dict[str, str]:
    on_accent = pal.get("on_accent", "#F4F1EA")
    accent_bg = pal.get("accent", "#6E1423")
    return {
        "bg": pal["bg"],
        "fg": pal["text"],
        "gutter_bg": pal["surface"],
        "gutter_fg": pal["text_muted"],
        "gutter_active": pal["text"],
        "current_line": pal["surface_hover"],
        "selection_bg": accent_bg,
        "selection_fg": on_accent,
        "preview_bg": pal["surface"],
        "preview_fg": pal["text"],
        "border": pal["border"],
        "muted": pal["text_muted"],
        "accent_bg": accent_bg,
        "accent_hover": pal.get("accent_hover", "#84192B"),
        "accent_pressed": pal.get("accent_pressed", "#570F1B"),
        "accent": pal.get("accent_fg", accent_bg),
        "on_accent": on_accent,
        **syntax,
    }


_DARK_SYNTAX: dict[str, str] = {
    "heading": "#D06073",
    "bold": "#E6C48C",
    "italic": "#C9B3D6",
    "code": "#9FC9A2",
    "success": "#9FC9A2",
    "comment": "#8E8982",
    "link": "#8FB4DC",
    "command": "#E09AA6",
    "math": "#E5B286",
    "keyword": "#E07A8A",
    "brace": "#ADA79E",
    "strike": "#8E8982",
}

_LIGHT_SYNTAX: dict[str, str] = {
    "heading": "#6E1423",
    "bold": "#6E4715",
    "italic": "#5D3B6E",
    "code": "#1F5E3B",
    "success": "#1F5E3B",
    "comment": "#605B55",
    "link": "#1D4F7A",
    "command": "#8F2638",
    "math": "#8A4414",
    "keyword": "#570F1B",
    "brace": "#514E49",
    "strike": "#605B55",
}


def _arfex_theme_label(theme: str) -> str:
    return _ARFEX_THEME_NAMES.get(theme, theme.replace("_", " ").title())


try:
    from theme import get_syntax_palette as _get_arfex_syntax_palette
except Exception:
    _get_arfex_syntax_palette = None


def _resolve_editor_theme(theme: bool | str) -> tuple[str, bool, dict[str, str]]:
    if isinstance(theme, bool):
        name = "night" if theme else "day"
        dark = theme
    else:
        raw = str(theme or "night").strip().lower()
        if raw == "dark":
            name = "night"
        elif raw == "light":
            name = "day"
        elif raw in _ARFEX_THEMES:
            name = raw
        else:
            name = "night"
        dark = _is_arfex_dark(name)

    pal = _get_arfex_palette(name)
    if _get_arfex_syntax_palette is not None:
        syntax = _get_arfex_syntax_palette(name, pal)
    else:
        syntax = dict(_DARK_SYNTAX if dark else _LIGHT_SYNTAX)
        if name not in ("night", "day"):
            accent_fg = pal.get("accent_fg", pal.get("accent", syntax["heading"]))
            syntax["heading"] = accent_fg
            syntax["comment"] = pal.get("text_muted", syntax["comment"])
            syntax["brace"] = pal.get("text_muted", syntax["brace"])
            syntax["strike"] = syntax["comment"]
    return name, dark, _derive_editor_theme(pal, syntax)


THEMES: dict[str, dict[str, str]] = {
    "dark": _resolve_editor_theme("night")[2],
    "light": _resolve_editor_theme("day")[2],
}

# ---------------------------------------------------------------------------
# Tipografías oficiales de ArfeX (carga opcional desde assets/fonts o fonts/)
# ---------------------------------------------------------------------------

_FONTS_LOADED = False


def _load_arfex_fonts() -> None:
    global _FONTS_LOADED
    if _FONTS_LOADED:
        return
    _FONTS_LOADED = True
    root = Path(__file__).resolve().parent.parent
    for folder in (root / "assets" / "fonts", root / "fonts"):
        if not folder.is_dir():
            continue
        for pattern in ("*.ttf", "*.otf"):
            for font_path in folder.glob(pattern):
                try:
                    QFontDatabase.addApplicationFont(str(font_path))
                except Exception:
                    import logging as _logging
                    _logging.getLogger("arfex.editor").debug("No se pudo cargar fuente %s", font_path, exc_info=True)


_ACTIVE_TEX_WORKERS: set = set()  # [arfex-hardening-4c]
_TEX_QUIT_HOOK_INSTALLED = False


def _ensure_tex_quit_hook() -> None:
    global _TEX_QUIT_HOOK_INSTALLED
    if _TEX_QUIT_HOOK_INSTALLED:
        return
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            def _wait_all_tex() -> None:
                for _w in list(_ACTIVE_TEX_WORKERS):
                    try:
                        if _w.isRunning():
                            _w.wait(3000)
                    except RuntimeError:
                        pass
            app.aboutToQuit.connect(_wait_all_tex)
            _TEX_QUIT_HOOK_INSTALLED = True
    except Exception:
        pass


def _retire_tex_worker(worker) -> None:
    _ensure_tex_quit_hook()
    _ACTIVE_TEX_WORKERS.add(worker)

    def _cleanup() -> None:
        _ACTIVE_TEX_WORKERS.discard(worker)
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    try:
        worker.finished.connect(_cleanup)
        if not worker.isRunning():
            _cleanup()
    except RuntimeError:
        _cleanup()


def _pick_font_family(candidates: tuple[str, ...], fallback: str = "") -> str:
    available = set(QFontDatabase.families())
    for name in candidates:
        if name in available:
            return name
    return fallback


def _ui_font_family() -> str:
    return _pick_font_family(
        ("Plus Jakarta Sans", "Inter", "Segoe UI", "Ubuntu", "Noto Sans"),
        QApplication.font().family(),
    )


def _display_font_family() -> str:
    return _pick_font_family(
        ("Space Grotesk", "Plus Jakarta Sans", "Inter", "Segoe UI"),
        _ui_font_family(),
    )


def _serif_font_family() -> str:
    return _pick_font_family(
        ("Literata", "Georgia", "Noto Serif", "Liberation Serif"),
        "serif",
    )


def _mono_font_family() -> str:
    sys_fixed = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    return _pick_font_family(
        ("JetBrains Mono", "Fira Code", "Cascadia Mono", "DejaVu Sans Mono"),
        sys_fixed,
    )


# ---------------------------------------------------------------------------
# Constantes de editor y LaTeX
# ---------------------------------------------------------------------------

TEX_ENGINES: list[tuple[str, str]] = [
    ("Automático (auto)", "auto"),
    ("pdflatex", "pdflatex"),
    ("xelatex", "xelatex"),
    ("lualatex", "lualatex"),
    ("latexmk", "latexmk"),
    ("tectonic", "tectonic"),
]

MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd", ".mdx"}
LATEX_SUFFIXES = {".tex", ".sty", ".cls", ".bib", ".ltx"}
FILE_FILTER = (
    "Documentos de texto (*.txt *.md *.markdown *.tex *.csv *.json *.py);;"
    "LaTeX (*.tex *.sty *.cls *.bib);;"
    "Markdown (*.md *.markdown *.mkd);;"
    "Texto plano (*.txt);;"
    "Todos los archivos (*)"
)

LATEX_COMPLETIONS: list[str] = [
    r"\documentclass{}",
    r"\usepackage{}",
    r"\title{}",
    r"\author{}",
    r"\date{}",
    r"\maketitle",
    r"\tableofcontents",
    r"\begin{document}",
    r"\end{document}",
    r"\section{}",
    r"\section*{}",
    r"\subsection{}",
    r"\subsection*{}",
    r"\subsubsection{}",
    r"\paragraph{}",
    r"\textbf{}",
    r"\textit{}",
    r"\emph{}",
    r"\underline{}",
    r"\texttt{}",
    r"\textsc{}",
    r"\label{}",
    r"\ref{}",
    r"\eqref{}",
    r"\pageref{}",
    r"\cite{}",
    r"\bibliography{}",
    r"\bibliographystyle{}",
    r"\includegraphics[width=0.8\linewidth]{}",
    r"\caption{}",
    r"\centering",
    r"\footnote{}",
    r"\frac{}{}",
    r"\dfrac{}{}",
    r"\sqrt{}",
    r"\sum_{}^{}",
    r"\prod_{}^{}",
    r"\int_{}^{}",
    r"\lim_{}",
    r"\left(  \right)",
    r"\left[  \right]",
    r"\left\{  \right\}",
    r"\alpha",
    r"\beta",
    r"\gamma",
    r"\delta",
    r"\epsilon",
    r"\theta",
    r"\lambda",
    r"\mu",
    r"\pi",
    r"\sigma",
    r"\omega",
    r"\infty",
    r"\partial",
    r"\nabla",
    r"\approx",
    r"\neq",
    r"\leq",
    r"\geq",
    r"\cdot",
    r"\times",
    r"\in",
    r"\subset",
    r"\forall",
    r"\exists",
    r"\mathbb{}",
    r"\mathcal{}",
    r"\mathrm{}",
    r"\text{}",
    r"\begin{equation}",
    r"\begin{equation*}",
    r"\begin{align}",
    r"\begin{align*}",
    r"\begin{itemize}",
    r"\begin{enumerate}",
    r"\begin{figure}[htbp]",
    r"\begin{table}[htbp]",
    r"\begin{tabular}{ll}",
    r"\begin{matrix}",
    r"\begin{pmatrix}",
    r"\begin{bmatrix}",
    r"\begin{proof}",
    r"\begin{abstract}",
    r"\item ",
    r"\hline",
    r"\input{}",
    r"\include{}",
    r"\newline",
    r"\newpage",
    r"\clearpage",
]

_LATEX_CONTENT_HINT = re.compile(
    r"\\(?:documentclass|usepackage|begin\{document\}|section\*?\{|subsection\*?\{)"
)
_BEGIN_ENV_RE = re.compile(
    r"^\s*\\begin\{([A-Za-z*]+)\}(?:\[[^\]]*\])?(?:\{[^}]*\})?\s*$"
)
_PAIR_CHARS = {"{": "}", "(": ")", "[": "]", "$": "$"}
_CLOSE_CHARS = set(_PAIR_CHARS.values())

_ARTICLE_TEMPLATE = (
    "\\documentclass[12pt,a4paper]{article}\n"
    "\\usepackage[utf8]{inputenc}\n"
    "\\usepackage[spanish]{babel}\n"
    "\\usepackage{amsmath,amssymb}\n\n"
    "\\title{Título del documento}\n"
    "\\author{Autor}\n"
    "\\date{\\today}\n\n"
    "\\begin{document}\n"
    "\\maketitle\n\n"
    "\\section{Introducción}\n\n"
    "Escribe aquí el contenido.\n\n"
    "\\end{document}\n"
)

try:
    from pdf_engine import open_document_bytes, render_page_pixmap

    HAS_PDF_PREVIEW = True
except ImportError:
    open_document_bytes = None
    render_page_pixmap = None
    HAS_PDF_PREVIEW = False


# ---------------------------------------------------------------------------
# Estilos QSS unificados (estética plana editorial de ArfeX)
# ---------------------------------------------------------------------------

def _build_editor_qss(
    p: dict[str, str],
    *,
    ui_font: str,
    mono_font: str,
) -> str:
    return f"""
        QWidget#arfexEditorRoot {{
            background-color: {p['bg']};
            color: {p['fg']};
            font-family: "{ui_font}", sans-serif;
        }}

        QToolBar#editorToolbar {{
            background-color: {p['gutter_bg']};
            border: none;
            border-bottom: 1px solid {p['border']};
            padding: 4px 8px;
            spacing: 4px;
        }}
        QToolBar#editorToolbar::separator {{
            background-color: {p['border']};
            width: 1px;
            margin: 5px 5px;
        }}
        QToolBar#editorToolbar QToolButton {{
            background-color: transparent;
            color: {p['muted']};
            border: 1px solid transparent;
            border-radius: 6px;
            padding: 4px 8px;
            font-size: 12px;
            font-weight: 500;
        }}
        QToolBar#editorToolbar QToolButton:hover {{
            background-color: {p['current_line']};
            color: {p['fg']};
        }}
        QToolBar#editorToolbar QToolButton:pressed {{
            background-color: {p['border']};
            color: {p['fg']};
        }}
        QToolBar#editorToolbar QToolButton:checked {{
            background-color: {p['current_line']};
            border: 1px solid {p['border']};
            color: {p['accent']};
        }}
        QToolBar#editorToolbar QToolButton:disabled {{
            color: {p['comment']};
        }}

        QPushButton#primaryBtn {{
            background-color: {p['accent_bg']};
            color: {p['on_accent']};
            border: 1px solid {p['accent_bg']};
            border-radius: 6px;
            padding: 4px 11px;
            font-size: 12px;
            font-weight: 600;
        }}
        QPushButton#primaryBtn:hover {{
            background-color: {p['accent_hover']};
            border-color: {p['accent_hover']};
        }}
        QPushButton#primaryBtn:pressed {{
            background-color: {p['accent_pressed']};
            border-color: {p['accent_pressed']};
        }}
        QPushButton#primaryBtn:disabled {{
            background-color: {p['current_line']};
            border-color: {p['border']};
            color: {p['comment']};
        }}

        QPushButton#secondaryBtn {{
            background-color: transparent;
            color: {p['fg']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: 3px 9px;
            font-size: 11px;
            font-weight: 500;
        }}
        QPushButton#secondaryBtn:hover {{
            background-color: {p['current_line']};
            border-color: {p['muted']};
        }}
        QPushButton#secondaryBtn:pressed {{
            background-color: {p['border']};
        }}
        QPushButton#secondaryBtn:disabled {{
            color: {p['comment']};
            border-color: {p['border']};
        }}

        QPushButton#pillBtn {{
            background-color: transparent;
            color: {p['muted']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: 4px 9px;
            font-size: 11px;
            font-weight: 500;
        }}
        QPushButton#pillBtn:hover {{
            background-color: {p['current_line']};
            color: {p['fg']};
        }}
        QPushButton#pillBtn:checked {{
            background-color: {p['accent_bg']};
            border-color: {p['accent_bg']};
            color: {p['on_accent']};
        }}
        QPushButton#pillBtn:checked:hover {{
            background-color: {p['accent_hover']};
            border-color: {p['accent_hover']};
        }}

        QPushButton#ghostBtn {{
            background-color: transparent;
            color: {p['muted']};
            border: none;
            border-radius: 5px;
            padding: 2px 7px;
            font-size: 11px;
            font-weight: 500;
        }}
        QPushButton#ghostBtn:hover {{
            background-color: {p['current_line']};
            color: {p['fg']};
        }}
        QPushButton#ghostBtn:disabled {{
            color: {p['comment']};
        }}

        QComboBox {{
            background-color: {p['bg']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: 3px 8px;
            font-size: 11px;
            min-height: 18px;
        }}
        QComboBox:hover {{
            border-color: {p['muted']};
        }}
        QComboBox::drop-down {{
            border: none;
            width: 18px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {p['gutter_bg']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            selection-background-color: {p['selection_bg']};
            selection-color: {p['selection_fg']};
            outline: 0;
        }}

        QSplitter#editorSplitter::handle {{
            background-color: {p['border']};
            width: 1px;
        }}
        QSplitter#editorSplitter::handle:hover {{
            background-color: {p['accent']};
        }}

        QWidget#sidePanel {{
            background-color: {p['gutter_bg']};
        }}
        QWidget#paneHeader {{
            background-color: {p['gutter_bg']};
            border: none;
            border-bottom: 1px solid {p['border']};
        }}
        QWidget#paneHeader QLabel {{
            color: {p['muted']};
            font-size: 11px;
            background: transparent;
            border: none;
        }}

        QTextBrowser#mdPreview {{
            background-color: {p['preview_bg']};
            color: {p['preview_fg']};
            border: none;
            padding: 14px 18px;
        }}

        QWidget#findBar {{
            background-color: {p['gutter_bg']};
            border: none;
            border-top: 1px solid {p['border']};
        }}
        QWidget#findBar QLabel {{
            color: {p['muted']};
            font-size: 11px;
            background: transparent;
            border: none;
        }}
        QWidget#findBar QLineEdit {{
            background-color: {p['bg']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: 3px 8px;
            font-size: 12px;
        }}
        QWidget#findBar QLineEdit:focus {{
            border-color: {p['accent']};
        }}
        QWidget#findBar QCheckBox {{
            color: {p['muted']};
            font-size: 11px;
            spacing: 4px;
            background: transparent;
            border: none;
        }}

        QWidget#logPanel {{
            background-color: {p['gutter_bg']};
            border: none;
            border-top: 1px solid {p['border']};
        }}
        QWidget#logPanel QLabel {{
            color: {p['fg']};
            font-size: 11px;
            background: transparent;
            border: none;
        }}
        QListWidget#diagList {{
            background-color: {p['bg']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: 2px;
            font-size: 12px;
        }}
        QListWidget#diagList::item {{
            padding: 6px 8px;
            border-bottom: 1px solid {p['border']};
            border-radius: 4px;
        }}
        QListWidget#diagList::item:selected {{
            background-color: {p['gutter_bg']};
        }}
        QListWidget#diagList::item:hover {{
            background-color: {p['gutter_bg']};
        }}
        QPlainTextEdit#logView {{
            background-color: {p['bg']};
            color: {p['muted']};
            border: 1px solid {p['border']};
            border-radius: 6px;
            padding: 6px 8px;
            font-family: "{mono_font}", monospace;
            font-size: 11px;
        }}

        QWidget#statusBar {{
            background-color: {p['gutter_bg']};
            border: none;
            border-top: 1px solid {p['border']};
        }}
        QWidget#statusBar QLabel {{
            color: {p['muted']};
            font-family: "{mono_font}", monospace;
            font-size: 11px;
            background: transparent;
            border: none;
        }}
        QWidget#statusBar QComboBox {{
            font-family: "{ui_font}", sans-serif;
            font-size: 11px;
            padding: 1px 6px;
            min-height: 16px;
        }}

        QScrollBar:vertical {{
            background-color: transparent;
            width: 8px;
            margin: 0;
        }}
        QScrollBar::handle:vertical {{
            background-color: {p['border']};
            border-radius: 4px;
            min-height: 24px;
        }}
        QScrollBar::handle:vertical:hover {{
            background-color: {p['muted']};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: transparent;
            height: 0;
        }}

        QScrollBar:horizontal {{
            background-color: transparent;
            height: 8px;
            margin: 0;
        }}
        QScrollBar::handle:horizontal {{
            background-color: {p['border']};
            border-radius: 4px;
            min-width: 24px;
        }}
        QScrollBar::handle:horizontal:hover {{
            background-color: {p['muted']};
        }}
        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
        QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
            background: transparent;
            width: 0;
        }}

        QToolTip {{
            background-color: {p['gutter_bg']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            padding: 4px 8px;
            font-size: 11px;
        }}
    """


def _build_menu_qss(p: dict[str, str]) -> str:
    return f"""
        QMenu {{
            background-color: {p['gutter_bg']};
            color: {p['fg']};
            border: 1px solid {p['border']};
            padding: 4px;
        }}
        QMenu::item {{
            padding: 5px 22px 5px 10px;
            border-radius: 4px;
        }}
        QMenu::item:selected {{
            background-color: {p['selection_bg']};
            color: {p['selection_fg']};
        }}
        QMenu::separator {{
            height: 1px;
            background-color: {p['border']};
            margin: 4px 6px;
        }}
    """


# ---------------------------------------------------------------------------
# Panel de vista previa PDF integrado (pdf_engine / PyMuPDF)
# ---------------------------------------------------------------------------

class _PdfCanvasView(QAbstractScrollArea):
    """Visor vertical continuo respaldado por pdf_engine con renderizado bajo demanda."""

    _MARGIN_X = 12
    _MARGIN_Y = 12
    _PAGE_GAP = 10
    _MAX_CACHE_BYTES = 48 * 1024 * 1024

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._doc = None
        self._pdf_bytes: bytes = b""
        self._page_sizes: list[tuple[float, float]] = []
        self._page_tops: list[int] = []
        self._page_dims: list[tuple[int, int]] = []
        self._total_h = 0
        self._max_w = 0
        self._fit_width = True
        self._zoom = 1.0
        self._bg_color = QColor("#111214")
        self._border_color = QColor("#2E3238")
        self._cache: OrderedDict[tuple[int, int, int], tuple[QPixmap, int]] = OrderedDict()
        self._cache_bytes = 0
        self._last_dpr = float(self.devicePixelRatioF() or 1.0)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.verticalScrollBar().setSingleStep(48)
        self.horizontalScrollBar().setSingleStep(48)

    def has_document(self) -> bool:
        return self._doc is not None

    def page_count(self) -> int:
        return len(self._page_sizes)

    def zoom_factor(self) -> float:
        return self._zoom

    def set_theme(self, p: dict[str, str]) -> None:
        self._bg_color = QColor(p["bg"])
        self._border_color = QColor(p.get("border", "#2E3238"))
        self.setStyleSheet(
            f"QAbstractScrollArea {{ background-color: {p['bg']}; border: none; }}"
        )
        self.viewport().update()

    def set_document(self, doc, raw_bytes: bytes, *, keep_scroll: bool = True) -> None:
        vsb = self.verticalScrollBar()
        target_scroll = vsb.value() if keep_scroll else 0
        old_doc = self._doc
        self._doc = doc
        self._pdf_bytes = raw_bytes
        self._page_sizes = [
            (max(1.0, float(doc[i].rect.width)), max(1.0, float(doc[i].rect.height)))
            for i in range(doc.page_count)
        ]
        self._clear_cache()
        if old_doc is not None:
            try:
                old_doc.close()
            except Exception:
                pass
        self._relayout()
        vsb.setValue(max(0, min(target_scroll, vsb.maximum())))
        if not keep_scroll:
            self.horizontalScrollBar().setValue(0)
        self.viewport().update()

    def close_document(self) -> None:
        old_doc = self._doc
        self._doc = None
        self._pdf_bytes = b""
        self._page_sizes.clear()
        self._page_tops.clear()
        self._page_dims.clear()
        self._total_h = 0
        self._max_w = 0
        self._clear_cache()
        if old_doc is not None:
            try:
                old_doc.close()
            except Exception:
                pass
        self._update_scrollbars()
        self.viewport().update()

    def set_fit_width(self) -> None:
        self._fit_width = True
        self._relayout()
        self.horizontalScrollBar().setValue(0)
        self.viewport().update()

    def set_custom_zoom(self, zoom: float) -> None:
        vsb = self.verticalScrollBar()
        frac = vsb.value() / vsb.maximum() if vsb.maximum() > 0 else 0.0
        self._fit_width = False
        self._zoom = max(0.25, min(5.0, zoom))
        self._relayout()
        vsb.setValue(round(frac * vsb.maximum()))
        self.viewport().update()

    def _clear_cache(self) -> None:
        self._cache.clear()
        self._cache_bytes = 0

    def _relayout(self) -> None:
        if not self._page_sizes:
            self._page_tops.clear()
            self._page_dims.clear()
            self._total_h = 0
            self._max_w = 0
            self._update_scrollbars()
            return
        max_pt_w = max(w for w, _ in self._page_sizes)
        if self._fit_width:
            avail_w = max(80, self.viewport().width() - 2 * self._MARGIN_X)
            self._zoom = max(0.1, avail_w / max_pt_w)
        scale = self._zoom
        tops: list[int] = []
        dims: list[tuple[int, int]] = []
        y = self._MARGIN_Y
        max_w = 0
        for pw, ph in self._page_sizes:
            w_log = max(1, round(pw * scale))
            h_log = max(1, round(ph * scale))
            tops.append(y)
            dims.append((w_log, h_log))
            if w_log > max_w:
                max_w = w_log
            y += h_log + self._PAGE_GAP
        self._page_tops = tops
        self._page_dims = dims
        self._max_w = max_w + 2 * self._MARGIN_X
        self._total_h = y - self._PAGE_GAP + self._MARGIN_Y
        self._update_scrollbars()

    def _update_scrollbars(self) -> None:
        vp = self.viewport()
        vw, vh = max(1, vp.width()), max(1, vp.height())
        vsb = self.verticalScrollBar()
        hsb = self.horizontalScrollBar()
        vsb.setPageStep(vh)
        vsb.setRange(0, max(0, self._total_h - vh))
        hsb.setPageStep(vw)
        hsb.setRange(0, max(0, self._max_w - vw))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._doc is None:
            self._update_scrollbars()
            return
        if self._fit_width:
            vsb = self.verticalScrollBar()
            frac = vsb.value() / vsb.maximum() if vsb.maximum() > 0 else 0.0
            self._relayout()
            vsb.setValue(round(frac * vsb.maximum()))
        else:
            self._update_scrollbars()

    def _get_page_pixmap(self, idx: int, w_log: int, h_log: int, dpr: float) -> QPixmap | None:
        if self._doc is None or render_page_pixmap is None:
            return None
        px_w = max(1, round(w_log * dpr))
        px_h = max(1, round(h_log * dpr))
        key = (idx, px_w, px_h)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached[0]
        try:
            page = self._doc[idx]
            zoom = max(0.05, self._zoom * dpr)
            pix = render_page_pixmap(page, zoom=zoom, alpha=False, annots=True)
            img = QImage(
                pix.samples,
                pix.width,
                pix.height,
                pix.stride,
                QImage.Format.Format_RGB888,
            ).copy()
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
        except Exception:
            return None
        nbytes = pix.width * pix.height * 4
        self._cache[key] = (pm, nbytes)
        self._cache_bytes += nbytes
        while len(self._cache) > 1 and self._cache_bytes > self._MAX_CACHE_BYTES:
            _, (_, evicted) = self._cache.popitem(last=False)
            self._cache_bytes -= evicted
        return pm

    def paintEvent(self, event) -> None:
        vp = self.viewport()
        painter = QPainter(vp)
        painter.fillRect(vp.rect(), self._bg_color)
        if self._doc is None or not self._page_tops:
            return
        dpr = float(self.devicePixelRatioF() or 1.0)
        if abs(dpr - self._last_dpr) > 0.01:
            self._last_dpr = dpr
            self._clear_cache()
        vw = vp.width()
        vh = vp.height()
        x_off = self.horizontalScrollBar().value()
        y_off = self.verticalScrollBar().value()
        y_end = y_off + vh

        first = max(0, bisect_right(self._page_tops, y_off) - 1)
        for i in range(first, len(self._page_tops)):
            top = self._page_tops[i]
            if top > y_end:
                break
            w_log, h_log = self._page_dims[i]
            if top + h_log < y_off:
                continue
            draw_x = max(self._MARGIN_X, (vw - w_log) // 2) - x_off
            draw_y = top - y_off
            pm = self._get_page_pixmap(i, w_log, h_log, dpr)
            target_rect = QRect(draw_x, draw_y, w_log, h_log)
            if pm is not None:
                painter.drawPixmap(target_rect, pm)
            else:
                painter.fillRect(target_rect, QColor("#FFFFFF"))
            painter.setPen(self._border_color)
            painter.drawRect(target_rect.adjusted(0, 0, -1, -1))


class PdfPreviewPane(QWidget):
    openExternalRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pdf_path = ""
        self._custom_zoom_pct: int | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._header = QWidget(self)
        self._header.setObjectName("paneHeader")
        head = QHBoxLayout(self._header)
        head.setContentsMargins(10, 5, 8, 5)
        head.setSpacing(5)

        self.lbl_info = QLabel("Vista previa PDF", self._header)
        self.lbl_info.setMinimumWidth(40)

        self.btn_out = QPushButton("−", self._header)
        self.btn_out.setObjectName("secondaryBtn")
        self.btn_out.setFixedWidth(26)
        self.btn_out.setToolTip("Reducir zoom")

        self.btn_in = QPushButton("+", self._header)
        self.btn_in.setObjectName("secondaryBtn")
        self.btn_in.setFixedWidth(26)
        self.btn_in.setToolTip("Aumentar zoom")

        self.btn_fit = QPushButton("Ajustar", self._header)
        self.btn_fit.setObjectName("secondaryBtn")
        self.btn_fit.setToolTip("Ajustar al ancho del panel")

        self.btn_ext = QPushButton("Abrir", self._header)
        self.btn_ext.setObjectName("secondaryBtn")
        self.btn_ext.setEnabled(False)
        self.btn_ext.setToolTip("Abrir PDF con el visor del sistema")

        head.addWidget(self.lbl_info, 1)
        head.addWidget(self.btn_out)
        head.addWidget(self.btn_in)
        head.addWidget(self.btn_fit)
        head.addWidget(self.btn_ext)
        lay.addWidget(self._header)

        if HAS_PDF_PREVIEW:
            self.view = _PdfCanvasView(self)
            lay.addWidget(self.view, 1)
            self.btn_out.clicked.connect(lambda: self._scale_zoom(1 / 1.15))
            self.btn_in.clicked.connect(lambda: self._scale_zoom(1.15))
            self.btn_fit.clicked.connect(self._fit_width)
        else:
            self.view = None
            self._fallback_lbl = QLabel(
                "PyMuPDF (pdf_engine) no está disponible en este entorno.", self
            )
            self._fallback_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._fallback_lbl.setWordWrap(True)
            lay.addWidget(self._fallback_lbl, 1)
            for b in (self.btn_out, self.btn_in, self.btn_fit):
                b.setEnabled(False)

        self.btn_ext.clicked.connect(
            lambda: self._pdf_path and self.openExternalRequested.emit(self._pdf_path)
        )

    def set_theme(self, p: dict[str, str]) -> None:
        if self.view is not None:
            self.view.set_theme(p)
        else:
            self._fallback_lbl.setStyleSheet(
                f"QLabel {{ background-color: {p['bg']}; color: {p['muted']}; padding: 16px; }}"
            )

    def load_pdf(self, path: str | Path, *, keep_scroll: bool = True) -> None:
        if not HAS_PDF_PREVIEW or self.view is None or open_document_bytes is None:
            return
        target = Path(path)
        if not target.is_file():
            return
        try:
            raw = target.read_bytes()
        except OSError:
            self.lbl_info.setText("Error al leer PDF")
            return
        try:
            new_doc = open_document_bytes(raw, filetype="pdf")
            if getattr(new_doc, "is_encrypted", False):
                new_doc.close()
                self.lbl_info.setText("PDF protegido con contraseña")
                return
            if new_doc.page_count == 0:
                new_doc.close()
                self.lbl_info.setText("Error al cargar PDF")
                return
        except Exception:
            self.lbl_info.setText("Error al cargar PDF")
            return

        self._pdf_path = str(target)
        self.btn_ext.setEnabled(True)
        self.view.set_document(new_doc, raw, keep_scroll=keep_scroll)
        self._update_info_label()

    def _update_info_label(self) -> None:
        if not self._pdf_path or self.view is None or not self.view.has_document():
            self.lbl_info.setText("Vista previa PDF")
            return
        base = f"{Path(self._pdf_path).name} · {self.view.page_count()} pág."
        if self._custom_zoom_pct is not None:
            self.lbl_info.setText(f"{base} · {self._custom_zoom_pct} %")
        else:
            self.lbl_info.setText(base)

    def _fit_width(self) -> None:
        if self.view is None or not self.view.has_document():
            return
        self._custom_zoom_pct = None
        self.view.set_fit_width()
        self._update_info_label()

    def _scale_zoom(self, factor: float) -> None:
        if self.view is None or not self.view.has_document():
            return
        cur = self.view.zoom_factor()
        new_zoom = max(0.25, min(5.0, cur * factor))
        self._custom_zoom_pct = round(new_zoom * 100)
        self.view.set_custom_zoom(new_zoom)
        self._update_info_label()

    def close_document(self) -> None:
        self._pdf_path = ""
        self._custom_zoom_pct = None
        self.btn_ext.setEnabled(False)
        if self.view is not None:
            self.view.close_document()
        self.lbl_info.setText("Vista previa PDF")


# ---------------------------------------------------------------------------
# Utilidades puras (codificación, saltos de línea e índices UTF-16 para Qt)
# ---------------------------------------------------------------------------

def _as_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def detect_language(path: Path | None) -> str:
    if path is None:
        return "plain"
    ext = path.suffix.lower()
    if ext in MARKDOWN_SUFFIXES:
        return "markdown"
    if ext in LATEX_SUFFIXES:
        return "latex"
    return "plain"


def language_label(lang: str) -> str:
    return {"markdown": "Markdown", "latex": "LaTeX"}.get(lang, "Texto plano")


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def utf16_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Convierte un rango Python (start, end) a (inicio, longitud) UTF-16."""
    return utf16_len(text[:start]), utf16_len(text[start:end])


def read_text_file(path: Path) -> tuple[str, str, str]:
    """Lee un archivo y devuelve (texto_con_\\n, encoding, salto_original)."""
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
        decoded = raw.decode("utf-8-sig")
    else:
        for candidate in ("utf-8", "cp1252", "latin-1"):
            try:
                decoded = raw.decode(candidate)
                encoding = candidate
                break
            except UnicodeDecodeError:
                continue
        else:
            decoded = raw.decode("latin-1", errors="replace")
            encoding = "latin-1"

    newline = "\r\n" if "\r\n" in decoded else "\n"
    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
    return normalized, encoding, newline


def write_text_file(
    path: Path, text: str, encoding: str = "utf-8", newline: str = "\n"
) -> None:
    """Escribe conservando codificación y estilo de salto de línea."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if newline == "\r\n":
        normalized = normalized.replace("\n", "\r\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(normalized.encode(encoding))


def _make_format(
    color: str,
    *,
    bold: bool = False,
    italic: bool = False,
    strike: bool = False,
    bg: str | None = None,
) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    if italic:
        fmt.setFontItalic(True)
    if strike:
        fmt.setFontStrikeOut(True)
    if bg:
        fmt.setBackground(QColor(bg))
    return fmt


def _build_preview_css(
    theme: dict[str, str],
    *,
    display_font: str,
    serif_font: str,
    mono_font: str,
) -> str:
    return f"""
        body {{
            background-color: {theme['preview_bg']};
            color: {theme['preview_fg']};
            font-family: "{serif_font}", Georgia, serif;
            font-size: 14px;
            line-height: 1.65;
        }}
        h1, h2, h3, h4 {{
            color: {theme['heading']};
            font-family: "{display_font}", sans-serif;
            font-weight: 600;
            margin-top: 18px;
            margin-bottom: 8px;
        }}
        a {{ color: {theme['link']}; }}
        code, pre {{
            background-color: {theme['current_line']};
            color: {theme['code']};
            font-family: "{mono_font}", monospace;
            font-size: 12px;
        }}
        blockquote {{
            color: {theme['muted']};
            margin-left: 14px;
        }}
        strong {{ color: {theme['bold']}; }}
    """


def _toggle_comment_lines(lines: list[str], lang: str) -> list[str]:
    """Comenta o descomenta una lista de líneas según el lenguaje."""
    if not lines:
        return lines

    if lang == "markdown":
        non_empty = [ln for ln in lines if ln.strip()]
        if not non_empty:
            return ["<!-- " + ln + " -->" for ln in lines]
        all_commented = all(
            ln.strip().startswith("<!--") and ln.strip().endswith("-->")
            for ln in non_empty
        )
        out: list[str] = []
        for ln in lines:
            if not ln.strip():
                out.append(ln)
                continue
            lead_len = len(ln) - len(ln.lstrip(" \t"))
            lead = ln[:lead_len]
            body = ln[lead_len:].rstrip(" \t")
            tail = ln[lead_len + len(body) :]
            if all_commented:
                inner = body[4:-3].strip()
                out.append(f"{lead}{inner}{tail}")
            else:
                out.append(f"{lead}<!-- {body} -->{tail}")
        return out

    # LaTeX (y Texto plano para borradores LaTeX)
    non_empty = [ln for ln in lines if ln.strip()]
    if not non_empty:
        return ["% " + ln for ln in lines]
    all_commented = all(ln.lstrip(" \t").startswith("%") for ln in non_empty)
    out = []
    for ln in lines:
        if not ln.strip():
            out.append(ln)
            continue
        if all_commented:
            idx = ln.find("%")
            after = idx + 1
            if after < len(ln) and ln[after] == " ":
                after += 1
            out.append(ln[:idx] + ln[after:])
        else:
            out.append("% " + ln)
    return out


# ---------------------------------------------------------------------------
# Resaltado sintáctico ligero (Markdown y LaTeX)
# ---------------------------------------------------------------------------

_SYNTAX_SIG_KEYS: tuple[str, ...] = (
    "bg",
    "fg",
    "accent",
    "accent_bg",
    "muted",
    "current_line",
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


def _is_escaped(text: str, pos: int) -> bool:
    bs = 0
    k = pos - 1
    while k >= 0 and text[k] == "\\":
        bs += 1
        k -= 1
    return (bs % 2) == 1


def _in_spans(pos: int, spans: list[tuple[int, int]]) -> int:
    for start, end in spans:
        if start <= pos < end:
            return end
    return -1


def _scan_tex_verb_and_comment(text: str) -> tuple[list[tuple[int, int]], int]:
    verb_spans: list[tuple[int, int]] = []
    n = len(text)
    i = 0
    while i < n:
        if text.startswith("\\verb", i) and not _is_escaped(text, i):
            j = i + 5
            if j < n and text[j] == "*":
                j += 1
            if j < n and not text[j].isalpha() and not text[j].isspace():
                delim = text[j]
                end = text.find(delim, j + 1)
                if end >= 0:
                    verb_spans.append((i, end + 1))
                    i = end + 1
                    continue
        if text[i] == "%" and not _is_escaped(text, i):
            return verb_spans, i
        i += 1
    return verb_spans, n


def _scan_tex_display_math(
    code_part: str,
    prev_state: int,
    verb_spans: list[tuple[int, int]],
) -> tuple[list[tuple[int, int]], int]:
    spans: list[tuple[int, int]] = []
    state = prev_state if prev_state in (2, 3) else 0
    cur_start = 0 if state else -1
    m = len(code_part)
    i = 0
    while i < m:
        skip_end = _in_spans(i, verb_spans)
        if skip_end >= 0:
            i = skip_end
            continue
        if state == 0:
            if code_part.startswith("$$", i) and not _is_escaped(code_part, i):
                state = 2
                cur_start = i
                i += 2
                continue
            if code_part.startswith("\\[", i) and not _is_escaped(code_part, i):
                state = 3
                cur_start = i
                i += 2
                continue
        elif state == 2:
            if code_part.startswith("$$", i) and not _is_escaped(code_part, i):
                spans.append((cur_start, i + 2))
                state = 0
                cur_start = -1
                i += 2
                continue
        elif state == 3:
            if code_part.startswith("\\]", i) and not _is_escaped(code_part, i):
                spans.append((cur_start, i + 2))
                state = 0
                cur_start = -1
                i += 2
                continue
        i += 1
    if state != 0 and cur_start >= 0:
        spans.append((cur_start, m))
    return spans, state


def _scan_inline_dollar_math(
    code_part: str,
    skip_spans: list[tuple[int, int]],
    *,
    require_tight: bool,
) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    m = len(code_part)
    i = 0
    while i < m:
        skip_end = _in_spans(i, skip_spans)
        if skip_end >= 0:
            i = skip_end
            continue
        if code_part.startswith("$$", i) and not _is_escaped(code_part, i):
            if require_tight:
                j = i + 2
                found = -1
                while j < m - 1:
                    if _in_spans(j, skip_spans) >= 0:
                        break
                    if code_part.startswith("$$", j) and not _is_escaped(code_part, j):
                        found = j
                        break
                    j += 1
                if found >= 0:
                    spans.append((i, found + 2))
                    i = found + 2
                    continue
            i += 2
            continue
        if code_part[i] == "$" and not _is_escaped(code_part, i):
            if require_tight and (i + 1 >= m or code_part[i + 1].isspace()):
                i += 1
                continue
            j = i + 1
            found = -1
            while j < m:
                if _in_spans(j, skip_spans) >= 0:
                    break
                if code_part.startswith("$$", j) and not _is_escaped(code_part, j):
                    j += 2
                    continue
                if code_part[j] == "$" and not _is_escaped(code_part, j):
                    found = j
                    break
                j += 1
            if found > i and (not require_tight or not code_part[found - 1].isspace()):
                spans.append((i, found + 1))
                i = found + 1
                continue
        i += 1
    return spans


class LightHighlighter(QSyntaxHighlighter):
    """Resaltador basado en regex y estados de bloque para Markdown y LaTeX."""

    _STATE_MD_FENCE_BT = 1
    _STATE_TEX_DOLLAR_MATH = 2
    _STATE_TEX_BRACKET_MATH = 3
    _STATE_TEX_VERBATIM = 4
    _STATE_MD_FENCE_TILDE = 5

    _MD_FENCE = re.compile(r"^\s*(```|~~~)")
    _MD_INLINE_CODE = re.compile(r"`[^`\n]+`")
    _TEX_VERB_BEGIN = re.compile(r"\\begin\s*\{(?:verbatim|lstlisting|minted)\*?\}")
    _TEX_VERB_END = re.compile(r"\\end\s*\{(?:verbatim|lstlisting|minted)\*?\}")
    _TEX_INLINE_PAREN = re.compile(r"\\\((?:\\.ert{}[^\\])*?\\\)")

    def __init__(
        self,
        document: QTextDocument,
        lang: str = "plain",
        dark: bool = True,
        *,
        theme: str | None = None,
    ):
        super().__init__(document)
        self._lang = lang
        self._theme_name, self._dark, p = _resolve_editor_theme(
            theme if theme is not None else dark
        )
        self._palette_sig: tuple[str, ...] = ()
        self._rules: list[tuple[re.Pattern[str], QTextCharFormat, int]] = []
        self._code_fmt = QTextCharFormat()
        self._math_fmt = QTextCharFormat()
        self._comment_fmt = QTextCharFormat()
        self._keyword_fmt = QTextCharFormat()
        self._rebuild_rules(p)

    def set_config(
        self, lang: str, dark: bool | str, *, theme: str | None = None
    ) -> None:
        theme_name, is_dark, p = _resolve_editor_theme(
            theme if theme is not None else dark
        )
        sig = tuple(p[k] for k in _SYNTAX_SIG_KEYS)
        if lang != self._lang or theme_name != self._theme_name or sig != self._palette_sig:
            self._lang = lang
            self._theme_name = theme_name
            self._dark = is_dark
            self._rebuild_rules(p)
            self.rehighlight()

    def _rebuild_rules(self, palette: dict[str, str] | None = None) -> None:
        p = palette if palette is not None else _resolve_editor_theme(self._theme_name)[2]
        self._palette_sig = tuple(p[k] for k in _SYNTAX_SIG_KEYS)
        self._rules = []
        self._code_fmt = _make_format(p["code"], bg=p["current_line"])
        self._math_fmt = _make_format(p["math"])
        self._comment_fmt = _make_format(p["comment"], italic=True)
        self._keyword_fmt = _make_format(p["keyword"], bold=True)

        if self._lang == "markdown":
            self._rules = [
                (re.compile(r"^\s*(?:[-*_]\s*){3,}$"), _make_format(p["brace"]), 0),
                (re.compile(r"^\s*>.*$"), _make_format(p["muted"], italic=True), 0),
                (re.compile(r"^\s*(?:[-*+]|\d+\.)\s+"), self._keyword_fmt, 0),
                (re.compile(r"^\s*[-*+]\s+(\[ \])"), _make_format(p["accent"], bold=True), 1),
                (re.compile(r"^\s*[-*+]\s+(\[[xX]\])"), _make_format(p["code"], bold=True), 1),
                (re.compile(r"^#{1,6}\s.*$"), _make_format(p["heading"], bold=True), 0),
                (re.compile(r"!?\[[^\]]*\]\([^)]+\)"), _make_format(p["link"]), 0),
                (re.compile(r"~~[^~\n]+~~"), _make_format(p["strike"], strike=True), 0),
                (
                    re.compile(r"\*\*(?!\s)[^*\n]+(?<!\s)\*\*|__(?!\s)[^_\n]+(?<!\s)__"),
                    _make_format(p["bold"], bold=True),
                    0,
                ),
                (
                    re.compile(r"\*\*\*(?!\s)[^*\n]+(?<!\s)\*\*\*|___(?!\s)[^_\n]+(?<!\s)___"),
                    _make_format(p["bold"], bold=True, italic=True),
                    0,
                ),
                (
                    re.compile(
                        r"(?<!\*)\*(?!\s)[^*\n]+(?<!\s)\*(?!\*)"
                        r"|(?<!\w)_(?!\s)[^_\n]+(?<!\s)_(?!\w)"
                    ),
                    _make_format(p["italic"], italic=True),
                    0,
                ),
            ]
            self._md_comment_rx = re.compile(r"<!--.*?-->")
        elif self._lang == "latex":
            self._rules = [
                (re.compile(r"\\[A-Za-z@]+\*?"), _make_format(p["command"]), 0), (re.compile(r"[{}[\]]"), _make_format(p["brace"]), 0),
                (
                    re.compile(
                        r"\\(?:part|chapter|section|subsection|subsubsection|paragraph|subparagraph)"
                        r"\*?(?:\s*\[[^\]]*\])?(?:\s*\{[^}]*\})?"
                    ),
                    _make_format(p["heading"], bold=True),
                    0,
                ),
                (
                    re.compile(
                        r"\\(?:cite[tp]?|citeauthor|citeyear|textcite|parencite|autocite"
                        r"|ref|eqref|pageref|autoref|cref|Cref|label|url|href)"
                        r"\*?(?:\s*\[[^\]]*\])?(?:\s*\{[^}]*\})?"
                    ),
                    _make_format(p["link"]),
                    0,
                ),
                (re.compile(r"\\(?:begin|end)\s*\{[^}]+\}"), self._keyword_fmt, 0),
            ]

    def _apply_span(self, text: str, start: int, end: int, fmt: QTextCharFormat) -> None:
        if end > start:
            u_start, u_len = utf16_span(text, start, end)
            if u_len > 0:
                self.setFormat(u_start, u_len, fmt)

    def _apply_rules(self, text: str) -> None:
        for pattern, fmt, group in self._rules:
            for match in pattern.finditer(text):
                self._apply_span(text, match.start(group), match.end(group), fmt)

    def highlightBlock(self, text: str) -> None:
        if self._lang == "plain":
            return

        prev = self.previousBlockState()

        if self._lang == "markdown":
            in_bt = prev == self._STATE_MD_FENCE_BT
            in_tilde = prev == self._STATE_MD_FENCE_TILDE
            fence_m = self._MD_FENCE.match(text)
            if fence_m:
                delim = fence_m.group(1)
                self.setFormat(0, utf16_len(text), self._code_fmt)
                if in_bt:
                    self.setCurrentBlockState(0 if delim == "```" else self._STATE_MD_FENCE_BT)
                elif in_tilde:
                    self.setCurrentBlockState(0 if delim == "~~~" else self._STATE_MD_FENCE_TILDE)
                else:
                    self.setCurrentBlockState(
                        self._STATE_MD_FENCE_BT if delim == "```" else self._STATE_MD_FENCE_TILDE
                    )
                return
            if in_bt or in_tilde:
                self.setFormat(0, utf16_len(text), self._code_fmt)
                self.setCurrentBlockState(prev)
                return

            self.setCurrentBlockState(0)
            self._apply_rules(text)

            code_spans = [m.span() for m in self._MD_INLINE_CODE.finditer(text)]
            for s, e in _scan_inline_dollar_math(text, code_spans, require_tight=True):
                self._apply_span(text, s, e, self._math_fmt)
            for s, e in code_spans:
                self._apply_span(text, s, e, self._code_fmt)
            for match in self._md_comment_rx.finditer(text):
                self._apply_span(text, match.start(), match.end(), self._comment_fmt)
            return

        if self._lang == "latex":
            if prev == self._STATE_TEX_VERBATIM:
                end_m = self._TEX_VERB_END.search(text)
                if end_m:
                    self._apply_span(text, 0, end_m.start(), self._code_fmt)
                    self._apply_span(text, end_m.start(), end_m.end(), self._keyword_fmt)
                    self.setCurrentBlockState(0)
                else:
                    self.setFormat(0, utf16_len(text), self._code_fmt)
                    self.setCurrentBlockState(self._STATE_TEX_VERBATIM)
                return

            verb_spans, comment_start = _scan_tex_verb_and_comment(text)
            code_part = text[:comment_start]

            beg_m = self._TEX_VERB_BEGIN.search(code_part)
            if beg_m and not _is_escaped(code_part, beg_m.start()):
                end_m = self._TEX_VERB_END.search(code_part, beg_m.end())
                self._apply_rules(code_part)
                if end_m:
                    self._apply_span(text, beg_m.end(), end_m.start(), self._code_fmt)
                    self._apply_span(text, end_m.start(), end_m.end(), self._keyword_fmt)
                    self.setCurrentBlockState(0)
                else:
                    self._apply_span(text, beg_m.end(), comment_start, self._code_fmt)
                    self.setCurrentBlockState(self._STATE_TEX_VERBATIM)
                if comment_start < len(text):
                    self._apply_span(text, comment_start, len(text), self._comment_fmt)
                return

            self._apply_rules(code_part)
            for s, e in verb_spans:
                self._apply_span(text, s, e, self._code_fmt)

            display_spans, next_state = _scan_tex_display_math(code_part, prev, verb_spans)
            skip_spans = sorted(verb_spans + display_spans)
            for s, e in _scan_inline_dollar_math(code_part, skip_spans, require_tight=False):
                self._apply_span(text, s, e, self._math_fmt)
            for m in self._TEX_INLINE_PAREN.finditer(code_part):
                if (
                    not _is_escaped(code_part, m.start())
                    and _in_spans(m.start(), skip_spans) < 0
                ):
                    self._apply_span(text, m.start(), m.end(), self._math_fmt)
            for s, e in display_spans:
                self._apply_span(text, s, e, self._math_fmt)

            if comment_start < len(text):
                self._apply_span(text, comment_start, len(text), self._comment_fmt)
            self.setCurrentBlockState(next_state)


# ---------------------------------------------------------------------------
# Hilo de compilación LaTeX y barra/panel plegable de registro
# ---------------------------------------------------------------------------

class _TexCompileWorker(QThread):
    progress = Signal(int, int, str)
    finishedResult = Signal(dict)

    def __init__(self, tex_path: Path, engine: str = "auto", parent: QWidget | None = None):
        super().__init__(parent)
        self._tex_path = tex_path
        self._engine = engine
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        if _compile_tex_file is None:
            self.finishedResult.emit(
                {
                    "ok": False,
                    "cancelled": False,
                    "pdf": "",
                    "engine": self._engine,
                    "log": "No se pudo importar compile_tex_file desde latex.py.",
                }
            )
            return
        try:
            res = _compile_tex_file(
                self._tex_path,
                preferred_engine=self._engine,
                emit_cb=lambda step, total, msg: self.progress.emit(step, total, msg),
                cancel_cb=lambda: self._cancelled,
            )
        except Exception as ex:
            res = {
                "ok": False,
                "cancelled": False,
                "pdf": "",
                "engine": self._engine,
                "log": f"Error durante la compilación: {ex}",
                "diagnostics": [],
            }
        self.finishedResult.emit(res)


class TexLogPanel(QWidget):
    """Barra de estado plegable (estilo web) con diagnósticos clicables y log crudo."""

    cancelRequested = Signal()
    openPdfRequested = Signal(str)
    diagnosticActivated = Signal(str, int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("logPanel")
        self._last_pdf = ""
        self._last_diagnostics: list[dict] = []
        self._state = "idle"
        self._theme: dict[str, str] = THEMES["dark"]

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 4, 10, 4)
        outer.setSpacing(6)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)

        self.status_dot = QLabel("●", self)
        self.status_dot.setFixedWidth(10)
        self.status_lbl = QLabel("Registro LaTeX", self)
        self.status_lbl.setMinimumWidth(60)

        self.btn_toggle_log = QPushButton("Ver registro", self)
        self.btn_toggle_log.setObjectName("ghostBtn")
        self.btn_open_pdf = QPushButton("Abrir PDF", self)
        self.btn_open_pdf.setObjectName("secondaryBtn")
        self.btn_open_pdf.setEnabled(False)
        self.btn_cancel = QPushButton("Cancelar", self)
        self.btn_cancel.setObjectName("secondaryBtn")
        self.btn_cancel.setEnabled(False)
        self.btn_close = QPushButton("✕", self)
        self.btn_close.setObjectName("ghostBtn")
        self.btn_close.setFixedWidth(24)
        self.btn_close.setToolTip("Ocultar barra de compilación")

        head.addWidget(self.status_dot)
        head.addWidget(self.status_lbl, 1)
        head.addWidget(self.btn_toggle_log)
        head.addWidget(self.btn_open_pdf)
        head.addWidget(self.btn_cancel)
        head.addWidget(self.btn_close)

        self.diag_list = QListWidget(self)
        self.diag_list.setObjectName("diagList")
        self.diag_list.setMaximumHeight(160)
        self.diag_list.setWordWrap(True)
        self.diag_list.setUniformItemSizes(False)
        self.diag_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.diag_list.setVisible(False)
        self.diag_list.itemClicked.connect(self._on_diag_item_clicked)

        self.log_view = QPlainTextEdit(self)
        self.log_view.setObjectName("logView")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(160)
        font = QFont(_mono_font_family(), 9)
        self.log_view.setFont(font)
        self.log_view.setVisible(False)

        outer.addLayout(head)
        outer.addWidget(self.diag_list)
        outer.addWidget(self.log_view)

        self.btn_toggle_log.clicked.connect(self._toggle_log_view)
        self.btn_cancel.clicked.connect(self.cancelRequested.emit)
        self.btn_open_pdf.clicked.connect(self._emit_open_pdf)
        self.btn_close.clicked.connect(lambda: self.setVisible(False))
        self.setVisible(False)
        self._apply_dot_color()

    def _is_dark_theme(self) -> bool:
        bg = (self._theme.get("bg") or "#111214").strip().lstrip("#")
        if len(bg) != 6:
            return True
        try:
            r, g, b = int(bg[0:2], 16), int(bg[2:4], 16), int(bg[4:6], 16)
        except ValueError:
            return True
        return (r * 299 + g * 587 + b * 114) / 1000 < 140

    def _populate_diagnostics(self, diagnostics: list[dict]) -> None:
        from PySide6.QtGui import QColor

        self._last_diagnostics = list(diagnostics)
        self.diag_list.clear()
        if not diagnostics:
            self.diag_list.setVisible(False)
            return
        dark = self._is_dark_theme()
        err_col = QColor("#F07171" if dark else "#B42318")
        warn_col = QColor("#E8A838" if dark else "#9A6700")
        for d in diagnostics:
            sev = str(d.get("severity") or "error")
            fpath = str(d.get("file") or "")
            raw_line = d.get("line")
            line_no = int(raw_line) if isinstance(raw_line, int) and raw_line > 0 else 0
            title = str(d.get("title") or "Error de compilación")
            hint = str(d.get("hint") or "")
            orig = str(d.get("message") or "")

            if fpath and line_no:
                loc = f"{Path(fpath).name}:{line_no}"
            elif line_no:
                loc = f"Línea {line_no}"
            elif fpath:
                loc = Path(fpath).name
            else:
                loc = ""
            badge = "Error" if sev == "error" else "Aviso"
            head = f"[{badge}] {loc} — {title}" if loc else f"[{badge}] {title}"
            display = f"{head}\n   → {hint}" if hint else head

            item = QListWidgetItem(display)
            item.setData(Qt.ItemDataRole.UserRole, (fpath, line_no))
            item.setForeground(err_col if sev == "error" else warn_col)
            tip_parts = [head]
            if orig:
                tip_parts.append(f"TeX: {orig}")
            if line_no:
                tip_parts.append("Haz clic para saltar a esta línea.")
            item.setToolTip("\n".join(tip_parts))
            self.diag_list.addItem(item)
        self.diag_list.setVisible(True)

    def _on_diag_item_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if not data:
            return
        fpath, line_no = data
        if isinstance(line_no, int) and line_no > 0:
            self.diagnosticActivated.emit(str(fpath or ""), line_no)

    def set_theme(self, p: dict[str, str]) -> None:
        self._theme = p
        self._apply_dot_color()
        if self._last_diagnostics:
            self._populate_diagnostics(self._last_diagnostics)

    def _apply_dot_color(self) -> None:
        color_map = {
            "ok": self._theme["success"],
            "error": self._theme["accent"],
            "running": self._theme["accent"],
            "idle": self._theme["muted"],
        }
        color = color_map.get(self._state, self._theme["muted"])
        self.status_dot.setStyleSheet(
            f"color: {color}; font-size: 9px; background: transparent; border: none;"
        )

    def _set_log_expanded(self, expanded: bool) -> None:
        self.log_view.setVisible(expanded)
        self.btn_toggle_log.setText("Ocultar registro" if expanded else "Ver registro")

    def _toggle_log_view(self) -> None:
        self._set_log_expanded(not self.log_view.isVisible())

    def _emit_open_pdf(self) -> None:
        if self._last_pdf:
            self.openPdfRequested.emit(self._last_pdf)

    def set_running(self, message: str) -> None:
        self.setVisible(True)
        self._state = "running"
        self.status_lbl.setText(message)
        self._populate_diagnostics([])
        self.btn_cancel.setEnabled(True)
        self.btn_open_pdf.setEnabled(False)
        self._apply_dot_color()

    def append_line(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def set_result(
        self,
        *,
        ok: bool,
        status: str,
        log: str,
        pdf_path: str = "",
        expand_log: bool | None = None,
        diagnostics: list[dict] | None = None,
    ) -> None:
        self.setVisible(True)
        self._state = "ok" if ok else "error"
        self.status_lbl.setText(status)
        self.btn_cancel.setEnabled(False)
        self._last_pdf = pdf_path if ok and pdf_path else ""
        self.btn_open_pdf.setEnabled(bool(self._last_pdf))
        diag_list = list(diagnostics or [])
        self._populate_diagnostics(diag_list)
        if log:
            self.log_view.setPlainText(log)
        if expand_log is None:
            show_log = (not ok) and not diag_list
        else:
            show_log = expand_log
        self._set_log_expanded(show_log)
        self._apply_dot_color()


# ---------------------------------------------------------------------------
# Editor con números de línea, sangría, autocompletado y atajos Overleaf
# ---------------------------------------------------------------------------

class _LineNumberArea(QWidget):
    def __init__(self, editor: CodeEditor):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event) -> None:
        self._editor.paint_line_numbers(event)


class CodeEditor(QPlainTextEdit):
    requestCompletion = Signal(bool)  # manual=True en Ctrl+Space
    compileRequested = Signal()
    boldRequested = Signal()
    italicRequested = Signal()
    gotoLineRequested = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        dark: bool = True,
        theme: str | None = None,
        tab_width: int = 4,
    ):
        super().__init__(parent)
        self._theme_name, self._dark, self._theme_dict = _resolve_editor_theme(
            theme if theme is not None else dark
        )
        self._tab_width = tab_width
        self._base_point_size = 11
        self._language = "plain"

        font = QFont(_mono_font_family(), self._base_point_size)
        self.setFont(font)
        self._update_tab_stop()
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WordWrap)

        self._gutter = _LineNumberArea(self)
        self.highlighter = LightHighlighter(self.document(), lang="plain", dark=dark)

        self._completer_model = QStringListModel(LATEX_COMPLETIONS, self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.activated.connect(self._insert_completion)

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._highlight_current_line)

        self._update_gutter_width(0)
        self.set_theme(dark)

    def set_language(self, lang: str) -> None:
        self._language = lang

    def _update_tab_stop(self) -> None:
        self.setTabStopDistance(
            self.fontMetrics().horizontalAdvance(" ") * self._tab_width
        )

    def set_theme(self, theme: bool | str) -> None:
        self._theme_name, self._dark, p = _resolve_editor_theme(theme)
        self._theme_dict = p
        self.setStyleSheet(
            f"QPlainTextEdit {{"
            f"  background-color: {p['bg']};"
            f"  color: {p['fg']};"
            f"  selection-background-color: {p['selection_bg']};"
            f"  selection-color: {p['selection_fg']};"
            f"  border: none;"
            f"  padding: 6px 8px;"
            f"}}"
        )
        self._completer.popup().setStyleSheet(
            f"QListView {{"
            f"  background-color: {p['gutter_bg']};"
            f"  color: {p['fg']};"
            f"  border: 1px solid {p['border']};"
            f"  selection-background-color: {p['selection_bg']};"
            f"  selection-color: {p['selection_fg']};"
            f"  outline: 0;"
            f"}}"
        )
        self.highlighter.set_config(self.highlighter._lang, self._theme_name)
        self._highlight_current_line()
        self._gutter.update()

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 22 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self, _block_count: int) -> None:
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_gutter(self, rect: QRect, dy: int) -> None:
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width(0)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._gutter.setGeometry(
            QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height())
        )

    def paint_line_numbers(self, event) -> None:
        p = self._theme_dict
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(p["gutter_bg"]))

        # Borde derecho fino (1px) entre números de línea y código
        painter.setPen(QColor(p["border"]))
        edge_x = self._gutter.width() - 1
        painter.drawLine(edge_x, event.rect().top(), edge_x, event.rect().bottom())

        block = self.firstVisibleBlock()
        block_num = block.blockNumber()
        top = round(
            self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        )
        bottom = top + round(self.blockBoundingRect(block).height())
        current_num = self.textCursor().blockNumber()
        line_h = self.fontMetrics().height()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                color = p["gutter_active"] if block_num == current_num else p["gutter_fg"]
                painter.setPen(QColor(color))
                painter.drawText(
                    0,
                    top,
                    self._gutter.width() - 10,
                    line_h,
                    Qt.AlignmentFlag.AlignRight,
                    str(block_num + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_num += 1

    def _highlight_current_line(self) -> None:
        p = self._theme_dict
        sel = QTextEdit.ExtraSelection()
        sel.format.setBackground(QColor(p["current_line"]))
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])
        self._gutter.update()

    def set_font_size(self, point_size: int) -> None:
        clamped = max(7, min(32, point_size))
        f = self.font()
        f.setPointSize(clamped)
        self.setFont(f)
        self._update_tab_stop()
        self._update_gutter_width(0)

    def adjust_zoom(self, delta: int) -> None:
        self.set_font_size(self.font().pointSize() + delta)

    def reset_zoom(self) -> None:
        self.set_font_size(self._base_point_size)

    # ------------------------------------------------------------------
    # Autocompletado LaTeX
    # ------------------------------------------------------------------

    def _latex_prefix_under_cursor(self) -> str:
        cur = self.textCursor()
        line = cur.block().text()[: cur.positionInBlock()]
        m = re.search(r"\\[A-Za-z@*]*$", line)
        return m.group(0) if m else ""

    def show_latex_completions(self, *, manual: bool = False) -> None:
        prefix = self._latex_prefix_under_cursor()
        if not manual and (self._language != "latex" or len(prefix) < 2):
            self._completer.popup().hide()
            return
        self._completer.setCompletionPrefix(prefix)
        if self._completer.completionCount() == 0:
            self._completer.popup().hide()
            return
        popup = self._completer.popup()
        popup.setCurrentIndex(self._completer.completionModel().index(0, 0))
        cr = self.cursorRect()
        cr.setWidth(
            popup.sizeHintForColumn(0)
            + popup.verticalScrollBar().sizeHint().width()
            + 24
        )
        self._completer.complete(cr)

    def _insert_completion(self, completion) -> None:
        if isinstance(completion, QModelIndex):
            completion = completion.data()
        text = str(completion or "")
        if not text:
            return
        prefix = self._latex_prefix_under_cursor()
        cur = self.textCursor()
        cur.beginEditBlock()
        if prefix:
            cur.movePosition(
                QTextCursor.MoveOperation.Left,
                QTextCursor.MoveMode.KeepAnchor,
                utf16_len(prefix),
            )
            cur.removeSelectedText()
        cur.insertText(text)
        brace_idx = text.find("{}")
        if brace_idx != -1:
            back = utf16_len(text[brace_idx + 1 :])
            cur.movePosition(
                QTextCursor.MoveOperation.Left,
                QTextCursor.MoveMode.MoveAnchor,
                back,
            )
        cur.endEditBlock()
        self.setTextCursor(cur)

    # ------------------------------------------------------------------
    # Edición (indentar, comentar, envolver, ir a línea)
    # ------------------------------------------------------------------

    def _indent_selection(self, dedent: bool) -> None:
        spaces = " " * self._tab_width
        cursor = self.textCursor()
        if not cursor.hasSelection() and not dedent:
            cursor.insertText(spaces)
            return

        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        doc = self.document()
        first_block = doc.findBlock(start).blockNumber()
        last_block = doc.findBlock(max(start, end - 1)).blockNumber()

        cursor.beginEditBlock()
        for num in range(first_block, last_block + 1):
            blk = doc.findBlockByNumber(num)
            bc = QTextCursor(blk)
            if dedent:
                txt = blk.text()
                remove = min(self._tab_width, len(txt) - len(txt.lstrip(" ")))
                if remove > 0:
                    bc.movePosition(
                        QTextCursor.MoveOperation.Right,
                        QTextCursor.MoveMode.KeepAnchor,
                        remove,
                    )
                    bc.removeSelectedText()
                elif txt.startswith("\t"):
                    bc.deleteChar()
            else:
                bc.insertText(spaces)
        cursor.endEditBlock()

    def toggle_comment(self) -> None:
        cur = self.textCursor()
        doc = self.document()
        start = cur.selectionStart()
        end = cur.selectionEnd()
        first_num = doc.findBlock(start).blockNumber()
        last_num = (
            doc.findBlock(max(start, end - 1)).blockNumber()
            if cur.hasSelection()
            else first_num
        )
        old_lines = [doc.findBlockByNumber(n).text() for n in range(first_num, last_num + 1)]
        new_lines = _toggle_comment_lines(old_lines, self._language)

        cur.beginEditBlock()
        for n, new_txt in zip(range(first_num, last_num + 1), new_lines):
            blk = doc.findBlockByNumber(n)
            bc = QTextCursor(blk)
            bc.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            bc.insertText(new_txt)
        cur.endEditBlock()

    def wrap_selection(self, prefix: str, suffix: str) -> None:
        cur = self.textCursor()
        cur.beginEditBlock()
        if cur.hasSelection():
            selected = cur.selectedText()
            if (
                len(selected) >= len(prefix) + len(suffix)
                and selected.startswith(prefix)
                and selected.endswith(suffix)
            ):
                inner = selected[len(prefix) : len(selected) - len(suffix)]
                start_pos = cur.selectionStart()
                cur.insertText(inner)
                cur.setPosition(start_pos)
                cur.setPosition(
                    start_pos + utf16_len(inner), QTextCursor.MoveMode.KeepAnchor
                )
            else:
                start_pos = cur.selectionStart()
                cur.insertText(f"{prefix}{selected}{suffix}")
                p_len = utf16_len(prefix)
                cur.setPosition(start_pos + p_len)
                cur.setPosition(
                    start_pos + p_len + utf16_len(selected),
                    QTextCursor.MoveMode.KeepAnchor,
                )
        else:
            pos = cur.position()
            cur.insertText(f"{prefix}{suffix}")
            cur.setPosition(pos + utf16_len(prefix))
        cur.endEditBlock()
        self.setTextCursor(cur)
        self.setFocus()

    def goto_line(self, line_number: int) -> None:
        target = max(1, min(self.blockCount(), line_number))
        blk = self.document().findBlockByNumber(target - 1)
        cur = QTextCursor(blk)
        self.setTextCursor(cur)
        self.centerCursor()
        self.setFocus()

    # ------------------------------------------------------------------
    # Eventos de teclado (intercepta ShortcutOverride antes de QShortcut)
    # ------------------------------------------------------------------

    def _is_editor_shortcut(self, ev) -> bool:
        key = ev.key()
        mods = ev.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        meta = bool(mods & Qt.KeyboardModifier.MetaModifier)
        if key == Qt.Key.Key_F5 and not (ctrl or shift or alt or meta):
            return True
        if not ctrl or alt or meta:
            return False
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Slash):
            return True
        if shift and key in (Qt.Key.Key_7, Qt.Key.Key_L):
            return True
        if ev.text() == "/":
            return True
        if not shift and key in (Qt.Key.Key_B, Qt.Key.Key_I):
            return True
        return False

    def event(self, ev) -> bool:
        if ev.type() == QEvent.Type.ShortcutOverride and self._is_editor_shortcut(ev):
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()
        text = event.text()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        meta = bool(mods & Qt.KeyboardModifier.MetaModifier)

        # Dejar que QCompleter maneje Enter/Tab/Esc cuando está visible (salvo Ctrl+...)
        if self._completer.popup().isVisible() and not ctrl:
            if key in (
                Qt.Key.Key_Enter,
                Qt.Key.Key_Return,
                Qt.Key.Key_Escape,
                Qt.Key.Key_Tab,
                Qt.Key.Key_Backtab,
            ):
                event.ignore()
                return

        # Atajos Overleaf / LaTeX manejados directamente (sin ambigüedad de QShortcut)
        if key == Qt.Key.Key_F5 and not (ctrl or shift or alt or meta):
            self._completer.popup().hide()
            self.compileRequested.emit()
            return
        if ctrl and not alt and not meta:
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._completer.popup().hide()
                self.compileRequested.emit()
                return
            if key == Qt.Key.Key_Space:
                self.requestCompletion.emit(True)
                return
            if key == Qt.Key.Key_Slash or (shift and key == Qt.Key.Key_7) or text == "/":
                self.toggle_comment()
                return
            if not shift and key == Qt.Key.Key_B:
                self.boldRequested.emit()
                return
            if not shift and key == Qt.Key.Key_I:
                self.italicRequested.emit()
                return
            if shift and key == Qt.Key.Key_L:
                self.gotoLineRequested.emit()
                return

        # Sangría
        if key == Qt.Key.Key_Tab and not (ctrl or alt or meta):
            self._indent_selection(dedent=False)
            return
        if key == Qt.Key.Key_Backtab:
            self._indent_selection(dedent=True)
            return

        # Autocierre y salto de cierre en modo LaTeX
        if self._language == "latex" and not (ctrl or alt or meta):
            cur = self.textCursor()
            doc = self.document()
            next_char = (
                doc.characterAt(cur.position()) if cur.position() < doc.characterCount() else ""
            )
            if key == Qt.Key.Key_Backspace and not cur.hasSelection():
                pos = cur.position()
                if pos > 0:
                    prev_char = doc.characterAt(pos - 1)
                    if prev_char in _PAIR_CHARS and next_char == _PAIR_CHARS[prev_char]:
                        cur.beginEditBlock()
                        cur.deleteChar()
                        cur.deletePreviousChar()
                        cur.endEditBlock()
                        return
            if text in _CLOSE_CHARS and not cur.hasSelection() and next_char == text:
                cur.movePosition(QTextCursor.MoveOperation.Right)
                self.setTextCursor(cur)
                return
            if text in _PAIR_CHARS:
                closing = _PAIR_CHARS[text]
                if cur.hasSelection():
                    self.wrap_selection(text, closing)
                    return
                cur.insertText(text + closing)
                cur.movePosition(QTextCursor.MoveOperation.Left)
                self.setTextCursor(cur)
                return

        # Salto de línea con sangría automática y cierre de \begin{env}
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (ctrl or shift or alt or meta):
            cur = self.textCursor()
            blk = cur.block()
            line = blk.text()
            leading = line[: len(line) - len(line.lstrip(" \t"))]
            env_match = (
                _BEGIN_ENV_RE.match(line)
                if self._language == "latex" and cur.positionInBlock() == len(line)
                else None
            )
            super().keyPressEvent(event)
            if env_match:
                env_name = env_match.group(1)
                end_tag = f"\\end{{{env_name}}}"
                next_blk = self.textCursor().block().next()
                next_txt = next_blk.text().strip() if next_blk.isValid() else ""
                if next_txt != end_tag:
                    indent = " " * self._tab_width
                    c = self.textCursor()
                    c.beginEditBlock()
                    c.insertText(f"{leading}{indent}\n{leading}{end_tag}")
                    c.movePosition(QTextCursor.MoveOperation.Up)
                    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    c.endEditBlock()
                    self.setTextCursor(c)
                    return
            if leading:
                self.textCursor().insertText(leading)
            return

        super().keyPressEvent(event)

        # Sugerencias automáticas al escribir comandos LaTeX
        if self._language == "latex" and text and (text.isalpha() or text in ("\\", "*")):
            self.requestCompletion.emit(False)
        elif self._completer.popup().isVisible():
            self.requestCompletion.emit(False)

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = 1 if event.angleDelta().y() > 0 else -1
            self.adjust_zoom(delta)
            event.accept()
            return
        super().wheelEvent(event)


# ---------------------------------------------------------------------------
# Barra desplegable de buscar y reemplazar
# ---------------------------------------------------------------------------

class FindReplaceBar(QWidget):
    def __init__(self, editor: CodeEditor, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("findBar")
        self._editor = editor

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 6)
        outer.setSpacing(6)

        row_find = QHBoxLayout()
        row_find.setSpacing(6)
        self.find_input = QLineEdit(self)
        self.find_input.setPlaceholderText("Buscar…")
        self.case_box = QCheckBox("Aa", self)
        self.case_box.setToolTip("Distinguir mayúsculas y minúsculas")
        self.btn_prev = QPushButton("↑", self)
        self.btn_prev.setObjectName("secondaryBtn")
        self.btn_prev.setFixedWidth(28)
        self.btn_prev.setToolTip("Anterior (Shift+Enter)")
        self.btn_next = QPushButton("↓", self)
        self.btn_next.setObjectName("secondaryBtn")
        self.btn_next.setFixedWidth(28)
        self.btn_next.setToolTip("Siguiente (Enter)")
        self.status_lbl = QLabel("", self)
        self.btn_close = QPushButton("✕", self)
        self.btn_close.setObjectName("ghostBtn")
        self.btn_close.setFixedWidth(24)
        self.btn_close.setToolTip("Cerrar (Esc)")

        row_find.addWidget(self.find_input, 1)
        row_find.addWidget(self.case_box)
        row_find.addWidget(self.btn_prev)
        row_find.addWidget(self.btn_next)
        row_find.addWidget(self.status_lbl)
        row_find.addWidget(self.btn_close)

        self._replace_row = QWidget(self)
        row_rep = QHBoxLayout(self._replace_row)
        row_rep.setContentsMargins(0, 0, 0, 0)
        row_rep.setSpacing(6)
        self.replace_input = QLineEdit(self._replace_row)
        self.replace_input.setPlaceholderText("Reemplazar con…")
        self.btn_replace = QPushButton("Reemplazar", self._replace_row)
        self.btn_replace.setObjectName("secondaryBtn")
        self.btn_replace_all = QPushButton("Reemplazar todo", self._replace_row)
        self.btn_replace_all.setObjectName("secondaryBtn")
        row_rep.addWidget(self.replace_input, 1)
        row_rep.addWidget(self.btn_replace)
        row_rep.addWidget(self.btn_replace_all)

        outer.addLayout(row_find)
        outer.addWidget(self._replace_row)

        self.btn_next.clicked.connect(lambda: self.find(backward=False))
        self.btn_prev.clicked.connect(lambda: self.find(backward=True))
        self.btn_close.clicked.connect(self.dismiss)
        self.btn_replace.clicked.connect(self.replace_one)
        self.btn_replace_all.clicked.connect(self.replace_all)
        self.find_input.returnPressed.connect(self._on_find_return)
        self.replace_input.returnPressed.connect(self.replace_one)
        self.setVisible(False)

    def _flags(self, backward: bool = False) -> QTextDocument.FindFlag:
        flags = QTextDocument.FindFlag(0)
        if self.case_box.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if backward:
            flags |= QTextDocument.FindFlag.FindBackward
        return flags

    def _on_find_return(self) -> None:
        backward = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        self.find(backward=backward)

    def open_bar(self, *, show_replace: bool = False) -> None:
        selected = self._editor.textCursor().selectedText().replace("\u2029", " ")
        if selected and len(selected) <= 120:
            self.find_input.setText(selected)
        self._replace_row.setVisible(show_replace)
        self.status_lbl.setText("")
        self.setVisible(True)
        self.find_input.setFocus()
        self.find_input.selectAll()

    def dismiss(self) -> None:
        self.setVisible(False)
        self._editor.setFocus()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            return
        super().keyPressEvent(event)

    def find(self, *, backward: bool = False) -> bool:
        needle = self.find_input.text()
        if not needle:
            self.status_lbl.setText("")
            return False

        flags = self._flags(backward=backward)
        if self._editor.find(needle, flags):
            self.status_lbl.setText("")
            return True

        cur = self._editor.textCursor()
        cur.movePosition(
            QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start
        )
        self._editor.setTextCursor(cur)
        if self._editor.find(needle, flags):
            self.status_lbl.setText("↺")
            return True

        self.status_lbl.setText("Sin resultados")
        return False

    def replace_one(self) -> None:
        needle = self.find_input.text()
        if not needle:
            return
        cur = self._editor.textCursor()
        sel = cur.selectedText().replace("\u2029", "\n")
        matches = (
            sel == needle if self.case_box.isChecked() else sel.lower() == needle.lower()
        )
        if matches:
            cur.insertText(self.replace_input.text())
        self.find(backward=False)

    def replace_all(self) -> None:
        needle = self.find_input.text()
        if not needle:
            return
        replacement = self.replace_input.text()
        flags = self._flags(backward=False)
        doc = self._editor.document()

        count = 0
        edit_cur = QTextCursor(doc)
        edit_cur.beginEditBlock()
        search_cur = QTextCursor(doc)
        search_cur.movePosition(QTextCursor.MoveOperation.Start)
        while True:
            found = doc.find(needle, search_cur, flags)
            if found.isNull():
                break
            found.insertText(replacement)
            search_cur = found
            count += 1
        edit_cur.endEditBlock()

        self.status_lbl.setText(f"{count} reemplazos" if count != 1 else "1 reemplazo")


# ---------------------------------------------------------------------------
# Widget reutilizable para incrustar en ArfeX (pestaña, panel o ventana)
# ---------------------------------------------------------------------------

class TextEditorWidget(QWidget):
    fileChanged = Signal(str)
    dirtyChanged = Signal(bool)
    saved = Signal(str)
    compiledPdf = Signal(str)
    themeChanged = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        dark: bool = True,
        theme: str | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("arfexEditorRoot")
        _load_arfex_fonts()

        self._theme_name, self._dark, _ = _resolve_editor_theme(
            theme if theme is not None else dark
        )
        self._current_path: Path | None = None
        self._suggested_save_path: Path | None = None
        self._encoding = "utf-8"
        self._newline = "\n"
        self._language = "plain"
        self._manual_language = False
        self._side_mode = "pdf"
        self._last_compile_engine = "auto"
        self._compile_worker: _TexCompileWorker | None = None
        self._settings = QSettings("ArfeX", "Editor")

        # Editor principal
        self.editor = CodeEditor(self, dark=self._dark, theme=self._theme_name)

        # Panel lateral conmutado (PDF / Markdown)
        self.side_panel = QWidget(self)
        self.side_panel.setObjectName("sidePanel")
        side_lay = QVBoxLayout(self.side_panel)
        side_lay.setContentsMargins(0, 0, 0, 0)
        side_lay.setSpacing(0)

        self.pdf_preview = PdfPreviewPane(self.side_panel)

        md_container = QWidget(self.side_panel)
        md_lay = QVBoxLayout(md_container)
        md_lay.setContentsMargins(0, 0, 0, 0)
        md_lay.setSpacing(0)
        md_header = QWidget(md_container)
        md_header.setObjectName("paneHeader")
        md_head_lay = QHBoxLayout(md_header)
        md_head_lay.setContentsMargins(10, 6, 10, 6)
        md_head_lay.addWidget(QLabel("Vista previa Markdown", md_header), 1)
        self.preview = QTextBrowser(md_container)
        self.preview.setObjectName("mdPreview")
        self.preview.setOpenExternalLinks(True)
        md_lay.addWidget(md_header)
        md_lay.addWidget(self.preview, 1)

        self.side_stack = QStackedWidget(self.side_panel)
        self.side_stack.addWidget(self.pdf_preview)   # índice 0: PDF
        self.side_stack.addWidget(md_container)       # índice 1: MD
        side_lay.addWidget(self.side_stack, 1)
        self.side_panel.setVisible(False)

        self.find_bar = FindReplaceBar(self.editor, self)
        self.log_panel = TexLogPanel(self)

        # Temporizadores (vista previa MD y auto-compilación LaTeX)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(180)
        self._preview_timer.timeout.connect(self._render_preview)

        self._auto_compile_timer = QTimer(self)
        self._auto_compile_timer.setSingleShot(True)
        self._auto_compile_timer.setInterval(1500)
        self._auto_compile_timer.timeout.connect(self._maybe_auto_compile)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.setObjectName("editorSplitter")
        self.splitter.setHandleWidth(1)
        self.splitter.addWidget(self.editor)
        self.splitter.addWidget(self.side_panel)
        self.splitter.setSizes([600, 440])

        self._build_toolbar()
        self._build_status_row()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(self.find_bar)
        layout.addWidget(self.log_panel)
        layout.addWidget(self._status_bar)

        self._bind_signals()
        self._bind_shortcuts()
        self.set_theme(self._theme_name)
        self._sync_language_ui()
        self._sync_side_buttons()
        self._update_status()

    @property
    def current_path(self) -> Path | None:
        return self._current_path

    @property
    def is_dirty(self) -> bool:
        return self.editor.document().isModified()

    # ------------------------------------------------------------------
    # Construcción de barras
    # ------------------------------------------------------------------

    def _build_toolbar(self) -> None:
        self.toolbar = QToolBar("Editor", self)
        self.toolbar.setObjectName("editorToolbar")
        self.toolbar.setMovable(False)

        self.act_new = QAction("Nuevo", self)
        self.act_new.setToolTip("Nuevo documento (Ctrl+N)")
        self.act_open = QAction("Abrir", self)
        self.act_open.setToolTip("Abrir archivo (Ctrl+O)")
        self.act_save = QAction("Guardar", self)
        self.act_save.setToolTip("Guardar (Ctrl+S)")
        self.act_save_as = QAction("Guardar como", self)
        self.act_save_as.setToolTip("Guardar como (Ctrl+Shift+S)")
        self.act_find = QAction("Buscar", self)
        self.act_find.setToolTip("Buscar (Ctrl+F) · Reemplazar (Ctrl+R)")
        self.act_wrap = QAction("Ajustar", self)
        self.act_wrap.setCheckable(True)
        self.act_wrap.setChecked(True)
        self.act_wrap.setToolTip("Ajustar línea al ancho del editor")

        # Acción mantenida por compatibilidad con Ctrl+Shift+M y llamadores externos
        self.act_preview = QAction("Vista previa MD", self)
        self.act_preview.setCheckable(True)
        self.act_preview.setToolTip("Mostrar/ocultar vista previa Markdown (Ctrl+Shift+M)")
        self.addAction(self.act_preview)

        _nxt_label = _arfex_theme_label(_next_arfex_theme(self._theme_name))
        self.act_theme = QAction(_nxt_label, self)
        self.act_theme.setToolTip(f"Cambiar a tema {_nxt_label}")

        for act in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            self.toolbar.addAction(act)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_find)
        self.toolbar.addAction(self.act_wrap)

        # Menú LaTeX
        self.latex_btn = QToolButton(self.toolbar)
        self.latex_btn.setText("LaTeX")
        self.latex_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.latex_menu = QMenu(self.latex_btn)

        a_compile = self.latex_menu.addAction("Compilar .tex\tCtrl+Enter / F5")
        a_compile.triggered.connect(lambda _c=False: self.compile_tex())
        a_log = self.latex_menu.addAction("Mostrar / ocultar registro")
        a_log.triggered.connect(lambda: self.log_panel.setVisible(not self.log_panel.isVisible()))
        self.latex_menu.addSeparator()
        a_comp = self.latex_menu.addAction("Autocompletar\tCtrl+Space")
        a_comp.triggered.connect(lambda: self._show_completions(manual=True))
        a_comment = self.latex_menu.addAction("Comentar / descomentar\tCtrl+/")
        a_comment.triggered.connect(self.editor.toggle_comment)
        a_bold = self.latex_menu.addAction("Negrita\tCtrl+B")
        a_bold.triggered.connect(self.wrap_bold)
        a_italic = self.latex_menu.addAction("Cursiva\tCtrl+I")
        a_italic.triggered.connect(self.wrap_italic)
        a_goto = self.latex_menu.addAction("Ir a línea…\tCtrl+Shift+L")
        a_goto.triggered.connect(self.goto_line_dialog)
        self.latex_menu.addSeparator()
        a_tpl = self.latex_menu.addAction("Insertar plantilla de artículo")
        a_tpl.triggered.connect(
            lambda: self.insert_snippet(_ARTICLE_TEMPLATE, ensure_blank_line=False)
        )

        env_menu = self.latex_menu.addMenu("Insertar entorno")
        for env_name in ("equation", "align", "itemize", "enumerate", "figure", "table"):
            act_env = env_menu.addAction(env_name)
            act_env.triggered.connect(lambda _c=False, e=env_name: self._insert_env(e))

        self.latex_btn.setMenu(self.latex_menu)
        self.toolbar.addWidget(self.latex_btn)

        # Espaciador flexible para empujar controles de compilación y vista a la derecha
        spacer = QWidget(self.toolbar)
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.toolbar.addWidget(spacer)

        # Motor LaTeX, Auto-compilar y botón primario Compilar
        self._build_engine_selector()

        self.btn_autocompile = QPushButton("Auto-compilar", self.toolbar)
        self.btn_autocompile.setObjectName("pillBtn")
        self.btn_autocompile.setCheckable(True)
        self.btn_autocompile.setChecked(
            _as_bool(self._settings.value("latex/auto_compile", False))
        )
        self.btn_autocompile.setToolTip(
            "Compilar automáticamente al editar archivos .tex guardados (1.5 s)"
        )
        self.toolbar.addWidget(self.btn_autocompile)

        self.btn_compile = QPushButton("Compilar (F5)", self.toolbar)
        self.btn_compile.setObjectName("primaryBtn")
        self.btn_compile.setToolTip("Compilar documento LaTeX (Ctrl+Enter / F5)")
        self.toolbar.addWidget(self.btn_compile)

        self.toolbar.addSeparator()

        # Pills de vista lateral (PDF / MD)
        self.btn_mode_pdf = QPushButton("PDF", self.toolbar)
        self.btn_mode_pdf.setObjectName("pillBtn")
        self.btn_mode_pdf.setCheckable(True)
        self.btn_mode_pdf.setToolTip("Mostrar / ocultar vista previa PDF")
        self.toolbar.addWidget(self.btn_mode_pdf)

        self.btn_mode_md = QPushButton("MD", self.toolbar)
        self.btn_mode_md.setObjectName("pillBtn")
        self.btn_mode_md.setCheckable(True)
        self.btn_mode_md.setToolTip("Mostrar / ocultar vista previa Markdown (Ctrl+Shift+M)")
        self.toolbar.addWidget(self.btn_mode_md)

        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_theme)

        self.act_new.triggered.connect(self.new_file)
        self.act_open.triggered.connect(lambda: self.open_file())
        self.act_save.triggered.connect(self.save_file)
        self.act_save_as.triggered.connect(self.save_file_as)
        self.act_find.triggered.connect(lambda: self.find_bar.open_bar(show_replace=False))
        self.act_wrap.toggled.connect(self._set_word_wrap)
        self.act_preview.toggled.connect(self._toggle_preview)
        self.act_theme.triggered.connect(self._cycle_theme)
        self.btn_compile.clicked.connect(lambda _c=False: self.compile_tex())
        self.btn_autocompile.toggled.connect(self._on_autocompile_toggled)
        self.btn_mode_pdf.clicked.connect(lambda _c=False: self._on_side_mode_clicked("pdf"))
        self.btn_mode_md.clicked.connect(lambda _c=False: self._on_side_mode_clicked("md"))

    def _build_engine_selector(self) -> None:
        self.engine_combo = QComboBox(self.toolbar)
        self.engine_combo.setToolTip("Motor LaTeX para compilar")
        self._populate_engines()
        self.engine_combo.currentIndexChanged.connect(self._on_engine_changed)
        self.toolbar.addWidget(self.engine_combo)

    def _populate_engines(self) -> None:
        self.engine_combo.blockSignals(True)
        self.engine_combo.clear()
        model = self.engine_combo.model()
        for label, key in TEX_ENGINES:
            if key == "auto":
                self.engine_combo.addItem(label, key)
                continue
            found = shutil.which(key) is not None
            display = label if found else f"{label} (no instalado)"
            self.engine_combo.addItem(display, key)
            if not found and hasattr(model, "item"):
                item = model.item(self.engine_combo.count() - 1)
                if item is not None:
                    item.setEnabled(False)

        custom = str(self._settings.value("latex/custom_bin", "") or "").strip()
        if custom and Path(custom).is_file():
            self.engine_combo.addItem(f"Personalizado: {Path(custom).name}", custom)
        self.engine_combo.addItem("Examinar ejecutable…", "__browse__")

        saved = str(self._settings.value("latex/engine", "auto") or "auto")
        idx = self.engine_combo.findData(saved)
        self.engine_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.engine_combo.blockSignals(False)

    def _on_engine_changed(self, _index: int) -> None:
        data = str(self.engine_combo.currentData() or "auto")
        if data == "__browse__":
            chosen, _ = QFileDialog.getOpenFileName(self, "Seleccionar ejecutable LaTeX")
            if chosen:
                self._settings.setValue("latex/custom_bin", chosen)
                self._settings.setValue("latex/engine", chosen)
            self._populate_engines()
            return
        self._settings.setValue("latex/engine", data)
        if self.btn_autocompile.isChecked() and self._can_auto_compile():
            self._auto_compile_timer.start()
        self.editor.setFocus()

    def _build_status_row(self) -> None:
        self._status_bar = QWidget(self)
        self._status_bar.setObjectName("statusBar")
        row = QHBoxLayout(self._status_bar)
        row.setContentsMargins(10, 4, 10, 4)
        row.setSpacing(10)

        self.lbl_pos = QLabel(self._status_bar)
        self.lbl_counts = QLabel(self._status_bar)
        self.lang_combo = QComboBox(self._status_bar)
        self.lang_combo.addItem("Texto plano", "plain")
        self.lang_combo.addItem("LaTeX", "latex")
        self.lang_combo.addItem("Markdown", "markdown")
        self.lang_combo.setToolTip("Cambiar modo de resaltado y atajos")
        self.lbl_meta = QLabel(self._status_bar)

        row.addWidget(self.lbl_pos)
        row.addStretch(1)
        row.addWidget(self.lbl_counts)
        row.addSpacing(8)
        row.addWidget(self.lang_combo)
        row.addWidget(self.lbl_meta)

    def _bind_signals(self) -> None:
        self.editor.cursorPositionChanged.connect(self._update_status)
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.document().modificationChanged.connect(self.dirtyChanged.emit)
        self.editor.requestCompletion.connect(self._show_completions)
        self.editor.compileRequested.connect(lambda: self.compile_tex())
        self.editor.boldRequested.connect(self.wrap_bold)
        self.editor.italicRequested.connect(self.wrap_italic)
        self.editor.gotoLineRequested.connect(self.goto_line_dialog)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_combo_changed)
        self.log_panel.cancelRequested.connect(self.stop_compile_if_running)
        self.log_panel.openPdfRequested.connect(self._open_compiled_pdf)
        self.log_panel.diagnosticActivated.connect(self._on_diagnostic_activated)
        self.pdf_preview.openExternalRequested.connect(self._open_compiled_pdf)

    def _bind_shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        raw_bindings: list[tuple[QKeySequence, object]] = []

        def add_std(std_key: QKeySequence.StandardKey, slot) -> None:
            seqs = QKeySequence.keyBindings(std_key) or [QKeySequence(std_key)]
            for seq in seqs:
                raw_bindings.append((seq, slot))

        add_std(QKeySequence.StandardKey.New, self.new_file)
        add_std(QKeySequence.StandardKey.Open, lambda: self.open_file())
        add_std(QKeySequence.StandardKey.Save, self.save_file)
        add_std(QKeySequence.StandardKey.SaveAs, self.save_file_as)
        add_std(QKeySequence.StandardKey.Find, lambda: self.find_bar.open_bar(show_replace=False))
        add_std(QKeySequence.StandardKey.Replace, lambda: self.find_bar.open_bar(show_replace=True))
        raw_bindings.append((QKeySequence("Ctrl+Shift+M"), self.act_preview.toggle))
        add_std(QKeySequence.StandardKey.ZoomIn, lambda: self.editor.adjust_zoom(1))
        raw_bindings.append((QKeySequence("Ctrl+="), lambda: self.editor.adjust_zoom(1)))
        add_std(QKeySequence.StandardKey.ZoomOut, lambda: self.editor.adjust_zoom(-1))
        raw_bindings.append((QKeySequence("Ctrl+0"), self.editor.reset_zoom))

        seen: set[str] = set()
        self._shortcuts: list[QShortcut] = []
        for seq, slot in raw_bindings:
            key_str = seq.toString(QKeySequence.SequenceFormat.PortableText)
            if not key_str or key_str in seen:
                continue
            seen.add(key_str)
            sc = QShortcut(seq, self)
            sc.setContext(ctx)
            sc.activated.connect(slot)
            sc.activatedAmbiguously.connect(
                lambda s=sc: print(f"[ArfeX Editor] Atajo ambiguo: {s.key().toString()}")
            )
            self._shortcuts.append(sc)

    def _cycle_theme(self) -> None:
        nxt = _next_arfex_theme(self._theme_name)
        self.set_theme(nxt)
        self.themeChanged.emit(self._theme_name)

    def set_theme(self, theme: bool | str) -> None:
        theme_name, _dark, p = _resolve_editor_theme(theme)
        self._theme_name = theme_name
        self._dark = _dark
        ui_font = _ui_font_family()
        display_font = _display_font_family()
        serif_font = _serif_font_family()
        mono_font = _mono_font_family()

        self.setStyleSheet(_build_editor_qss(p, ui_font=ui_font, mono_font=mono_font))
        self.latex_menu.setStyleSheet(_build_menu_qss(p))
        self.editor.set_theme(theme_name)
        self.pdf_preview.set_theme(p)
        self.log_panel.set_theme(p)
        self.preview.document().setDefaultStyleSheet(
            _build_preview_css(
                p,
                display_font=display_font,
                serif_font=serif_font,
                mono_font=mono_font,
            )
        )

        nxt_label = _arfex_theme_label(_next_arfex_theme(theme_name))
        self.act_theme.setText(nxt_label)
        self.act_theme.setToolTip(f"Cambiar a tema {nxt_label}")
        if self.side_panel.isVisible() and self._side_mode == "md":
            self._render_preview()

    # ------------------------------------------------------------------
    # Acciones LaTeX / edición
    # ------------------------------------------------------------------

    def _show_completions(self, manual: bool = False) -> None:
        self.editor.show_latex_completions(manual=manual)

    def wrap_bold(self) -> None:
        if self._language == "markdown":
            self.editor.wrap_selection("**", "**")
        else:
            self.editor.wrap_selection(r"\textbf{", "}")

    def wrap_italic(self) -> None:
        if self._language == "markdown":
            self.editor.wrap_selection("*", "*")
        else:
            self.editor.wrap_selection(r"\textit{", "}")

    def goto_line_dialog(self) -> None:
        total = max(1, self.editor.blockCount())
        cur = self.editor.textCursor().blockNumber() + 1
        line, ok = QInputDialog.getInt(
            self, "Ir a línea", f"Número de línea (1–{total}):", cur, 1, total
        )
        if ok:
            self.editor.goto_line(line)

    def _insert_env(self, env_name: str) -> None:
        block = f"\\begin{{{env_name}}}\n\n\\end{{{env_name}}}"
        self.insert_snippet(block, ensure_blank_line=True)

    def _can_auto_compile(self) -> bool:
        return (
            self._current_path is not None
            and self._current_path.suffix.lower() in {".tex", ".ltx"}
            and (self._compile_worker is None or not self._compile_worker.isRunning())
        )

    def _on_autocompile_toggled(self, checked: bool) -> None:
        self._settings.setValue("latex/auto_compile", checked)
        if checked and self._can_auto_compile() and self.is_dirty:
            self._auto_compile_timer.start()
        elif not checked:
            self._auto_compile_timer.stop()

    def _maybe_auto_compile(self) -> None:
        if self.btn_autocompile.isChecked() and self._can_auto_compile() and self.is_dirty:
            self.compile_tex()

    def compile_tex(self, _checked: bool = False) -> None:
        self._auto_compile_timer.stop()
        if self._compile_worker is not None and self._compile_worker.isRunning():
            self.log_panel.setVisible(True)
            self.log_panel.status_lbl.setText("Compilación en curso…")
            return

        if self._current_path is None:
            if not self.save_file_as():
                self.log_panel.set_result(
                    ok=False,
                    status="Compilación cancelada (guarda el archivo como .tex).",
                    log="",
                    expand_log=False,
                )
                return
        elif self.is_dirty:
            if not self.save_file():
                return

        if self._current_path is None:
            return
        if self._current_path.suffix.lower() not in {".tex", ".ltx"}:
            self.log_panel.set_result(
                ok=False,
                status="Solo se pueden compilar archivos .tex o .ltx.",
                log=f"Archivo actual: {self._current_path.name}",
                expand_log=False,
            )
            return

        engine = str(self.engine_combo.currentData() or "auto")
        self._last_compile_engine = engine
        self.btn_compile.setEnabled(False)
        self.log_panel.log_view.clear()
        self.log_panel.set_running(f"Compilando {self._current_path.name} ({engine})…")

        worker = _TexCompileWorker(self._current_path, engine=engine, parent=self)
        self._compile_worker = worker
        worker.progress.connect(
            lambda _s, _t, msg: self.log_panel.append_line(msg)
        )
        worker.finishedResult.connect(self._on_compile_finished)
        worker.start()

    def _on_diagnostic_activated(self, file_str: str, line_no: int) -> None:
        if line_no <= 0:
            return
        cur = self._current_path.resolve() if self._current_path else None
        if file_str and cur is not None:
            cand = Path(file_str)
            if not cand.is_absolute():
                cand = (cur.parent / cand).resolve()
            else:
                cand = cand.resolve()
            if cand != cur and cand.name != cur.name:
                if cand.is_file():
                    from PySide6.QtWidgets import QMessageBox

                    resp = QMessageBox.question(
                        self,
                        "Ir al error",
                        f"El problema está en «{cand.name}» (línea {line_no}).\n\n¿Abrir ese archivo en el editor?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.Yes,
                    )
                    if resp == QMessageBox.StandardButton.Yes and self.open_file(cand):
                        self.editor.goto_line(line_no)
                        self.editor.setFocus()
                else:
                    self.log_panel.status_lbl.setText(f"No se encontró {file_str} (línea {line_no}).")
                return
        self.editor.goto_line(line_no)
        self.editor.setFocus()

    def _on_compile_finished(self, res: dict) -> None:
        ok = bool(res.get("ok"))
        cancelled = bool(res.get("cancelled"))
        engine = str(res.get("engine") or self._last_compile_engine or "auto")
        pdf_path = str(res.get("pdf") or "")
        log = str(res.get("log") or "")
        diagnostics = list(res.get("diagnostics") or [])
        n_err = sum(1 for d in diagnostics if d.get("severity") == "error")
        n_warn = sum(1 for d in diagnostics if d.get("severity") == "warning")

        old_worker = self._compile_worker
        self._compile_worker = None
        if old_worker is not None:
            try:
                if old_worker.isRunning() and not old_worker.wait(500):
                    old_worker.setParent(None)
                    _retire_tex_worker(old_worker)
                else:
                    old_worker.deleteLater()
            except RuntimeError:
                pass

        self.btn_compile.setEnabled(True)

        if ok:
            pdf_name = Path(pdf_path).name if pdf_path else "documento.pdf"
            status = f"Compilado con {engine}: {pdf_name}"
            if n_warn:
                status += f" · {n_warn} aviso(s)"
            self.log_panel.set_result(
                ok=True,
                status=status,
                log=log or "Sin errores.",
                pdf_path=pdf_path,
                expand_log=False,
                diagnostics=diagnostics,
            )
            if pdf_path and Path(pdf_path).is_file():
                self.pdf_preview.load_pdf(pdf_path, keep_scroll=True)
                self._show_side_panel("pdf")
            self.compiledPdf.emit(pdf_path)
        elif cancelled:
            self.log_panel.set_result(
                ok=False,
                status="Compilación cancelada.",
                log=log,
                expand_log=False,
                diagnostics=[],
            )
        else:
            summary_parts = []
            if n_err:
                summary_parts.append(f"{n_err} error(es)")
            if n_warn:
                summary_parts.append(f"{n_warn} aviso(s)")
            status = f"Error al compilar ({engine})"
            if summary_parts:
                status += ": " + " · ".join(summary_parts)
            self.log_panel.set_result(
                ok=False,
                status=status,
                log=log,
                expand_log=(not diagnostics),
                diagnostics=diagnostics,
            )

    def stop_compile_if_running(self) -> None:
        worker = self._compile_worker
        self._compile_worker = None
        if worker is not None:
            try:
                worker.cancel()
            except Exception:
                pass
            try:
                if worker.isRunning() and not worker.wait(2000):
                    worker.setParent(None)
                    _retire_tex_worker(worker)
            except RuntimeError:
                pass

    def cleanup(self) -> None:
        self._auto_compile_timer.stop()
        self._preview_timer.stop()
        self.stop_compile_if_running()
        self.pdf_preview.close_document()

    def _open_compiled_pdf(self, pdf_path: str) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(pdf_path))

    # ------------------------------------------------------------------
    # Panel lateral (PDF / MD), lenguaje y estado
    # ------------------------------------------------------------------

    def _ensure_side_splitter_width(self) -> None:
        sizes = self.splitter.sizes()
        if len(sizes) == 2 and sizes[1] < 140:
            total = max(sum(sizes), self.width(), 900)
            left = int(total * 0.56)
            self.splitter.setSizes([left, total - left])

    def _show_side_panel(self, mode: str) -> None:
        self._side_mode = mode
        self.side_stack.setCurrentIndex(0 if mode == "pdf" else 1)
        self.side_panel.setVisible(True)
        self._ensure_side_splitter_width()
        if mode == "md":
            self._render_preview()
        self._sync_side_buttons()

    def _hide_side_panel(self) -> None:
        self.side_panel.setVisible(False)
        self._sync_side_buttons()

    def _sync_side_buttons(self) -> None:
        visible = self.side_panel.isVisible()
        is_pdf = visible and self._side_mode == "pdf"
        is_md = visible and self._side_mode == "md"

        self.btn_mode_pdf.blockSignals(True)
        self.btn_mode_pdf.setChecked(is_pdf)
        self.btn_mode_pdf.blockSignals(False)

        self.btn_mode_md.blockSignals(True)
        self.btn_mode_md.setChecked(is_md)
        self.btn_mode_md.blockSignals(False)

        self.act_preview.blockSignals(True)
        self.act_preview.setChecked(is_md)
        self.act_preview.blockSignals(False)

    def _on_side_mode_clicked(self, mode: str) -> None:
        if self.side_panel.isVisible() and self._side_mode == mode:
            self._hide_side_panel()
        else:
            self._show_side_panel(mode)

    def _set_word_wrap(self, enabled: bool) -> None:
        mode = (
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if enabled
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.editor.setLineWrapMode(mode)

    def _toggle_preview(self, enabled: bool) -> None:
        if enabled:
            self._show_side_panel("md")
        elif self.side_panel.isVisible() and self._side_mode == "md":
            self._hide_side_panel()

    def _render_preview(self) -> None:
        if not (self.side_panel.isVisible() and self._side_mode == "md"):
            return
        if self._current_path is not None:
            self.preview.setSearchPaths([str(self._current_path.parent)])
        sb = self.preview.verticalScrollBar()
        pos = sb.value()
        self.preview.setMarkdown(self.editor.toPlainText())
        sb.setValue(pos)

    def _on_text_changed(self) -> None:
        if (
            self._current_path is None
            and not self._manual_language
            and self._language == "plain"
            and _LATEX_CONTENT_HINT.search(self.editor.toPlainText()[:1500])
        ):
            self._set_language("latex", manual=False)
        self._update_status()
        if self.side_panel.isVisible() and self._side_mode == "md":
            self._preview_timer.start()
        if self.btn_autocompile.isChecked() and self._can_auto_compile():
            self._auto_compile_timer.start()

    def _update_status(self) -> None:
        cur = self.editor.textCursor()
        line = cur.blockNumber() + 1
        col = cur.positionInBlock() + 1
        text = self.editor.toPlainText()
        words = len(text.split())
        chars = len(text)
        eol = "CRLF" if self._newline == "\r\n" else "LF"
        self.lbl_pos.setText(f"Lín {line}, Col {col}")
        self.lbl_counts.setText(f"{words} palabras · {chars} car.")
        self.lbl_meta.setText(f"{self._encoding.upper()} · {eol}")

    def _set_language(self, lang: str, *, manual: bool) -> None:
        self._language = lang
        if manual:
            self._manual_language = True
        self.editor.set_language(lang)
        self.editor.highlighter.set_config(lang, self._theme_name)
        self._sync_language_ui()

    def _sync_language_ui(self) -> None:
        idx = self.lang_combo.findData(self._language)
        if idx >= 0 and self.lang_combo.currentIndex() != idx:
            self.lang_combo.blockSignals(True)
            self.lang_combo.setCurrentIndex(idx)
            self.lang_combo.blockSignals(False)

    def _on_lang_combo_changed(self, _index: int) -> None:
        lang = str(self.lang_combo.currentData() or "plain")
        self._set_language(lang, manual=True)
        self._update_status()
        self.editor.setFocus()

    def _apply_language(self, path: Path | None) -> None:
        self._manual_language = False
        self._set_language(detect_language(path), manual=False)

    # ------------------------------------------------------------------
    # Operaciones de archivo
    # ------------------------------------------------------------------

    def maybe_save(self) -> bool:
        if not self.is_dirty:
            return True
        name = self._current_path.name if self._current_path else "Sin título"
        resp = QMessageBox.warning(
            self,
            "ArfeX — Editor",
            f"Hay cambios sin guardar en «{name}».\n¿Deseas guardarlos?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if resp == QMessageBox.StandardButton.Save:
            return self.save_file()
        return resp == QMessageBox.StandardButton.Discard

    def new_file(self) -> None:
        if not self.maybe_save():
            return
        self._auto_compile_timer.stop()
        self._current_path = None
        self._suggested_save_path = None
        self._encoding = "utf-8"
        self._newline = "\n"
        self.editor.clear()
        self.editor.document().setModified(False)
        self.pdf_preview.close_document()
        self.log_panel.setVisible(False)
        self._apply_language(None)
        self._update_status()
        self.fileChanged.emit("")

    def open_file(self, path: str | Path | None = None) -> bool:
        if path is None:
            start_dir = str(self._current_path.parent) if self._current_path else str(Path.home())
            chosen, _ = QFileDialog.getOpenFileName(
                self, "Abrir archivo de texto", start_dir, FILE_FILTER
            )
            if not chosen:
                return False
            path = chosen
        return self.load_path(Path(path))

    def load_path(self, path: str | Path) -> bool:
        target = Path(path).expanduser().resolve()
        if not self.maybe_save():
            return False
        if not target.is_file():
            QMessageBox.warning(self, "ArfeX — Editor", f"No se encontró el archivo:\n{target}")
            return False
        try:
            text, encoding, newline = read_text_file(target)
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX — Editor", f"No se pudo leer el archivo:\n{ex}")
            return False

        self._auto_compile_timer.stop()
        self._current_path = target
        self._suggested_save_path = None
        self._encoding = encoding
        self._newline = newline
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self._apply_language(target)
        self._update_status()

        # Cargar vista previa correspondiente según tipo de archivo
        if target.suffix.lower() in {".tex", ".ltx"}:
            sibling_pdf = target.with_suffix(".pdf")
            if sibling_pdf.is_file():
                self.pdf_preview.load_pdf(sibling_pdf, keep_scroll=False)
                self._show_side_panel("pdf")
            else:
                self.pdf_preview.close_document()
        elif target.suffix.lower() in MARKDOWN_SUFFIXES and self.side_panel.isVisible():
            self._show_side_panel("md")
        else:
            self.pdf_preview.close_document()
            if self.side_panel.isVisible() and self._side_mode == "md":
                self._render_preview()

        self.fileChanged.emit(str(target))
        return True

    def save_file(self) -> bool:
        if self._current_path is None:
            return self.save_file_as()
        try:
            write_text_file(
                self._current_path,
                self.editor.toPlainText(),
                encoding=self._encoding,
                newline=self._newline,
            )
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX — Editor", f"No se pudo guardar:\n{ex}")
            return False
        self.editor.document().setModified(False)
        self._update_status()
        self.saved.emit(str(self._current_path))
        return True

    def save_file_as(self) -> bool:
        if self._current_path is not None:
            start = str(self._current_path)
        elif self._suggested_save_path is not None:
            start = str(self._suggested_save_path)
        elif self._language == "latex":
            start = str(Path.home() / "documento.tex")
        else:
            start = str(Path.home() / "notas.md")
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Guardar archivo como", start, FILE_FILTER
        )
        if not chosen:
            return False
        target = Path(chosen).resolve()
        try:
            write_text_file(
                target,
                self.editor.toPlainText(),
                encoding=self._encoding,
                newline=self._newline,
            )
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX — Editor", f"No se pudo guardar:\n{ex}")
            return False
        self._current_path = target
        self._suggested_save_path = None
        self._apply_language(target)
        self.editor.document().setModified(False)
        self._update_status()
        self.saved.emit(str(target))
        self.fileChanged.emit(str(target))
        return True

    def insert_snippet(self, text: str, *, ensure_blank_line: bool = True) -> None:
        """Inserta un bloque (cita, ecuación, plantilla) en el cursor actual."""
        cur = self.editor.textCursor()
        payload = text
        if ensure_blank_line:
            pos = cur.position()
            before = self.editor.toPlainText()[:pos]
            if before and not before.endswith("\n\n"):
                payload = ("\n" if before.endswith("\n") else "\n\n") + payload
            if not payload.endswith("\n"):
                payload += "\n"
        cur.insertText(payload)
        self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def load_generated_text(
        self,
        text: str,
        *,
        suggested_path: str | Path | None = None,
        language: str = "latex",
    ) -> bool:
        """Carga un borrador generado (sin sobrescribir archivo hasta guardar)."""
        if not self.maybe_save():
            return False
        self._auto_compile_timer.stop()
        self._current_path = None
        self._suggested_save_path = Path(suggested_path) if suggested_path else None
        self._encoding = "utf-8"
        self._newline = "\n"
        self.pdf_preview.close_document()
        self.editor.setPlainText(text)
        self.editor.document().setModified(True)
        self._set_language(language, manual=True)
        self._update_status()
        if self.side_panel.isVisible() and self._side_mode == "md":
            self._render_preview()
        self.fileChanged.emit("")
        return True


# ---------------------------------------------------------------------------
# Ventana independiente (ejecutable como script o lanzada desde MainWindow)
# ---------------------------------------------------------------------------

class EditorWindow(QMainWindow):
    def __init__(
        self,
        path: str | Path | None = None,
        *,
        dark: bool = True,
        theme: str | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.resize(1120, 720)
        self.editor = TextEditorWidget(self, dark=dark, theme=theme)
        self.setCentralWidget(self.editor)

        self.editor.fileChanged.connect(lambda _p: self._sync_title())
        self.editor.dirtyChanged.connect(lambda _d: self._sync_title())

        if path:
            self.editor.load_path(path)
        self._sync_title()
        self._setup_tour_help()
        self.editor.editor.setFocus()

    def set_theme(self, theme: bool | str) -> None:
        self.editor.set_theme(theme)

    def _sync_title(self) -> None:
        name = self.editor.current_path.name if self.editor.current_path else "Sin título"
        mark = "• " if self.editor.is_dirty else ""
        self.setWindowTitle(f"{mark}{name} — ArfeX Editor")

    def _setup_tour_help(self) -> None:
        from PySide6.QtCore import Qt as _Qt  # noqa: PLC0415
        from PySide6.QtGui import QAction as _QAction, QKeySequence as _QKeySequence  # noqa: PLC0415
        from PySide6.QtWidgets import QMenu as _QMenu, QToolButton as _QToolButton  # noqa: PLC0415
        self._act_guide = _QAction("Guía de botones…", self)
        self._act_guide.setShortcut(_QKeySequence("F1"))
        self._act_guide.setShortcutContext(_Qt.ShortcutContext.WindowShortcut)
        self._act_guide.triggered.connect(self.open_button_guide)
        self.addAction(self._act_guide)

        act_ed_tour = _QAction("Tutorial del editor", self)
        act_ed_tour.triggered.connect(self.start_editor_tour)

        tb = getattr(self.editor, "toolbar", None)
        if tb is not None:
            btn = _QToolButton(tb)
            btn.setText("?")
            btn.setToolTip("Tutorial del editor y guía de botones (F1)")
            btn.setPopupMode(_QToolButton.ToolButtonPopupMode.InstantPopup)
            from PySide6.QtCore import QSize as _EdHelpQSize, Qt as _EdHelpQt
            from theme import load_icon as _load_ed_help_icon
            _ed_theme = getattr(self, "_theme", None) or getattr(getattr(self.parent(), "library", None), "_theme", None) or ("night" if self.palette().color(self.backgroundRole()).lightness() < 128 else "day")
            btn.setToolButtonStyle(_EdHelpQt.ToolButtonStyle.ToolButtonIconOnly)
            btn.setIconSize(_EdHelpQSize(16, 16))
            btn.setIcon(_load_ed_help_icon("help-circle.svg", _ed_theme))
            menu = _QMenu(btn)
            menu.addAction(act_ed_tour)
            menu.addAction(self._act_guide)
            btn.setMenu(menu)
            tb.addWidget(btn)
            self._btn_help = btn
        else:
            help_menu = self.menuBar().addMenu("Ayuda")
            help_menu.addAction(act_ed_tour)
            help_menu.addAction(self._act_guide)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not getattr(self, "_tour_checked", False):
            self._tour_checked = True
            from PySide6.QtCore import QTimer as _QTimer  # noqa: PLC0415
            _QTimer.singleShot(200, self._maybe_show_tour)

    def _maybe_show_tour(self) -> None:
        if not self.isVisible():
            return
        from ui.tour import maybe_start_first_time_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_EDITOR, ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        maybe_start_first_time_tour(self, SCOPE_EDITOR, tour_state_path())

    def start_editor_tour(self) -> None:
        from ui.tour import start_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_EDITOR, ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        start_tour(self, SCOPE_EDITOR, state_path=tour_state_path())

    def open_button_guide(self) -> None:
        from ui.tour import show_button_guide  # noqa: PLC0415
        from ui.tour_catalog import ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        show_button_guide(
            self,
            state_path=tour_state_path(),
            on_start_scope=lambda _sc: self.start_editor_tour(),
        )

    def closeEvent(self, event) -> None:
        if self.editor.maybe_save():
            self.editor.cleanup()
            event.accept()
        else:
            event.ignore()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Editor de texto ligero para ArfeX")
    parser.add_argument("file", nargs="?", help="Archivo inicial a abrir")
    parser.add_argument("--light", action="store_true", help="Iniciar en tema claro")
    args = parser.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    win = EditorWindow(path=args.file, dark=not args.light)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
