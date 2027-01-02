"""Diálogos reutilizables para exportar figuras y tablas al proyecto LaTeX activo."""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Sequence

from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import export_proyecto as ep
from proyectos import PROJECT_FILE, slugify

_TABLE_ENV_RE = re.compile(
    r"\\begin\{(table\*?|longtable|tabularx|tabular\*?)\}.*?\\end\{\1\}",
    re.DOTALL,
)

_EXT_LABELS = {
    ".pdf": "PDF vectorial (.pdf)",
    ".png": "Imagen PNG (.png)",
    ".svg": "SVG vectorial (.svg)",
    ".eps": "EPS vectorial (.eps)",
}


def extract_table_snippet(text: str) -> str:
    """Extrae el último bloque ``table``/``longtable``/``tabular`` si existe; si no, devuelve el texto."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    matches = list(_TABLE_ENV_RE.finditer(raw))
    if matches:
        return matches[-1].group(0).strip()
    return raw


def _make_mono_font():
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    if font.pointSize() > 0:
        font.setPointSize(max(9, font.pointSize() - 1))
    return font


def _validate_project_dir(raw_dir: str, parent: QWidget) -> Path | None:
    raw = raw_dir.strip()
    if not raw:
        QMessageBox.warning(
            parent,
            "ArfeX IDE",
            f"Selecciona una carpeta de proyecto que contenga {PROJECT_FILE}.",
        )
        return None
    p = Path(raw).expanduser().resolve()
    if not ep.is_project_dir(p):
        QMessageBox.warning(
            parent,
            "ArfeX IDE",
            f"La carpeta seleccionada no contiene {PROJECT_FILE}:\n{p}",
        )
        return None
    return p


class ExportFigureDialog(QDialog):
    """Configura la exportación de una gráfica a ``<proyecto>/figuras/``."""

    def __init__(
        self,
        *,
        project_dir: str | Path | None = None,
        default_name: str = "figura",
        available_exts: Sequence[str] = (".pdf", ".png"),
        can_insert: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Exportar figura al proyecto")
        self.setMinimumWidth(520)
        self._can_insert = bool(can_insert)
        self._resolved_project: Path | None = None

        norm_exts = [
            e.lower() if e.startswith(".") else f".{e.lower()}"
            for e in available_exts
            if (e.lower() if e.startswith(".") else f".{e.lower()}") in ep.FIGURE_EXTS
        ]
        if not norm_exts:
            norm_exts = [".png"]

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        proj_row = QHBoxLayout()
        self.proj_edit = QLineEdit(str(Path(project_dir).resolve()) if project_dir else "")
        self.proj_edit.setPlaceholderText(f"Carpeta con {PROJECT_FILE}")
        btn_browse = QPushButton("Examinar…")
        btn_browse.clicked.connect(self._choose_project_dir)
        proj_row.addWidget(self.proj_edit, 1)
        proj_row.addWidget(btn_browse)

        self.name_edit = QLineEdit(slugify(Path(default_name).stem, "figura"))
        self.ext_combo = QComboBox()
        for ext in norm_exts:
            self.ext_combo.addItem(_EXT_LABELS.get(ext, ext), ext)

        self.path_preview = QLabel("")
        self.path_preview.setWordWrap(True)

        self.caption_edit = QLineEdit()
        self.caption_edit.setPlaceholderText("Ej. Evolución de la inflación subyacente (2018–2026)")

        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Automática (ej. fig:mi-grafica)")

        self.width_combo = QComboBox()
        self.width_combo.setEditable(True)
        for opt in (r"0.85\linewidth", r"0.75\linewidth", r"0.95\linewidth", r"\linewidth", r"0.60\linewidth"):
            self.width_combo.addItem(opt)

        self.place_combo = QComboBox()
        for opt in ("htbp", "H", "htb", "tbp", "p"):
            self.place_combo.addItem(opt, opt)

        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("Ej. Elaboración propia con datos de Banxico (opcional)")

        self.overwrite_check = QCheckBox("Sobrescribir si ya existe ese archivo")
        self.overwrite_check.setChecked(False)

        self.insert_check = QCheckBox("Insertar \\begin{figure}...\\end{figure} en el editor LaTeX")
        self.insert_check.setChecked(self._can_insert)
        self.insert_check.setEnabled(self._can_insert)

        form.addRow("Proyecto:", proj_row)
        form.addRow("Nombre:", self.name_edit)
        form.addRow("Formato:", self.ext_combo)
        form.addRow("Destino:", self.path_preview)
        form.addRow("Caption:", self.caption_edit)
        form.addRow("Label:", self.label_edit)
        form.addRow("Ancho:", self.width_combo)
        form.addRow("Ubicación:", self.place_combo)
        form.addRow("Fuente:", self.source_edit)
        form.addRow("", self.overwrite_check)
        form.addRow("", self.insert_check)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Exportar figura")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

        self.proj_edit.textChanged.connect(self._update_preview)
        self.name_edit.textChanged.connect(self._update_preview)
        self.ext_combo.currentIndexChanged.connect(self._update_preview)
        self.overwrite_check.toggled.connect(self._update_preview)
        self._update_preview()

    def _choose_project_dir(self) -> None:
        start = self.proj_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self,
            f"Seleccionar carpeta del proyecto ({PROJECT_FILE})",
            start,
        )
        if chosen:
            self.proj_edit.setText(str(Path(chosen).resolve()))

    def _update_preview(self) -> None:
        ext = str(self.ext_combo.currentData() or ".png")
        name = self.name_edit.text().strip() or "figura"
        raw_dir = self.proj_edit.text().strip()
        if raw_dir and ep.is_project_dir(raw_dir):
            proj = Path(raw_dir).expanduser().resolve()
            dest = ep.resolve_asset_path(
                proj, "figuras", name, ext, overwrite=self.overwrite_check.isChecked()
            )
            rel = ep.latex_relpath(proj, dest)
            note = " (sobrescribe)" if (self.overwrite_check.isChecked() and dest.exists()) else ""
            self.path_preview.setText(f"{rel}{note}")
            self.label_edit.setPlaceholderText(ep.slugify_label("fig", dest.stem, "figura"))
        else:
            stem = slugify(name, "figura")
            self.path_preview.setText(f"figuras/{stem}{ext} (elige una carpeta con {PROJECT_FILE})")
            self.label_edit.setPlaceholderText(ep.slugify_label("fig", stem, "figura"))

    def _validate_and_accept(self) -> None:
        proj = _validate_project_dir(self.proj_edit.text(), self)
        if proj is None:
            self.proj_edit.setFocus()
            return
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "ArfeX IDE", "Escribe un nombre para la figura.")
            self.name_edit.setFocus()
            return
        self._resolved_project = proj
        self.accept()

    def values(self) -> dict[str, Any]:
        proj = self._resolved_project or Path(self.proj_edit.text().strip()).expanduser().resolve()
        return {
            "project_dir": proj,
            "name": self.name_edit.text().strip(),
            "ext": str(self.ext_combo.currentData() or ".png"),
            "caption": self.caption_edit.text().strip(),
            "label": self.label_edit.text().strip(),
            "width": self.width_combo.currentText().strip() or r"0.85\linewidth",
            "placement": str(self.place_combo.currentData() or "htbp"),
            "source_note": self.source_edit.text().strip(),
            "overwrite": self.overwrite_check.isChecked(),
            "insert_now": self._can_insert and self.insert_check.isChecked(),
        }


class ExportTableDialog(QDialog):
    """Convierte CSV/TSV o ``tabular`` en ``<proyecto>/tablas/<slug>.tex``."""

    def __init__(
        self,
        *,
        project_dir: str | Path | None = None,
        initial_body: str = "",
        default_name: str = "tabla",
        can_insert: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setWindowTitle("Exportar tabla al proyecto")
        self.setMinimumSize(640, 560)
        self._can_insert = bool(can_insert)
        self._resolved_project: Path | None = None

        mono = _make_mono_font()

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        proj_row = QHBoxLayout()
        self.proj_edit = QLineEdit(str(Path(project_dir).resolve()) if project_dir else "")
        self.proj_edit.setPlaceholderText(f"Carpeta con {PROJECT_FILE}")
        btn_browse = QPushButton("Examinar…")
        btn_browse.clicked.connect(self._choose_project_dir)
        proj_row.addWidget(self.proj_edit, 1)
        proj_row.addWidget(btn_browse)

        self.name_edit = QLineEdit(slugify(Path(default_name).stem, "tabla"))
        self.path_preview = QLabel("")
        self.path_preview.setWordWrap(True)

        self.caption_edit = QLineEdit()
        self.caption_edit.setPlaceholderText("Ej. Estimación OLS del modelo base")
        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText("Automática (ej. tab:resultados-ols)")

        opt_row = QHBoxLayout()
        self.place_combo = QComboBox()
        for opt in ("htbp", "H", "htb", "tbp"):
            self.place_combo.addItem(opt, opt)
        self.size_combo = QComboBox()
        for opt in (r"\small", r"\normalsize", r"\footnotesize", r"\scriptsize"):
            self.size_combo.addItem(opt, opt)
        self.booktabs_check = QCheckBox("booktabs")
        self.booktabs_check.setChecked(True)
        self.header_check = QCheckBox("Primera fila = encabezado")
        self.header_check.setChecked(True)
        opt_row.addWidget(QLabel("Ubic.:"))
        opt_row.addWidget(self.place_combo)
        opt_row.addWidget(QLabel("Tam.:"))
        opt_row.addWidget(self.size_combo)
        opt_row.addWidget(self.booktabs_check)
        opt_row.addWidget(self.header_check)
        opt_row.addStretch(1)

        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("Ej. Cálculos propios con datos del INEGI (opcional)")

        form.addRow("Proyecto:", proj_row)
        form.addRow("Nombre:", self.name_edit)
        form.addRow("Destino:", self.path_preview)
        form.addRow("Caption:", self.caption_edit)
        form.addRow("Label:", self.label_edit)
        form.addRow("Opciones:", opt_row)
        form.addRow("Fuente:", self.source_edit)

        body_hdr = QHBoxLayout()
        body_hdr.addWidget(QLabel("Entrada (CSV / TSV / ; o código \\begin{tabular}…):"))
        body_hdr.addStretch(1)
        btn_paste = QPushButton("Pegar portapapeles")
        btn_paste.clicked.connect(self._paste_clipboard)
        body_hdr.addWidget(btn_paste)

        self.body_edit = QPlainTextEdit(extract_table_snippet(initial_body))
        self.body_edit.setFont(mono)
        self.body_edit.setMinimumHeight(130)
        self.body_edit.setPlaceholderText(
            "Pega aquí CSV/TSV o la salida de df.to_latex() / statsmodels summary().as_latex()…"
        )

        self.preview_edit = QPlainTextEdit()
        self.preview_edit.setFont(mono)
        self.preview_edit.setReadOnly(True)
        self.preview_edit.setMinimumHeight(130)

        self.overwrite_check = QCheckBox("Sobrescribir si ya existe ese archivo")
        self.overwrite_check.setChecked(False)
        self.insert_check = QCheckBox("Insertar \\input{tablas/...} en el editor LaTeX")
        self.insert_check.setChecked(self._can_insert)
        self.insert_check.setEnabled(self._can_insert)

        flags_row = QHBoxLayout()
        flags_row.addWidget(self.overwrite_check)
        flags_row.addWidget(self.insert_check)
        flags_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Exportar tabla")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(body_hdr)
        lay.addWidget(self.body_edit, 1)
        lay.addWidget(QLabel("Vista previa LaTeX:"))
        lay.addWidget(self.preview_edit, 1)
        lay.addLayout(flags_row)
        lay.addWidget(buttons)

        for sig in (
            self.proj_edit.textChanged,
            self.name_edit.textChanged,
            self.caption_edit.textChanged,
            self.label_edit.textChanged,
            self.source_edit.textChanged,
            self.body_edit.textChanged,
        ):
            sig.connect(self._update_preview)
        self.place_combo.currentIndexChanged.connect(self._update_preview)
        self.size_combo.currentIndexChanged.connect(self._update_preview)
        self.booktabs_check.toggled.connect(self._update_preview)
        self.header_check.toggled.connect(self._update_preview)
        self.overwrite_check.toggled.connect(self._update_preview)
        self._update_preview()

    def _choose_project_dir(self) -> None:
        start = self.proj_edit.text().strip() or str(Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self,
            f"Seleccionar carpeta del proyecto ({PROJECT_FILE})",
            start,
        )
        if chosen:
            self.proj_edit.setText(str(Path(chosen).resolve()))

    def _paste_clipboard(self) -> None:
        txt = QGuiApplication.clipboard().text()
        if txt.strip():
            self.body_edit.setPlainText(extract_table_snippet(txt))

    def _update_preview(self) -> None:
        name = self.name_edit.text().strip() or "tabla"
        raw_dir = self.proj_edit.text().strip()
        if raw_dir and ep.is_project_dir(raw_dir):
            proj = Path(raw_dir).expanduser().resolve()
            dest = ep.resolve_asset_path(
                proj, "tablas", name, ep.TABLE_EXT, overwrite=self.overwrite_check.isChecked()
            )
            rel = ep.latex_relpath(proj, dest)
            note = " (sobrescribe)" if (self.overwrite_check.isChecked() and dest.exists()) else ""
            self.path_preview.setText(f"{rel}{note}")
            self.label_edit.setPlaceholderText(ep.slugify_label("tab", dest.stem, "tabla"))
        else:
            stem = slugify(name, "tabla")
            self.path_preview.setText(f"tablas/{stem}.tex (elige una carpeta con {PROJECT_FILE})")
            self.label_edit.setPlaceholderText(ep.slugify_label("tab", stem, "tabla"))

        raw_body = self.body_edit.toPlainText().strip()
        if not raw_body:
            self.preview_edit.setPlainText("")
            return
        label = self.label_edit.text().strip()
        if not label and not self.caption_edit.text().strip():
            label = ep.slugify_label("tab", name, "tabla")
        try:
            preview = ep.build_table_tex(
                raw_body,
                caption=self.caption_edit.text().strip(),
                label=label,
                placement=str(self.place_combo.currentData() or "htbp"),
                source_note=self.source_edit.text().strip(),
                size_cmd=str(self.size_combo.currentData() or r"\small"),
                booktabs=self.booktabs_check.isChecked(),
                has_header=self.header_check.isChecked(),
            )
            self.preview_edit.setPlainText(preview)
        except Exception as ex:
            self.preview_edit.setPlainText(f"% Error al convertir tabla: {ex}")

    def _validate_and_accept(self) -> None:
        proj = _validate_project_dir(self.proj_edit.text(), self)
        if proj is None:
            self.proj_edit.setFocus()
            return
        if not self.name_edit.text().strip():
            QMessageBox.warning(self, "ArfeX IDE", "Escribe un nombre para la tabla.")
            self.name_edit.setFocus()
            return
        body = self.body_edit.toPlainText().strip()
        if not body:
            QMessageBox.warning(self, "ArfeX IDE", "Ingresa contenido para la tabla.")
            self.body_edit.setFocus()
            return
        try:
            ep.build_table_tex(
                body,
                caption=self.caption_edit.text().strip(),
                label=self.label_edit.text().strip(),
                placement=str(self.place_combo.currentData() or "htbp"),
                source_note=self.source_edit.text().strip(),
                size_cmd=str(self.size_combo.currentData() or r"\small"),
                booktabs=self.booktabs_check.isChecked(),
                has_header=self.header_check.isChecked(),
            )
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX IDE", f"No se pudo procesar la tabla:\n{ex}")
            return
        self._resolved_project = proj
        self.accept()

    def values(self) -> dict[str, Any]:
        proj = self._resolved_project or Path(self.proj_edit.text().strip()).expanduser().resolve()
        return {
            "project_dir": proj,
            "name": self.name_edit.text().strip(),
            "body": self.body_edit.toPlainText().strip(),
            "caption": self.caption_edit.text().strip(),
            "label": self.label_edit.text().strip(),
            "placement": str(self.place_combo.currentData() or "htbp"),
            "source_note": self.source_edit.text().strip(),
            "size_cmd": str(self.size_combo.currentData() or r"\small"),
            "booktabs": self.booktabs_check.isChecked(),
            "has_header": self.header_check.isChecked(),
            "overwrite": self.overwrite_check.isChecked(),
            "insert_now": self._can_insert and self.insert_check.isChecked(),
        }
