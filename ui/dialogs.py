"""Diálogos de notas, detalles de libro, búsqueda global y repaso."""
from __future__ import annotations

import html
import time
from pathlib import Path

from PySide6.QtCore import QDate, QThreadPool, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSplitter,
    QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
)

from config import APP
from covers import detect_identifier_in_doc, make_cover, store_custom_cover
from latex import render_note_html
from lumen_core import (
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
        self.edit.setPlaceholderText("Escribe tu nota… Puedes usar $E=mc^2$ o $$\\int_a^b f(x)\\,dx$$")
        self.edit.setPlainText(note)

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

class BookDetailDialog(QDialog):
    readRequested = Signal(str)

    def __init__(self, parent, store: Store, path: str):
        super().__init__(parent)
        self.store = store
        self.path = path
        self.row = store.get(path)
        self._cover_path = self.row["custom_cover"] or ""
        self.setWindowTitle(self.row["title"])
        self.resize(680, 560)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(150, 210)
        self.cover_lbl.setAlignment(Qt.AlignCenter)
        self.cover_lbl.setObjectName("coverFrame")
        self._refresh_cover()
        b_cover = QPushButton("Cambiar portada…")
        b_cover.setFixedWidth(150)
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
        b_gen_bib.setToolTip("Genera una clave BibTeX a partir de autor, año y título")
        b_gen_bib.clicked.connect(self._generate_bibkey)
        b_copy_bib = QPushButton("Copiar BibTeX")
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
        b_detect.setToolTip("Busca un ISBN o DOI en las primeras páginas del archivo")
        b_detect.clicked.connect(self._detect_identifier)
        self.b_fetch = QPushButton("Buscar en línea")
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
        if self.row["due_date"]:
            self.due_e.setDate(QDate.fromString(
                time.strftime("%Y-%m-%d", time.localtime(self.row["due_date"])), "yyyy-MM-dd"))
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

        pct = int(round((self.row["progress"] or 0) * 100))
        info = QLabel(f"Progreso de lectura: {pct} %")
        info.setObjectName("mutedInfo")

        top = QHBoxLayout()
        top.addLayout(cover_col)
        col2 = QVBoxLayout()
        col2.addLayout(form)
        col2.addWidget(info)
        top.addLayout(col2, 1)

        self.b_read = QPushButton("Leer")
        self.b_read.setDefault(True)
        b_save = QPushButton("Guardar")
        b_close = QPushButton("Cerrar")
        btns = QHBoxLayout()
        btns.addWidget(b_save)
        btns.addStretch(1)
        btns.addWidget(b_close)
        btns.addWidget(self.b_read)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(btns)

        b_save.clicked.connect(self._save)
        b_close.clicked.connect(self.reject)
        self.b_read.clicked.connect(self._read)

        self._alive = True
        self.finished.connect(lambda _res: setattr(self, "_alive", False))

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
        found = detect_identifier_in_doc(self.path)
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
            resp = QMessageBox.question(
                self, APP,
                f"Resultado encontrado:\n\n«{meta.get('title', '')}»\n{meta.get('author', '')}"
                f"\n\n¿Reemplazar los datos actuales con estos?")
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
        pm = make_cover(self.path, self.title_e.text() if hasattr(self, "title_e") else self.row["title"],self._cover_path)
        self.cover_lbl.setPixmap(pm.scaled(146, 206, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _pick_cover(self):
        f, _ = QFileDialog.getOpenFileName(
            self, "Elegir imagen de portada", str(Path.home()),
            "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)")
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
            due = time.mktime((qd.year(), qd.month(), qd.day(), 0, 0, 0, 0, 0, -1))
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
        self.row = self.store.get(self.path)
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
        self.q.returnPressed.connect(self.do_search)
        b = QPushButton("Buscar")
        b.clicked.connect(self.do_search)
        top = QHBoxLayout()
        top.addWidget(self.q, 1)
        top.addWidget(b)

        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self._go)
        self.status = QLabel()

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.results, 1)
        lay.addWidget(self.status)
        self.q.setFocus()

    def do_search(self):
        text = self.q.text().strip()
        self.results.clear()
        if len(text) < 2:
            self.status.setText("Escribe al menos 2 caracteres.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            rows = self.store.search_library(text)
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
        path, page = it.data(Qt.UserRole)
        self.navigate.emit(path, page)
        self.accept()

class StudyReviewDialog(QDialog):
    """Reúne todas las anotaciones por materia o semestre y permite saltar al libro."""
    navigate = Signal(str, float)  # path, frac

    def __init__(self, parent, store: Store):
        super().__init__(parent)
        self.store = store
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
        self.tree.setColumnWidth(0, 520)
        self.tree.itemActivated.connect(self._go)
        self.tree.currentItemChanged.connect(self._show_detail)

        self.detail = QTextBrowser()
        self.detail.setStyleSheet("padding: 8px;")
        self.detail.setPlaceholderText("Selecciona una anotación para ver el detalle y sus fórmulas LaTeX.")

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 1)

        self.status_lbl = QLabel()
        b_exp = QPushButton("Exportar .md")
        b_exp.clicked.connect(self.export_filtered_md)
        b_open = QPushButton("Ir a esta página")
        b_open.clicked.connect(lambda: self._go(self.tree.currentItem()))
        b_close = QPushButton("Cerrar")
        b_close.clicked.connect(self.accept)

        bot = QHBoxLayout()
        bot.addWidget(self.status_lbl, 1)
        bot.addWidget(b_exp)
        bot.addWidget(b_open)
        bot.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        lay.addLayout(bot)

        self.subj_cb.currentIndexChanged.connect(self.refresh)
        self.sem_cb.currentIndexChanged.connect(self.refresh)
        self.search_e.textChanged.connect(self.refresh)
        self._theme = getattr(parent, "app_theme", "night")
        self._detail_gen = 0
        self._alive = True
        self.finished.connect(self._cancel_renders)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        subj = self.subj_cb.currentData()
        sem = self.sem_cb.currentData()
        q = self.search_e.text().lower().strip()

        by_book: dict[str, list] = {}
        count = 0
        for r in self.store.all_anns_with_books():
            if subj and (r["subject"] or "") != subj:
                continue
            if sem and (r["semester"] or "") != sem:
                continue
            hay = f"{r['book_title']} {r['text'] or ''} {r['note'] or ''}".lower()
            if q and q not in hay:
                continue
            by_book.setdefault(r["path"], []).append(r)
            count += 1

        kind_lbl = {"highlight": "Resaltado", "underline": "Subrayado", "strike": "Tachado"}
        for path, rows in by_book.items():
            title = rows[0]["book_title"]
            meta = " · ".join(x for x in (rows[0]["subject"], rows[0]["semester"]) if x)
            parent = QTreeWidgetItem([f"{title}" + (f" ({meta})" if meta else ""), f"{len(rows)}"])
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

    def _show_detail(self, it, _prev=None):
        self._detail_gen += 1
        gen = self._detail_gen
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            self.detail.clear()
            return
        pal = THEMES.get(self._theme, THEMES["night"])
        title = html.escape(data.get("book_title") or "")
        quote = html.escape(data.get("text") or "")
        note = data.get("note") or ""
        header = (
            f"<p><b>{title}</b></p>"
            f"<blockquote style='border-left:3px solid {pal['border']};"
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
        q = self.search_e.text().lower().strip()

        by_book: dict[str, list] = {}
        for r in self.store.all_anns_with_books():
            if subj and (r["subject"] or "") != subj:
                continue
            if sem and (r["semester"] or "") != sem:
                continue
            hay = f"{r['book_title']} {r['text'] or ''} {r['note'] or ''}".lower()
            if q and q not in hay:
                continue
            by_book.setdefault(r["path"], []).append(r)

        if not by_book:
            QMessageBox.information(self, APP, "No hay anotaciones visibles para exportar.")
            return

        dest, _ = QFileDialog.getSaveFileName(
            self, "Exportar repaso a Markdown",
            str(Path.home() / "repaso_anotaciones.md"), "Markdown (*.md)"
        )
        if not dest:
            return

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
                    lines.append(f"> {r['text']}")
                if r["note"]:
                    lines.append(f"\n**Nota:** {r['note']}")
                lines.append("")

        Path(dest).write_text("\n".join(lines), encoding="utf-8")
        QMessageBox.information(self, APP, f"Anotaciones exportadas en:\n{dest}")
