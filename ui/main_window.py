"""Ventana principal de Lumen: coordina biblioteca, lector, paneles y acciones."""
from __future__ import annotations

import csv
import json
import time
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QSettings, QTimer, QUrl, Qt
from PySide6.QtGui import (
    QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDockWidget, QFileDialog, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton, QSpinBox,
    QStackedWidget, QTabWidget, QToolBar, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from annotations import Ann, COLORS, COLOR_NAMES, spans_from_json, spans_to_json
from config import APP, EXTS
from lumen_core import format_bibtex
from ocr import find_tessdata
from paths import DATA
from store import Store, compute_file_hash
from theme import THEME_NAMES, THEME_ORDER, apply_palette, load_icon
from ui.dialogs import (
    BookDetailDialog, GlobalSearchDialog, NoteDialog, StudyReviewDialog,
)
from ui.library import Library
from ui.page_view import AnnotBar, PageView
from workers import TaskWorker, index_books_bg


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

        self._active_worker = None
        self._bg_queue: list[tuple] = []

        self.view = PageView()
        self.library = Library(self.store)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.library)
        self.stack.addWidget(self.view)
        self.setCentralWidget(self.stack)

        self._themed_icons: list[tuple[object, str]] = []

        self._build_toolbar()
        self._build_dock()
        self._build_annot_ui()
        self.status = QLabel()
        self.statusBar().addPermanentWidget(self.status)

        self.save_timer = QTimer(singleShot=True, interval=800)
        self.save_timer.timeout.connect(self._save_progress)

        self.library.openRequested.connect(self.open_book)
        self.library.detailRequested.connect(self.show_detail)
        self.library.addFilesRequested.connect(self.add_files_dialog)
        self.library.addFolderRequested.connect(self.add_folder_dialog)
        self.library.globalSearchRequested.connect(self.show_global_search)
        self.library.reindexRequested.connect(self.reindex_library)
        self.library.exportBibRequested.connect(self.export_library_bib)
        self.library.studyReviewRequested.connect(self.show_study_review)
        self.library.themeRequested.connect(self.cycle_app_theme)
        self.view.pageChanged.connect(self._on_page)
        self.view.linkActivated.connect(self._on_link_activated)

        self._act("Buscar en toda la biblioteca", self.show_global_search, "Ctrl+Shift+F",
                  "Buscar texto en todos los libros indexados")

        app_theme = self.settings.value("theme", "night")
        doc_theme = self.settings.value("doc_theme", app_theme)
        self.doc_theme = doc_theme if doc_theme in THEME_ORDER else "night"
        self.set_app_theme(app_theme if app_theme in THEME_ORDER else "night")
        self.set_doc_theme(self.doc_theme, notify=False)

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
        if lib_split is not None:
            self.library.split.restoreState(lib_split)

        self.show_library()

    def _bind_icon(self, target, filename: str):
        self._themed_icons.append((target, filename))
        return target

    def _refresh_icons(self, theme: str):
        for target, filename in self._themed_icons:
            target.setIcon(load_icon(filename, theme))
        doc_svg = {"day": "theme_day.svg", "sepia": "theme_sepia.svg", "night": "theme_night.svg"}[self.doc_theme]
        self.theme_act.setIcon(load_icon(doc_svg, theme))
        self.library.set_theme(theme)
        self.bar.set_theme(theme)
        for idx, svg in enumerate(("toc_index.svg", "bookmark.svg", "search_library.svg", "annotations.svg")):
            self.tabs.setTabIcon(idx, load_icon(svg, theme))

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
        if kind in (fitz.LINK_GOTO, fitz.LINK_NAMED):
            target = lnk.get("page")
            if isinstance(target, int) and 0 <= target < self.view.n:
                self._record_jump(self.view.current_page(), target)
                to = lnk.get("to")
                if to is not None and getattr(to, "y", 0) > 5:
                    max_y = self.view.base[target][1] if target < len(self.view.base) else float(to.y)
                    ty = max(0.0, min(float(to.y), max_y))
                    self.view.go_to_rect(target, fitz.Rect(0, ty, 1, ty + 1))
                else:
                    self.view.go_to(target)
                self.statusBar().showMessage(f"Enlace → página {target + 1} (Alt+Z para volver)", 3000)
        elif kind == fitz.LINK_URI and lnk.get("uri"):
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
        tessdata, avail = find_tessdata()
        if not tessdata:
            QMessageBox.warning(
                self, APP,
                "No se encontró la carpeta tessdata de Tesseract ni archivos .traineddata.\n\n"
                "Instala los paquetes de idioma según tu distribución:\n"
                "• Arch / Manjaro: sudo pacman -S tesseract tesseract-data-spa tesseract-data-eng\n"
                "• Ubuntu / Debian: sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng",
            )
            return

        langs = []
        if "spa" in avail and "eng" in avail:
            langs.append("spa+eng")
        for code in ("spa", "eng", "fra", "deu", "por"):
            if code in avail:
                langs.append(code)
        for code in avail:
            if code not in langs:
                langs.append(code)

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

        suggested = str(Path(self.path).with_name(Path(self.path).stem + "_ocr.pdf"))
        dest, _ = QFileDialog.getSaveFileName(
            self, "Guardar PDF con OCR", suggested, "PDF (*.pdf)"
        )
        if not dest:
            return
        if Path(dest).resolve() == Path(self.path).resolve():
            QMessageBox.warning(self, APP, "Elige un nombre distinto para no sobrescribir el original.")
            return

        src_path = self.path

        def task(emit_cb, cancel_cb):
            src = fitz.open(src_path)
            out = fitz.open()
            n = src.page_count
            try:
                for i in range(n):
                    if cancel_cb():
                        break
                    page = src.load_page(i)
                    pix = page.get_pixmap(dpi=dpi, alpha=False)
                    pdf_bytes = pix.pdfocr_tobytes(language=lang, tessdata=tessdata)
                    part = fitz.open("pdf", pdf_bytes)
                    out.insert_pdf(part)
                    part.close()
                    emit_cb(i + 1, n, f"Aplicando OCR: página {i + 1} de {n}…")
                if cancel_cb():
                    return 0
                out.save(dest, garbage=3, deflate=True)
            finally:
                out.close()
                src.close()
            return n

        def done(n):
            if n <= 0:
                self.statusBar().showMessage("OCR cancelado", 4000)
                return
            self.add_paths([dest])
            self.statusBar().showMessage(f"OCR completado ({n} páginas): {dest}", 6000)
            self.open_path(dest)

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
        self.addToolBar(tb)

        def add_tb(text, slot, shortcut=None, tip=None, icon_svg=None):
            a = self._act(text, slot, shortcut, tip)
            if icon_svg:
                self._bind_icon(a, icon_svg)
            tb.addAction(a)
            return a

        add_tb("Biblioteca", self.show_library, "Alt+Left", "Volver a la biblioteca", "back_library.svg")
        add_tb("Panel", self.toggle_dock, "F9", "Índice, marcadores y búsqueda", "sidebar_panel.svg")
        tb.addSeparator()

        self.spin = QSpinBox()
        self.spin.setKeyboardTracking(False)
        self.spin.setMinimum(1)
        self.spin.valueChanged.connect(lambda v: self.view.go_to(v - 1))
        self.total_lbl = QLabel(" / 0 ")
        tb.addWidget(self.spin)
        tb.addWidget(self.total_lbl)

        add_tb("Ir a…", self.goto_dialog, "Ctrl+G", "Ir a página o porcentaje", "goto_page.svg")
        add_tb("Atrás", self.nav_back, "Alt+Z", "Volver a la página anterior", "nav_back.svg")
        add_tb("Adelante", self.nav_forward, "Alt+X", "Ir a la página siguiente del historial", "nav_forward.svg")
        self._act("Siguiente coincidencia", self.next_hit, "F3")
        self._act("Coincidencia anterior", self.prev_hit, "Shift+F3")

        tb.addSeparator()
        add_tb("Alejar", lambda: self.view.set_zoom(self.view.zoom / 1.15), "Ctrl+-", "Alejar", "zoom_out.svg")
        add_tb("Acercar", lambda: self.view.set_zoom(self.view.zoom * 1.15), "Ctrl+=", "Acercar", "zoom_in.svg")
        add_tb("Ajustar", self.view.fit_width, "Ctrl+0", "Ajustar al ancho", "fit_width.svg")
        add_tb("Ajustar pág.", self.fit_page_action, "Ctrl+9",
               "Ajustar a página completa", "fit_page.svg")

        tb.addSeparator()
        add_tb("Reducir texto", lambda: self.change_font(-1), "Ctrl+[", "Texto más pequeño (EPUB/MOBI/FB2/TXT)", "font_dec.svg")
        add_tb("Aumentar texto", lambda: self.change_font(+1), "Ctrl+]", "Texto más grande (EPUB/MOBI/FB2/TXT)", "font_inc.svg")

        tb.addSeparator()
        self.theme_act = self._act("PDF: Noche", self.cycle_doc_theme, "T",
                                   "Cambiar tema solo del documento (sin cambiar la app)")
        tb.addAction(self.theme_act)
        add_tb("Subrayar", self.quick_underline, "Ctrl+U",
               "Subrayar selección (línea debajo del texto)", "underline.svg")
        add_tb("Marcador", self.add_bookmark, "Ctrl+D", "Añadir marcador", "bookmark.svg")
        add_tb("Anotaciones", self.show_annots, "Ctrl+Shift+A", "Ver todas las anotaciones", "annotations.svg")
        add_tb("Metadatos", self.edit_current_metadata, "Ctrl+E",
               "Editar materia, semestre, etiquetas y tareas de este libro", "metadata.svg")
        add_tb("OCR", self.run_ocr_current, "Ctrl+Shift+O",
               "Aplicar OCR con Tesseract a un PDF escaneado", "ocr.svg")

        self.act_double = QAction("Vista doble", self, checkable=True)
        self.act_double.setToolTip("Mostrar dos páginas lado a lado (libro abierto)")
        self.act_double.toggled.connect(self.toggle_double_page)
        self._bind_icon(self.act_double, "double_page.svg")
        tb.addAction(self.act_double)
        self.act_cover_offset = QAction("Portada sola", self, checkable=True)
        self.act_cover_offset.setToolTip("En vista doble, mostrar la portada en una fila individual")
        self.act_cover_offset.toggled.connect(self.toggle_cover_offset)
        tb.addAction(self.act_cover_offset)

        self._act("Resaltar selección", self.quick_highlight, "Ctrl+H")
        self._act("Nota en la selección", self.quick_note, "Ctrl+Shift+N")
        self._act("Buscar", self.focus_search, "Ctrl+F")
        self._act("Pantalla completa", self.toggle_fullscreen, "F11")
        self._act("Salir", self.on_escape, "Esc")
        self._act("Abrir archivo", self.open_file_dialog, "Ctrl+O")

    def _build_dock(self):
        self.dock = QDockWidget("Panel", self)
        self.dock.setObjectName("sidebarDock")
        self.dock.setFeatures(QDockWidget.DockWidgetClosable)
        tabs = QTabWidget()

        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.itemActivated.connect(lambda it, _: self._go_toc(it))
        self.toc.itemClicked.connect(lambda it, _: self._go_toc(it))
        tabs.addTab(self.toc, "Contenido")

        self.bm = QListWidget()
        self.bm.itemActivated.connect(self._go_bookmark)
        self.bm.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bm.customContextMenuRequested.connect(self._bookmark_menu)
        tabs.addTab(self.bm, "Marcadores")

        sw = QWidget()
        sl = QVBoxLayout(sw)
        self.q = QLineEdit(placeholderText="Buscar en el documento…")
        self.q.setClearButtonEnabled(True)
        self.q.returnPressed.connect(self.do_search)
        nav_s = QHBoxLayout()
        b_prev = QPushButton("Anterior")
        b_next = QPushButton("Siguiente")
        b_prev.clicked.connect(self.prev_hit)
        b_next.clicked.connect(self.next_hit)
        nav_s.addWidget(b_prev)
        nav_s.addWidget(b_next)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self._go_hit)
        self.results.itemClicked.connect(self._go_hit)
        sl.addWidget(self.q)
        sl.addLayout(nav_s)
        sl.addWidget(self.results)
        tabs.addTab(sw, "Buscar")

        aw = QWidget()
        al = QVBoxLayout(aw)
        self.ann_list = QListWidget()
        self.ann_list.setWordWrap(True)
        self.ann_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ann_list.itemActivated.connect(self._go_ann)
        self.ann_list.itemClicked.connect(self._go_ann)
        self.ann_list.customContextMenuRequested.connect(self._ann_menu)
        b_md = self._bind_icon(QPushButton("Exportar a Markdown"), "export_file.svg")
        b_json = self._bind_icon(QPushButton("Exportar a JSON"), "export_file.svg")
        b_csv = self._bind_icon(QPushButton("Exportar a CSV"), "export_file.svg")
        b_imp_json = self._bind_icon(QPushButton("Importar JSON"), "import_file.svg")
        b_pdf = self._bind_icon(QPushButton("Guardar PDF con anotaciones"), "export_file.svg")
        b_md.clicked.connect(lambda: self.export_markdown())
        b_json.clicked.connect(lambda: self.export_json())
        b_csv.clicked.connect(lambda: self.export_csv())
        b_imp_json.clicked.connect(self.import_json)
        b_pdf.clicked.connect(lambda: self.export_pdf())

        exp_row = QHBoxLayout()
        exp_row.addWidget(b_json)
        exp_row.addWidget(b_csv)
        exp_row.addWidget(b_imp_json)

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
        f_row.addWidget(self.ann_filter_color, 1)
        f_row.addWidget(self.ann_filter_kind, 1)
        self.ann_filter_color.currentIndexChanged.connect(self._refresh_ann_list)
        self.ann_filter_kind.currentIndexChanged.connect(self._refresh_ann_list)

        al.addLayout(f_row)
        al.addWidget(self.ann_list, 1)
        al.addWidget(b_md)
        al.addLayout(exp_row)
        al.addWidget(b_pdf)
        tabs.addTab(aw, "Anotaciones")

        self.tabs = tabs
        self.dock.setWidget(tabs)
        self.dock.setMinimumWidth(240)
        self.dock.setMaximumWidth(320)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock)

    # --- modos ---
    def show_library(self):
        self.close_book()
        self.library.refresh()
        self.stack.setCurrentWidget(self.library)
        self.tb.hide()
        self.dock.hide()
        self.status.setText("")
        self.setWindowTitle(APP)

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
        else:
            self.showFullScreen()
            self.tb.hide()
            self.dock.hide()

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
    def add_paths(self, paths):
        files = []
        for p in map(Path, paths):
            if p.is_dir():
                files += [f for f in p.rglob("*") if f.suffix.lower() in EXTS]
            elif p.suffix.lower() in EXTS:
                files.append(p)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        added = 0
        skipped_dup = 0
        new_paths: list[str] = []
        relink_candidates: list[tuple[str, str, str, str, str]] = []  # old, new, digest, title, author
        try:
            for f in files:
                try:
                    resolved = str(f.resolve())
                    digest = compute_file_hash(resolved)
                    existing_same_path = self.store.get(resolved)
                    if existing_same_path:
                        if digest and not (existing_same_path["content_hash"] or ""):
                            self.store.set_content_hash(resolved, digest)
                        continue
                    d = fitz.open(str(f))
                    meta = d.metadata or {}
                    title = (meta.get("title") or "").strip() or f.stem
                    author = (meta.get("author") or "").strip()
                    d.close()
                    matches = self.store.find_by_hash(digest, exclude_path=resolved) if digest else []
                    alive_dup = [m for m in matches if Path(m["path"]).exists()]
                    missing_dup = [m for m in matches if not Path(m["path"]).exists()]
                    if alive_dup:
                        skipped_dup += 1
                        continue
                    if missing_dup:
                        relink_candidates.append((missing_dup[0]["path"], resolved, digest, title, author))
                        continue
                    self.store.upsert(resolved, title, author, content_hash=digest)
                    new_paths.append(resolved)
                    added += 1
                except Exception:
                    continue
        finally:
            QApplication.restoreOverrideCursor()

        relocated = 0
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
            for old_p, new_p, digest, title, author in relink_candidates:
                if resp == QMessageBox.Yes:
                    try:
                        self.store.relocate_book(old_p, new_p, digest)
                        relocated += 1
                    except ValueError:
                        self.store.upsert(new_p, title, author, content_hash=digest)
                        new_paths.append(new_p)
                        added += 1
                else:
                    self.store.upsert(new_p, title, author, content_hash=digest)
                    new_paths.append(new_p)
                    added += 1

        self.library.rebuild_filters()
        self.library.refresh()
        parts = [f"{added} libro(s) agregado(s)"]
        if relocated:
            parts.append(f"{relocated} reubicado(s)")
        if skipped_dup:
            parts.append(f"{skipped_dup} duplicado(s) omitido(s)")
        self.statusBar().showMessage(" · ".join(parts), 5000)
        if new_paths:
            self._index_paths_in_background(new_paths)
        return added
    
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

    def open_file_dialog(self):
        flt = "Documentos (" + " ".join("*" + e for e in sorted(EXTS)) + ")"
        f, _ = QFileDialog.getOpenFileName(self, "Abrir", str(Path.home()), flt)
        if f:
            self.open_path(f)

    def open_path(self, path):
        path = str(Path(path).resolve())
        if not self.store.get(path):
            self.add_paths([path])
        self.open_book(path)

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

        def _on_progress(cur, tot, msg):
            if tot > 0:
                dlg.setMaximum(tot)
                dlg.setValue(cur)
            dlg.setLabelText(msg)

        def _cleanup():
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
        worker.start()

    def reindex_library(self):
        paths = [r["path"] for r in self.store.all() if self.store.needs_reindex(r["path"])]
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
        Path(dest).write_text("\n\n".join(entries) + "\n", encoding="utf-8")
        self.statusBar().showMessage(f"{len(entries)} referencia(s) exportada(s) a {dest}", 6000)

    def show_detail(self, path: str):
        dlg = BookDetailDialog(self, self.store, path)
        dlg.readRequested.connect(self.open_book)
        dlg.exec()
        self.library.rebuild_filters()
        self.library.refresh()

    def edit_current_metadata(self):
        if not self.path:
            return
        dlg = BookDetailDialog(self, self.store, self.path)
        dlg.b_read.setText("Seguir leyendo")
        dlg.readRequested.connect(lambda _p: None)
        dlg.exec()
        row = self.store.get(self.path)
        self.setWindowTitle(f"{row['title']} — {APP}")
        self.library.rebuild_filters()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # --- abrir y cerrar ---
    def open_book(self, path: str):
        pw = ""
        try:
            doc = fitz.open(path)
            if doc.needs_pass:
                pw, ok = QInputDialog.getText(self, "Documento protegido", "Contraseña:",
                                              QLineEdit.Password)
                if not ok or not doc.authenticate(pw):
                    raise ValueError("Contraseña incorrecta.")
            if doc.page_count == 0:
                raise ValueError("El documento no tiene páginas.")
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo abrir el archivo:\n{ex}")
            return
        self.close_book()
        row = self.store.get(path)
        self.doc, self.path = doc, path
        self._pw = pw
        self.store.touch(path)
        self.view.fontsize = row["fontsize"]
        self.setWindowTitle(f"{row['title']} — {APP}")
        self.stack.setCurrentWidget(self.view)
        if not self.isFullScreen():
            self.tb.show()
            self.dock.setVisible(self._dock_pref)
        self.results.clear()
        self.hit_list = []
        QTimer.singleShot(0, lambda: self._finish_open(row["progress"]))
        self.view.setFocus()

    def _finish_open(self, progress: float):
        if not self.doc:
            return
        self.view.set_document(self.doc)
        n = self.view.n
        self.spin.setMaximum(n)
        self.total_lbl.setText(f" / {n} ")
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

    def close_book(self):
        if self.doc is not None:
            self._save_progress()
            self.doc.close()
        self.doc, self.path = None, None
        self._ann_undo.clear()
        self._ann_redo.clear()
        self.view.clear()

    def closeEvent(self, e):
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
        self.settings.sync()
        self.close_book()
        super().closeEvent(e)

    # --- progreso ---
    def _frac(self) -> float:
        n = self.view.n
        return self.view.current_page() / (n - 1) if n > 1 else 0.0

    def _on_page(self, p: int):
        n = self.view.n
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
        self.tabs.setTabText(0, "Contenido" if entries else "Contenido (vacío)")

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
        self.tabs.setCurrentIndex(1)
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
        self.tabs.setCurrentIndex(2)
        self.q.setFocus()
        self.q.selectAll()

    def do_search(self):
        text = self.q.text().strip()
        self.results.clear()
        self.view.hits.clear()
        self.view.current_hit = None
        self.hit_list = []
        if not self.doc or len(text) < 2:
            self.view.viewport().update()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for i in range(self.view.n):
                rects = self.doc.load_page(i).search_for(text)
                if rects:
                    self.view.hits[i] = rects
                    page = self.doc.load_page(i)
                    for k, r in enumerate(rects):
                        try:
                            ctx = page.get_textbox(fitz.Rect(r.x0 - 90, r.y0 - 2, r.x1 + 90, r.y1 + 2))
                            ctx = " ".join(ctx.split())
                        except Exception:
                            ctx = text
                        it = QListWidgetItem(f"p. {i + 1} — {ctx}")
                        it.setData(Qt.UserRole, (i, k))
                        self.results.addItem(it)
                        self.hit_list.append((i, k))
                if i % 25 == 0:
                    QApplication.processEvents()
                if len(self.hit_list) >= 800:
                    break
        finally:
            QApplication.restoreOverrideCursor()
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
        self.tabs.setTabText(3, tab_lbl)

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
            self.tabs.setCurrentIndex(3)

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
        a_del = m.addAction("Eliminar anotación")
        act = m.exec(self.ann_list.mapToGlobal(pos))
        if act == a_note:
            dlg = NoteDialog(self, a.text, a.note)
            if dlg.exec() == QDialog.Accepted:
                self._update_ann(a, note=dlg.text())
        elif act == a_del:
            self._delete_ann(a)

    def export_markdown(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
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
        Path(dest).write_text("\n".join(lines), encoding="utf-8")
        self.statusBar().showMessage(f"Anotaciones exportadas: {dest}", 6000)

    def export_json(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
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
        Path(dest).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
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
            items = data.get("annotations", [])
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo leer el archivo JSON:\n{ex}")
            return

        existing = {
            (a.kind, round(a.frac, 4), a.text.strip()) for a in self.anns
        }
        imported = 0
        for item in items:
            kind = item.get("kind", "highlight")
            color = item.get("color", "yellow")
            text = (item.get("text") or "").strip()
            note = item.get("note") or ""
            frac = float(item.get("frac") or 0.0)
            fontsize = float(item.get("fontsize") or self.view.fontsize)
            if (kind, round(frac, 4), text) in existing:
                continue
            raw_rects = item.get("rects") or {}
            spans = {int(p): [fitz.Rect(*r) for r in rs] for p, rs in raw_rects.items()}
            self.store.add_ann(self.path, kind, color, text, note, frac, fontsize, spans)
            imported += 1

        self._reload_annots()
        self.statusBar().showMessage(f"{imported} anotación(es) importada(s)", 5000)

    def export_csv(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.csv"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones a CSV", suggested,
                                                  "CSV (*.csv)")
            if not dest:
                return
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
        try:
            d = fitz.open(self.path)
            if d.needs_pass:
                d.authenticate(self._pw)
            for a in self.anns:
                rgb = tuple(c / 255 for c in COLORS.get(a.color, COLORS["yellow"]))
                add = {"highlight": "add_highlight_annot", "underline": "add_underline_annot",
                       "strike": "add_strikeout_annot"}[a.kind]
                last = max(a.spans) if a.spans else None
                for p, rects in a.spans.items():
                    page = d[p]
                    an = getattr(page, add)(quads=rects)
                    an.set_colors(stroke=rgb)
                    if a.note and p == last:
                        an.set_info(content=a.note)
                    an.update()
            d.save(dest, garbage=3, deflate=True)
            d.close()
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el PDF:\n{ex}")
            return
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
                self.view.go_to(round(float(txt[:-1]) / 100 * (self.view.n - 1)))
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
        self.total_lbl.setText(f" / {n} ")
        self._rebuild_toc()
        self.store.set_font(self.path, size)
        self._reload_annots()
        self._on_page(self.view.current_page())
        self.statusBar().showMessage(f"Tamaño de texto: {size:g}", 2500)

    def set_app_theme(self, theme: str):
        if theme not in THEME_ORDER:
            theme = "night"
        self.app_theme = theme
        apply_palette(QApplication.instance(), theme)
        self.settings.setValue("theme", theme)
        self._refresh_icons(theme)



    def cycle_app_theme(self):
        cur = self.app_theme if self.app_theme in THEME_ORDER else "night"
        nxt = THEME_ORDER[(THEME_ORDER.index(cur) + 1) % len(THEME_ORDER)]
        self.set_app_theme(nxt)

    def set_doc_theme(self, theme: str, notify: bool = True):
        if theme not in THEME_ORDER:
            theme = "night"
        self.doc_theme = theme
        self.view.set_theme(theme)
        self.theme_act.setText(f"PDF: {THEME_NAMES[theme]}")
        doc_svg = {"day": "theme_day.svg", "sepia": "theme_sepia.svg", "night": "theme_night.svg"}[theme]
        self.theme_act.setIcon(load_icon(doc_svg, self.app_theme))
        self.settings.setValue("doc_theme", theme)
        if notify and self.doc is not None:
            self.statusBar().showMessage(f"Tema del documento: {THEME_NAMES[theme]}", 2500)

    def cycle_doc_theme(self):
        if self.doc is None:
            self.cycle_app_theme()
            return
        cur = self.doc_theme if self.doc_theme in THEME_ORDER else "night"
        nxt = THEME_ORDER[(THEME_ORDER.index(cur) + 1) % len(THEME_ORDER)]
        self.set_doc_theme(nxt)
