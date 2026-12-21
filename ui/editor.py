"""Editor de texto ligero para Lumen (PySide6, sin dependencias externas).

Uso independiente:
    python ui/editor.py
    python ui/editor.py "notas.md"

Uso integrado en Lumen:
    from ui.editor import TextEditorWidget, EditorWindow
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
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
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTextBrowser,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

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
    "Markdown (*.md *.markdown *.mkd);;"
    "LaTeX (*.tex *.sty *.cls *.bib);;"
    "Texto plano (*.txt);;"
    "Todos los archivos (*)"
)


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
# Editor con números de línea, sangría básica y línea actual resaltada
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
    def __init__(self, parent: QWidget | None = None, *, dark: bool = True, tab_width: int = 4):
        super().__init__(parent)
        self._dark = dark
        self._tab_width = tab_width
        self._base_point_size = 11

        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(self._base_point_size)
        self.setFont(font)
        self._update_tab_stop()
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setWordWrapMode(QTextOption.WrapMode.WordWrap)

        self._gutter = _LineNumberArea(self)
        self.highlighter = LightHighlighter(self.document(), lang="plain", dark=dark)

        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._highlight_current_line)

        self._update_gutter_width(0)
        self.set_theme(dark)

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

    def keyPressEvent(self, event) -> None:
        key = event.key()
        mods = event.modifiers()

        if key == Qt.Key.Key_Tab and not (mods & Qt.KeyboardModifier.ControlModifier):
            self._indent_selection(dedent=False)
            return
        if key == Qt.Key.Key_Backtab:
            self._indent_selection(dedent=True)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not mods:
            line = self.textCursor().block().text()
            leading = line[: len(line) - len(line.lstrip(" \t"))]
            super().keyPressEvent(event)
            if leading:
                self.textCursor().insertText(leading)
            return

        super().keyPressEvent(event)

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

    def __init__(self, parent: QWidget | None = None, *, dark: bool = True):
        super().__init__(parent)
        self._dark = dark
        self._current_path: Path | None = None
        self._encoding = "utf-8"
        self._newline = "\n"
        self._language = "plain"

        self.editor = CodeEditor(self, dark=dark)
        self.preview = QTextBrowser(self)
        self.preview.setOpenExternalLinks(True)
        self.preview.setVisible(False)
        self.find_bar = FindReplaceBar(self.editor, self)

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(180)
        self._preview_timer.timeout.connect(self._render_preview)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.splitter.addWidget(self.editor)
        self.splitter.addWidget(self.preview)
        self.splitter.setSizes([600, 420])

        self._build_toolbar()
        self._build_status_row()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.toolbar)
        layout.addWidget(self.splitter, 1)
        layout.addWidget(self.find_bar)
        layout.addWidget(self._status_bar)

        self._bind_signals()
        self._bind_shortcuts()
        self.set_theme(dark)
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
        self.act_open = QAction("Abrir", self)
        self.act_save = QAction("Guardar", self)
        self.act_save_as = QAction("Guardar como", self)
        self.act_find = QAction("Buscar", self)
        self.act_wrap = QAction("Ajustar línea", self)
        self.act_wrap.setCheckable(True)
        self.act_wrap.setChecked(True)
        self.act_preview = QAction("Vista previa MD", self)
        self.act_preview.setCheckable(True)
        self.act_theme = QAction("Tema claro" if self._dark else "Tema oscuro", self)

        for act in (self.act_new, self.act_open, self.act_save, self.act_save_as):
            self.toolbar.addAction(act)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_find)
        self.toolbar.addAction(self.act_wrap)
        self.toolbar.addAction(self.act_preview)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.act_theme)

        self.act_new.triggered.connect(self.new_file)
        self.act_open.triggered.connect(lambda: self.open_file())
        self.act_save.triggered.connect(self.save_file)
        self.act_save_as.triggered.connect(self.save_file_as)
        self.act_find.triggered.connect(lambda: self.find_bar.open_bar(show_replace=False))
        self.act_wrap.toggled.connect(self._set_word_wrap)
        self.act_preview.toggled.connect(self._toggle_preview)
        self.act_theme.triggered.connect(lambda: self.set_theme(not self._dark))

    def _build_status_row(self) -> None:
        self._status_bar = QWidget(self)
        row = QHBoxLayout(self._status_bar)
        row.setContentsMargins(10, 3, 10, 3)
        self.lbl_pos = QLabel()
        self.lbl_counts = QLabel()
        self.lbl_meta = QLabel()
        row.addWidget(self.lbl_pos)
        row.addStretch(1)
        row.addWidget(self.lbl_counts)
        row.addSpacing(16)
        row.addWidget(self.lbl_meta)

    def _bind_signals(self) -> None:
        self.editor.cursorPositionChanged.connect(self._update_status)
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.document().modificationChanged.connect(self.dirtyChanged.emit)

    def _bind_shortcuts(self) -> None:
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        bindings = [
            (QKeySequence.StandardKey.New, self.new_file),
            (QKeySequence.StandardKey.Open, lambda: self.open_file()),
            (QKeySequence.StandardKey.Save, self.save_file),
            (QKeySequence.StandardKey.SaveAs, self.save_file_as),
            (QKeySequence.StandardKey.Find, lambda: self.find_bar.open_bar(show_replace=False)),
            (QKeySequence.StandardKey.Replace, lambda: self.find_bar.open_bar(show_replace=True)),
            (QKeySequence("Ctrl+Shift+M"), self.act_preview.toggle),
            (QKeySequence.StandardKey.ZoomIn, lambda: self.editor.adjust_zoom(1)),
            (QKeySequence.StandardKey.ZoomOut, lambda: self.editor.adjust_zoom(-1)),
            (QKeySequence("Ctrl+0"), self.editor.reset_zoom),
        ]
        self._shortcuts: list[QShortcut] = []
        for seq, slot in bindings:
            sc = QShortcut(seq, self)
            sc.setContext(ctx)
            sc.activated.connect(slot)
            self._shortcuts.append(sc)

    def set_theme(self, dark: bool) -> None:
        self._dark = dark
        p = THEMES["dark" if dark else "light"]
        self.editor.set_theme(dark)
        self.preview.document().setDefaultStyleSheet(_build_preview_css(p))
        self.preview.setStyleSheet(
            f"QTextBrowser {{ background-color: {p['preview_bg']}; color: {p['preview_fg']}; border: none; padding: 10px; }}"
        )
        self._status_bar.setStyleSheet(
            f"QWidget {{ background-color: {p['gutter_bg']}; color: {p['muted']}; border-top: 1px solid {p['border']}; }}"
        )
        self.find_bar.setStyleSheet(
            f"QWidget {{ background-color: {p['gutter_bg']}; color: {p['fg']}; border-top: 1px solid {p['border']}; }}"
            f"QLineEdit {{ background-color: {p['bg']}; color: {p['fg']}; border: 1px solid {p['border']}; padding: 2px 6px; }}"
        )
        self.toolbar.setStyleSheet(
            f"QToolBar {{ background-color: {p['gutter_bg']}; color: {p['fg']}; border-bottom: 1px solid {p['border']}; spacing: 4px; }}"
            f"QToolButton {{ color: {p['fg']}; padding: 4px 8px; }}"
            f"QToolButton:checked {{ background-color: {p['current_line']}; color: {p['accent']}; }}"
        )
        self.act_theme.setText("Tema claro" if dark else "Tema oscuro")
        if self.preview.isVisible():
            self._render_preview()

    def _set_word_wrap(self, enabled: bool) -> None:
        mode = (
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if enabled
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        self.editor.setLineWrapMode(mode)

    def _toggle_preview(self, enabled: bool) -> None:
        self.preview.setVisible(enabled)
        if enabled:
            self._render_preview()

    def _render_preview(self) -> None:
        if not self.preview.isVisible():
            return
        if self._current_path is not None:
            self.preview.setSearchPaths([str(self._current_path.parent)])
        sb = self.preview.verticalScrollBar()
        pos = sb.value()
        self.preview.setMarkdown(self.editor.toPlainText())
        sb.setValue(pos)

    def _on_text_changed(self) -> None:
        self._update_status()
        if self.preview.isVisible():
            self._preview_timer.start()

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
        self.lbl_meta.setText(
            f"{language_label(self._language)} · {self._encoding.upper()} · {eol}"
        )

    def _apply_language(self, path: Path | None) -> None:
        self._language = detect_language(path)
        self.editor.highlighter.set_config(self._language, self._dark)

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
        self._current_path = None
        self._encoding = "utf-8"
        self._newline = "\n"
        self.editor.clear()
        self.editor.document().setModified(False)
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

        self._current_path = target
        self._encoding = encoding
        self._newline = newline
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self._apply_language(target)
        self._update_status()
        if self.preview.isVisible():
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
            QMessageBox.warning(self, "Lumen — Editor", f"No se pudo guardar:\n{ex}")
            return False
        self.editor.document().setModified(False)
        self._update_status()
        self.saved.emit(str(self._current_path))
        return True

    def save_file_as(self) -> bool:
        start = str(self._current_path) if self._current_path else str(Path.home() / "notas.md")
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
        self._current_path = None
        self._suggested_save_path = Path(suggested_path) if suggested_path else None
        self._encoding = "utf-8"
        self._newline = "\n"
        self.editor.setPlainText(text)
        self.editor.document().setModified(True)
        self._language = language
        self.editor.highlighter.set_config(language, self._dark)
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
        self.resize(1040, 700)
        self.editor = TextEditorWidget(self, dark=dark)
        self.setCentralWidget(self.editor)

        self.editor.fileChanged.connect(lambda _p: self._sync_title())
        self.editor.dirtyChanged.connect(lambda _d: self._sync_title())

        if path:
            self.editor.load_path(path)
        self._sync_title()

    def _sync_title(self) -> None:
        name = self.editor.current_path.name if self.editor.current_path else "Sin título"
        mark = "• " if self.editor.is_dirty else ""
        self.setWindowTitle(f"{mark}{name} — Lumen Editor")

    def closeEvent(self, event) -> None:
        if self.editor.maybe_save():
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
