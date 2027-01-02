"""Panel reutilizable de búsqueda de fuentes, subrayados e inserción de citas LaTeX.

Puede integrarse en ThesisStudioWindow y, si se desea, acoplarse dentro de EditorWindow.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

import citas
from store import Store


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return dict(row)


def _filter_rows(store: Store, source_filter: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    all_rows = [_row_to_dict(r) for r in store.all()]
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
        return [r for r in all_rows if r.get("path") in paths]
    if kind in ("subject", "semester"):
        return [r for r in all_rows if r.get(kind) == value]
    if kind == "tag":
        target = str(value).strip()
        return [
            r
            for r in all_rows
            if target in [t.strip() for t in str(r.get("tags") or "").split(",") if t.strip()]
        ]
    return all_rows


def _group_annotations(store: Store) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in store.all_anns_with_books():
        d = _row_to_dict(row)
        path = str(d.get("path") or "")
        if path:
            grouped.setdefault(path, []).append(d)
    return grouped


class SourcesCitationsPanel(QWidget):
    """Buscador de fuentes/notas con generador de citas y bloques LaTeX."""

    # (snippet, ensure_blank_line)
    insertTexRequested = Signal(str, bool)
    statusMessage = Signal(str)

    def __init__(self, store: Store, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        self._project: dict[str, Any] | None = None
        self._books_all: list[dict[str, Any]] = []
        self._books_proj: list[dict[str, Any]] = []
        self._anns_by_path: dict[str, list[dict[str, Any]]] = {}
        self._filtered_entries: list[dict[str, Any]] = []
        self._entry_by_path: dict[str, dict[str, Any]] = {}
        self._current_anns: list[dict[str, Any]] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # --- Fila superior: búsqueda y alcance ---
        top_row = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setPlaceholderText(
            "Buscar por autor, título, año, clave, etiqueta, subrayado o nota…"
        )
        self.chk_only_proj = QCheckBox("Solo proyecto")
        self.chk_only_proj.setChecked(True)
        self.chk_search_anns = QCheckBox("Buscar en notas")
        self.chk_search_anns.setChecked(True)
        self.btn_refresh = QPushButton("Actualizar")

        top_row.addWidget(self.search_edit, 1)
        top_row.addWidget(self.chk_only_proj)
        top_row.addWidget(self.chk_search_anns)
        top_row.addWidget(self.btn_refresh)
        root.addLayout(top_row)

        # --- Fila de opciones de formato LaTeX ---
        fmt_row = QHBoxLayout()
        self.lbl_style = QLabel("Estilo: APA · bibtex")
        self.mode_combo = QComboBox()
        for key, label in citas.CITE_MODES.items():
            self.mode_combo.addItem(label, key)
        self.chk_include_page = QCheckBox("Incluir página")
        self.chk_include_page.setChecked(True)
        self.chk_note_comment = QCheckBox("Añadir nota como % Nota")
        self.chk_note_comment.setChecked(True)

        fmt_row.addWidget(self.lbl_style)
        fmt_row.addSpacing(8)
        fmt_row.addWidget(QLabel("Formato:"))
        fmt_row.addWidget(self.mode_combo)
        fmt_row.addWidget(self.chk_include_page)
        fmt_row.addWidget(self.chk_note_comment)
        fmt_row.addStretch(1)
        root.addLayout(fmt_row)

        # --- Splitter: fuentes (izq) / subrayados y notas (der) ---
        splitter = QSplitter(Qt.Horizontal)

        src_box = QWidget()
        s_lay = QVBoxLayout(src_box)
        s_lay.setContentsMargins(0, 0, 4, 0)
        s_lay.setSpacing(4)
        self.lbl_sources = QLabel("Fuentes")
        self.sources_list = QListWidget()
        self.sources_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.sources_list.setToolTip(
            "Doble clic: insertar cita en el editor. Ctrl/Shift+clic para citar varias obras juntas."
        )
        s_lay.addWidget(self.lbl_sources)
        s_lay.addWidget(self.sources_list, 1)

        ann_box = QWidget()
        a_lay = QVBoxLayout(ann_box)
        a_lay.setContentsMargins(4, 0, 0, 0)
        a_lay.setSpacing(4)
        self.lbl_anns = QLabel("Subrayados y notas")
        self.anns_list = QListWidget()
        self.anns_list.setWordWrap(True)
        self.anns_list.setToolTip("Doble clic: insertar bloque de cita en el editor.")
        a_lay.addWidget(self.lbl_anns)
        a_lay.addWidget(self.anns_list, 1)

        splitter.addWidget(src_box)
        splitter.addWidget(ann_box)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([310, 390])
        root.addWidget(splitter, 1)

        # --- Aviso de sincronización + vista previa ---
        self.lbl_warn = QLabel("")
        self.lbl_warn.setWordWrap(True)
        self.lbl_warn.setVisible(False)
        root.addWidget(self.lbl_warn)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumHeight(92)
        self.preview.setPlaceholderText("Selecciona una fuente o anotación para previsualizar el LaTeX…")
        root.addWidget(self.preview)

        # --- Botones de acción ---
        btn_row = QHBoxLayout()
        self.btn_copy_cite = QPushButton("Copiar cita")
        self.btn_copy_quote = QPushButton("Copiar bloque")
        self.btn_insert_cite = QPushButton("Insertar cita")
        self.btn_insert_quote = QPushButton("Insertar bloque")
        btn_row.addWidget(self.btn_copy_cite)
        btn_row.addWidget(self.btn_copy_quote)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_insert_cite)
        btn_row.addWidget(self.btn_insert_quote)
        root.addLayout(btn_row)

        # Conexiones
        self.search_edit.textChanged.connect(self._apply_filter)
        self.chk_only_proj.toggled.connect(self._apply_filter)
        self.chk_search_anns.toggled.connect(self._apply_filter)
        self.btn_refresh.clicked.connect(self.refresh)

        self.mode_combo.currentIndexChanged.connect(self._update_preview)
        self.chk_include_page.toggled.connect(self._update_preview)
        self.chk_note_comment.toggled.connect(self._update_preview)

        self.sources_list.itemSelectionChanged.connect(self._on_source_selection_changed)
        self.sources_list.itemDoubleClicked.connect(lambda _it: self._emit_cite(insert=True))
        self.anns_list.currentRowChanged.connect(lambda _row: self._update_preview())
        self.anns_list.itemDoubleClicked.connect(lambda _it: self._emit_quote(insert=True))

        self.btn_copy_cite.clicked.connect(lambda: self._emit_cite(insert=False))
        self.btn_copy_quote.clicked.connect(lambda: self._emit_quote(insert=False))
        self.btn_insert_cite.clicked.connect(lambda: self._emit_cite(insert=True))
        self.btn_insert_quote.clicked.connect(lambda: self._emit_quote(insert=True))

        self._update_action_state()

    def _project_params(self) -> tuple[str, str, dict[str, str]]:
        if not self._project:
            return "bibtex", "apa", {}
        backend = str(self._project.get("bib_backend") or "bibtex")
        style = str(self._project.get("citation_style") or "apa")
        bibkeys = dict(self._project.get("bibkeys") or {})
        return backend, style, bibkeys

    def set_project_context(
        self,
        project: Mapping[str, Any] | None,
        *,
        anns_by_path: Mapping[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        """Sincroniza el panel con el proyecto activo (estilo, backend y bibkeys congeladas)."""
        prev_style = None
        if self._project is not None:
            prev_style = (self._project.get("bib_backend"), self._project.get("citation_style"))
        self._project = dict(project) if project is not None else None
        new_style = None
        if self._project is not None:
            new_style = (self._project.get("bib_backend"), self._project.get("citation_style"))

        backend, style, _ = self._project_params()
        has_proj = self._project is not None
        self.chk_only_proj.setEnabled(has_proj)
        if has_proj:
            self.lbl_style.setText(f"Estilo: {style.upper()} · {backend}")
        else:
            self.lbl_style.setText("Estilo: APA · bibtex (sin proyecto)")

        if prev_style != new_style:
            idx = self.mode_combo.findData(citas.default_cite_mode(style))
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)

        self.refresh(anns_by_path=anns_by_path)

    def refresh(
        self,
        *,
        anns_by_path: Mapping[str, list[dict[str, Any]]] | None = None,
    ) -> None:
        """Recarga documentos y anotaciones desde Store y re-aplica el filtro."""
        self._books_all = [_row_to_dict(r) for r in self.store.all()]
        if self._project is not None:
            self._books_proj = _filter_rows(self.store, self._project.get("source_filter"))
        else:
            self._books_proj = list(self._books_all)

        if anns_by_path is not None:
            self._anns_by_path = {k: list(v) for k, v in anns_by_path.items()}
        else:
            self._anns_by_path = _group_annotations(self.store)

        self._apply_filter()

    def _apply_filter(self) -> None:
        selected_paths = set(self._selected_paths())
        use_proj = self._project is not None and self.chk_only_proj.isChecked()
        books = self._books_proj if use_proj else self._books_all
        _, _, bibkeys = self._project_params()

        self._filtered_entries = citas.filter_sources_and_annotations(
            books,
            self._anns_by_path,
            self.search_edit.text(),
            project_bibkeys=bibkeys,
            search_annotations=self.chk_search_anns.isChecked(),
        )
        self._entry_by_path = {e["path"]: e for e in self._filtered_entries}

        self.sources_list.blockSignals(True)
        self.sources_list.clear()
        for entry in self._filtered_entries:
            book = entry["book"]
            path = entry["path"]
            title = str(book.get("title") or "").strip() or Path(path).name
            author = str(book.get("author") or "").strip() or "Autor s/d"
            year = str(book.get("year") or "").strip() or "s/f"
            n_anns = len(entry["annotations"])
            badge = ""
            if self._project is not None:
                badge = "✓" if entry["synced"] else "⚠"
            ann_tag = f"{n_anns} coinc." if entry["matched_in_anns"] else f"{n_anns} anot."
            prefix = f"{badge} " if badge else ""
            item = QListWidgetItem(f"{prefix}{title}\n{author} ({year}) · {entry['bibkey']} · {ann_tag}")
            item.setData(Qt.UserRole, path)
            tip = f"Clave: {entry['bibkey']}\nRuta: {path}"
            if self._project is not None and not entry["synced"]:
                tip += "\n(Esta obra aún no está en referencias.bib — sincroniza el proyecto)"
            item.setToolTip(tip)
            self.sources_list.addItem(item)
            if path in selected_paths:
                item.setSelected(True)
        self.sources_list.blockSignals(False)

        if not self.sources_list.selectedItems() and self.sources_list.count() > 0:
            self.sources_list.setCurrentRow(0)
            self.sources_list.item(0).setSelected(True)

        self.lbl_sources.setText(f"Fuentes ({len(self._filtered_entries)})")
        self._on_source_selection_changed()

    def _selected_paths(self) -> list[str]:
        return [
            str(it.data(Qt.UserRole))
            for it in self.sources_list.selectedItems()
            if it.data(Qt.UserRole)
        ]

    def _selected_entries(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for path in self._selected_paths():
            entry = self._entry_by_path.get(path)
            if entry is not None:
                out.append(entry)
        return out

    def _on_source_selection_changed(self) -> None:
        entries = self._selected_entries()
        self.anns_list.blockSignals(True)
        self.anns_list.clear()
        self._current_anns = []

        if len(entries) == 1:
            entry = entries[0]
            self._current_anns = list(entry["annotations"])
            kind_labels = {
                "highlight": "Subrayado",
                "underline": "Subrayado",
                "note": "Nota",
                "strike": "Tachado",
            }
            for ann in self._current_anns:
                page = ann.get("page")
                page_txt = f"p. {page}" if isinstance(page, int) and page > 0 else "s/p"
                kind = kind_labels.get(str(ann.get("kind") or "").lower(), "Anot.")
                txt = citas.clean_quote_text(str(ann.get("text") or ""))
                note = str(ann.get("note") or "").strip()
                parts = [f"[{page_txt} · {kind}]"]
                if txt:
                    snippet = txt if len(txt) <= 180 else txt[:177] + "…"
                    parts.append(snippet)
                if note:
                    note_short = note if len(note) <= 120 else note[:117] + "…"
                    parts.append(f"Nota: {note_short}")
                it = QListWidgetItem("\n".join(parts))
                it.setToolTip(f"{txt}\n\nNota: {note}".strip())
                self.anns_list.addItem(it)
            self.lbl_anns.setText(f"Subrayados y notas ({len(self._current_anns)})")
            if self._current_anns:
                self.anns_list.setCurrentRow(0)
        elif len(entries) > 1:
            self.lbl_anns.setText(f"Cita múltiple ({len(entries)} fuentes seleccionadas)")
        else:
            self.lbl_anns.setText("Subrayados y notas")
        self.anns_list.blockSignals(False)

        self._update_preview()

    def _current_annotation(self) -> dict[str, Any] | None:
        row = self.anns_list.currentRow()
        if 0 <= row < len(self._current_anns):
            return self._current_anns[row]
        return None

    def _compose_cite(self) -> str:
        entries = self._selected_entries()
        if not entries:
            return ""
        backend, style, _ = self._project_params()
        mode = str(self.mode_combo.currentData() or citas.default_cite_mode(style))
        keys = [e["bibkey"] for e in entries]
        page = None
        if len(entries) == 1 and self.chk_include_page.isChecked():
            ann = self._current_annotation()
            if ann is not None:
                page = ann.get("page")
        return citas.format_cite_command(
            keys,
            mode=mode,
            bib_backend=backend,
            citation_style=style,
            page=page,
        )

    def _compose_quote(self) -> str:
        entries = self._selected_entries()
        if len(entries) != 1:
            return ""
        ann = self._current_annotation()
        if ann is None:
            return ""
        backend, style, _ = self._project_params()
        mode = str(self.mode_combo.currentData() or citas.default_cite_mode(style))
        page = ann.get("page") if self.chk_include_page.isChecked() else None
        return citas.format_quote_snippet(
            str(ann.get("text") or ""),
            bibkey=entries[0]["bibkey"],
            note=str(ann.get("note") or ""),
            page=page,
            bib_backend=backend,
            citation_style=style,
            mode=mode,
            include_note_comment=self.chk_note_comment.isChecked(),
        )

    def _update_preview(self) -> None:
        entries = self._selected_entries()
        cite_str = self._compose_cite()
        quote_str = self._compose_quote()

        unsynced = [e["bibkey"] for e in entries if self._project is not None and not e["synced"]]
        if unsynced:
            self.lbl_warn.setText(
                "⚠ Sin sincronizar en referencias.bib: "
                + ", ".join(unsynced[:4])
                + ("…" if len(unsynced) > 4 else "")
                + ". Usa «Sincronizar referencias.bib» en la pestaña Archivos del proyecto."
            )
            self.lbl_warn.setVisible(True)
        else:
            self.lbl_warn.setVisible(False)

        self.preview.setPlainText(quote_str or cite_str)
        self._update_action_state()

    def _update_action_state(self) -> None:
        has_cite = bool(self._compose_cite())
        has_quote = bool(self._compose_quote())
        self.btn_copy_cite.setEnabled(has_cite)
        self.btn_insert_cite.setEnabled(has_cite)
        self.btn_copy_quote.setEnabled(has_quote)
        self.btn_insert_quote.setEnabled(has_quote)

    def _emit_cite(self, *, insert: bool) -> None:
        snippet = self._compose_cite()
        if not snippet:
            return
        if insert:
            self.insertTexRequested.emit(snippet, False)
            self.statusMessage.emit(f"Cita insertada: {snippet}")
        else:
            QGuiApplication.clipboard().setText(snippet)
            self.statusMessage.emit(f"Cita copiada: {snippet}")

    def _emit_quote(self, *, insert: bool) -> None:
        snippet = self._compose_quote()
        if not snippet:
            self._emit_cite(insert=insert)
            return
        if insert:
            self.insertTexRequested.emit(snippet, True)
            self.statusMessage.emit("Bloque de cita insertado en el editor.")
        else:
            QGuiApplication.clipboard().setText(snippet)
            self.statusMessage.emit("Bloque de cita copiado al portapapeles.")
