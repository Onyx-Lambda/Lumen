"""Hilos y tareas en segundo plano (indexación, render de notas y metadatos)."""
from __future__ import annotations
from library_exporter import ExportOptions, ExportReport, export_library

import sqlite3
import time
from pathlib import Path

import pymupdf
from PySide6.QtCore import QObject, QRunnable, QThread, Signal

from covers import download_cover_online
from lumen_core import fetch_metadata_online
from store import Store, compute_file_hash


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
            import logging  # [lumen-hardening-4b]
            logging.getLogger("lumen.workers").exception("Error en TaskWorker")
            if not self._cancelled:
                self.failed.emit(str(ex))

def index_books_bg(db_path: str, use_fts: bool, paths: list[str],
                   emit_cb=None, cancel_cb=None) -> int:
    """Indexa una lista de libros fuera del bloqueo de escritura SQLite,
    usando transacciones cortas e inserción por lotes (seguro para hilos)."""
    from config import TEXT_EXTS
    from store import Store as _Store

    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-65536;")
    if use_fts:
        _Store.ensure_fts_page_map(conn)
    done_books = 0
    try:
        total_books = len(paths)
        for bi, path in enumerate(paths, 1):
            if cancel_cb and cancel_cb():
                break
            p_obj = Path(path)
            name = p_obj.name
            pages: list[tuple[int, str]] = []
            if p_obj.suffix.lower() in TEXT_EXTS:
                try:
                    raw = p_obj.read_bytes()
                    try:
                        body = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        body = raw.decode("latin-1", errors="replace")
                except Exception:
                    continue
                if body.strip():
                    pages.append((0, body))
                if emit_cb:
                    emit_cb(1, 1, f"Indexando ({bi}/{total_books}): {name}")
            else:
                try:
                    doc = pymupdf.open(path)
                except Exception:
                    continue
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
                            pages.append((i, body))
                        if emit_cb and (i % 5 == 0 or i + 1 == n):
                            emit_cb(i + 1, n, f"Indexando ({bi}/{total_books}): {name} — pág. {i + 1}/{n}")
                finally:
                    doc.close()
            if cancel_cb and cancel_cb():
                break

            # Hash fuera del bloqueo de escritura para no frenar la UI
            row_h = conn.execute("SELECT content_hash FROM books WHERE path=?", (path,)).fetchone()
            digest: str | None = None
            if row_h and not (row_h[0] or ""):
                digest = compute_file_hash(path)
                if cancel_cb and cancel_cb():
                    break

            conn.execute("BEGIN IMMEDIATE")
            try:
                _Store._replace_pages_conn(conn, use_fts, path, pages)
                if digest is not None:
                    conn.execute(
                        "UPDATE books SET indexed_at=?, content_hash=? WHERE path=?",
                        (time.time(), digest, path),
                    )
                else:
                    conn.execute(
                        "UPDATE books SET indexed_at=? WHERE path=?",
                        (time.time(), path),
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            done_books += 1
    finally:
        conn.close()
    return done_books

def hash_and_dedupe_bg(candidates: list[tuple[str, str, str]],
                       backfill_paths: list[str],
                       emit_cb=None, cancel_cb=None) -> dict:
    """Calcula el hash SHA-256 de cada archivo —lo costoso: lee el archivo
    completo— fuera del hilo de la interfaz, usando su propia conexión SQLite
    (Store() abre una conexión nueva, segura entre hilos, igual que
    index_books_bg). Decide agregar, omitir duplicados vivos, o marcar como
    candidato a reubicación (el usuario confirma eso desde la UI, porque
    requiere un diálogo). También rellena content_hash en libros ya
    registrados que no lo tenían (backfill_paths).

    candidates: lista de (ruta_resuelta, título, autor) para archivos cuya
    ruta aún no está en la biblioteca — esos metadatos ya se leyeron en el
    hilo principal (es barato: no requiere leer el archivo completo).
    """
    store = Store()
    added = skipped_dup = 0
    new_paths: list[str] = []
    relink_candidates: list[tuple[str, str, str, str, str]] = []
    total = len(candidates) + len(backfill_paths)
    done = 0
    try:
        for resolved in backfill_paths:
            if cancel_cb and cancel_cb():
                break
            done += 1
            if emit_cb:
                emit_cb(done, total, f"Calculando hash ({done}/{total}): {Path(resolved).name}")
            digest = compute_file_hash(resolved)
            if digest:
                store.set_content_hash(resolved, digest)

        for resolved, title, author in candidates:
            if cancel_cb and cancel_cb():
                break
            done += 1
            if emit_cb:
                emit_cb(done, total, f"Verificando duplicados ({done}/{total}): {Path(resolved).name}")
            digest = compute_file_hash(resolved)
            matches = store.find_by_hash(digest, exclude_path=resolved) if digest else []
            alive_dup = [m for m in matches if Path(m["path"]).exists()]
            missing_dup = [m for m in matches if not Path(m["path"]).exists()]
            if alive_dup:
                skipped_dup += 1
                continue
            if missing_dup:
                relink_candidates.append((missing_dup[0]["path"], resolved, digest, title, author))
                continue
            store.upsert(resolved, title, author, content_hash=digest)
            new_paths.append(resolved)
            added += 1
    finally:
        store.db.close()
    return {
        "added": added,
        "skipped_dup": skipped_dup,
        "new_paths": new_paths,
        "relink_candidates": relink_candidates,
    }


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


class _ExportCancelled(Exception):
    # Señal interna para detener la exportación cuando TaskWorker cancela.
    pass


def export_library_bg(
    db_path: str,
    destination: str,
    *,
    include_files: bool = False,
    include_covers: bool = True,
    include_sqlite_copy: bool = False,
    formats: tuple[str, ...] = ("json", "csv", "markdown", "bibtex"),
    verify_sha256: bool = True,
    emit_cb=None,
    cancel_cb=None,
) -> ExportReport:
    # Exporta la biblioteca de Lumen en segundo plano (contrato de TaskWorker).
    opts = ExportOptions(
        include_files=include_files,
        include_covers=include_covers,
        include_sqlite_copy=include_sqlite_copy,
        formats=formats,
        verify_sha256=verify_sha256,
    )

    def _on_progress(cur: int, total: int, msg: str) -> None:
        if cancel_cb and cancel_cb():
            raise _ExportCancelled("Exportación cancelada por el usuario")
        if emit_cb:
            emit_cb(cur, total, msg)

    if cancel_cb and cancel_cb():
        raise _ExportCancelled("Exportación cancelada por el usuario")

    dest = Path(destination)
    zip_target = dest if dest.suffix.lower() == ".zip" else Path(f"{dest}.zip")
    try:
        return export_library(
            db_path,
            destination,
            options=opts,
            progress_cb=_on_progress,
        )
    except _ExportCancelled:
        if include_files and zip_target.exists():
            try:
                zip_target.unlink()
            except OSError:
                pass
        raise
