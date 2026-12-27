"""Diálogos PySide6 para exportar e importar paquetes portables ``.lumenpkg``."""
from __future__ import annotations

import contextlib
import html
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Sequence

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from packages import (
    PACKAGE_EXT,
    PackageError,
    PackageExportOptions,
    PackageExportReport,
    PackageImportOptions,
    PackageImportReport,
    PackageInspection,
    export_package,
    import_package,
    inspect_package,
)

_STATUS_LABELS = {
    "new": "Nuevo",
    "matched": "Coincide (fusionar)",
    "upgrade_virtual": "Completa ref. virtual",
}

_PKG_TYPE_LABELS = {
    "collection": "Colección",
    "selection": "Selección de libros",
    "bibliography": "Solo bibliografía",
    "library": "Biblioteca completa",
}


def _safe_stem(text: str, fallback: str = "paquete_lumen") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (text or "").strip()).strip("_").lower()
    return cleaned[:64] or fallback


def _load_local_collections(db_path: Path) -> list[tuple[int, str]]:
    """Lee colecciones como ``[(id, 'Padre / Hijo'), ...]`` en modo solo lectura."""
    if not db_path.is_file():
        return []
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            if "collections" not in tables:
                return []
            rows = conn.execute("SELECT id, name, parent_id FROM collections ORDER BY id").fetchall()
    except sqlite3.Error:
        return []

    by_id = {
        int(cid): (str(name or "").strip(), int(pid) if pid is not None else None)
        for cid, name, pid in rows
    }
    cache: dict[int, str] = {}

    def resolve_path(cid: int, visiting: set[int]) -> str:
        if cid in cache:
            return cache[cid]
        if cid not in by_id or cid in visiting:
            return ""
        visiting.add(cid)
        name, pid = by_id[cid]
        parent = resolve_path(pid, visiting) if pid in by_id else ""
        full = f"{parent} / {name}" if parent else name
        cache[cid] = full
        visiting.discard(cid)
        return full

    items = [(cid, resolve_path(cid, set())) for cid in by_id]
    items.sort(key=lambda pair: pair[1].lower())
    return items


def format_export_report(report: PackageExportReport) -> str:
    """Resumen legible tras exportar un paquete ``.lumenpkg``."""
    lines = [
        f"Paquete creado: {report.output_path}",
        f"Tipo: {_PKG_TYPE_LABELS.get(report.package_type, report.package_type)} ({report.mode})",
        f"Libros: {report.books_count} · Colecciones: {report.collections_count}",
        f"Marcadores: {report.bookmarks_count} · Anotaciones: {report.annotations_count}",
        f"Archivos incluidos: {report.files_included} · Portadas: {report.covers_included}",
    ]
    if report.missing_files:
        lines.append(f"\nArchivos faltantes en disco ({len(report.missing_files)}):")
        lines.extend(f"  - {p}" for p in report.missing_files[:8])
        if len(report.missing_files) > 8:
            lines.append(f"  … y {len(report.missing_files) - 8} más")
    if report.missing_covers:
        lines.append(f"\nPortadas faltantes ({len(report.missing_covers)}).")
    if report.hash_mismatches:
        lines.append(
            f"\nAviso: {len(report.hash_mismatches)} archivo(s) difieren del SHA-256 guardado en la BD."
        )
    return "\n".join(lines)


def format_import_report(report: PackageImportReport) -> str:
    """Resumen legible tras importar y fusionar un paquete ``.lumenpkg``."""
    lines = [
        f"Libros nuevos: {report.books_added}",
        f"Libros emparejados (fusionados): {report.books_matched}",
    ]
    if report.books_upgraded_from_virtual:
        lines.append(f"Referencias virtuales completadas con archivo: {report.books_upgraded_from_virtual}")
    if report.books_needing_local_file:
        lines.append(f"Referencias sin archivo local (lumen-ref://): {report.books_needing_local_file}")
    lines.extend([
        f"Colecciones creadas / reutilizadas: {report.collections_created} / {report.collections_reused}",
        f"Vínculos a colecciones añadidos: {report.collection_links_added}",
        f"Marcadores añadidos / omitidos: {report.bookmarks_added} / {report.bookmarks_skipped}",
        f"Anotaciones añadidas / omitidas: {report.annotations_added} / {report.annotations_skipped}",
        f"Archivos extraídos / reutilizados: {report.files_extracted} / {report.files_reused}",
    ])
    if report.covers_extracted:
        lines.append(f"Portadas extraídas: {report.covers_extracted}")
    if report.backup_path:
        lines.append(f"\nRespaldo automático creado en:\n{report.backup_path}")
    if report.warnings:
        lines.append(f"\nAvisos ({len(report.warnings)}):")
        lines.extend(f"  - {w}" for w in report.warnings[:8])
        if len(report.warnings) > 8:
            lines.append(f"  … y {len(report.warnings) - 8} más")
    return "\n".join(lines)


class _PackageWorker(QThread):
    progress = Signal(int, int, str)
    succeeded = Signal(object)
    failed = Signal(object)

    def __init__(
        self,
        task: Callable[[Callable[[int, int, str], None]], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._task = task

    def _emit_progress(self, current: int, total: int, label: str) -> None:
        self.progress.emit(int(current), int(total), str(label or ""))

    def run(self) -> None:
        try:
            result = self._task(self._emit_progress)
        except Exception as exc:
            self.failed.emit(exc)
        else:
            self.succeeded.emit(result)


class PackageProgressDialog(QDialog):
    """Ejecuta una operación de paquete en segundo plano sin bloquear la UI."""

    def __init__(
        self,
        title: str,
        task: Callable[[Callable[[int, int, str], None]], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(440)
        self.setModal(True)

        self.result_value: Any = None
        self.error: Exception | None = None
        self._running = True

        self._label = QLabel("Preparando…")
        self._label.setWordWrap(True)
        self._bar = QProgressBar()
        self._bar.setRange(0, 0)

        lay = QVBoxLayout(self)
        lay.addWidget(self._label)
        lay.addWidget(self._bar)

        self._worker = _PackageWorker(task, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.succeeded.connect(self._on_succeeded)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_progress(self, current: int, total: int, text: str) -> None:
        if total > 0:
            self._bar.setRange(0, total)
            self._bar.setValue(min(current, total))
        else:
            self._bar.setRange(0, 0)
        if text:
            self._label.setText(text)

    def _on_succeeded(self, value: Any) -> None:
        self._worker.wait()
        self._running = False
        self.result_value = value
        self.accept()

    def _on_failed(self, exc: Exception) -> None:
        self._worker.wait()
        self._running = False
        self.error = exc
        self.reject()

    def closeEvent(self, event) -> None:
        if self._running:
            event.ignore()
            return
        super().closeEvent(event)


def _show_package_error(parent: QWidget | None, title: str, exc: Exception) -> None:
    if isinstance(exc, (PackageError, FileNotFoundError, ValueError)):
        QMessageBox.warning(parent, title, str(exc))
    else:
        QMessageBox.critical(parent, title, f"Error inesperado:\n{exc}")


class ExportPackageDialog(QDialog):
    """Configura la exportación selectiva de un paquete portable ``.lumenpkg``."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        default_type: str | None = None,
        collection_id: int | None = None,
        book_paths: Sequence[str] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Exportar paquete portable (.lumenpkg)")
        self.setMinimumWidth(560)

        self._db_path = Path(db_path).expanduser()
        self._book_paths = tuple(p for p in (book_paths or ()) if p)
        self._collections = _load_local_collections(self._db_path)
        self._col_names = dict(self._collections)

        if default_type is None:
            if collection_id is not None:
                default_type = "collection"
            elif self._book_paths:
                default_type = "selection"
            else:
                default_type = "library"

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self.type_combo = QComboBox()
        if self._collections:
            self.type_combo.addItem("Colección", "collection")
        if self._book_paths:
            self.type_combo.addItem(
                f"Selección actual ({len(self._book_paths)} libro(s))", "selection"
            )
        self.type_combo.addItem("Solo bibliografía (sin archivos ni notas)", "bibliography")
        self.type_combo.addItem("Biblioteca completa", "library")

        idx = self.type_combo.findData(default_type)
        if idx >= 0:
            self.type_combo.setCurrentIndex(idx)

        self.col_combo = QComboBox()
        for cid, label in self._collections:
            self.col_combo.addItem(label, cid)
        if collection_id is not None:
            cidx = self.col_combo.findData(int(collection_id))
            if cidx >= 0:
                self.col_combo.setCurrentIndex(cidx)

        self.subcol_chk = QCheckBox("Incluir subcolecciones")
        self.subcol_chk.setChecked(True)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Opcional (por defecto toma el nombre de la colección)")
        self.author_edit = QLineEdit()
        self.author_edit.setPlaceholderText("Opcional")
        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText("Descripción breve del paquete (opcional)")
        self.desc_edit.setMaximumHeight(68)

        dest_row = QHBoxLayout()
        self.dest_edit = QLineEdit(str(Path.home() / f"{self._suggested_stem()}{PACKAGE_EXT}"))
        btn_browse = QPushButton("Examinar…")
        btn_browse.clicked.connect(self._choose_destination)
        dest_row.addWidget(self.dest_edit, 1)
        dest_row.addWidget(btn_browse)

        form.addRow("Alcance:", self.type_combo)
        form.addRow("Colección:", self.col_combo)
        form.addRow("", self.subcol_chk)
        form.addRow("Título:", self.title_edit)
        form.addRow("Autor:", self.author_edit)
        form.addRow("Descripción:", self.desc_edit)
        form.addRow("Destino:", dest_row)

        content_box = QGroupBox("Contenido y privacidad (limpio por defecto para compartir)")
        content_lay = QVBoxLayout(content_box)
        self.include_collections_chk = QCheckBox("Conservar estructura de colecciones")
        self.include_collections_chk.setChecked(True)
        self.include_files_chk = QCheckBox("Incluir archivos (PDF/EPUB/etc.)")
        self.include_files_chk.setChecked(False)
        self.include_covers_chk = QCheckBox("Incluir portadas personalizadas")
        self.include_covers_chk.setChecked(False)
        self.include_annotations_chk = QCheckBox("Incluir subrayados y notas")
        self.include_annotations_chk.setChecked(True)
        self.include_bookmarks_chk = QCheckBox("Incluir marcadores")
        self.include_bookmarks_chk.setChecked(True)
        self.include_personal_chk = QCheckBox("Incluir estado personal (progreso, fuente, fechas)")
        self.include_personal_chk.setChecked(False)
        self.include_tasks_chk = QCheckBox("Incluir tareas y fechas límite")
        self.include_tasks_chk.setChecked(False)
        self.include_paths_chk = QCheckBox("Incluir rutas locales de tu equipo")
        self.include_paths_chk.setChecked(False)

        self.bib_hint = QLabel(
            "En modo bibliografía solo se exportan metadatos y vistas interoperables."
        )
        self.bib_hint.setWordWrap(True)

        for w in (
            self.include_collections_chk,
            self.include_files_chk,
            self.include_covers_chk,
            self.include_annotations_chk,
            self.include_bookmarks_chk,
            self.include_personal_chk,
            self.include_tasks_chk,
            self.include_paths_chk,
            self.bib_hint,
        ):
            content_lay.addWidget(w)

        views_box = QGroupBox("Vistas interoperables incluidas en el paquete")
        views_row = QHBoxLayout(views_box)
        self.fmt_bib_chk = QCheckBox("BibTeX (.bib)")
        self.fmt_bib_chk.setChecked(True)
        self.fmt_csv_chk = QCheckBox("CSV (.csv)")
        self.fmt_csv_chk.setChecked(True)
        self.fmt_md_chk = QCheckBox("Markdown (.md)")
        self.fmt_md_chk.setChecked(True)
        views_row.addWidget(self.fmt_bib_chk)
        views_row.addWidget(self.fmt_csv_chk)
        views_row.addWidget(self.fmt_md_chk)
        views_row.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Exportar paquete")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(content_box)
        lay.addWidget(views_box)
        lay.addWidget(buttons)

        self.type_combo.currentIndexChanged.connect(self._sync_state)
        self.include_files_chk.toggled.connect(self._on_include_files_toggled)
        self._sync_state()

    def _suggested_stem(self) -> str:
        ptype = str(self.type_combo.currentData() or "library") if hasattr(self, "type_combo") else "library"
        if ptype == "collection" and hasattr(self, "col_combo"):
            cid = self.col_combo.currentData()
            if cid is not None and cid in self._col_names:
                return f"coleccion_{_safe_stem(self._col_names[cid], 'lumen')}"
        if ptype == "selection":
            return "seleccion_lumen"
        if ptype == "bibliography":
            return "bibliografia_lumen"
        return "biblioteca_lumen"

    def _on_include_files_toggled(self, checked: bool) -> None:
        if checked and self.include_covers_chk.isEnabled():
            self.include_covers_chk.setChecked(True)

    def _sync_state(self) -> None:
        ptype = str(self.type_combo.currentData() or "library")
        is_col = ptype == "collection"
        is_bib = ptype == "bibliography"

        self.col_combo.setEnabled(is_col)
        self.subcol_chk.setEnabled(is_col)
        self.include_collections_chk.setEnabled(not is_col)
        if is_col:
            self.include_collections_chk.setChecked(True)

        for chk in (
            self.include_files_chk,
            self.include_covers_chk,
            self.include_annotations_chk,
            self.include_bookmarks_chk,
            self.include_personal_chk,
            self.include_tasks_chk,
            self.include_paths_chk,
        ):
            chk.setEnabled(not is_bib)
        self.bib_hint.setVisible(is_bib)

    def _choose_destination(self) -> None:
        current = self.dest_edit.text().strip()
        start = current or str(Path.home() / f"{self._suggested_stem()}{PACKAGE_EXT}")
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Guardar paquete portable",
            start,
            f"Paquete Lumen (*{PACKAGE_EXT});;Todos los archivos (*)",
        )
        if chosen:
            path = Path(chosen)
            if path.suffix.lower() not in (PACKAGE_EXT, ".zip"):
                path = Path(f"{path}{PACKAGE_EXT}")
            self.dest_edit.setText(str(path))

    def _validate_and_accept(self) -> None:
        ptype = str(self.type_combo.currentData() or "")
        if ptype == "collection" and self.col_combo.currentData() is None:
            QMessageBox.warning(self, "Exportar paquete", "Selecciona una colección.")
            return
        if ptype == "selection" and not self._book_paths:
            QMessageBox.warning(self, "Exportar paquete", "No hay libros seleccionados.")
            return
        raw_dest = self.dest_edit.text().strip()
        if not raw_dest:
            QMessageBox.warning(self, "Exportar paquete", "Elige una ruta de destino.")
            self.dest_edit.setFocus()
            return
        self.accept()

    def destination_path(self) -> Path:
        raw = Path(self.dest_edit.text().strip()).expanduser()
        if raw.suffix.lower() not in (PACKAGE_EXT, ".zip"):
            raw = Path(f"{raw}{PACKAGE_EXT}")
        return raw

    def build_options(self) -> PackageExportOptions:
        ptype = str(self.type_combo.currentData() or "library")
        is_bib = ptype == "bibliography"
        extra: list[str] = []
        if self.fmt_bib_chk.isChecked():
            extra.append("bibtex")
        if self.fmt_csv_chk.isChecked():
            extra.append("csv")
        if self.fmt_md_chk.isChecked():
            extra.append("markdown")

        col_id = int(self.col_combo.currentData()) if ptype == "collection" else None
        book_paths = self._book_paths if ptype == "selection" else None

        return PackageExportOptions(
            package_type=ptype,
            title=self.title_edit.text().strip(),
            description=self.desc_edit.toPlainText().strip(),
            author=self.author_edit.text().strip(),
            collection_id=col_id,
            include_subcollections=self.subcol_chk.isChecked(),
            book_paths=book_paths,
            include_collections=self.include_collections_chk.isChecked() or ptype == "collection",
            include_files=False if is_bib else self.include_files_chk.isChecked(),
            include_covers=False if is_bib else self.include_covers_chk.isChecked(),
            include_annotations=False if is_bib else self.include_annotations_chk.isChecked(),
            include_bookmarks=False if is_bib else self.include_bookmarks_chk.isChecked(),
            include_personal_state=False if is_bib else self.include_personal_chk.isChecked(),
            include_tasks=False if is_bib else self.include_tasks_chk.isChecked(),
            include_local_paths=False if is_bib else self.include_paths_chk.isChecked(),
            extra_formats=tuple(extra),
        )


class ImportPackageDialog(QDialog):
    """Inspecciona en solo lectura un ``.lumenpkg`` y configura su fusión segura."""

    def __init__(
        self,
        db_path: str | Path,
        *,
        package_path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Importar paquete portable (.lumenpkg)")
        self.setMinimumSize(700, 600)

        self._db_path = Path(db_path).expanduser()
        self._inspection: PackageInspection | None = None
        self._collections = _load_local_collections(self._db_path)

        path_row = QHBoxLayout()
        self.pkg_edit = QLineEdit(str(Path(package_path).expanduser()) if package_path else "")
        self.pkg_edit.setPlaceholderText(f"Selecciona un archivo {PACKAGE_EXT}")
        btn_browse = QPushButton("Examinar…")
        btn_browse.clicked.connect(self._choose_package)
        path_row.addWidget(QLabel("Paquete:"))
        path_row.addWidget(self.pkg_edit, 1)
        path_row.addWidget(btn_browse)

        meta_box = QGroupBox("Resumen del paquete")
        meta_form = QFormLayout(meta_box)
        self.lbl_meta = QLabel("Selecciona un paquete para inspeccionarlo antes de importar.")
        self.lbl_meta.setWordWrap(True)
        self.lbl_counts = QLabel("")
        self.lbl_counts.setWordWrap(True)
        self.lbl_warnings = QLabel("")
        self.lbl_warnings.setWordWrap(True)
        self.lbl_warnings.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_warnings.setVisible(False)
        meta_form.addRow(self.lbl_meta)
        meta_form.addRow("Cambios:", self.lbl_counts)
        meta_form.addRow("Avisos:", self.lbl_warnings)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Título", "Autor", "Año", "Acción", "Archivo"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        opts_box = QGroupBox("Opciones de importación y fusión segura")
        opts_form = QFormLayout(opts_box)

        files_row = QHBoxLayout()
        default_files_dir = str(self._db_path.parent / "imported_files")
        self.files_dir_edit = QLineEdit()
        self.files_dir_edit.setPlaceholderText(default_files_dir)
        btn_files_dir = QPushButton("Elegir…")
        btn_files_dir.clicked.connect(self._choose_files_dir)
        files_row.addWidget(self.files_dir_edit, 1)
        files_row.addWidget(btn_files_dir)

        self.parent_col_combo = QComboBox()
        self.parent_col_combo.addItem("(Raíz de la biblioteca)", None)
        for cid, label in self._collections:
            self.parent_col_combo.addItem(label, cid)

        self.import_collections_chk = QCheckBox("Importar colecciones")
        self.import_collections_chk.setChecked(True)
        self.extract_files_chk = QCheckBox("Extraer archivos incluidos en el paquete")
        self.extract_files_chk.setChecked(True)
        self.extract_covers_chk = QCheckBox("Extraer portadas incluidas")
        self.extract_covers_chk.setChecked(True)
        self.import_annotations_chk = QCheckBox("Importar subrayados y notas (sin duplicar)")
        self.import_annotations_chk.setChecked(True)
        self.import_bookmarks_chk = QCheckBox("Importar marcadores (sin duplicar)")
        self.import_bookmarks_chk.setChecked(True)
        self.merge_meta_chk = QCheckBox("Rellenar metadatos vacíos y unir etiquetas (no sobrescribe)")
        self.merge_meta_chk.setChecked(True)
        self.import_personal_chk = QCheckBox("Importar estado personal (solo en libros nuevos)")
        self.import_personal_chk.setChecked(False)
        self.import_tasks_chk = QCheckBox("Importar tareas (solo en libros nuevos)")
        self.import_tasks_chk.setChecked(False)
        self.create_backup_chk = QCheckBox("Crear respaldo automático de la BD antes de fusionar")
        self.create_backup_chk.setChecked(True)
        self.verify_sha_chk = QCheckBox("Verificar integridad SHA-256")
        self.verify_sha_chk.setChecked(True)

        opts_form.addRow("Carpeta de archivos:", files_row)
        opts_form.addRow("Colocar colecciones bajo:", self.parent_col_combo)
        for chk in (
            self.import_collections_chk,
            self.extract_files_chk,
            self.extract_covers_chk,
            self.import_annotations_chk,
            self.import_bookmarks_chk,
            self.merge_meta_chk,
            self.import_personal_chk,
            self.import_tasks_chk,
            self.create_backup_chk,
            self.verify_sha_chk,
        ):
            opts_form.addRow("", chk)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._ok_btn = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok_btn.setText("Importar y fusionar")
        self._ok_btn.setEnabled(False)
        self._buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
        self._buttons.accepted.connect(self._validate_and_accept)
        self._buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(path_row)
        lay.addWidget(meta_box)
        lay.addWidget(self.table, 1)
        lay.addWidget(opts_box)
        lay.addWidget(self._buttons)

        self.import_collections_chk.toggled.connect(self.parent_col_combo.setEnabled)

        if package_path:
            self._inspect(Path(package_path))

    def _choose_package(self) -> None:
        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar paquete Lumen",
            str(Path.home()),
            f"Paquete Lumen (*{PACKAGE_EXT} *.zip);;Todos los archivos (*)",
        )
        if chosen:
            self.pkg_edit.setText(chosen)
            self._inspect(Path(chosen))

    def _choose_files_dir(self) -> None:
        start = self.files_dir_edit.text().strip() or str(self._db_path.parent)
        chosen = QFileDialog.getExistingDirectory(self, "Carpeta para archivos importados", start)
        if chosen:
            self.files_dir_edit.setText(chosen)

    def _inspect(self, path: Path) -> None:
        self._inspection = None
        self._ok_btn.setEnabled(False)
        self.table.setRowCount(0)
        self.lbl_counts.setText("")
        self.lbl_warnings.setVisible(False)
        try:
            ins = inspect_package(path, self._db_path)
        except Exception as exc:
            self.lbl_meta.setText(f"No se pudo abrir el paquete: {exc}")
            _show_package_error(self, "Inspeccionar paquete", exc)
            return

        self._inspection = ins
        ptype_label = _PKG_TYPE_LABELS.get(ins.package_type, ins.package_type)
        meta_parts = [
            f"<b>{html.escape(ins.title or path.name)}</b> — "
            f"{html.escape(ptype_label)} · v{html.escape(ins.format_version)} · {html.escape(ins.mode)}"
        ]
        if ins.author or ins.created_at:
            meta_parts.append(
                " · ".join(html.escape(p) for p in (ins.author, ins.created_at) if p)
            )
        if ins.description:
            meta_parts.append(html.escape(ins.description))
        self.lbl_meta.setText("<br>".join(meta_parts))

        self.lbl_counts.setText(
            f"Libros: {ins.new_books_count} nuevos, {ins.matched_books_count} coinciden "
            f"({ins.upgrade_virtual_count} completan ref. virtual, {ins.needs_local_file_count} sin archivo local) · "
            f"Marcadores: {ins.new_bookmarks_count} nuevos / {ins.duplicate_bookmarks_count} ya existen · "
            f"Anotaciones: {ins.new_annotations_count} nuevas / {ins.duplicate_annotations_count} ya existen"
        )
        if ins.warnings:
            self.lbl_warnings.setText("\n".join(ins.warnings[:5]))
            self.lbl_warnings.setVisible(True)

        self.table.setRowCount(len(ins.books))
        for row, book in enumerate(ins.books):
            status = _STATUS_LABELS.get(book.get("match_status", ""), str(book.get("match_status") or ""))
            if book.get("has_embedded_file"):
                file_label = "Incluido"
            elif book.get("needs_local_file"):
                file_label = "Requiere local"
            else:
                file_label = "Ya local"

            self.table.setItem(row, 0, QTableWidgetItem(str(book.get("title") or "")))
            self.table.setItem(row, 1, QTableWidgetItem(str(book.get("author") or "")))
            self.table.setItem(row, 2, QTableWidgetItem(str(book.get("year") or "")))
            self.table.setItem(row, 3, QTableWidgetItem(status))
            self.table.setItem(row, 4, QTableWidgetItem(file_label))

        has_files = bool(ins.counts.get("files_included")) or any(
            b.get("has_embedded_file") for b in ins.books
        )
        has_covers = bool(ins.counts.get("covers_included"))
        has_personal = bool(ins.privacy.get("include_personal_state"))
        has_tasks = bool(ins.privacy.get("include_tasks"))

        self.extract_files_chk.setEnabled(has_files)
        self.extract_files_chk.setChecked(has_files)
        self.extract_covers_chk.setEnabled(has_covers)
        self.extract_covers_chk.setChecked(has_covers)
        self.import_personal_chk.setEnabled(has_personal)
        self.import_personal_chk.setChecked(False)
        self.import_tasks_chk.setEnabled(has_tasks)
        self.import_tasks_chk.setChecked(False)
        self.import_collections_chk.setEnabled(bool(ins.collections))
        self.import_collections_chk.setChecked(bool(ins.collections))
        self.parent_col_combo.setEnabled(bool(ins.collections))

        self._ok_btn.setEnabled(True)

    def _validate_and_accept(self) -> None:
        if self._inspection is None:
            QMessageBox.warning(self, "Importar paquete", "Selecciona un paquete válido.")
            return
        self.accept()

    def package_path(self) -> Path:
        return Path(self.pkg_edit.text().strip()).expanduser()

    def build_options(self) -> PackageImportOptions:
        raw_dir = self.files_dir_edit.text().strip()
        target_cid = self.parent_col_combo.currentData() if self.import_collections_chk.isChecked() else None
        return PackageImportOptions(
            files_dir=Path(raw_dir).expanduser() if raw_dir else None,
            create_backup=self.create_backup_chk.isChecked(),
            extract_files=self.extract_files_chk.isEnabled() and self.extract_files_chk.isChecked(),
            extract_covers=self.extract_covers_chk.isEnabled() and self.extract_covers_chk.isChecked(),
            import_collections=self.import_collections_chk.isEnabled() and self.import_collections_chk.isChecked(),
            target_parent_collection_id=int(target_cid) if target_cid is not None else None,
            import_annotations=self.import_annotations_chk.isChecked(),
            import_bookmarks=self.import_bookmarks_chk.isChecked(),
            import_personal_state=self.import_personal_chk.isEnabled() and self.import_personal_chk.isChecked(),
            import_tasks=self.import_tasks_chk.isEnabled() and self.import_tasks_chk.isChecked(),
            merge_metadata=self.merge_meta_chk.isChecked(),
            verify_sha256=self.verify_sha_chk.isChecked(),
        )


def run_export_package_dialog(
    parent: QWidget | None,
    db_path: str | Path,
    *,
    default_type: str | None = None,
    collection_id: int | None = None,
    book_paths: Sequence[str] | None = None,
) -> PackageExportReport | None:
    """Abre el diálogo de exportación, ejecuta en segundo plano y muestra el reporte."""
    dlg = ExportPackageDialog(
        db_path,
        default_type=default_type,
        collection_id=collection_id,
        book_paths=book_paths,
        parent=parent,
    )
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    dest = dlg.destination_path()
    opts = dlg.build_options()

    progress = PackageProgressDialog(
        "Exportando paquete portable…",
        lambda cb: export_package(db_path, dest, opts, progress_cb=cb),
        parent=parent,
    )
    if progress.exec() != QDialog.DialogCode.Accepted:
        if progress.error is not None:
            _show_package_error(parent, "Exportar paquete", progress.error)
        return None

    report: PackageExportReport = progress.result_value
    QMessageBox.information(parent, "Paquete exportado", format_export_report(report))
    return report


def run_import_package_dialog(
    parent: QWidget | None,
    db_path: str | Path,
    *,
    package_path: str | Path | None = None,
) -> PackageImportReport | None:
    """Abre el diálogo de inspección/importación, fusiona en segundo plano y muestra el reporte."""
    dlg = ImportPackageDialog(db_path, package_path=package_path, parent=parent)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return None
    pkg = dlg.package_path()
    opts = dlg.build_options()

    progress = PackageProgressDialog(
        "Importando paquete portable…",
        lambda cb: import_package(pkg, db_path, opts, progress_cb=cb),
        parent=parent,
    )
    if progress.exec() != QDialog.DialogCode.Accepted:
        if progress.error is not None:
            _show_package_error(parent, "Importar paquete", progress.error)
        return None

    report: PackageImportReport = progress.result_value
    QMessageBox.information(parent, "Paquete importado", format_import_report(report))
    return report
