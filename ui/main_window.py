"""Ventana principal de Lumen: coordina biblioteca, lector, paneles y acciones."""
from __future__ import annotations

import csv
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

import pymupdf
from PySide6.QtCore import (
    QProcess, QSettings, QSize, QTimer,
    QUrl, Qt,
)
from PySide6.QtGui import (
    QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap,
)
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QDialog,
    QDialogButtonBox, QDockWidget, QFileDialog, QFormLayout,
    QFrame, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMenu, QMenuBar, QMessageBox, QProgressDialog,
    QPushButton, QSizePolicy, QSpinBox, QStackedWidget,
    QTabWidget, QToolBar, QToolButton, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from annotations import Ann, COLORS, COLOR_NAMES, spans_from_json, spans_to_json
from config import (
    APP, EXTS, TEXT_EXTS,
)
from latex import compile_tex_file, resolve_tex_engine
from lumen_core import (
    build_annotations_latex, format_annotation_latex,
    format_bibtex, normalize_doi, normalize_isbn, parse_bibtex_entries,
)
from ocr import check_ocr_ready, ocr_pdf_to_file
from paths import DATA
from store import Store, compute_file_hash
from theme import (
    CATPPUCCIN_ACCENT_NAMES,
    CATPPUCCIN_ACCENT_ORDER,
    DEFAULT_CATPPUCCIN_ACCENT,
    NEVERMORE_THEME,
    THEMES,
    THEME_NAMES,
    THEME_ORDER,
    apply_palette,
    is_dark_theme,
    load_icon,
    next_theme_in_family,
    set_catppuccin_accent as apply_catppuccin_accent,
)
APP_MODES = ("academic", "casual")
APP_MODE_NAMES = {"academic": "Académico", "casual": "Lector casual"}
from ui.dialogs import (
    BookDetailDialog, GlobalSearchDialog, NoteDialog, StudyReviewDialog,
)
from ui.library import Library
from ui.page_view import AnnotBar, PageView
from workers import TaskWorker, export_library_bg, hash_and_dedupe_bg, index_books_bg

_VALID_ANN_KINDS = ("highlight", "underline", "strike")


_ACTIVE_BG_WORKERS: set = set()  # [lumen-hardening-4c]
_BG_QUIT_HOOK_INSTALLED = False


def _ensure_bg_quit_hook() -> None:
    global _BG_QUIT_HOOK_INSTALLED
    if _BG_QUIT_HOOK_INSTALLED:
        return
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            def _wait_all_bg() -> None:
                for _w in list(_ACTIVE_BG_WORKERS):
                    try:
                        if _w.isRunning():
                            _w.wait(3000)
                    except RuntimeError:
                        pass
            app.aboutToQuit.connect(_wait_all_bg)
            _BG_QUIT_HOOK_INSTALLED = True
    except Exception:
        pass


def _retire_bg_worker(worker) -> None:
    _ensure_bg_quit_hook()
    _ACTIVE_BG_WORKERS.add(worker)

    def _cleanup() -> None:
        _ACTIVE_BG_WORKERS.discard(worker)
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    try:
        worker.finished.connect(_cleanup)
        if not worker.isRunning():
            _cleanup()
    except RuntimeError:
        _cleanup()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.resize(1180, 800)
        self.setAcceptDrops(True)
        self.store = Store()
        self.settings = QSettings("lumen", "lumen")
        self.doc = None
        self.path: str | None = None
        self.hit_list: list = []
        self.anns: list[Ann] = []
        self._ann_undo: list[dict] = []
        self._ann_redo: list[dict] = []
        self._bar_ann: Ann | None = None
        self.app_theme = "night"
        self.doc_theme = "night"
        self._pw = ""
        self._pending_page: int | None = None
        self._pending_frac: float | None = None

        self._nav_back: list[int] = []
        self._nav_fwd: list[int] = []
        self._nav_jumping = False
        self._hit_idx = -1
        self._search_seq = 0

        self._active_worker = None
        self._bg_queue: list[tuple] = []
        self._presentation_win = None
        self._quant_ide_win = None
        self._thesis_studio_win = None
        self._active_project_dir: Path | None = None

        self.view = PageView()
        self.library = Library(self.store)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.library)
        self.stack.addWidget(self.view)
        self._last_book_path: str | None = None
        self._themed_icons: list[tuple[object, str]] = []
        self._top_nav = self._build_top_nav()

        central = QWidget()
        c_lay = QVBoxLayout(central)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)
        c_lay.addWidget(self._top_nav)
        c_lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)


        self._build_toolbar()
        self._build_dock()
        self._build_annot_ui()
        self.status = QLabel()
        self.status.setContentsMargins(0, 0, 8, 0)
        self.statusBar().addPermanentWidget(self.status)

        self.save_timer = QTimer(singleShot=True, interval=800)
        self.save_timer.timeout.connect(self._save_progress)

        self.library.openRequested.connect(self.open_book)
        self.library.detailRequested.connect(self.show_detail)
        self.library.addFilesRequested.connect(self.add_files_dialog)
        self.library.addFolderRequested.connect(self.add_folder_dialog)
        self.library.syncFoldersRequested.connect(self.sync_folders)
        self.library.globalSearchRequested.connect(self.show_global_search)
        self.library.reindexRequested.connect(self.reindex_library)
        self.library.exportBibRequested.connect(self.export_library_bib)
        self.library.studyReviewRequested.connect(self.show_study_review)
        self.library.themeRequested.connect(self.cycle_app_theme)
        self.library.settingsRequested.connect(self.open_settings_dialog)
        self.library.compileTexRequested.connect(self.compile_tex_dialog)
        self.library.textToTexRequested.connect(lambda: self.text_to_tex_dialog())
        self.library.openTexRequested.connect(self.open_in_editor)
        self.library.importBibRequested.connect(self.import_library_bib)
        self.library.openIdeRequested.connect(self.open_quant_ide)
        if hasattr(self.library, "nevermoreRequested"):
            self.library.nevermoreRequested.connect(self.toggle_nevermore_theme)
        self.view.pageChanged.connect(self._on_page)
        self.view.linkActivated.connect(self._on_link_activated)

        self._act("Buscar en toda la biblioteca", self.show_global_search, "Ctrl+Shift+F",
                  "Buscar texto en todos los libros indexados")
        self.act_command_palette = self._act(
            "Paleta rápida de acciones…", self.open_command_palette, "Ctrl+K",
            "Buscar y ejecutar acciones, módulos, filtros o libros recientes",
        )

        _cat_acc = str(self.settings.value("catppuccin_accent", DEFAULT_CATPPUCCIN_ACCENT) or DEFAULT_CATPPUCCIN_ACCENT)
        self.catppuccin_accent = apply_catppuccin_accent(_cat_acc)
        self._nevermore_unlocked = self.settings.value("easter_egg/nevermore_unlocked", False, type=bool)
        _valid_themes = set(THEMES) if self._nevermore_unlocked else set(THEME_ORDER)
        app_theme = self.settings.value("theme", "night")
        doc_theme = self.settings.value("doc_theme", app_theme)
        self.doc_theme = doc_theme if doc_theme in _valid_themes else "night"
        self.set_app_theme(app_theme if app_theme in _valid_themes else "night")
        self.set_doc_theme(self.doc_theme, notify=False)
        _saved_mode = str(self.settings.value("app_mode", "academic") or "academic")
        self.set_app_mode(_saved_mode if _saved_mode in APP_MODES else "academic", persist=False, notify=False)

        self._dock_pref = self.settings.value("reader/dock_visible", True, type=bool)
        double_on = self.settings.value("reader/double_page", False, type=bool)
        cover_off = self.settings.value("reader/cover_offset", True, type=bool)
        fit_mode = self.settings.value("reader/fit_mode", "width")
        self.view.fit_mode = fit_mode if fit_mode in ("width", "page", "none") else "width"
        self.view.cover_offset = cover_off
        self.act_double.blockSignals(True)
        self.act_double.setChecked(double_on)
        self.act_double.blockSignals(False)
        self.view.double_page = double_on
        self.act_cover_offset.blockSignals(True)
        self.act_cover_offset.setChecked(cover_off)
        self.act_cover_offset.setEnabled(double_on)
        self.act_cover_offset.blockSignals(False)

        geom = self.settings.value("window/geometry")
        if geom is not None:
            self.restoreGeometry(geom)
        state = self.settings.value("window/state")
        if state is not None:
            self.restoreState(state)
        lib_split = self.settings.value("library/splitter")
        sb_vis = self.settings.value("library/sidebar_visible", True, type=bool)
        self.library.set_sidebar_visible(sb_vis)
        self.show_library()
        self._setup_editor_action()
        self._setup_tour_ui()

    def _build_top_nav(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("topNavBar")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 0, 18, 0)
        lay.setSpacing(6)

        self._btn_sb_toggle = QToolButton()
        self._btn_sb_toggle.setObjectName("sidebarToggleBtn")
        self._btn_sb_toggle.setFixedSize(28, 28)
        self._btn_sb_toggle.setToolTip("Mostrar u ocultar barra lateral")
        self._btn_sb_toggle.clicked.connect(self._on_sidebar_toggle_clicked)
        self._bind_icon(self._btn_sb_toggle, "sidebar_panel.svg")

        brand = QLabel(f"{APP} — Estudio de lectura")
        brand.setObjectName("navBrand")

        lay.addWidget(self._btn_sb_toggle)
        lay.addWidget(brand)
        lay.addStretch(1)

        self._nav_group = QButtonGroup(bar)
        self._nav_group.setExclusive(True)

        def _tab(label: str, slot, checkable: bool = False) -> QToolButton:
            b = QToolButton()
            b.setObjectName("navTabBtn")
            b.setText(label)
            b.setCheckable(checkable)
            b.clicked.connect(slot)
            if checkable:
                self._nav_group.addButton(b)
            lay.addWidget(b)
            return b

        self._nav_reader = _tab("Lector y notas", self._open_reader_tab, checkable=True)
        self._nav_editor = _tab("Editor LaTeX", lambda: self.open_in_editor())
        self._nav_ide = _tab("IDE", lambda: self.open_quant_ide())
        self._nav_projects = _tab("Proyectos", self.open_thesis_studio)
        self._nav_library = _tab("Biblioteca", self.show_library, checkable=True)
        self._nav_present = _tab("Presentación", self.present_current_pdf)
        self._nav_present.setVisible(False)
        self._nav_library.setChecked(True)
        return bar

    def _on_sidebar_toggle_clicked(self) -> None:
        if self.stack.currentWidget() is self.view and getattr(self, "doc", None) is not None:
            self.toggle_dock()
        else:
            self.settings.setValue("library/sidebar_visible", self.library.toggle_sidebar())

    def _sync_mode_bars(self, *, fullscreen: bool | None = None) -> None:
        """Muestra una sola barra superior contextual según la vista activa (Opción A)."""
        in_reader = (
            self.stack.currentWidget() is self.view
            and getattr(self, "doc", None) is not None
        )
        fs = self.isFullScreen() if fullscreen is None else fullscreen
        top_nav = getattr(self, "_top_nav", None)
        if top_nav is not None:
            top_nav.setVisible((not fs) and (not in_reader))
        tb = getattr(self, "tb", None)
        if tb is not None:
            tb.setVisible((not fs) and in_reader)
        sb_btn = getattr(self, "_btn_sb_toggle", None)
        if sb_btn is not None:
            sb_btn.setVisible(not in_reader)
        if in_reader and getattr(self, "_nav_reader", None) is not None:
            self._nav_reader.setChecked(True)
        elif not in_reader and getattr(self, "_nav_library", None) is not None:
            self._nav_library.setChecked(True)
        self._sync_reader_toolbar_actions()

    def _sync_reader_toolbar_actions(self) -> None:
        """Ajusta visibilidad/estado de acciones contextuales según documento y modo."""
        academic = getattr(self, "app_mode", "academic") != "casual"
        doc = getattr(self, "doc", None)
        is_reflow = bool(doc is not None and getattr(doc, "is_reflowable", False))
        is_pdf = bool(doc is not None and getattr(doc, "is_pdf", False))

        for attr in ("act_font_dec", "act_font_inc"):
            act = getattr(self, attr, None)
            if act is not None:
                act.setVisible(is_reflow)
                act.setEnabled(is_reflow)

        act_ocr = getattr(self, "act_ocr", None)
        if act_ocr is not None:
            show_ocr = academic and is_pdf
            act_ocr.setVisible(show_ocr)
            act_ocr.setEnabled(show_ocr)

        sep_mod = getattr(self, "_sep_modules", None)
        if sep_mod is not None:
            sep_mod.setVisible(academic)

        act_cover = getattr(self, "act_cover_offset", None)
        if act_cover is not None:
            act_cover.setEnabled(bool(getattr(getattr(self, "view", None), "double_page", False)))

    def _open_reader_tab(self):
        if self.doc and self.path:
            self._last_book_path = self.path
            self.stack.setCurrentWidget(self.view)
            self._sync_mode_bars()
            if not self.isFullScreen():
                self.dock.setVisible(self._dock_pref)
            return
        target = self._last_book_path
        if not target or not Path(target).exists():
            rows = sorted(self.store.all(), key=lambda r: (-r["last_opened"], -r["added"]))
            for r in rows:
                if Path(r["path"]).suffix.lower() not in TEXT_EXTS and Path(r["path"]).exists():
                    target = r["path"]
                    break
        if target:
            self.open_book(target)
        else:
            self._nav_library.setChecked(True)
            self.statusBar().showMessage("Selecciona un documento de la biblioteca para abrir el lector", 3500)


    def _bind_icon(self, target, filename: str):
        self._themed_icons.append((target, filename))
        return target

    def _refresh_icons(self, theme: str):
        for target, filename in self._themed_icons:
            target.setIcon(load_icon(filename, theme))
        doc_svg = {
            "day": "theme_day.svg",
            "sepia": "theme_sepia.svg",
            "night": "theme_night.svg",
        }.get(self.doc_theme, "theme_night.svg")
        self.theme_act.setIcon(load_icon(doc_svg, theme))
        self.library.set_theme(theme)
        self.bar.set_theme(theme)
        for key, sec in getattr(self, "_dock_sections", {}).items():
            btn = sec.get("btn")
            if btn is not None:
                btn.setIcon(self._dock_tab_icon(sec["svg"], theme))
        from PySide6.QtCore import QSize as _NavQSize, Qt as _NavQt
        for _attr, _svg in (
            ("_nav_reader", "reader.svg"),
            ("_nav_editor", "latex.svg"),
            ("_nav_ide", "ide.svg"),
            ("_nav_projects", "projects.svg"),
            ("_nav_library", "library.svg"),
            ("_nav_present", "presentation.svg"),
        ):
            _w = getattr(self, _attr, None)
            if _w is not None:
                _w.setToolButtonStyle(_NavQt.ToolButtonTextBesideIcon)
                _w.setIconSize(_NavQSize(15, 15))
                _w.setIcon(load_icon(_svg, theme))
        for _attr, _svg in (
            ("act_dictionary", "dictionary.svg"),
            ("act_export_library", "export-library.svg"),
        ):
            _a = getattr(self, _attr, None)
            if _a is not None:
                _a.setIcon(load_icon(_svg, theme))
        if getattr(self, "_btn_help", None) is not None:
            self._btn_help.setIcon(load_icon("help-circle.svg", theme))  # ("_btn_help", "help-circle.svg")

    def show_study_review(self):
        dlg = StudyReviewDialog(self, self.store)
        dlg.navigate.connect(self._open_book_at_frac)
        dlg.exec()

    def open_book_at(self, path: str, page: int):
        self._pending_frac = None
        self._pending_page = page
        self.open_book(path)

    def _open_book_at_frac(self, path: str, frac: float):
        self._pending_page = None
        self._pending_frac = frac
        self.open_book(path)

    def fit_page_action(self):
        self.view.fit_page()
        self.settings.setValue("reader/fit_mode", "page")
        self.statusBar().showMessage("Ajustado a página completa", 2500)

    def toggle_double_page(self, enabled: bool):
        self.view.double_page = enabled
        self.act_cover_offset.setEnabled(enabled)
        self.settings.setValue("reader/double_page", enabled)
        self.view.refresh()
        self.statusBar().showMessage(
            "Vista doble activada" if enabled else "Vista de página única", 3000
        )

    def toggle_cover_offset(self, enabled: bool):
        self.view.cover_offset = enabled
        self.settings.setValue("reader/cover_offset", enabled)
        if self.view.double_page:
            self.view.refresh()
        self.statusBar().showMessage(
            "Portada sola activada" if enabled else "Portada emparejada con la página 2", 3000
        )

    def _on_link_activated(self, lnk: dict):
        if not self.doc:
            return
        kind = lnk.get("kind")
        if kind in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED):
            target = lnk.get("page")
            if isinstance(target, int) and 0 <= target < self.view.n:
                self._record_jump(self.view.current_page(), target)
                to = lnk.get("to")
                if to is not None and getattr(to, "y", 0) > 5:
                    max_y = self.view.base[target][1] if target < len(self.view.base) else float(to.y)
                    ty = max(0.0, min(float(to.y), max_y))
                    self.view.go_to_rect(target, pymupdf.Rect(0, ty, 1, ty + 1))
                else:
                    self.view.go_to(target)
                self.statusBar().showMessage(f"Enlace → página {target + 1} (Alt+Z para volver)", 3000)
        elif kind == pymupdf.LINK_URI and lnk.get("uri"):
            uri = str(lnk["uri"]).strip()
            url = QUrl(uri)
            if url.scheme().lower() in ("http", "https", "mailto"):
                QDesktopServices.openUrl(url)
                self.statusBar().showMessage(f"Abriendo enlace: {uri}", 3500)
            else:
                self.statusBar().showMessage(
                    f"Enlace bloqueado (esquema no permitido): {uri}", 5000
                )

    def run_ocr_current(self):
        if not self.doc or not self.path:
            return
        if not self.doc.is_pdf:
            QMessageBox.information(self, APP, "El OCR solo está disponible para archivos PDF.")
            return
        self.run_ocr_path(self.path, password=self._pw or None)

    def run_ocr_path(self, src_path: str, password: str | None = None):
        if not src_path:
            return
        src_p = Path(src_path)
        if not src_p.exists():
            QMessageBox.warning(self, APP, f"No se encontró el archivo:\n{src_path}")
            return
        if src_p.suffix.lower() != ".pdf":
            QMessageBox.information(self, APP, "El OCR solo está disponible para archivos PDF.")
            return
        tessdata, langs, err_msg = check_ocr_ready()
        if not tessdata:
            QMessageBox.warning(self, APP, err_msg)
            return

        lang, ok = QInputDialog.getItem(
            self, "OCR con Tesseract", "Idioma del texto escaneado:", langs, 0, False
        )
        if not ok:
            return
        dpi, ok = QInputDialog.getInt(
            self, "OCR con Tesseract", "Resolución (DPI — 200 recomendado):", 200, 100, 400, 50
        )
        if not ok:
            return

        suggested = str(src_p.with_name(src_p.stem + "_ocr.pdf"))
        dest, _ = QFileDialog.getSaveFileName(
            self, "Guardar PDF con OCR", suggested, "PDF (*.pdf)"
        )
        if not dest:
            return
        if Path(dest).resolve() == src_p.resolve():
            QMessageBox.warning(self, APP, "Elige un nombre distinto para no sobrescribir el original.")
            return

        pw = password
        if pw is None and self.path:
            try:
                if Path(self.path).resolve() == src_p.resolve():
                    pw = self._pw or None
            except OSError:
                pass
        src_str = str(src_p)

        def task(emit_cb, cancel_cb):
            return ocr_pdf_to_file(
                src_str,
                dest,
                lang=lang,
                dpi=dpi,
                tessdata=tessdata,
                cancel_cb=cancel_cb,
                password=pw,
                progress_cb=lambda cur, tot: emit_cb(
                    cur, tot, f"Aplicando OCR: página {cur} de {tot}…"
                ),
            )

        def done(n):
            if n <= 0:
                self.statusBar().showMessage("OCR cancelado", 4000)
                return
            dest_abs = str(Path(dest).resolve())
            self.statusBar().showMessage(f"OCR completado ({n} páginas): {dest_abs}", 6000)

            def after_add():
                if self.store.get(dest_abs):
                    self.open_book(dest_abs)
                    return
                digest = compute_file_hash(dest_abs)
                matches = self.store.find_by_hash(digest) if digest else []
                alive = [m["path"] for m in matches if Path(m["path"]).exists()]
                if alive:
                    self.open_book(alive[0])
                else:
                    QMessageBox.warning(
                        self, APP, f"No se pudo registrar ni abrir el archivo:\n{dest_abs}"
                    )

            self.add_paths([dest_abs], on_done=after_add)

        self._run_bg("OCR con Tesseract", task, done)

    # --- construcción de la interfaz ---
    def _act(self, text, slot, shortcut=None, tip=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(f"{tip} ({shortcut})" if shortcut else tip)
        self.addAction(a)
        return a

    def _build_toolbar(self):
        tb = self.tb = QToolBar("Lectura")
        tb.setObjectName("readerToolbar")
        tb.setMovable(False)
        tb.setFloatable(False)
        tb.setIconSize(QSize(18, 18))
        tb.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.addToolBar(tb)

        def add_tb(text, slot, shortcut=None, tip=None, icon_svg=None):
            a = self._act(text, slot, shortcut, tip)
            if icon_svg:
                self._bind_icon(a, icon_svg)
            tb.addAction(a)
            return a

        def add_hidden(text, slot, shortcut=None, tip=None, icon_svg=None):
            a = self._act(text, slot, shortcut, tip)
            if icon_svg:
                self._bind_icon(a, icon_svg)
            return a

        # --- Grupo izquierdo: navegación general ---
        add_tb("Biblioteca", self.show_library, "Alt+Left", "Volver a la biblioteca", "back_library.svg")
        add_tb("Panel", self.toggle_dock, "F9", "Índice, marcadores y búsqueda", "sidebar_panel.svg")
        tb.addSeparator()

        # --- Navegación de página ---
        self.spin = QSpinBox()
        self.spin.setObjectName("pageSpin")
        self.spin.setKeyboardTracking(False)
        self.spin.setMinimum(1)
        self.spin.setMinimumWidth(64)
        self.spin.setMaximumWidth(84)
        self.spin.setAlignment(Qt.AlignCenter)
        self.spin.valueChanged.connect(lambda v: self.view.go_to(v - 1))
        self.total_lbl = QLabel("/ 0")
        self.total_lbl.setObjectName("pageTotalLabel")
        tb.addWidget(self.spin)
        tb.addWidget(self.total_lbl)

        add_tb("Ir a…", self.goto_dialog, "Ctrl+G", "Ir a página o porcentaje", "goto_page.svg")
        add_tb("Atrás", self.nav_back, "Alt+Z", "Volver a la página anterior", "nav_back.svg")
        add_tb("Adelante", self.nav_forward, "Alt+X", "Ir a la página siguiente del historial", "nav_forward.svg")
        add_hidden("Siguiente coincidencia", self.next_hit, "F3")
        add_hidden("Coincidencia anterior", self.prev_hit, "Shift+F3")

        tb.addSeparator()

        # --- Zoom y menú de vista ---
        add_tb("Alejar", lambda: self.view.set_zoom(self.view.zoom / 1.15), "Ctrl+-", "Alejar", "zoom_out.svg")
        add_tb("Acercar", lambda: self.view.set_zoom(self.view.zoom * 1.15), "Ctrl+=", "Acercar", "zoom_in.svg")

        self.act_double = QAction("Vista doble", self, checkable=True)
        self.act_double.setToolTip("Mostrar dos páginas lado a lado (libro abierto)")
        self.act_double.toggled.connect(self.toggle_double_page)
        self._bind_icon(self.act_double, "double_page.svg")
        self.addAction(self.act_double)
        tb.addAction(self.act_double)

        self.act_cover_offset = QAction("Portada sola", self, checkable=True)
        self.act_cover_offset.setToolTip("En vista doble, mostrar la portada en una fila individual")
        self.act_cover_offset.toggled.connect(self.toggle_cover_offset)
        self._bind_icon(self.act_cover_offset, "book-open.svg")
        self.addAction(self.act_cover_offset)
        tb.addAction(self.act_cover_offset)

        self.act_fit_w = add_tb(
            "Ajustar al ancho", self.view.fit_width, "Ctrl+0",
            "Ajustar al ancho", "fit_width.svg",
        )
        self._view_btn = tb.widgetForAction(self.act_fit_w)
        self.act_fit_p = add_tb(
            "Ajustar a página", self.fit_page_action, "Ctrl+9",
            "Ajustar a página completa", "fit_page.svg",
        )

        self.act_font_dec = add_hidden(
            "Reducir texto", lambda: self.change_font(-1), "Ctrl+[",
            "Texto más pequeño (EPUB/MOBI/FB2/TXT)",
        )
        self.act_font_dec.setIconText("A−")
        tb.addAction(self.act_font_dec)
        font_dec_w = tb.widgetForAction(self.act_font_dec)
        if isinstance(font_dec_w, QToolButton):
            font_dec_w.setObjectName("toolbarTextBtn")
            font_dec_w.setToolButtonStyle(Qt.ToolButtonTextOnly)

        self.act_font_inc = add_hidden(
            "Aumentar texto", lambda: self.change_font(+1), "Ctrl+]",
            "Texto más grande (EPUB/MOBI/FB2/TXT)",
        )
        self.act_font_inc.setIconText("A+")
        tb.addAction(self.act_font_inc)
        font_inc_w = tb.widgetForAction(self.act_font_inc)
        if isinstance(font_inc_w, QToolButton):
            font_inc_w.setObjectName("toolbarTextBtn")
            font_inc_w.setToolButtonStyle(Qt.ToolButtonTextOnly)

        self.act_font_dec.setVisible(False)
        self.act_font_inc.setVisible(False)

        tb.addSeparator()
        self.act_present = self._act(
            "Presentación…", self.present_current_pdf, "F5",
            "Iniciar modo presentación a pantalla completa",
        )
        self._bind_icon(self.act_present, "presentation.svg")
        tb.addAction(self.act_present)

        # --- Espaciador flexible ---
        spacer = QWidget()
        spacer.setObjectName("readerSpacer")
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)

        # --- Grupo derecho: tema del documento, anotación, Editor/.tex y más ---
        self.theme_act = self._act(
            "PDF: Noche", self.cycle_doc_theme, "T",
            "Cambiar tema solo del documento (sin cambiar la app)",
        )
        tb.addAction(self.theme_act)
        theme_w = tb.widgetForAction(self.theme_act)
        if isinstance(theme_w, QToolButton):
            theme_w.setObjectName("toolbarTextBtn")
            theme_w.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)

        tb.addSeparator()
        add_tb("Subrayar", self.quick_underline, "Ctrl+U",
               "Subrayar selección (línea debajo del texto)", "underline.svg")
        add_tb("Marcador", self.add_bookmark, "Ctrl+D", "Añadir marcador", "bookmark.svg")
        add_tb("Anotaciones", self.show_annots, "Ctrl+Shift+A", "Ver todas las anotaciones", "annotations.svg")
        self.act_meta = add_tb(
            "Metadatos…", self.edit_current_metadata, "Ctrl+E",
            "Editar materia, semestre, etiquetas y tareas de este libro", "metadata.svg",
        )
        self.act_ocr = add_tb(
            "Aplicar OCR…", self.run_ocr_current, "Ctrl+Shift+O",
            "Aplicar OCR con Tesseract a un PDF escaneado", "ocr.svg",
        )
        self._sep_modules = tb.addSeparator()
        self.act_open_editor = add_hidden(
            "Abrir en editor integrado…", lambda: self.open_in_editor(), "Ctrl+Shift+E",
            "Abrir el editor de texto ligero de Lumen",
        )
        self.act_ext_editor = add_hidden(
            "Abrir .tex en editor externo…", lambda: self.open_in_external_editor(), None,
            "Abrir un archivo LaTeX en el editor externo configurado o del sistema",
        )
        act_tex = add_hidden("Compilar .tex…", self.compile_tex_dialog, None,
                             "Compilar archivo LaTeX (.tex) a PDF")
        self.act_tex = act_tex
        act_export_tex = add_hidden("Exportar anotaciones a .tex…", lambda: self.export_latex(), None,
                                    "Generar un reporte LaTeX (.tex) con las anotaciones del documento")
        self.act_export_tex = act_export_tex
        self.act_text_to_tex = add_hidden(
            "Convertir texto/PDF a .tex…", self.text_to_tex_dialog, None,
            "Limpiar texto plano o extraer un PDF hacia un borrador LaTeX (.tex)",
        )
        self.act_settings = add_hidden(
            "Ajustes…", self.open_settings_dialog, None,
            "Configurar editor externo y motor LaTeX", "settings.svg",
        )

        self.editor_btn = QToolButton()
        self.editor_btn.setObjectName("toolbarTextBtn")
        self.editor_btn.setText("Editor")
        self.editor_btn.setToolTip("Abrir el editor de texto integrado de Lumen (Ctrl+Shift+E)")
        self.editor_btn.clicked.connect(lambda: self.open_in_editor())
        tb.addWidget(self.editor_btn)
        self._refresh_editor_tooltips()

        self.act_open_ide = add_hidden(
            "IDE cuantitativo…", lambda: self.open_quant_ide(), "Ctrl+Shift+I",
            "Abrir IDE Python / SymPy / Gráficas de Lumen",
        )

        self.ide_btn = QToolButton()
        self.ide_btn.setObjectName("toolbarTextBtn")
        self.ide_btn.setText("IDE")
        self.ide_btn.setToolTip("Abrir IDE cuantitativo y Macros TikZ (Ctrl+Shift+I · TikZ: Ctrl+Shift+K)")
        self.ide_btn.clicked.connect(lambda: self.open_quant_ide())
        tb.addWidget(self.ide_btn)

        self.projects_btn = QToolButton()
        self.projects_btn.setObjectName("toolbarTextBtn")
        self.projects_btn.setText("Proyectos")
        self.projects_btn.setToolTip("Abrir el estudio de proyectos y tesis")
        self.projects_btn.clicked.connect(self.open_thesis_studio)
        tb.addWidget(self.projects_btn)

        self.act_open_tikz = add_hidden(
            "Macros TikZ de economía…", lambda: self.open_tikz_panel(), "Ctrl+Shift+K",
            "Abrir panel de macros TikZ (Edgeworth, FPP, 2D/3D)",
        )

        tb.addAction(self.act_settings)

        more_btn = QToolButton()
        more_btn.setObjectName("toolbarMoreBtn")
        more_btn.setText("⋮")
        more_btn.setPopupMode(QToolButton.InstantPopup)
        self.more_btn = more_btn
        more_btn.setToolTip("Herramientas LaTeX y ayuda")
        more_menu = QMenu(more_btn)
        more_menu.addAction(self.act_ext_editor)
        more_menu.addAction(act_tex)
        more_menu.addAction(act_export_tex)
        more_btn.setMenu(more_menu)
        tb.addWidget(more_btn)

        add_hidden("Resaltar selección", self.quick_highlight, "Ctrl+H")

    def _editor_display_name(self) -> str:
        cmd = str(self.settings.value("editor/command", "") or "").strip()
        if not cmd:
            return "editor del sistema"
        name = Path(cmd).name
        if sys.platform == "darwin" and name.endswith(".app"):
            name = name[:-4]
        return name

    def _refresh_editor_tooltips(self):
        label = self._editor_display_name()
        ext_tip = f"Abrir archivo .tex en {label}"
        int_tip = "Abrir el editor de texto integrado de Lumen (Ctrl+Shift+E)"
        if hasattr(self, "act_ext_editor"):
            self.act_ext_editor.setToolTip(ext_tip)
        if hasattr(self, "editor_btn"):
            self.editor_btn.setToolTip(int_tip)
        if hasattr(self, "act_open_editor"):
            self.act_open_editor.setToolTip(int_tip)
        if hasattr(self, "library") and hasattr(self.library, "editor_btn"):
            self.library.editor_btn.setToolTip(int_tip)

    @staticmethod
    def _start_detached(program: str, args: list[str]) -> bool:
        res = QProcess.startDetached(program, args)
        return bool(res[0]) if isinstance(res, tuple) else bool(res)

    def open_thesis_studio(self):
        """Abre el gestor de proyectos de escritura y reportes rápidos."""
        try:
            from ui.thesis_studio import ThesisStudioWindow
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo cargar ui/thesis_studio.py:\n{ex}")
            return

        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()

        win = getattr(self, "_thesis_studio_win", None)
        if win is None:
            win = ThesisStudioWindow(self.store, parent=self)
            win.openFileRequested.connect(self.open_in_editor)
            win.insertTexRequested.connect(self._insert_tex_from_studio)
            win.projectChanged.connect(self._on_project_changed)
            self._thesis_studio_win = win
        win.reload_projects()
        win.show()
        win.raise_()
        win.activateWindow()

    def open_in_editor(self, path=None, *args, **kwargs):
        """Abre archivos de texto/.tex con el editor ligero integrado."""
        if not isinstance(path, (str, Path)):
            path = None
        return self.open_text_editor(path)

    def open_in_external_editor(self, initial_path: str | Path | None = None):
        """Abre un archivo .tex en el editor configurado o en el del sistema (Linux/Windows/macOS)."""
        if isinstance(initial_path, Path):
            initial_path = str(initial_path)
        elif not isinstance(initial_path, str) or not initial_path:
            initial_path = None
        if not initial_path:
            start_dir = str(Path.home())
            cur = getattr(self, "path", None) or getattr(self, "current_path", None)
            if cur:
                p = Path(cur)
                if p.parent.exists():
                    start_dir = str(p.parent)
                sib = p.with_suffix(".tex")
                if sib.exists():
                    initial_path = str(sib)
            if not initial_path:
                chosen, _ = QFileDialog.getOpenFileName(
                    self, "Abrir archivo LaTeX", start_dir,
                    "Archivos LaTeX (*.tex *.bib *.sty *.cls);;Todos (*)",
                )
                if not chosen:
                    return
                initial_path = chosen

        editor = str(self.settings.value("editor/command", "") or "").strip()
        if editor:
            exe = None
            ed_path = Path(editor)
            if ed_path.is_file():
                exe = str(ed_path)
            else:
                exe = shutil.which(editor)

            if exe and self._start_detached(exe, [initial_path]):
                self.statusBar().showMessage(f"Abriendo en {Path(exe).name}: {Path(initial_path).name}", 3500)
                return

            if sys.platform == "darwin" and self._start_detached("open", ["-a", editor, initial_path]):
                self.statusBar().showMessage(f"Abriendo en {Path(editor).name}: {Path(initial_path).name}", 3500)
                return

            QMessageBox.warning(
                self, APP,
                f"No se pudo abrir «{editor}».\nSe intentará con el editor predeterminado del sistema.",
            )

        if QDesktopServices.openUrl(QUrl.fromLocalFile(initial_path)):
            self.statusBar().showMessage(f"Abierto con el sistema: {Path(initial_path).name}", 3500)
            return

        # Respaldo cuando .tex no tiene programa asociado en el sistema
        if sys.platform == "darwin" and self._start_detached("open", ["-t", initial_path]):
            self.statusBar().showMessage(f"Abierto en editor de texto de macOS: {Path(initial_path).name}", 3500)
            return
        if os.name == "nt" and self._start_detached("notepad", [initial_path]):
            self.statusBar().showMessage(f"Abierto en Bloc de notas: {Path(initial_path).name}", 3500)
            return

        QMessageBox.warning(
            self, APP,
            "No hay un editor asociado a archivos .tex en el sistema.\n"
            "Puedes configurar uno manualmente en Ajustes (⚙).",
        )

    def compile_tex_dialog(self, initial_path=None):
        """Compila un archivo .tex a PDF usando el motor configurado en Ajustes."""
        if not isinstance(initial_path, (str, Path)) or not initial_path:
            initial_path = None
        if initial_path is None:
            start_dir = str(Path.home())
            cur = getattr(self, "path", None)
            if cur:
                p = Path(cur)
                if p.parent.exists():
                    start_dir = str(p.parent)
                if p.suffix.lower() == ".tex" and p.is_file():
                    initial_path = str(p)
                elif p.with_suffix(".tex").is_file():
                    initial_path = str(p.with_suffix(".tex"))
            if initial_path is None:
                chosen, _ = QFileDialog.getOpenFileName(
                    self, "Compilar archivo LaTeX", start_dir,
                    "Archivos LaTeX (*.tex);;Todos (*)",
                )
                if not chosen:
                    return
                initial_path = chosen

        tex_path = Path(initial_path).resolve()
        pref = str(self.settings.value("tex/engine", "auto") or "auto")
        if not resolve_tex_engine(pref):
            box = QMessageBox(self)
            box.setWindowTitle(f"{APP} — Compilar .tex")
            box.setIcon(QMessageBox.Warning)
            box.setText("No hay un motor LaTeX disponible en PATH.")
            box.setInformativeText(
                f"Motor configurado: {pref}\n"
                "Instala TeX Live, MiKTeX o MacTeX, o ajusta el motor en Ajustes (⚙)."
            )
            btn_set = box.addButton("Abrir Ajustes…", QMessageBox.ActionRole)
            btn_ed = box.addButton("Abrir .tex en editor…", QMessageBox.ActionRole)
            box.addButton("Cerrar", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is btn_set:
                self.open_settings_dialog()
            elif box.clickedButton() is btn_ed:
                self.open_in_editor(str(tex_path))
            return

        def task(emit_cb, cancel_cb):
            return compile_tex_file(tex_path, preferred_engine=pref, emit_cb=emit_cb, cancel_cb=cancel_cb)

        def done(res: dict):
            if res.get("cancelled"):
                self.statusBar().showMessage("Compilación LaTeX cancelada.", 4000)
                return
            if not res.get("ok"):
                box = QMessageBox(self)
                box.setWindowTitle(f"{APP} — Error al compilar .tex")
                box.setIcon(QMessageBox.Warning)
                box.setText(f"No se pudo compilar «{tex_path.name}» ({res.get('engine') or pref}).")
                from latex_errors import LatexDiagnostic, format_diagnostics_text

                raw_diags = list(res.get("diagnostics") or [])
                diag_objs = [
                    LatexDiagnostic(
                        severity=d.get("severity", "error"),
                        file=d.get("file", ""),
                        line=d.get("line"),
                        title=d.get("title", ""),
                        message=d.get("message", ""),
                        hint=d.get("hint", ""),
                        raw=d.get("raw", ""),
                    )
                    for d in raw_diags
                ]
                friendly = format_diagnostics_text(diag_objs, max_items=5)
                box.setInformativeText(
                    friendly
                    if friendly
                    else "Despliega los detalles para ver el final del registro (.log)."
                )
                box.setDetailedText(res.get("log") or "(sin detalles)")
                btn_ed = box.addButton("Abrir .tex en editor…", QMessageBox.ActionRole)
                box.addButton("Cerrar", QMessageBox.RejectRole)
                box.exec()
                if box.clickedButton() is btn_ed:
                    self.open_in_editor(str(tex_path))
                return

            pdf_out = res["pdf"]
            self.statusBar().showMessage(f"PDF compilado: {Path(pdf_out).name} ({res['engine']})", 5000)
            self.library.refresh()
            box = QMessageBox(self)
            box.setWindowTitle(f"{APP} — Compilación completada")
            box.setIcon(QMessageBox.Information)
            box.setText(f"Se generó «{Path(pdf_out).name}» con {res['engine']}.")
            if res.get("log"):
                box.setInformativeText(res["log"])
            btn_open = box.addButton("Abrir PDF en Lumen", QMessageBox.AcceptRole)
            btn_ed = box.addButton("Abrir .tex en editor…", QMessageBox.ActionRole)
            box.addButton("Cerrar", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is btn_open:
                self._open_from_detail(pdf_out)
            elif box.clickedButton() is btn_ed:
                self.open_in_editor(str(tex_path))

        self._run_bg(f"Compilando {tex_path.name}", task, done)

    def import_library_bib(self):
        """Importa metadatos desde un .bib y los enlaza con libros ya registrados en la biblioteca."""
        src, _ = QFileDialog.getOpenFileName(
            self, "Importar referencias BibTeX", str(Path.home()), "BibTeX (*.bib);;Todos (*)",
        )
        if not src:
            return
        try:
            raw = Path(src).read_bytes()
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("latin-1", errors="replace")
            entries = parse_bibtex_entries(text)
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo leer el archivo .bib:\n{ex}")
            return

        if not entries:
            QMessageBox.information(self, APP, "No se encontraron entradas BibTeX válidas en ese archivo.")
            return

        def norm_title(s: str) -> str:
            return re.sub(r"\W+", " ", (s or "").lower()).strip()

        def norm_ident(s: str) -> str:
            return normalize_doi(s) or normalize_isbn(s) or ""

        rows = self.store.all()
        by_key = {(r["bibkey"] or "").strip().lower(): r for r in rows if (r["bibkey"] or "").strip()}
        by_ident = {}
        by_title = {}
        for r in rows:
            nid = norm_ident(r["identifier"] or "")
            if nid:
                by_ident[nid] = r
            nt = norm_title(r["title"] or "")
            if nt:
                by_title[nt] = r

        matched = updated = 0
        for ent in entries:
            row = None
            ekey = ent["bibkey"].lower()
            eident = norm_ident(ent["identifier"])
            etitle = norm_title(ent["title"])
            if ekey and ekey in by_key:
                row = by_key[ekey]
            elif eident and eident in by_ident:
                row = by_ident[eident]
            elif etitle and etitle in by_title:
                row = by_title[etitle]
            if row is None:
                continue
            matched += 1
            patch = {}
            for col in ("bibkey", "author", "year", "venue", "identifier", "title"):
                if not (row[col] or "").strip() and ent.get(col):
                    patch[col] = ent[col]
            if patch:
                self.store.update_meta(row["path"], **patch)
                updated += 1

        self.library.rebuild_filters()
        self.library.refresh()
        unmatched = len(entries) - matched
        QMessageBox.information(
            self, APP,
            f"Entradas leídas: {len(entries)}\n"
            f"Coincidencias en biblioteca: {matched}\n"
            f"Libros actualizados (campos vacíos): {updated}\n"
            f"Sin coincidencia local: {unmatched}",
        )

    def open_dictionary_dialog(self, initial_term: str = "", book_path: str = ""):
        from pathlib import Path as _Path
        from ui.dictionary_dialog import open_dictionary_dialog as _open
        db_path = _Path(self.store.db_path).with_name("dictionary.db")
        return _open(self, db_path=db_path, initial_term=initial_term, book_path=book_path)

    def open_support_dialog(self, parent=None):
        from ui.support_dialog import open_support_dialog as _open
        _open(self if parent is None else parent)

    def open_settings_dialog(self):
        """Ajustes generales: editor externo multiplataforma para .tex y motor LaTeX."""
        dlg = QDialog(self)
        from config import VERSION as _VERSION  # noqa: PLC0415
        dlg.setWindowTitle(f"{APP} {_VERSION} — Ajustes")
        dlg.setMinimumWidth(420)
        form = QFormLayout(dlg)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(8)

        ed_row = QHBoxLayout()
        ed_edit = QLineEdit(str(self.settings.value("editor/command", "") or ""))
        ed_edit.setPlaceholderText("Vacío = predeterminado del sistema")
        browse_btn = QPushButton("Examinar…")
        ed_row.addWidget(ed_edit, 1)
        ed_row.addWidget(browse_btn)

        def pick_editor():
            if sys.platform == "darwin":
                chosen = QFileDialog.getExistingDirectory(dlg, "Seleccionar aplicación (.app)", "/Applications")
            elif os.name == "nt":
                chosen, _ = QFileDialog.getOpenFileName(
                    dlg, "Seleccionar editor", str(Path.home()),
                    "Ejecutables (*.exe *.cmd *.bat);;Todos (*)",
                )
            else:
                chosen, _ = QFileDialog.getOpenFileName(dlg, "Seleccionar editor", "/usr/bin", "Todos (*)")
            if chosen:
                ed_edit.setText(chosen)

        browse_btn.clicked.connect(pick_editor)

        ed_status = QLabel()
        ed_status.setObjectName("mutedSmall")
        ed_status.setWordWrap(True)

        def update_ed_status(txt):
            val = txt.strip()
            if not val:
                ed_status.setText("Se usará la app predeterminada del sistema para .tex.")
                return
            p = Path(val)
            if p.is_file():
                ed_status.setText(f"Archivo encontrado: {p}")
                return
            if sys.platform == "darwin" and p.is_dir() and val.endswith(".app"):
                ed_status.setText(f"Aplicación macOS: {p.name}")
                return
            found = shutil.which(val)
            if found:
                ed_status.setText(f"Encontrado en PATH: {found}")
            elif sys.platform == "darwin":
                ed_status.setText("Se intentará abrir con «open -a» en macOS.")
            else:
                ed_status.setText("No encontrado en PATH (se usará el editor del sistema como respaldo).")

        ed_edit.textChanged.connect(update_ed_status)
        update_ed_status(ed_edit.text())

        candidates = [
            c for c in ("kate", "kwrite", "texstudio", "texmaker", "code", "codium", "subl", "nvim-qt")
            if shutil.which(c)
        ]
        if candidates:
            hint_txt = f"Detectados en PATH: {', '.join(candidates)}"
        elif sys.platform == "darwin":
            hint_txt = "Ejemplos: Kate, TeXShop, TeXstudio o ruta a .app"
        elif os.name == "nt":
            hint_txt = "Ejemplos: code, texstudio, notepad++ o ruta al .exe"
        else:
            hint_txt = "Ejemplos: kate, code, texstudio, kwrite"
        ed_hint = QLabel(hint_txt)
        ed_hint.setObjectName("mutedSmall")
        ed_hint.setWordWrap(True)

        tex_combo = QComboBox()
        tex_combo.addItems(["auto", "xelatex", "pdflatex", "lualatex"])
        cur_tex = str(self.settings.value("tex/engine", "auto") or "auto")
        idx = tex_combo.findText(cur_tex)
        if idx >= 0:
            tex_combo.setCurrentIndex(idx)

        def _compute_tex_info() -> str:  # [lumen-env-phase3]
            try:
                import env_manager as _em  # noqa: PLC0415
                from ui.env_dialog import format_latex_info_line  # noqa: PLC0415
                return format_latex_info_line(_em.detect_latex(_em.load_config()))
            except Exception:
                det = [e for e in ("xelatex", "pdflatex", "lualatex") if shutil.which(e)]
                return f"Detectados: {', '.join(det)}" if det else "Sin motor LaTeX en PATH"

        tex_info = QLabel(_compute_tex_info())
        tex_info.setObjectName("mutedSmall")
        tex_info.setWordWrap(True)

        env_row = QHBoxLayout()
        env_btn = QPushButton("Entorno y motores…")
        wizard_btn = QPushButton("Asistente inicial…")
        tour_btn = QPushButton("Guía y tutorial…")
        from PySide6.QtCore import QSize as _SetQSize
        _set_theme = getattr(getattr(self, "library", None), "_theme", None) or ("night" if dlg.palette().color(dlg.backgroundRole()).lightness() < 128 else "day")
        for _sb, _ssvg in ((env_btn, "env-engines.svg"), (wizard_btn, "wizard.svg"), (tour_btn, "book-open.svg")):
            _sb.setIconSize(_SetQSize(15, 15))
            _sb.setIcon(load_icon(_ssvg, _set_theme))
        tour_btn.clicked.connect(lambda: (dlg.accept(), self.open_button_guide()))

        def _open_env_mgr():
            from ui.env_dialog import EnvManagerDialog  # noqa: PLC0415
            env_dlg = EnvManagerDialog(dlg)
            if env_dlg.exec() == QDialog.Accepted:
                tex_info.setText(_compute_tex_info())

        def _open_wizard():
            from ui.env_dialog import FirstRunSetupDialog  # noqa: PLC0415
            wiz_dlg = FirstRunSetupDialog(dlg)
            if wiz_dlg.exec() == QDialog.Accepted:
                tex_info.setText(_compute_tex_info())

        env_btn.clicked.connect(_open_env_mgr)
        wizard_btn.clicked.connect(_open_wizard)
        env_row.addWidget(env_btn)
        env_row.addWidget(wizard_btn)
        env_row.addWidget(tour_btn)
        env_row.addStretch(1)

        mode_combo = QComboBox()
        mode_combo.addItem("Académico (completo)", "academic")
        mode_combo.addItem("Lector casual (mangas, novelas y literatura)", "casual")
        _m_idx = mode_combo.findData(getattr(self, "app_mode", "academic"))
        if _m_idx >= 0:
            mode_combo.setCurrentIndex(_m_idx)

        theme_combo = QComboBox()
        for _t_key in THEME_ORDER:
            theme_combo.addItem(THEME_NAMES[_t_key], _t_key)
        if getattr(self, "_nevermore_unlocked", False) and NEVERMORE_THEME in THEMES:
            theme_combo.addItem(THEME_NAMES[NEVERMORE_THEME], NEVERMORE_THEME)
        _t_idx = theme_combo.findData(getattr(self, "app_theme", "night"))
        if _t_idx >= 0:
            theme_combo.setCurrentIndex(_t_idx)

        accent_combo = QComboBox()
        for _a_key in CATPPUCCIN_ACCENT_ORDER:
            accent_combo.addItem(CATPPUCCIN_ACCENT_NAMES[_a_key], _a_key)
        _a_idx = accent_combo.findData(getattr(self, "catppuccin_accent", DEFAULT_CATPPUCCIN_ACCENT))
        if _a_idx >= 0:
            accent_combo.setCurrentIndex(_a_idx)

        form.addRow("Modo de lectura:", mode_combo)
        form.addRow("Tema visual:", theme_combo)
        form.addRow("Acento Catppuccin:", accent_combo)
        form.addRow("Editor para .tex:", ed_row)
        form.addRow("", ed_status)
        form.addRow("", ed_hint)
        form.addRow("Motor LaTeX:", tex_combo)
        form.addRow("", tex_info)
        form.addRow("Entorno:", env_row)

        def _sync_settings_ui(*_args):
            accent_combo.setEnabled(str(theme_combo.currentData() or "").startswith("catppuccin_"))
            _is_acad = str(mode_combo.currentData() or "academic") != "casual"
            if hasattr(form, "setRowVisible"):
                for _target in (ed_row, ed_status, ed_hint, tex_combo, tex_info):
                    form.setRowVisible(_target, _is_acad)

        mode_combo.currentIndexChanged.connect(_sync_settings_ui)
        theme_combo.currentIndexChanged.connect(_sync_settings_ui)
        _sync_settings_ui()
        export_lib_btn = QPushButton("Exportar biblioteca…")
        _exp_sc = self.act_export_library.shortcut().toString() if hasattr(self, "act_export_library") else ""
        export_lib_btn.setToolTip("Exportar respaldo ligero (carpeta) o completo (.zip)" + (f" ({_exp_sc})" if _exp_sc else ""))
        export_lib_btn.setIconSize(_SetQSize(15, 15))
        export_lib_btn.setIcon(load_icon("export-library.svg", _set_theme))
        export_lib_btn.clicked.connect(lambda: (dlg.accept(), self.export_library_dialog()))
        form.addRow("Respaldo", export_lib_btn)

        pkg_row = QHBoxLayout()
        export_pkg_btn = QPushButton("Exportar…")
        export_pkg_btn.setToolTip("Exportar colección, selección, bibliografía o biblioteca a .lumenpkg")
        export_pkg_btn.clicked.connect(lambda: (dlg.accept(), self.export_package_dialog()))
        import_pkg_btn = QPushButton("Importar…")
        import_pkg_btn.setToolTip("Inspeccionar e importar un paquete .lumenpkg con fusión segura")
        import_pkg_btn.clicked.connect(lambda: (dlg.accept(), self.import_package_dialog()))
        pkg_row.addWidget(export_pkg_btn)
        pkg_row.addWidget(import_pkg_btn)
        form.addRow("Paquetes (.lumenpkg)", pkg_row)

        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        save_btn = btns.button(QDialogButtonBox.Save)
        if save_btn is not None:
            save_btn.setText("Guardar")
            save_btn.setDefault(True)
        cancel_btn = btns.button(QDialogButtonBox.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("Cancelar")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)

        from PySide6.QtCore import Qt as _QtDonate
        from PySide6.QtWidgets import (
            QBoxLayout as _QBoxLayout,
            QDialogButtonBox as _QDialogButtonBox,
            QFormLayout as _QFormLayout,
            QGridLayout as _QGridLayout,
            QHBoxLayout as _QHBoxLayout,
            QPushButton as _QPushButton,
            QSizePolicy as _QSizePolicy,
        )
        _btn_donate = _QPushButton("Donar", dlg)
        _btn_donate.setObjectName("btn_donate")
        _btn_donate.setCursor(_QtDonate.PointingHandCursor)
        _btn_donate.setToolTip("Apoyar el desarrollo de Lumen (BTC / SOL)")
        _btn_donate.setAutoDefault(False)
        _btn_donate.setDefault(False)
        _btn_donate.setSizePolicy(_QSizePolicy.Fixed, _QSizePolicy.Fixed)
        _btn_donate.setStyleSheet("QPushButton { font-size: 11px; padding: 2px 10px; }")
        from PySide6.QtCore import QSize as _DonQSize
        _don_theme = getattr(getattr(self, "library", None), "_theme", None) or ("night" if dlg.palette().color(dlg.backgroundRole()).lightness() < 128 else "day")
        _btn_donate.setIconSize(_DonQSize(14, 14))
        _btn_donate.setIcon(load_icon("heart.svg", _don_theme))
        _btn_donate.clicked.connect(lambda _checked=False, _p=dlg: self.open_support_dialog(_p))
        _dlg_lay = dlg.layout()
        _dlg_bb = dlg.findChild(_QDialogButtonBox)
        if isinstance(_dlg_lay, _QBoxLayout) and _dlg_bb is not None and _dlg_lay.indexOf(_dlg_bb) >= 0:
            _bb_idx = _dlg_lay.indexOf(_dlg_bb)
            _dlg_lay.takeAt(_bb_idx)
            _footer_row = _QHBoxLayout()
            _footer_row.addWidget(_btn_donate)
            _footer_row.addSpacing(8)
            _footer_row.addWidget(_dlg_bb, 1)
            _dlg_lay.insertLayout(_bb_idx, _footer_row)
        elif isinstance(_dlg_lay, _QBoxLayout):
            _don_row = _QHBoxLayout()
            _don_row.addWidget(_btn_donate)
            _don_row.addStretch(1)
            _dlg_lay.addLayout(_don_row)
        elif isinstance(_dlg_lay, _QFormLayout):
            _don_row = _QHBoxLayout()
            _don_row.addWidget(_btn_donate)
            _don_row.addStretch(1)
            _dlg_lay.addRow(_don_row)
        elif isinstance(_dlg_lay, _QGridLayout):
            _don_row = _QHBoxLayout()
            _don_row.addWidget(_btn_donate)
            _don_row.addStretch(1)
            _dlg_lay.addLayout(_don_row, _dlg_lay.rowCount(), 0, 1, max(1, _dlg_lay.columnCount()))
        if dlg.exec() == QDialog.Accepted:
            self.set_catppuccin_accent(str(accent_combo.currentData() or DEFAULT_CATPPUCCIN_ACCENT), persist=True)
            self.set_app_theme(str(theme_combo.currentData() or self.app_theme))
            self.set_app_mode(str(mode_combo.currentData() or "academic"), persist=True, notify=False)
            self.settings.setValue("editor/command", ed_edit.text().strip())
            self.settings.setValue("tex/engine", tex_combo.currentText())
            try:
                import latex as _latex  # noqa: PLC0415
                _latex.reset_latex_engine_cache()
            except Exception:
                import logging as _logging
                _logging.getLogger("lumen.main_window").debug("No se pudo limpiar caché LaTeX", exc_info=True)
            self._refresh_editor_tooltips()
            self.statusBar().showMessage("Ajustes guardados.", 3000)

    def _build_dock(self):
        self.dock = QDockWidget("Panel", self)
        self.dock.setObjectName("sidebarDock")
        self.dock.setFeatures(QDockWidget.DockWidgetClosable)
        # Cabecera horizontal extensible de íconos + espacio libre + botón cerrar
        header = QFrame()
        header.setObjectName("dockHeaderBar")
        header.setFixedHeight(36)
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(6, 0, 6, 0)
        h_lay.setSpacing(4)

        self.dock_tabs_lay = QHBoxLayout()
        self.dock_tabs_lay.setContentsMargins(0, 0, 0, 0)
        self.dock_tabs_lay.setSpacing(3)
        self.dock_btn_group = QButtonGroup(self)
        self.dock_btn_group.setExclusive(True)

        self.dock_actions_lay = QHBoxLayout()
        self.dock_actions_lay.setContentsMargins(0, 0, 0, 0)
        self.dock_actions_lay.setSpacing(3)

        self.dock_close_btn = QToolButton()
        self.dock_close_btn.setObjectName("dockCloseBtn")
        self.dock_close_btn.setText("×")
        self.dock_close_btn.setFixedSize(24, 24)
        self.dock_close_btn.setToolTip("Ocultar panel (F9)")
        self.dock_close_btn.clicked.connect(self.toggle_dock)

        h_lay.addLayout(self.dock_tabs_lay)
        h_lay.addStretch(1)
        h_lay.addLayout(self.dock_actions_lay)
        h_lay.addWidget(self.dock_close_btn, 0, Qt.AlignVCenter)
        self.dock.setTitleBarWidget(header)

        # Contenedor apilado de secciones
        container = QFrame()
        container.setObjectName("dockContainer")
        c_lay = QVBoxLayout(container)
        c_lay.setContentsMargins(0, 0, 0, 0)
        c_lay.setSpacing(0)

        self.dock_stack = QStackedWidget()
        self.dock_stack.setObjectName("dockStack")
        c_lay.addWidget(self.dock_stack, 1)
        self.dock_stack.currentChanged.connect(self._sync_dock_bar_from_stack)
        self._dock_sections: dict[str, dict] = {}
        self._dock_current_key: str | None = None

        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.setIndentation(14)
        self.toc.itemActivated.connect(lambda it, _: self._go_toc(it))
        self.toc.itemClicked.connect(lambda it, _: self._go_toc(it))
        self._add_dock_section("toc", "Contenido", "toc_index.svg", self.toc, tip='Índice del documento')

        self.bm = QListWidget()
        self.bm.setWordWrap(True)
        self.bm.setSpacing(2)
        self.bm.itemActivated.connect(self._go_bookmark)
        self.bm.itemClicked.connect(self._go_bookmark)
        self.bm.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bm.customContextMenuRequested.connect(self._bookmark_menu)
        self._add_dock_section("bookmarks", "Marcadores", "bookmark.svg", self.bm, tip='Marcadores guardados')

        sw = QWidget()
        sl = QVBoxLayout(sw)
        sl.setContentsMargins(8, 8, 8, 8)
        sl.setSpacing(6)
        self.q = QLineEdit(placeholderText="Buscar en el documento…")
        self.q.setClearButtonEnabled(True)
        self.q.returnPressed.connect(self.do_search)
        nav_s = QHBoxLayout()
        nav_s.setSpacing(6)
        b_prev = QPushButton("Anterior")
        b_next = QPushButton("Siguiente")
        b_prev.clicked.connect(self.prev_hit)
        b_next.clicked.connect(self.next_hit)
        nav_s.addWidget(b_prev)
        nav_s.addWidget(b_next)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.setSpacing(2)
        self.results.itemActivated.connect(self._go_hit)
        self.results.itemClicked.connect(self._go_hit)
        sl.addWidget(self.q)
        sl.addLayout(nav_s)
        sl.addWidget(self.results, 1)
        self._add_dock_section("search", "Buscar", "search_library.svg", sw, shortcut="Ctrl+F", tip='Buscar texto en el documento')

        aw = QWidget()
        al = QVBoxLayout(aw)
        al.setContentsMargins(8, 8, 8, 8)
        al.setSpacing(6)
        self.ann_list = QListWidget()
        self.ann_list.setWordWrap(True)
        self.ann_list.setSpacing(2)
        self.ann_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ann_list.itemActivated.connect(self._go_ann)
        self.ann_list.itemClicked.connect(self._go_ann)
        self.ann_list.customContextMenuRequested.connect(self._ann_menu)

        self.ann_filter_color = QComboBox()
        self.ann_filter_color.addItem("Todos los colores", "")
        for name, label in COLOR_NAMES.items():
            self.ann_filter_color.addItem(self._swatch(name), label, name)

        self.ann_filter_kind = QComboBox()
        self.ann_filter_kind.addItem("Todos los tipos", "")
        self.ann_filter_kind.addItem("Resaltados", "highlight")
        self.ann_filter_kind.addItem("Subrayados", "underline")
        self.ann_filter_kind.addItem("Tachados", "strike")
        self.ann_filter_kind.addItem("Solo con nota", "with_note")

        f_row = QHBoxLayout()
        f_row.setSpacing(6)
        f_row.addWidget(self.ann_filter_color, 1)
        f_row.addWidget(self.ann_filter_kind, 1)
        self.ann_filter_color.currentIndexChanged.connect(self._refresh_ann_list)
        self.ann_filter_kind.currentIndexChanged.connect(self._refresh_ann_list)

        b_md = self._bind_icon(QPushButton("Markdown"), "export_file.svg")
        b_md.setToolTip("Exportar anotaciones a Markdown")
        b_md.clicked.connect(lambda: self.export_markdown())

        b_more = QPushButton("Más…")
        b_more.setToolTip("Exportar a JSON, CSV, LaTeX o importar JSON")
        more_exp = QMenu(b_more)
        a_json = self._bind_icon(more_exp.addAction("Exportar a JSON…"), "export_file.svg")
        a_csv = self._bind_icon(more_exp.addAction("Exportar a CSV…"), "export_file.svg")
        a_tex = self._bind_icon(more_exp.addAction("Exportar a LaTeX (.tex)…"), "export_file.svg")
        more_exp.addSeparator()
        a_imp = self._bind_icon(more_exp.addAction("Importar JSON…"), "import_file.svg")
        a_json.triggered.connect(lambda: self.export_json())
        a_csv.triggered.connect(lambda: self.export_csv())
        a_tex.triggered.connect(lambda: self.export_latex())
        a_imp.triggered.connect(self.import_json)
        b_more.setMenu(more_exp)

        exp_row = QHBoxLayout()
        exp_row.setSpacing(6)
        exp_row.addWidget(b_md, 1)
        exp_row.addWidget(b_more)

        b_pdf = self._bind_icon(QPushButton("Guardar PDF anotado"), "export_file.svg")
        b_pdf.setToolTip("Guardar una copia del PDF con las anotaciones integradas")
        b_pdf.clicked.connect(lambda: self.export_pdf())

        al.addLayout(f_row)
        al.addWidget(self.ann_list, 1)
        al.addLayout(exp_row)
        al.addWidget(b_pdf)
        self._add_dock_section("annotations", "Anotaciones", "annotations.svg", aw, shortcut="Ctrl+Shift+A", tip='Resaltados, subrayados y notas')

        self._set_dock_section("toc")

        self.dock.setWidget(container)
        self.dock.setMinimumWidth(220)
        self.dock.setMaximumWidth(360)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock)

    def _dock_tab_icon(self, svg_name: str, theme: str) -> QIcon:
        base = load_icon(svg_name, theme)
        if base.isNull():
            return base
        pal = THEMES.get(theme, THEMES.get("night", {}))
        active_hex = pal.get("text", "#F4F1EA")
        muted_hex = pal.get("text_muted", "#A8A39B")
        pm = base.pixmap(QSize(16, 16))
        if pm.isNull():
            return base
        from PySide6.QtGui import QPainter

        def _tint(color_hex: str) -> QPixmap:
            out = QPixmap(pm.size())
            out.setDevicePixelRatio(pm.devicePixelRatio())
            out.fill(Qt.transparent)
            p = QPainter(out)
            p.drawPixmap(0, 0, pm)
            p.setCompositionMode(QPainter.CompositionMode_SourceIn)
            p.fillRect(out.rect(), QColor(color_hex))
            p.end()
            return out

        icon = QIcon()
        pm_muted = _tint(muted_hex)
        pm_active = _tint(active_hex)
        icon.addPixmap(pm_muted, QIcon.Normal, QIcon.Off)
        icon.addPixmap(pm_active, QIcon.Active, QIcon.Off)
        icon.addPixmap(pm_active, QIcon.Normal, QIcon.On)
        icon.addPixmap(pm_active, QIcon.Active, QIcon.On)
        icon.addPixmap(pm_muted, QIcon.Disabled, QIcon.Off)
        return icon

    def _format_dock_tooltip(self, sec: dict) -> str:
        label = sec.get("label", "")
        if label.endswith(" (vacío)"):
            label = f"{label[:-8]} — vacío"
        sc = sec.get("shortcut", "")
        return f"{label} · {sc}" if sc else label

    def _add_dock_header_action(self, widget: QWidget):
        """Inserta utilidades futuras en el espacio libre de la cabecera del dock."""
        if hasattr(self, "dock_actions_lay"):
            self.dock_actions_lay.addWidget(widget, 0, Qt.AlignVCenter)

    def _sync_dock_bar_from_stack(self, idx: int):
        w = self.dock_stack.widget(idx) if hasattr(self, "dock_stack") else None
        if w is None:
            return
        for key, sec in getattr(self, "_dock_sections", {}).items():
            if sec.get("widget") is w:
                self._dock_current_key = key
                btn = sec.get("btn")
                if btn is not None and not btn.isChecked():
                    btn.blockSignals(True)
                    btn.setChecked(True)
                    btn.blockSignals(False)
                break

    def _add_dock_section(
        self,
        key: str,
        label: str,
        icon_svg: str,
        widget: QWidget,
        shortcut: str = "",
        tip: str = "",
    ):
        theme = getattr(self, "app_theme", "night")
        self.dock_stack.addWidget(widget)

        btn = QToolButton()
        btn.setObjectName("dockTabBtn")
        btn.setCheckable(True)
        btn.setAutoRaise(False)
        btn.setIconSize(QSize(16, 16))
        btn.setFixedSize(32, 31)
        btn.setIcon(self._dock_tab_icon(icon_svg, theme))
        if tip:
            btn.setStatusTip(tip)

        sec = {
            "key": key,
            "label": label,
            "base_label": label,
            "svg": icon_svg,
            "widget": widget,
            "shortcut": shortcut,
            "tip": tip,
            "btn": btn,
        }
        tt = self._format_dock_tooltip(sec)
        btn.setToolTip(tt)
        btn.setAccessibleName(tt)

        self.dock_btn_group.addButton(btn)
        self.dock_tabs_lay.addWidget(btn, 0, Qt.AlignBottom)
        btn.clicked.connect(lambda _checked=False, k=key: self._set_dock_section(k))
        self._dock_sections[key] = sec

    def _set_dock_section(self, key: str):
        sec = self._dock_sections.get(key)
        if not sec:
            return
        self._dock_current_key = key
        self.dock_stack.setCurrentWidget(sec["widget"])
        btn = sec.get("btn")
        if btn is not None:
            btn.blockSignals(True)
            btn.setChecked(True)
            btn.blockSignals(False)
            tt = self._format_dock_tooltip(sec)
            btn.setToolTip(tt)
            btn.setAccessibleName(tt)

    def _set_dock_section_label(self, key: str, label: str):
        sec = self._dock_sections.get(key)
        if not sec:
            return
        sec["label"] = label
        btn = sec.get("btn")
        if btn is not None:
            tt = self._format_dock_tooltip(sec)
            btn.setToolTip(tt)
            btn.setAccessibleName(tt)

    # --- modos ---
    def show_library(self):
        self.close_book()
        self.library.refresh()
        self.stack.setCurrentWidget(self.library)
        self.dock.hide()
        self.status.setText("")
        self.setWindowTitle(APP)
        self._sync_mode_bars()

    def toggle_dock(self):
        if self.doc:
            new_vis = not self.dock.isVisible()
            self.dock.setVisible(new_vis)
            self._dock_pref = new_vis

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            if self.doc:
                self.tb.show()
                self.dock.setVisible(self._dock_pref)
            self._sync_mode_bars(fullscreen=False)
        else:
            if self.doc:
                self._dock_pref = self.dock.isVisible()
            self.showFullScreen()
            self.tb.hide()
            self.dock.hide()
            self._sync_mode_bars(fullscreen=True)

    def on_escape(self):
        if self.bar.isVisible() or self.view.has_selection():
            self.bar.hide()
            self.view.clear_selection()
            return
        if self.isFullScreen():
            self.toggle_fullscreen()
        elif self.doc:
            self.show_library()

    # --- agregar libros ---
    @staticmethod
    def _extract_text_meta(path: Path) -> tuple[str, str]:
        """Extrae título y autor aproximados de un archivo .tex sin PyMuPDF."""
        try:
            raw = path.read_bytes()[:65536]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("latin-1", errors="replace")
        except Exception:
            return path.stem, ""

        if path.suffix.lower() != ".tex":
            return path.stem, ""

        # Quitar comentarios % respetando \% escapado y \\ antes de %
        clean_lines = []
        for line in text.splitlines():
            clean_lines.append(re.sub(r"(?<!\\)((?:\\\\)*)%.*", r"\1", line))
        clean = "\n".join(clean_lines)

        def grab_cmd(cmd: str) -> str:
            m = re.search(rf"\\{cmd}\s*(?:\[[^\]]*\])?\s*\{{", clean)
            if not m:
                return ""
            i = m.end()
            depth = 1
            while i < len(clean) and depth > 0:
                ch = clean[i]
                if ch == "\\":
                    i += 2
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                i += 1
            if depth != 0:
                return ""
            val = clean[m.end():i - 1]
            val = re.sub(r"\\and\b", ", ", val)
            val = re.sub(r"\\(?:thanks|footnote)\s*\{[^{}]*\}", "", val)
            val = re.sub(r"\\\\", " ", val)
            # Desenvolver comandos de estilo simples como \textbf{...}
            for _ in range(3):
                nxt = re.sub(r"\\[a-zA-Z]+\*?\s*\{([^{}]*)\}", r"\1", val)
                if nxt == val:
                    break
                val = nxt
            val = val.replace(r"\%", "%").replace(r"\&", "&").replace(r"\_", "_")
            val = re.sub(r"\s+", " ", val)
            val = re.sub(r"\s+,", ",", val).strip(" ,")
            return val

        title = grab_cmd("title") or path.stem
        author = grab_cmd("author")
        return title, author

    def add_paths(self, paths, on_done=None, *, remember_folders: bool = True,
                  report_missing: bool = True):
        """Escanea archivos/carpetas y verifica cambios incrementalmente en
        segundo plano (size/mtime antes de abrir PDFs o calcular SHA-256),
        sin bloquear la interfaz.

        on_done, si se da, se llama (sin argumentos) cuando el escaneo y la
        actualización de la biblioteca terminan."""
        path_list = [str(p) for p in paths if p]
        if not path_list:
            if on_done:
                on_done()
            return 0

        from workers import scan_and_add_paths_bg  # noqa: PLC0415

        self._run_bg(
            "Escaneando y verificando archivos",
            lambda emit_cb, cancel_cb: scan_and_add_paths_bg(
                path_list, emit_cb, cancel_cb,
                remember_folders=remember_folders,
                report_missing=report_missing,
            ),
            lambda result: self._on_add_paths_done(result, on_done),
        )
        return len(path_list)

    def _on_add_paths_done(self, result: dict, on_done=None):
        relink_candidates = result["relink_candidates"]
        new_paths = list(result["new_paths"])
        modified_paths = list(result.get("modified_paths") or [])
        unchanged = int(result.get("unchanged") or 0)
        missing_paths = list(result.get("missing_paths") or [])
        unavailable = list(result.get("unavailable_folders") or [])
        unreadable = int(result.get("unreadable") or 0)
        added = result["added"]
        relocated = 0
        relinked_old: set[str] = set()
        if relink_candidates:
            n_cand = len(relink_candidates)
            resp = QMessageBox.question(
                self, APP,
                f"Se encontró {n_cand} archivo(s) con el mismo hash SHA-256 que entrada(s) "
                f"marcadas como no encontradas.\n\n¿Reubicarlas conservando progreso, marcadores "
                f"y anotaciones?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            for cand in relink_candidates:
                old_p, new_p, digest, title, author = cand[:5]
                fsize = cand[5] if len(cand) > 5 else -1
                fmtime = cand[6] if len(cand) > 6 else 0.0
                if resp == QMessageBox.Yes:
                    try:
                        self.store.relocate_book(old_p, new_p, digest)
                        relocated += 1
                        relinked_old.add(old_p)
                    except ValueError:
                        self.store.upsert(new_p, title, author, content_hash=digest)
                        new_paths.append(new_p)
                        added += 1
                else:
                    self.store.upsert(new_p, title, author, content_hash=digest)
                    new_paths.append(new_p)
                    added += 1
                if fsize >= 0:
                    self.store.set_file_stat(new_p, fsize, fmtime)

        if added or relocated:
            self.library.rebuild_filters()
            self.library.refresh()

        remaining_missing = [p for p in missing_paths if p not in relinked_old]
        parts = []
        if added:
            parts.append(f"{added} agregado(s)")
        if modified_paths:
            parts.append(f"{len(modified_paths)} modificado(s)")
        if relocated:
            parts.append(f"{relocated} reubicado(s)")
        if unchanged:
            parts.append(f"{unchanged} sin cambios")
        if result["skipped_dup"]:
            parts.append(f"{result['skipped_dup']} duplicado(s) omitido(s)")
        if remaining_missing:
            parts.append(f"{len(remaining_missing)} no encontrado(s) en disco")
        if unreadable:
            parts.append(f"{unreadable} ilegible(s)")
        if unavailable:
            parts.append(f"{len(unavailable)} carpeta(s) no accesible(s)")
        if result.get("cancelled"):
            parts.append("escaneo cancelado")
        if not parts:
            parts.append("No se encontraron archivos nuevos para agregar")
        self.statusBar().showMessage(" · ".join(parts), 7000)

        index_targets = list(dict.fromkeys(new_paths + modified_paths))
        if index_targets:
            if modified_paths:
                from workers import index_books_bg  # noqa: PLC0415

                db_path = str(DATA / "library.db")
                use_fts = self.store.fts
                rehash_set = set(modified_paths)
                self._run_bg(
                    "Indexando biblioteca",
                    lambda emit_cb, cancel_cb: index_books_bg(
                        db_path, use_fts, index_targets, emit_cb, cancel_cb,
                        rehash_paths=rehash_set,
                    ),
                    lambda count: self.statusBar().showMessage(f"{count} libro(s) indexado(s)", 5000),
                )
            else:
                self._index_paths_in_background(new_paths)
        if on_done:
            on_done()

    def _index_paths_in_background(self, paths: list[str]):
        db_path = str(DATA / "library.db")
        use_fts = self.store.fts

        def task(emit_cb, cancel_cb):
            return index_books_bg(db_path, use_fts, paths, emit_cb, cancel_cb)

        def done(count):
            self.statusBar().showMessage(f"Indexado para búsqueda: {count} libro(s)", 5000)
            self.library.refresh()

        self._run_bg("Indexando libros nuevos", task, done)

    def add_files_dialog(self):
        flt = "Documentos (" + " ".join("*" + e for e in sorted(EXTS)) + ")"
        files, _ = QFileDialog.getOpenFileNames(self, "Agregar archivos", str(Path.home()), flt)
        if files:
            self.add_paths(files)

    def add_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Agregar carpeta", str(Path.home()))
        if d:
            self.add_paths([d])

    def sync_folders(self):
        """Revisa incrementalmente todas las carpetas importadas previamente."""
        folders = self.store.watched_folders()
        if not folders:
            self.statusBar().showMessage(
                "Aún no hay carpetas guardadas; usa «Agregar carpeta…» primero", 5000
            )
            return
        self.add_paths(folders, remember_folders=False, report_missing=True)

    def open_file_dialog(self):
        flt = "Documentos (" + " ".join("*" + e for e in sorted(EXTS)) + ")"
        f, _ = QFileDialog.getOpenFileName(self, "Abrir", str(Path.home()), flt)
        if f:
            self.open_path(f)

    def open_path(self, path):
        path = str(Path(path).resolve())
        if self.store.get(path):
            self.open_book(path)
            return

        def after_add():
            if self.store.get(path):
                self.open_book(path)
                return
            digest = compute_file_hash(path)
            matches = self.store.find_by_hash(digest) if digest else []
            alive = [m["path"] for m in matches if Path(m["path"]).exists()]
            if alive:
                self.open_book(alive[0])
            else:
                QMessageBox.warning(self, APP, f"No se pudo registrar ni abrir el archivo:\n{path}")

        self.add_paths([path], on_done=after_add)

    def show_global_search(self):
        dlg = GlobalSearchDialog(self, self.store)
        dlg.navigate.connect(self.open_book_at)
        dlg.exec()

    def _run_bg(self, title: str, fn, on_ok, indeterminate: bool = False):
        """Encola una tarea pesada. Si ya hay una corriendo, espera su turno en
        vez de sobreescribir self._active_worker (eso perdía la referencia al
        worker en curso y podía dejar dos diálogos de progreso compitiendo)."""
        was_busy = self._active_worker is not None
        self._bg_queue.append((title, fn, on_ok, indeterminate))
        if was_busy:
            self.statusBar().showMessage(
                f"«{title}» se encoló; empezará al terminar la tarea actual", 4000)
        self._pump_bg_queue()

    def _pump_bg_queue(self):
        if self._active_worker is not None or not self._bg_queue:
            return
        title, fn, on_ok, indeterminate = self._bg_queue.pop(0)

        dlg = QProgressDialog("Preparando…", "Cancelar", 0, 0 if indeterminate else 100, self)
        dlg.setWindowTitle(title)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)

        worker = TaskWorker(fn, self)
        self._active_worker = worker
        cleaned = {"done": False}

        def _on_progress(cur, tot, msg):
            if tot > 0:
                dlg.setMaximum(tot)
                dlg.setValue(cur)
            dlg.setLabelText(msg)

        def _cleanup():
            if cleaned["done"]:
                return
            cleaned["done"] = True
            dlg.blockSignals(True)
            dlg.close()
            dlg.deleteLater()
            worker.deleteLater()
            self._active_worker = None
            # Diferido: deja que termine el handler actual antes de arrancar
            # la siguiente tarea encolada (evita reentradas raras).
            QTimer.singleShot(0, self._pump_bg_queue)

        dlg.canceled.connect(lambda: (worker.cancel(), dlg.setLabelText("Cancelando…")))
        worker.progress.connect(_on_progress)
        worker.finished_ok.connect(lambda res: (_cleanup(), on_ok(res)))
        worker.failed.connect(lambda err: (_cleanup(), QMessageBox.warning(self, APP, err)))
        worker.finished.connect(_cleanup)
        worker.start()

    def reindex_library(self):
        paths = self.store.paths_needing_reindex()
        if not paths:
            self.statusBar().showMessage("Todo el texto ya está indexado", 4000)
            return
        db_path = str(DATA / "library.db")
        use_fts = self.store.fts

        def task(emit_cb, cancel_cb):
            return index_books_bg(db_path, use_fts, paths, emit_cb, cancel_cb)

        def done(count):
            self.statusBar().showMessage(f"{count} libro(s) indexado(s)", 5000)

        self._run_bg("Indexando biblioteca", task, done)

    def export_library_bib(self):
        rows = self.library.visible_rows()
        if not rows:
            self.statusBar().showMessage("No hay libros en la vista actual para exportar", 4000)
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Exportar referencias BibTeX", str(Path.home() / "referencias.bib"), "BibTeX (*.bib)"
        )
        if not dest:
            return
        entries = [
            format_bibtex(
                r["title"], r["author"] or "", r["year"] or "",
                r["identifier"] or "", r["bibkey"] or "", venue=r["venue"] or "",
            )
            for r in rows
        ]
        try:
            Path(dest).write_text("\n\n".join(entries) + "\n", encoding="utf-8")
        except OSError as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el archivo .bib:\n{ex}")
            return
        self.statusBar().showMessage(f"{len(entries)} referencia(s) exportada(s) a {dest}", 6000)

    def _open_from_detail(self, target_path: str):
        """Abre un PDF hermano (registrándolo si falta) o redirige .tex al editor."""
        resolved = str(Path(target_path).resolve())
        if Path(resolved).suffix.lower() in TEXT_EXTS:
            self.open_in_editor(resolved)
            return
        if self.store.get(resolved):
            self.open_book(resolved)
            return

        def after_add():
            if self.store.get(resolved):
                self.open_book(resolved)
                return
            digest = compute_file_hash(resolved)
            matches = self.store.find_by_hash(digest) if digest else []
            alive = [m["path"] for m in matches if Path(m["path"]).exists()]
            if alive:
                self.open_book(alive[0])
            else:
                QMessageBox.warning(self, APP, f"No se pudo registrar ni abrir el archivo:\n{resolved}")

        self.add_paths([resolved], on_done=after_add)

    def show_detail(self, path: str):
        dlg = BookDetailDialog(self, self.store, path)
        dlg.setWindowModality(Qt.WindowModal)

        def _open_editor_from_dlg(target=None):
            dlg.accept()
            QTimer.singleShot(0, lambda t=target: self.open_in_editor(t))

        def _open_from_dlg(target):
            if Path(str(target)).suffix.lower() in TEXT_EXTS:
                _open_editor_from_dlg(target)
                return
            self._open_from_detail(target)

        dlg.readRequested.connect(_open_from_dlg)
        if hasattr(dlg, "openEditorRequested"):
            dlg.openEditorRequested.connect(_open_editor_from_dlg)
        if hasattr(dlg, "compileRequested"):
            dlg.compileRequested.connect(self.compile_tex_dialog)
        if hasattr(dlg, "ocrRequested"):
            def _ocr_from_dlg(target):
                dlg.accept()
                QTimer.singleShot(0, lambda t=target: self.run_ocr_path(t))
            dlg.ocrRequested.connect(_ocr_from_dlg)
        dlg.exec()
        self.library.rebuild_filters()
        self.library.refresh()

    def edit_current_metadata(self):
        if not self.path:
            return
        dlg = BookDetailDialog(self, self.store, self.path)
        dlg.b_read.setText("Seguir leyendo")
        dlg.readRequested.connect(lambda _p: None)
        if hasattr(dlg, "ocrRequested"):
            def _ocr_from_dlg(target):
                dlg.accept()
                QTimer.singleShot(0, lambda t=target: self.run_ocr_path(t))
            dlg.ocrRequested.connect(_ocr_from_dlg)
        dlg.exec()
        row = self.store.get(self.path)
        if row:
            self.setWindowTitle(f"{row['title']} — {APP}")
        self.library.rebuild_filters()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # --- abrir y cerrar ---
    def open_book(self, path: str):
        if Path(path).suffix.lower() in TEXT_EXTS:
            self.show_detail(path)
            return
        from pdf_engine import drain_mupdf_warnings, reset_mupdf_warnings, silence_mupdf_console
        from pdf_health import classify_pdf_health, health_message, repair_hint

        pw = ""
        doc = None
        pw_failed = False
        silence_mupdf_console()
        reset_mupdf_warnings()
        try:
            doc = pymupdf.open(path)
            if doc.needs_pass:
                pw, ok = QInputDialog.getText(self, "Documento protegido", "Contraseña:",
                                              QLineEdit.Password)
                if not ok or not doc.authenticate(pw):
                    pw_failed = True
                    raise ValueError("Contraseña incorrecta.")
            if doc.page_count == 0:
                raise ValueError("El documento no tiene páginas.")
        except Exception as ex:
            if doc is not None:
                doc.close()
            raw_warns = drain_mupdf_warnings()
            msg = f"No se pudo abrir el archivo:\n{ex}"
            if not pw_failed and self.store.get(path) is not None:
                h_status, h_detail = classify_pdf_health(raw_warns, open_error=str(ex))
                if h_status:
                    self.store.set_health(path, h_status, h_detail)
                    self.library.refresh(reload_fs=False)
                if h_status == "severe":
                    msg += f"\n\n{repair_hint('severe', path)}"
            QMessageBox.warning(self, APP, msg)
            return
        raw_warns = drain_mupdf_warnings()
        row = self.store.get(path)
        if row is None:
            doc.close()
            QMessageBox.warning(self, APP, f"No se encontró el libro en la biblioteca:\n{path}")
            return
        row_keys = set(row.keys())
        stored_status = (row["health_status"] if "health_status" in row_keys else "") or ""
        open_status, open_detail = classify_pdf_health(raw_warns)
        eff_status = stored_status
        eff_detail = (row["health_detail"] if "health_detail" in row_keys else "") or ""
        if open_status == "severe":
            self.store.set_health(path, open_status, open_detail)
            eff_status, eff_detail = open_status, open_detail
            self.library.refresh(reload_fs=False)
        elif open_status == "minor" and not stored_status:
            self.store.set_health(path, open_status, open_detail)
            eff_status, eff_detail = open_status, open_detail
        stored_text_status = (row["text_status"] if "text_status" in row_keys else "") or ""
        text_status = stored_text_status
        if not text_status and doc.is_pdf and not pw:
            from pdf_engine import probe_text_layer

            probe = probe_text_layer(doc, budget_s=0.25)
            drain_mupdf_warnings()
            text_status = probe["text_status"]
            if text_status:
                self.store.set_text_status(path, text_status)
        self.close_book()
        self.doc, self.path = doc, path
        self._pw = pw
        self.store.touch(path)
        self.view.fontsize = row["fontsize"]
        self.setWindowTitle(f"{row['title']} — {APP}")
        self.stack.setCurrentWidget(self.view)
        self._sync_mode_bars()
        if not self.isFullScreen():
            self.dock.setVisible(self._dock_pref)
        self.results.clear()
        self.hit_list = []
        self._hit_idx = -1
        expected_doc = doc
        if eff_status == "severe":
            self.statusBar().showMessage(
                health_message("severe", eff_detail) + " (revisa Detalles para más información)",
                10000,
            )
        elif text_status == "image_only" and doc.is_pdf:
            self.statusBar().showMessage(
                "Este PDF parece contener solo imágenes (sin capa de texto). "
                "Pulsa Ctrl+Shift+O para aplicar OCR con Tesseract.",
                10000,
            )
        QTimer.singleShot(0, lambda p=row["progress"], d=expected_doc: self._finish_open(p, d))
        self.view.setFocus()

    def _finish_open(self, progress: float, expected_doc=None):
        if not self.doc or (expected_doc is not None and self.doc is not expected_doc):
            return
        self.view.set_document(self.doc, self._pw)
        n = self.view.n
        self.spin.setMaximum(n)
        self.total_lbl.setText(f"/ {n}")
        if self._pending_page is not None:
            self.view.go_to(self._pending_page)
            self._pending_page = None
        elif self._pending_frac is not None:
            self.view.go_to(round(self._pending_frac * max(0, n - 1)))
            self._pending_frac = None
        else:
            self.view.go_to(round(progress * (n - 1)))
        self._rebuild_toc()
        self._reload_bookmarks()
        self._reload_annots()
        self._on_page(self.view.current_page())
        self._sync_reader_toolbar_actions()

    def present_current_pdf(self):
        if not self.doc or not self.path:
            self.statusBar().showMessage("Abre un documento para iniciar el modo presentación", 3500)
            QMessageBox.information(
                self, APP,
                "Primero abre un documento en «Lector y notas» para iniciar el modo presentación.",
            )
            return
        win = self._presentation_win
        if win is not None:
            try:
                if win.isVisible():
                    win.raise_()
                    win.activateWindow()
                    return
            except RuntimeError:
                pass
            self._presentation_win = None
        try:
            from ui.presentation import PresentationWindow
            win = PresentationWindow(
                self.path,
                start_page=self.view.current_page(),
                password=self._pw or "",
                parent=self,
            )
            self._presentation_win = win
            win.finished.connect(self._on_presentation_finished)
            win.start()
        except Exception as ex:
            self._presentation_win = None
            QMessageBox.warning(self, APP, f"No se pudo iniciar el modo presentación:\n{ex}")
            return

    def _on_presentation_finished(self, last_page: int):
        win = self._presentation_win
        self._presentation_win = None
        if win is not None:
            win.deleteLater()
        if self.doc is not None and self.view.n > 0 and isinstance(last_page, int):
            if 0 <= last_page < self.view.n:
                self.view.go_to(last_page)
        self.raise_()
        self.activateWindow()
        if self.stack.currentWidget() is self.view:
            self.view.setFocus()

    def close_book(self):
        self._search_seq += 1
        self.save_timer.stop()
        pres = self._presentation_win
        if pres is not None:
            self._presentation_win = None
            pres.close()
        if self.doc is not None:
            self._save_progress()
            self.doc.close()
        self.doc, self.path = None, None
        self._pw = ""
        self._ann_undo.clear()
        self._ann_redo.clear()
        self._nav_back.clear()
        self._nav_fwd.clear()
        self._hit_idx = -1
        self.hit_list = []
        self.anns = []
        self._bar_ann = None
        if hasattr(self, "bar"):
            self.bar.hide()
        self.view.hits.clear()
        self.view.clear()
        self._sync_reader_toolbar_actions()

    def closeEvent(self, e):
        _ed = getattr(self, "_editor_win", None)
        if _ed is not None and _ed.isVisible() and not _ed.close():
            e.ignore()
            return
        if self.doc and not self.isFullScreen():
            self._dock_pref = self.dock.isVisible()
        if not self.isFullScreen():
            self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/state", self.saveState())
        self.settings.setValue("library/splitter", self.library.split.saveState())
        self.settings.setValue("reader/dock_visible", self._dock_pref)
        self.settings.setValue("reader/double_page", self.view.double_page)
        self.settings.setValue("reader/cover_offset", self.view.cover_offset)
        self.settings.setValue("reader/fit_mode", self.view.fit_mode)
        self.settings.setValue("library/sidebar_visible", self.library.is_sidebar_visible())
        self.settings.sync()
        self._bg_queue.clear()
        worker = self._active_worker
        self._active_worker = None
        if worker is not None:
            try:
                worker.cancel()
            except Exception:
                pass
            try:
                if worker.isRunning() and not worker.wait(2500):
                    worker.setParent(None)
                    _retire_bg_worker(worker)
            except RuntimeError:
                pass
        self.close_book()
        self.view.shutdown()
        super().closeEvent(e)

    # --- progreso ---
    def _frac(self) -> float:
        n = self.view.n
        return self.view.current_page() / (n - 1) if n > 1 else 0.0

    def _on_page(self, p: int):
        n = self.view.n
        if n <= 0:
            return
        self.spin.blockSignals(True)
        self.spin.setValue(p + 1)
        self.spin.blockSignals(False)
        self.status.setText(f"Página {p + 1} de {n}  ·  {int(self._frac() * 100)} %   ")
        self.save_timer.start()

    def _save_progress(self):
        if self.path and self.doc and self.view.n:
            self.store.set_progress(self.path, self._frac())

    # --- índice ---
    def _rebuild_toc(self):
        self.toc.clear()
        try:
            entries = self.doc.get_toc()
        except Exception:
            entries = []
        stack: list[tuple[int, QTreeWidgetItem]] = []
        for lvl, title, page in entries:
            it = QTreeWidgetItem([title.strip() or "(sin título)"])
            it.setData(0, Qt.UserRole, page - 1)
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            (stack[-1][1].addChild(it) if stack else self.toc.addTopLevelItem(it))
            stack.append((lvl, it))
        self.toc.expandToDepth(0)
        self._set_dock_section_label("toc", "Contenido" if entries else "Contenido (vacío)")

    def _go_toc(self, it):
        page = it.data(0, Qt.UserRole)
        if page is not None and page >= 0:
            self._record_jump(self.view.current_page(), page)
            self.view.go_to(page)
            self.view.setFocus()

    def _go_bookmark(self, it):
        _, frac = it.data(Qt.UserRole)
        target = round(frac * (self.view.n - 1))
        self._record_jump(self.view.current_page(), target)
        self.view.go_to(target)
        self.view.setFocus()

    def add_bookmark(self):
        if not self.doc:
            return
        p = self.view.current_page()
        try:
            snippet = " ".join(self.doc.load_page(p).get_text("text").split())[:60]
        except Exception:
            snippet = ""
        label = f"{int(self._frac() * 100)} %  ·  pág. {p + 1}" + (f"  —  {snippet}" if snippet else "")
        self.store.add_bookmark(self.path, self._frac(), label)
        self._reload_bookmarks()
        self._set_dock_section("bookmarks")
        self.dock.show()
        self.statusBar().showMessage("Marcador añadido", 3000)

    def _reload_bookmarks(self):
        self.bm.clear()
        for r in self.store.bookmarks(self.path):
            it = QListWidgetItem(r["label"])
            it.setData(Qt.UserRole, (r["id"], r["frac"]))
            self.bm.addItem(it)

    def _bookmark_menu(self, pos):
        it = self.bm.itemAt(pos)
        if not it:
            return
        bid, _ = it.data(Qt.UserRole)
        m = QMenu(self)
        if m.addAction("Eliminar marcador") == m.exec(self.bm.mapToGlobal(pos)):
            self.store.del_bookmark(bid)
            self._reload_bookmarks()

    # --- búsqueda ---
    def focus_search(self):
        if not self.doc:
            return
        self.dock.show()
        self._set_dock_section("search")
        self.q.setFocus()
        self.q.selectAll()

    def do_search(self):
        self._search_seq += 1
        seq = self._search_seq
        doc = self.doc
        text = self.q.text().strip()
        self.results.clear()
        self.view.hits.clear()
        self.view.current_hit = None
        self.hit_list = []
        self._hit_idx = -1
        if not doc or len(text) < 2:
            self.view.viewport().update()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        aborted = False
        try:
            for i in range(self.view.n):
                if self.doc is not doc or self._search_seq != seq:
                    aborted = True
                    return
                page = doc.load_page(i)
                rects = page.search_for(text)
                if rects:
                    self.view.hits[i] = rects
                    for k, r in enumerate(rects):
                        try:
                            ctx = page.get_textbox(pymupdf.Rect(r.x0 - 90, r.y0 - 2, r.x1 + 90, r.y1 + 2))
                            ctx = " ".join(ctx.split())
                        except Exception:
                            ctx = text
                        it = QListWidgetItem(f"p. {i + 1} — {ctx}")
                        it.setData(Qt.UserRole, (i, k))
                        self.results.addItem(it)
                        self.hit_list.append((i, k))
                        if len(self.hit_list) >= 800:
                            break
                if i % 25 == 0:
                    QApplication.processEvents()
                    if self.doc is not doc or self._search_seq != seq:
                        aborted = True
                        return
                if len(self.hit_list) >= 800:
                    break
        finally:
            QApplication.restoreOverrideCursor()
        if aborted or self.doc is not doc or self._search_seq != seq:
            return
        n = len(self.hit_list)
        self.statusBar().showMessage(f"{n} resultado(s)" if n else "Sin resultados", 4000)
        self.view.viewport().update()
        if n:
            self.results.setCurrentRow(0)
            self._go_hit(self.results.item(0))

    def _go_hit(self, it):
        if not it:
            return
        i, k = it.data(Qt.UserRole)
        self._hit_idx = self.results.row(it)
        self._record_jump(self.view.current_page(), i)
        self.view.current_hit = (i, k)
        self.view.go_to_rect(i, self.view.hits[i][k])

    def _record_jump(self, from_page: int, to_page: int):
        if self._nav_jumping or from_page == to_page:
            return
        if not self._nav_back or self._nav_back[-1] != from_page:
            self._nav_back.append(from_page)
            if len(self._nav_back) > 50:
                self._nav_back.pop(0)
        self._nav_fwd.clear()

    def nav_back(self):
        if not self.doc or not self._nav_back:
            return
        self._nav_jumping = True
        try:
            self._nav_fwd.append(self.view.current_page())
            self.view.go_to(self._nav_back.pop())
        finally:
            self._nav_jumping = False

    def nav_forward(self):
        if not self.doc or not self._nav_fwd:
            return
        self._nav_jumping = True
        try:
            self._nav_back.append(self.view.current_page())
            self.view.go_to(self._nav_fwd.pop())
        finally:
            self._nav_jumping = False

    def next_hit(self):
        if not self.hit_list:
            return
        self._hit_idx = (self._hit_idx + 1) % len(self.hit_list)
        self.results.setCurrentRow(self._hit_idx)
        self._go_hit(self.results.item(self._hit_idx))

    def prev_hit(self):
        if not self.hit_list:
            return
        self._hit_idx = (self._hit_idx - 1) % len(self.hit_list)
        self.results.setCurrentRow(self._hit_idx)
        self._go_hit(self.results.item(self._hit_idx))

    # --- anotaciones ---
    def _build_annot_ui(self):
        self.bar = AnnotBar(self.view.viewport())
        self.view.selectionFinished.connect(lambda pos: self._show_bar(None, pos))
        self.view.annotationClicked.connect(self._show_bar)
        self.view.barHide.connect(self.bar.hide)
        self.view.undoRequested.connect(self.undo_annotation)
        self.bar.defineClicked.connect(self._define_bar_text)
        self.view.redoRequested.connect(self.redo_annotation)
        self.view.verticalScrollBar().valueChanged.connect(lambda _: self.bar.hide())
        self.bar.colorPicked.connect(self._bar_color)
        self.bar.kindPicked.connect(self._bar_kind)
        self.bar.noteClicked.connect(self._bar_note)
        self.bar.copyClicked.connect(self._bar_copy)
        self.bar.deleteClicked.connect(self._bar_delete)

        # Ctrl+Z / Ctrl+Shift+Z también desde el panel de anotaciones sin interferir con campos de texto
        a_undo = QAction("Deshacer anotación", self.ann_list)
        a_undo.setShortcut(QKeySequence.Undo)
        a_undo.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a_undo.triggered.connect(self.undo_annotation)
        self.ann_list.addAction(a_undo)

        a_redo = QAction("Rehacer anotación", self.ann_list)
        a_redo.setShortcut(QKeySequence.Redo)
        a_redo.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a_redo.triggered.connect(self.redo_annotation)
        self.ann_list.addAction(a_redo)

    def _default_color(self) -> str:
        c = self.settings.value("ann_color", "yellow")
        return c if c in COLORS else "yellow"

    def _default_ann_kind(self) -> str:
        k = self.settings.value("ann_kind", "highlight")
        return k if k in ("highlight", "underline") else "highlight"

    def _swatch(self, color: str) -> QIcon:
        pm = QPixmap(14, 14)
        pm.fill(QColor(*COLORS.get(color, COLORS["yellow"])))
        return QIcon(pm)

    def _show_bar(self, ann, pos):
        self._bar_ann = ann
        kind = ann.kind if ann is not None else self._default_ann_kind()
        self.bar.show_at(pos, ann is not None, active_kind=kind)

    def _define_bar_text(self):
        """Abre el diccionario offline con el texto seleccionado o anotado."""
        term = ""
        bar_ann = getattr(self, "_bar_ann", None)
        if bar_ann is not None:
            for attr in ("text", "quote"):
                val = getattr(bar_ann, attr, "")
                if isinstance(val, str) and val.strip():
                    term = val.strip()
                    break
        else:
            term = (getattr(self.view, "sel_text", "") or "").strip()
        self.open_dictionary_dialog(initial_term=term, book_path=str(self.path or ""))

    def _reload_annots(self):
        self.anns = []
        self.ann_list.clear()
        if not (self.doc and self.path):
            self.view.set_annotations([])
            return
        reflow = self.doc.is_reflowable
        for r in self.store.anns(self.path):
            a = Ann(r["id"], r["kind"], r["color"], r["text"] or "", r["note"] or "",
                    r["frac"] or 0.0, r["fontsize"] or 0.0, spans_from_json(r["rects"]))
            if reflow and abs(a.fontsize - self.view.fontsize) > 0.01:
                new = self.view.reanchor(a)
                a.spans = new or {}
                if new:
                    a.fontsize = self.view.fontsize
                    self.store.update_ann(a.id, rects=spans_to_json(new), fontsize=a.fontsize)
            self.anns.append(a)
        self.view.set_annotations(self.anns)
        self._refresh_ann_list()

    def _refresh_ann_list(self):
        self.ann_list.clear()
        col_f = self.ann_filter_color.currentData() if hasattr(self, "ann_filter_color") else ""
        kind_f = self.ann_filter_kind.currentData() if hasattr(self, "ann_filter_kind") else ""

        shown = 0
        for a in self.anns:
            if col_f and a.color != col_f:
                continue
            if kind_f == "with_note" and not a.note:
                continue
            if kind_f and kind_f != "with_note" and a.kind != kind_f:
                continue

            head = f"p. {min(a.spans) + 1}" if a.spans else "(no localizada)"
            txt = a.text if len(a.text) <= 110 else a.text[:107] + "…"
            label = f"{head} · {txt}" + (f"\n✎ {a.note}" if a.note else "")
            it = QListWidgetItem(self._swatch(a.color), label)
            it.setData(Qt.UserRole, a.id)
            self.ann_list.addItem(it)
            shown += 1

        total = len(self.anns)
        tab_lbl = f"Anotaciones ({shown}/{total})" if (col_f or kind_f) else (
            f"Anotaciones ({total})" if total else "Anotaciones"
        )
        self._set_dock_section_label("annotations", tab_lbl)

    def _push_undo(self, entry: dict):
        self._ann_undo.append(entry)
        if len(self._ann_undo) > 100:
            self._ann_undo.pop(0)
        self._ann_redo.clear()

    def undo_annotation(self):
        if not self.doc or not self._ann_undo:
            return
        entry = self._ann_undo.pop()
        op = entry["op"]
        if op == "create":
            self.store.del_ann(entry["ann"]["id"])
            msg = "Deshacer: anotación revertida"
        elif op == "delete":
            self.store.restore_ann(entry["ann"])
            msg = "Deshacer: anotación restaurada"
        elif op == "update":
            self.store.restore_ann(entry["before"])
            msg = "Deshacer: cambio revertido"
        else:
            return
        self._ann_redo.append(entry)
        self.bar.hide()
        self._reload_annots()
        self.statusBar().showMessage(msg, 3000)

    def redo_annotation(self):
        if not self.doc or not self._ann_redo:
            return
        entry = self._ann_redo.pop()
        op = entry["op"]
        if op == "create":
            self.store.restore_ann(entry["ann"])
            msg = "Rehacer: anotación aplicada"
        elif op == "delete":
            self.store.del_ann(entry["ann"]["id"])
            msg = "Rehacer: anotación eliminada"
        elif op == "update":
            self.store.restore_ann(entry["after"])
            msg = "Rehacer: cambio aplicado"
        else:
            return
        self._ann_undo.append(entry)
        self.bar.hide()
        self._reload_annots()
        self.statusBar().showMessage(msg, 3000)

    def _create_ann(self, kind: str, color: str, note: str = ""):
        v = self.view
        if not v.sel_spans:
            return
        frac = min(v.sel_spans) / (v.n - 1) if v.n > 1 else 0.0
        aid = self.store.add_ann(self.path, kind, color, v.sel_text, note, frac, v.fontsize, v.sel_spans)
        snap = self.store.get_ann(aid)
        if snap:
            self._push_undo({"op": "create", "ann": snap})
        v.clear_selection()
        self.bar.hide()
        self._reload_annots()
        self.view.setFocus()

    def _update_ann(self, a: Ann, **kw):
        before = self.store.get_ann(a.id)
        self.store.update_ann(a.id, **kw)
        after = self.store.get_ann(a.id)
        if before and after and before != after:
            self._push_undo({"op": "update", "before": before, "after": after})
        self.bar.hide()
        self._reload_annots()
        self.view.setFocus()

    def _delete_ann(self, a: Ann):
        before = self.store.get_ann(a.id)
        self.store.del_ann(a.id)
        if before:
            self._push_undo({"op": "delete", "ann": before})
        self.bar.hide()
        self._reload_annots()
        self.view.setFocus()

    def _bar_color(self, color: str):
        self.settings.setValue("ann_color", color)
        if self._bar_ann:
            self._update_ann(self._bar_ann, color=color)
        else:
            self._create_ann(self._default_ann_kind(), color)

    def _bar_kind(self, kind: str):
        if kind in ("highlight", "underline"):
            self.settings.setValue("ann_kind", kind)
        if self._bar_ann:
            self._update_ann(self._bar_ann, kind=kind)
        else:
            self._create_ann(kind, self._default_color())

    def _bar_note(self):
        a = self._bar_ann
        quote = a.text if a else self.view.sel_text
        dlg = NoteDialog(self, quote, a.note if a else "")
        self.bar.hide()
        if dlg.exec() != QDialog.Accepted:
            return
        note = dlg.text()
        if a:
            self._update_ann(a, note=note)
        elif note:
            self._create_ann(self._default_ann_kind(), self._default_color(), note)

    def _bar_copy(self):
        text = self._bar_ann.text if self._bar_ann else self.view.sel_text
        QApplication.clipboard().setText(text)
        self.bar.hide()
        self.statusBar().showMessage("Texto copiado", 2500)

    def _bar_delete(self):
        if self._bar_ann:
            self._delete_ann(self._bar_ann)

    def quick_highlight(self):
        if self.doc and self.view.has_selection():
            self._bar_ann = None
            self.settings.setValue("ann_kind", "highlight")
            self._create_ann("highlight", self._default_color())

    def quick_underline(self):
        if self.doc and self.view.has_selection():
            self._bar_ann = None
            self.settings.setValue("ann_kind", "underline")
            self._create_ann("underline", self._default_color())

    def quick_note(self):
        if self.doc and self.view.has_selection():
            self._bar_ann = None
            self._bar_note()

    def show_annots(self):
        if self.doc:
            self.dock.show()
            self._set_dock_section("annotations")

    def _ann_by_id(self, aid):
        return next((a for a in self.anns if a.id == aid), None)

    def _go_ann(self, it):
        a = self._ann_by_id(it.data(Qt.UserRole))
        if a and a.spans:
            p = min(a.spans)
            self.view.go_to_rect(p, a.spans[p][0])

    def _ann_menu(self, pos):
        it = self.ann_list.itemAt(pos)
        a = self._ann_by_id(it.data(Qt.UserRole)) if it else None
        if not a:
            return
        m = QMenu(self)
        a_note = m.addAction("Editar nota…")
        a_copy_tex = m.addAction("Copiar cita LaTeX")
        a_send_ed = m.addAction("Insertar en el editor…")
        m.addSeparator()
        a_del = m.addAction("Eliminar anotación")
        act = m.exec(self.ann_list.mapToGlobal(pos))
        if act == a_note:
            dlg = NoteDialog(self, a.text, a.note)
            if dlg.exec() == QDialog.Accepted:
                self._update_ann(a, note=dlg.text())
        elif act in (a_copy_tex, a_send_ed):
            row = self.store.get(self.path) if self.path else None
            pg = min(a.spans) + 1 if a.spans else None
            bibkey = (row["bibkey"] or "") if row else ""
            snippet = format_annotation_latex(a.text, a.note, page=pg, bibkey=bibkey)
            if act == a_copy_tex:
                QApplication.clipboard().setText(snippet)
                self.statusBar().showMessage("Cita LaTeX copiada al portapapeles", 3000)
            else:
                self.open_text_editor()
                win = getattr(self, "_editor_win", None)
                if win is not None:
                    win.editor.editor.insertPlainText(snippet + "\n")
                    self.statusBar().showMessage("Anotación insertada en el editor", 3000)
        elif act == a_del:
            self._delete_ann(a)

    def export_latex(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not row:
            self.statusBar().showMessage("No se encontró el libro en la biblioteca", 4000)
            return
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.tex"))
            dest, _ = QFileDialog.getSaveFileName(
                self, "Exportar anotaciones a LaTeX", suggested, "LaTeX (*.tex)",
            )
            if not dest:
                return
        items = [
            {
                "page": min(a.spans) + 1 if a.spans else None,
                "kind": a.kind,
                "color": a.color,
                "text": a.text,
                "note": a.note,
            }
            for a in self.anns
        ]
        tex = build_annotations_latex(
            title=row["title"] or "",
            author=row["author"] or "",
            year=row["year"] or "",
            bibkey=row["bibkey"] or "",
            items=items,
        )
        try:
            Path(dest).write_text(tex, encoding="utf-8")
        except OSError as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el reporte LaTeX:\n{ex}")
            return
        self.statusBar().showMessage(f"Reporte LaTeX exportado: {dest}", 6000)

    def export_markdown(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not row:
            self.statusBar().showMessage("No se encontró el libro en la biblioteca", 4000)
            return
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.md"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones", suggested,
                                                  "Markdown (*.md)")
            if not dest:
                return
        names = {"highlight": "resaltado", "underline": "subrayado", "strike": "tachado"}
        lines = [f"# {row['title']} — anotaciones", ""]
        if row["author"]:
            lines += [f"*{row['author']}*", ""]
        for a in self.anns:
            pg = f"p. {min(a.spans) + 1}" if a.spans else "sin ubicar"
            lines.append(f"> {a.text}")
            lines.append(f"> — {pg} · {names.get(a.kind, a.kind)}"
                         + (f" ({COLOR_NAMES.get(a.color, a.color).lower()})" if a.kind == "highlight" else ""))
            if a.note:
                lines += ["", f"**Nota:** {a.note}"]
            lines.append("")
        try:
            Path(dest).write_text("\n".join(lines), encoding="utf-8")
        except OSError as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el archivo Markdown:\n{ex}")
            return
        self.statusBar().showMessage(f"Anotaciones exportadas: {dest}", 6000)

    def export_json(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not row:
            self.statusBar().showMessage("No se encontró el libro en la biblioteca", 4000)
            return
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.json"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones a JSON", suggested,
                                                  "JSON (*.json)")
            if not dest:
                return
        db_rows = {r["id"]: r for r in self.store.anns(self.path)}
        payload = {
            "book": {
                "path": self.path,
                "title": row["title"],
                "author": row["author"] or "",
                "year": row["year"] or "",
                "bibkey": row["bibkey"] or "",
                "identifier": row["identifier"] or "",
                "subject": row["subject"] or "",
                "semester": row["semester"] or "",
                "tags": [t.strip() for t in (row["tags"] or "").split(",") if t.strip()],
            },
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "annotations": [
                {
                    "id": a.id,
                    "kind": a.kind,
                    "color": a.color,
                    "page": min(a.spans) + 1 if a.spans else None,
                    "frac": a.frac,
                    "fontsize": a.fontsize,
                    "text": a.text,
                    "note": a.note,
                    "rects": json.loads(spans_to_json(a.spans)),
                    "created": db_rows[a.id]["created"] if a.id in db_rows else None,
                }
                for a in self.anns
            ],
        }
        try:
            Path(dest).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el archivo JSON:\n{ex}")
            return
        self.statusBar().showMessage(f"Anotaciones exportadas a JSON: {dest}", 6000)

    def import_json(self):
        if not self.doc or not self.path:
            return
        src, _ = QFileDialog.getOpenFileName(
            self, "Importar anotaciones desde JSON", str(Path(self.path).parent), "JSON (*.json)"
        )
        if not src:
            return
        try:
            data = json.loads(Path(src).read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("El archivo JSON debe contener un objeto raíz.")
            items = data.get("annotations", [])
            if not isinstance(items, list):
                raise ValueError("El campo 'annotations' debe ser una lista.")
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo leer el archivo JSON:\n{ex}")
            return

        existing = {
            (a.kind, round(a.frac, 4), a.text.strip()) for a in self.anns
        }
        imported = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            try:
                kind = str(item.get("kind") or "highlight")
                if kind not in _VALID_ANN_KINDS:
                    kind = "highlight"
                color = str(item.get("color") or "yellow")
                if color not in COLORS:
                    color = "yellow"
                text = str(item.get("text") or "").strip()
                note = str(item.get("note") or "")
                frac = float(item.get("frac") or 0.0)
                if not math.isfinite(frac):
                    frac = 0.0
                fontsize = float(item.get("fontsize") or self.view.fontsize)
                if not math.isfinite(fontsize):
                    fontsize = float(self.view.fontsize)
                if (kind, round(frac, 4), text) in existing:
                    continue
                raw_rects = item.get("rects") or {}
                if not isinstance(raw_rects, dict):
                    raw_rects = {}
                spans = {}
                for p, rs in raw_rects.items():
                    pi = int(p)
                    if self.view.n > 0 and not (0 <= pi < self.view.n):
                        continue
                    if not isinstance(rs, list):
                        continue
                    valid_rs = [
                        pymupdf.Rect(*r)
                        for r in rs
                        if isinstance(r, list) and len(r) == 4
                    ]
                    if valid_rs:
                        spans[pi] = valid_rs
            except (TypeError, ValueError):
                continue
            self.store.add_ann(self.path, kind, color, text, note, frac, fontsize, spans)
            existing.add((kind, round(frac, 4), text))
            imported += 1

        self._reload_annots()
        self.statusBar().showMessage(f"{imported} anotación(es) importada(s)", 5000)

    def export_csv(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not row:
            self.statusBar().showMessage("No se encontró el libro en la biblioteca", 4000)
            return
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.csv"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones a CSV", suggested,
                                                  "CSV (*.csv)")
            if not dest:
                return
        try:
            with open(dest, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.writer(f)
                writer.writerow([
                    "book_title", "author", "year", "bibkey",
                    "page", "kind", "color", "text", "note", "frac",
                ])
                for a in self.anns:
                    pg = min(a.spans) + 1 if a.spans else ""
                    writer.writerow([
                        row["title"], row["author"] or "", row["year"] or "", row["bibkey"] or "",
                        pg, a.kind, a.color, a.text, a.note, f"{a.frac:.6f}",
                    ])
        except OSError as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el archivo CSV:\n{ex}")
            return
        self.statusBar().showMessage(f"Anotaciones exportadas a CSV: {dest}", 6000)

    def export_pdf(self, dest=None):
        if not self.doc:
            return
        if not self.doc.is_pdf:
            QMessageBox.information(self, APP, "Esta opción solo está disponible para archivos PDF.")
            return
        if not self.anns:
            self.statusBar().showMessage("No hay anotaciones para guardar", 4000)
            return
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotado.pdf"))
            dest, _ = QFileDialog.getSaveFileName(self, "Guardar PDF con anotaciones", suggested,
                                                  "PDF (*.pdf)")
            if not dest:
                return
        if Path(dest).resolve() == Path(self.path).resolve():
            QMessageBox.warning(self, APP, "Elige un nombre distinto para no sobrescribir el original.")
            return
        add_map = {
            "highlight": "add_highlight_annot",
            "underline": "add_underline_annot",
            "strike": "add_strikeout_annot",
        }
        d = None
        try:
            d = pymupdf.open(self.path)
            if d.needs_pass and not d.authenticate(self._pw):
                raise ValueError("No se pudo autenticar el PDF.")
            for a in self.anns:
                add = add_map.get(a.kind)
                if not add or not a.spans:
                    continue
                rgb = tuple(c / 255 for c in COLORS.get(a.color, COLORS["yellow"]))
                last = max(a.spans)
                for p, rects in a.spans.items():
                    if not rects or not (0 <= p < d.page_count):
                        continue
                    page = d[p]
                    an = getattr(page, add)(quads=rects)
                    an.set_colors(stroke=rgb)
                    if a.note and p == last:
                        an.set_info(content=a.note)
                    an.update()
            d.save(dest, garbage=3, deflate=True)
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el PDF:\n{ex}")
            return
        finally:
            if d is not None:
                d.close()
        self.statusBar().showMessage(f"PDF guardado: {dest}", 6000)

    # --- ajustes de lectura ---
    def goto_dialog(self):
        if not self.doc:
            return
        txt, ok = QInputDialog.getText(
            self, "Ir a…", f"Página (1–{self.view.n}) o porcentaje (ej. 40%):")
        if not ok or not txt.strip():
            return
        txt = txt.strip()
        try:
            if txt.endswith("%"):
                pct = float(txt[:-1])
                if not math.isfinite(pct):
                    return
                self.view.go_to(round(pct / 100 * (self.view.n - 1)))
            else:
                self.view.go_to(int(txt) - 1)
        except ValueError:
            pass

    def change_font(self, delta: int):
        if not self.doc:
            return
        if not self.doc.is_reflowable:
            self.statusBar().showMessage(
                "El tamaño de texto solo se ajusta en EPUB/MOBI/FB2/TXT. En PDF usa el zoom.", 5000)
            return
        size = min(32.0, max(7.0, self.view.fontsize + delta))
        if size == self.view.fontsize:
            return
        frac = self._frac()
        self.view.fontsize = size
        self.view.relayout()
        n = self.view.n
        self.view.go_to(round(frac * (n - 1)))
        self.spin.setMaximum(n)
        self.total_lbl.setText(f"/ {n}")
        self._rebuild_toc()
        self.store.set_font(self.path, size)
        self._reload_annots()
        self._on_page(self.view.current_page())
        self.statusBar().showMessage(f"Tamaño de texto: {size:g}", 2500)

    def set_app_theme(self, theme: str):
        if theme not in THEMES:
            theme = "night"
        self.app_theme = theme
        app = QApplication.instance()
        if app is not None:
            app.setProperty("lumen_theme", theme)
        apply_palette(app, theme)
        self.settings.setValue("theme", theme)
        self._refresh_icons(theme)
        ed_win = getattr(self, "_editor_win", None)
        if ed_win is not None:
            if hasattr(ed_win, "set_theme"):
                ed_win.set_theme(theme)
            elif hasattr(ed_win, "editor") and hasattr(ed_win.editor, "set_theme"):
                ed_win.editor.set_theme(theme)
        ide_win = getattr(self, "_quant_ide_win", None)
        if ide_win is not None and hasattr(ide_win, "set_theme"):
            ide_win.set_theme(theme)

    def cycle_app_theme(self):
        nxt = next_theme_in_family(self.app_theme)
        self.set_app_theme(nxt)

    def set_doc_theme(self, theme: str, notify: bool = True):
        if theme not in THEMES:
            theme = "night"
        self.doc_theme = theme
        self.view.set_theme(theme)
        self.theme_act.setText(f"PDF: {THEME_NAMES[theme]}")
        doc_svg = "theme_sepia.svg" if theme == "sepia" else ("theme_night.svg" if is_dark_theme(theme) else "theme_day.svg")
        self.theme_act.setIcon(load_icon(doc_svg, self.app_theme))
        self.settings.setValue("doc_theme", theme)
        if notify and self.doc is not None:
            self.statusBar().showMessage(f"Tema del documento: {THEME_NAMES[theme]}", 2500)

    def cycle_doc_theme(self):
        if self.doc is None:
            self.cycle_app_theme()
            return
        nxt = next_theme_in_family(self.doc_theme)
        self.set_doc_theme(nxt)

    def _editor_is_dark(self) -> bool:
        attr = getattr(self, "_dark", None)
        if isinstance(attr, bool):
            return attr
        if getattr(self, "app_theme", None) in THEMES:
            return is_dark_theme(self.app_theme)
        return self.palette().window().color().lightness() < 128

    def set_catppuccin_accent(self, accent: str, persist: bool = True) -> str:
        chosen = apply_catppuccin_accent(accent)
        self.catppuccin_accent = chosen
        if persist:
            self.settings.setValue("catppuccin_accent", chosen)
        if getattr(self, "app_theme", "").startswith("catppuccin_"):
            self.set_app_theme(self.app_theme)
        if getattr(self, "doc_theme", "").startswith("catppuccin_"):
            self.set_doc_theme(self.doc_theme, notify=False)
        return chosen

    def toggle_nevermore_theme(self) -> None:
        first_unlock = not getattr(self, "_nevermore_unlocked", False)
        self._nevermore_unlocked = True
        self.settings.setValue("easter_egg/nevermore_unlocked", True)
        if getattr(self, "app_theme", "night") == NEVERMORE_THEME:
            self.set_app_theme("night")
            self.set_doc_theme("night", notify=False)
            self.statusBar().showMessage("El cuervo se retira.", 3000)
        else:
            self.set_app_theme(NEVERMORE_THEME)
            self.set_doc_theme(NEVERMORE_THEME, notify=False)
            msg = "Has despertado Nevermore." if first_unlock else "Nunca más."
            self.statusBar().showMessage(msg, 4000)

    def set_app_mode(self, mode: str, persist: bool = True, notify: bool = True) -> str:
        chosen = mode if mode in APP_MODES else "academic"
        self.app_mode = chosen
        academic = chosen != "casual"
        for attr in ("_nav_editor", "_nav_ide", "_nav_projects", "editor_btn", "ide_btn", "projects_btn"):
            w = getattr(self, attr, None)
            if w is not None:
                w.setVisible(academic)
        if getattr(self, "_nav_reader", None) is not None:
            self._nav_reader.setText("Lector y notas" if academic else "Lector")
        for attr in (
            "act_open_editor", "act_ext_editor",
            "act_tex", "act_export_tex", "act_open_ide", "act_open_tikz",
        ):
            act = getattr(self, attr, None)
            if act is not None:
                act.setVisible(academic)
                act.setEnabled(academic)
        self._sync_reader_toolbar_actions()
        if getattr(self, "more_btn", None) is not None:
            self.more_btn.setToolTip(
                "Herramientas LaTeX y ayuda" if academic else "Tutorial y guía de botones"
            )
        lib = getattr(self, "library", None)
        if lib is not None and hasattr(lib, "set_app_mode"):
            lib.set_app_mode(chosen)
        if persist:
            self.settings.setValue("app_mode", chosen)
        if notify:
            self.statusBar().showMessage(f"Modo: {APP_MODE_NAMES[chosen]}", 2500)
        return chosen

    def _setup_editor_action(self):
        if hasattr(self, "act_open_editor"):
            return
        self.act_open_editor = QAction("Editor de texto…", self)
        self.act_open_editor.setShortcut(QKeySequence("Ctrl+Alt+E"))
        self.act_open_editor.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.act_open_editor.setToolTip(
            "Abrir el editor de texto ligero en una ventana aparte (Ctrl+Alt+E)"
        )
        self.act_open_editor.triggered.connect(
            lambda _checked=False: self.open_text_editor()
        )
        self.addAction(self.act_open_editor)
        from PySide6.QtGui import QAction as _QAction
        self.act_export_library = _QAction("Exportar biblioteca…", self)
        self.act_export_library.setShortcut("Ctrl+Shift+B")
        self.act_export_library.triggered.connect(
            lambda _checked=False: self.export_library_dialog()
        )
        self.addAction(self.act_export_library)
        self.act_export_library.setIcon(load_icon("export-library.svg", getattr(getattr(self, "library", None), "_theme", None) or "night"))
        self.act_export_package = _QAction("Exportar paquete (.lumenpkg)…", self)
        self.act_export_package.triggered.connect(
            lambda _checked=False: self.export_package_dialog()
        )
        self.addAction(self.act_export_package)
        self.act_import_package = _QAction("Importar paquete (.lumenpkg)…", self)
        self.act_import_package.triggered.connect(
            lambda _checked=False: self.import_package_dialog()
        )
        self.addAction(self.act_import_package)
        self.act_dictionary = QAction("Diccionario…", self)
        self.act_dictionary.setShortcut("Ctrl+Shift+D")
        self.act_dictionary.triggered.connect(
            lambda _checked=False: self.open_dictionary_dialog()
        )
        self.addAction(self.act_dictionary)
        self.act_dictionary.setIcon(load_icon("dictionary.svg", getattr(getattr(self, "library", None), "_theme", None) or "night"))

        mb = self.menuWidget()
        if isinstance(mb, QMenuBar) and mb.actions():
            target = None
            for act in mb.actions():
                m = act.menu()
                if m is not None and m.title().replace("&", "").strip().lower() in (
                    "herramientas", "archivo", "tools", "file"
                ):
                    target = m
                    break
            if target is None:
                target = mb.addMenu("Herramientas")
            target.addAction(self.act_open_editor)
            target.addAction(self.act_export_library)
            target.addAction(self.act_export_package)
            target.addAction(self.act_import_package)
            target.addAction(self.act_dictionary)
            return

        toolbars = self.findChildren(QToolBar)
        if toolbars:
            toolbars[0].addSeparator()
            toolbars[0].addAction(self.act_open_editor)
            toolbars[0].addAction(self.act_export_library)
            toolbars[0].addAction(self.act_export_package)
            toolbars[0].addAction(self.act_import_package)
            toolbars[0].addAction(self.act_dictionary)

    def _package_db_path(self) -> Path | None:
        store = getattr(self, "store", None)
        if store is None:
            lib = getattr(self, "library", None)
            store = getattr(lib, "store", None)
        db_path = getattr(store, "db_path", None)
        if not db_path:
            QMessageBox.warning(self, APP, "No se encontró la base de datos de la biblioteca.")
            return None
        db_conn = getattr(store, "db", None)
        if db_conn is not None:
            try:
                db_conn.commit()
            except Exception:
                pass
        return Path(db_path)

    def export_package_dialog(self, *, collection_id: int | None = None, book_paths=None):
        """Abre el diálogo para exportar un paquete portable .lumenpkg."""
        db_path = self._package_db_path()
        if db_path is None:
            return
        from ui.package_dialogs import run_export_package_dialog

        report = run_export_package_dialog(
            self,
            db_path,
            collection_id=collection_id,
            book_paths=book_paths,
        )
        if report is not None and hasattr(self, "statusBar"):
            self.statusBar().showMessage(
                f"Paquete exportado: {report.output_path.name} ({report.books_count} libro(s))",
                5000,
            )

    def import_package_dialog(self, package_path: str | Path | None = None):
        """Abre el diálogo para inspeccionar e importar un paquete .lumenpkg."""
        db_path = self._package_db_path()
        if db_path is None:
            return
        from ui.package_dialogs import run_import_package_dialog

        report = run_import_package_dialog(self, db_path, package_path=package_path)
        if report is None:
            return
        lib = getattr(self, "library", None)
        if lib is not None:
            if hasattr(lib, "rebuild_filters"):
                lib.rebuild_filters()
            if hasattr(lib, "refresh"):
                lib.refresh(reload_fs=False)
        if hasattr(self, "statusBar"):
            self.statusBar().showMessage(
                f"Paquete importado: +{report.books_added} nuevos, {report.books_matched} fusionados",
                6000,
            )

    def export_library_dialog(self):
        """Abre un diálogo para exportar la biblioteca (ligera o .zip completo)."""
        import time as _time
        from PySide6.QtWidgets import (
            QCheckBox,
            QDialog,
            QDialogButtonBox,
            QFileDialog,
            QLabel,
            QRadioButton,
            QVBoxLayout,
        )

        dlg = QDialog(self)
        dlg.setWindowTitle("Exportar biblioteca")
        dlg.setMinimumWidth(420)
        layout = QVBoxLayout(dlg)

        rb_light = QRadioButton("Exportación ligera (carpeta: metadatos, notas y citas)")
        rb_zip = QRadioButton("Respaldo completo portable (.zip con archivos originales)")
        rb_light.setChecked(True)
        layout.addWidget(rb_light)
        layout.addWidget(rb_zip)

        layout.addWidget(QLabel("Formatos a incluir:"))
        cb_json = QCheckBox("JSON (library.json)")
        cb_csv = QCheckBox("CSV (library.csv)")
        cb_md = QCheckBox("Markdown (notes/*.md)")
        cb_bib = QCheckBox("BibTeX (references.bib)")
        for cb in (cb_json, cb_csv, cb_md, cb_bib):
            cb.setChecked(True)
            layout.addWidget(cb)

        layout.addWidget(QLabel("Opciones del respaldo .zip:"))
        cb_covers = QCheckBox("Incluir portadas personalizadas")
        cb_sqlite = QCheckBox("Incluir copia consistente de library.db (SQLite)")
        cb_sha = QCheckBox("Verificar integridad SHA-256")
        cb_covers.setChecked(True)
        cb_sqlite.setChecked(False)
        cb_sha.setChecked(True)
        for cb in (cb_covers, cb_sqlite, cb_sha):
            layout.addWidget(cb)

        def _sync_zip_opts():
            is_zip = rb_zip.isChecked()
            for cb in (cb_covers, cb_sqlite, cb_sha):
                cb.setEnabled(is_zip)

        rb_light.toggled.connect(_sync_zip_opts)
        rb_zip.toggled.connect(_sync_zip_opts)
        _sync_zip_opts()

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Exportar…")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)

        if dlg.exec() != QDialog.Accepted:
            return

        include_files = rb_zip.isChecked()
        formats = tuple(
            name for name, cb in (
                ("json", cb_json),
                ("csv", cb_csv),
                ("markdown", cb_md),
                ("bibtex", cb_bib),
            )
            if cb.isChecked()
        )
        if not formats and not include_files:
            QMessageBox.warning(self, APP, "Selecciona al menos un formato para exportar.")
            return

        stamp = _time.strftime("%Y%m%d_%H%M%S")
        if include_files:
            dest, _ = QFileDialog.getSaveFileName(
                self,
                "Guardar respaldo completo de la biblioteca",
                f"lumen_backup_{stamp}.zip",
                "Archivo ZIP (*.zip)",
            )
            if not dest:
                return
            if not dest.lower().endswith(".zip"):
                dest = f"{dest}.zip"
        else:
            parent_dir = QFileDialog.getExistingDirectory(
                self,
                "Elegir carpeta donde crear la exportación",
            )
            if not parent_dir:
                return
            dest = str(Path(parent_dir) / f"lumen_export_{stamp}")

        try:
            self.store.db.commit()
        except Exception:
            pass

        db_path = str(self.store.db_path)
        include_covers = cb_covers.isChecked()
        include_sqlite = cb_sqlite.isChecked()
        verify_sha = cb_sha.isChecked()

        def _task(emit_cb, cancel_cb):
            return export_library_bg(
                db_path,
                dest,
                include_files=include_files,
                include_covers=include_covers,
                include_sqlite_copy=include_sqlite,
                formats=formats,
                verify_sha256=verify_sha,
                emit_cb=emit_cb,
                cancel_cb=cancel_cb,
            )

        def _on_ok(report):
            lines = [
                f"Destino: {report.output_path}",
                "",
                f"Libros: {report.books_count}",
                f"Subrayados y notas: {report.annotations_count}",
                f"Marcadores: {report.bookmarks_count}",
                f"Colecciones: {report.collections_count}",
            ]
            if include_files:
                lines.append(f"Archivos copiados: {report.files_copied}")
                if include_covers:
                    lines.append(f"Portadas copiadas: {report.covers_copied}")
            issues = []
            if report.missing_files:
                issues.append(f"Archivos faltantes: {len(report.missing_files)}")
            if report.missing_covers:
                issues.append(f"Portadas faltantes: {len(report.missing_covers)}")
            if report.hash_mismatches:
                issues.append(f"Discrepancias SHA-256: {len(report.hash_mismatches)}")
            if issues:
                lines.extend(["", "Avisos:"] + [f"• {x}" for x in issues])
                QMessageBox.warning(self, APP, "\n".join(lines))
            else:
                QMessageBox.information(self, APP, "\n".join(lines))

        self._bg_queue.append(("Exportar biblioteca", _task, _on_ok, not include_files))
        self._pump_bg_queue()

    def open_text_editor(self, path: str | Path | None = None):
        """Abre ui/editor.py como ventana independiente."""
        if path is not None and not isinstance(path, (str, Path)):
            path = None
        try:
            from ui.editor import EditorWindow
        except Exception as ex:
            QMessageBox.warning(
                self, "Lumen", f"No se pudo cargar ui/editor.py:\n{ex}"
            )
            return

        # Cerrar cualquier QMenu abierto para liberar el grab antes de activar el editor
        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()

        win = getattr(self, "_editor_win", None)
        cur_theme = getattr(self, "app_theme", "night")
        if win is None:
            win = EditorWindow(
                path=path,
                dark=self._editor_is_dark(),
                theme=cur_theme,
                parent=None,
            )
            if hasattr(win, "editor") and hasattr(win.editor, "themeChanged"):
                win.editor.themeChanged.connect(
                    lambda t: self.set_app_theme(t)
                    if t != getattr(self, "app_theme", None)
                    else None
                )
            self._editor_win = win
        else:
            if hasattr(win, "set_theme"):
                win.set_theme(cur_theme)
            elif hasattr(win, "editor") and hasattr(win.editor, "set_theme"):
                win.editor.set_theme(cur_theme)
            if path:
                win.editor.load_path(path)

        def _present():
            if win.isMinimized():
                win.showNormal()
            else:
                win.show()
            win.raise_()
            win.activateWindow()
            win.editor.editor.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

        QTimer.singleShot(0, _present)

    def open_generated_text_in_editor(
        self,
        text: str,
        *,
        suggested_path: str | Path | None = None,
        language: str = "latex",
    ) -> bool:
        """Abre un borrador generado en EditorWindow sin sobrescribir archivos."""
        self.open_text_editor()
        win = getattr(self, "_editor_win", None)
        if win is None:
            return False
        if win.isMinimized():
            win.showNormal()
        else:
            win.show()
        win.raise_()
        win.activateWindow()
        ok = win.editor.load_generated_text(
            text,
            suggested_path=suggested_path,
            language=language,
        )
        if ok:
            win.editor.editor.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        return ok

    def text_to_tex_dialog(self, initial_path=None):
        """Convierte texto plano o PDF a borrador LaTeX (.tex) en segundo plano."""
        if not isinstance(initial_path, (str, Path)) or not initial_path:
            initial_path = None

        from ui.text_to_tex_dialog import (
            SUPPORTED_EXTS,
            TextToTexDialog,
            TextToTexReportDialog,
            convert_source_to_tex,
        )

        if initial_path is None:
            cur = getattr(self, "path", None)
            if cur:
                p = Path(cur)
                if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
                    initial_path = str(p)

        init_title = ""
        init_author = ""
        if initial_path:
            try:
                row = self.store.get(str(initial_path))
                if row:
                    init_title = str(row["title"] or "")
                    init_author = str(row["author"] or "")
            except Exception:
                pass

        dlg = TextToTexDialog(
            self,
            initial_path=initial_path,
            initial_title=init_title,
            initial_author=init_author,
        )
        if dlg.exec() != QDialog.Accepted:
            return

        opts = dlg.values()
        src_path = Path(opts["path"]).resolve()
        password = None
        cur = getattr(self, "path", None)
        if cur:
            try:
                if Path(cur).resolve() == src_path:
                    password = getattr(self, "_pw", None) or None
            except OSError:
                pass

        def task(emit_cb, cancel_cb):
            return convert_source_to_tex(
                src_path,
                opts,
                password=password,
                emit_cb=emit_cb,
                cancel_cb=cancel_cb,
            )

        def done(res: dict):
            if not res or res.get("cancelled"):
                self.statusBar().showMessage("Conversión a LaTeX cancelada.", 4000)
                return

            def _open_in_ed(data: dict) -> bool:
                loaded = self.open_generated_text_in_editor(
                    data["text"],
                    suggested_path=data["suggested_path"],
                    language="latex",
                )
                if loaded:
                    self.statusBar().showMessage("Borrador LaTeX cargado en el editor.", 4000)
                return loaded

            def _on_saved(dest: Path) -> None:
                self.statusBar().showMessage(f"Borrador LaTeX guardado en {dest.name}.", 4000)

            rep_dlg = TextToTexReportDialog(
                self,
                res,
                on_open_editor=_open_in_ed,
                on_saved=_on_saved,
            )
            rep_dlg.exec()

        self._run_bg(
            f"Convirtiendo {src_path.name} a .tex…",
            task,
            done,
            indeterminate=(src_path.suffix.lower() != ".pdf"),
        )

    def _insert_tex_from_studio(self, snippet: str, ensure_blank_line: bool = True):
        self.open_text_editor()
        win = getattr(self, "_editor_win", None)
        if win is None:
            return
        if ensure_blank_line and hasattr(win.editor, "insert_snippet"):
            win.editor.insert_snippet(snippet, ensure_blank_line=True)
        else:
            win.editor.editor.insertPlainText(snippet)
        self.statusBar().showMessage("Cita/fragmento LaTeX insertado en el editor", 3500)

    def _on_project_changed(self, proj_dir: str) -> None:
        raw = str(proj_dir or '').strip()
        self._active_project_dir = Path(raw).expanduser().resolve() if raw else None
        ide = getattr(self, "_quant_ide_win", None)
        if ide is not None and hasattr(ide, "set_project_dir"):
            ide.set_project_dir(self._active_project_dir)

    def _on_ide_asset_saved(self, proj_dir: Path) -> None:
        resolved = Path(proj_dir).expanduser().resolve()
        self._active_project_dir = resolved
        studio = getattr(self, "_thesis_studio_win", None)
        if studio is not None:
            if hasattr(studio, "refresh_files"):
                studio.refresh_files(resolved)
            elif getattr(studio, "_current_dir", None) == resolved:
                studio._rebuild_file_tree()

    def _insert_tex_from_ide(self, snippet: str):
        self.open_text_editor()
        win = getattr(self, "_editor_win", None)
        if win is not None:
            if hasattr(win.editor, "insert_snippet"):
                win.editor.insert_snippet(snippet, ensure_blank_line=True)
            else:
                win.editor.editor.insertPlainText(snippet + "\n")
            self.statusBar().showMessage("Resultado LaTeX insertado en el editor", 3000)

    def open_tikz_panel(self) -> None:
        """Abre el IDE cuantitativo directamente en la pestaña Macros TikZ."""
        self.open_quant_ide()
        win = getattr(self, "_quant_ide_win", None)
        if win is not None and hasattr(win, "show_tikz_tab"):
            win.show_tikz_tab()

    def open_quant_ide(self, path: str | Path | None = None):
        """Abre ui/quant_ide.py como ventana independiente sincronizada con el libro activo."""
        if path is not None and not isinstance(path, (str, Path)):
            path = None
        try:
            from ui.quant_ide import QuantIdeWindow
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo cargar ui/quant_ide.py:\n{ex}")
            return

        popup = QApplication.activePopupWidget()
        if popup is not None:
            popup.close()

        win = getattr(self, "_quant_ide_win", None)
        cur_theme = getattr(self, "app_theme", "night")
        if win is None:
            win = QuantIdeWindow(
                path=path,
                dark=self._editor_is_dark(),
                theme=cur_theme,
                parent=None,
                on_insert_tex=self._insert_tex_from_ide,
                project_dir=getattr(self, "_active_project_dir", None),
                on_asset_saved=self._on_ide_asset_saved,
            )
            self._quant_ide_win = win
        else:
            if hasattr(win, "set_theme"):
                win.set_theme(cur_theme)
            if path:
                win.load_path(path)
            if hasattr(win, "set_project_dir"):
                win.set_project_dir(getattr(self, "_active_project_dir", None))

        if self.path:
            row = self.store.get(self.path)
            title = (row["title"] or "") if row else ""
            bibkey = (row["bibkey"] or "") if row else ""
            pg = self.view.current_page() + 1 if self.doc else None
            win.set_document_context(title=title, bibkey=bibkey, page=pg)
        else:
            win.set_document_context()

        def _present():
            if win.isMinimized():
                win.showNormal()
            else:
                win.show()
            win.raise_()
            win.activateWindow()
            win.editor.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

        QTimer.singleShot(0, _present)

    def _apply_library_filter(self, kind: str) -> None:
        self.show_library()
        lib = self.library
        labels = {
            "all": "Tu biblioteca",
            "resume": "Retomar",
            "favorite": "Favoritos",
            "to_read": "Por leer",
            "pending": "Pendientes de tarea",
        }
        if kind == "all":
            lib.current_filter = lib.FILTER_ALL
            lib.filter_lbl.setText(labels["all"])
            lib.rebuild_filters()
            lib._sync_quick_buttons()
            lib._sync_pending_sort(getattr(lib, "_type_filter", "") == "pending")
            lib.refresh(reload_fs=False)
            return
        lib.current_filter = (kind, None)
        lib.filter_lbl.setText(labels.get(kind, "Tu biblioteca"))
        lib.filters.clearSelection()
        lib.filters.setCurrentItem(None)
        lib._sync_quick_buttons()
        lib._sync_pending_sort(kind == "pending" or getattr(lib, "_type_filter", "") == "pending")
        lib.refresh(reload_fs=False)

    def _build_palette_actions(self):
        from command_palette import PaletteAction, build_book_actions, dedupe_actions

        actions: list[PaletteAction] = [
            # Navegación y módulos
            PaletteAction("nav:library", "Ir a Biblioteca", "Navegación",
                          keywords="inicio libros cuadricula coleccion", priority=60,
                          payload=self.show_library),
            PaletteAction("nav:search", "Buscar en toda la biblioteca", "Navegación",
                          shortcut="Ctrl+Shift+F", keywords="texto completo fts buscar", priority=58,
                          payload=self.show_global_search),
            PaletteAction("nav:editor", "Abrir Editor LaTeX", "Navegación",
                          shortcut="Ctrl+Shift+E", keywords="tex escribir compilar overleaf", priority=56,
                          payload=lambda: self.open_in_editor()),
            PaletteAction("nav:ide", "Abrir IDE cuantitativo", "Navegación",
                          shortcut="Ctrl+Shift+I", keywords="python r stata julia scripts datos", priority=54,
                          payload=lambda: self.open_quant_ide()),
            PaletteAction("nav:tikz", "Abrir panel de Macros TikZ", "Navegación",
                          shortcut="Ctrl+Shift+K", keywords="graficos diagramas pgfplots", priority=50,
                          payload=self.open_tikz_panel),
            PaletteAction("nav:projects", "Abrir Proyectos (Thesis Studio)", "Navegación",
                          keywords="tesis proyecto carpeta capitulos", priority=49,
                          payload=self.open_thesis_studio),
            PaletteAction("nav:study", "Repaso de estudio", "Navegación",
                          keywords="repasar tarjetas notas lectura", priority=46,
                          payload=self.show_study_review),
            PaletteAction("nav:dictionary", "Abrir Diccionario", "Navegación",
                          shortcut="Ctrl+Shift+D", keywords="definicion glosario terminos", priority=44,
                          payload=lambda: self.open_dictionary_dialog()),
            PaletteAction("nav:external_editor", "Abrir en editor externo…", "Navegación",
                          keywords="vscode vim sublime texstudio", priority=28,
                          payload=lambda: self.open_in_external_editor()),

            # Filtros rápidos de biblioteca
            PaletteAction("filter:all", "Mostrar toda la biblioteca", "Filtros",
                          keywords="limpiar filtro todos libros", priority=45,
                          payload=lambda: self._apply_library_filter("all")),
            PaletteAction("filter:resume", "Filtrar: Retomar lectura", "Filtros",
                          keywords="progreso recientes continuar", priority=43,
                          payload=lambda: self._apply_library_filter("resume")),
            PaletteAction("filter:favorite", "Filtrar: Favoritos", "Filtros",
                          keywords="estrella destacados", priority=42,
                          payload=lambda: self._apply_library_filter("favorite")),
            PaletteAction("filter:to_read", "Filtrar: Por leer", "Filtros",
                          keywords="pendientes lectura cola", priority=41,
                          payload=lambda: self._apply_library_filter("to_read")),
            PaletteAction("filter:pending", "Filtrar: Pendientes de tarea", "Filtros",
                          keywords="tareas vencidas entrega fecha", priority=40,
                          payload=lambda: self._apply_library_filter("pending")),

            # Biblioteca, archivos y exportación
            PaletteAction("lib:open", "Agregar o abrir archivo…", "Biblioteca",
                          keywords="importar pdf epub tex", priority=39,
                          payload=self.open_file_dialog),
            PaletteAction("lib:sync", "Sincronizar carpetas vigiladas", "Biblioteca",
                          keywords="actualizar escanear nuevos libros", priority=38,
                          payload=self.sync_folders),
            PaletteAction("lib:compile_tex", "Compilar archivo .tex a PDF…", "Biblioteca",
                          keywords="latex pdflatex xelatex compilar", priority=37,
                          payload=self.compile_tex_dialog),
            PaletteAction("lib:text_to_tex", "Convertir texto/PDF a .tex…", "Biblioteca",
                          keywords="latex tex limpiar reflow comillas pdf txt md extraer", priority=36,
                          payload=self.text_to_tex_dialog),
            PaletteAction("bib:import", "Importar bibliografía (.bib)…", "Bibliografía",
                          keywords="bibtex referencias citas", priority=35,
                          payload=self.import_library_bib),
            PaletteAction("bib:export", "Exportar vista actual a .bib…", "Bibliografía",
                          keywords="bibtex citas overleaf", priority=34,
                          payload=self.export_library_bib),
            PaletteAction("pkg:export", "Exportar paquete portable (.lumenpkg)…", "Exportar",
                          keywords="compartir coleccion seleccion paquete", priority=36,
                          payload=lambda: self.export_package_dialog()),
            PaletteAction("lib:export", "Exportar / respaldar biblioteca…", "Exportar",
                          shortcut="Ctrl+Shift+B", keywords="backup respaldo zip", priority=33,
                          payload=self.export_library_dialog),
            PaletteAction("app:settings", "Ajustes y entorno…", "Ajustes",
                          keywords="configuracion rutas latex python tinytex", priority=32,
                          payload=self.open_settings_dialog),

            # Apariencia
            PaletteAction("theme:cycle", "Cambiar tema de la aplicación", "Tema",
                          keywords="oscuro claro noche dia sepia", priority=31,
                          payload=self.cycle_app_theme),
        ]

        actions.extend([
            PaletteAction("mode:casual", "Cambiar a modo Lector casual", "Modo",
                          keywords="casual manga novela literatura simple sin editor minimalista", priority=31,
                          payload=lambda: self.set_app_mode("casual")),
            PaletteAction("mode:academic", "Cambiar a modo Académico", "Modo",
                          keywords="academico completo editor ide latex bibtex estudio", priority=31,
                          payload=lambda: self.set_app_mode("academic")),
        ])
        for acc in CATPPUCCIN_ACCENT_ORDER:
            acc_name = CATPPUCCIN_ACCENT_NAMES[acc]
            actions.append(
                PaletteAction(
                    f"theme:accent:{acc}",
                    f"Acento Catppuccin: {acc_name}",
                    "Tema",
                    keywords=f"catppuccin acento color manga novela {acc} {acc_name}",
                    priority=20,
                    payload=lambda a=acc: self.set_catppuccin_accent(a),
                )
            )
        for t in THEME_ORDER:
            t_name = THEME_NAMES[t]
            actions.append(
                PaletteAction(
                    f"theme:app:{t}",
                    f"Tema de la app: {t_name}",
                    "Tema",
                    keywords=f"apariencia colores {t} {t_name}" + (" catppuccin manga novela" if t.startswith("catppuccin_") else ""),
                    priority=22,
                    payload=lambda th=t: self.set_app_theme(th),
                )
            )

        if getattr(self, "_nevermore_unlocked", False) and NEVERMORE_THEME in THEMES:
            actions.append(
                PaletteAction(
                    f"theme:app:{NEVERMORE_THEME}",
                    f"Tema de la app: {THEME_NAMES[NEVERMORE_THEME]}",
                    "Tema",
                    keywords="nevermore cuervo obsidiana secreto",
                    priority=18,
                    payload=lambda: self.set_app_theme(NEVERMORE_THEME),
                )
            )

        # Acciones contextuales cuando hay un libro abierto en el lector
        if getattr(self, "doc", None) is not None:
            actions.extend([
                PaletteAction("reader:dock", "Mostrar u ocultar panel de lectura", "Lector",
                              keywords="indice sidebar anotaciones", priority=48,
                              payload=self.toggle_dock),
                PaletteAction("reader:annots", "Ver anotaciones del documento", "Lector",
                              keywords="notas subrayados resaltados", priority=47,
                              payload=self.show_annots),
                PaletteAction("reader:theme_cycle", "Cambiar tema del documento", "Tema",
                              keywords="pdf color lectura noche dia sepia", priority=30,
                              payload=self.cycle_doc_theme),
                PaletteAction("export:md", "Exportar notas a Markdown…", "Exportar",
                              keywords="md apuntes", priority=26,
                              payload=lambda: self.export_markdown()),
                PaletteAction("export:tex", "Exportar notas a LaTeX…", "Exportar",
                              keywords="tex apuntes", priority=25,
                              payload=lambda: self.export_latex()),
                PaletteAction("export:pdf", "Exportar documento anotado a PDF…", "Exportar",
                              keywords="pdf subrayados", priority=24,
                              payload=lambda: self.export_pdf()),
                PaletteAction("export:csv", "Exportar anotaciones a CSV…", "Exportar",
                              keywords="excel tabla datos", priority=21,
                              payload=lambda: self.export_csv()),
                PaletteAction("export:json", "Exportar anotaciones a JSON…", "Exportar",
                              keywords="respaldo notas", priority=20,
                              payload=lambda: self.export_json()),
            ])
            if getattr(self, "path", ""):
                cur_path = self.path
                actions.append(
                    PaletteAction("reader:detail", "Detalles del documento actual", "Lector",
                                  keywords="metadatos bibkey salud pdf isbn doi", priority=46,
                                  payload=lambda p=cur_path: self.show_detail(p))
                )
            for t in THEME_ORDER:
                t_name = THEME_NAMES[t]
                actions.append(
                    PaletteAction(
                        f"theme:doc:{t}",
                        f"Tema del PDF: {t_name}",
                        "Tema",
                        keywords=f"documento lector color {t} {t_name}",
                        priority=19,
                        payload=lambda th=t: self.set_doc_theme(th),
                    )
                )

        if (
            getattr(self, "doc", None) is not None
            and getattr(self, "_nevermore_unlocked", False)
            and NEVERMORE_THEME in THEMES
        ):
            actions.append(
                PaletteAction(
                    f"theme:doc:{NEVERMORE_THEME}",
                    f"Tema del PDF: {THEME_NAMES[NEVERMORE_THEME]}",
                    "Tema",
                    keywords="nevermore cuervo obsidiana secreto documento pdf",
                    priority=17,
                    payload=lambda: self.set_doc_theme(NEVERMORE_THEME),
                )
            )

        if getattr(self, "app_mode", "academic") == "casual":
            _casual_hidden = {
                "nav:editor", "nav:ide", "nav:tikz", "nav:projects",
                "nav:study", "nav:external_editor", "filter:pending",
                "lib:compile_tex", "bib:import", "bib:export", "export:tex",
            }
            actions = [
                a for a in actions
                if getattr(a, "id", getattr(a, "action_id", "")) not in _casual_hidden
            ]

        # Ventana y ayuda
        actions.extend([
            PaletteAction("win:fullscreen", "Pantalla completa", "Ventana",
                          keywords="fullscreen maximizar distraccion", priority=29,
                          payload=self.toggle_fullscreen),
            PaletteAction("help:guide", "Guía de botones y atajos…", "Ayuda",
                          shortcut="F1", keywords="manual ayuda atajos", priority=27,
                          payload=self.open_button_guide),
            PaletteAction("help:tour", "Iniciar tutorial guiado", "Ayuda",
                          keywords="recorrido introduccion", priority=18,
                          payload=self.start_guided_tour),
            PaletteAction("help:support", "Soporte y diagnósticos…", "Ayuda",
                          keywords="error logs entorno version", priority=17,
                          payload=lambda: self.open_support_dialog()),
        ])

        # Recientes y biblioteca completa (incluye bibkey, autor, año, materia y archivo)
        rows = self.store.all()
        book_actions = build_book_actions(
            rows,
            recent_limit=12,
            max_books=max(300, len(rows)),
            payload_factory=lambda p: (lambda path=p: self.open_book(path)),
        )
        actions.extend(book_actions)
        return dedupe_actions(actions)

    def open_command_palette(self) -> None:
        from ui.command_palette import CommandPaletteDialog

        theme = getattr(self, "app_theme", "night") or "night"
        dlg = CommandPaletteDialog(self, self._build_palette_actions(), theme=theme, limit=50)
        if dlg.exec() and dlg.selected_action is not None:
            cb = dlg.selected_action.payload
            if callable(cb):
                cb()

    def _setup_tour_ui(self) -> None:
        """Conecta botón ?, atajo F1 y referencias para el spotlight sin alterar los builders."""
        from PySide6.QtGui import QAction as _QAction  # noqa: PLC0415
        from PySide6.QtWidgets import QMenu as _QMenu, QPushButton as _QPushButton, QToolButton as _QToolButton  # noqa: PLC0415

        self.act_help_guide = self._act(
            "Guía de botones…", self.open_button_guide, "F1",
            "Abrir la guía buscable de botones, controles y atajos",
        )
        self._act_start_tour = _QAction("Tutorial guiado de Lumen", self)
        self._act_start_tour.triggered.connect(self.start_guided_tour)

        self._btn_help = _QToolButton()
        self._btn_help.setObjectName("navTabBtn")
        self._btn_help.setText("?")
        self._btn_help.setToolTip("Tutorial guiado y guía de botones (F1)")
        self._btn_help.setPopupMode(_QToolButton.InstantPopup)
        from PySide6.QtCore import QSize as _MwHelpQSize, Qt as _MwHelpQt
        self._btn_help.setToolButtonStyle(_MwHelpQt.ToolButtonIconOnly)
        self._btn_help.setIconSize(_MwHelpQSize(15, 15))
        self._btn_help.setIcon(load_icon("help-circle.svg", getattr(getattr(self, "library", None), "_theme", None) or "night"))
        help_menu = _QMenu(self._btn_help)
        if hasattr(self, "act_command_palette"):
            help_menu.addAction(self.act_command_palette)
            help_menu.addSeparator()
        help_menu.addAction(self._act_start_tour)
        help_menu.addAction(self.act_help_guide)
        self._btn_help.setMenu(help_menu)

        top_nav = getattr(self, "_top_nav", None)
        if top_nav is not None and top_nav.layout() is not None:
            top_nav.layout().addWidget(self._btn_help)

        self._tb_actions = {}
        tb = getattr(self, "tb", None)
        if tb is not None:
            for act in tb.actions():
                label = act.text().replace("&", "").strip().casefold()
                if label == "biblioteca":
                    self._tb_actions["library"] = act
                elif label == "panel":
                    self._tb_actions["panel"] = act
                elif label == "subrayar":
                    self._tb_actions["underline"] = act
            for btn in tb.findChildren(_QToolButton):
                name = btn.objectName()
                if name == "toolbarMenuBtn":
                    self._view_btn = btn
                elif name == "toolbarMoreBtn":
                    self._more_btn = btn
                    more_menu = btn.menu()
                    if more_menu is not None:
                        more_menu.addSeparator()
                        more_menu.addAction(self._act_start_tour)
                        more_menu.addAction(self.act_help_guide)

        dock = getattr(self, "dock", None)
        if dock is not None:
            for btn in dock.findChildren(_QPushButton):
                label = btn.text().replace("&", "").strip()
                if label == "Markdown":
                    self._btn_ann_md = btn
                elif label == "Guardar PDF anotado":
                    self._btn_ann_pdf = btn

    def _tour_capture_chrome(self) -> None:
        self._tour_saved_chrome = {
            "in_reader": self._nav_reader.isChecked() if hasattr(self, "_nav_reader") else False,
            "tb_vis": self.tb.isVisible() if hasattr(self, "tb") else False,
            "dock_vis": self.dock.isVisible() if hasattr(self, "dock") else False,
            "tab_idx": self.dock_stack.currentIndex() if hasattr(self, "dock_stack") else 0,
            "sb_vis": self._btn_sb_toggle.isVisible() if hasattr(self, "_btn_sb_toggle") else True,
        }

    def _tour_show_library_chrome(self) -> None:
        if not getattr(self, "doc", None):
            self.stack.setCurrentWidget(self.library)
            if hasattr(self, "_btn_sb_toggle"):
                self._btn_sb_toggle.setVisible(True)
            if hasattr(self, "tb"):
                self.tb.hide()
            if hasattr(self, "_top_nav") and not self.isFullScreen():
                self._top_nav.show()
            if hasattr(self, "dock"):
                self.dock.hide()

    def _tour_show_reader_chrome(self) -> None:
        if hasattr(self, "_top_nav"):
            self._top_nav.hide()
        if hasattr(self, "tb") and not self.isFullScreen():
            self.tb.show()

    def _tour_show_annot_tab(self) -> None:
        if hasattr(self, "dock"):
            self.dock.show()
        if hasattr(self, "_dock_sections") and "annotations" in self._dock_sections:
            self._set_dock_section("annotations")

    def _tour_restore_chrome(self, _outcome: str = "") -> None:
        saved = getattr(self, "_tour_saved_chrome", None)
        if not saved:
            return
        self._tour_saved_chrome = None
        if not getattr(self, "doc", None) and not saved["in_reader"]:
            self.stack.setCurrentWidget(self.library)
            if hasattr(self, "_nav_library"):
                self._nav_library.setChecked(True)
            if hasattr(self, "_btn_sb_toggle"):
                self._btn_sb_toggle.setVisible(saved["sb_vis"])
            if hasattr(self, "_top_nav"):
                self._top_nav.setVisible(
                    (not saved.get("tb_vis", False)) and (not self.isFullScreen())
                )
        if hasattr(self, "tb"):
            self.tb.setVisible(saved["tb_vis"])
        if hasattr(self, "dock"):
            self.dock.setVisible(saved["dock_vis"])
        _dock_keys = list(getattr(self, "_dock_sections", ()))
        if 0 <= saved["tab_idx"] < len(_dock_keys):
            self._set_dock_section(_dock_keys[saved["tab_idx"]])

    def start_guided_tour(self) -> None:
        """Inicia el recorrido guiado bajo demanda de la ventana principal."""
        from ui.tour import start_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_MAIN, ensure_registered, tour_state_path  # noqa: PLC0415

        ensure_registered()
        self._tour_capture_chrome()
        start_tour(
            self,
            SCOPE_MAIN,
            state_path=tour_state_path(),
            on_finished=self._tour_restore_chrome,
        )

    def _launch_child_tour(self, attr: str, scope) -> None:
        from ui.tour import start_tour  # noqa: PLC0415
        from ui.tour_catalog import tour_state_path  # noqa: PLC0415

        win = getattr(self, attr, None)
        if win is None:
            return
        win._tour_checked = True
        start_tour(win, scope, state_path=tour_state_path())

    def _start_scope_from_guide(self, scope) -> None:
        from PySide6.QtCore import QTimer as _QTimer  # noqa: PLC0415
        from ui.tour_catalog import (  # noqa: PLC0415
            SCOPE_EDITOR,
            SCOPE_MAIN,
            SCOPE_QUANT_IDE,
            SCOPE_THESIS_STUDIO,
        )

        if scope.scope_id == SCOPE_MAIN:
            _QTimer.singleShot(0, self.start_guided_tour)
        elif scope.scope_id == SCOPE_EDITOR and hasattr(self, "open_text_editor"):
            self.open_text_editor()
            _QTimer.singleShot(250, lambda: self._launch_child_tour("_editor_win", scope))
        elif scope.scope_id == SCOPE_QUANT_IDE and hasattr(self, "open_quant_ide"):
            self.open_quant_ide()
            _QTimer.singleShot(250, lambda: self._launch_child_tour("_quant_ide_win", scope))
        elif scope.scope_id == SCOPE_THESIS_STUDIO and hasattr(self, "open_thesis_studio"):
            self.open_thesis_studio()
            _QTimer.singleShot(250, lambda: self._launch_child_tour("_thesis_studio_win", scope))

    def open_button_guide(self) -> None:
        """Abre la guía buscable de botones, controles y atajos."""
        from ui.tour import show_button_guide  # noqa: PLC0415
        from ui.tour_catalog import ensure_registered, tour_state_path  # noqa: PLC0415

        ensure_registered()
        show_button_guide(
            self,
            state_path=tour_state_path(),
            on_start_scope=self._start_scope_from_guide,
        )

