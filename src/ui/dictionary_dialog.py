"""Diálogo no modal de Diccionario offline para ArfeX."""
from __future__ import annotations

import html
from pathlib import Path
from typing import Iterable

from dictionary import (
    DictionaryEntry,
    DictionaryInfo,
    DictionaryStore,
    LookupRecord,
    clean_selected_term,
    normalize_term,
)

_MATCH_LABELS = {
    "exact": "Exacta",
    "lemma": "Lema",
    "prefix": "Prefijo",
    "fts": "En definición",
}


def match_badge_label(match_type: str) -> str:
    """Etiqueta legible en español para el tipo de coincidencia."""
    return _MATCH_LABELS.get(match_type, match_type)


def format_entries_html(
    query: str,
    entries: Iterable[DictionaryEntry],
    *,
    has_dictionaries: bool = True,
) -> str:
    """Renderiza resultados de diccionario como HTML seguro para QTextBrowser."""
    items = list(entries)
    q_clean = clean_selected_term(query)

    if not has_dictionaries:
        return (
            "<p style='color:#6b7280;'>Todavía no hay diccionarios importados.</p>"
            "<p>Abre la pestaña <b>Diccionarios</b> y pulsa "
            "<b>Importar (.json / .csv / .tsv)…</b> para cargar uno local.</p>"
        )

    if not q_clean:
        return (
            "<p style='color:#6b7280;'>Escribe una palabra o expresión y pulsa "
            "<b>Buscar</b> (o presiona Enter).</p>"
        )

    if not items:
        return (
            f"<p>No se encontraron entradas para <b>{html.escape(q_clean)}</b>.</p>"
            "<p style='color:#6b7280;'>Prueba quitando el filtro de idioma o "
            "buscando la raíz/infinitivo de la palabra.</p>"
        )

    blocks: list[str] = []
    for entry in items:
        term_h = html.escape(entry.term)
        def_h = html.escape(entry.definition).replace("\n", "<br>")
        dict_h = html.escape(entry.dictionary_name)
        badge_h = html.escape(match_badge_label(entry.match_type))

        meta_parts: list[str] = []
        if entry.pos:
            meta_parts.append(f"<i>{html.escape(entry.pos)}</i>")
        if entry.lang:
            meta_parts.append(f"[{html.escape(entry.lang)}]")
        meta_parts.append(f"<span style='color:#6b7280;'>{badge_h} · {dict_h}</span>")
        meta_h = " ".join(meta_parts)

        ex_html = ""
        if entry.examples:
            ex_lines = [html.escape(x) for x in entry.examples.splitlines() if x.strip()]
            if ex_lines:
                ex_html = (
                    "<div style='margin-top:4px; color:#4b5563; font-style:italic;'>"
                    + "<br>".join(f"• {ln}" for ln in ex_lines)
                    + "</div>"
                )

        blocks.append(
            "<div style='margin-bottom:12px; padding-bottom:8px; "
            "border-bottom:1px solid #d1d5db;'>"
            f"<div style='font-size:15px;'><b>{term_h}</b></div>"
            f"<div style='font-size:11px; margin-bottom:4px;'>{meta_h}</div>"
            f"<div>{def_h}</div>"
            f"{ex_html}"
            "</div>"
        )
    return "\n".join(blocks)


def open_dictionary_dialog(
    parent=None,
    *,
    db_path: str | Path,
    initial_term: str = "",
    book_path: str = "",
):
    """Crea o reutiliza el diálogo no modal de Diccionario en el padre."""
    existing = getattr(parent, "_dict_dlg", None) if parent is not None else None
    if existing is not None:
        if book_path:
            existing.set_book_path(book_path)
        if initial_term:
            existing.lookup_term(initial_term, record_history=True)
        else:
            existing.refresh_all()
        existing.show()
        existing.raise_()
        existing.activateWindow()
        return existing

    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtWidgets import (  # noqa: PLC0415
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QDialogButtonBox,
        QFileDialog,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QMessageBox,
        QPushButton,
        QTabWidget,
        QTextBrowser,
        QVBoxLayout,
        QWidget,
    )

    class DictionaryDialog(QDialog):
        def __init__(self, store: DictionaryStore, dlg_parent=None, current_book: str = ""):
            super().__init__(dlg_parent)
            self.store = store
            self._book_path = current_book
            self._current_term = ""
            self._saved_norms: set[str] = set()

            self.setWindowTitle("Diccionario — ArfeX")
            self.resize(560, 480)
            self.setModal(False)

            root = QVBoxLayout(self)
            self.tabs = QTabWidget(self)
            root.addWidget(self.tabs, 1)

            # --- Pestaña 1: Buscar ---
            tab_search = QWidget()
            s_lay = QVBoxLayout(tab_search)

            row_top = QHBoxLayout()
            self.ed_query = QLineEdit()
            self.ed_query.setPlaceholderText("Buscar palabra o expresión…")
            self.ed_query.setClearButtonEnabled(True)
            self.cb_lang = QComboBox()
            self.cb_lang.setToolTip("Filtrar por idioma")
            self.btn_search = QPushButton("Buscar")
            self.btn_save = QPushButton("☆ Guardar")
            self.btn_save.setEnabled(False)
            row_top.addWidget(self.ed_query, 1)
            row_top.addWidget(self.cb_lang)
            row_top.addWidget(self.btn_search)
            row_top.addWidget(self.btn_save)
            s_lay.addLayout(row_top)

            self.view_results = QTextBrowser()
            self.view_results.setOpenExternalLinks(False)
            s_lay.addWidget(self.view_results, 1)

            self.lbl_status = QLabel("")
            self.lbl_status.setStyleSheet("color: #6b7280; font-size: 12px;")
            s_lay.addWidget(self.lbl_status)
            self.tabs.addTab(tab_search, "Buscar")

            # --- Pestaña 2: Historial / Guardadas ---
            tab_hist = QWidget()
            h_lay = QVBoxLayout(tab_hist)
            h_top = QHBoxLayout()
            self.chk_saved_only = QCheckBox("Solo palabras guardadas")
            self.btn_hist_lookup = QPushButton("Buscar seleccionada")
            self.btn_hist_toggle = QPushButton("Guardar / Quitar")
            h_top.addWidget(self.chk_saved_only)
            h_top.addStretch(1)
            h_top.addWidget(self.btn_hist_lookup)
            h_top.addWidget(self.btn_hist_toggle)
            h_lay.addLayout(h_top)

            self.list_history = QListWidget()
            h_lay.addWidget(self.list_history, 1)
            self.tabs.addTab(tab_hist, "Historial")

            # --- Pestaña 3: Diccionarios ---
            tab_dicts = QWidget()
            d_lay = QVBoxLayout(tab_dicts)
            d_info = QLabel(
                "Importa diccionarios o glosarios offline en formato <b>JSON</b>, "
                "<b>CSV</b> o <b>TSV</b>. Todo se guarda localmente en "
                f"<code>{html.escape(self.store.db_path.name)}</code>."
            )
            d_info.setWordWrap(True)
            d_lay.addWidget(d_info)

            self.list_dicts = QListWidget()
            d_lay.addWidget(self.list_dicts, 1)

            d_btns = QHBoxLayout()
            self.btn_import = QPushButton("Importar (.json / .csv / .tsv)…")
            self.btn_delete = QPushButton("Eliminar seleccionado")
            d_btns.addWidget(self.btn_import)
            d_btns.addStretch(1)
            d_btns.addWidget(self.btn_delete)
            d_lay.addLayout(d_btns)
            self.tabs.addTab(tab_dicts, "Diccionarios")

            # --- Conexiones ---
            self.ed_query.returnPressed.connect(self._on_search_clicked)
            self.btn_search.clicked.connect(self._on_search_clicked)
            self.cb_lang.currentIndexChanged.connect(self._on_lang_changed)
            self.btn_save.clicked.connect(self._on_toggle_save_current)

            self.chk_saved_only.toggled.connect(self.refresh_history)
            self.btn_hist_lookup.clicked.connect(self._on_history_lookup)
            self.list_history.itemDoubleClicked.connect(lambda _it: self._on_history_lookup())
            self.btn_hist_toggle.clicked.connect(self._on_history_toggle_save)

            self.btn_import.clicked.connect(self._on_import_clicked)
            self.btn_delete.clicked.connect(self._on_delete_clicked)

            self.refresh_all()

        def set_book_path(self, path: str) -> None:
            self._book_path = path

        def _selected_lang(self) -> str | None:
            data = self.cb_lang.currentData()
            return str(data) if data else None

        def _refresh_langs(self, dicts: list[DictionaryInfo]) -> None:
            prev = self.cb_lang.currentData()
            langs = sorted({d.lang for d in dicts if d.lang})
            self.cb_lang.blockSignals(True)
            self.cb_lang.clear()
            self.cb_lang.addItem("Todos los idiomas", "")
            for code in langs:
                self.cb_lang.addItem(code.upper(), code)
            idx = self.cb_lang.findData(prev)
            self.cb_lang.setCurrentIndex(idx if idx >= 0 else 0)
            self.cb_lang.blockSignals(False)

        def refresh_dicts(self) -> None:
            dicts = self.store.list_dictionaries()
            self._refresh_langs(dicts)
            self.list_dicts.clear()
            for info in dicts:
                lang_tag = f" [{info.lang}]" if info.lang else ""
                item = QListWidgetItem(
                    f"{info.name}{lang_tag} — {info.entries_count} entradas"
                )
                item.setData(Qt.UserRole, info.id)
                item.setToolTip(f"Origen: {info.source_path}\nImportado: {info.imported_at}")
                self.list_dicts.addItem(item)
            self.btn_delete.setEnabled(bool(dicts))

        def refresh_history(self) -> None:
            all_hist = self.store.list_history(saved_only=False, limit=200)
            self._saved_norms = {r.normalized for r in all_hist if r.saved}
            shown: list[LookupRecord] = (
                [r for r in all_hist if r.saved] if self.chk_saved_only.isChecked() else all_hist
            )
            self.list_history.clear()
            for rec in shown:
                star = "★ " if rec.saved else "☆ "
                lang_tag = f" [{rec.lang}]" if rec.lang else ""
                item = QListWidgetItem(f"{star}{rec.term}{lang_tag}  (×{rec.count})")
                item.setData(Qt.UserRole, (rec.term, rec.lang, rec.saved))
                self.list_history.addItem(item)
            self._sync_save_button()

        def refresh_all(self) -> None:
            self.refresh_dicts()
            self.refresh_history()
            has_dicts = self.store.total_entries() > 0
            if not self._current_term:
                self.view_results.setHtml(format_entries_html("", [], has_dictionaries=has_dicts))
                self.lbl_status.setText(
                    f"{self.store.total_entries()} entradas disponibles en local."
                    if has_dicts
                    else "Sin diccionarios importados."
                )

        def _sync_save_button(self) -> None:
            norm = normalize_term(self._current_term)
            if not norm:
                self.btn_save.setEnabled(False)
                self.btn_save.setText("☆ Guardar")
                return
            self.btn_save.setEnabled(True)
            self.btn_save.setText("★ Guardada" if norm in self._saved_norms else "☆ Guardar")

        def lookup_term(self, term: str, *, record_history: bool = True) -> None:
            cleaned = clean_selected_term(term)
            self.tabs.setCurrentIndex(0)
            self.ed_query.setText(cleaned)
            self._current_term = cleaned
            has_dicts = self.store.total_entries() > 0
            if not cleaned:
                self.view_results.setHtml(format_entries_html("", [], has_dictionaries=has_dicts))
                self.lbl_status.setText("")
                self._sync_save_button()
                return
            entries = self.store.lookup(
                cleaned,
                lang=self._selected_lang(),
                limit=20,
                record_history=record_history and has_dicts,
                book_path=self._book_path,
            )
            self.view_results.setHtml(
                format_entries_html(cleaned, entries, has_dictionaries=has_dicts)
            )
            self.lbl_status.setText(
                f"{len(entries)} resultado(s) para «{cleaned}»."
                if entries
                else (f"Sin resultados para «{cleaned}»." if has_dicts else "Importa un diccionario primero.")
            )
            if record_history and has_dicts:
                self.refresh_history()
            else:
                self._sync_save_button()

        def _on_search_clicked(self) -> None:
            self.lookup_term(self.ed_query.text(), record_history=True)

        def _on_lang_changed(self) -> None:
            if self._current_term:
                self.lookup_term(self._current_term, record_history=False)

        def _on_toggle_save_current(self) -> None:
            norm = normalize_term(self._current_term)
            if not norm:
                return
            new_state = norm not in self._saved_norms
            self.store.set_saved(
                self._current_term,
                new_state,
                lang=self._selected_lang() or "",
                book_path=self._book_path,
            )
            self.refresh_history()

        def _on_history_lookup(self) -> None:
            item = self.list_history.currentItem()
            if item is None:
                return
            term, _lang, _saved = item.data(Qt.UserRole)
            self.lookup_term(term, record_history=False)

        def _on_history_toggle_save(self) -> None:
            item = self.list_history.currentItem()
            if item is None:
                return
            term, lang, saved = item.data(Qt.UserRole)
            self.store.set_saved(term, not saved, lang=lang, book_path=self._book_path)
            self.refresh_history()

        def _on_import_clicked(self) -> None:
            file_path, _ = QFileDialog.getOpenFileName(
                self,
                "Importar diccionario o glosario offline",
                "",
                "Diccionarios (*.json *.csv *.tsv *.tab *.txt);;Todos (*)",
            )
            if not file_path:
                return
            src = Path(file_path)

            meta = QDialog(self)
            meta.setWindowTitle("Opciones de importación")
            form = QFormLayout(meta)
            ed_name = QLineEdit(src.stem)
            ed_lang = QLineEdit()
            ed_lang.setPlaceholderText("ej. es, en (opcional)")
            form.addRow("Nombre:", ed_name)
            form.addRow("Idioma por defecto:", ed_lang)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.button(QDialogButtonBox.Ok).setText("Importar")
            bb.button(QDialogButtonBox.Cancel).setText("Cancelar")
            bb.accepted.connect(meta.accept)
            bb.rejected.connect(meta.reject)
            form.addRow(bb)
            if meta.exec() != QDialog.Accepted:
                return

            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                info = self.store.import_file(
                    src,
                    name=ed_name.text().strip() or src.stem,
                    lang=ed_lang.text().strip().lower(),
                )
            except Exception as ex:
                QMessageBox.warning(self, "Diccionario", f"No se pudo importar {src.name}:\n{ex}")
                return
            finally:
                QApplication.restoreOverrideCursor()

            self.refresh_all()
            QMessageBox.information(
                self,
                "Diccionario",
                f"Importado «{info.name}» con {info.entries_count} entradas.",
            )

        def _on_delete_clicked(self) -> None:
            item = self.list_dicts.currentItem()
            if item is None:
                return
            dict_id = int(item.data(Qt.UserRole))
            reply = QMessageBox.question(
                self,
                "Diccionario",
                f"¿Eliminar «{item.text()}»?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
            self.store.delete_dictionary(dict_id)
            self.refresh_all()
            if self._current_term:
                self.lookup_term(self._current_term, record_history=False)

    store = DictionaryStore(db_path)
    dlg = DictionaryDialog(store, parent, current_book=book_path)
    if parent is not None:
        parent._dict_dlg = dlg
    if initial_term:
        dlg.lookup_term(initial_term, record_history=True)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg
