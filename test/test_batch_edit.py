"""Pruebas unitarias para edición y eliminación en lote (Store y BatchEditDialog)."""
from __future__ import annotations

import sqlite3

import pytest

from store import Store


def _make_memory_store() -> Store:
    s = Store.__new__(Store)
    s.db = sqlite3.connect(":memory:")
    s.db.row_factory = sqlite3.Row
    s.fts = False
    s.db.executescript(
        """
        CREATE TABLE books(
            path TEXT PRIMARY KEY,
            title TEXT,
            author TEXT,
            subject TEXT,
            semester TEXT,
            year TEXT,
            venue TEXT,
            tags TEXT,
            task_desc TEXT,
            task_done INTEGER DEFAULT 0,
            due_date REAL DEFAULT 0,
            favorite INTEGER DEFAULT 0
        );
        CREATE TABLE bookmarks(id INTEGER PRIMARY KEY, path TEXT);
        CREATE TABLE annotations(id INTEGER PRIMARY KEY, path TEXT);
        CREATE TABLE collections(id INTEGER PRIMARY KEY, name TEXT, parent_id INTEGER);
        CREATE TABLE book_collections(
            path TEXT,
            collection_id INTEGER,
            PRIMARY KEY(path, collection_id)
        );
        CREATE TABLE plain_pages(path TEXT, page INTEGER, body TEXT);
        """
    )
    return s


def test_batch_summary_common_mixed_tags_collections():
    s = _make_memory_store()
    s.db.executemany(
        "INSERT INTO books(path, title, author, subject, semester, year, venue, tags, favorite) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("a.pdf", "A", "Autor1", "Macro", "2025-1", "2020", "FCE", "uno, dos", 0),
            ("b.pdf", "B", "Autor2", "Macro", "2025-1", "2021", "FCE", "Dos, tres", 1),
            ("c.pdf", "C", "Autor1", "Micro", "2025-2", "2022", "OUP", "", 0),
        ],
    )
    s.db.executemany(
        "INSERT INTO collections(id, name, parent_id) VALUES(?, ?, ?)",
        [(1, "Curso", None), (2, "Tesis", 1)],
    )
    s.db.executemany(
        "INSERT INTO book_collections(path, collection_id) VALUES(?, ?)",
        [("a.pdf", 1), ("b.pdf", 1), ("a.pdf", 2)],
    )

    summary = s.batch_summary(["a.pdf", "b.pdf", "a.pdf"])
    assert summary["count"] == 2
    assert summary["common"] == {"subject": "Macro", "semester": "2025-1", "venue": "FCE"}
    assert summary["fav_count"] == 1
    assert summary["col_counts"] == {1: 2, 2: 1}
    assert summary["tag_counts"] == {"uno": 1, "dos": 2, "tres": 1}

    empty = s.batch_summary([])
    assert empty == {
        "count": 0,
        "common": {},
        "tag_counts": {},
        "col_counts": {},
        "fav_count": 0,
    }


def test_batch_update_meta_tags_fav_collections_and_allowed_guard():
    s = _make_memory_store()
    s.db.executemany(
        "INSERT INTO books(path, title, author, subject, semester, year, venue, tags, favorite) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("a.pdf", "A", "Autor1", "Macro", "2025-1", "2020", "FCE", "uno, dos", 0),
            ("b.pdf", "B", "Autor2", "Macro", "2025-1", "2021", "FCE", "Dos, tres", 1),
        ],
    )
    s.db.executemany(
        "INSERT INTO book_collections(path, collection_id) VALUES(?, ?)",
        [("a.pdf", 1), ("b.pdf", 1), ("a.pdf", 2)],
    )

    assert s.batch_update_books([]) == 0
    assert s.batch_update_books(["a.pdf"]) == 0
    # Campos no permitidos (title, path) se ignoran
    assert s.batch_update_books(["a.pdf"], meta={"title": "Hack", "path": "x.pdf"}) == 0

    n = s.batch_update_books(
        ["a.pdf", "b.pdf"],
        meta={"semester": "2026-1", "year": "", "title": "Ignorado"},
        tags_add=["repaso", "UNO", "repaso"],
        tags_remove=["dos"],
        favorite=True,
        collections_add=[2],
        collections_remove=[1],
    )
    assert n == 2
    ra = s.db.execute("SELECT * FROM books WHERE path='a.pdf'").fetchone()
    rb = s.db.execute("SELECT * FROM books WHERE path='b.pdf'").fetchone()
    assert ra["title"] == "A" and rb["title"] == "B"
    assert ra["author"] == "Autor1" and rb["author"] == "Autor2"
    assert ra["semester"] == "2026-1" and rb["semester"] == "2026-1"
    assert ra["year"] == "" and rb["year"] == ""
    assert ra["tags"] == "uno, repaso"
    assert rb["tags"] == "tres, repaso, UNO"
    assert ra["favorite"] == 1 and rb["favorite"] == 1
    assert s.book_collection_ids("a.pdf") == {2}
    assert s.book_collection_ids("b.pdf") == {2}


def test_batch_operations_over_sqlite_chunk_limit():
    s = _make_memory_store()
    paths = [f"libro_{i:04d}.pdf" for i in range(950)]
    s.db.executemany(
        "INSERT INTO books(path, title, author, subject, semester, year, venue, tags, favorite) "
        "VALUES(?, ?, '', 'Macro', '2025-1', '2024', '', 'base', 0)",
        [(p, p) for p in paths],
    )
    s.db.executemany(
        "INSERT INTO plain_pages(path, page, body) VALUES(?, 0, 'texto')",
        [(p,) for p in paths],
    )
    s.db.executemany(
        "INSERT INTO book_collections(path, collection_id) VALUES(?, 10)",
        [(p,) for p in paths],
    )

    summary = s.batch_summary(paths)
    assert summary["count"] == 950
    assert summary["col_counts"] == {10: 950}
    assert summary["tag_counts"] == {"base": 950}

    assert s.batch_update_books(paths, meta={"semester": "2026-1"}, tags_add=["lote"]) == 950
    cnt = s.db.execute(
        "SELECT COUNT(*) FROM books WHERE semester='2026-1' AND tags='base, lote'"
    ).fetchone()[0]
    assert cnt == 950

    assert s.batch_remove(paths[:920]) == 920
    assert s.db.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 30
    assert s.db.execute("SELECT COUNT(*) FROM plain_pages").fetchone()[0] == 30
    assert s.db.execute("SELECT COUNT(*) FROM book_collections").fetchone()[0] == 30


def test_batch_edit_dialog_tristate_and_noop(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    import gc

    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtWidgets import QApplication

    from ui.dialogs import BatchEditDialog

    app = QApplication.instance() or QApplication([])
    s = _make_memory_store()
    s.db.executemany(
        "INSERT INTO books(path, title, author, subject, semester, year, venue, tags, favorite) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("a.pdf", "A", "Autor1", "Macro", "2025-1", "2020", "FCE", "uno, dos", 0),
            ("b.pdf", "B", "Autor2", "Macro", "2025-1", "2021", "FCE", "dos, tres", 1),
        ],
    )
    s.db.executemany(
        "INSERT INTO collections(id, name, parent_id) VALUES(?, ?, ?)",
        [(1, "Curso", None), (2, "Tesis", 1), (3, "Archivo", None)],
    )
    s.db.executemany(
        "INSERT INTO book_collections(path, collection_id) VALUES(?, ?)",
        [("a.pdf", 1), ("b.pdf", 1), ("a.pdf", 2)],
    )

    dlg = BatchEditDialog(None, s, ["a.pdf", "b.pdf"])
    try:
        assert dlg.result_changes() == {
            "meta": {},
            "tags_add": [],
            "tags_remove": [],
            "favorite": None,
            "collections_add": [],
            "collections_remove": [],
        }
        assert dlg._col_initial[1] == Qt.Checked
        assert dlg._col_initial[2] == Qt.PartiallyChecked
        assert dlg._col_initial[3] == Qt.Unchecked

        # Simular cambios explícitos
        chk_year, edit_year = dlg._meta_fields["year"]
        chk_year.setChecked(True)
        edit_year.setText("2026")
        dlg._tags_add_e.setText("repaso, final")
        dlg._fav_combo.setCurrentIndex(2)  # Quitar de favoritos
        # Desmarcar col 1 y marcar col 3 (dejar col 2 parcial sin cambios)
        for i in range(dlg._col_tree.topLevelItemCount()):
            item = dlg._col_tree.topLevelItem(i)
            cid = int(item.data(0, Qt.UserRole))
            if cid == 1:
                item.setCheckState(0, Qt.Unchecked)
            elif cid == 3:
                item.setCheckState(0, Qt.Checked)

        changes = dlg.result_changes()
        assert changes == {
            "meta": {"year": "2026"},
            "tags_add": ["repaso", "final"],
            "tags_remove": [],
            "favorite": False,
            "collections_add": [3],
            "collections_remove": [1],
        }
    finally:
        dlg.close()
        dlg.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        del dlg
        gc.collect()
