"""Vista de biblioteca (tarjetas editoriales / portadas, categorías y búsqueda)."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen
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
from lumen_core import format_bibtex, is_overdue, normalize_doi
from store import Store, compute_file_hash
from theme import THEME_NAMES, THEMES, load_icon
from ui.card_delegate import (
    BookCardDelegate,
    CARD_CELL_HEIGHT,
    CARD_MIN_CELL_W,
    ROLE_COVER,
    ROLE_IS_ADD_CARD,
    ROLE_META,
    ROLE_PATH,
)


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
    openIdeRequested = Signal()
    compileTexRequested = Signal()
    settingsRequested = Signal()
    studyReviewRequested = Signal()
    themeRequested = Signal()
    viewModeChanged = Signal(str)

    FILTER_ALL = ("all", None)
    FILTER_PENDING = ("pending", None)

    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self._settings = QSettings("lumen", "lumen")
        self._scaled_covers: dict[tuple, QPixmap] = {}
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.refresh)
        self.current_filter = self.FILTER_ALL
        self._type_filter = "all"
        saved_mode = self._settings.value("library/view_mode", "cards")
        self._view_mode = saved_mode if saved_mode in ("cards", "covers") else "cards"
        self._theme = "night"
        self._ready = False
        self._collection_paths_cache: set[str] = set()

        # --- barra lateral: cabecera + árbol de filtros + pie de utilidades ---
        self.sidebar = QFrame()
        self.sidebar.setObjectName("librarySidebar")
        self.sidebar.setMinimumWidth(224)
        self.sidebar.setMaximumWidth(300)

        sb_head = QHBoxLayout()
        sb_head.setContentsMargins(14, 14, 12, 8)
        sb_head.setSpacing(8)
        self.brand_logo = QLabel()
        self.brand_logo.setFixedSize(20, 20)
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
        foot_lay.setSpacing(3)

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

        self.ide_btn = QToolButton()
        self.ide_btn.setObjectName("sidebarTextBtn")
        self.ide_btn.setText("IDE")
        self.ide_btn.setToolTip("Abrir el IDE cuantitativo de Lumen (Ctrl+Shift+I)")
        self.ide_btn.clicked.connect(self.openIdeRequested)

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
        foot_lay.addWidget(self.ide_btn)
        foot_lay.addWidget(self.tex_btn)
        foot_lay.addStretch(1)
        foot_lay.addWidget(self.settings_btn)

        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(0)
        sb_lay.addLayout(sb_head)
        sb_lay.addWidget(self.filters, 1)
        sb_lay.addWidget(footer)

        # --- barra superior compacta (búsqueda + controles + toggle Tarjetas | Portadas) ---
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

        # Selector segmentado: Tarjetas (Opción 1) | Portadas (clásica)
        self.view_toggle = QFrame()
        self.view_toggle.setObjectName("viewModeToggle")
        vt_lay = QHBoxLayout(self.view_toggle)
        vt_lay.setContentsMargins(2, 2, 2, 2)
        vt_lay.setSpacing(2)
        self._view_group = QButtonGroup(self.view_toggle)
        self._view_group.setExclusive(True)

        self.btn_mode_cards = QToolButton()
        self.btn_mode_cards.setObjectName("viewModeBtn")
        self.btn_mode_cards.setText("Tarjetas")
        self.btn_mode_cards.setCheckable(True)
        self.btn_mode_cards.setChecked(self._view_mode == "cards")
        self.btn_mode_cards.clicked.connect(lambda: self.set_view_mode("cards"))

        self.btn_mode_covers = QToolButton()
        self.btn_mode_covers.setObjectName("viewModeBtn")
        self.btn_mode_covers.setText("Portadas")
        self.btn_mode_covers.setCheckable(True)
        self.btn_mode_covers.setChecked(self._view_mode == "covers")
        self.btn_mode_covers.clicked.connect(lambda: self.set_view_mode("covers"))

        self._view_group.addButton(self.btn_mode_cards)
        self._view_group.addButton(self.btn_mode_covers)
        vt_lay.addWidget(self.btn_mode_cards)
        vt_lay.addWidget(self.btn_mode_covers)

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
        top.addWidget(self.view_toggle)
        top.addWidget(self.add_btn)

        # --- encabezado editorial: título/subtítulo a la izquierda, chips a la derecha ---
        self.filter_lbl = QLabel("Tu biblioteca")
        self.filter_lbl.setObjectName("libraryTitle")
        self.subtitle_lbl = QLabel("Ordenada por materias, semestres, etiquetas y tareas pendientes")
        self.subtitle_lbl.setObjectName("librarySubtitle")

        head_text = QVBoxLayout()
        head_text.setContentsMargins(0, 0, 0, 0)
        head_text.setSpacing(2)
        head_text.addWidget(self.filter_lbl)
        head_text.addWidget(self.subtitle_lbl)

        self._type_buttons: dict[str, QToolButton] = {}
        self._type_labels = (
            ("all", "Todos"),
            ("pdf", "PDF"),
            ("tex", ".tex"),
            ("pending", "Pendientes"),
            ("books", "Libros"),
            ("other", "Otros"),
        )
        self._type_bar = QWidget()
        self._type_bar.setObjectName("typeFilterBar")
        chip_lay = QHBoxLayout(self._type_bar)
        chip_lay.setContentsMargins(0, 2, 0, 0)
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

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 4, 0, 2)
        header_row.setSpacing(12)
        header_row.addLayout(head_text, 1)
        header_row.addWidget(self._type_bar, 0, Qt.AlignVCenter)

        # --- cuadrícula ---
        self.list = QListWidget()
        self.list.setObjectName("libraryGrid")
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.viewport().setAttribute(Qt.WA_Hover, True)
        self.list.viewport().setMouseTracking(True)
        self.list.viewport().installEventFilter(self)

        self._default_delegate = self.list.itemDelegate()
        self._card_delegate = BookCardDelegate(theme=self._theme, parent=self.list)

        self.empty = QLabel(
            "Ningún libro coincide con este filtro o búsqueda."
        )
        self.empty.setObjectName("mutedInfo")
        self.empty.setAlignment(Qt.AlignCenter)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(20, 14, 20, 10)
        rlay.setSpacing(10)
        rlay.addWidget(top_bar)
        rlay.addLayout(header_row)
        rlay.addWidget(self.list, 1)
        rlay.addWidget(self.empty, 1)

        split = QSplitter()
        split.setObjectName("librarySplitter")
        split.addWidget(self.sidebar)
        split.addWidget(right)
        split.setCollapsible(0, False)
        split.setStretchFactor(1, 1)
        split.setSizes([236, 964])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

        b_search.clicked.connect(self.globalSearchRequested)
        b_study.clicked.connect(self.studyReviewRequested)
        self.theme_btn.clicked.connect(self.themeRequested)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.sort.currentIndexChanged.connect(self.refresh)
        self.list.itemActivated.connect(self._on_item_activated)
        self.list.itemClicked.connect(self._on_item_clicked)
        self.list.customContextMenuRequested.connect(self._menu)

        self.split = split
        self._apply_view_mode_setup()
        self.set_theme(self._theme)
        self.refresh()
        self._ready = True

    # --- sidebar colapsable ---
    def is_sidebar_visible(self) -> bool:
        return self.sidebar.isVisible()

    def set_sidebar_visible(self, visible: bool):
        self.sidebar.setVisible(bool(visible))
        QTimer.singleShot(0, self._sync_grid_metrics)

    def toggle_sidebar(self) -> bool:
        new_vis = not self.sidebar.isVisible()
        self.set_sidebar_visible(new_vis)
        return new_vis

    # --- modo Tarjetas (Opción 1) / Portadas (clásica) ---
    def set_view_mode(self, mode: str):
        if mode not in ("cards", "covers"):
            return
        if mode == self._view_mode and self._ready:
            return
        self._view_mode = mode
        self._settings.setValue("library/view_mode", mode)
        self.btn_mode_cards.setChecked(mode == "cards")
        self.btn_mode_covers.setChecked(mode == "covers")
        self._apply_view_mode_setup()
        self.refresh()
        self.viewModeChanged.emit(mode)

    def _apply_view_mode_setup(self):
        self.list.setProperty("viewMode", self._view_mode)
        self.list.style().unpolish(self.list)
        self.list.style().polish(self.list)
        if self._view_mode == "cards":
            self.list.setItemDelegate(self._card_delegate)
            self.list.setSpacing(0)
            self._sync_grid_metrics()
        else:
            self.list.setItemDelegate(self._default_delegate)
            self.list.setIconSize(QSize(150, 210))
            self.list.setGridSize(QSize(178, 300))
            self.list.setSpacing(6)

    def _sync_grid_metrics(self):
        if self._view_mode != "cards":
            return
        avail = max(CARD_MIN_CELL_W, self.list.viewport().width() - 8)
        cols = max(1, avail // CARD_MIN_CELL_W)
        cell_w = avail // cols
        self._card_delegate.set_cell_width(cell_w)
        self.list.setGridSize(QSize(max(CARD_MIN_CELL_W, min(420, cell_w)), CARD_CELL_HEIGHT))

    def eventFilter(self, obj, event):
        if obj is self.list.viewport() and event.type() == QEvent.Resize:
            if self._view_mode == "cards":
                self._sync_grid_metrics()
        return super().eventFilter(obj, event)

    def _show_add_menu(self, item: QListWidgetItem | None = None):
        m = QMenu(self)
        a_files = m.addAction("Agregar archivos…")
        a_folder = m.addAction("Agregar carpeta…")
        if item is not None:
            rect = self.list.visualItemRect(item)
            pos = self.list.viewport().mapToGlobal(rect.center())
        else:
            pos = self.mapToGlobal(self.rect().center())
        chosen = m.exec(pos)
        if chosen is a_files:
            self.addFilesRequested.emit()
        elif chosen is a_folder:
            self.addFolderRequested.emit()

    def _on_item_clicked(self, item: QListWidgetItem):
        if item and item.data(ROLE_IS_ADD_CARD):
            self._show_add_menu(item)

    def _on_item_activated(self, item: QListWidgetItem):
        if not item:
            return
        if item.data(ROLE_IS_ADD_CARD):
            self._show_add_menu(item)
            return
        path = item.data(ROLE_PATH)
        if path:
            self.detailRequested.emit(path)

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
        self._scaled_covers = {k: v for k, v in self._scaled_covers.items() if k[0] != old_path}
        self.rebuild_filters()
        self.refresh()
        win = self.window()
        if hasattr(win, "statusBar"):
            win.statusBar().showMessage(f"Libro reubicado: {Path(resolved).name}", 4500)

    def set_theme(self, theme: str):
        prev = self._theme
        self._theme = theme
        self._card_delegate.set_theme(theme)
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
        self.list.viewport().update()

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
                    self.filter_lbl.setText("Tu biblioteca")
                self.rebuild_filters()
                self.refresh()

    def _select_filter(self, it, _col=0):
        data = it.data(0, Qt.UserRole)
        if data is None or data[0] == "col_root":
            return
        self.current_filter = data
        names = {"all": "Tu biblioteca", "pending": "Pendientes de tarea",
                 "subject": "Materia", "semester": "Semestre", "tag": "Etiqueta",
                 "collection": "Categoría"}
        kind, value = data
        if kind == "all":
            self.filter_lbl.setText("Tu biblioteca")
        elif kind == "pending":
            self.filter_lbl.setText("Pendientes de tarea")
        elif kind == "collection":
            label = re.sub(r"\s*\(\d+\)$", "", it.text(0))
            self.filter_lbl.setText(f"Categoría: {label}")
        else:
            self.filter_lbl.setText(f"{names[kind]}: {value}")
        self.refresh()

    @staticmethod
    def _is_pending(r) -> bool:
        return bool(r["task_desc"]) and not r["task_done"]

    def _matches_filter(self, r) -> bool:
        kind, value = self.current_filter
        if kind == "all":
            return True
        if kind == "pending":
            return self._is_pending(r)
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

    def _row_matches_type(self, row, tf: str) -> bool:
        if tf == "all":
            return True
        if tf == "pending":
            return self._is_pending(row)
        return self._row_type_bucket(row) == tf

    def _set_type_filter(self, kind: str):
        if self._type_filter == kind:
            return
        self._type_filter = kind
        self.refresh()

    def _update_type_chip_counts(self, base_rows):
        counts = {"all": len(base_rows), "pdf": 0, "tex": 0, "pending": 0, "books": 0, "other": 0}
        for r in base_rows:
            counts[self._row_type_bucket(r)] += 1
            if self._is_pending(r):
                counts["pending"] += 1
        for key, label in self._type_labels:
            btn = self._type_buttons.get(key)
            if btn is not None:
                btn.setText(f"{label} ({counts[key]})")
                if key in ("books", "other"):
                    btn.setVisible(counts[key] > 0 or self._type_filter == key)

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
        if self._type_filter == "all":
            return rows
        return [r for r in rows if self._row_matches_type(r, self._type_filter)]

    def _build_card_meta(self, r, exists: bool) -> dict:
        path = r["path"]
        p = Path(path)
        ext = p.suffix.lower()
        is_tex = ext in TEXT_EXTS
        has_pdf = p.with_suffix(".pdf").exists() if is_tex else False
        pct = int(round(float(r["progress"] or 0.0) * 100))

        if ext in PDF_EXTS:
            badge = "PDF"
        elif is_tex:
            badge = "TEX"
        elif ext in BOOK_EXTS:
            badge = ext.lstrip(".").upper()[:4] or "LIB"
        else:
            badge = ext.lstrip(".").upper()[:4] or "DOC"

        pending = self._is_pending(r)
        overdue = pending and is_overdue(r["due_date"])
        ident = (r["identifier"] or "").strip()
        has_doi = bool(normalize_doi(ident)) if ident else False
        bibkey = (r["bibkey"] or "").strip()

        if not exists:
            status_text, status_kind = "No encontrado", "muted"
        elif overdue:
            status_text, status_kind = "Vencida", "overdue"
        elif pending:
            status_text, status_kind = "Tarea", "task"
        elif is_tex:
            status_text, status_kind = p.name, "muted"
        elif has_doi:
            status_text, status_kind = "DOI detectado", "muted"
        else:
            status_text, status_kind = "", ""

        if is_tex:
            subtitle = r["author"] or ("Archivo LaTeX · PDF listo" if has_pdf else "Portada editorial automática para .tex")
            left_meta = "PDF listo" if has_pdf else "Archivo LaTeX"
        else:
            subtitle = r["author"] or r["venue"] or ""
            if not exists:
                left_meta = "(no encontrado)"
            elif pct >= 100:
                left_meta = "Completado"
            elif pct > 0:
                left_meta = f"{pct} % leído"
            else:
                left_meta = "Sin empezar"

        meta_bits = [b for b in (r["subject"], r["semester"]) if b]
        if meta_bits:
            right_meta = " · ".join(meta_bits)
        elif bibkey:
            right_meta = ".bib listo"
        else:
            tags = [t.strip() for t in (r["tags"] or "").split(",") if t.strip()]
            right_meta = " · ".join(tags[:2])

        return {
            "badge": badge,
            "status_text": status_text,
            "status_kind": status_kind,
            "title": r["title"],
            "subtitle": subtitle,
            "progress": 0.0 if (is_tex and pct == 0) else float(r["progress"] or 0.0),
            "left_meta": left_meta,
            "right_meta": right_meta,
            "missing": not exists,
        }

    def refresh(self, *_):
        pal = THEMES.get(self._theme, THEMES["night"])
        border_color = QColor(pal["border"])
        surface_color = QColor(pal["surface"])
        muted_color = QColor(pal["text_muted"])

        all_rows = self.store.all()
        base_rows = self._base_visible_rows(all_rows)
        self._update_type_chip_counts(base_rows)
        rows = base_rows if self._type_filter == "all" else [
            r for r in base_rows if self._row_matches_type(r, self._type_filter)
        ]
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
            exists = Path(path).exists()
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
            pending = self._is_pending(r)
            if pending:
                overdue = is_overdue(r["due_date"])
                task_tip = f"Tarea vencida: {r['task_desc']}" if overdue else f"Tarea pendiente: {r['task_desc']}"

            tip_parts = [r["title"]]
            if r["author"]:
                tip_parts.append(r["author"])
            if task_tip:
                tip_parts.append(task_tip)
            tip_parts.append(path if exists else f"{path}\nNo encontrado — clic derecho: Reubicar archivo…")

            if self._view_mode == "cards":
                it = QListWidgetItem()
                it.setData(ROLE_PATH, path)
                it.setData(ROLE_COVER, pm)
                it.setData(ROLE_META, self._build_card_meta(r, exists))
                it.setToolTip("\n".join(tip_parts))
            else:
                cover_pm = pm
                if pending:
                    cover_pm = pm.copy()
                    bp = QPainter(cover_pm)
                    bp.setRenderHint(QPainter.Antialiasing)
                    overdue = is_overdue(r["due_date"])
                    bp.setBrush(QColor("#D94444") if overdue else QColor("#E8A838"))
                    bp.setPen(QPen(surface_color, 2))
                    bp.drawEllipse(cover_pm.width() - 20, 6, 14, 14)
                    bp.end()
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
                text = r["title"] + ("\n(archivo no encontrado)" if not exists else "\n" + second)
                it = QListWidgetItem(QIcon(cover_pm), text)
                it.setData(ROLE_PATH, path)
                it.setToolTip("\n".join(tip_parts))
                if not exists:
                    it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                    it.setForeground(muted_color)

            self.list.addItem(it)

        has = bool(all_rows)
        filter_empty = has and not rows
        if self._view_mode == "cards" and not filter_empty:
            add_item = QListWidgetItem()
            add_item.setData(ROLE_IS_ADD_CARD, True)
            add_item.setFlags(Qt.ItemIsEnabled)
            add_item.setToolTip("Agregar archivos o carpeta a la biblioteca")
            self.list.addItem(add_item)
            self.empty.setVisible(False)
            self.list.setVisible(True)
            self._sync_grid_metrics()
        else:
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
        if not it or it.data(ROLE_IS_ADD_CARD):
            return
        path = it.data(ROLE_PATH)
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
