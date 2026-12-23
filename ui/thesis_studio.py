"""Asistente y panel de proyectos de escritura (tesis y artículos) para Lumen."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import QSettings, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import APP
import proyectos
import reportes
from store import Store
from ui.sources_panel import SourcesCitationsPanel

_SETTINGS_ROOT_KEY = "projects/root_dir"
_SETTINGS_RECENT_KEY = "projects/recent_dirs"
_MAX_RECENT = 15
_EDITOR_EXTS = {".tex", ".bib", ".md", ".txt", ".py", ".json"}
_REPORTS_SUBDIR = "reportes"


def _default_projects_root() -> str:
    return str(Path.home() / "Documentos" / "LumenProyectos")


def _row_value(row: Any, key: str, default: Any = "") -> Any:
    if isinstance(row, Mapping):
        val = row.get(key, default)
    else:
        try:
            val = row[key]
        except (KeyError, IndexError, TypeError):
            val = default
    return default if val is None else val


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    if isinstance(row, Mapping):
        return dict(row.items())
    return dict(row)


def filter_store_rows(store: Store, source_filter: Mapping[str, Any] | None) -> list:
    """Devuelve las filas de Store que coinciden con el source_filter del proyecto."""
    all_rows = list(store.all())
    if not source_filter:
        return all_rows
    kind = str(source_filter.get("kind") or "all")
    value = source_filter.get("value")
    if kind == "all" or value in (None, ""):
        return all_rows
    if kind == "collection":
        try:
            paths = store.books_in_collection_tree(int(value))
        except (TypeError, ValueError):
            return []
        return [r for r in all_rows if _row_value(r, "path") in paths]
    if kind in ("subject", "semester"):
        return [r for r in all_rows if _row_value(r, kind) == value]
    if kind == "tag":
        target = str(value).strip()
        return [
            r
            for r in all_rows
            if target in [t.strip() for t in str(_row_value(r, "tags", "")).split(",") if t.strip()]
        ]
    return all_rows


def group_annotations_by_path(store: Store) -> dict[str, list[dict[str, Any]]]:
    """Agrupa las anotaciones de store.all_anns_with_books() por ruta del documento."""
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in store.all_anns_with_books():
        path = str(_row_value(row, "path", ""))
        if not path:
            continue
        grouped.setdefault(path, []).append(_row_to_dict(row))
    return grouped


def describe_source_filter(store: Store, source_filter: Mapping[str, Any] | None) -> str:
    """Etiqueta legible del filtro de biblioteca vinculado al proyecto."""
    if not source_filter:
        return "Toda la biblioteca"
    kind = str(source_filter.get("kind") or "all")
    value = source_filter.get("value")
    if kind == "all" or value in (None, ""):
        return "Toda la biblioteca"
    if kind == "collection":
        try:
            cid = int(value)
        except (TypeError, ValueError):
            return "Categoría"
        for c in store.collections():
            if _row_value(c, "id") == cid:
                return f"Categoría: {_row_value(c, 'name')}"
        return f"Categoría #{cid} (eliminada)"
    labels = {"subject": "Materia", "semester": "Semestre", "tag": "Etiqueta"}
    return f"{labels.get(kind, kind)}: {value}"


def build_book_report_tex(
    book_row: Any,
    annotations: list[dict[str, Any]],
    *,
    template: str = "reporte",
    student_name: str = "",
    preferred_bibkey: str = "",
) -> str:
    """Adapta una fila de Store al formato que espera reportes.build_report_tex."""
    book_dict = _row_to_dict(book_row)
    if preferred_bibkey and not str(book_dict.get("bibkey") or "").strip():
        book_dict["bibkey"] = preferred_bibkey
    return reportes.build_report_tex(
        book_dict,
        annotations,
        template=template,
        student_name=student_name.strip(),
    )


def _populate_source_combo(
    combo: QComboBox,
    store: Store,
    current_filter: Mapping[str, Any] | None = None,
) -> None:
    combo.clear()
    combo.addItem("Toda la biblioteca", {"kind": "all", "value": None})

    cols = list(store.collections())
    by_parent: dict[int | None, list] = {}
    for c in cols:
        by_parent.setdefault(_row_value(c, "parent_id", None), []).append(c)

    def _add_cols(parent_id: int | None, depth: int = 0) -> None:
        for c in by_parent.get(parent_id, []):
            indent = "  " * depth
            name = str(_row_value(c, "name", ""))
            cid = _row_value(c, "id")
            combo.addItem(f"Categoría · {indent}{name}", {"kind": "collection", "value": cid})
            _add_cols(cid, depth + 1)

    _add_cols(None)

    for val in store.distinct_values("subject"):
        combo.addItem(f"Materia · {val}", {"kind": "subject", "value": val})
    for val in store.distinct_values("semester"):
        combo.addItem(f"Semestre · {val}", {"kind": "semester", "value": val})
    for val in store.distinct_tags():
        combo.addItem(f"Etiqueta · {val}", {"kind": "tag", "value": val})

    if current_filter:
        target_kind = str(current_filter.get("kind") or "all")
        target_val = current_filter.get("value")
        for i in range(combo.count()):
            data = combo.itemData(i) or {}
            if str(data.get("kind") or "all") == target_kind and data.get("value") == target_val:
                combo.setCurrentIndex(i)
                return


class NewProjectDialog(QDialog):
    """Asistente rápido para crear una tesis o artículo modular con Lumen."""

    def __init__(self, store: Store, base_dir: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Nuevo proyecto de escritura")
        self.setMinimumWidth(520)
        self._store = store
        self._base_dir = Path(base_dir or _default_projects_root())
        self._manual_dir = False

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("Ej. Política monetaria y productividad (2015–2025)")

        self.author_edit = QLineEdit()
        self.author_edit.setPlaceholderText("Nombre del autor o autores")

        self.inst_edit = QLineEdit()
        self.inst_edit.setPlaceholderText("Universidad, facultad o centro (opcional)")

        self.template_combo = QComboBox()
        for key, label in proyectos.TEMPLATES.items():
            self.template_combo.addItem(label, key)

        self.engine_combo = QComboBox()
        for eng in proyectos.ENGINES:
            self.engine_combo.addItem(eng, eng)
        idx_pdf = self.engine_combo.findData("pdflatex")
        if idx_pdf >= 0:
            self.engine_combo.setCurrentIndex(idx_pdf)

        self.style_combo = QComboBox()
        for key, label in proyectos.CITATION_STYLES.items():
            self.style_combo.addItem(label, key)

        self.backend_combo = QComboBox()
        for back in proyectos.BIB_BACKENDS:
            self.backend_combo.addItem(back, back)

        self.source_combo = QComboBox()
        _populate_source_combo(self.source_combo, self._store)

        dir_row = QHBoxLayout()
        self.dir_edit = QLineEdit(str(self._base_dir / "proyecto"))
        btn_browse = QPushButton("Examinar…")
        btn_browse.clicked.connect(self._choose_dir)
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(btn_browse)

        self.sync_check = QCheckBox("Sincronizar referencias.bib desde la biblioteca al crear")
        self.sync_check.setChecked(True)

        form.addRow("Título:", self.title_edit)
        form.addRow("Autor:", self.author_edit)
        form.addRow("Institución:", self.inst_edit)
        form.addRow("Plantilla:", self.template_combo)
        form.addRow("Motor LaTeX:", self.engine_combo)
        form.addRow("Estilo de cita:", self.style_combo)
        form.addRow("Bibliografía:", self.backend_combo)
        form.addRow("Fuentes vinculadas:", self.source_combo)
        form.addRow("Carpeta destino:", dir_row)
        form.addRow("", self.sync_check)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Crear proyecto")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(buttons)

        self.title_edit.textChanged.connect(self._update_suggested_dir)
        self.dir_edit.textEdited.connect(self._mark_manual_dir)

    def _mark_manual_dir(self, _text: str) -> None:
        self._manual_dir = True

    def _update_suggested_dir(self, text: str) -> None:
        if self._manual_dir:
            return
        slug = proyectos.slugify(text, "proyecto")
        self.dir_edit.setText(str(self._base_dir / slug))

    def _choose_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Seleccionar carpeta base para el proyecto",
            str(self._base_dir),
        )
        if chosen:
            slug = proyectos.slugify(self.title_edit.text(), "proyecto")
            self._manual_dir = True
            self.dir_edit.setText(str(Path(chosen) / slug))

    def _validate_and_accept(self) -> None:
        if not self.title_edit.text().strip():
            QMessageBox.warning(self, APP, "Escribe un título para el proyecto.")
            self.title_edit.setFocus()
            return
        if not self.dir_edit.text().strip():
            QMessageBox.warning(self, APP, "Selecciona una carpeta destino.")
            self.dir_edit.setFocus()
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {
            "target_dir": self.dir_edit.text().strip(),
            "title": self.title_edit.text().strip(),
            "author": self.author_edit.text().strip(),
            "institution": self.inst_edit.text().strip(),
            "template": str(self.template_combo.currentData()),
            "engine": str(self.engine_combo.currentData()),
            "citation_style": str(self.style_combo.currentData()),
            "bib_backend": str(self.backend_combo.currentData()),
            "source_filter": dict(self.source_combo.currentData() or {"kind": "all", "value": None}),
            "sync_now": self.sync_check.isChecked(),
        }


class ThesisStudioWindow(QMainWindow):
    """Ventana independiente para crear, organizar proyectos y generar reportes LaTeX."""

    openFileRequested = Signal(str)
    insertTexRequested = Signal(str, bool)
    projectChanged = Signal(str)

    def __init__(self, store: Store, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self._settings = QSettings("lumen", "lumen")
        self._current_dir: Path | None = None
        self._current_project: dict[str, Any] | None = None
        self._last_prefilled_author: str = ""
        self._anns_by_path: dict[str, list[dict[str, Any]]] = {}
        self._report_books: dict[str, dict[str, Any]] = {}

        self.setWindowTitle(f"{APP} — Proyectos de escritura")
        self.resize(980, 640)

        # --- Panel izquierdo: proyectos descubiertos / recientes ---
        left = QWidget()
        l_lay = QVBoxLayout(left)
        l_lay.setContentsMargins(10, 10, 6, 10)
        l_lay.setSpacing(8)

        lbl_projs = QLabel("Proyectos")
        lbl_projs.setStyleSheet("font-weight: 600; font-size: 14px;")

        self.btn_new = QPushButton("Nuevo proyecto…")
        self.btn_open = QPushButton("Abrir carpeta…")
        self.btn_root = QPushButton("Carpeta raíz…")
        self.btn_refresh = QPushButton("Actualizar")

        self.proj_list = QListWidget()
        self.proj_list.currentItemChanged.connect(self._on_project_selected)

        btn_row_1 = QHBoxLayout()
        btn_row_1.addWidget(self.btn_new)
        btn_row_1.addWidget(self.btn_open)

        btn_row_2 = QHBoxLayout()
        btn_row_2.addWidget(self.btn_root)
        btn_row_2.addWidget(self.btn_refresh)

        l_lay.addWidget(lbl_projs)
        l_lay.addLayout(btn_row_1)
        l_lay.addLayout(btn_row_2)
        l_lay.addWidget(self.proj_list, 1)

        # --- Panel derecho: encabezado + pestañas ---
        right = QWidget()
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(10, 10, 10, 10)
        r_lay.setSpacing(8)

        self.lbl_title = QLabel("Selecciona o crea un proyecto")
        self.lbl_title.setStyleSheet("font-weight: 600; font-size: 18px;")
        self.lbl_title.setWordWrap(True)

        self.lbl_meta = QLabel("")
        self.lbl_meta.setWordWrap(True)

        self.tabs = QTabWidget()

        # Pestaña 1: Archivos del proyecto
        tab_files = QWidget()
        tf_lay = QVBoxLayout(tab_files)
        tf_lay.setContentsMargins(8, 8, 8, 8)
        tf_lay.setSpacing(8)

        self.btn_add_section = QPushButton("Nueva sección…")
        self.btn_sync_bib = QPushButton("Sincronizar referencias.bib")
        self.btn_change_source = QPushButton("Cambiar fuente…")
        self.btn_open_editor = QPushButton("Abrir en Editor")
        self.btn_open_folder = QPushButton("Mostrar carpeta")

        act_row = QHBoxLayout()
        act_row.addWidget(self.btn_add_section)
        act_row.addWidget(self.btn_sync_bib)
        act_row.addWidget(self.btn_change_source)
        act_row.addStretch(1)
        act_row.addWidget(self.btn_open_editor)
        act_row.addWidget(self.btn_open_folder)

        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderLabels(["Archivo", "Ruta relativa"])
        self.file_tree.setColumnWidth(0, 260)
        self.file_tree.itemDoubleClicked.connect(self._on_file_activated)

        tf_lay.addLayout(act_row)
        tf_lay.addWidget(self.file_tree, 1)

        # Pestaña 2: Reportes rápidos (reportes.build_report_tex)
        tab_reports = QWidget()
        tr_lay = QVBoxLayout(tab_reports)
        tr_lay.setContentsMargins(12, 12, 12, 12)
        tr_lay.setSpacing(10)

        rep_intro = QLabel(
            "Genera un documento LaTeX independiente (no se inserta en main.tex) "
            "a partir de un libro o artículo de Lumen y sus anotaciones."
        )
        rep_intro.setWordWrap(True)

        rep_form = QFormLayout()
        rep_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        self.rep_only_proj_check = QCheckBox("Mostrar solo documentos vinculados al proyecto actual")
        self.rep_only_proj_check.setChecked(True)

        self.rep_book_combo = QComboBox()
        self.rep_book_info = QLabel("")
        self.rep_book_info.setWordWrap(True)

        self.rep_template_combo = QComboBox()
        for key, label in reportes.TEMPLATES.items():
            self.rep_template_combo.addItem(label, key)

        self.rep_student_edit = QLineEdit()
        self.rep_student_edit.setPlaceholderText("Nombre del estudiante o autor del reporte (opcional)")

        rep_form.addRow("", self.rep_only_proj_check)
        rep_form.addRow("Documento:", self.rep_book_combo)
        rep_form.addRow("", self.rep_book_info)
        rep_form.addRow("Plantilla:", self.rep_template_combo)
        rep_form.addRow("Autor / estudiante:", self.rep_student_edit)

        rep_btns = QHBoxLayout()
        self.btn_rep_refresh = QPushButton("Actualizar lista")
        self.btn_rep_save_as = QPushButton("Guardar .tex como…")
        self.btn_rep_create_proj = QPushButton("Generar en reportes/ y abrir en Editor")
        rep_btns.addWidget(self.btn_rep_refresh)
        rep_btns.addStretch(1)
        rep_btns.addWidget(self.btn_rep_save_as)
        rep_btns.addWidget(self.btn_rep_create_proj)

        tr_lay.addWidget(rep_intro)
        tr_lay.addLayout(rep_form)
        tr_lay.addLayout(rep_btns)
        tr_lay.addStretch(1)

        self.tabs.addTab(tab_files, "Archivos del proyecto")
        self.tabs.addTab(tab_reports, "Reportes rápidos")

        self.sources_panel = SourcesCitationsPanel(self.store, self)
        self.sources_panel.insertTexRequested.connect(self.insertTexRequested.emit)
        self.sources_panel.statusMessage.connect(
            lambda msg: self.statusBar().showMessage(msg, 4500)
        )
        self.tabs.addTab(self.sources_panel, "Fuentes y citas")

        r_lay.addWidget(self.lbl_title)
        r_lay.addWidget(self.lbl_meta)
        r_lay.addWidget(self.tabs, 1)

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([280, 700])
        self.setCentralWidget(splitter)

        self.btn_new.clicked.connect(self._new_project)
        self.btn_open.clicked.connect(self._open_project_dialog)
        self.btn_root.clicked.connect(self._choose_root_dir)
        self.btn_refresh.clicked.connect(self.reload_projects)
        self.btn_add_section.clicked.connect(self._add_section)
        self.btn_sync_bib.clicked.connect(self._sync_bib)
        self.btn_change_source.clicked.connect(self._change_source_filter)
        self.btn_open_editor.clicked.connect(self._open_selected_file)
        self.btn_open_folder.clicked.connect(self._open_project_folder)

        self.rep_only_proj_check.toggled.connect(self._refresh_report_books)
        self.rep_book_combo.currentIndexChanged.connect(self._update_report_book_info)
        self.btn_rep_refresh.clicked.connect(self._refresh_report_books)
        self.btn_rep_create_proj.clicked.connect(lambda: self._generate_report(save_as=False))
        self.btn_rep_save_as.clicked.connect(lambda: self._generate_report(save_as=True))
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self._set_actions_enabled(False)
        self.reload_projects()
        self._refresh_report_books()

    # --- persistencia de rutas ---
    def _root_dir(self) -> str:
        saved = str(self._settings.value(_SETTINGS_ROOT_KEY, "") or "").strip()
        return saved or _default_projects_root()

    def _recent_dirs(self) -> list[str]:
        val = self._settings.value(_SETTINGS_RECENT_KEY, [])
        if isinstance(val, str):
            return [val] if val else []
        return [str(x) for x in (val or []) if x]

    def _remember_dir(self, path: Path) -> None:
        resolved = str(path.resolve())
        recents = [d for d in self._recent_dirs() if d != resolved]
        recents.insert(0, resolved)
        self._settings.setValue(_SETTINGS_RECENT_KEY, recents[:_MAX_RECENT])

    def _set_actions_enabled(self, enabled: bool) -> None:
        for btn in (
            self.btn_add_section,
            self.btn_sync_bib,
            self.btn_change_source,
            self.btn_open_editor,
            self.btn_open_folder,
            self.btn_rep_create_proj,
        ):
            btn.setEnabled(enabled)
        self.rep_only_proj_check.setEnabled(enabled)

    # --- listado y selección ---
    def reload_projects(self, select_dir: Path | None = None) -> None:
        target = str(select_dir.resolve()) if select_dir else (
            str(self._current_dir.resolve()) if self._current_dir else ""
        )
        seen: set[Path] = set()
        project_dirs: list[Path] = []

        root = Path(self._root_dir())
        for p in proyectos.discover_projects(root):
            if p not in seen:
                seen.add(p)
                project_dirs.append(p)

        for raw in self._recent_dirs():
            p = Path(raw).expanduser().resolve()
            if p not in seen and (p / proyectos.PROJECT_FILE).is_file():
                seen.add(p)
                project_dirs.append(p)

        self.proj_list.blockSignals(True)
        self.proj_list.clear()
        selected_item: QListWidgetItem | None = None
        for p in project_dirs:
            try:
                meta = proyectos.load_project(p)
                label = f"{meta['title']}\n[{meta['template']}] {p.name}"
            except Exception:
                label = p.name
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, str(p))
            item.setToolTip(str(p))
            self.proj_list.addItem(item)
            if target and str(p) == target:
                selected_item = item
        self.proj_list.blockSignals(False)

        if selected_item is not None:
            self.proj_list.setCurrentItem(selected_item)
            self._load_project_dir(Path(selected_item.data(Qt.UserRole)))
        elif self.proj_list.count() > 0:
            self.proj_list.setCurrentRow(0)
            self._load_project_dir(Path(self.proj_list.item(0).data(Qt.UserRole)))
        else:
            self._current_dir = None
            self._current_project = None
            self.lbl_title.setText("Sin proyectos aún")
            self.lbl_meta.setText(
                f"Crea una tesis o artículo con «Nuevo proyecto…» o abre una carpeta con "
                f"{proyectos.PROJECT_FILE}.\nCarpeta raíz actual: {self._root_dir()}"
            )
            self.file_tree.clear()
            self._set_actions_enabled(False)
            self._refresh_report_books()
            self.sources_panel.set_project_context(None, anns_by_path=self._anns_by_path)
            self.projectChanged.emit("")

    def _on_project_selected(self, current: QListWidgetItem | None, _prev=None) -> None:
        if current is None:
            return
        self._load_project_dir(Path(current.data(Qt.UserRole)))

    def _on_tab_changed(self, index: int) -> None:
        if index == 1:
            self._refresh_report_books()
        elif index == 2:
            self.sources_panel.set_project_context(self._current_project)

    def _load_project_dir(self, proj_dir: Path) -> None:
        try:
            proj = proyectos.load_project(proj_dir)
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo cargar el proyecto:\n{ex}")
            return

        self._current_dir = proj_dir.resolve()
        self._current_project = proj
        self._set_actions_enabled(True)

        author = str(proj.get("author") or "").strip()
        cur_student = self.rep_student_edit.text().strip()
        if not cur_student or cur_student == self._last_prefilled_author:
            self.rep_student_edit.setText(author)
            self._last_prefilled_author = author

        tpl_label = proyectos.TEMPLATES.get(proj["template"], proj["template"])
        style_label = proyectos.CITATION_STYLES.get(proj["citation_style"], proj["citation_style"])
        src_label = describe_source_filter(self.store, proj.get("source_filter"))
        n_keys = len(proj.get("bibkeys", {}))
        self.lbl_title.setText(proj["title"])
        self.lbl_meta.setText(
            f"{tpl_label} · {proj['engine']} · {style_label} ({proj['bib_backend']}) · "
            f"Fuentes: {src_label} ({n_keys} claves guardadas)\n{self._current_dir}"
        )
        self._rebuild_file_tree()
        self._refresh_report_books()
        self.sources_panel.set_project_context(self._current_project, anns_by_path=self._anns_by_path)
        self.projectChanged.emit(str(self._current_dir))

    def refresh_files(self, proj_dir: str | Path | None = None) -> None:
        """Refresca el árbol de archivos si proj_dir coincide con el proyecto activo."""
        if self._current_dir is None:
            return
        if proj_dir is not None:
            try:
                if Path(proj_dir).expanduser().resolve() != self._current_dir.resolve():
                    return
            except OSError:
                return
        self._rebuild_file_tree()

    def _rebuild_file_tree(self) -> None:
        self.file_tree.clear()
        if self._current_dir is None:
            return

        for top_name in ("main.tex", "referencias.bib"):
            p = self._current_dir / top_name
            if p.is_file():
                it = QTreeWidgetItem([top_name, top_name])
                it.setData(0, Qt.UserRole, str(p))
                self.file_tree.addTopLevelItem(it)

        grouped = proyectos.list_project_files(self._current_dir)
        folder_labels = {
            "secciones": "Secciones",
            "figuras": "Figuras",
            "tablas": "Tablas",
            "presentacion": "Presentación",
        }
        for key, label in folder_labels.items():
            parent = QTreeWidgetItem([label, f"{key}/"])
            for fpath in grouped.get(key, []):
                rel = str(fpath.relative_to(self._current_dir))
                child = QTreeWidgetItem([fpath.name, rel])
                child.setData(0, Qt.UserRole, str(fpath))
                parent.addChild(child)
            self.file_tree.addTopLevelItem(parent)
            parent.setExpanded(key == "secciones")

        rep_dir = self._current_dir / _REPORTS_SUBDIR
        if rep_dir.is_dir():
            rep_files = sorted(p for p in rep_dir.iterdir() if p.is_file())
            if rep_files:
                rep_node = QTreeWidgetItem(["Reportes rápidos", f"{_REPORTS_SUBDIR}/"])
                for fpath in rep_files:
                    rel = str(fpath.relative_to(self._current_dir))
                    child = QTreeWidgetItem([fpath.name, rel])
                    child.setData(0, Qt.UserRole, str(fpath))
                    rep_node.addChild(child)
                self.file_tree.addTopLevelItem(rep_node)
                rep_node.setExpanded(True)

    # --- acciones de proyecto ---
    def _new_project(self) -> None:
        dlg = NewProjectDialog(self.store, self._root_dir(), self)
        if dlg.exec() != QDialog.Accepted:
            return
        vals = dlg.values()
        target = Path(vals["target_dir"]).expanduser().resolve()
        try:
            proyectos.create_project(
                target,
                vals["title"],
                template=vals["template"],
                author=vals["author"],
                institution=vals["institution"],
                engine=vals["engine"],
                citation_style=vals["citation_style"],
                bib_backend=vals["bib_backend"],
                source_filter=vals["source_filter"],
            )
            sync_msg = ""
            if vals["sync_now"]:
                rows = filter_store_rows(self.store, vals["source_filter"])
                res = proyectos.sync_bibliography(target, rows)
                sync_msg = f" · {res['written']} referencias sincronizadas"
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo crear el proyecto:\n{ex}")
            return

        self._remember_dir(target)
        self.reload_projects(select_dir=target)
        self.statusBar().showMessage(f"Proyecto creado: {vals['title']}{sync_msg}", 5000)

    def _open_project_dialog(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            f"Abrir carpeta de proyecto ({proyectos.PROJECT_FILE})",
            self._root_dir(),
        )
        if not chosen:
            return
        proj_dir = Path(chosen).resolve()
        if not (proj_dir / proyectos.PROJECT_FILE).is_file():
            QMessageBox.warning(
                self,
                APP,
                f"La carpeta seleccionada no contiene {proyectos.PROJECT_FILE}.",
            )
            return
        self._remember_dir(proj_dir)
        self.reload_projects(select_dir=proj_dir)

    def _choose_root_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Seleccionar carpeta raíz de proyectos",
            self._root_dir(),
        )
        if not chosen:
            return
        self._settings.setValue(_SETTINGS_ROOT_KEY, str(Path(chosen).resolve()))
        self.reload_projects()

    def _add_section(self) -> None:
        if self._current_dir is None:
            return
        title, ok = QInputDialog.getText(self, "Nueva sección", "Título de la sección o capítulo:")
        if not ok or not title.strip():
            return
        try:
            entry = proyectos.add_section(self._current_dir, title)
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo agregar la sección:\n{ex}")
            return
        self._load_project_dir(self._current_dir)
        self.statusBar().showMessage(f"Sección creada: {entry['file']}", 4000)

    def _sync_bib(self) -> None:
        if self._current_dir is None or self._current_project is None:
            return
        rows = filter_store_rows(self.store, self._current_project.get("source_filter"))
        try:
            res = proyectos.sync_bibliography(self._current_dir, rows)
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo sincronizar referencias.bib:\n{ex}")
            return
        self._load_project_dir(self._current_dir)
        self.statusBar().showMessage(
            f"referencias.bib actualizado: {res['written']} entradas "
            f"({res['preserved']} conservadas, {res['new']} nuevas)",
            5500,
        )

    def _change_source_filter(self) -> None:
        if self._current_dir is None or self._current_project is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Cambiar fuente de biblioteca")
        dlg.setMinimumWidth(420)
        combo = QComboBox()
        _populate_source_combo(combo, self.store, self._current_project.get("source_filter"))
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Selecciona qué documentos de Lumen alimentan referencias.bib:"))
        lay.addWidget(combo)
        lay.addWidget(btns)
        if dlg.exec() != QDialog.Accepted:
            return
        self._current_project["source_filter"] = dict(
            combo.currentData() or {"kind": "all", "value": None}
        )
        proyectos.save_project(self._current_dir, self._current_project)
        self._load_project_dir(self._current_dir)
        self.statusBar().showMessage("Fuente de biblioteca actualizada.", 3500)

    # --- acciones de reportes rápidos ---
    def _refresh_report_books(self) -> None:
        prev_path = str(self.rep_book_combo.currentData() or "")

        self._anns_by_path = group_annotations_by_path(self.store)
        if self._current_project is not None and self.rep_only_proj_check.isChecked():
            rows = filter_store_rows(self.store, self._current_project.get("source_filter"))
        else:
            rows = list(self.store.all())

        self._report_books = {}
        self.rep_book_combo.blockSignals(True)
        self.rep_book_combo.clear()
        restore_idx = -1
        for row in rows:
            row_dict = _row_to_dict(row)
            path = str(row_dict.get("path") or "")
            if not path:
                continue
            self._report_books[path] = row_dict
            title = str(row_dict.get("title") or "").strip() or Path(path).name
            n_anns = len(self._anns_by_path.get(path, []))
            idx = self.rep_book_combo.count()
            self.rep_book_combo.addItem(f"{title} ({n_anns} anot.)", path)
            if prev_path and path == prev_path:
                restore_idx = idx
        self.rep_book_combo.blockSignals(False)

        if restore_idx >= 0:
            self.rep_book_combo.setCurrentIndex(restore_idx)
        elif self.rep_book_combo.count() > 0:
            self.rep_book_combo.setCurrentIndex(0)
        self._update_report_book_info()

    def _update_report_book_info(self) -> None:
        path = str(self.rep_book_combo.currentData() or "")
        data = self._report_books.get(path)
        if data is None:
            self.rep_book_info.setText("No hay documentos disponibles para el filtro actual.")
            self.btn_rep_save_as.setEnabled(False)
            self.btn_rep_create_proj.setEnabled(False)
            return

        author = str(data.get("author") or "").strip() or "Autor s/d"
        year = str(data.get("year") or "").strip() or "s/f"
        n_anns = len(self._anns_by_path.get(path, []))
        self.rep_book_info.setText(f"{author} ({year}) · {n_anns} anotaciones vinculadas")
        self.btn_rep_save_as.setEnabled(True)
        self.btn_rep_create_proj.setEnabled(self._current_dir is not None)

    def _generate_report(self, *, save_as: bool) -> None:
        path = str(self.rep_book_combo.currentData() or "")
        data = self._report_books.get(path)
        if data is None:
            QMessageBox.information(self, APP, "Selecciona primero un documento.")
            return

        title = str(data.get("title") or "").strip() or Path(path).name
        tpl = str(self.rep_template_combo.currentData() or "reporte")
        student = self.rep_student_edit.text().strip()
        slug = proyectos.slugify(title, "reporte")
        default_name = f"{tpl}_{slug}.tex"

        if save_as:
            base_dir = self._current_dir / _REPORTS_SUBDIR if self._current_dir else Path(self._root_dir())
            out_str, _ = QFileDialog.getSaveFileName(
                self,
                "Guardar reporte LaTeX",
                str(base_dir / default_name),
                "Documentos LaTeX (*.tex)",
            )
            if not out_str:
                return
            out_path = Path(out_str)
            if out_path.suffix.lower() != ".tex":
                out_path = out_path.with_suffix(".tex")
        else:
            if self._current_dir is None:
                QMessageBox.information(self, APP, "Selecciona o crea un proyecto primero.")
                return
            rep_dir = self._current_dir / _REPORTS_SUBDIR
            rep_dir.mkdir(parents=True, exist_ok=True)
            out_path = rep_dir / default_name
            if out_path.exists():
                ans = QMessageBox.question(
                    self,
                    APP,
                    f"Ya existe {out_path.name} en {_REPORTS_SUBDIR}/.\n¿Deseas sobrescribirlo?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if ans != QMessageBox.Yes:
                    return

        preferred_key = ""
        if self._current_project is not None:
            preferred_key = str((self._current_project.get("bibkeys") or {}).get(path, ""))

        anns = self._anns_by_path.get(path, [])
        try:
            tex = build_book_report_tex(
                data,
                anns,
                template=tpl,
                student_name=student,
                preferred_bibkey=preferred_key,
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(tex, encoding="utf-8")
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo generar el reporte:\n{ex}")
            return

        if self._current_dir is not None and out_path.parent == self._current_dir / _REPORTS_SUBDIR:
            self._rebuild_file_tree()
        self.statusBar().showMessage(f"Reporte generado: {out_path.name}", 5000)
        self.openFileRequested.emit(str(out_path))

    # --- apertura de archivos ---
    def _open_path(self, path_str: str) -> None:
        p = Path(path_str)
        if p.suffix.lower() in _EDITOR_EXTS:
            self.openFileRequested.emit(str(p))
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def _on_file_activated(self, item: QTreeWidgetItem, _col: int) -> None:
        path_str = item.data(0, Qt.UserRole)
        if path_str:
            self._open_path(str(path_str))

    def _open_selected_file(self) -> None:
        if self._current_dir is None:
            return
        item = self.file_tree.currentItem()
        if item and item.data(0, Qt.UserRole):
            self._open_path(str(item.data(0, Qt.UserRole)))
            return
        main_tex = self._current_dir / "main.tex"
        if main_tex.is_file():
            self._open_path(str(main_tex))

    def _open_project_folder(self) -> None:
        if self._current_dir is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._current_dir)))

    def _ensure_tour_ui(self) -> None:
        if getattr(self, "_tour_ui_ready", False):
            return
        self._tour_ui_ready = True
        from PySide6.QtCore import Qt as _Qt  # noqa: PLC0415
        from PySide6.QtGui import QAction as _QAction, QKeySequence as _QKeySequence  # noqa: PLC0415
        self._act_guide = _QAction("Guía de botones…", self)
        self._act_guide.setShortcut(_QKeySequence("F1"))
        self._act_guide.setShortcutContext(_Qt.ShortcutContext.WindowShortcut)
        self._act_guide.triggered.connect(self.open_button_guide)
        self.addAction(self._act_guide)
        act_ts_tour = _QAction("Tutorial de Proyectos", self)
        act_ts_tour.triggered.connect(self.start_studio_tour)
        help_menu = self.menuBar().addMenu("Ayuda")
        help_menu.addAction(act_ts_tour)
        help_menu.addAction(self._act_guide)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._ensure_tour_ui()
        if not getattr(self, "_tour_checked", False):
            self._tour_checked = True
            from PySide6.QtCore import QTimer as _QTimer  # noqa: PLC0415
            _QTimer.singleShot(200, self._maybe_show_tour)

    def _maybe_show_tour(self) -> None:
        if not self.isVisible():
            return
        from ui.tour import maybe_start_first_time_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_THESIS_STUDIO, ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        maybe_start_first_time_tour(self, SCOPE_THESIS_STUDIO, tour_state_path())

    def start_studio_tour(self) -> None:
        from ui.tour import start_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_THESIS_STUDIO, ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        start_tour(self, SCOPE_THESIS_STUDIO, state_path=tour_state_path())

    def open_button_guide(self) -> None:
        from ui.tour import show_button_guide  # noqa: PLC0415
        from ui.tour_catalog import ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        show_button_guide(
            self,
            state_path=tour_state_path(),
            on_start_scope=lambda _sc: self.start_studio_tour(),
        )

