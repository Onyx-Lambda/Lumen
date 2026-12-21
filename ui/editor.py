"""Editor de texto ligero para Lumen (PySide6, sin dependencias externas).

Uso independiente:
    python ui/editor.py
    python ui/editor.py "notas.md"
    python ui/editor.py "articulo.tex"

Uso integrado en Lumen:
    from ui.editor import TextEditorWidget, EditorWindow
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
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
    QKeySequence,
    QPainter,
    QShortcut,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextOption,
)
from PySide6.QtWidgets import (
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
    QPlainTextEdit,
    QPushButton,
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
# Paletas de color (claro / oscuro)
# ---------------------------------------------------------------------------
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
            "accent_fg": "#6E1423",
            "on_accent": "#F4F1EA",
        },
    }

try:
    from latex import compile_tex_file as _compile_tex_file
except Exception:
    _compile_tex_file = None


def _derive_editor_theme(pal: dict[str, str], syntax: dict[str, str]) -> dict[str, str]:
    return {
        "bg": pal["bg"],
        "fg": pal["text"],
        "gutter_bg": pal["surface"],
        "gutter_fg": pal["text_muted"],
        "gutter_active": pal["text"],
        "current_line": pal["surface_hover"],
        "selection_bg": pal["accent"],
        "selection_fg": pal["on_accent"],
        "preview_bg": pal["surface"],
        "preview_fg": pal["text"],
        "border": pal["border"],
        "muted": pal["text_muted"],
        "accent": pal["accent_fg"],
        **syntax,
    }


THEMES: dict[str, dict[str, str]] = {
    "dark": _derive_editor_theme(
        _LUMEN_THEMES["night"],
        {
            "heading": "#D06073",
            "bold": "#E6C48C",
            "italic": "#C9B3D6",
            "code": "#9FC9A2",
            "comment": "#7D7872",
            "link": "#D06073",
            "command": "#E09AA6",
            "math": "#E5B286",
            "keyword": "#D06073",
        },
    ),
    "light": _derive_editor_theme(
        _LUMEN_THEMES["day"],
        {
            "heading": "#6E1423",
            "bold": "#6E4715",
            "italic": "#5D3B6E",
            "code": "#1F5E3B",
            "comment": "#6E6962",
            "link": "#6E1423",
            "command": "#84192B",
            "math": "#8A4414",
            "keyword": "#570F1B",
        },
    ),
}

MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdown", ".mkd", ".mdx"}
LATEX_SUFFIXES = {".tex", ".sty", ".cls", ".bib", ".ltx"}
FILE_FILTER = (
    "Documentos de texto (*.txt *.md *.markdown *.tex *.csv *.json *.py);;"
    "LaTeX (*.tex *.sty *.cls *.bib);;"
    "Markdown (*.md *.markdown *.mkd);;"
    "Texto plano (*.txt);;"
    "Todos los archivos (*)"
)

TEX_ENGINES: list[tuple[str, str]] = [
    ("Automático (auto)", "auto"),
    ("pdflatex", "pdflatex"),
    ("xelatex", "xelatex"),
    ("lualatex", "lualatex"),
    ("latexmk", "latexmk"),
    ("tectonic", "tectonic"),
]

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
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtPdfWidgets import QPdfView

    HAS_QT_PDF = True
except ImportError:
    QPdfDocument = None
    QPdfView = None
    HAS_QT_PDF = False


# ---------------------------------------------------------------------------
# Panel lateral de vista previa PDF (QtPdf)
# ---------------------------------------------------------------------------

class PdfPreviewPane(QWidget):
    openExternalRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._pdf_path = ""
        self._pending_scroll: int | None = None
        self._pdf_bytes = QByteArray()
        self._buffer: QBuffer | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._head_widget = QWidget(self)
        head = QHBoxLayout(self._head_widget)
        head.setContentsMargins(6, 3, 6, 3)
        head.setSpacing(4)

        self.lbl_info = QLabel("Vista previa PDF", self._head_widget)
        self.btn_out = QPushButton("−", self._head_widget)
        self.btn_in = QPushButton("+", self._head_widget)
        self.btn_fit = QPushButton("Ajustar", self._head_widget)
        self.btn_fit.setToolTip("Ajustar página al ancho del panel")
        self.btn_ext = QPushButton("Abrir", self._head_widget)
        self.btn_ext.setToolTip("Abrir PDF en el visor del sistema")
        for b in (self.btn_out, self.btn_in):
            b.setFixedWidth(26)

        head.addWidget(self.lbl_info, 1)
        head.addWidget(self.btn_out)
        head.addWidget(self.btn_in)
        head.addWidget(self.btn_fit)
        head.addWidget(self.btn_ext)
        lay.addWidget(self._head_widget)

        if HAS_QT_PDF:
            self.doc = QPdfDocument(self)
            self.view = QPdfView(self)
            self.view.setDocument(self.doc)
            self.view.setPageMode(QPdfView.PageMode.MultiPage)
            self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            self.doc.statusChanged.connect(self._on_status_changed)
            lay.addWidget(self.view, 1)
            self.btn_out.clicked.connect(lambda: self._scale_zoom(1 / 1.15))
            self.btn_in.clicked.connect(lambda: self._scale_zoom(1.15))
            self.btn_fit.clicked.connect(
                lambda: self.view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            )
            self._placeholder: QLabel | None = None
        else:
            self.doc = None
            self.view = None
            self._placeholder = QLabel(
                "PySide6.QtPdfWidgets no está disponible en este entorno.", self
            )
            self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._placeholder.setWordWrap(True)
            lay.addWidget(self._placeholder, 1)
            for b in (self.btn_out, self.btn_in, self.btn_fit):
                b.setEnabled(False)

        self.btn_ext.setEnabled(False)
        self.btn_ext.clicked.connect(
            lambda: self._pdf_path and self.openExternalRequested.emit(self._pdf_path)
        )

    def set_theme(self, dark: bool) -> None:
        p = THEMES["dark" if dark else "light"]
        self._head_widget.setStyleSheet(
            f"QWidget {{ background-color: {p['gutter_bg']}; color: {p['fg']};"
            f"  border-bottom: 1px solid {p['border']}; }}"
            f"QLabel {{ border: none; color: {p['muted']}; }}"
            f"QPushButton {{ background-color: {p['bg']}; color: {p['fg']};"
            f"  border: 1px solid {p['border']}; padding: 2px 8px; }}"
            f"QPushButton:disabled {{ color: {p['muted']}; }}"
        )
        if self._placeholder is not None:
            self._placeholder.setStyleSheet(
                f"QLabel {{ background-color: {p['preview_bg']}; color: {p['muted']}; padding: 16px; }}"
            )

    def load_pdf(self, path: str | Path, *, keep_scroll: bool = True) -> None:
        target = Path(path)
        if not target.is_file():
            return
        self._pdf_path = str(target)
        self.btn_ext.setEnabled(True)
        if not HAS_QT_PDF or self.doc is None or self.view is None:
            self.lbl_info.setText(f"{target.name} (vista integrada no disponible)")
            return

        self._pending_scroll = self.view.verticalScrollBar().value() if keep_scroll else 0

        new_bytes = QByteArray(target.read_bytes())
        new_buf = QBuffer(new_bytes, self)
        new_buf.open(QIODevice.OpenModeFlag.ReadOnly)
        old_buf = self._buffer
        self._pdf_bytes = new_bytes
        self._buffer = new_buf
        self.doc.load(self._buffer)
        if old_buf is not None:
            old_buf.close()
            old_buf.deleteLater()

    def clear_document(self) -> None:
        self._pdf_path = ""
        self._pending_scroll = None
        self.btn_ext.setEnabled(False)
        self.lbl_info.setText("Vista previa PDF")
        self.close_document()

    def _on_status_changed(self, status) -> None:
        if not HAS_QT_PDF or self.doc is None or self.view is None:
            return
        if status == QPdfDocument.Status.Ready:
            name = Path(self._pdf_path).name if self._pdf_path else "PDF"
            self.lbl_info.setText(f"{name} · {self.doc.pageCount()} pág.")
            if self._pending_scroll is not None:
                val = self._pending_scroll
                self._pending_scroll = None
                QTimer.singleShot(
                    0, lambda v=val: self.view.verticalScrollBar().setValue(v)
                )
        elif status == QPdfDocument.Status.Error:
            self.lbl_info.setText("Error al cargar PDF")

    def _scale_zoom(self, factor: float) -> None:
        if self.view is None:
            return
        cur = self.view.zoomFactor()
        if cur <= 0:
            cur = 1.0
        self.view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.view.setZoomFactor(max(0.25, min(5.0, cur * factor)))

    def close_document(self) -> None:
        if self.doc is not None:
            self.doc.close()
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None


# ---------------------------------------------------------------------------
# Utilidades puras (codificación, saltos de línea e índices UTF-16 para Qt)
# ---------------------------------------------------------------------------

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
    color: str, *, bold: bool = False, italic: bool = False, bg: str | None = None
) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(color))
    if bold:
        fmt.setFontWeight(QFont.Weight.Bold)
    if italic:
        fmt.setFontItalic(True)
    if bg:
        fmt.setBackground(QColor(bg))
    return fmt


def _build_preview_css(theme: dict[str, str]) -> str:
    return f"""
        body {{
            background-color: {theme['preview_bg']};
            color: {theme['preview_fg']};
            font-family: sans-serif;
            line-height: 1.5;
        }}
        h1, h2, h3, h4 {{ color: {theme['heading']}; }}
        a {{ color: {theme['link']}; }}
        code, pre {{
            background-color: {theme['current_line']};
            color: {theme['code']};
            font-family: monospace;
        }}
        blockquote {{ color: {theme['muted']}; }}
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

class LightHighlighter(QSyntaxHighlighter):
    """Resaltador ligero basado en regex para Markdown y LaTeX."""

    _MD_FENCE = re.compile(r"^\s*(```|~~~)")

    def __init__(self, document: QTextDocument, lang: str = "plain", dark: bool = True):
        super().__init__(document)
        self._lang = lang
        self._dark = dark
        self._rules: list[tuple[re.Pattern[str], QTextCharFormat]] = []
        self._code_fmt = QTextCharFormat()
        self._rebuild_rules()

    def set_config(self, lang: str, dark: bool) -> None:
        if lang != self._lang or dark != self._dark:
            self._lang = lang
            self._dark = dark
            self._rebuild_rules()
            self.rehighlight()

    def _rebuild_rules(self) -> None:
        p = THEMES["dark" if self._dark else "light"]
        self._rules = []
        self._code_fmt = _make_format(p["code"], bg=p["current_line"])

        if self._lang == "markdown":
            self._rules = [
                (re.compile(r"^\s*(?:[-*+]|\d+\.)\s+"), _make_format(p["accent"], bold=True)),
                (re.compile(r"^\s*>.*$"), _make_format(p["muted"], italic=True)),
                (re.compile(r"!?\[[^\]]*\]\([^)]+\)"), _make_format(p["link"])),
                (re.compile(r"\*\*[^*\n]+\*\*|__[^_\n]+__"), _make_format(p["bold"], bold=True)),
                (re.compile(r"(?<!\*)\*(?!\s)[^*\n]+(?<!\s)\*(?!\*)"), _make_format(p["italic"], italic=True)),
                (re.compile(r"^#{1,6}\s.*$"), _make_format(p["heading"], bold=True)),
                (re.compile(r"`[^`\n]+`"), self._code_fmt),
                (re.compile(r"<!--.*?-->"), _make_format(p["comment"], italic=True)),
            ]
        elif self._lang == "latex":
            self._rules = [
                (re.compile(r"\\[A-Za-z@]+\*?"), _make_format(p["command"])),
                (re.compile(r"(?<!\\)\$(?!\$)[^$\n]+(?<!\\)\$|\\\([^\n]+\\\)"), _make_format(p["math"])),
                (re.compile(r"\\(?:begin|end)\s*\{[^}]+\}"), _make_format(p["keyword"], bold=True)),
                (re.compile(r"(?<!\\)%.*$"), _make_format(p["comment"], italic=True)),
            ]

    def highlightBlock(self, text: str) -> None:
        if self._lang == "plain":
            return

        if self._lang == "markdown":
            in_fence = self.previousBlockState() == 1
            if self._MD_FENCE.match(text):
                self.setFormat(0, utf16_len(text), self._code_fmt)
                self.setCurrentBlockState(0 if in_fence else 1)
                return
            if in_fence:
                self.setFormat(0, utf16_len(text), self._code_fmt)
                self.setCurrentBlockState(1)
                return
            self.setCurrentBlockState(0)

        for pattern, fmt in self._rules:
            for match in pattern.finditer(text):
                start, length = utf16_span(text, match.start(), match.end())
                if length > 0:
                    self.setFormat(start, length, fmt)


# ---------------------------------------------------------------------------
# Hilo de compilación LaTeX y panel inferior de registro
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
                    "engine": "",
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
                "engine": "",
                "log": f"Error durante la compilación: {ex}",
            }
        self.finishedResult.emit(res)


class TexLogPanel(QWidget):
    """Panel plegable para salida y estado de compilación LaTeX."""

    cancelRequested = Signal()
    openPdfRequested = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._last_pdf = ""

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(4)

        head = QHBoxLayout()
        self.status_lbl = QLabel("Registro LaTeX")
        self.btn_open_pdf = QPushButton("Abrir PDF")
        self.btn_open_pdf.setEnabled(False)
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setEnabled(False)
        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedWidth(28)
        self.btn_close.setToolTip("Ocultar registro")

        head.addWidget(self.status_lbl, 1)
        head.addWidget(self.btn_open_pdf)
        head.addWidget(self.btn_cancel)
        head.addWidget(self.btn_close)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(160)
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(9)
        self.log_view.setFont(font)

        outer.addLayout(head)
        outer.addWidget(self.log_view)

        self.btn_cancel.clicked.connect(self.cancelRequested.emit)
        self.btn_open_pdf.clicked.connect(self._emit_open_pdf)
        self.btn_close.clicked.connect(lambda: self.setVisible(False))
        self.setVisible(False)

    def _emit_open_pdf(self) -> None:
        if self._last_pdf:
            self.openPdfRequested.emit(self._last_pdf)

    def set_running(self, message: str) -> None:
        self.setVisible(True)
        self.status_lbl.setText(message)
        self.btn_cancel.setEnabled(True)
        self.btn_open_pdf.setEnabled(False)

    def append_line(self, text: str) -> None:
        self.log_view.appendPlainText(text)

    def set_result(self, *, ok: bool, status: str, log: str, pdf_path: str = "") -> None:
        self.setVisible(True)
        self.status_lbl.setText(status)
        self.btn_cancel.setEnabled(False)
        self._last_pdf = pdf_path if ok and pdf_path else ""
        self.btn_open_pdf.setEnabled(bool(self._last_pdf))
        if log:
            self.log_view.setPlainText(log)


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

    def __init__(self, parent: QWidget | None = None, *, dark: bool = True, tab_width: int = 4):
        super().__init__(parent)
        self._dark = dark
        self._tab_width = tab_width
        self._base_point_size = 11
        self._language = "plain"

        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(self._base_point_size)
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

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        p = THEMES["dark" if dark else "light"]
        self.setStyleSheet(
            f"QPlainTextEdit {{"
            f"  background-color: {p['bg']};"
            f"  color: {p['fg']};"
            f"  selection-background-color: {p['selection_bg']};"
            f"  selection-color: {p['selection_fg']};"
            f"  border: none;"
            f"}}"
        )
        self._completer.popup().setStyleSheet(
            f"QListView {{"
            f"  background-color: {p['gutter_bg']};"
            f"  color: {p['fg']};"
            f"  border: 1px solid {p['border']};"
            f"  selection-background-color: {p['selection_bg']};"
            f"  selection-color: {p['selection_fg']};"
            f"}}"
        )
        self.highlighter.set_config(self.highlighter._lang, dark)
        self._highlight_current_line()
        self._gutter.update()

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits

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
        p = THEMES["dark" if self._dark else "light"]
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(p["gutter_bg"]))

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
                    self._gutter.width() - 6,
                    line_h,
                    Qt.AlignmentFlag.AlignRight,
                    str(block_num + 1),
                )
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_num += 1

    def _highlight_current_line(self) -> None:
        p = THEMES["dark" if self._dark else "light"]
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
                len(prefix),
            )
            cur.removeSelectedText()
        cur.insertText(text)
        brace_idx = text.find("{}")
        if brace_idx != -1:
            back = len(text) - (brace_idx + 1)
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
                cur.setPosition(start_pos + len(inner), QTextCursor.MoveMode.KeepAnchor)
            else:
                start_pos = cur.selectionStart()
                cur.insertText(f"{prefix}{selected}{suffix}")
                cur.setPosition(start_pos + len(prefix))
                cur.setPosition(
                    start_pos + len(prefix) + len(selected),
                    QTextCursor.MoveMode.KeepAnchor,
                )
        else:
            pos = cur.position()
            cur.insertText(f"{prefix}{suffix}")
            cur.setPosition(pos + len(prefix))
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
            next_char = doc.characterAt(cur.position()) if cur.position() < doc.characterCount() else ""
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
        self._editor = editor

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(4)

        row_find = QHBoxLayout()
        self.find_input = QLineEdit()
        self.find_input.setPlaceholderText("Buscar…")
        self.case_box = QCheckBox("Aa")
        self.case_box.setToolTip("Distinguir mayúsculas y minúsculas")
        self.btn_prev = QPushButton("↑")
        self.btn_prev.setFixedWidth(28)
        self.btn_prev.setToolTip("Anterior (Shift+Enter)")
        self.btn_next = QPushButton("↓")
        self.btn_next.setFixedWidth(28)
        self.btn_next.setToolTip("Siguiente (Enter)")
        self.status_lbl = QLabel("")
        self.btn_close = QPushButton("✕")
        self.btn_close.setFixedWidth(28)
        self.btn_close.setToolTip("Cerrar (Esc)")

        row_find.addWidget(self.find_input, 1)
        row_find.addWidget(self.case_box)
        row_find.addWidget(self.btn_prev)
        row_find.addWidget(self.btn_next)
        row_find.addWidget(self.status_lbl)
        row_find.addWidget(self.btn_close)

        self._replace_row = QWidget()
        row_rep = QHBoxLayout(self._replace_row)
        row_rep.setContentsMargins(0, 0, 0, 0)
        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Reemplazar con…")
        self.btn_replace = QPushButton("Reemplazar")
        self.btn_replace_all = QPushButton("Reemplazar todo")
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
# Widget reutilizable para incrustar en Lumen (pestaña, panel o ventana)
# ---------------------------------------------------------------------------

class TextEditorWidget(QWidget):
    fileChanged = Signal(str)
    dirtyChanged = Signal(bool)
    saved = Signal(str)
    compiledPdf = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, dark: bool = True):
        super().__init__(parent)
        self._dark = dark
        self._settings = QSettings("Lumen", "Editor")
        self._current_path: Path | None = None
        self._suggested_save_path: Path | None = None
        self._encoding = "utf-8"
        self._newline = "\n"
        self._language = "plain"
        self._manual_language = False
        self._compile_worker: _TexCompileWorker | None = None
        self._recompile_pending = False

        self.editor = CodeEditor(self, dark=dark)
        self.preview = QTextBrowser(self)
        self.preview.setOpenExternalLinks(True)
        self.pdf_preview = PdfPreviewPane(self)
        self.find_bar = FindReplaceBar(self.editor, self)
        self.log_panel = TexLogPanel(self)

        self.right_stack = QStackedWidget(self)
        self.right_stack.addWidget(self.preview)
        self.right_stack.addWidget(self.pdf_preview)
        self.right_stack.setVisible(False)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(180)
        self._preview_timer.timeout.connect(self._render_preview)

        self._auto_compile_timer = QTimer(self)
        self._auto_compile_timer.setSingleShot(True)
        self._auto_compile_timer.setInterval(1500)
        self._auto_compile_timer.timeout.connect(self._auto_compile_tick)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.addWidget(self.editor)
        self.splitter.addWidget(self.right_stack)
        self.splitter.setSizes([600, 480])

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
        self.set_theme(dark)
        self._sync_language_ui()
        self._update_status()

    @property
    def current_path(self) -> Path | None:
        return self._current_path

    @property
    def is_dirty(self) -> bool:
        return self.editor.document().isModified()

    def _build_toolbar(self) -> None:
        self.toolbar = QToolBar("Editor", self)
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
        self.act_wrap = QAction("Ajustar línea", self)
        self.act_wrap.setCheckable(True)
        self.act_wrap.setChecked(True)
        self.act_preview = QAction("Vista previa MD", self)
        self.act_preview.setCheckable(True)
        self.act_preview.setToolTip("Mostrar/ocultar vista previa Markdown (Ctrl+Shift+M)")
        self.act_pdf_preview = QAction("Vista previa PDF", self)
        self.act_pdf_preview.setCheckable(True)
        self.act_pdf_preview.setToolTip("Mostrar/ocultar vista previa PDF al lado")
        self.act_theme = QAction("Tema claro" if self._dark else "Tema oscuro", self)

        for act in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            self.toolbar.addAction(act)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_find)
        self.toolbar.addAction(self.act_wrap)
        self.toolbar.addAction(self.act_preview)
        self.toolbar.addAction(self.act_pdf_preview)
        self.toolbar.addSeparator()

        # Menú LaTeX (las etiquetas con \t muestran el atajo sin registrar QAction duplicadas)
        self.latex_btn = QToolButton(self.toolbar)
        self.latex_btn.setText("LaTeX")
        self.latex_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.latex_menu = QMenu(self.latex_btn)

        a_compile = self.latex_menu.addAction("Compilar .tex\tCtrl+Enter / F5")
        a_compile.triggered.connect(self.compile_tex)
        self.act_auto_compile = QAction("Auto-compilar al editar", self.latex_menu)
        self.act_auto_compile.setCheckable(True)
        self.act_auto_compile.setChecked(False)
        self.latex_menu.addAction(self.act_auto_compile)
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
        self._build_engine_selector()
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_theme)

        self.act_new.triggered.connect(self.new_file)
        self.act_open.triggered.connect(lambda: self.open_file())
        self.act_save.triggered.connect(self.save_file)
        self.act_save_as.triggered.connect(self.save_file_as)
        self.act_find.triggered.connect(lambda: self.find_bar.open_bar(show_replace=False))
        self.act_wrap.toggled.connect(self._set_word_wrap)
        self.act_preview.toggled.connect(self._toggle_preview)
        self.act_pdf_preview.toggled.connect(self._toggle_pdf_preview)
        self.act_theme.triggered.connect(lambda: self.set_theme(not self._dark))

    def _build_engine_selector(self) -> None:
        self.engine_combo = QComboBox(self.toolbar)
        self.engine_combo.setToolTip("Motor LaTeX para compilar")
        self.engine_combo.setMinimumWidth(140)
        self.engine_combo.setMaximumWidth(220)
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
        if idx >= 0 and hasattr(model, "item"):
            item = model.item(idx)
            if item is not None and not item.isEnabled():
                idx = 0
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
            self.editor.setFocus()
            return
        self._settings.setValue("latex/engine", data)
        self.editor.setFocus()

    def _build_status_row(self) -> None:
        self._status_bar = QWidget(self)
        row = QHBoxLayout(self._status_bar)
        row.setContentsMargins(10, 3, 10, 3)
        self.lbl_pos = QLabel()
        self.lbl_counts = QLabel()
        self.lang_combo = QComboBox(self._status_bar)
        self.lang_combo.addItem("Texto plano", "plain")
        self.lang_combo.addItem("LaTeX", "latex")
        self.lang_combo.addItem("Markdown", "markdown")
        self.lang_combo.setToolTip("Cambiar modo de resaltado y atajos")
        self.lbl_meta = QLabel()
        row.addWidget(self.lbl_pos)
        row.addStretch(1)
        row.addWidget(self.lbl_counts)
        row.addSpacing(12)
        row.addWidget(self.lang_combo)
        row.addSpacing(10)
        row.addWidget(self.lbl_meta)

    def _bind_signals(self) -> None:
        self.editor.cursorPositionChanged.connect(self._update_status)
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.document().modificationChanged.connect(self.dirtyChanged.emit)
        self.editor.requestCompletion.connect(self._show_completions)
        self.editor.compileRequested.connect(self.compile_tex)
        self.editor.boldRequested.connect(self.wrap_bold)
        self.editor.italicRequested.connect(self.wrap_italic)
        self.editor.gotoLineRequested.connect(self.goto_line_dialog)
        self.lang_combo.currentIndexChanged.connect(self._on_lang_combo_changed)
        self.log_panel.cancelRequested.connect(self.stop_compile_if_running)
        self.log_panel.openPdfRequested.connect(self._open_compiled_pdf)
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
                lambda s=sc: print(f"[Lumen Editor] Atajo ambiguo: {s.key().toString()}")
            )
            self._shortcuts.append(sc)

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        p = THEMES["dark" if dark else "light"]
        self.editor.set_theme(dark)
        self.preview.document().setDefaultStyleSheet(_build_preview_css(p))
        self.preview.setStyleSheet(
            f"QTextBrowser {{ background-color: {p['preview_bg']}; color: {p['preview_fg']}; border: none; padding: 10px; }}"
        )
        self.pdf_preview.set_theme(dark)
        self._status_bar.setStyleSheet(
            f"QWidget {{ background-color: {p['gutter_bg']}; color: {p['muted']}; border-top: 1px solid {p['border']}; }}"
            f"QComboBox {{ background-color: {p['bg']}; color: {p['fg']}; border: 1px solid {p['border']}; padding: 1px 6px; }}"
        )
        self.find_bar.setStyleSheet(
            f"QWidget {{ background-color: {p['gutter_bg']}; color: {p['fg']}; border-top: 1px solid {p['border']}; }}"
            f"QLineEdit {{ background-color: {p['bg']}; color: {p['fg']}; border: 1px solid {p['border']}; padding: 2px 6px; }}"
        )
        self.log_panel.setStyleSheet(
            f"QWidget {{ background-color: {p['gutter_bg']}; color: {p['fg']}; border-top: 1px solid {p['border']}; }}"
            f"QPlainTextEdit {{ background-color: {p['bg']}; color: {p['fg']}; border: 1px solid {p['border']}; }}"
        )
        self.toolbar.setStyleSheet(
            f"QToolBar {{ background-color: {p['gutter_bg']}; color: {p['fg']}; border-bottom: 1px solid {p['border']}; spacing: 4px; }}"
            f"QToolButton {{ color: {p['fg']}; padding: 4px 8px; }}"
            f"QToolButton:checked {{ background-color: {p['current_line']}; color: {p['accent']}; }}"
            f"QComboBox {{ background-color: {p['bg']}; color: {p['fg']}; border: 1px solid {p['border']}; padding: 2px 6px; }}"
        )
        self.latex_menu.setStyleSheet(
            f"QMenu {{ background-color: {p['gutter_bg']}; color: {p['fg']}; border: 1px solid {p['border']}; }}"
            f"QMenu::item:selected {{ background-color: {p['selection_bg']}; color: {p['selection_fg']}; }}"
        )
        self.act_theme.setText("Tema claro" if dark else "Tema oscuro")
        if self._is_markdown_preview_visible():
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

    def _auto_compile_tick(self) -> None:
        if (
            not self.act_auto_compile.isChecked()
            or self._language != "latex"
            or self._current_path is None
            or self._current_path.suffix.lower() not in {".tex", ".ltx"}
        ):
            return
        if self._compile_worker is not None and self._compile_worker.isRunning():
            self._recompile_pending = True
            return
        self.compile_tex()

    def compile_tex(self) -> None:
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
            )
            return

        engine = str(self.engine_combo.currentData() or "auto")
        self.log_panel.log_view.clear()
        self.log_panel.set_running(f"Compilando {self._current_path.name}…")

        worker = _TexCompileWorker(self._current_path, engine=engine, parent=self)
        self._compile_worker = worker
        worker.progress.connect(
            lambda _s, _t, msg: self.log_panel.append_line(msg)
        )
        worker.finishedResult.connect(self._on_compile_finished)
        worker.start()

    def _on_compile_finished(self, res: dict) -> None:
        ok = bool(res.get("ok"))
        cancelled = bool(res.get("cancelled"))
        engine = res.get("engine") or "LaTeX"
        pdf_path = str(res.get("pdf") or "")
        log = str(res.get("log") or "")
        if ok:
            status = f"Compilado con {engine}: {Path(pdf_path).name}"
            self.log_panel.set_result(
                ok=True, status=status, log=log or "Sin errores.", pdf_path=pdf_path
            )
            if pdf_path:
                self.pdf_preview.load_pdf(pdf_path, keep_scroll=True)
                self._show_pdf_pane()
                self.compiledPdf.emit(pdf_path)
        elif cancelled:
            self.log_panel.set_result(ok=False, status="Compilación cancelada.", log=log)
        else:
            self.log_panel.set_result(
                ok=False, status=f"Error al compilar ({engine})", log=log
            )
        self._compile_worker = None

        if (
            self._recompile_pending
            and self._current_path is not None
            and self._current_path.suffix.lower() in {".tex", ".ltx"}
        ):
            self._recompile_pending = False
            self.compile_tex()

    def stop_compile_if_running(self) -> None:
        worker = self._compile_worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(2000)

    def _open_compiled_pdf(self, pdf_path: str) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(pdf_path))

    # ------------------------------------------------------------------
    # Vista previa (Markdown / PDF), lenguaje y estado
    # ------------------------------------------------------------------

    def _set_word_wrap(self, enabled: bool) -> None:
        mode = (
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if enabled
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.editor.setLineWrapMode(mode)

    def _is_markdown_preview_visible(self) -> bool:
        return (
            self.right_stack.isVisible()
            and self.right_stack.currentWidget() is self.preview
        )

    def _show_markdown_pane(self) -> None:
        self.act_pdf_preview.blockSignals(True)
        self.act_pdf_preview.setChecked(False)
        self.act_pdf_preview.blockSignals(False)
        self.act_preview.blockSignals(True)
        self.act_preview.setChecked(True)
        self.act_preview.blockSignals(False)
        self.right_stack.setCurrentWidget(self.preview)
        self.right_stack.setVisible(True)
        self._render_preview()

    def _show_pdf_pane(self) -> None:
        self.act_preview.blockSignals(True)
        self.act_preview.setChecked(False)
        self.act_preview.blockSignals(False)
        self.act_pdf_preview.blockSignals(True)
        self.act_pdf_preview.setChecked(True)
        self.act_pdf_preview.blockSignals(False)
        self.right_stack.setCurrentWidget(self.pdf_preview)
        self.right_stack.setVisible(True)

    def _toggle_preview(self, enabled: bool) -> None:
        if enabled:
            self._show_markdown_pane()
        elif self.right_stack.currentWidget() is self.preview:
            self.right_stack.setVisible(False)

    def _toggle_pdf_preview(self, enabled: bool) -> None:
        if enabled:
            self._show_pdf_pane()
        elif self.right_stack.currentWidget() is self.pdf_preview:
            self.right_stack.setVisible(False)

    def _render_preview(self) -> None:
        if not self._is_markdown_preview_visible():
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
        if self._is_markdown_preview_visible():
            self._preview_timer.start()
        if (
            self.act_auto_compile.isChecked()
            and self._language == "latex"
            and self._current_path is not None
            and self._current_path.suffix.lower() in {".tex", ".ltx"}
        ):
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
        self.editor.highlighter.set_config(lang, self._dark)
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
            "Lumen — Editor",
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
        self._recompile_pending = False
        self._current_path = None
        self._suggested_save_path = None
        self._encoding = "utf-8"
        self._newline = "\n"
        self.editor.clear()
        self.editor.document().setModified(False)
        self.pdf_preview.clear_document()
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
            QMessageBox.warning(self, "Lumen — Editor", f"No se encontró el archivo:\n{target}")
            return False
        try:
            text, encoding, newline = read_text_file(target)
        except Exception as ex:
            QMessageBox.warning(self, "Lumen — Editor", f"No se pudo leer el archivo:\n{ex}")
            return False

        self._auto_compile_timer.stop()
        self._recompile_pending = False
        self._current_path = target
        self._suggested_save_path = None
        self._encoding = encoding
        self._newline = newline
        self.editor.setPlainText(text)
        self._auto_compile_timer.stop()
        self.editor.document().setModified(False)
        self._apply_language(target)
        self._update_status()
        if self._is_markdown_preview_visible():
            self._render_preview()

        pdf_candidate = target.with_suffix(".pdf")
        if target.suffix.lower() in {".tex", ".ltx"} and pdf_candidate.is_file():
            self.pdf_preview.load_pdf(pdf_candidate, keep_scroll=False)
        else:
            self.pdf_preview.clear_document()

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
            QMessageBox.warning(self, "Lumen — Editor", f"No se pudo guardar:\n{ex}")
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
            QMessageBox.warning(self, "Lumen — Editor", f"No se pudo guardar:\n{ex}")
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
        self._recompile_pending = False
        self._current_path = None
        self._suggested_save_path = Path(suggested_path) if suggested_path else None
        self._encoding = "utf-8"
        self._newline = "\n"
        self.editor.setPlainText(text)
        self.editor.document().setModified(True)
        self.pdf_preview.clear_document()
        self._set_language(language, manual=True)
        self._update_status()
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
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.resize(1160, 720)
        self.editor = TextEditorWidget(self, dark=dark)
        self.setCentralWidget(self.editor)

        self.editor.fileChanged.connect(lambda _p: self._sync_title())
        self.editor.dirtyChanged.connect(lambda _d: self._sync_title())

        if path:
            self.editor.load_path(path)
        self._sync_title()
        self.editor.editor.setFocus()

    def _sync_title(self) -> None:
        name = self.editor.current_path.name if self.editor.current_path else "Sin título"
        mark = "• " if self.editor.is_dirty else ""
        self.setWindowTitle(f"{mark}{name} — Lumen Editor")

    def closeEvent(self, event) -> None:
        if self.editor.maybe_save():
            self.editor.stop_compile_if_running()
            self.editor.pdf_preview.close_document()
            event.accept()
        else:
            event.ignore()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Editor de texto ligero para Lumen")
    parser.add_argument("file", nargs="?", help="Archivo inicial a abrir")
    parser.add_argument("--light", action="store_true", help="Iniciar en tema claro")
    args = parser.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv)
    win = EditorWindow(path=args.file, dark=not args.light)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
