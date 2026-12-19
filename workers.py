"""Hilos y tareas en segundo plano (indexación, render de notas y metadatos)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QObject, QRunnable, QThread, Signal

from covers import download_cover_online
from lumen_core import fetch_metadata_online
from store import compute_file_hash


class TaskWorker(QThread):
    """Ejecuta una función pesada fuera del hilo de la interfaz (UI)."""
    progress = Signal(int, int, str)   # actual, total, mensaje
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self):
        try:
            result = self.fn(self.progress.emit, self.is_cancelled)
            if not self._cancelled:
                self.finished_ok.emit(result)
        except Exception as ex:
            if not self._cancelled:
                self.failed.emit(str(ex))

def index_books_bg(db_path: str, use_fts: bool, paths: list[str],
                   emit_cb=None, cancel_cb=None) -> int:
    """Indexa una lista de libros usando su propia conexión SQLite (seguro para hilos)."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    table = "fts_pages" if use_fts else "plain_pages"
    done_books = 0
    try:
        total_books = len(paths)
        for bi, path in enumerate(paths, 1):
            if cancel_cb and cancel_cb():
                break
            conn.execute(f"DELETE FROM {table} WHERE path=?", (path,))
            try:
                doc = fitz.open(path)
            except Exception:
                continue
            name = Path(path).name
            try:
                n = doc.page_count
                for i in range(n):
                    if cancel_cb and cancel_cb():
                        break
                    try:
                        body = doc.load_page(i).get_text("text")
                    except Exception:
                        body = ""
                    if body.strip():
                        conn.execute(
                            f"INSERT INTO {table}(path,page,body) VALUES(?,?,?)",
                            (path, i, body),
                        )
                    if emit_cb and (i % 5 == 0 or i + 1 == n):
                        emit_cb(i + 1, n, f"Indexando ({bi}/{total_books}): {name} — pág. {i + 1}/{n}")
            finally:
                doc.close()
            if cancel_cb and cancel_cb():
                conn.rollback()
                break
            row_h = conn.execute("SELECT content_hash FROM books WHERE path=?", (path,)).fetchone()
            if row_h and not (row_h[0] or ""):
                digest = compute_file_hash(path)
                conn.execute(
                    "UPDATE books SET indexed_at=?, content_hash=? WHERE path=?",
                    (time.time(), digest, path),
                )
            else:
                conn.execute("UPDATE books SET indexed_at=? WHERE path=?", (time.time(), path))
            conn.commit()
            done_books += 1
    finally:
        conn.close()
    return done_books

class _NoteRenderSignals(QObject):
    done = Signal(int, str)  # generation, html

class _NoteRenderTask(QRunnable):
    def __init__(self, gen: int, fn):
        super().__init__()
        self.gen = gen
        self.fn = fn
        self.signals = _NoteRenderSignals()

    def run(self):
        try:
            html_out = self.fn()
        except Exception:
            html_out = ""
        try:
            self.signals.done.emit(self.gen, html_out)
        except RuntimeError:
            pass

class _FetchMetaSignals(QObject):
    done = Signal(dict, str, str)  # meta, new_cover, error

class _FetchMetaTask(QRunnable):
    def __init__(self, book_path: str, ident: str):
        super().__init__()
        self.book_path = book_path
        self.ident = ident
        self.signals = _FetchMetaSignals()

    def run(self):
        try:
            meta = fetch_metadata_online(self.ident)
            cover_url = meta.get("cover_url") or ""
            new_cover = ""
            if cover_url:
                try:
                    new_cover = download_cover_online(self.book_path, cover_url)
                except Exception:
                    new_cover = ""
            err = ""
        except ValueError as ex:
            meta, new_cover, err = {}, "", str(ex)
        except Exception as ex:
            meta, new_cover, err = {}, "", f"Error al buscar metadatos: {ex}"
        try:
            self.signals.done.emit(meta, new_cover, err)
        except RuntimeError:
            pass
