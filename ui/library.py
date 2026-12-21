"""Vista de biblioteca (cuadrícula/lista, categorías, etiquetas y búsqueda)."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QSize, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFileDialog,
    QFrame, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QMessageBox, QSplitter, QToolButton,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from config import (
    APP, BOOK_EXTS, EXTS, PDF_EXTS,
    TEXT_EXTS,
)
from covers import make_cover
from icon_loader import load_brand_icon
from lumen_core import format_bibtex, is_overdue
from store import Store, compute_file_hash
from theme import THEME_NAMES, THEMES, load_icon

class Library(QWidget):
    openRequested = Signal(str)      # abrir el lector directamente
    detailRequested = Signal(str)    # entrar al submenú de detalle/edición
    addFilesRequested = Signal()
    addFolderRequested = Signal()
    globalSearchRequested = Signal()
    reindexRequested = Signal()
    exportBibRequested = Signal()
    importBibRequested = Signal()
    openTexRequested = Signal()
    compileTexRequested = Signal()
    settingsRequested = Signal()
    studyReviewRequested = Signal()
    themeRequested = Signal()

    FILTER_ALL = ("all", None)
    FILTER_PENDING = ("pending", None)

    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self._scaled_covers: dict[tuple, QPixmap] = {}
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.refresh)
        self.current_filter = self.FILTER_ALL
        self._type_filter = "all"
        self._theme = "night"
        self._ready = False

        # --- barra lateral: cabecera + árbol de filtros + pie de utilidades ---
        sidebar = QFrame()
        sidebar.setObjectName("librarySidebar")
        sidebar.setMinimumWidth(224)
        sidebar.setMaximumWidth(300)

        sb_head = QHBoxLayout()
        sb_head.setContentsMargins(14, 14, 12, 8)
        sb_head.setSpacing(8)
        self.brand_logo = QLabel()
        self.brand_logo.setFixedSize(20, 20)
        # Cambia "launcher" por "task" si prefieres ese emblema en la barra lateral
        logo_pm = load_brand_icon("launcher", sizes=(20,)).pixmap(QSize(20, 20))
        self.brand_logo.setPixmap(logo_pm)
        self.brand_logo.setVisible(not logo_pm.isNull())
        sb_title = QLabel("BIBLIOTECA")
        sb_title.setObjectName("sidebarHeader")
        sb_head.addWidget(self.brand_logo)
        sb_head.addWidget(sb_title, 1)

        self.filters = QTreeWidget()
        self.filters.setObjectName("libraryFilters")
        self.filters.setHeaderHidden(True)
        self.filters.setIndentation(14)
        self.filters.itemClicked.connect(self._select_filter)
        self.filters.setContextMenuPolicy(Qt.CustomContextMenu)
        self.filters.customContextMenuRequested.connect(self._filters_menu)

        footer = QFrame()
        footer.setObjectName("sidebarFooter")
        foot_lay = QHBoxLayout(footer)
        foot_lay.setContentsMargins(8, 7, 8, 7)
        foot_lay.setSpacing(4)

        self.bib_btn = QToolButton()
        self.bib_btn.setText(".bib")
        self.bib_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.bib_btn.setIconSize(QSize(15, 15))
        self.bib_btn.setPopupMode(QToolButton.InstantPopup)
        self.bib_btn.setToolTip("Exportar o importar bibliografía BibTeX (.bib)")
        bib_menu = QMenu(self.bib_btn)
        self.act_export_bib = bib_menu.addAction("Exportar vista actual a .bib…", self.exportBibRequested.emit)
        self.act_import_bib = bib_menu.addAction("Importar archivo .bib…", self.importBibRequested.emit)
        self.bib_btn.setMenu(bib_menu)

        self.editor_btn = QToolButton()
        self.editor_btn.setObjectName("sidebarTextBtn")
        self.editor_btn.setText("Editor")
        self.editor_btn.setToolTip("Abrir el editor de texto integrado de Lumen (Ctrl+Shift+E)")
        self.editor_btn.clicked.connect(self.openTexRequested)

        self.tex_btn = QToolButton()
        self.tex_btn.setObjectName("sidebarTextBtn")
        self.tex_btn.setText(".tex")
        self.tex_btn.setToolTip("Compilar un archivo .tex a PDF")
        self.tex_btn.clicked.connect(self.compileTexRequested)

        self.settings_btn = QToolButton()
        self.settings_btn.setObjectName("sidebarIconBtn")
        self.settings_btn.setIconSize(QSize(16, 16))
        self.settings_btn.setFixedSize(30, 30)
        self.settings_btn.setToolTip("Ajustes generales")
        self.settings_btn.clicked.connect(self.settingsRequested)

        foot_lay.addWidget(self.bib_btn)
        foot_lay.addWidget(self.editor_btn)
        foot_lay.addWidget(self.tex_btn)
        foot_lay.addStretch(1)
        foot_lay.addWidget(self.settings_btn)

        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(0)
        sb_lay.addLayout(sb_head)
        sb_lay.addWidget(self.filters, 1)
        sb_lay.addWidget(footer)

        # --- barra superior compacta ---
        self.search = QLineEdit(placeholderText="Buscar en la biblioteca…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(180)

        self.sort = QComboBox()
        self.sort.addItems(["Recientes", "Título", "Autor", "Añadidos"])

        b_search = QToolButton()
        b_search.setObjectName("iconToolBtn")
        b_search.setIconSize(QSize(18, 18))
        b_search.setFixedSize(34, 34)
        b_search.setToolTip("Buscar texto dentro de toda la biblioteca…")

        b_study = QToolButton()
        b_study.setObjectName("iconToolBtn")
        b_study.setIconSize(QSize(18, 18))
        b_study.setFixedSize(34, 34)
        b_study.setToolTip("Repasar notas y subrayados")

        self.theme_btn = QToolButton()
        self.theme_btn.setObjectName("iconToolBtn")
        self.theme_btn.setIconSize(QSize(18, 18))
        self.theme_btn.setFixedSize(34, 34)
        self.theme_btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.theme_btn.setToolTip("Cambiar tema: Noche / Día (T)")

        self.add_btn = QToolButton()
        self.add_btn.setObjectName("primaryToolBtn")
        self.add_btn.setText("Agregar")
        self.add_btn.setIconSize(QSize(16, 16))
        self.add_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        self.add_btn.setToolTip("Agregar libros o reindexar la biblioteca")
        add_menu = QMenu(self.add_btn)
        self.act_add_files = add_menu.addAction("Agregar archivos…", self.addFilesRequested.emit)
        self.act_add_folder = add_menu.addAction("Agregar carpeta…", self.addFolderRequested.emit)
        add_menu.addSeparator()
        self.act_reindex = add_menu.addAction("Reindexar texto de búsqueda", self.reindexRequested.emit)
        self.add_btn.setMenu(add_menu)

        self._icon_btns = [
            (b_search, "search_library.svg"),
            (b_study, "study_review.svg"),
            (self.bib_btn, "export_bib.svg"),
        ]
        self._icon_acts = [
            (self.act_add_files, "add_files.svg"),
            (self.act_add_folder, "add_folder.svg"),
            (self.act_reindex, "reindex.svg"),
            (self.act_export_bib, "export_bib.svg"),
            (self.act_import_bib, "import_file.svg"),
        ]

        top_bar = QFrame()
        top_bar.setObjectName("libraryTopBar")
        top = QHBoxLayout(top_bar)
        top.setContentsMargins(0, 0, 0, 4)
        top.setSpacing(6)
        top.addWidget(self.search, 1)
        top.addWidget(self.sort)
        top.addWidget(b_search)
        top.addWidget(b_study)
        top.addWidget(self.theme_btn)
        top.addWidget(self.add_btn)

        self.filter_lbl = QLabel("Todos los libros")
        self.filter_lbl.setObjectName("libraryTitle")

        # --- chips de filtro por tipo ---
        self._type_buttons: dict[str, QToolButton] = {}
        self._type_labels = (
            ("all", "Todos"),
            ("pdf", "PDF"),
            ("books", "Libros"),
            ("tex", ".tex"),
            ("other", "Otros"),
        )
        self._type_bar = QWidget()
        self._type_bar.setObjectName("typeFilterBar")
        chip_lay = QHBoxLayout(self._type_bar)
        chip_lay.setContentsMargins(0, 2, 0, 4)
        chip_lay.setSpacing(6)
        self._type_group = QButtonGroup(self._type_bar)
        self._type_group.setExclusive(True)
        for key, label in self._type_labels:
            btn = QToolButton()
            btn.setObjectName("typeChip")
            btn.setText(label)
            btn.setCheckable(True)
            btn.setChecked(key == self._type_filter)
            btn.clicked.connect(lambda _c=False, k=key: self._set_type_filter(k))
            self._type_group.addButton(btn)
            chip_lay.addWidget(btn)
            self._type_buttons[key] = btn
        chip_lay.addStretch(1)

        self.list = QListWidget()
        self.list.setObjectName("libraryGrid")
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(150, 210))
        self.list.setGridSize(QSize(178, 300))
        self.list.setSpacing(6)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)

        self.empty = QLabel(
            "Tu biblioteca está vacía.\n\n"
            "Arrastra libros aquí o usa «Agregar»."
        )
        self.empty.setObjectName("mutedInfo")
        self.empty.setAlignment(Qt.AlignCenter)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(18, 14, 18, 10)
        rlay.setSpacing(10)
        rlay.addWidget(top_bar)
        rlay.addWidget(self.filter_lbl)
        rlay.addWidget(self._type_bar)
        rlay.addWidget(self.list, 1)
        rlay.addWidget(self.empty, 1)

        split = QSplitter()
        split.setObjectName("librarySplitter")
        split.addWidget(sidebar)
        split.addWidget(right)
        split.setCollapsible(0, False)
        split.setStretchFactor(1, 1)
        split.setSizes([238, 962])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

        b_search.clicked.connect(self.globalSearchRequested)
        b_study.clicked.connect(self.studyReviewRequested)
        self.theme_btn.clicked.connect(self.themeRequested)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.sort.currentIndexChanged.connect(self.refresh)
        self.list.itemActivated.connect(lambda it: self.detailRequested.emit(it.data(Qt.UserRole)))
        self.list.customContextMenuRequested.connect(self._menu)

        self.split = split
        self.set_theme(self._theme)
        self.refresh()
        self._ready = True

    def _relocate_book(self, old_path: str):
        pattern = " ".join(f"*{ext}" for ext in sorted(EXTS))
        start_dir = str(Path(old_path).parent) if Path(old_path).parent.exists() else str(Path.home())
        new_file, _ = QFileDialog.getOpenFileName(
            self, "Reubicar archivo del libro", start_dir, f"Documentos ({pattern})"
        )
        if not new_file:
            return
        resolved = str(Path(new_file).resolve())
        if resolved != old_path and self.store.get(resolved):
            QMessageBox.warning(self, APP, "Ese archivo ya está registrado como otro libro en la biblioteca.")
            return
        row = self.store.get(old_path)
        old_hash = (row["content_hash"] or "") if row else ""
        new_hash = compute_file_hash(resolved)
        if old_hash and new_hash and old_hash != new_hash:
            resp = QMessageBox.question(
                self, APP,
                "El contenido del archivo seleccionado (SHA-256) no coincide con el libro registrado.\n\n"
                "¿Reubicarlo de todos modos? Se conservarán progreso, marcadores y anotaciones.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if resp != QMessageBox.Yes:
                return
        try:
            self.store.relocate_book(old_path, resolved, new_hash)
        except ValueError as ex:
            QMessageBox.warning(self, APP, str(ex))
            return
        # Si aplicaste el paso 5 usa self._scaled_covers; en la base sin paso 5 usa self._covers:
        self._scaled_covers = {k: v for k, v in self._scaled_covers.items() if k[0] != old_path}
        self.rebuild_filters()
        self.refresh()
        win = self.window()
        if hasattr(win, "statusBar"):
            win.statusBar().showMessage(f"Libro reubicado: {Path(resolved).name}", 4500)



    def set_theme(self, theme: str):
        prev = self._theme
        self._theme = theme
        for btn, svg in self._icon_btns:
            btn.setIcon(load_icon(svg, theme))
        for act, svg in self._icon_acts:
            act.setIcon(load_icon(svg, theme))

        settings_icon = load_icon("settings.svg", theme)
        if not settings_icon.isNull():
            self.settings_btn.setIcon(settings_icon)
            self.settings_btn.setText("")
            self.settings_btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        else:
            self.settings_btn.setIcon(QIcon())
            self.settings_btn.setText("⚙")
            self.settings_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)

        # El botón Agregar siempre tiene fondo borgoña oscuro (#6E1423): usar icono claro
        self.add_btn.setIcon(load_icon("add_files.svg", "night"))
        theme_svg = {"day": "theme_day.svg", "sepia": "theme_sepia.svg", "night": "theme_night.svg"}.get(
            theme, "theme_night.svg"
        )
        self.theme_btn.setIcon(load_icon(theme_svg, theme))
        self.theme_btn.setToolTip(f"Tema: {THEME_NAMES.get(theme, theme)} — cambiar (T)")
        self.rebuild_filters()
        if self._ready and prev != theme:
            self._scaled_covers.clear()
            self.refresh()

    # --- filtros ---
    def rebuild_filters(self):
        self.filters.clear()
        it_all = QTreeWidgetItem(["Todos los libros"])
        it_all.setData(0, Qt.UserRole, self.FILTER_ALL)
        self.filters.addTopLevelItem(it_all)

        it_pending = QTreeWidgetItem(["Pendientes de tarea"])
        it_pending.setData(0, Qt.UserRole, self.FILTER_PENDING)
        it_pending.setIcon(0, load_icon("pending_task.svg", self._theme))
        self.filters.addTopLevelItem(it_pending)

        # --- Categorías / subcarpetas personalizadas ---
        root_col = QTreeWidgetItem(["Categorías"])
        root_col.setData(0, Qt.UserRole, ("col_root", None))
        root_col.setIcon(0, load_icon("category_folder.svg", self._theme))
        all_cols = self.store.collections()
        by_parent: dict[int | None, list] = {}
        selected_item = it_pending if self.current_filter == self.FILTER_PENDING else it_all
        for c in all_cols:
            by_parent.setdefault(c["parent_id"], []).append(c)

        def add_nodes(parent_item: QTreeWidgetItem, parent_id: int | None):
            nonlocal selected_item
            for c in by_parent.get(parent_id, []):
                n = len(self.store.books_in_collection_tree(c["id"]))
                node = QTreeWidgetItem([f"{c['name']} ({n})" if n else c["name"]])
                node.setData(0, Qt.UserRole, ("collection", c["id"]))
                parent_item.addChild(node)
                if self.current_filter == ("collection", c["id"]):
                    selected_item = node
                add_nodes(node, c["id"])

        add_nodes(root_col, None)
        self.filters.addTopLevelItem(root_col)
        root_col.setExpanded(True)

        def group(label, kind, values):
            nonlocal selected_item
            parent = QTreeWidgetItem([label])
            parent.setData(0, Qt.UserRole, None)
            for v in values:
                child = QTreeWidgetItem([v])
                child.setData(0, Qt.UserRole, (kind, v))
                parent.addChild(child)
                if self.current_filter == (kind, v):
                    selected_item = child
            self.filters.addTopLevelItem(parent)
            parent.setExpanded(True)

        group("Materias", "subject", self.store.distinct_values("subject"))
        group("Semestres", "semester", self.store.distinct_values("semester"))
        group("Etiquetas", "tag", self.store.distinct_tags())
        self.filters.setCurrentItem(selected_item)

    def _filters_menu(self, pos):
        it = self.filters.itemAt(pos)
        if not it:
            return
        data = it.data(0, Qt.UserRole)
        kind = data[0] if data else None
        val = data[1] if data else None

        m = QMenu(self)
        a_new_root = a_new_sub = a_ren = a_del = None

        cur_label = ""
        if kind == "col_root":
            a_new_root = m.addAction("Añadir elemento (categoría)…")
        elif kind == "collection":
            cur_label = re.sub(r"\s*\(\d+\)$", "", it.text(0))
            a_new_sub = m.addAction(f"Añadir subcarpeta en «{cur_label}»…")
            a_ren = m.addAction("Renombrar…")
            a_del = m.addAction("Eliminar carpeta")
        else:
            # Los grupos "Materias" / "Semestres" / "Etiquetas" no tienen menú
            # propio: esos valores solo se crean asignándolos a un libro desde
            # «Editar / detalles…», así que aquí no hay nada útil que ofrecer.
            return

        if m.isEmpty():
            return
        chosen = m.exec(self.filters.viewport().mapToGlobal(pos))
        if not chosen:
            return

        if chosen is a_new_root:
            name, ok = QInputDialog.getText(self, "Añadir elemento", "Nombre (ej. Novelas):")
            if ok and name.strip():
                self.store.add_collection(name, None)
                self.rebuild_filters()
                self.refresh()
        elif a_new_sub and chosen is a_new_sub:
            name, ok = QInputDialog.getText(self, "Añadir subcarpeta", "Nombre (ej. Clásicos, Ligeras):")
            if ok and name.strip():
                self.store.add_collection(name, val)
                self.rebuild_filters()
                self.refresh()
        elif a_ren and chosen is a_ren:
            name, ok = QInputDialog.getText(self, "Renombrar", "Nuevo nombre:", text=cur_label)
            if ok and name.strip():
                self.store.rename_collection(val, name)
                if self.current_filter == ("collection", val):
                    self.filter_lbl.setText(f"Categoría: {name.strip()}")
                self.rebuild_filters()
                self.refresh()
        elif a_del and chosen is a_del:
            if QMessageBox.question(
                self, "Eliminar carpeta",
                "¿Eliminar esta carpeta y sus subcarpetas? Los libros no se borrarán.",
            ) == QMessageBox.Yes:
                subtree = set(self.store.collection_subtree_ids(val))
                self.store.delete_collection(val)
                if self.current_filter[0] == "collection" and self.current_filter[1] in subtree:
                    self.current_filter = self.FILTER_ALL
                    self.filter_lbl.setText("Todos los libros")
                self.rebuild_filters()
                self.refresh()

    def _select_filter(self, it, _col=0):
        data = it.data(0, Qt.UserRole)
        if data is None or data[0] == "col_root":
            return
        self.current_filter = data
        names = {"all": "Todos los libros", "pending": "Pendientes de tarea",
                 "subject": "Materia", "semester": "Semestre", "tag": "Etiqueta",
                 "collection": "Categoría"}
        kind, value = data
        if kind in ("all", "pending"):
            self.filter_lbl.setText(it.text(0))
        elif kind == "collection":
            label = re.sub(r"\s*\(\d+\)$", "", it.text(0))
            self.filter_lbl.setText(f"Categoría: {label}")
        else:
            self.filter_lbl.setText(f"{names[kind]}: {value}")
        self.refresh()

    def _matches_filter(self, r) -> bool:
        kind, value = self.current_filter
        if kind == "all":
            return True
        if kind == "pending":
            return bool(r["task_desc"]) and not r["task_done"]
        if kind == "subject":
            return r["subject"] == value
        if kind == "semester":
            return r["semester"] == value
        if kind == "tag":
            return value in [t.strip() for t in (r["tags"] or "").split(",") if t.strip()]
        if kind == "collection" and value is not None:
            return r["path"] in self._collection_paths_cache
        return True

    @staticmethod
    def _row_type_bucket(row) -> str:
        ext = Path(row["path"]).suffix.lower()
        if ext in PDF_EXTS:
            return "pdf"
        if ext in BOOK_EXTS:
            return "books"
        if ext in TEXT_EXTS:
            return "tex"
        return "other"

    def _install_type_chips(self):
        if hasattr(self, "_type_bar"):
            return
        self._type_filter = getattr(self, "_type_filter", "all")
        self._type_buttons = {}
        self._type_labels = (
            ("all", "Todos"),
            ("pdf", "PDF"),
            ("books", "Libros"),
            ("tex", ".tex"),
            ("other", "Otros"),
        )
        bar = QWidget()
        bar.setObjectName("typeFilterBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(0, 2, 0, 4)
        lay.setSpacing(6)
        group = QButtonGroup(bar)
        group.setExclusive(True)
        for key, label in self._type_labels:
            btn = QToolButton()
            btn.setObjectName("typeChip")
            btn.setText(label)
            btn.setCheckable(True)
            btn.setChecked(key == self._type_filter)
            btn.clicked.connect(lambda _c=False, k=key: self._set_type_filter(k))
            group.addButton(btn)
            lay.addWidget(btn)
            self._type_buttons[key] = btn
        lay.addStretch(1)
        self._type_group = group
        self._type_bar = bar

        def contains_widget(item, target):
            if item is None:
                return False
            if item.widget() is target:
                return True
            sub = item.layout()
            if sub is not None:
                for j in range(sub.count()):
                    if contains_widget(sub.itemAt(j), target):
                        return True
            return False

        def insert_in_vbox(anchor, mode):
            w = anchor.parentWidget() if anchor is not None else None
            while w is not None:
                wl = w.layout()
                if isinstance(wl, QVBoxLayout):
                    for i in range(wl.count()):
                        if contains_widget(wl.itemAt(i), anchor):
                            wl.insertWidget(i + 1 if mode == "after" else i, bar)
                            return True
                w = w.parentWidget()
            return False

        if not insert_in_vbox(getattr(self, "filter_lbl", None), "after"):
            insert_in_vbox(getattr(self, "list", None), "before")

    def _set_type_filter(self, kind: str):
        if getattr(self, "_type_filter", "all") == kind:
            return
        self._type_filter = kind
        self.refresh()

    def _update_type_chip_counts(self, base_rows):
        btns = getattr(self, "_type_buttons", None)
        if not btns:
            return
        counts = {"all": len(base_rows), "pdf": 0, "books": 0, "tex": 0, "other": 0}
        for r in base_rows:
            counts[self._row_type_bucket(r)] += 1
        for key, label in self._type_labels:
            btn = btns.get(key)
            if btn is not None:
                btn.setText(f"{label} ({counts[key]})")

    def _base_visible_rows(self, all_rows=None):
        if all_rows is None:
            all_rows = self.store.all()
        kind, value = self.current_filter
        if kind == "collection" and value is not None:
            self._collection_paths_cache = self.store.books_in_collection_tree(value)
        else:
            self._collection_paths_cache = set()
        rows = [r for r in all_rows if self._matches_filter(r)]
        q = self.search.text().lower().strip()
        if q:
            rows = [r for r in rows if q in f"{r['title']} {r['author']} {r['subject']} "
                                            f"{r['semester']} {r['tags']}".lower()]
        return rows

    def visible_rows(self, all_rows=None):
        rows = self._base_visible_rows(all_rows)
        tf = getattr(self, "_type_filter", "all")
        if tf != "all":
            rows = [r for r in rows if self._row_type_bucket(r) == tf]
        return rows

    def refresh(self, *_):
        pal = THEMES.get(self._theme, THEMES["night"])
        border_color = QColor(pal["border"])
        surface_color = QColor(pal["surface"])
        muted_color = QColor(pal["text_muted"])

        all_rows = self.store.all()
        base_rows = self._base_visible_rows(all_rows)
        self._update_type_chip_counts(base_rows)
        tf = getattr(self, "_type_filter", "all")
        rows = base_rows if tf == "all" else [r for r in base_rows if self._row_type_bucket(r) == tf]
        keys = {
            0: lambda r: (-r["last_opened"], -r["added"]),
            1: lambda r: r["title"].lower(),
            2: lambda r: (r["author"] or "~").lower(),
            3: lambda r: -r["added"],
        }
        rows.sort(key=keys[self.sort.currentIndex()])
        self.list.clear()
        for r in rows:
            path = r["path"]
            custom = r["custom_cover"] or ""
            try:
                cover_mtime = Path(custom).stat().st_mtime_ns if custom else 0
            except OSError:
                cover_mtime = 0
            cache_key = (path, custom, cover_mtime, r["title"])
            if cache_key not in self._scaled_covers:
                raw = make_cover(path, r["title"], custom)
                scaled = raw.scaled(150, 210, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                bp = QPainter(scaled)
                bp.setPen(border_color)
                bp.drawRect(0, 0, scaled.width() - 1, scaled.height() - 1)
                bp.end()
                self._scaled_covers[cache_key] = scaled
            pm = self._scaled_covers[cache_key]
            task_tip = ""
            if r["task_desc"] and not r["task_done"]:
                pm = pm.copy()
                bp = QPainter(pm)
                bp.setRenderHint(QPainter.Antialiasing)
                overdue = is_overdue(r["due_date"])
                bp.setBrush(QColor("#D94444") if overdue else QColor("#E8A838"))
                bp.setPen(QPen(surface_color, 2))
                bp.drawEllipse(pm.width() - 20, 6, 14, 14)
                bp.end()
                task_tip = f"Tarea vencida: {r['task_desc']}" if overdue else f"Tarea pendiente: {r['task_desc']}"
            ext = Path(path).suffix.lower()
            if ext in TEXT_EXTS:
                has_pdf = Path(path).with_suffix(".pdf").exists()
                second = "Archivo LaTeX · PDF listo" if has_pdf else "Archivo LaTeX"
            else:
                pct = int(round(r["progress"] * 100))
                second = f"{pct} % leído" if pct else "Sin empezar"
            meta_bits = [b for b in (r["subject"], r["semester"]) if b]
            if meta_bits:
                second += "\n" + " · ".join(meta_bits)
            text = r["title"] + "\n" + second
            tip_parts = [r["title"]]
            if r["author"]:
                tip_parts.append(r["author"])
            if task_tip:
                tip_parts.append(task_tip)
            tip_parts.append(path)

            it = QListWidgetItem(QIcon(pm), text)
            it.setData(Qt.UserRole, path)
            it.setToolTip("\n".join(tip_parts))
            if not Path(path).exists():
                it.setText(r["title"] + "\n(archivo no encontrado)")
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                it.setForeground(muted_color)
                it.setToolTip(f"{r['title']}\n{path}\nNo encontrado — clic derecho: Reubicar archivo…")
            self.list.addItem(it)
        has = bool(all_rows)
        empty_here = not rows
        self.empty.setText(
            "Tu biblioteca está vacía.\n\nArrastra libros aquí o usa «Agregar»."
            if not has else "Ningún libro coincide con este filtro o búsqueda."
        )
        self.empty.setVisible(empty_here)
        self.list.setVisible(not empty_here)

    def _refresh_after_collection_toggle(self):
        self.rebuild_filters()
        self.refresh()

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        path = it.data(Qt.UserRole)
        m = QMenu(self)
        exists = Path(path).exists()
        ext = Path(path).suffix.lower()
        a_open = a_relocate = None
        if not exists:
            a_relocate = m.addAction("Reubicar archivo…")
            m.addSeparator()
        elif ext not in TEXT_EXTS:
            a_open = m.addAction("Leer")
        a_detail = m.addAction("Editar / detalles…")
        a_bib = m.addAction("Copiar cita BibTeX")

        cols = self.store.collections()
        if cols:
            sub = m.addMenu("Categorías")
            assigned = self.store.book_collection_ids(path)
            by_parent: dict[int | None, list] = {}
            for c in cols:
                by_parent.setdefault(c["parent_id"], []).append(c)

            def add_checks(menu: QMenu, parent_id: int | None, indent: str = ""):
                for c in by_parent.get(parent_id, []):
                    act_c = menu.addAction(f"{indent}{c['name']}")
                    act_c.setCheckable(True)
                    act_c.setChecked(c["id"] in assigned)
                    act_c.toggled.connect(
                        lambda on, cid=c["id"], p=path: (
                            self.store.set_book_collection(p, cid, on),
                            # Diferido: el QMenu todavía está en exec() aquí;
                            # tocar la biblioteca hasta que vuelva al event loop.
                            QTimer.singleShot(0, self._refresh_after_collection_toggle),
                        )
                    )
                    add_checks(menu, c["id"], indent + "  ")

            add_checks(sub, None)
        if exists:
            a_relocate = m.addAction("Reubicar archivo…")
            a_dir = m.addAction("Mostrar carpeta")
        else:
            a_dir = None

        a_rm = m.addAction("Quitar de la biblioteca")
        act = m.exec(self.list.mapToGlobal(pos))
        if act is None:
            return
        if act == a_relocate:
            self._relocate_book(path)
        elif a_open is not None and act == a_open:
            self.openRequested.emit(path)
        elif act == a_detail:
            self.detailRequested.emit(path)
        elif act == a_bib:
            r = self.store.get(path)
            bib = format_bibtex(
                r["title"], r["author"] or "", r["year"] or "",
                r["identifier"] or "", r["bibkey"] or "", venue=r["venue"] or "",
            )
            QApplication.clipboard().setText(bib)
            win = self.window()
            if hasattr(win, "statusBar"):
                win.statusBar().showMessage("Cita BibTeX copiada al portapapeles", 3500)
        elif act == a_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
        elif act == a_rm:
            r = self.store.get(path)
            title = (r["title"] if r else None) or Path(path).name
            resp = QMessageBox.question(
                self,
                "Quitar de la biblioteca",
                f"¿Quitar «{title}» de la biblioteca?\n\n"
                "El archivo en disco no se eliminará, pero se perderán su progreso, "
                "marcadores y anotaciones.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if resp != QMessageBox.Yes:
                return
            self.store.remove(path)
            self._scaled_covers = {k: v for k, v in self._scaled_covers.items() if k[0] != path}
            self.rebuild_filters()
            self.refresh()
