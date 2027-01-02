"""Diálogos de notas, detalles de libro, búsqueda global y repaso."""
from __future__ import annotations

try:
    from theme import is_dark_theme as _is_dark_theme
except Exception:
    def _is_dark_theme(theme: str) -> bool:
        return theme in ("night", "catppuccin_mocha", "catppuccin_macchiato", "catppuccin_frappe")

import codecs
import html
import re
import time
from pathlib import Path

from PySide6.QtCore import QDate, QEvent, QThreadPool, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit,
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QTabWidget, QTextBrowser, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from config import APP, TEXT_EXTS
from covers import detect_identifier_in_doc, make_cover, store_custom_cover
from PySide6.QtWidgets import QFrame
from pdf_health import health_message, repair_hint
from latex import render_note_html
from arfex_core import (
    format_bibtex, identifier_kind, make_bibkey, normalize_doi,
    normalize_isbn, split_math,
)
from store import Store
from theme import THEMES
from workers import _FetchMetaTask, _NoteRenderTask


class NoteDialog(QDialog):
    def __init__(self, parent, quote: str, note: str = ""):
        super().__init__(parent)
        self._theme = getattr(parent, "app_theme", "night")
        self._render_gen = 0
        self._alive = True
        self.finished.connect(self._cancel_renders)

        self.setWindowTitle("Nota (admite fórmulas LaTeX con $...$)")
        self.resize(500, 380)
        lay = QVBoxLayout(self)
        q = QLabel("“" + (quote[:240] + "…" if len(quote) > 240 else quote) + "”")
        q.setWordWrap(True)
        q.setObjectName("noteQuote")
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(
            "Escribe tu nota… Puedes usar $E=mc^2$ o $$\\int_a^b f(x)\\,dx$$ (Ctrl+Enter para guardar)"
        )
        self.edit.setPlainText(note)
        self.edit.installEventFilter(self)

        self.preview_lbl = QLabel("Vista previa (LaTeX):")
        self.preview_lbl.setObjectName("mutedSmall")
        self.preview = QTextBrowser()
        self.preview.setMaximumHeight(110)
        self.preview.setObjectName("latexPreview")
        # La vista previa compila LaTeX (puede tardar): se espera a que termines de teclear
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(600)
        self._preview_timer.timeout.connect(self._render_preview)
        self.edit.textChanged.connect(lambda: self._update_preview())
        self._update_preview(immediate=True)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(q)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.preview_lbl)
        lay.addWidget(self.preview)
        lay.addWidget(bb)
        self.edit.setFocus()

    def eventFilter(self, obj, event) -> bool:
        if (
            obj is self.edit
            and event.type() == QEvent.KeyPress
            and event.key() in (Qt.Key_Return, Qt.Key_Enter)
            and bool(event.modifiers() & Qt.ControlModifier)
        ):
            self.accept()
            return True
        return super().eventFilter(obj, event)

    def _cancel_renders(self):
        self._alive = False
        self._render_gen += 1
        self._preview_timer.stop()

    def _update_preview(self, immediate: bool = False):
        has_math = any(k != "text" for k, _ in split_math(self.edit.toPlainText()))
        self.preview_lbl.setVisible(has_math)
        self.preview.setVisible(has_math)
        if not has_math:
            self._preview_timer.stop()
            self._render_gen += 1
            self.preview.clear()
        elif immediate:
            self._render_preview()
        else:
            self._preview_timer.start()

    def _render_preview(self):
        text = self.edit.toPlainText()
        theme = self._theme
        pal = THEMES.get(theme, THEMES["night"])
        self._render_gen += 1
        gen = self._render_gen
        self.preview.setHtml(f"<p style='color:{pal['text_muted']};'><i>Renderizando fórmulas…</i></p>")
        task = _NoteRenderTask(gen, lambda: render_note_html(text, theme=theme))
        task.signals.done.connect(self._on_preview_rendered, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    def _on_preview_rendered(self, gen: int, html_out: str):
        if self._alive and gen == self._render_gen:
            self.preview.setHtml(html_out)

    def text(self) -> str:
        return self.edit.toPlainText().strip()


class _TexSourceHighlighter(QSyntaxHighlighter):
    """Resaltado ligero de sintaxis LaTeX sincronizado con el tema activo."""

    def __init__(
        self,
        doc,
        day_mode: bool | None = None,
        *,
        theme: str | None = None,
    ):
        super().__init__(doc)
        from theme import get_syntax_palette

        if theme is not None:
            theme_name = str(theme).strip().lower() or "night"
        elif day_mode is not None:
            theme_name = "day" if day_mode else "night"
        else:
            theme_name = "night"

        syn = get_syntax_palette(theme_name)
        self._rules: list[tuple[re.Pattern, QTextCharFormat, str | None]] = []

        def fmt(hex_color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(hex_color))
            if bold:
                f.setFontWeight(QFont.Bold)
            if italic:
                f.setFontItalic(True)
            return f

        self._rules.append((re.compile(r"\\[a-zA-Z@]+\*?"), fmt(syn["command"]), None))
        self._rules.append((re.compile(r"[{}[\]]"), fmt(syn["brace"]), None))
        self._rules.append((
            re.compile(
                r"\\(?:part|chapter|section|subsection|subsubsection|paragraph)"
                r"\*?(?:\s*\[[^\]]*\])?(?:\s*\{[^}]*\})?"
            ),
            fmt(syn["heading"], bold=True),
            None,
        ))
        self._rules.append((
            re.compile(
                r"\\(?:cite[tp]?|ref|eqref|label|url|href)\*?(?:\s*\[[^\]]*\])?(?:\s*\{[^}]*\})?"
            ),
            fmt(syn["link"]),
            None,
        ))
        self._rules.append((re.compile(r"\\(?:begin|end)\s*\{[^}]+\}"), fmt(syn["keyword"], bold=True), None))
        self._rules.append((
            re.compile(r"\$\$(?:\\.|[^$\\])*\$\$|(?<!\\)(?:\\\\)*\$(?:\\.|[^$\\])+\$"),
            fmt(syn["math"]),
            "dollar",
        ))
        self._rules.append((re.compile(r"(?<!\\)(?:\\\\)*%.*$"), fmt(syn["comment"], italic=True), "comment"))

    def highlightBlock(self, text: str):
        for rx, tf, marker in self._rules:
            for m in rx.finditer(text):
                start, end = m.span()
                if marker == "comment":
                    idx = text.find("%", start, end)
                    if idx >= 0:
                        start = idx
                elif marker == "dollar":
                    idx = text.find("$", start, end)
                    if idx >= 0:
                        start = idx
                if end > start:
                    self.setFormat(start, end - start, tf)


class BookDetailDialog(QDialog):
    readRequested = Signal(str)
    openEditorRequested = Signal(str)
    compileRequested = Signal(str)
    ocrRequested = Signal(str)

    def __init__(self, parent, store: Store, path: str):
        super().__init__(parent)
        self.store = store
        self.path = path
        self.row = store.get(path)
        if self.row is None:
            raise ValueError(f"No se encontró el documento en la biblioteca: {path}")
        self._cover_path = self.row["custom_cover"] or ""
        self._is_text = Path(path).suffix.lower() in TEXT_EXTS
        self._sibling_pdf = ""
        self.setWindowTitle(self.row["title"])
        self.resize(780, 620) if self._is_text else self.resize(680, 560)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(150, 210)
        self.cover_lbl.setAlignment(Qt.AlignCenter)
        self.cover_lbl.setObjectName("coverFrame")
        self._refresh_cover()
        b_cover = QPushButton("Cambiar portada…")
        b_cover.setFixedWidth(150)
        b_cover.setAutoDefault(False)
        b_cover.clicked.connect(self._pick_cover)
        cover_col = QVBoxLayout()
        cover_col.addWidget(self.cover_lbl, 0, Qt.AlignHCenter)
        cover_col.addWidget(b_cover, 0, Qt.AlignHCenter)
        cover_col.addStretch(1)

        self.title_e = QLineEdit(self.row["title"])
        self.author_e = QLineEdit(self.row["author"] or "")
        self.year_e = QLineEdit(self.row["year"] or "")
        self.year_e.setPlaceholderText("ej. 2024")
        self.year_e.setMaxLength(4)
        self.bibkey_e = QLineEdit(self.row["bibkey"] or "")
        self.bibkey_e.setPlaceholderText("auto si se deja vacío")
        b_gen_bib = QPushButton("Generar")
        b_gen_bib.setAutoDefault(False)
        b_gen_bib.setToolTip("Genera una clave BibTeX a partir de autor, año y título")
        b_gen_bib.clicked.connect(self._generate_bibkey)
        b_copy_bib = QPushButton("Copiar BibTeX")
        b_copy_bib.setAutoDefault(False)
        b_copy_bib.setToolTip("Copia la entrada @article/@book/@misc lista para Overleaf")
        b_copy_bib.clicked.connect(self._copy_bibtex)
        bib_row = QHBoxLayout()
        bib_row.addWidget(self.bibkey_e, 1)
        bib_row.addWidget(b_gen_bib)
        bib_row.addWidget(b_copy_bib)

        self.venue_e = QLineEdit(self.row["venue"] or "")
        self.venue_e.setPlaceholderText("revista (artículos) o editorial (libros)")
        self.identifier_e = QLineEdit(self.row["identifier"] or "")
        self.identifier_e.setPlaceholderText("ISBN o DOI (opcional)")
        b_detect = QPushButton("Detectar")
        b_detect.setAutoDefault(False)
        if self._is_text:
            b_detect.setEnabled(False)
            b_detect.setToolTip("No aplica a archivos fuente (.tex); puedes escribir el ISBN/DOI manualmente.")
        else:
            b_detect.setToolTip("Busca un ISBN o DOI en las primeras páginas del archivo")
            b_detect.clicked.connect(self._detect_identifier)
        self.b_fetch = QPushButton("Buscar en línea")
        self.b_fetch.setAutoDefault(False)
        self.b_fetch.setToolTip("Rellena título, autor, año y portada (CrossRef / Google Books / OpenLibrary)")
        self.b_fetch.clicked.connect(self._fetch_online)
        id_row = QHBoxLayout()
        id_row.addWidget(self.identifier_e, 1)
        id_row.addWidget(b_detect)
        id_row.addWidget(self.b_fetch)
        self.subject_e = QComboBox()
        self.subject_e.setEditable(True)
        self.subject_e.addItems(store.distinct_values("subject"))
        self.subject_e.setCurrentText(self.row["subject"] or "")
        self.semester_e = QComboBox()
        self.semester_e.setEditable(True)
        self.semester_e.addItems(store.distinct_values("semester"))
        self.semester_e.setCurrentText(self.row["semester"] or "")
        self.tags_e = QLineEdit(self.row["tags"] or "")
        self.tags_e.setPlaceholderText("etiquetas separadas por comas, p. ej.: examen, lectura base")

        self.task_chk = QCheckBox("Tiene tarea / pendiente asociado")
        self.task_chk.setChecked(bool(self.row["task_desc"]))
        self.task_e = QLineEdit(self.row["task_desc"] or "")
        self.task_e.setPlaceholderText("Descripción de la tarea o pendiente")
        self.done_chk = QCheckBox("Completada")
        self.done_chk.setChecked(bool(self.row["task_done"]))
        self.due_e = QDateEdit(calendarPopup=True)
        self.due_e.setDisplayFormat("yyyy-MM-dd")
        self.due_e.setMinimumDate(QDate(1970, 1, 1))
        if self.row["due_date"]:
            qd = QDate.fromString(
                time.strftime("%Y-%m-%d", time.localtime(self.row["due_date"])), "yyyy-MM-dd"
            )
            self.due_e.setDate(qd if qd.isValid() else QDate.currentDate())
        else:
            self.due_e.setDate(QDate.currentDate())
        self._toggle_task_fields(self.task_chk.isChecked())
        self.task_chk.toggled.connect(self._toggle_task_fields)

        form = QFormLayout()
        form.addRow("Título:", self.title_e)
        form.addRow("Autor:", self.author_e)
        form.addRow("Año:", self.year_e)
        form.addRow("ISBN/DOI:", id_row)
        form.addRow("Revista / editorial:", self.venue_e)
        form.addRow("BibTeX:", bib_row)
        form.addRow("Materia:", self.subject_e)
        form.addRow("Semestre:", self.semester_e)
        form.addRow("Etiquetas:", self.tags_e)
        form.addRow(self.task_chk)
        form.addRow("Pendiente:", self.task_e)
        form.addRow("Fecha límite:", self.due_e)
        form.addRow(self.done_chk)

        self.info_lbl = QLabel()
        self.info_lbl.setObjectName("mutedInfo")
        self.info_lbl.setWordWrap(True)

        top = QHBoxLayout()
        top.addLayout(cover_col)
        col2 = QVBoxLayout()
        col2.addLayout(form)
        col2.addWidget(self.info_lbl)
        row_keys = set(self.row.keys())
        h_status = (self.row["health_status"] if "health_status" in row_keys else "") or ""
        h_detail = (self.row["health_detail"] if "health_detail" in row_keys else "") or ""
        if h_status == "severe":
            health_box = QFrame()
            health_box.setObjectName("pdfHealthBox")
            health_box.setStyleSheet(
                "#pdfHealthBox {"
                " background-color: rgba(217, 68, 68, 28);"
                " border: 1px solid rgba(217, 68, 68, 120);"
                " border-left: 3px solid #D94444;"
                " border-radius: 6px;"
                "}"
            )
            hb_lay = QVBoxLayout(health_box)
            hb_lay.setContentsMargins(10, 8, 10, 8)
            hb_lay.setSpacing(4)
            h_msg = QLabel(health_message("severe", h_detail))
            h_msg.setWordWrap(True)
            h_msg.setStyleSheet("font-weight: 600; background: transparent; border: none;")
            hb_lay.addWidget(h_msg)
            if h_detail:
                h_det = QLabel(h_detail)
                h_det.setObjectName("mutedInfo")
                h_det.setWordWrap(True)
                h_det.setTextInteractionFlags(Qt.TextSelectableByMouse)
                h_det.setStyleSheet("font-size: 11px; background: transparent; border: none;")
                hb_lay.addWidget(h_det)
            hint_txt = repair_hint("severe", self.path)
            if hint_txt:
                h_hint = QLabel(hint_txt)
                h_hint.setObjectName("mutedInfo")
                h_hint.setWordWrap(True)
                h_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
                h_hint.setStyleSheet("font-size: 11px; background: transparent; border: none;")
                hb_lay.addWidget(h_hint)
            col2.addWidget(health_box)
        elif h_status == "minor":
            minor_txt = health_message("minor", h_detail)
            if h_detail:
                minor_txt += f"\n{h_detail}"
            h_minor = QLabel(minor_txt)
            h_minor.setObjectName("mutedInfo")
            h_minor.setWordWrap(True)
            h_minor.setTextInteractionFlags(Qt.TextSelectableByMouse)
            h_minor.setStyleSheet("font-size: 11px;")
            col2.addWidget(h_minor)
        t_status = (self.row["text_status"] if "text_status" in row_keys else "") or ""
        if t_status == "image_only" and str(self.path).lower().endswith(".pdf"):
            ocr_box = QFrame()
            ocr_box.setObjectName("pdfTextStatusBox")
            ocr_box.setStyleSheet(
                "#pdfTextStatusBox {"
                " background-color: rgba(232, 168, 56, 28);"
                " border: 1px solid rgba(232, 168, 56, 120);"
                " border-left: 3px solid #E8A838;"
                " border-radius: 6px;"
                "}"
            )
            ob_lay = QVBoxLayout(ocr_box)
            ob_lay.setContentsMargins(10, 8, 10, 8)
            ob_lay.setSpacing(4)
            o_msg = QLabel("PDF de solo imágenes (sin capa de texto)")
            o_msg.setWordWrap(True)
            o_msg.setStyleSheet("font-weight: 600; background: transparent; border: none;")
            ob_lay.addWidget(o_msg)
            o_hint = QLabel(
                "No se puede buscar ni subrayar texto hasta aplicar OCR. "
                "Pulsa «Aplicar OCR…» (o Ctrl+Shift+O al leer) para generar una copia buscable con Tesseract."
            )
            o_hint.setObjectName("mutedInfo")
            o_hint.setWordWrap(True)
            o_hint.setStyleSheet("font-size: 11px; background: transparent; border: none;")
            ob_lay.addWidget(o_hint)
            ocr_btn_row = QHBoxLayout()
            ocr_btn_row.setContentsMargins(0, 2, 0, 0)
            b_ocr = QPushButton("Aplicar OCR…")
            b_ocr.setAutoDefault(False)
            if not Path(self.path).exists():
                b_ocr.setEnabled(False)
                b_ocr.setToolTip("Archivo no encontrado en disco")
            b_ocr.clicked.connect(lambda _c=False: self.ocrRequested.emit(self.path))
            ocr_btn_row.addWidget(b_ocr)
            ocr_btn_row.addStretch(1)
            ob_lay.addLayout(ocr_btn_row)
            col2.addWidget(ocr_box)
        top.addLayout(col2, 1)

        lay = QVBoxLayout(self)
        if self._is_text:
            tabs = QTabWidget()
            tabs.setObjectName("dialogTabs")
            meta_tab = QWidget()
            top.setContentsMargins(12, 12, 12, 12)
            meta_tab.setLayout(top)
            tabs.addTab(meta_tab, "Detalles")

            code_tab = QWidget()
            code_lay = QVBoxLayout(code_tab)
            code_lay.setContentsMargins(12, 12, 12, 12)
            code_hdr = QHBoxLayout()
            self._code_info_lbl = QLabel()
            self._code_info_lbl.setObjectName("mutedInfo")
            b_reload_src = QPushButton("Recargar")
            b_reload_src.setAutoDefault(False)
            b_reload_src.setToolTip("Vuelve a leer el archivo y comprueba si ya existe el PDF hermano")
            b_reload_src.clicked.connect(self._refresh_source_and_sibling)
            b_copy_src = QPushButton("Copiar código")
            b_copy_src.setAutoDefault(False)
            b_copy_src.clicked.connect(self._copy_source)
            self._wrap_chk = QCheckBox("Ajustar líneas")
            self._wrap_chk.setChecked(True)
            self._wrap_chk.toggled.connect(self._toggle_source_wrap)
            code_hdr.addWidget(self._code_info_lbl, 1)
            code_hdr.addWidget(self._wrap_chk)
            code_hdr.addWidget(b_reload_src)
            code_hdr.addWidget(b_copy_src)

            self.source_view = QPlainTextEdit()
            self.source_view.setReadOnly(True)
            mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)
            mono.setPointSize(max(9, mono.pointSize()))
            self.source_view.setFont(mono)
            self.source_view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
            app_theme = getattr(parent, "app_theme", None)
            if app_theme is None:
                app_theme = getattr(getattr(parent, "library", None), "_theme", "night")
            self._highlighter = _TexSourceHighlighter(
                self.source_view.document(), theme=app_theme
            )

            code_lay.addLayout(code_hdr)
            code_lay.addWidget(self.source_view, 1)
            tabs.addTab(code_tab, "Código fuente")
            lay.addWidget(tabs, 1)
        else:
            pct = int(round((self.row["progress"] or 0) * 100))
            self.info_lbl.setText(f"Progreso de lectura: {pct} %")
            lay.addLayout(top)

        self.b_read = QPushButton("Leer")
        b_save = QPushButton("Guardar")
        b_save.setAutoDefault(False)
        b_close = QPushButton("Cerrar")
        b_close.setAutoDefault(False)
        btns = QHBoxLayout()
        btns.addWidget(b_save)
        btns.addStretch(1)
        btns.addWidget(b_close)

        if self._is_text:
            self.b_read.setVisible(False)
            self.b_read.setDefault(False)
            self.b_read.setAutoDefault(False)
            b_compile = QPushButton("Compilar .tex…")
            b_compile.setAutoDefault(False)
            b_compile.clicked.connect(lambda: self.compileRequested.emit(self.path))
            b_editor = QPushButton("Abrir en editor")
            b_editor.setAutoDefault(False)
            b_editor.setToolTip("Abre el archivo fuente en tu editor externo o predeterminado del sistema")
            b_editor.clicked.connect(lambda: self.openEditorRequested.emit(self.path))
            self.b_open_pdf = QPushButton("Abrir PDF hermano")
            self.b_open_pdf.clicked.connect(self._open_sibling_pdf)
            btns.addWidget(b_compile)
            btns.addWidget(b_editor)
            btns.addWidget(self.b_open_pdf)
            self._refresh_source_and_sibling()
        else:
            self.b_read.setDefault(True)
            btns.addWidget(self.b_read)

        lay.addLayout(btns)

        b_save.clicked.connect(self._save)
        b_close.clicked.connect(self.reject)
        if not self._is_text:
            self.b_read.clicked.connect(self._read)

        self._alive = True
        self.finished.connect(lambda _res: setattr(self, "_alive", False))

    def _toggle_source_wrap(self, on: bool):
        if hasattr(self, "source_view"):
            self.source_view.setLineWrapMode(
                QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap
            )

    def _copy_source(self):
        if hasattr(self, "source_view"):
            QApplication.clipboard().setText(self.source_view.toPlainText())
            QMessageBox.information(self, APP, "Código fuente copiado al portapapeles.")

    def _refresh_source_and_sibling(self):
        p = Path(self.path)
        sib = p.with_suffix(".pdf")
        if sib.is_file():
            self._sibling_pdf = str(sib.resolve())
            self.info_lbl.setText(f"Archivo fuente LaTeX · PDF hermano: {sib.name}")
            self.b_open_pdf.setEnabled(True)
            self.b_open_pdf.setToolTip(f"Abrir {sib}")
            self.b_open_pdf.setDefault(True)
        else:
            self._sibling_pdf = ""
            self.info_lbl.setText(f"Archivo fuente LaTeX · Sin PDF hermano ({sib.name} no encontrado)")
            self.b_open_pdf.setEnabled(False)
            self.b_open_pdf.setToolTip(f"Compila este .tex para generar {sib.name}")
            self.b_open_pdf.setDefault(False)

        if not hasattr(self, "source_view"):
            return
        max_bytes = 512_000
        try:
            raw = p.read_bytes()
            truncated = len(raw) > max_bytes
            chunk = raw[:max_bytes] if truncated else raw
            try:
                decoder = codecs.getincrementaldecoder("utf-8")("strict")
                text = decoder.decode(chunk, final=not truncated)
                enc = "UTF-8"
            except UnicodeDecodeError:
                text = chunk.decode("latin-1", errors="replace")
                enc = "Latin-1"
            self.source_view.setPlainText(text)
            n_lines = text.count("\n") + (1 if text else 0)
            size_kb = len(raw) / 1024
            note = f"{p.name} · {size_kb:.1f} KB · {n_lines} líneas · {enc}"
            if truncated:
                note += " · vista previa limitada a 500 KB"
            self._code_info_lbl.setText(note)
        except OSError as ex:
            self.source_view.setPlainText("")
            self._code_info_lbl.setText(f"No se pudo leer el archivo: {ex}")

    def _open_sibling_pdf(self):
        if not self._sibling_pdf or not Path(self._sibling_pdf).is_file():
            self._refresh_source_and_sibling()
            return
        target = self._sibling_pdf
        self._save()
        self.readRequested.emit(target)

    def _generate_bibkey(self):
        key = make_bibkey(self.author_e.text(), self.year_e.text(), self.title_e.text())
        self.bibkey_e.setText(key)

    def _copy_bibtex(self):
        if not self.bibkey_e.text().strip():
            self._generate_bibkey()
        bib = format_bibtex(
            title=self.title_e.text().strip(),
            author=self.author_e.text().strip(),
            year=self.year_e.text().strip(),
            identifier=self.identifier_e.text().strip(),
            bibkey=self.bibkey_e.text().strip(),
            venue=self.venue_e.text().strip(),
        )
        QApplication.clipboard().setText(bib)
        QMessageBox.information(self, APP, f"Cita BibTeX copiada:\n\n{bib}")

    def _detect_identifier(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            found = detect_identifier_in_doc(self.path)
        finally:
            QApplication.restoreOverrideCursor()
        if not found:
            QMessageBox.information(self, APP, "No se detectó ningún ISBN o DOI en las primeras páginas.")
            return
        self.identifier_e.setText(found)

    def _fetch_online(self):
        ident = self.identifier_e.text().strip()
        if not ident:
            QMessageBox.information(self, APP, "Escribe primero un ISBN/DOI, o usa «Detectar».")
            return
        self.b_fetch.setEnabled(False)
        self.b_fetch.setText("Buscando…")
        task = _FetchMetaTask(self.path, ident)
        task.signals.done.connect(
            lambda meta, cover, err, raw=ident: self._on_meta_fetched(raw, meta, cover, err),
            Qt.QueuedConnection,
        )
        QThreadPool.globalInstance().start(task)

    def _on_meta_fetched(self, ident: str, meta: dict, new_cover: str, err: str):
        if not self._alive:
            return
        self.b_fetch.setEnabled(True)
        self.b_fetch.setText("Buscar en línea")
        if err:
            QMessageBox.warning(self, APP, err)
            return
        if not identifier_kind(ident):
            details = [f"«{meta.get('title', '')}»"]
            if meta.get("author"):
                details.append(str(meta["author"]))
            extra = " · ".join(str(x) for x in (meta.get("year"), meta.get("venue")) if x)
            if extra:
                details.append(extra)
            resp = QMessageBox.question(
                self,
                APP,
                "Resultado encontrado:\n\n" + "\n".join(details) + "\n\n¿Reemplazar los datos actuales con estos?",
            )
            if resp != QMessageBox.Yes:
                return
        else:
            self.identifier_e.setText(self._canonical_identifier(ident))
        if meta.get("title"):
            self.title_e.setText(meta["title"])
        if meta.get("author"):
            self.author_e.setText(meta["author"])
        if meta.get("year"):
            self.year_e.setText(meta["year"])
        if meta.get("venue"):
            self.venue_e.setText(meta["venue"])
        if not self.bibkey_e.text().strip():
            self._generate_bibkey()
        if new_cover:
            self._cover_path = new_cover
            self._refresh_cover()

    @staticmethod
    def _canonical_identifier(text: str) -> str:
        """DOI sin prefijo de URL, ISBN sin guiones; otro texto se deja tal cual."""
        t = (text or "").strip()
        return normalize_doi(t) or normalize_isbn(t) or t

    def _toggle_task_fields(self, on: bool):
        self.task_e.setEnabled(on)
        self.due_e.setEnabled(on)
        self.done_chk.setEnabled(on)

    def _refresh_cover(self):
        title = self.title_e.text() if hasattr(self, "title_e") else self.row["title"]
        pm = make_cover(self.path, title, self._cover_path)
        if pm.isNull():
            self.cover_lbl.clear()
            return
        self.cover_lbl.setPixmap(pm.scaled(146, 206, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _pick_cover(self):
        f, _ = QFileDialog.getOpenFileName(
            self,
            "Elegir imagen de portada",
            str(Path.home()),
            "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not f:
            return
        try:
            self._cover_path = store_custom_cover(self.path, f)
        except ValueError as ex:
            QMessageBox.warning(self, APP, str(ex))
            return
        self._refresh_cover()

    def _save(self):
        due = 0.0
        if self.task_chk.isChecked():
            qd = self.due_e.date()
            try:
                due = time.mktime((qd.year(), qd.month(), qd.day(), 0, 0, 0, 0, 0, -1))
            except (OverflowError, ValueError):
                due = 0.0
        self.store.update_meta(
            self.path,
            title=self.title_e.text().strip() or self.row["title"],
            author=self.author_e.text().strip(),
            subject=self.subject_e.currentText().strip(),
            semester=self.semester_e.currentText().strip(),
            tags=", ".join(t.strip() for t in self.tags_e.text().split(",") if t.strip()),
            task_desc=self.task_e.text().strip() if self.task_chk.isChecked() else "",
            task_done=int(self.done_chk.isChecked()),
            due_date=due,
            custom_cover=self._cover_path,
            identifier=self._canonical_identifier(self.identifier_e.text()),
            bibkey=self.bibkey_e.text().strip(),
            year=self.year_e.text().strip(),
            venue=self.venue_e.text().strip(),
        )
        updated = self.store.get(self.path)
        if updated is not None:
            self.row = updated
            self.setWindowTitle(self.row["title"])
        self.accept()

    def _read(self):
        self._save()
        self.readRequested.emit(self.path)


class GlobalSearchDialog(QDialog):
    navigate = Signal(str, int)  # path, página (0-indexada)

    def __init__(self, parent, store: Store):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Buscar en toda la biblioteca")
        self.resize(640, 480)

        self.q = QLineEdit(placeholderText="Escribe una palabra o frase…")
        self.q.setClearButtonEnabled(True)
        self.q.returnPressed.connect(self.do_search)
        b = QPushButton("Buscar")
        b.setAutoDefault(False)
        b.clicked.connect(self.do_search)
        top = QHBoxLayout()
        top.addWidget(self.q, 1)
        top.addWidget(b)

        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.setSpacing(2)
        self.results.itemActivated.connect(self._go)
        self.results.currentItemChanged.connect(lambda cur, _prev: self.b_open.setEnabled(cur is not None))

        self.status = QLabel()
        self.status.setObjectName("mutedInfo")
        self.b_open = QPushButton("Abrir")
        self.b_open.setEnabled(False)
        self.b_open.setAutoDefault(False)
        self.b_open.clicked.connect(lambda: self._go(self.results.currentItem()))
        b_close = QPushButton("Cerrar")
        b_close.setAutoDefault(False)
        b_close.clicked.connect(self.reject)

        bot = QHBoxLayout()
        bot.addWidget(self.status, 1)
        bot.addWidget(self.b_open)
        bot.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.results, 1)
        lay.addLayout(bot)
        self.q.setFocus()

    def do_search(self):
        text = self.q.text().strip()
        self.results.clear()
        self.b_open.setEnabled(False)
        if len(text) < 2:
            self.status.setText("Escribe al menos 2 caracteres.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            rows = self.store.search_library(text)
        except Exception as ex:
            self.status.setText(f"No se pudo completar la búsqueda: {ex}")
            return
        finally:
            QApplication.restoreOverrideCursor()
        for r in rows:
            snippet = " ".join((r["snippet"] or "").split())
            it = QListWidgetItem(f"{r['title']}  ·  p. {r['page'] + 1}\n{snippet}")
            it.setData(Qt.UserRole, (r["path"], r["page"]))
            self.results.addItem(it)
        n = len(rows)
        self.status.setText(f"{n} resultado(s)" if n else "Sin resultados en los libros indexados.")

    def _go(self, it):
        if it is None:
            return
        data = it.data(Qt.UserRole)
        if not data:
            return
        path, page = data
        self.navigate.emit(path, page)
        self.accept()


class StudyReviewDialog(QDialog):
    """Reúne todas las anotaciones por materia o semestre y permite saltar al libro."""
    navigate = Signal(str, float)  # path, frac

    def __init__(self, parent, store: Store):
        super().__init__(parent)
        self.store = store
        self._all_rows: list = []
        self.setWindowTitle("Repaso de anotaciones por materia / semestre")
        self.resize(860, 560)

        self.subj_cb = QComboBox()
        self.subj_cb.addItem("Todas las materias", "")
        for s in store.distinct_values("subject"):
            self.subj_cb.addItem(s, s)

        self.sem_cb = QComboBox()
        self.sem_cb.addItem("Todos los semestres", "")
        for s in store.distinct_values("semester"):
            self.sem_cb.addItem(s, s)

        self.search_e = QLineEdit(placeholderText="Filtrar por texto en cita o nota…")
        self.search_e.setClearButtonEnabled(True)

        top = QHBoxLayout()
        top.addWidget(QLabel("Materia:"))
        top.addWidget(self.subj_cb)
        top.addWidget(QLabel("Semestre:"))
        top.addWidget(self.sem_cb)
        top.addWidget(self.search_e, 1)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Cita / libro", "Tipo"])
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.itemActivated.connect(self._go)
        self.tree.currentItemChanged.connect(self._show_detail)

        self.detail = QTextBrowser()
        self.detail.document().setDocumentMargin(10)
        self.detail.setPlaceholderText("Selecciona una anotación para ver el detalle y sus fórmulas LaTeX.")

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 1)

        self.status_lbl = QLabel()
        self.status_lbl.setObjectName("mutedInfo")
        b_exp = QPushButton("Exportar .md")
        b_exp.setAutoDefault(False)
        b_exp.clicked.connect(self.export_filtered_md)
        self.b_open = QPushButton("Ir a esta página")
        self.b_open.setEnabled(False)
        self.b_open.setAutoDefault(False)
        self.b_open.clicked.connect(lambda: self._go(self.tree.currentItem()))
        b_close = QPushButton("Cerrar")
        b_close.setAutoDefault(False)
        b_close.clicked.connect(self.accept)

        bot = QHBoxLayout()
        bot.addWidget(self.status_lbl, 1)
        bot.addWidget(b_exp)
        bot.addWidget(self.b_open)
        bot.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        lay.addLayout(bot)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(120)
        self._filter_timer.timeout.connect(lambda: self.refresh(reload_db=False))

        self.subj_cb.currentIndexChanged.connect(lambda: self.refresh(reload_db=False))
        self.sem_cb.currentIndexChanged.connect(lambda: self.refresh(reload_db=False))
        self.search_e.textChanged.connect(lambda: self._filter_timer.start())

        self._theme = getattr(parent, "app_theme", "night")
        self._detail_gen = 0
        self._alive = True
        self.finished.connect(self._cancel_renders)
        self.refresh(reload_db=True)

    def _filtered_by_book(self) -> tuple[dict[str, list], int]:
        subj = self.subj_cb.currentData()
        sem = self.sem_cb.currentData()
        q = self.search_e.text().lower().strip()

        by_book: dict[str, list] = {}
        count = 0
        for r in self._all_rows:
            if subj and (r["subject"] or "") != subj:
                continue
            if sem and (r["semester"] or "") != sem:
                continue
            hay = f"{r['book_title']} {r['text'] or ''} {r['note'] or ''}".lower()
            if q and q not in hay:
                continue
            by_book.setdefault(r["path"], []).append(r)
            count += 1
        return by_book, count

    def refresh(self, reload_db: bool = True):
        if reload_db:
            self._all_rows = list(self.store.all_anns_with_books())
        self.tree.clear()
        self.b_open.setEnabled(False)
        by_book, count = self._filtered_by_book()

        kind_lbl = {"highlight": "Resaltado", "underline": "Subrayado", "strike": "Tachado"}
        for rows in by_book.values():
            title = rows[0]["book_title"]
            meta = " · ".join(x for x in (rows[0]["subject"], rows[0]["semester"]) if x)
            parent = QTreeWidgetItem([f"{title}" + (f" ({meta})" if meta else ""), f"{len(rows)}"])
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            parent.setFirstColumnSpanned(False)
            for r in rows:
                txt = " ".join((r["text"] or "").split())
                short = txt if len(txt) <= 95 else txt[:92] + "…"
                if r["note"]:
                    short += "  ✎"
                child = QTreeWidgetItem([short, kind_lbl.get(r["kind"], r["kind"])])
                child.setData(0, Qt.UserRole, dict(r))
                parent.addChild(child)
            self.tree.addTopLevelItem(parent)
            parent.setExpanded(True)

        self.status_lbl.setText(f"{count} anotación(es) en {len(by_book)} libro(s)")

    def _cancel_renders(self):
        self._alive = False
        self._detail_gen += 1
        self._filter_timer.stop()

    def _show_detail(self, it, _prev=None):
        self._detail_gen += 1
        gen = self._detail_gen
        data = it.data(0, Qt.UserRole) if it else None
        self.b_open.setEnabled(bool(data))
        if not data:
            self.detail.clear()
            return
        pal = THEMES.get(self._theme, THEMES["night"])
        title = html.escape(data.get("book_title") or "")
        quote = html.escape(data.get("text") or "").replace("\n", "<br>")
        note = data.get("note") or ""
        header = (
            f"<p><b>{title}</b></p>"
            f"<blockquote style='border-left:3px solid {pal['accent_fg']};"
            f"padding-left:8px;color:{pal['text_muted']};'>{quote}</blockquote>"
        )
        if not note:
            self.detail.setHtml(header)
            return
        if not any(k != "text" for k, _ in split_math(note)):
            self.detail.setHtml(header + f"<p><b>Nota:</b><br>{render_note_html(note, theme=self._theme)}</p>")
            return
        self.detail.setHtml(header + f"<p style='color:{pal['text_muted']};'><i>Renderizando fórmulas…</i></p>")
        theme = self._theme
        task = _NoteRenderTask(
            gen,
            lambda: header + f"<p><b>Nota:</b><br>{render_note_html(note, theme=theme)}</p>",
        )
        task.signals.done.connect(self._on_detail_rendered, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    def _on_detail_rendered(self, gen: int, html_out: str):
        if self._alive and gen == self._detail_gen:
            self.detail.setHtml(html_out)

    def _go(self, it):
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            return
        self.navigate.emit(data["path"], float(data.get("frac") or 0.0))
        self.accept()

    def export_filtered_md(self):
        subj = self.subj_cb.currentData()
        sem = self.sem_cb.currentData()
        by_book, _count = self._filtered_by_book()

        if not by_book:
            QMessageBox.information(self, APP, "No hay anotaciones visibles para exportar.")
            return

        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Exportar repaso a Markdown",
            str(Path.home() / "repaso_anotaciones.md"),
            "Markdown (*.md)",
        )
        if not dest:
            return
        if not dest.lower().endswith(".md"):
            dest += ".md"

        title_bits = [b for b in (subj, sem) if b]
        header = "# Repaso de anotaciones" + (f" — {' · '.join(title_bits)}" if title_bits else "")
        lines = [header, ""]
        for rows in by_book.values():
            lines.append(f"## {rows[0]['book_title']}")
            if rows[0]["book_author"]:
                lines.append(f"*{rows[0]['book_author']}*")
            lines.append("")
            for r in rows:
                if r["text"]:
                    quoted = "\n".join(f"> {ln}" for ln in str(r["text"]).splitlines())
                    lines.append(quoted)
                if r["note"]:
                    lines.append(f"\n**Nota:** {r['note']}")
                lines.append("")

        try:
            Path(dest).write_text("\n".join(lines), encoding="utf-8")
        except OSError as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el archivo:\n{ex}")
            return
        QMessageBox.information(self, APP, f"Anotaciones exportadas en:\n{dest}")

# ────────────────────────── Edición en lote de libros ─────────────────────────
class BatchEditDialog(QDialog):
    """Edita metadatos, etiquetas, favorito y categorías de varios libros a la vez."""

    def __init__(self, parent, store, paths: list[str]):
        super().__init__(parent)
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (
            QCheckBox,
            QComboBox,
            QDialogButtonBox,
            QFormLayout,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QListWidget,
            QListWidgetItem,
            QTreeWidget,
            QTreeWidgetItem,
            QVBoxLayout,
        )

        self._Qt = Qt
        self.store = store
        self.paths = list(dict.fromkeys(p for p in paths if p))
        self.summary = store.batch_summary(self.paths)
        total = self.summary["count"]
        common = self.summary["common"]
        self._ready = False

        self.setWindowTitle(f"Editar en lote ({len(self.paths)} libros)")
        self.resize(520, 560)

        root = QVBoxLayout(self)
        hint = QLabel(
            f"Editando {total} libro(s). Marca la casilla de un campo para "
            "sobrescribirlo (déjalo vacío para limpiarlo)."
        )
        hint.setWordWrap(True)
        root.addWidget(hint)

        # --- metadatos comunes ---
        meta_box = QGroupBox("Metadatos")
        form = QFormLayout(meta_box)
        self._meta_fields: dict[str, tuple[QCheckBox, object]] = {}

        def add_line(key: str, label: str, placeholder: str = "") -> None:
            chk = QCheckBox(label)
            edit = QLineEdit()
            if key in common:
                edit.setText(common[key])
            elif placeholder:
                edit.setPlaceholderText(placeholder)
            else:
                edit.setPlaceholderText("(valores mixtos)")
            edit.textEdited.connect(lambda _t, c=chk: c.setChecked(True))
            row_w = QHBoxLayout()
            row_w.addWidget(edit, 1)
            form.addRow(chk, row_w)
            self._meta_fields[key] = (chk, edit)

        def add_combo(key: str, label: str, items: list[str]) -> None:
            chk = QCheckBox(label)
            cmb = QComboBox()
            cmb.setEditable(True)
            cmb.addItems(items)
            if key in common:
                cmb.setEditText(common[key])
            else:
                cmb.setCurrentIndex(-1)
                cmb.setEditText("")
                if cmb.lineEdit() is not None:
                    cmb.lineEdit().setPlaceholderText("(valores mixtos)")
            cmb.currentTextChanged.connect(
                lambda _t, c=chk: self._ready and c.setChecked(True)
            )
            row_w = QHBoxLayout()
            row_w.addWidget(cmb, 1)
            form.addRow(chk, row_w)
            self._meta_fields[key] = (chk, cmb)

        add_line("author", "Autor")
        add_combo("subject", "Materia", store.distinct_values("subject"))
        add_combo("semester", "Semestre", store.distinct_values("semester"))
        add_line("year", "Año", "ej. 2024")
        add_line("venue", "Editorial / revista")

        self._fav_combo = QComboBox()
        self._fav_combo.addItems(["Sin cambios", "Añadir a favoritos", "Quitar de favoritos"])
        fav_lbl = QLabel(f"Favoritos ({self.summary['fav_count']}/{total})")
        form.addRow(fav_lbl, self._fav_combo)
        root.addWidget(meta_box)

        # --- etiquetas ---
        tags_box = QGroupBox("Etiquetas")
        tags_lay = QVBoxLayout(tags_box)
        add_tag_row = QFormLayout()
        self._tags_add_e = QLineEdit()
        self._tags_add_e.setPlaceholderText("Separadas por coma (p. ej. economía, repaso)")
        add_tag_row.addRow("Añadir:", self._tags_add_e)
        tags_lay.addLayout(add_tag_row)

        self._tags_rm_list = QListWidget()
        self._tags_rm_list.setMaximumHeight(110)
        tag_counts = self.summary["tag_counts"]
        if tag_counts:
            tags_lay.addWidget(QLabel("Quitar etiquetas existentes (marca las que quieras quitar):"))
            for tag, cnt in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0].casefold())):
                it = QListWidgetItem(f"{tag} ({cnt}/{total})")
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Unchecked)
                it.setData(Qt.UserRole, tag)
                self._tags_rm_list.addItem(it)
            tags_lay.addWidget(self._tags_rm_list)
        else:
            self._tags_rm_list.setVisible(False)
            no_tags = QLabel("Ninguno de los libros seleccionados tiene etiquetas.")
            no_tags.setEnabled(False)
            tags_lay.addWidget(no_tags)
        root.addWidget(tags_box)

        # --- categorías (tri-estado) ---
        self._col_tree: QTreeWidget | None = None
        self._col_initial: dict[int, Qt.CheckState] = {}
        cols = store.collections()
        if cols:
            col_box = QGroupBox("Categorías (casilla parcial = sin cambios)")
            col_lay = QVBoxLayout(col_box)
            tree = QTreeWidget()
            tree.setHeaderHidden(True)
            tree.setMaximumHeight(150)
            col_counts = self.summary["col_counts"]
            by_parent: dict[int | None, list] = {}
            for c in cols:
                by_parent.setdefault(c["parent_id"], []).append(c)
            added_ids: set[int] = set()

            def populate(parent_widget, parent_id) -> None:
                for c in by_parent.get(parent_id, []):
                    cid = int(c["id"])
                    added_ids.add(cid)
                    cnt = col_counts.get(cid, 0)
                    if cnt == 0:
                        state = Qt.Unchecked
                    elif total > 0 and cnt == total:
                        state = Qt.Checked
                    else:
                        state = Qt.PartiallyChecked
                    item = QTreeWidgetItem([c["name"]])
                    flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
                    if state == Qt.PartiallyChecked:
                        flags |= Qt.ItemIsUserTristate
                    item.setFlags(flags)
                    item.setCheckState(0, state)
                    item.setData(0, Qt.UserRole, cid)
                    self._col_initial[cid] = state
                    if isinstance(parent_widget, QTreeWidget):
                        parent_widget.addTopLevelItem(item)
                    else:
                        parent_widget.addChild(item)
                    populate(item, cid)

            populate(tree, None)
            for c in cols:
                cid = int(c["id"])
                if cid in added_ids:
                    continue
                cnt = col_counts.get(cid, 0)
                state = Qt.Unchecked if cnt == 0 else (Qt.Checked if total > 0 and cnt == total else Qt.PartiallyChecked)
                item = QTreeWidgetItem([c["name"]])
                flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable
                if state == Qt.PartiallyChecked:
                    flags |= Qt.ItemIsUserTristate
                item.setFlags(flags)
                item.setCheckState(0, state)
                item.setData(0, Qt.UserRole, cid)
                self._col_initial[cid] = state
                tree.addTopLevelItem(item)

            tree.expandAll()
            col_lay.addWidget(tree)
            root.addWidget(col_box)
            self._col_tree = tree

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("Aplicar")
        btns.button(QDialogButtonBox.Cancel).setText("Cancelar")
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        root.addWidget(btns)
        self._ready = True

    def result_changes(self) -> dict:
        """Devuelve kwargs listos para ``Store.batch_update_books``."""
        Qt = self._Qt
        meta: dict[str, str] = {}
        for key, (chk, widget) in self._meta_fields.items():
            if not chk.isChecked():
                continue
            val = widget.currentText().strip() if hasattr(widget, "currentText") else widget.text().strip()
            meta[key] = val

        tags_add = [t.strip() for t in self._tags_add_e.text().split(",") if t.strip()]
        tags_remove: list[str] = []
        for i in range(self._tags_rm_list.count()):
            it = self._tags_rm_list.item(i)
            if it.checkState() == Qt.Checked:
                tag = it.data(Qt.UserRole)
                if tag:
                    tags_remove.append(tag)

        fav_idx = self._fav_combo.currentIndex()
        favorite = True if fav_idx == 1 else (False if fav_idx == 2 else None)

        collections_add: list[int] = []
        collections_remove: list[int] = []
        if self._col_tree is not None:
            def walk(item) -> None:
                cid = int(item.data(0, Qt.UserRole))
                cur = item.checkState(0)
                init = self._col_initial.get(cid)
                if cur != init:
                    if cur == Qt.Checked:
                        collections_add.append(cid)
                    elif cur == Qt.Unchecked:
                        collections_remove.append(cid)
                for j in range(item.childCount()):
                    walk(item.child(j))

            for k in range(self._col_tree.topLevelItemCount()):
                walk(self._col_tree.topLevelItem(k))

        return {
            "meta": meta,
            "tags_add": tags_add,
            "tags_remove": tags_remove,
            "favorite": favorite,
            "collections_add": collections_add,
            "collections_remove": collections_remove,
        }

