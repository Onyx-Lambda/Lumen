"""Diálogos y helper de extracción para convertir texto/PDF a LaTeX en ArfeX."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

import text_to_tex as t2t
import pdf_to_tex as p2t

SUPPORTED_TEXT_EXTS = frozenset({".txt", ".md", ".markdown", ".rst", ".text"})
SUPPORTED_EXTS = SUPPORTED_TEXT_EXTS | {".pdf"}

_QUOTE_STYLE_ITEMS: list[tuple[str, str]] = [
    (r"\comillas{…} (macro local)", "comillas"),
    (r"\enquote{…} (csquotes)", "enquote"),
    ("«…» (comillas latinas)", "guillemets"),
    ("``…'' (LaTeX clásico)", "latex"),
]

_PDF_MODE_ITEMS: list[tuple[str, str]] = [
    ("Estructurado (columnas, títulos, estilos, tablas)", "structured"),
    ("Texto plano (reflow rápido clásico)", "plain"),
]


def extract_pdf_pages(
    path: Path,
    *,
    password: str | None = None,
    page_from: int = 1,
    page_to: int = 0,
    emit_cb: Callable[[int, int, str], Any] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> list[str] | None:
    """Extrae texto página por página usando PyMuPDF; devuelve None si se cancela."""
    import pymupdf  # noqa: PLC0415

    doc = pymupdf.open(str(path))
    try:
        if doc.needs_pass and (not password or not doc.authenticate(password)):
            raise ValueError("El PDF está protegido con contraseña.")
        total_doc = len(doc)
        if total_doc == 0:
            return []
        start_idx = max(0, (page_from or 1) - 1)
        end_idx = total_doc if not page_to or page_to <= 0 else min(total_doc, page_to)
        if start_idx >= total_doc or start_idx >= end_idx:
            raise ValueError(
                f"Rango de páginas inválido ({page_from}-{page_to or total_doc}) "
                f"para un documento de {total_doc} página(s)."
            )
        total = end_idx - start_idx
        pages: list[str] = []
        for offset, idx in enumerate(range(start_idx, end_idx), start=1):
            if cancel_cb and cancel_cb():
                return None
            pages.append(doc.load_page(idx).get_text("text"))
            if emit_cb and (offset == 1 or offset == total or offset % 5 == 0):
                emit_cb(offset, total, f"Extrayendo página {offset}/{total}…")
        return pages
    finally:
        doc.close()


def convert_source_to_tex(
    src_path: str | Path,
    options: dict[str, Any],
    *,
    password: str | None = None,
    emit_cb: Callable[[int, int, str], Any] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Ejecuta la conversión completa de un archivo PDF o texto plano a LaTeX."""
    src = Path(src_path).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"No se encontró el archivo:\n{src}")

    patron = t2t.compilar_patron_header(options.get("header_regex"))
    quote_style = str(options.get("quote_style") or "comillas")
    preserve_hyphens = bool(options.get("preserve_hyphens", False))
    split_paragraphs = bool(options.get("split_paragraphs", False))
    wrap_document = bool(options.get("wrap_document", False))
    title = str(options.get("title") or "").strip()
    author = str(options.get("author") or "").strip()
    lang = str(options.get("lang") or "spanish").strip() or "spanish"
    reflow = bool(options.get("reflow_pdf", src.suffix.lower() == ".pdf"))

    warning = ""
    encoding = ""
    pages_processed = 0

    if src.suffix.lower() == ".pdf":
        page_from = int(options.get("page_from") or 1)
        page_to = int(options.get("page_to") or 0)
        pdf_mode = str(options.get("pdf_mode") or "structured").strip().lower()
        if pdf_mode == "structured":
            structured_pages = p2t.extract_pdf_structured(
                src,
                password=password,
                page_from=page_from,
                page_to=page_to,
                detect_tables=bool(options.get("detect_tables", True)),
                emit_cb=emit_cb,
                cancel_cb=cancel_cb,
            )
            if structured_pages is None:
                return {"cancelled": True}
            pages_processed = len(structured_pages)
            if cancel_cb and cancel_cb():
                return {"cancelled": True}
            if emit_cb:
                emit_cb(pages_processed, max(1, pages_processed), "Reconstruyendo estructura y LaTeX…")
            salida, reporte = p2t.convert_pages_to_tex(
                structured_pages,
                patron_header=patron,
                strip_repeated_edges=bool(options.get("strip_repeated_edges", True)),
                two_column=bool(options.get("two_column", True)),
                detect_headings=bool(options.get("detect_headings", True)),
                preserve_styles=bool(options.get("preserve_styles", True)),
                flag_math=bool(options.get("flag_math", True)),
                reflow=reflow,
                preserve_hyphens=preserve_hyphens,
                quote_style=quote_style,
                wrap_document=wrap_document,
                title=title,
                author=author,
                lang=lang,
            )
            q_warnings = list((reporte.get("quality") or {}).get("warnings") or [])
            if not q_warnings and not any(p.text_blocks for p in structured_pages):
                q_warnings.append(
                    "No se encontró texto extraíble en las páginas seleccionadas. "
                    "Si el PDF es escaneado, aplica OCR primero (Ctrl+Shift+O)."
                )
            warning = " ".join(q_warnings)
        else:
            pages = extract_pdf_pages(
                src,
                password=password,
                page_from=page_from,
                page_to=page_to,
                emit_cb=emit_cb,
                cancel_cb=cancel_cb,
            )
            if pages is None:
                return {"cancelled": True}
            pages_processed = len(pages)
            if cancel_cb and cancel_cb():
                return {"cancelled": True}
            if emit_cb:
                emit_cb(pages_processed, max(1, pages_processed), "Limpiando y generando LaTeX…")

            if not any(p.strip() for p in pages):
                warning = (
                    "No se encontró texto extraíble en las páginas seleccionadas. "
                    "Si el PDF es escaneado, aplica OCR primero (Ctrl+Shift+O)."
                )

            if options.get("strip_repeated_edges", True):
                cleaned_pages, borde_eliminados = t2t.strip_repeated_edge_lines(pages)
            else:
                cleaned_pages, borde_eliminados = pages, []

            if reflow:
                salida, reporte = t2t.procesar_paginas(
                    cleaned_pages,
                    patron_header=patron,
                    strip_repeated_edges=False,
                    preserve_hyphens=preserve_hyphens,
                    quote_style=quote_style,
                    split_paragraphs=split_paragraphs,
                    wrap_document=wrap_document,
                    title=title,
                    author=author,
                    lang=lang,
                )
            else:
                combinado = "\n\n".join(p.strip("\n") for p in cleaned_pages if p.strip())
                salida, reporte = t2t.procesar(
                    combinado,
                    patron_header=patron,
                    fuente_pdf=False,
                    preserve_hyphens=preserve_hyphens,
                    quote_style=quote_style,
                    split_paragraphs=split_paragraphs,
                    wrap_document=wrap_document,
                    title=title,
                    author=author,
                    lang=lang,
                )
            reporte["headers_borde_paginas"] = borde_eliminados
    else:
        if emit_cb:
            emit_cb(0, 0, "Leyendo archivo de texto…")
        texto, encoding = t2t.leer_texto_seguro(src)
        if cancel_cb and cancel_cb():
            return {"cancelled": True}
        if emit_cb:
            emit_cb(0, 0, "Limpiando y generando LaTeX…")
        salida, reporte = t2t.procesar(
            texto,
            patron_header=patron,
            fuente_pdf=reflow,
            preserve_hyphens=preserve_hyphens,
            quote_style=quote_style,
            split_paragraphs=split_paragraphs,
            wrap_document=wrap_document,
            title=title,
            author=author,
            lang=lang,
        )

    header_lines = [f"Origen: {src.name}"]
    if pages_processed:
        header_lines.append(f"Páginas procesadas: {pages_processed}")
    elif encoding:
        header_lines.append(f"Codificación detectada: {encoding}")
    if warning:
        header_lines.append(f"\nAviso: {warning}")
    body_report = (
        p2t.format_pdf_report(reporte)
        if reporte.get("modo_pdf") == "structured"
        else t2t.format_report(reporte)
    )
    report_text = "\n".join(header_lines) + "\n\n" + body_report

    return {
        "cancelled": False,
        "source_path": str(src),
        "suggested_path": str(src.with_name(f"{src.stem}_procesado.tex")),
        "text": salida,
        "report": reporte,
        "report_text": report_text,
        "encoding": encoding,
        "pages_processed": pages_processed,
        "warning": warning,
    }


class TextToTexDialog(QDialog):
    """Configuración del pipeline de limpieza de texto/PDF hacia LaTeX (.tex)."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        initial_path: str | Path | None = None,
        initial_title: str = "",
        initial_author: str = "",
    ):
        super().__init__(parent)
        self.setWindowTitle("Convertir texto / PDF a .tex")
        self.resize(580, 640)
        self._last_was_pdf: bool | None = None

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Archivo origen
        src_group = QGroupBox("Archivo de entrada", self)
        src_lay = QHBoxLayout(src_group)
        self.edit_path = QLineEdit(self)
        self.edit_path.setPlaceholderText("Selecciona un archivo .pdf, .txt, .md…")
        self.btn_browse = QPushButton("Examinar…", self)
        self.btn_browse.clicked.connect(self._browse_file)
        src_lay.addWidget(self.edit_path, 1)
        src_lay.addWidget(self.btn_browse)
        root.addWidget(src_group)

        # Opciones de limpieza
        opt_group = QGroupBox("Opciones de limpieza y formato", self)
        opt_form = QFormLayout(opt_group)

        self.cmb_pdf_mode = QComboBox(self)
        for label, value in _PDF_MODE_ITEMS:
            self.cmb_pdf_mode.addItem(label, value)
        opt_form.addRow("Modo PDF:", self.cmb_pdf_mode)

        self.cmb_quotes = QComboBox(self)
        for label, value in _QUOTE_STYLE_ITEMS:
            self.cmb_quotes.addItem(label, value)
        opt_form.addRow("Estilo de comillas:", self.cmb_quotes)

        self.edit_header_regex = QLineEdit(self)
        self.edit_header_regex.setPlaceholderText(r"Opcional, p. ej.: ^Capítulo\s+\d+$")
        opt_form.addRow("Regex encabezado/pie:", self.edit_header_regex)

        page_row = QHBoxLayout()
        self.spin_from = QSpinBox(self)
        self.spin_from.setRange(1, 100000)
        self.spin_from.setValue(1)
        self.spin_to = QSpinBox(self)
        self.spin_to.setRange(0, 100000)
        self.spin_to.setValue(0)
        self.spin_to.setSpecialValueText("Final")
        page_row.addWidget(QLabel("Desde:", self))
        page_row.addWidget(self.spin_from)
        page_row.addSpacing(12)
        page_row.addWidget(QLabel("Hasta:", self))
        page_row.addWidget(self.spin_to)
        page_row.addStretch(1)
        opt_form.addRow("Rango (solo PDF):", page_row)

        self.chk_strip_edges = QCheckBox(
            "Eliminar encabezados/pies repetidos en bordes de página (PDF)", self
        )
        self.chk_strip_edges.setChecked(True)
        opt_form.addRow("", self.chk_strip_edges)

        self.chk_reflow = QCheckBox("Unir líneas cortadas por ancho de página (reflow)", self)
        opt_form.addRow("", self.chk_reflow)

        self.chk_preserve_hyphens = QCheckBox(
            "Conservar guiones de fin de línea durante el reflow", self
        )
        opt_form.addRow("", self.chk_preserve_hyphens)

        self.chk_split_paragraphs = QCheckBox(
            "Separar párrafos automáticamente antes de mayúscula o diálogo", self
        )
        opt_form.addRow("", self.chk_split_paragraphs)
        root.addWidget(opt_group)

        # Estructura PDF (solo modo estructurado)
        self.pdf_struct_group = QGroupBox("Reconstrucción estructural PDF", self)
        ps_lay = QVBoxLayout(self.pdf_struct_group)
        self.chk_two_column = QCheckBox("Reordenar lectura en páginas de 2 columnas", self)
        self.chk_two_column.setChecked(True)
        self.chk_detect_headings = QCheckBox(
            r"Detectar títulos (\section / \subsection) y listas (itemize / enumerate)", self
        )
        self.chk_detect_headings.setChecked(True)
        self.chk_preserve_styles = QCheckBox(
            "Conservar negritas, cursivas, monoespaciado y superíndices", self
        )
        self.chk_preserve_styles.setChecked(True)
        self.chk_detect_tables = QCheckBox(
            "Detectar tablas y convertirlas a tabular (booktabs)", self
        )
        self.chk_detect_tables.setChecked(True)
        self.chk_flag_math = QCheckBox(
            "Proteger y marcar bloques con fuentes matemáticas para revisión", self
        )
        self.chk_flag_math.setChecked(True)
        for chk in (
            self.chk_two_column,
            self.chk_detect_headings,
            self.chk_preserve_styles,
            self.chk_detect_tables,
            self.chk_flag_math,
        ):
            ps_lay.addWidget(chk)
        root.addWidget(self.pdf_struct_group)

        # Documento LaTeX completo
        wrap_group = QGroupBox("Documento LaTeX", self)
        wrap_form = QFormLayout(wrap_group)
        self.chk_wrap = QCheckBox(
            r"Envolver en un documento compilable (\documentclass…)", self
        )
        self.chk_wrap.setChecked(True)
        wrap_form.addRow("", self.chk_wrap)

        self.edit_title = QLineEdit(initial_title, self)
        self.edit_author = QLineEdit(initial_author, self)
        self.edit_lang = QLineEdit("spanish", self)
        wrap_form.addRow("Título:", self.edit_title)
        wrap_form.addRow("Autor:", self.edit_author)
        wrap_form.addRow("Idioma (babel):", self.edit_lang)
        root.addWidget(wrap_group)

        hint = QLabel(
            "El archivo original no se modifica: el resultado se revisa antes de abrirlo "
            "como borrador en el editor o guardarlo en disco.",
            self,
        )
        hint.setObjectName("mutedSmall")
        hint.setWordWrap(True)
        root.addWidget(hint)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Convertir")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self.edit_path.textChanged.connect(self._sync_controls)
        self.cmb_pdf_mode.currentIndexChanged.connect(self._sync_controls)
        self.chk_reflow.toggled.connect(self._sync_controls)
        self.chk_wrap.toggled.connect(self._sync_controls)

        if initial_path:
            self.edit_path.setText(str(initial_path))
        self._sync_controls()

    def _browse_file(self) -> None:
        cur = self.edit_path.text().strip()
        start_dir = str(Path(cur).parent) if cur and Path(cur).parent.exists() else str(Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar texto o PDF",
            start_dir,
            "Documentos (*.pdf *.txt *.md *.markdown *.rst *.text);;Todos (*)",
        )
        if chosen:
            self.edit_path.setText(chosen)

    def _sync_controls(self) -> None:
        txt = self.edit_path.text().strip()
        is_pdf = Path(txt).suffix.lower() == ".pdf" if txt else False
        if self._last_was_pdf != is_pdf:
            self.chk_reflow.setChecked(is_pdf)
            self._last_was_pdf = is_pdf
        self.cmb_pdf_mode.setEnabled(is_pdf)
        is_structured = is_pdf and self.cmb_pdf_mode.currentData() == "structured"
        self.pdf_struct_group.setEnabled(is_structured)
        self.chk_split_paragraphs.setEnabled(not is_structured)
        self.chk_strip_edges.setEnabled(is_pdf)
        self.spin_from.setEnabled(is_pdf)
        self.spin_to.setEnabled(is_pdf)
        self.chk_preserve_hyphens.setEnabled(self.chk_reflow.isChecked())
        wrap_on = self.chk_wrap.isChecked()
        self.edit_title.setEnabled(wrap_on)
        self.edit_author.setEnabled(wrap_on)
        self.edit_lang.setEnabled(wrap_on)

    def _validate_and_accept(self) -> None:
        raw_path = self.edit_path.text().strip()
        if not raw_path:
            QMessageBox.warning(self, "Convertir a .tex", "Selecciona un archivo de entrada.")
            return
        src = Path(raw_path)
        if not src.is_file():
            QMessageBox.warning(
                self, "Convertir a .tex", f"No se encontró el archivo:\n{src}"
            )
            return
        try:
            t2t.compilar_patron_header(self.edit_header_regex.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Convertir a .tex", str(exc))
            self.edit_header_regex.setFocus()
            return
        p_from = self.spin_from.value()
        p_to = self.spin_to.value()
        if src.suffix.lower() == ".pdf" and p_to > 0 and p_to < p_from:
            QMessageBox.warning(
                self,
                "Convertir a .tex",
                "La página final no puede ser menor que la página inicial.",
            )
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "path": self.edit_path.text().strip(),
            "pdf_mode": str(self.cmb_pdf_mode.currentData() or "structured"),
            "quote_style": str(self.cmb_quotes.currentData() or "comillas"),
            "two_column": self.chk_two_column.isChecked(),
            "detect_headings": self.chk_detect_headings.isChecked(),
            "preserve_styles": self.chk_preserve_styles.isChecked(),
            "detect_tables": self.chk_detect_tables.isChecked(),
            "flag_math": self.chk_flag_math.isChecked(),
            "header_regex": self.edit_header_regex.text().strip() or None,
            "page_from": self.spin_from.value(),
            "page_to": self.spin_to.value(),
            "strip_repeated_edges": self.chk_strip_edges.isChecked(),
            "reflow_pdf": self.chk_reflow.isChecked(),
            "preserve_hyphens": self.chk_preserve_hyphens.isChecked(),
            "split_paragraphs": self.chk_split_paragraphs.isChecked(),
            "wrap_document": self.chk_wrap.isChecked(),
            "title": self.edit_title.text().strip(),
            "author": self.edit_author.text().strip(),
            "lang": self.edit_lang.text().strip() or "spanish",
        }


class TextToTexReportDialog(QDialog):
    """Muestra el reporte de conversión y permite abrir en editor, guardar o copiar."""

    def __init__(
        self,
        parent: QWidget | None,
        result: dict[str, Any],
        *,
        on_open_editor: Callable[[dict[str, Any]], bool] | None = None,
        on_saved: Callable[[Path], Any] | None = None,
    ):
        super().__init__(parent)
        self.result_data = result
        self._on_open_editor = on_open_editor
        self._on_saved = on_saved
        self.setWindowTitle("Resultado de conversión a .tex")
        self.resize(620, 440)

        root = QVBoxLayout(self)
        root.setSpacing(8)

        self.report_view = QPlainTextEdit(self)
        self.report_view.setReadOnly(True)
        self.report_view.setPlainText(str(result.get("report_text") or ""))
        root.addWidget(self.report_view, 1)

        self.status_lbl = QLabel("", self)
        self.status_lbl.setObjectName("mutedSmall")
        root.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        has_text = bool(str(result.get("text") or "").strip())

        self.btn_editor = QPushButton("Abrir en editor", self)
        self.btn_editor.setDefault(True)
        self.btn_editor.setEnabled(has_text and on_open_editor is not None)
        self.btn_editor.clicked.connect(self._open_in_editor)

        self.btn_save = QPushButton("Guardar como…", self)
        self.btn_save.setEnabled(has_text)
        self.btn_save.clicked.connect(self._save_as)

        self.btn_copy = QPushButton("Copiar", self)
        self.btn_copy.setEnabled(has_text)
        self.btn_copy.clicked.connect(self._copy_text)

        self.btn_close = QPushButton("Cerrar", self)
        self.btn_close.clicked.connect(self.reject)

        btn_row.addWidget(self.btn_editor)
        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_copy)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        if not has_text:
            self.btn_close.setDefault(True)

    def _open_in_editor(self) -> None:
        if self._on_open_editor and self._on_open_editor(self.result_data):
            self.accept()

    def _save_as(self) -> None:
        suggested = str(self.result_data.get("suggested_path") or "documento_procesado.tex")
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Guardar borrador LaTeX",
            suggested,
            "Archivos LaTeX (*.tex);;Texto plano (*.txt);;Todos (*)",
        )
        if not chosen:
            return
        dest = Path(chosen).resolve()
        src = Path(str(self.result_data.get("source_path") or "")).resolve()
        if dest == src and src.suffix.lower() == ".pdf":
            QMessageBox.warning(
                self,
                "Guardar borrador LaTeX",
                "No se puede sobrescribir el archivo PDF de origen.",
            )
            return
        try:
            dest.write_text(str(self.result_data.get("text") or ""), encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(
                self, "Guardar borrador LaTeX", f"No se pudo guardar el archivo:\n{exc}"
            )
            return
        self.status_lbl.setText(f"Guardado en: {dest}")
        if self._on_saved:
            self._on_saved(dest)

    def _copy_text(self) -> None:
        QApplication.clipboard().setText(str(self.result_data.get("text") or ""))
        self.status_lbl.setText("Texto LaTeX copiado al portapapeles.")
