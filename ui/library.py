"""Vista de biblioteca escalable (QListView + carga diferida de portadas)."""
from __future__ import annotations

import re
import time
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel, QEvent, QModelIndex, QObject, QRunnable,
    QSettings, QSize, QThreadPool, QTimer, QUrl, Qt, Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox,
    QFileDialog, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListView, QMenu,
    QMessageBox, QSplitter, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from config import (
    APP, BOOK_EXTS, EXTS, PDF_EXTS,
    TEXT_EXTS,
)
from covers import load_cover_qimage, make_cover, make_fallback_cover, make_text_cover
from icon_loader import load_brand_icon
from lumen_core import (
    due_label,
    due_status,
    format_bibtex,
    is_overdue,
    normalize_doi,
    pending_sort_key,
    summarize_pending,
)
from pdf_health import format_repair_command, health_message, repair_hint
from store import Store, compute_file_hash
from theme import THEME_NAMES, THEMES, load_icon
from ui.card_delegate import (
    BookCardDelegate,
    CARD_CELL_HEIGHT,
    CARD_MAX_CELL_W,
    CARD_MIN_CELL_W,
    ROLE_COVER,
    ROLE_IS_ADD_CARD,
    ROLE_META,
    ROLE_PATH,
)

_MAX_COVER_CACHE = 320
_COVER_BUDGET_S = 0.012  # ~12 ms por tick para mantener scroll fluido


class _CoverSignals(QObject):
    ready = Signal(object)


class _CoverTask(QRunnable):
    """Carga metadatos FS y renderiza/escala la portada fuera del hilo de la UI."""

    def __init__(
        self,
        signals: _CoverSignals,
        path: str,
        custom: str,
        title: str,
        cover_mtime: int,
        theme: str,
        need_fs: bool,
        need_cover: bool,
        cancel_flag: list[bool],
    ):
        super().__init__()
        self.signals = signals
        self.path = path
        self.custom = custom
        self.title = title
        self.cover_mtime = cover_mtime
        self.theme = theme
        self.need_fs = need_fs
        self.need_cover = need_cover
        self.cancel_flag = cancel_flag

    def run(self):
        if self.cancel_flag[0]:
            return
        exists = True
        has_pdf = False
        cover_mtime = self.cover_mtime
        if self.need_fs:
            p = Path(self.path)
            try:
                exists = p.exists()
                has_pdf = p.with_suffix(".pdf").exists() if (exists and p.suffix.lower() in TEXT_EXTS) else False
            except OSError:
                exists = False
                has_pdf = False
            try:
                cover_mtime = Path(self.custom).stat().st_mtime_ns if self.custom else 0
            except OSError:
                cover_mtime = 0
        if self.cancel_flag[0]:
            return
        kind = "skip"
        img: QImage | None = None
        if self.need_cover:
            try:
                kind, img = load_cover_qimage(self.path, self.title, self.custom, 200, 280)
            except Exception:
                kind, img = "fallback", None
        if self.cancel_flag[0]:
            return
        try:
            self.signals.ready.emit((
                self.path, self.custom, self.title, self.theme,
                self.need_fs, exists, has_pdf, cover_mtime, kind, img,
            ))
        except RuntimeError:
            pass


class _LibraryModel(QAbstractListModel):
    """Modelo ligero para 1,000+ documentos con metadatos y portadas bajo demanda."""

    def __init__(self, library: "Library", parent=None):
        super().__init__(parent)
        self._lib = library
        self._rows: list = []
        self._show_add_card = False
        self._row_by_path: dict[str, int] = {}
        self._meta_cache: dict[int, dict] = {}
        self._tip_cache: dict[int, str] = {}
        self._display_cache: dict[int, str] = {}

    def set_rows(self, rows: list, show_add_card: bool):
        self.beginResetModel()
        self._rows = list(rows)
        self._show_add_card = bool(show_add_card)
        self._row_by_path = {r["path"]: i for i, r in enumerate(self._rows)}
        self._meta_cache.clear()
        self._tip_cache.clear()
        self._display_cache.clear()
        self.endResetModel()

    def clear_view_caches(self):
        self._meta_cache.clear()
        self._tip_cache.clear()
        self._display_cache.clear()

    def row_at(self, row: int):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def row_for_path(self, path: str) -> int:
        return self._row_by_path.get(path, -1)

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._rows) + (1 if self._show_add_card else 0)

    def is_add_card(self, row: int) -> bool:
        return self._show_add_card and row == len(self._rows)

    def flags(self, index: QModelIndex):
        if not index.isValid():
            return Qt.NoItemFlags
        if self.is_add_card(index.row()):
            return Qt.ItemIsEnabled
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable

    def _get_meta(self, row_idx: int) -> dict:
        meta = self._meta_cache.get(row_idx)
        if meta is None:
            r = self._rows[row_idx]
            exists, _has_pdf, _mtime = self._lib._fs_info_fast(r["path"], r["custom_cover"] or "")
            meta = self._lib._build_card_meta(r, exists)
            self._meta_cache[row_idx] = meta
        return meta

    def _get_tip(self, row_idx: int) -> str:
        tip = self._tip_cache.get(row_idx)
        if tip is None:
            r = self._rows[row_idx]
            exists, _has_pdf, _mtime = self._lib._fs_info_fast(r["path"], r["custom_cover"] or "")
            tip = self._lib._build_tooltip(r, exists)
            self._tip_cache[row_idx] = tip
        return tip

    def _get_display(self, row_idx: int) -> str:
        text = self._display_cache.get(row_idx)
        if text is None:
            r = self._rows[row_idx]
            exists, has_pdf, _mtime = self._lib._fs_info_fast(r["path"], r["custom_cover"] or "")
            if not exists:
                text = r["title"] + "\n(archivo no encontrado)"
            else:
                ext = Path(r["path"]).suffix.lower()
                if ext in TEXT_EXTS:
                    second = "Archivo LaTeX · PDF listo" if has_pdf else "Archivo LaTeX"
                else:
                    pct = int(round(float(r["progress"] or 0.0) * 100))
                    second = f"{pct} % leído" if pct else "Sin empezar"
                meta_bits = [b for b in (r["subject"], r["semester"]) if b]
                if meta_bits:
                    second += "\n" + " · ".join(meta_bits)
                text = r["title"] + "\n" + second
            self._display_cache[row_idx] = text
        return text

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row_idx = index.row()

        if self.is_add_card(row_idx):
            if role == ROLE_IS_ADD_CARD:
                return True
            if role == Qt.ToolTipRole:
                return "Agregar archivos o carpeta a la biblioteca"
            return None

        if row_idx < 0 or row_idx >= len(self._rows):
            return None

        r = self._rows[row_idx]
        if role == ROLE_IS_ADD_CARD:
            return False
        if role == ROLE_PATH:
            return r["path"]
        if role == ROLE_META:
            return self._get_meta(row_idx)
        if role == ROLE_COVER:
            return self._lib._get_cover_pixmap(r, with_badge=False)
        if role == Qt.DecorationRole:
            return self._lib._get_cover_icon(r)
        if role == Qt.DisplayRole:
            return self._get_display(row_idx)
        if role == Qt.ToolTipRole:
            return self._get_tip(row_idx)
        if role == Qt.ForegroundRole:
            exists, _has_pdf, _mtime = self._lib._fs_info_fast(r["path"], r["custom_cover"] or "")
            if not exists:
                pal = THEMES.get(self._lib._theme, THEMES["night"])
                return QColor(pal["text_muted"])
        return None

    def notify_cover_ready(self, path: str):
        self.notify_row_updated(path, [ROLE_COVER, Qt.DecorationRole])

    def notify_row_updated(self, path: str, roles: list[int], invalidate_text: bool = False):
        row_idx = self._row_by_path.get(path, -1)
        if row_idx >= 0:
            if invalidate_text:
                self._meta_cache.pop(row_idx, None)
                self._tip_cache.pop(row_idx, None)
                self._display_cache.pop(row_idx, None)
            idx = self.index(row_idx, 0)
            self.dataChanged.emit(idx, idx, roles)


class Library(QWidget):
    openRequested = Signal(str)      # abrir el lector directamente
    detailRequested = Signal(str)    # entrar al submenú de detalle/edición
    addFilesRequested = Signal()
    addFolderRequested = Signal()
    syncFoldersRequested = Signal()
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
        self._scaled_covers: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._icon_covers: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._icon_objs: OrderedDict[tuple, QIcon] = OrderedDict()
        self._cover_kinds: dict[tuple, str] = {}
        self._placeholders: dict[str, QPixmap] = {}
        self._placeholder_icons: dict[str, QIcon] = {}
        self._fs_cache: dict[tuple[str, str], tuple[bool, bool, int]] = {}
        self._cover_queue: list[tuple[str, str, str, int, str, bool, bool]] = []
        self._cover_queued: set[tuple[str, str, str, str]] = set()
        self._cover_in_flight: set[tuple[str, str, str, str]] = set()
        self._cover_cancel = [False]
        self._cover_signals = _CoverSignals(self)
        self._cover_signals.ready.connect(self._on_cover_ready)
        self._cover_pool = QThreadPool(self)
        self._cover_pool.setMaxThreadCount(1)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown_cover_pool)
        self._cover_timer = QTimer(self)
        self._cover_timer.setSingleShot(True)
        self._cover_timer.setInterval(35)
        self._cover_timer.timeout.connect(self._drain_cover_queue)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(lambda: self.refresh(reload_fs=False))

        self.current_filter = self.FILTER_ALL
        self._type_filter = "all"
        saved_mode = self._settings.value("library/view_mode", "cards")
        self._view_mode = saved_mode if saved_mode in ("cards", "covers") else "cards"
        self._theme = "night"
        self._ready = False
        self._collection_paths_cache: set[str] = set()
        self._last_grid_size = QSize()
        self._pending_banner_dismissed = False
        self._pending_has_overdue = False
        self._prev_sort_idx: int | None = None
        self._auto_due_sort = False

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
        self.brand_logo.setScaledContents(True)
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
        self.editor_btn.setObjectName("sidebarIconBtn")
        self.editor_btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.editor_btn.setIconSize(QSize(16, 16))
        self.editor_btn.setFixedSize(30, 30)
        self.editor_btn.setToolTip("Abrir el editor de texto integrado de Lumen (Ctrl+Shift+E)")
        self.editor_btn.clicked.connect(self.openTexRequested)

        self.ide_btn = QToolButton()
        self.ide_btn.setObjectName("sidebarIconBtn")
        self.ide_btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.ide_btn.setIconSize(QSize(16, 16))
        self.ide_btn.setFixedSize(30, 30)
        self.ide_btn.setToolTip("Abrir el IDE cuantitativo de Lumen (Ctrl+Shift+I)")
        self.ide_btn.clicked.connect(self.openIdeRequested)

        self.tex_btn = QToolButton()
        self.tex_btn.setObjectName("sidebarIconBtn")
        self.tex_btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.tex_btn.setIconSize(QSize(16, 16))
        self.tex_btn.setFixedSize(30, 30)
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

        from PySide6.QtWidgets import QSizePolicy as _QdSizePolicy

        self.quick_deck = QFrame()
        self.quick_deck.setObjectName("quickDeck")
        qd_lay = QHBoxLayout(self.quick_deck)
        qd_lay.setContentsMargins(10, 2, 10, 8)
        qd_lay.setSpacing(6)

        def _make_quick_btn(obj_name: str, tooltip: str, checkable: bool = True) -> QToolButton:
            btn = QToolButton()
            btn.setObjectName(obj_name)
            btn.setCheckable(checkable)
            btn.setText("")
            btn.setToolButtonStyle(Qt.ToolButtonIconOnly)
            btn.setIconSize(QSize(16, 16))
            btn.setFixedHeight(32)
            btn.setMinimumWidth(0)
            btn.setSizePolicy(_QdSizePolicy.Expanding, _QdSizePolicy.Fixed)
            btn.setToolTip(tooltip)
            btn.setAccessibleName(tooltip)
            btn.setCursor(Qt.PointingHandCursor)
            return btn

        self.btn_resume = _make_quick_btn(
            "quickFilterBtn",
            "Retomar — libros empezados sin terminar",
        )
        self.btn_resume.clicked.connect(lambda: self._set_quick_filter("resume"))

        self.btn_fav = _make_quick_btn(
            "quickFavBtn",
            "Favoritos — libros destacados",
        )
        self.btn_fav.clicked.connect(lambda: self._set_quick_filter("favorite"))

        self.btn_to_read = _make_quick_btn(
            "quickFilterBtn",
            "Por leer — libros sin empezar",
        )
        self.btn_to_read.clicked.connect(lambda: self._set_quick_filter("to_read"))

        self._quick_sep = QFrame()
        self._quick_sep.setObjectName("quickSep")
        self._quick_sep.setFixedSize(1, 18)

        self.btn_new_col = _make_quick_btn(
            "newColBtn",
            "Crear una colección",
            checkable=False,
        )
        self.btn_new_col.clicked.connect(self._create_root_collection)

        qd_lay.addWidget(self.btn_resume, 1)
        qd_lay.addWidget(self.btn_fav, 1)
        qd_lay.addWidget(self.btn_to_read, 1)
        qd_lay.addWidget(self._quick_sep, 0, Qt.AlignVCenter)
        qd_lay.addWidget(self.btn_new_col, 1)

        self._style_quick_deck(getattr(self, "_theme", "night"))
        self._sync_quick_buttons()

        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(0, 0, 0, 0)
        sb_lay.setSpacing(0)
        sb_lay.addLayout(sb_head)
        sb_lay.addWidget(self.quick_deck)
        sb_lay.addWidget(self.filters, 1)
        sb_lay.addWidget(footer)

        # --- barra superior compacta (búsqueda + controles + toggle Tarjetas | Portadas) ---
        self.search = QLineEdit(placeholderText="Buscar en la biblioteca…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(180)

        self.sort = QComboBox()
        self.sort.addItems(["Recientes", "Título", "Autor", "Añadidos"])
        self.sort.setIconSize(QSize(14, 14))
        _sort_theme = getattr(self, "_theme", "night")
        for _si in range(self.sort.count()):
            self.sort.setItemIcon(_si, load_icon("sort.svg", _sort_theme))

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
        self.btn_mode_cards.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_mode_cards.setIconSize(QSize(14, 14))
        self.btn_mode_cards.setCheckable(True)
        self.btn_mode_cards.setChecked(self._view_mode == "cards")
        self.btn_mode_cards.clicked.connect(lambda: self.set_view_mode("cards"))

        self.btn_mode_covers = QToolButton()
        self.btn_mode_covers.setObjectName("viewModeBtn")
        self.btn_mode_covers.setText("Portadas")
        self.btn_mode_covers.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn_mode_covers.setIconSize(QSize(14, 14))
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
        self.act_sync_folders = add_menu.addAction("Sincronizar carpetas", self.syncFoldersRequested.emit)
        add_menu.addSeparator()
        self.act_reindex = add_menu.addAction("Reindexar texto de búsqueda", self.reindexRequested.emit)
        self.add_btn.setMenu(add_menu)

        self._icon_btns = [
            (b_search, "search_library.svg"),
            (b_study, "study_review.svg"),
            (self.bib_btn, "file-bib.svg"),
            (self.editor_btn, "editor.svg"),
            (self.ide_btn, "ide.svg"),
            (self.tex_btn, "file-tex.svg"),
            (self.btn_mode_cards, "layout-grid.svg"),
            (self.btn_mode_covers, "view-covers.svg"),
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

        # --- encabezado editorial ---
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
            ("image_only", "Solo imagen"),
            ("tex", ".tex"),
            ("pending", "Pendientes"),
            ("warnings", "Con avisos"),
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
            btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            btn.setIconSize(QSize(13, 13))
            _chip_svg = {"all": "library.svg", "pdf": "file-pdf.svg", "image_only": "image.svg", "tex": "file-tex.svg", "pending": "clock.svg", "warnings": "alert-circle.svg", "books": "book-open.svg", "other": "files.svg"}.get(key)
            if key == "image_only":
                btn.setToolTip("PDFs sin capa de texto detectada (candidatos a OCR)")
            elif key == "warnings":
                btn.setToolTip("Archivos con avisos de lectura o problemas estructurales")
            if _chip_svg:
                self._icon_btns.append((btn, _chip_svg))
                btn.setIcon(load_icon(_chip_svg, getattr(self, "_theme", "night")))

        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 4, 0, 2)
        header_row.setSpacing(12)
        header_row.addLayout(head_text, 1)
        header_row.addWidget(self._type_bar, 0, Qt.AlignVCenter)

        # --- cuadrícula virtualizada ---
        self._model = _LibraryModel(self, self)
        self.list = QListView()
        self.list.setObjectName("libraryGrid")
        self.list.setModel(self._model)
        self.list.setViewMode(QListView.IconMode)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.viewport().setAttribute(Qt.WA_Hover, True)
        self.list.viewport().setMouseTracking(True)
        self.list.viewport().installEventFilter(self)

        self._default_delegate = self.list.itemDelegate()
        self._card_delegate = BookCardDelegate(theme=self._theme, parent=self.list)
        self._card_delegate.copyBibRequested.connect(self._copy_bib)

        self.empty = QLabel("Ningún libro coincide con este filtro o búsqueda.")
        self.empty.setObjectName("mutedInfo")
        self.empty.setAlignment(Qt.AlignCenter)

        # --- banner no bloqueante para tareas vencidas o de hoy ---
        self._pending_banner = QFrame()
        self._pending_banner.setObjectName("pendingBanner")
        pb_lay = QHBoxLayout(self._pending_banner)
        pb_lay.setContentsMargins(12, 8, 10, 8)
        pb_lay.setSpacing(10)
        self._pending_banner_icon = QLabel()
        self._pending_banner_icon.setObjectName("pendingBannerIcon")
        self._pending_banner_lbl = QLabel()
        self._pending_banner_lbl.setObjectName("pendingBannerText")
        self._pending_banner_lbl.setWordWrap(True)
        self._pending_banner_btn = QToolButton()
        self._pending_banner_btn.setObjectName("pendingBannerAction")
        self._pending_banner_btn.setText("Ver pendientes")
        self._pending_banner_btn.setCursor(Qt.PointingHandCursor)
        self._pending_banner_btn.clicked.connect(self.show_pending)
        self._pending_banner_close = QToolButton()
        self._pending_banner_close.setObjectName("pendingBannerClose")
        self._pending_banner_close.setText("×")
        self._pending_banner_close.setToolTip("Ocultar durante esta sesión")
        self._pending_banner_close.setCursor(Qt.PointingHandCursor)
        self._pending_banner_close.clicked.connect(self._dismiss_pending_banner)
        pb_lay.addWidget(self._pending_banner_icon, 0, Qt.AlignVCenter)
        pb_lay.addWidget(self._pending_banner_lbl, 1, Qt.AlignVCenter)
        pb_lay.addWidget(self._pending_banner_btn, 0, Qt.AlignVCenter)
        pb_lay.addWidget(self._pending_banner_close, 0, Qt.AlignVCenter)
        self._pending_banner.setVisible(False)
        self._style_pending_banner(self._theme)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(20, 14, 20, 10)
        rlay.setSpacing(10)
        rlay.addWidget(top_bar)
        rlay.addLayout(header_row)
        rlay.addWidget(self._pending_banner)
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
        if self.sort.findText("Vencimiento") < 0:
            self.sort.addItem("Vencimiento")
        self.sort.currentIndexChanged.connect(self._on_sort_changed)
        self.list.activated.connect(self._on_index_activated)
        self.list.clicked.connect(self._on_index_clicked)
        self.list.customContextMenuRequested.connect(self._menu)

        self.split = split
        self._apply_view_mode_setup()
        self.set_theme(self._theme)
        self.refresh(reload_fs=False)
        self._ready = True

    # --- caché lazy de sistema de archivos y portadas (LRU) ---
    def _fs_info(self, path: str, custom: str) -> tuple[bool, bool, int]:
        key = (path, custom)
        cached = self._fs_cache.get(key)
        if cached is not None:
            return cached
        p = Path(path)
        exists = p.exists()
        has_pdf = p.with_suffix(".pdf").exists() if (exists and p.suffix.lower() in TEXT_EXTS) else False
        try:
            cover_mtime = Path(custom).stat().st_mtime_ns if custom else 0
        except OSError:
            cover_mtime = 0
        info = (exists, has_pdf, cover_mtime)
        self._fs_cache[key] = info
        return info

    def _fs_info_fast(self, path: str, custom: str) -> tuple[bool, bool, int]:
        cached = self._fs_cache.get((path, custom))
        return cached if cached is not None else (True, False, 0)

    def _placeholder_pixmap(self) -> QPixmap:
        pm = self._placeholders.get(self._theme)
        if pm is None:
            pal = THEMES.get(self._theme, THEMES["night"])
            pm = QPixmap(150, 210)
            pm.fill(QColor(pal["surface"]))
            bp = QPainter(pm)
            bp.setPen(QColor(pal["border"]))
            bp.drawRect(0, 0, pm.width() - 1, pm.height() - 1)
            bp.end()
            self._placeholders[self._theme] = pm
        return pm

    def _placeholder_icon(self) -> QIcon:
        icon = self._placeholder_icons.get(self._theme)
        if icon is None:
            icon = QIcon(self._placeholder_pixmap())
            self._placeholder_icons[self._theme] = icon
        return icon

    @staticmethod
    def _lru_get(cache: OrderedDict, key):
        val = cache.get(key)
        if val is not None:
            cache.move_to_end(key)
        return val

    @staticmethod
    def _lru_put(cache: OrderedDict, key, val):
        cache[key] = val
        cache.move_to_end(key)
        while len(cache) > _MAX_COVER_CACHE:
            cache.popitem(last=False)

    def _is_row_visible(self, row_idx: int) -> bool:
        if row_idx < 0 or not self.list.isVisible():
            return False
        idx = self._model.index(row_idx, 0)
        if not idx.isValid():
            return False
        return self.list.viewport().rect().intersects(self.list.visualRect(idx))

    def _enqueue_cover(
        self,
        path: str,
        custom: str,
        title: str,
        cover_mtime: int,
        need_fs: bool,
        need_cover: bool,
    ):
        qkey = (path, custom, title, self._theme)
        if qkey in self._cover_queued or qkey in self._cover_in_flight:
            return
        self._cover_queued.add(qkey)
        self._cover_queue.append((path, custom, title, cover_mtime, self._theme, need_fs, need_cover))
        if not self._cover_timer.isActive() and not self._cover_in_flight:
            self._cover_timer.start(35)

    def _get_cover_pixmap(self, r, with_badge: bool) -> QPixmap:
        path = r["path"]
        custom = r["custom_cover"] or ""
        cached_fs = self._fs_cache.get((path, custom))
        cover_mtime = cached_fs[2] if cached_fs is not None else 0
        cache_key = (path, custom, cover_mtime, r["title"])
        pm = self._lru_get(self._scaled_covers, cache_key)
        if pm is None:
            self._enqueue_cover(path, custom, r["title"], cover_mtime, cached_fs is None, True)
            return self._placeholder_pixmap()
        if cached_fs is None:
            self._enqueue_cover(path, custom, r["title"], cover_mtime, True, False)

        if not with_badge or not self._is_pending(r):
            return pm

        state = "overdue" if is_overdue(r["due_date"]) else "task"
        icon_key = (cache_key, state)
        badged = self._lru_get(self._icon_covers, icon_key)
        if badged is None:
            pal = THEMES.get(self._theme, THEMES["night"])
            badged = pm.copy()
            bp = QPainter(badged)
            bp.setRenderHint(QPainter.Antialiasing)
            bp.setBrush(QColor("#D94444") if state == "overdue" else QColor("#E8A838"))
            bp.setPen(QPen(QColor(pal["surface"]), 2))
            bp.drawEllipse(badged.width() - 20, 6, 14, 14)
            bp.end()
            self._lru_put(self._icon_covers, icon_key, badged)
        return badged

    def _get_cover_icon(self, r) -> QIcon:
        path = r["path"]
        custom = r["custom_cover"] or ""
        cached_fs = self._fs_cache.get((path, custom))
        cover_mtime = cached_fs[2] if cached_fs is not None else 0
        cache_key = (path, custom, cover_mtime, r["title"])
        pm_plain = self._lru_get(self._scaled_covers, cache_key)
        if pm_plain is None:
            self._enqueue_cover(path, custom, r["title"], cover_mtime, cached_fs is None, True)
            return self._placeholder_icon()
        if cached_fs is None:
            self._enqueue_cover(path, custom, r["title"], cover_mtime, True, False)
        state = ("overdue" if is_overdue(r["due_date"]) else "task") if self._is_pending(r) else "plain"
        icon_key = (cache_key, state, self._theme)
        icon = self._lru_get(self._icon_objs, icon_key)
        if icon is None:
            pm = self._get_cover_pixmap(r, with_badge=(state != "plain"))
            icon = QIcon(pm)
            self._lru_put(self._icon_objs, icon_key, icon)
        return icon

    def _drain_cover_queue(self):
        if self._cover_cancel[0] or not self.list.isVisible():
            self._cover_queue.clear()
            self._cover_queued.clear()
            return
        if self._cover_in_flight:
            return
        if len(self._cover_queue) > 300:
            self._cover_queue = self._cover_queue[-150:]
            self._cover_queued = {(p, c, t, th) for p, c, t, _m, th, _nf, _nc in self._cover_queue}

        while self._cover_queue:
            path, custom, title, cover_mtime, queued_theme, need_fs, need_cover = self._cover_queue.pop()
            qkey = (path, custom, title, queued_theme)
            self._cover_queued.discard(qkey)
            if queued_theme != self._theme:
                continue
            row_idx = self._model.row_for_path(path)
            if not self._is_row_visible(row_idx):
                continue
            r = self._model.row_at(row_idx)
            if r is None or (r["custom_cover"] or "") != custom or r["title"] != title:
                continue
            cached_fs = self._fs_cache.get((path, custom))
            need_fs = cached_fs is None
            if cached_fs is not None:
                cover_mtime = cached_fs[2]
            cache_key = (path, custom, cover_mtime, title)
            need_cover = cache_key not in self._scaled_covers
            if not need_fs and not need_cover:
                continue
            if qkey in self._cover_in_flight:
                continue
            self._cover_in_flight.add(qkey)
            task = _CoverTask(
                self._cover_signals, path, custom, title,
                cover_mtime, queued_theme, need_fs, need_cover, self._cover_cancel,
            )
            self._cover_pool.start(task)
            return

    def _on_cover_ready(self, payload):
        path, custom, title, queued_theme, need_fs, exists, has_pdf, cover_mtime, kind, img = payload
        self._cover_in_flight.discard((path, custom, title, queued_theme))
        if self._cover_cancel[0]:
            return

        fs_changed = False
        if need_fs:
            old_fs = self._fs_cache.get((path, custom))
            new_fs = (exists, has_pdf, cover_mtime)
            self._fs_cache[(path, custom)] = new_fs
            if new_fs != (old_fs if old_fs is not None else (True, False, 0)):
                fs_changed = True

        cover_updated = False
        if queued_theme == self._theme and kind != "skip":
            cache_key = (path, custom, cover_mtime, title)
            if cache_key not in self._scaled_covers:
                if img is not None:
                    pm = QPixmap.fromImage(img)
                elif kind == "text":
                    pm = make_text_cover(path, title).scaled(200, 280, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                else:
                    pm = make_fallback_cover(path, title).scaled(200, 280, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                if not pm.isNull():
                    pal = THEMES.get(self._theme, THEMES["night"])
                    bp = QPainter(pm)
                    bp.setPen(QColor(pal["border"]))
                    bp.drawRect(0, 0, pm.width() - 1, pm.height() - 1)
                    bp.end()
                    self._lru_put(self._scaled_covers, cache_key, pm)
                    self._cover_kinds[cache_key] = kind
                else:
                    self._lru_put(self._scaled_covers, cache_key, self._placeholder_pixmap())
                    self._cover_kinds[cache_key] = "fallback"
                cover_updated = True

        if fs_changed and cover_updated:
            self._model.notify_row_updated(
                path,
                [ROLE_COVER, Qt.DecorationRole, ROLE_META, Qt.DisplayRole, Qt.ToolTipRole, Qt.ForegroundRole],
                invalidate_text=True,
            )
        elif fs_changed:
            self._model.notify_row_updated(
                path,
                [ROLE_META, Qt.DisplayRole, Qt.ToolTipRole, Qt.ForegroundRole],
                invalidate_text=True,
            )
        elif cover_updated:
            self._model.notify_row_updated(
                path, [ROLE_COVER, ROLE_META, Qt.DecorationRole], invalidate_text=True
            )

        if self._cover_queue and not self._cover_timer.isActive():
            self._cover_timer.start(0)

    def _shutdown_cover_pool(self):
        self._cover_cancel[0] = True
        self._cover_timer.stop()
        self._cover_queue.clear()
        self._cover_queued.clear()
        self._cover_pool.clear()
        self._cover_pool.waitForDone(1000)

    def _purge_path_caches(self, path: str):
        self._fs_cache = {k: v for k, v in self._fs_cache.items() if k[0] != path}
        for k in [k for k in self._scaled_covers if k[0] == path]:
            self._scaled_covers.pop(k, None)
        for k in [k for k in self._icon_covers if k[0][0] == path]:
            self._icon_covers.pop(k, None)
        for k in [k for k in self._icon_objs if k[0][0] == path]:
            self._icon_objs.pop(k, None)
        for k in [k for k in self._cover_kinds if k[0] == path]:
            self._cover_kinds.pop(k, None)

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
        self.refresh(reload_fs=False)
        self.viewModeChanged.emit(mode)

    def _apply_view_mode_setup(self):
        self.list.setProperty("viewMode", self._view_mode)
        self.list.style().unpolish(self.list)
        self.list.style().polish(self.list)
        self._last_grid_size = QSize()
        if self._view_mode == "cards":
            self.list.setItemDelegate(self._card_delegate)
            self.list.setSpacing(0)
            self._sync_grid_metrics()
        else:
            self.list.setItemDelegate(self._default_delegate)
            self.list.setIconSize(QSize(150, 210))
            gs = QSize(178, 300)
            self.list.setGridSize(gs)
            self._last_grid_size = gs
            self.list.setSpacing(6)

    def _sync_grid_metrics(self):
        if self._view_mode != "cards":
            return
        avail = max(CARD_MIN_CELL_W, self.list.viewport().width() - 8)
        cols = max(1, avail // CARD_MIN_CELL_W)
        cell_w = avail // cols
        new_size = QSize(max(CARD_MIN_CELL_W, min(CARD_MAX_CELL_W, cell_w)), CARD_CELL_HEIGHT)
        if new_size != self._last_grid_size:
            self._last_grid_size = new_size
            self._card_delegate.set_cell_width(new_size.width())
            self.list.setGridSize(new_size)

    def eventFilter(self, obj, event):
        if obj is self.list.viewport():
            if event.type() == QEvent.Resize and self._view_mode == "cards":
                self._sync_grid_metrics()
            elif event.type() == QEvent.Leave:
                self._card_delegate.clear_bib_hover(self.list.viewport())
        return super().eventFilter(obj, event)

    def _show_add_menu(self, index: QModelIndex | None = None):
        m = QMenu(self)
        a_files = m.addAction("Agregar archivos…")
        a_folder = m.addAction("Agregar carpeta…")
        if index is not None and index.isValid():
            rect = self.list.visualRect(index)
            pos = self.list.viewport().mapToGlobal(rect.center())
        else:
            pos = self.mapToGlobal(self.rect().center())
        chosen = m.exec(pos)
        if chosen is a_files:
            self.addFilesRequested.emit()
        elif chosen is a_folder:
            self.addFolderRequested.emit()

    def _on_index_clicked(self, index: QModelIndex):
        if index.isValid() and index.data(ROLE_IS_ADD_CARD):
            self._show_add_menu(index)

    def _on_index_activated(self, index: QModelIndex):
        if not index.isValid() or index.data(ROLE_IS_ADD_CARD):
            return
        path = index.data(ROLE_PATH)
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
        self._purge_path_caches(old_path)
        self._purge_path_caches(resolved)
        self.rebuild_filters()
        self.refresh(reload_fs=False)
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
            self._icon_covers.clear()
            self._cover_kinds.clear()
            self._cover_queue.clear()
            self._cover_queued.clear()
            self._model.clear_view_caches()
        self.list.viewport().update()
        if getattr(self, "sort", None) is not None:
            for _si in range(self.sort.count()):
                self.sort.setItemIcon(_si, load_icon("sort.svg", theme))
        self._style_pending_banner(theme)

    # --- filtros ---
    def rebuild_filters(self):
        self.filters.clear()
        it_all = QTreeWidgetItem(["Todos los libros"])
        it_all.setData(0, Qt.UserRole, self.FILTER_ALL)
        it_all.setIcon(0, load_icon("library.svg", self._theme))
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
        if self.current_filter[0] in ("favorite", "to_read", "resume"):
            selected_item = None
        elif self.current_filter == self.FILTER_PENDING:
            selected_item = it_pending
        else:
            selected_item = it_all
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
            _grp_svg = {"materias": "subject.svg", "semestres": "semester.svg", "etiquetas": "tag.svg"}.get((label or "").strip().lower()) or {"subject": "subject.svg", "semester": "semester.svg", "tag": "tag.svg"}.get(str(kind).strip().lower())
            if _grp_svg:
                parent.setIcon(0, load_icon(_grp_svg, self._theme))
            parent.setData(0, Qt.UserRole, None)
            for v in values:
                child = QTreeWidgetItem([v])
                child.setData(0, Qt.UserRole, (kind, v))
                parent.addChild(child)
                if self.current_filter == (kind, v):
                    selected_item = child
            self.filters.addTopLevelItem(parent)
            parent.setExpanded(True)

        all_rows = self.store.all()
        group("Autores", "author", self._distinct_authors(all_rows))
        group("Materias", "subject", self.store.distinct_values("subject"))
        group("Semestres", "semester", self.store.distinct_values("semester"))
        group("Etiquetas", "tag", self.store.distinct_tags())
        if selected_item is not None:
            self.filters.setCurrentItem(selected_item)
        else:
            self.filters.clearSelection()
            self.filters.setCurrentItem(None)
        self._style_quick_deck(self._theme)
        self._sync_quick_buttons()

    def _filters_menu(self, pos):
        it = self.filters.itemAt(pos)
        if not it:
            return
        data = it.data(0, Qt.UserRole)
        kind = data[0] if data else None
        val = data[1] if data else None

        m = QMenu(self)
        a_new_root = a_new_sub = a_ren = a_del = a_export_pkg = None
        cur_label = ""
        if kind == "col_root":
            a_new_root = m.addAction("Añadir elemento (categoría)…")
        elif kind == "collection":
            cur_label = re.sub(r"\s*\(\d+\)$", "", it.text(0))
            a_new_sub = m.addAction(f"Añadir subcarpeta en «{cur_label}»…")
            a_ren = m.addAction("Renombrar…")
            a_del = m.addAction("Eliminar carpeta")
            m.addSeparator()
            a_export_pkg = m.addAction("Exportar carpeta como paquete (.lumenpkg)…")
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
                self.refresh(reload_fs=False)
        elif a_new_sub and chosen is a_new_sub:
            name, ok = QInputDialog.getText(self, "Añadir subcarpeta", "Nombre (ej. Clásicos, Ligeras):")
            if ok and name.strip():
                self.store.add_collection(name, val)
                self.rebuild_filters()
                self.refresh(reload_fs=False)
        elif a_ren and chosen is a_ren:
            name, ok = QInputDialog.getText(self, "Renombrar", "Nuevo nombre:", text=cur_label)
            if ok and name.strip():
                self.store.rename_collection(val, name)
                if self.current_filter == ("collection", val):
                    self.filter_lbl.setText(f"Categoría: {name.strip()}")
                self.rebuild_filters()
                self.refresh(reload_fs=False)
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
                self.refresh(reload_fs=False)
        elif a_export_pkg and chosen is a_export_pkg:
            self.store.db.commit()
            from ui.package_dialogs import run_export_package_dialog

            report = run_export_package_dialog(
                self,
                self.store.db_path,
                default_type="collection",
                collection_id=int(val),
            )
            if report is not None:
                win = self.window()
                if hasattr(win, "statusBar"):
                    win.statusBar().showMessage(
                        f"Paquete exportado: {report.output_path.name}", 5000
                    )

    @staticmethod
    def _row_get(r, key: str, default=None):
        try:
            return r[key]
        except (KeyError, IndexError, TypeError):
            return default

    @staticmethod
    def _split_authors(raw: str) -> list[str]:
        text = str(raw or "").strip()
        if not text:
            return []
        parts = text.split(";") if ";" in text else [text]
        return [p.strip() for p in parts if p.strip()]

    def _distinct_authors(self, rows=None) -> list[str]:
        if rows is None:
            rows = self.store.all()
        seen: dict[str, str] = {}
        for r in rows:
            for author in self._split_authors(self._row_get(r, "author", "")):
                key = author.lower()
                if key not in seen:
                    seen[key] = author
        return sorted(seen.values(), key=lambda s: s.lower())

    def _is_favorite(self, r) -> bool:
        return bool(self._row_get(r, "favorite", 0))

    def _is_resume(self, r) -> bool:
        try:
            prog = float(self._row_get(r, "progress", 0) or 0)
        except (TypeError, ValueError):
            return False
        return 0.0001 < prog < 0.999

    def _is_to_read(self, r) -> bool:
        try:
            prog = float(self._row_get(r, "progress", 0) or 0)
        except (TypeError, ValueError):
            return True
        return prog <= 0.0001

    def _style_quick_deck(self, theme: str = "night") -> None:
        if not hasattr(self, "quick_deck"):
            return
        if theme == "day":
            bg, hover, border = "rgba(15,23,42,0.035)", "rgba(15,23,42,0.075)", "rgba(15,23,42,0.11)"
            active_bg, active_bd = "rgba(43,91,132,0.14)", "#2b5b84"
            fav_bg, fav_bd = "rgba(184,134,11,0.16)", "#b8860b"
            sep = "rgba(15,23,42,0.18)"
        elif theme == "sepia":
            bg, hover, border = "rgba(92,64,51,0.05)", "rgba(92,64,51,0.11)", "rgba(92,64,51,0.17)"
            active_bg, active_bd = "rgba(139,90,43,0.16)", "#8b5a2b"
            fav_bg, fav_bd = "rgba(180,122,20,0.18)", "#9f6b11"
            sep = "rgba(92,64,51,0.24)"
        else:
            bg, hover, border = "rgba(255,255,255,0.04)", "rgba(255,255,255,0.09)", "rgba(255,255,255,0.10)"
            active_bg, active_bd = "rgba(110,168,254,0.18)", "#6ea8fe"
            fav_bg, fav_bd = "rgba(229,185,92,0.20)", "#e5b95c"
            sep = "rgba(255,255,255,0.18)"
        self.quick_deck.setStyleSheet(
            f"#quickDeck {{ background: transparent; border-bottom: 1px solid {border}; }}"
            f"#quickSep {{ background: {sep}; border: none; }}"
            f"QToolButton#quickFilterBtn, QToolButton#quickFavBtn {{"
            f" background: {bg}; border: 1px solid {border};"
            f" border-radius: 7px; padding: 0px; margin: 0px; }}"
            f"QToolButton#quickFilterBtn:hover, QToolButton#quickFavBtn:hover {{"
            f" background: {hover}; }}"
            f"QToolButton#quickFilterBtn:checked {{"
            f" background: {active_bg}; border-color: {active_bd}; }}"
            f"QToolButton#quickFavBtn:checked {{"
            f" background: {fav_bg}; border-color: {fav_bd}; }}"
            f"QToolButton#newColBtn {{"
            f" background: transparent; border: 1px dashed {sep};"
            f" border-radius: 7px; padding: 0px; margin: 0px; }}"
            f"QToolButton#newColBtn:hover {{ background: {hover}; border-style: solid; }}"
            f"QToolButton#quickFilterBtn::menu-indicator,"
            f"QToolButton#quickFavBtn::menu-indicator,"
            f"QToolButton#newColBtn::menu-indicator {{ image: none; width: 0px; height: 0px; }}"
        )
        kind = getattr(self, "current_filter", ("all", None))[0]
        self.btn_resume.setIcon(load_icon("resume.svg", theme))
        self.btn_fav.setIcon(load_icon("star-filled.svg" if kind == "favorite" else "star.svg", theme))
        self.btn_to_read.setIcon(load_icon("to-read.svg", theme))
        self.btn_new_col.setIcon(load_icon("folder-plus.svg", theme))

    def _sync_quick_buttons(self) -> None:
        if not hasattr(self, "quick_deck"):
            return
        kind = getattr(self, "current_filter", ("all", None))[0]
        self.btn_resume.setChecked(kind == "resume")
        self.btn_fav.setChecked(kind == "favorite")
        self.btn_to_read.setChecked(kind == "to_read")
        _t = getattr(self, "_theme", "night")
        self.btn_fav.setIcon(load_icon("star-filled.svg" if kind == "favorite" else "star.svg", _t))

    def _set_quick_filter(self, kind: str) -> None:
        if self.current_filter[0] == kind:
            self.current_filter = self.FILTER_ALL
            self.filter_lbl.setText("Tu biblioteca")
            self.rebuild_filters()
            self.refresh(reload_fs=False)
            return
        labels = {
            "resume": "Retomar",
            "favorite": "Favoritos",
            "to_read": "Por leer",
        }
        self.current_filter = (kind, None)
        self.filter_lbl.setText(labels.get(kind, "Tu biblioteca"))
        self.filters.clearSelection()
        self.filters.setCurrentItem(None)
        self._sync_quick_buttons()
        self._sync_pending_sort(self._type_filter == "pending")
        self.refresh(reload_fs=False)

    def _create_root_collection(self) -> None:
        name, ok = QInputDialog.getText(self, "Crear colección", "Nombre de la colección:")
        if ok and name.strip():
            self.store.add_collection(name.strip(), None)
            self.rebuild_filters()
            self.refresh(reload_fs=False)

    def _select_filter(self, it, _col=0):
        data = it.data(0, Qt.UserRole)
        if data is None or data[0] == "col_root":
            return
        self.current_filter = data
        names = {"all": "Tu biblioteca", "pending": "Pendientes de tarea",
                 "author": "Autor", "subject": "Materia", "semester": "Semestre",
                 "tag": "Etiqueta", "collection": "Categoría"}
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
        self._sync_quick_buttons()
        self._sync_pending_sort(kind == "pending" or self._type_filter == "pending")
        self.refresh(reload_fs=False)

    @staticmethod
    def _is_pending(r) -> bool:
        return bool(r["task_desc"]) and not r["task_done"]

    def _matches_filter(self, r) -> bool:
        kind, value = self.current_filter
        if kind == "all":
            return True
        if kind == "pending":
            return self._is_pending(r)
        if kind == "favorite":
            return self._is_favorite(r)
        if kind == "to_read":
            return self._is_to_read(r)
        if kind == "resume":
            return self._is_resume(r)
        if kind == "author":
            return value in self._split_authors(self._row_get(r, "author", ""))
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

    def _is_image_only(self, row) -> bool:
        return (
            Path(row["path"]).suffix.lower() in PDF_EXTS
            and (self._row_get(row, "text_status", "") or "") == "image_only"
        )

    def _has_warning(self, row) -> bool:
        return (self._row_get(row, "health_status", "") or "") in ("minor", "severe")

    def _row_matches_type(self, row, tf: str) -> bool:
        if tf == "all":
            return True
        if tf == "pending":
            return self._is_pending(row)
        if tf == "image_only":
            return self._is_image_only(row)
        if tf == "warnings":
            return self._has_warning(row)
        return self._row_type_bucket(row) == tf

    def _set_type_filter(self, kind: str):
        if self._type_filter == kind:
            return
        self._type_filter = kind
        self._sync_pending_sort(kind == "pending" or self.current_filter == self.FILTER_PENDING)
        self.refresh(reload_fs=False)

    def _update_type_chip_counts(self, base_rows):
        counts = {
            "all": len(base_rows),
            "pdf": 0,
            "image_only": 0,
            "tex": 0,
            "pending": 0,
            "warnings": 0,
            "books": 0,
            "other": 0,
        }
        for r in base_rows:
            counts[self._row_type_bucket(r)] += 1
            if self._is_pending(r):
                counts["pending"] += 1
            if self._is_image_only(r):
                counts["image_only"] += 1
            if self._has_warning(r):
                counts["warnings"] += 1
        for key, label in self._type_labels:
            btn = self._type_buttons.get(key)
            if btn is not None:
                btn.setText(f"{label} ({counts[key]})")
                if key in ("books", "other", "image_only", "warnings"):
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

    def _build_tooltip(self, r, exists: bool) -> str:
        path = r["path"]
        parts = [r["title"]]
        if r["author"]:
            parts.append(r["author"])
        if self._is_pending(r):
            d_status = due_status(r["due_date"])
            d_full = due_label(r["due_date"], compact=False)
            if d_status == "overdue":
                prefix = f"Tarea vencida ({d_full})" if d_full else "Tarea vencida"
            elif d_status == "today":
                prefix = "Tarea (vence hoy)"
            else:
                prefix = f"Tarea pendiente ({d_full})" if d_full else "Tarea pendiente"
            parts.append(f"{prefix}: {r['task_desc']}")
        h_status = self._row_get(r, "health_status", "") or ""
        if exists and h_status == "severe":
            parts.append(health_message("severe", self._row_get(r, "health_detail", "") or ""))
        t_status = self._row_get(r, "text_status", "") or ""
        if exists and Path(path).suffix.lower() in PDF_EXTS and t_status == "image_only":
            parts.append("Solo imágenes (sin capa de texto) — ábrelo y pulsa Ctrl+Shift+O para OCR")
        parts.append(path if exists else f"{path}\nNo encontrado — clic derecho: Reubicar archivo…")
        return "\n".join(parts)

    def _build_card_meta(self, r, exists: bool) -> dict:
        path = r["path"]
        p = Path(path)
        ext = p.suffix.lower()
        is_tex = ext in TEXT_EXTS
        custom = self._row_get(r, "custom_cover", "") or ""
        cached_fs = self._fs_cache.get((path, custom))
        has_pdf = bool(cached_fs[1]) if (is_tex and cached_fs is not None) else False
        cover_mtime = cached_fs[2] if cached_fs is not None else 0
        cover_kind = self._cover_kinds.get((path, custom, cover_mtime, r["title"]))
        if cover_kind is None:
            cover_kind = "text" if (is_tex and not custom) else "loading"

        pct = int(round(float(self._row_get(r, "progress", 0.0) or 0.0) * 100))

        if ext in PDF_EXTS:
            badge = "PDF"
            cover_label = "PDF"
        elif is_tex:
            badge = "TEX"
            cover_label = ext or ".tex"
        elif ext in BOOK_EXTS:
            badge = ext.lstrip(".").upper()[:4] or "LIB"
            cover_label = badge
        else:
            badge = ext.lstrip(".").upper()[:4] or "DOC"
            cover_label = badge

        pending = self._is_pending(r)
        d_status = due_status(r["due_date"]) if pending else ""
        d_compact = due_label(r["due_date"], compact=True) if pending else ""
        ident = (self._row_get(r, "identifier", "") or "").strip()
        has_doi = bool(normalize_doi(ident)) if ident else False
        bibkey = (self._row_get(r, "bibkey", "") or "").strip()
        venue = (self._row_get(r, "venue", "") or "").strip()
        author = (self._row_get(r, "author", "") or "").strip()
        subject = (self._row_get(r, "subject", "") or "").strip()
        semester = (self._row_get(r, "semester", "") or "").strip()
        year = str(self._row_get(r, "year", "") or "").strip()
        tags = [t.strip() for t in (self._row_get(r, "tags", "") or "").split(",") if t.strip()]
        h_status = self._row_get(r, "health_status", "") or ""
        health_severe = exists and h_status == "severe"
        t_status = self._row_get(r, "text_status", "") or ""
        image_only = exists and (ext in PDF_EXTS) and t_status == "image_only"

        if not exists:
            status_text, status_kind = "No encontrado", "muted"
        elif d_status == "overdue":
            status_text, status_kind = (d_compact or "Vencida"), "overdue"
        elif d_status == "today":
            status_text, status_kind = "Vence hoy", "due_today"
        elif pending:
            status_text, status_kind = (d_compact or "Tarea"), "task"
        elif health_severe:
            status_text, status_kind = "Revisar archivo", "health_severe"
        elif is_tex and has_pdf:
            status_text, status_kind = ("Compilado · .bib listo" if bibkey else "PDF listo"), "accent"
        elif is_tex:
            status_text, status_kind = ("Archivo LaTeX · .bib listo" if bibkey else "Archivo LaTeX"), "muted"
        elif pct >= 100:
            status_text, status_kind = ("Completado · .bib listo" if bibkey else "Completado"), "accent"
        elif bibkey:
            status_text, status_kind = ".bib listo", "accent"
        elif pct > 0:
            status_text, status_kind = "En lectura", "accent"
        else:
            status_text, status_kind = "", ""

        if is_tex:
            meta_parts = [b for b in (subject or author, p.name, year or semester) if b]
            meta_line = " · ".join(meta_parts)
            subtitle = author or ("Archivo LaTeX · PDF listo" if has_pdf else "Archivo LaTeX")
        else:
            meta_parts = []
            head = venue or author or subject
            if head:
                meta_parts.append(head)
            if has_doi:
                meta_parts.append("DOI detectado")
            tail = year or semester
            if tail:
                meta_parts.append(tail)
            if not meta_parts:
                meta_parts = tags[:2]
            meta_line = " · ".join(meta_parts)
            subtitle = author or venue or ""

        if not exists:
            left_meta = "(no encontrado)"
        elif pct >= 100:
            left_meta = "100 % leído"
        elif pct > 0:
            left_meta = f"{pct} % leído"
        else:
            left_meta = "Sin empezar"

        can_copy_bib = exists and not image_only
        if can_copy_bib:
            right_meta = "Copiar .bib"
        else:
            meta_bits = [b for b in (subject, semester) if b]
            right_meta = " · ".join(meta_bits) if meta_bits else " · ".join(tags[:2])

        return {
            "badge": badge,
            "cover_label": cover_label,
            "cover_kind": cover_kind,
            "is_tex": is_tex,
            "status_text": status_text,
            "status_kind": status_kind,
            "title": r["title"],
            "meta_line": meta_line,
            "subtitle": subtitle,
            "progress": 0.0 if (is_tex and pct == 0) else float(self._row_get(r, "progress", 0.0) or 0.0),
            "left_meta": left_meta,
            "right_meta": right_meta,
            "can_copy_bib": can_copy_bib,
            "missing": not exists,
            "health_severe": health_severe,
            "image_only": image_only,
        }

    def refresh(self, *_, reload_fs: bool = True):
        if reload_fs:
            self._fs_cache.clear()
        self._cover_queue.clear()
        self._cover_queued.clear()

        all_rows = self.store.all()
        self._update_pending_banner(all_rows)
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
            4: lambda r: (
                (0, *pending_sort_key(r["due_date"], r["title"]))
                if self._is_pending(r)
                else (1, 0, 0, (r["title"] or "").lower())
            ),
        }
        rows.sort(key=keys.get(self.sort.currentIndex(), keys[0]))

        has = bool(all_rows)
        filter_empty = has and not rows
        show_add_card = (self._view_mode == "cards" and not filter_empty)

        self._model.set_rows(rows, show_add_card=show_add_card)

        if show_add_card:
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


    # --- pendientes proactivos (orden por vencimiento + banner) ---
    def _style_pending_banner(self, theme: str = "night") -> None:
        if getattr(self, "_pending_banner", None) is None:
            return
        overdue = bool(getattr(self, "_pending_has_overdue", False))
        palettes = {
            "night": {
                "bg": "#24191B" if overdue else "#221E16",
                "border": "#5E2A31" if overdue else "#594827",
                "accent": "#D94444" if overdue else "#E8A838",
                "fg": "#F4F1EA",
                "muted": "#B8B2A8",
                "btn_bg": "#6E1423" if overdue else "#6B4E1B",
                "btn_hover": "#84192B" if overdue else "#805E22",
                "btn_fg": "#F4F1EA",
            },
            "day": {
                "bg": "#FBF0F0" if overdue else "#FBF6E8",
                "border": "#E5B8BC" if overdue else "#E2CFA2",
                "accent": "#B42318" if overdue else "#9A6700",
                "fg": "#1C1917",
                "muted": "#57534E",
                "btn_bg": "#6E1423" if overdue else "#8A5A00",
                "btn_hover": "#84192B" if overdue else "#A36B00",
                "btn_fg": "#F4F1EA",
            },
            "sepia": {
                "bg": "#EFE3D4" if overdue else "#EDE4CE",
                "border": "#C5988E" if overdue else "#BDA575",
                "accent": "#9E2A2B" if overdue else "#8C5E00",
                "fg": "#2B2118",
                "muted": "#5A4B3A",
                "btn_bg": "#6E1423" if overdue else "#7C5414",
                "btn_hover": "#84192B" if overdue else "#946418",
                "btn_fg": "#F4F1EA",
            },
        }
        p = palettes.get(theme, palettes["night"])
        self._pending_banner.setStyleSheet(
            f"#pendingBanner {{"
            f" background-color: {p['bg']};"
            f" border: 1px solid {p['border']};"
            f" border-left: 3px solid {p['accent']};"
            f" border-radius: 6px;"
            f"}}"
            f" #pendingBannerText {{ color: {p['fg']}; font-size: 13px; background: transparent; border: none; }}"
            f" #pendingBannerAction {{"
            f" background-color: {p['btn_bg']}; color: {p['btn_fg']};"
            f" border: none; border-radius: 5px; padding: 5px 12px; font-weight: 600; font-size: 12px;"
            f"}}"
            f" #pendingBannerAction:hover {{ background-color: {p['btn_hover']}; }}"
            f" #pendingBannerClose {{"
            f" background: transparent; color: {p['muted']}; border: none;"
            f" font-size: 16px; font-weight: 600; padding: 2px 6px; border-radius: 4px;"
            f"}}"
            f" #pendingBannerClose:hover {{ color: {p['fg']}; }}"
        )
        icon = load_icon("clock.svg", theme)
        if not icon.isNull():
            self._pending_banner_icon.setPixmap(icon.pixmap(QSize(15, 15)))

    def _dismiss_pending_banner(self) -> None:
        self._pending_banner_dismissed = True
        self._pending_banner.setVisible(False)

    def _in_pending_view(self) -> bool:
        return self.current_filter == self.FILTER_PENDING or self._type_filter == "pending"

    def _update_pending_banner(self, all_rows) -> None:
        if getattr(self, "_pending_banner", None) is None:
            return
        if self._pending_banner_dismissed or self._in_pending_view():
            self._pending_banner.setVisible(False)
            return
        counts = summarize_pending(all_rows)
        n_over = counts["overdue"]
        n_today = counts["due_today"]
        if not n_over and not n_today:
            self._pending_banner.setVisible(False)
            return
        bits = []
        if n_over == 1:
            bits.append("1 tarea vencida")
        elif n_over > 1:
            bits.append(f"{n_over} tareas vencidas")
        if n_today == 1:
            bits.append("1 que vence hoy" if n_over else "1 tarea que vence hoy")
        elif n_today > 1:
            bits.append(f"{n_today} que vencen hoy" if n_over else f"{n_today} tareas que vencen hoy")
        self._pending_banner_lbl.setText("Tienes " + " y ".join(bits) + ".")
        has_overdue = n_over > 0
        if has_overdue != self._pending_has_overdue:
            self._pending_has_overdue = has_overdue
            self._style_pending_banner(self._theme)
        self._pending_banner.setVisible(True)

    def _on_sort_changed(self, _idx: int) -> None:
        self._prev_sort_idx = None
        self._auto_due_sort = False
        self.refresh(reload_fs=False)

    def _sync_pending_sort(self, in_pending: bool) -> None:
        due_idx = self.sort.findText("Vencimiento")
        if due_idx < 0:
            return
        if in_pending and not self._auto_due_sort:
            cur = self.sort.currentIndex()
            if cur != due_idx:
                self._prev_sort_idx = cur
                self.sort.blockSignals(True)
                self.sort.setCurrentIndex(due_idx)
                self.sort.blockSignals(False)
                self._auto_due_sort = True
        elif not in_pending and self._auto_due_sort:
            prev = self._prev_sort_idx
            self._prev_sort_idx = None
            self._auto_due_sort = False
            if prev is not None and 0 <= prev < self.sort.count():
                self.sort.blockSignals(True)
                self.sort.setCurrentIndex(prev)
                self.sort.blockSignals(False)

    def show_pending(self) -> None:
        """Abre la vista de pendientes ordenada por fecha límite."""
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        self._type_filter = "all"
        btn_all = self._type_buttons.get("all")
        if btn_all is not None:
            btn_all.setChecked(True)
        self.current_filter = self.FILTER_PENDING
        self.filter_lbl.setText("Pendientes de tarea")
        for i in range(self.filters.topLevelItemCount()):
            item = self.filters.topLevelItem(i)
            if item.data(0, Qt.UserRole) == self.FILTER_PENDING:
                self.filters.blockSignals(True)
                self.filters.setCurrentItem(item)
                self.filters.blockSignals(False)
                break
        self._sync_quick_buttons()
        self._sync_pending_sort(True)
        self.refresh(reload_fs=False)

    def _refresh_after_collection_toggle(self):
        self.rebuild_filters()
        self.refresh(reload_fs=False)

    def _copy_bib(self, path: str) -> None:
        r = self.store.get(path)
        if not r:
            return
        bib = format_bibtex(
            r["title"], r["author"] or "", r["year"] or "",
            r["identifier"] or "", r["bibkey"] or "", venue=r["venue"] or "",
        )
        QApplication.clipboard().setText(bib)
        win = self.window()
        if hasattr(win, "statusBar"):
            win.statusBar().showMessage("Cita BibTeX copiada al portapapeles", 3500)

    def _menu(self, pos):
        idx = self.list.indexAt(pos)
        if not idx.isValid() or idx.data(ROLE_IS_ADD_CARD):
            return
        path = idx.data(ROLE_PATH)
        m = QMenu(self)
        exists = Path(path).exists()
        ext = Path(path).suffix.lower()
        a_open = a_relocate = None
        if not exists:
            a_relocate = m.addAction("Reubicar archivo…")
            m.addSeparator()
        elif ext not in TEXT_EXTS:
            a_open = m.addAction("Leer")
        _cur_row = self.store.get(path)
        h_status = (self._row_get(_cur_row, "health_status", "") or "") if _cur_row is not None else ""
        h_detail = (self._row_get(_cur_row, "health_detail", "") or "") if _cur_row is not None else ""
        is_img_only = bool(_cur_row is not None and self._is_image_only(_cur_row))
        a_warn_detail = a_warn_qpdf = a_warn_mutool = a_warn_ocr = None
        if h_status in ("severe", "minor") or is_img_only:
            if h_status == "severe":
                warn_title = "Advertencia del archivo"
            elif h_status == "minor":
                warn_title = "Avisos del archivo"
            else:
                warn_title = "Aviso: solo imagen (sin texto)"
            warn_menu = m.addMenu(load_icon("alert-circle.svg", self._theme), warn_title)

            summary = (
                health_message(h_status, h_detail)
                if h_status in ("severe", "minor")
                else "Sin capa de texto detectada (candidato a OCR)."
            )
            summary = " ".join(summary.split())
            if len(summary) > 72:
                summary = summary[:71].rstrip() + "…"
            a_warn_summary = warn_menu.addAction(summary)
            a_warn_summary.setEnabled(False)
            warn_menu.addSeparator()

            a_warn_detail = warn_menu.addAction("Ver diagnóstico completo…")
            if h_status == "severe" and exists and ext in PDF_EXTS:
                import shutil

                has_qpdf = shutil.which("qpdf") is not None
                has_mutool = shutil.which("mutool") is not None
                a_warn_qpdf = warn_menu.addAction(
                    "Copiar comando qpdf (copia reparada)"
                    if has_qpdf
                    else "Copiar comando qpdf (no instalado en PATH)"
                )
                a_warn_mutool = warn_menu.addAction(
                    "Copiar comando mutool (copia reparada)"
                    if has_mutool
                    else "Copiar comando mutool (no instalado en PATH)"
                )
            if is_img_only and exists:
                a_warn_ocr = warn_menu.addAction("Abrir para aplicar OCR (Ctrl+Shift+O)")
            m.addSeparator()

        _is_fav = bool(_cur_row and self._row_get(_cur_row, "favorite", 0))
        a_fav = m.addAction("Quitar de favoritos" if _is_fav else "Añadir a favoritos")
        a_fav.setIcon(load_icon("star-filled.svg" if _is_fav else "star.svg", self._theme))
        a_detail = m.addAction("Editar / detalles…")
        a_bib = m.addAction("Copiar cita BibTeX")
        sel_paths: list[str] = []
        sm = self.list.selectionModel()
        if sm is not None:
            for sidx in sm.selectedIndexes():
                if sidx.data(ROLE_IS_ADD_CARD):
                    continue
                sp = sidx.data(ROLE_PATH)
                if sp and sp not in sel_paths:
                    sel_paths.append(sp)
        if path not in sel_paths:
            sel_paths.insert(0, path)
        a_batch_edit = None
        if len(sel_paths) > 1:
            a_batch_edit = m.addAction(
                load_icon("editor.svg", self._theme),
                f"Editar en lote ({len(sel_paths)} libros)…",
            )
        pkg_label = (
            f"Exportar {len(sel_paths)} libros como paquete (.lumenpkg)…"
            if len(sel_paths) > 1
            else "Exportar como paquete (.lumenpkg)…"
        )
        a_export_pkg = m.addAction(pkg_label)

        cols = self.store.collections()
        if cols and len(sel_paths) == 1:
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

        a_rm = a_batch_rm = None
        if len(sel_paths) > 1:
            a_batch_rm = m.addAction(
                load_icon("trash.svg", self._theme),
                f"Quitar {len(sel_paths)} libros de la biblioteca",
            )
        else:
            a_rm = m.addAction("Quitar de la biblioteca")
        act = m.exec(self.list.viewport().mapToGlobal(pos))
        if act is None:
            return
        if act == a_relocate:
            self._relocate_book(path)
        elif a_open is not None and act == a_open:
            self.openRequested.emit(path)
        elif act == a_fav:
            self.store.set_favorite(path, not _is_fav)
            self.refresh(reload_fs=False)
        elif act == a_detail:
            self.detailRequested.emit(path)
        elif a_warn_detail is not None and act == a_warn_detail:
            self._show_health_dialog(path, h_status, h_detail, is_img_only)
        elif a_warn_qpdf is not None and act == a_warn_qpdf:
            self._copy_repair_command(path, "qpdf")
        elif a_warn_mutool is not None and act == a_warn_mutool:
            self._copy_repair_command(path, "mutool")
        elif a_warn_ocr is not None and act == a_warn_ocr:
            self.openRequested.emit(path)
        elif a_batch_edit is not None and act == a_batch_edit:
            self._batch_edit_books(sel_paths)
        elif a_batch_rm is not None and act == a_batch_rm:
            self._batch_remove_books(sel_paths)
        elif act == a_export_pkg:
            self.store.db.commit()
            from ui.package_dialogs import run_export_package_dialog

            report = run_export_package_dialog(
                self,
                self.store.db_path,
                default_type="selection",
                book_paths=sel_paths,
            )
            if report is not None:
                win = self.window()
                if hasattr(win, "statusBar"):
                    win.statusBar().showMessage(
                        f"Paquete exportado: {report.output_path.name}", 5000
                    )
        elif act == a_bib:
            self._copy_bib(path)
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
            self._purge_path_caches(path)
            self.rebuild_filters()
            self.refresh(reload_fs=False)

    def _batch_edit_books(self, paths: list[str]) -> None:
        from PySide6.QtWidgets import QDialog
        from ui.dialogs import BatchEditDialog

        dlg = BatchEditDialog(self, self.store, paths)
        if dlg.exec() != QDialog.Accepted:
            return
        changes = dlg.result_changes()
        n = self.store.batch_update_books(paths, **changes)
        if n:
            self.rebuild_filters()
            self.refresh(reload_fs=False)
            win = self.window()
            if hasattr(win, "statusBar"):
                win.statusBar().showMessage(f"Metadatos actualizados en {n} libros", 4500)

    def _batch_remove_books(self, paths: list[str]) -> None:
        from PySide6.QtWidgets import QMessageBox

        n = len(paths)
        resp = QMessageBox.question(
            self,
            "Quitar de la biblioteca",
            f"¿Quitar {n} libros de la biblioteca?\n\n"
            "Los archivos en disco no se eliminarán, pero se perderán su progreso, "
            "marcadores y anotaciones.",
        )
        if resp != QMessageBox.Yes:
            return
        removed = self.store.batch_remove(paths)
        if removed:
            for p in paths:
                self._purge_path_caches(p)
            self.rebuild_filters()
            self.refresh(reload_fs=False)
            win = self.window()
            if hasattr(win, "statusBar"):
                win.statusBar().showMessage(f"{removed} libros quitados de la biblioteca", 4500)

    def _show_health_dialog(
        self, path: str, h_status: str, h_detail: str, is_img_only: bool
    ) -> None:
        from PySide6.QtWidgets import QMessageBox

        p = Path(path)
        name = p.name or path
        is_pdf = p.suffix.lower() in PDF_EXTS
        box = QMessageBox(self)
        if h_status == "severe":
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Advertencia del archivo")
            box.setText(f"Se detectó un problema en «{name}».")
            parts = [health_message(h_status, h_detail)]
            if is_pdf and p.exists():
                hint = repair_hint(h_status, path)
                if hint:
                    import shutil

                    missing_tools = [t for t in ("qpdf", "mutool") if shutil.which(t) is None]
                    if missing_tools:
                        hint += f"\n(No detectado en PATH: {', '.join(missing_tools)}.)"
                    parts.append(hint)
            if is_img_only:
                parts.append("Además, no se detectó capa de texto en este PDF (candidato a OCR).")
            box.setInformativeText("\n\n".join(x for x in parts if x))
        elif h_status == "minor":
            box.setIcon(QMessageBox.Information)
            box.setWindowTitle("Avisos del archivo")
            box.setText(f"Avisos técnicos en «{name}».")
            parts = [health_message(h_status, h_detail)]
            if is_img_only:
                parts.append("No se detectó capa de texto en este PDF (candidato a OCR).")
            box.setInformativeText("\n\n".join(x for x in parts if x))
        else:
            box.setIcon(QMessageBox.Information)
            box.setWindowTitle("Capa de texto no detectada")
            box.setText(f"«{name}» parece ser un PDF de solo imagen.")
            box.setInformativeText(
                "No se detectó texto seleccionable ni indexable. "
                "Puedes abrirlo y ejecutar OCR (Ctrl+Shift+O) para generar una capa de texto."
            )

        if h_detail:
            box.setDetailedText(h_detail)
        btn_detail = box.addButton("Editar / detalles…", QMessageBox.ActionRole)
        box.addButton("Cerrar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is btn_detail:
            self.detailRequested.emit(path)

    def _copy_repair_command(self, path: str, tool: str) -> None:
        import shutil
        from PySide6.QtWidgets import QApplication

        cmd = format_repair_command(tool, path, full_path=bool(path and Path(path).is_absolute()))
        QApplication.clipboard().setText(cmd)
        win = self.window()
        if hasattr(win, "statusBar"):
            installed = shutil.which(tool) is not None
            msg = (
                f"Comando copiado: {cmd}"
                if installed
                else f"Comando copiado (instala {tool} para ejecutarlo): {cmd}"
            )
            win.statusBar().showMessage(msg, 5000)
