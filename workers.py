"""Hilos y tareas en segundo plano (indexación, render de notas y metadatos)."""
from __future__ import annotations
from library_exporter import ExportOptions, ExportReport, export_library

import os
import re
import sqlite3
import time
from pathlib import Path

try:
    from PySide6.QtCore import QObject, QRunnable, QThread, Signal
except ModuleNotFoundError as _exc:
    if (_exc.name or "").split(".")[0] != "PySide6":
        raise
    _HAS_QT = False
else:
    _HAS_QT = True

from lumen_core import fetch_metadata_online
from store import Store, compute_file_hash


if _HAS_QT:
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

def _flush_index_batch(conn: sqlite3.Connection, use_fts: bool, batch: list[dict]) -> None:
    """Persiste un lote de resultados de indexación en una única transacción corta."""
    if not batch:
        return
    from store import Store as _Store

    now_ts = time.time()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for item in batch:
            path = item["path"]
            h_status = item["h_status"]
            h_detail = item["h_detail"]
            if item["open_failed"]:
                if h_status:
                    conn.execute(
                        "UPDATE books SET health_status=?, health_detail=? WHERE path=?",
                        (h_status, h_detail, path),
                    )
                continue
            _Store._replace_pages_conn(conn, use_fts, path, item["pages"])
            sets = ["indexed_at=?", "health_status=?", "health_detail=?", "text_status=?"]
            params = [now_ts, h_status, h_detail, item.get("text_status", "")]
            if item["digest"] is not None:
                sets.append("content_hash=?")
                params.append(item["digest"])
            if item["fsize"] >= 0:
                sets.extend(["file_size=?", "file_mtime=?"])
                params.extend([item["fsize"], item["fmtime"]])
            params.append(path)
            conn.execute(
                f"UPDATE books SET {', '.join(sets)} WHERE path=?",
                params,
            )
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _stop_pool(executor, *, terminate: bool) -> None:
    if executor is None:
        return
    if terminate and hasattr(executor, "terminate_workers"):
        try:
            executor.terminate_workers()
            return
        except Exception:
            pass
    try:
        executor.shutdown(wait=(not terminate), cancel_futures=terminate)
    except Exception:
        pass


def _make_index_pool(ctx, workers: int):
    from concurrent.futures import ProcessPoolExecutor
    from index_worker import init_index_worker

    kwargs = {
        "max_workers": workers,
        "mp_context": ctx,
        "initializer": init_index_worker,
    }
    try:
        return ProcessPoolExecutor(max_tasks_per_child=1000, **kwargs)
    except TypeError:
        return ProcessPoolExecutor(**kwargs)


def _isolate_suspect_file(ctx, path: str, text_exts: frozenset[str], need_hash: bool) -> dict:
    """Reintenta un único archivo sospechoso en su propio proceso para aislar fallos C/MuPDF."""
    from concurrent.futures.process import BrokenProcessPool
    from index_worker import classify_worker_crash, extract_book_payload

    ex_single = None
    try:
        ex_single = _make_index_pool(ctx, 1)
        fut = ex_single.submit(extract_book_payload, path, text_exts, need_hash)
        res = fut.result()
        _stop_pool(ex_single, terminate=False)
        return res
    except BrokenProcessPool as ex:
        _stop_pool(ex_single, terminate=True)
        h_status, h_detail = classify_worker_crash(
            f"El lector (MuPDF) sufrió un fallo crítico al procesar este archivo: {ex}"
        )
        return {
            "path": path,
            "fsize": -1,
            "fmtime": 0.0,
            "pages": [],
            "digest": None,
            "h_status": h_status,
            "h_detail": h_detail,
            "skipped": False,
            "open_failed": True,
        }
    except Exception as ex:
        _stop_pool(ex_single, terminate=True)
        h_status, h_detail = classify_worker_crash(str(ex))
        return {
            "path": path,
            "fsize": -1,
            "fmtime": 0.0,
            "pages": [],
            "digest": None,
            "h_status": h_status,
            "h_detail": h_detail,
            "skipped": False,
            "open_failed": True,
        }


def index_books_bg(db_path: str, use_fts: bool, paths: list[str],
                   emit_cb=None, cancel_cb=None,
                   rehash_paths: set[str] | None = None,
                   max_workers: int | None = None) -> int:
    """Indexa una lista de libros usando procesos ligeros (productor-consumidor)
    con un único escritor SQLite, commits por lote y progreso limitado por tiempo."""
    from concurrent.futures import FIRST_COMPLETED, wait as wait_futures
    from concurrent.futures.process import BrokenProcessPool
    import multiprocessing

    from config import TEXT_EXTS
    from index_worker import (
        classify_worker_crash,
        extract_book_payload,
        resolve_index_workers,
    )
    from store import Store as _Store

    text_exts = frozenset(ext.lower() for ext in TEXT_EXTS)
    total_books = len(paths)
    if total_books == 0:
        return 0

    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-65536;")
    if use_fts:
        _Store.ensure_fts_page_map(conn)

    workers = resolve_index_workers(total_books, max_workers=max_workers)
    batch_size = 32
    flush_interval_s = 0.5
    emit_interval_s = 0.12

    done_books = 0
    seen_books = 0
    pending_writes: list[dict] = []
    last_flush = time.monotonic()
    last_emit = 0.0
    cancelled = False
    executor = None

    def _need_hash_for(path: str) -> bool:
        row_h = conn.execute("SELECT content_hash FROM books WHERE path=?", (path,)).fetchone()
        if not row_h:
            return False
        return bool((rehash_paths and path in rehash_paths) or not (row_h[0] or ""))

    def _maybe_emit(name: str, *, force: bool = False) -> None:
        nonlocal last_emit
        if not emit_cb:
            return
        now = time.monotonic()
        if force or seen_books == 1 or seen_books == total_books or (now - last_emit) >= emit_interval_s:
            last_emit = now
            emit_cb(seen_books, total_books, f"Indexando ({seen_books}/{total_books}): {name}")

    def _record_result(res: dict, *, force_emit: bool = False) -> None:
        nonlocal done_books, seen_books, last_flush
        seen_books += 1
        if not res["skipped"]:
            pending_writes.append(res)
            if not res["open_failed"]:
                done_books += 1
        now = time.monotonic()
        if len(pending_writes) >= batch_size or (pending_writes and (now - last_flush) >= flush_interval_s):
            _flush_index_batch(conn, use_fts, pending_writes)
            pending_writes.clear()
            last_flush = now
        _maybe_emit(Path(res["path"]).name, force=force_emit)

    def _run_sequential(rem_paths: list[str]) -> None:
        nonlocal cancelled
        for path in rem_paths:
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            res = extract_book_payload(path, text_exts, _need_hash_for(path))
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            _record_result(res)

    try:
        if workers <= 1:
            _run_sequential(paths)
        else:
            try:
                ctx = multiprocessing.get_context("spawn")
                executor = _make_index_pool(ctx, workers)
            except Exception:
                executor = None
                _run_sequential(paths)
            else:
                path_iter = iter(paths)
                exhausted = False
                max_in_flight = workers * 3
                in_flight: dict = {}

                while True:
                    if cancel_cb and cancel_cb():
                        cancelled = True
                        break

                    while not exhausted and len(in_flight) < max_in_flight:
                        if cancel_cb and cancel_cb():
                            cancelled = True
                            break
                        try:
                            next_path = next(path_iter)
                        except StopIteration:
                            exhausted = True
                            break
                        need_h = _need_hash_for(next_path)
                        fut = executor.submit(extract_book_payload, next_path, text_exts, need_h)
                        in_flight[fut] = (next_path, need_h)

                    if cancelled or not in_flight:
                        break

                    done_futs, _ = wait_futures(
                        in_flight.keys(),
                        timeout=0.25,
                        return_when=FIRST_COMPLETED,
                    )
                    if not done_futs:
                        continue

                    pool_broken = False
                    for fut in done_futs:
                        task_path, task_need_h = in_flight.pop(fut)
                        try:
                            res = fut.result()
                        except BrokenProcessPool:
                            in_flight[fut] = (task_path, task_need_h)
                            pool_broken = True
                            break
                        except Exception as ex:
                            h_status, h_detail = classify_worker_crash(str(ex))
                            res = {
                                "path": task_path,
                                "fsize": -1,
                                "fmtime": 0.0,
                                "pages": [],
                                "digest": None,
                                "h_status": h_status,
                                "h_detail": h_detail,
                                "skipped": False,
                                "open_failed": True,
                            }
                        _record_result(res)

                    if pool_broken:
                        if pending_writes:
                            _flush_index_batch(conn, use_fts, pending_writes)
                            pending_writes.clear()
                            last_flush = time.monotonic()
                        suspects = list(in_flight.values())
                        in_flight.clear()
                        _stop_pool(executor, terminate=True)
                        executor = None

                        for s_path, s_need_h in suspects:
                            if cancel_cb and cancel_cb():
                                cancelled = True
                                break
                            _record_result(_isolate_suspect_file(ctx, s_path, text_exts, s_need_h))

                        if cancelled:
                            break
                        if not exhausted:
                            try:
                                executor = _make_index_pool(ctx, workers)
                            except Exception:
                                _run_sequential(list(path_iter))
                                break

        if pending_writes:
            _flush_index_batch(conn, use_fts, pending_writes)
            pending_writes.clear()
    finally:
        _stop_pool(executor, terminate=cancelled)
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


def extract_text_meta(path: Path) -> tuple[str, str]:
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

    clean_lines = [
        re.sub(r"(?<!\\)((?:\\\\)*)%.*", r"\1", line)
        for line in text.splitlines()
    ]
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


def _extract_doc_meta(path: Path) -> tuple[str, str] | None:
    """Lee metadatos básicos de un archivo fuera del hilo de UI."""
    from config import TEXT_EXTS

    if path.suffix.lower() in TEXT_EXTS:
        return extract_text_meta(path)
    try:
        from pdf_engine import silence_mupdf_console
        silence_mupdf_console()
        import pymupdf  # noqa: PLC0415
        doc = pymupdf.open(str(path))
        try:
            meta = doc.metadata or {}
            title = (meta.get("title") or "").strip() or path.stem
            author = (meta.get("author") or "").strip()
        finally:
            doc.close()
        return title, author
    except Exception:
        return None


def _norm_fs_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _iter_supported_files(root_dir: str, exts: set[str],
                          emit_cb=None, cancel_cb=None) -> list[tuple[str, int, float]]:
    """Recorre root_dir con os.scandir sin seguir symlinks de directorios."""
    found: list[tuple[str, int, float]] = []
    stack = [root_dir]
    visited_dirs: set[str] = set()
    scanned_entries = 0
    while stack:
        if cancel_cb and cancel_cb():
            break
        current = stack.pop()
        nc = _norm_fs_path(current)
        if nc in visited_dirs:
            continue
        visited_dirs.add(nc)
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if cancel_cb and cancel_cb():
                        break
                    scanned_entries += 1
                    if emit_cb and scanned_entries % 150 == 0:
                        emit_cb(0, 0, f"Escaneando carpetas… ({len(found)} archivo(s))")
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                            continue
                        if not entry.is_file(follow_symlinks=True):
                            continue
                        if os.path.splitext(entry.name)[1].lower() not in exts:
                            continue
                        resolved = str(Path(entry.path).resolve())
                        st = os.stat(resolved)
                        found.append((resolved, int(st.st_size), float(st.st_mtime)))
                    except OSError:
                        continue
        except OSError:
            continue
    return found


def scan_and_add_paths_bg(paths: list[str],
                          emit_cb=None, cancel_cb=None,
                          remember_folders: bool = True,
                          report_missing: bool = True) -> dict:
    """Escanea archivos/carpetas y aplica verificación incremental fuera de la UI.

    Compara (file_size, file_mtime) contra un snapshot único de SQLite antes de
    abrir PDFs o calcular SHA-256. Los archivos modificados se devuelven en
    modified_paths sin sobrescribir file_size/file_mtime en BD hasta que
    index_books_bg confirme la reindexación.
    """
    from config import EXTS

    input_dirs: list[str] = []
    seen_dirs: set[str] = set()
    input_files: list[tuple[str, int, float]] = []
    unavailable_folders: list[str] = []
    cancelled = False

    if emit_cb:
        emit_cb(0, 0, "Preparando escaneo…")

    for raw_p in paths:
        if cancel_cb and cancel_cb():
            cancelled = True
            break
        if not raw_p:
            continue
        p = Path(raw_p)
        try:
            exists = p.exists()
            is_dir = p.is_dir() if exists else False
            is_file = p.is_file() if exists else False
        except OSError:
            unavailable_folders.append(raw_p)
            continue
        if not exists:
            unavailable_folders.append(raw_p)
            continue
        if is_dir:
            try:
                resolved_dir = str(p.resolve())
            except OSError:
                unavailable_folders.append(raw_p)
                continue
            nd = _norm_fs_path(resolved_dir)
            if nd not in seen_dirs:
                seen_dirs.add(nd)
                input_dirs.append(resolved_dir)
        elif is_file and p.suffix.lower() in EXTS:
            try:
                resolved = str(p.resolve())
                st = os.stat(resolved)
                input_files.append((resolved, int(st.st_size), float(st.st_mtime)))
            except OSError:
                continue

    # Evitar caminar dos veces si el usuario pasa /a y /a/sub
    sorted_dirs = sorted(input_dirs, key=lambda d: len(_norm_fs_path(d)))
    scan_roots: list[str] = []
    scan_prefixes: list[str] = []
    for d in sorted_dirs:
        nd = _norm_fs_path(d)
        if any(nd == pfx.rstrip(os.sep) or nd.startswith(pfx) for pfx in scan_prefixes):
            continue
        scan_roots.append(d)
        scan_prefixes.append(nd if nd.endswith(os.sep) else nd + os.sep)

    store = Store()
    store.db.execute("PRAGMA busy_timeout=15000;")
    store.db.execute("PRAGMA synchronous=NORMAL;")

    added = skipped_dup = unchanged = unreadable = 0
    new_paths: list[str] = []
    modified_paths: list[str] = []
    relink_candidates: list[tuple[str, str, str, str, str, int, float]] = []
    missing_paths: list[str] = []
    backfill_items: list[tuple[str, int, float]] = []
    new_candidates: list[tuple[str, int, float]] = []
    stat_updates: list[tuple[int, float, str]] = []
    seen_norm: set[str] = set()

    try:
        if remember_folders and not cancelled:
            for d in input_dirs:
                store.upsert_watched_folder(d, checked=False)

        snapshot_rows = store.db.execute(
            "SELECT path, content_hash, file_size, file_mtime, indexed_at FROM books"
        ).fetchall()
        snapshot = {r["path"]: r for r in snapshot_rows}
        snapshot_norm = {_norm_fs_path(r["path"]): r for r in snapshot_rows}

        discovered: list[tuple[str, int, float]] = list(input_files)
        for root in scan_roots:
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            discovered.extend(
                _iter_supported_files(root, EXTS, emit_cb=emit_cb, cancel_cb=cancel_cb)
            )
        if cancel_cb and cancel_cb():
            cancelled = True

        for resolved, fsize, fmtime in discovered:
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            np = _norm_fs_path(resolved)
            if np in seen_norm:
                continue
            seen_norm.add(np)
            existing = snapshot.get(resolved) or snapshot_norm.get(np)
            if existing is not None:
                db_key = existing["path"]
                db_hash = existing["content_hash"] or ""
                db_size = existing["file_size"] if existing["file_size"] is not None else -1
                db_mtime = existing["file_mtime"] or 0.0
                db_indexed = existing["indexed_at"] or 0.0
                if db_size < 0:
                    changed = db_indexed > 0 and fmtime > db_indexed
                    if not changed:
                        stat_updates.append((fsize, fmtime, db_key))
                else:
                    changed = (fsize != db_size) or (abs(fmtime - db_mtime) > 1e-3)
                if changed:
                    modified_paths.append(db_key)
                else:
                    unchanged += 1
                    if not db_hash:
                        backfill_items.append((db_key, fsize, fmtime))
            else:
                new_candidates.append((resolved, fsize, fmtime))

        if stat_updates:
            store.db.executemany(
                "UPDATE books SET file_size=?, file_mtime=? WHERE path=?",
                stat_updates,
            )
            store.db.commit()

        if report_missing and not cancelled and scan_prefixes:
            for r in snapshot_rows:
                np = _norm_fs_path(r["path"])
                if any(np.startswith(pfx) for pfx in scan_prefixes) and np not in seen_norm:
                    if not os.path.exists(r["path"]):
                        missing_paths.append(r["path"])

        total = len(backfill_items) + len(new_candidates)
        done = 0

        for db_key, _fsize, _fmtime in backfill_items:
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            done += 1
            if emit_cb:
                emit_cb(done, total, f"Calculando hash ({done}/{total}): {Path(db_key).name}")
            digest = compute_file_hash(db_key)
            if digest:
                store.set_content_hash(db_key, digest)

        for resolved, fsize, fmtime in new_candidates:
            if cancel_cb and cancel_cb():
                cancelled = True
                break
            done += 1
            if emit_cb:
                emit_cb(done, total, f"Verificando ({done}/{total}): {Path(resolved).name}")
            digest = compute_file_hash(resolved)
            matches = store.find_by_hash(digest, exclude_path=resolved) if digest else []
            alive_dup = [m for m in matches if os.path.exists(m["path"])]
            missing_dup = [m for m in matches if not os.path.exists(m["path"])]
            if alive_dup:
                skipped_dup += 1
                continue
            meta = _extract_doc_meta(Path(resolved))
            if meta is None:
                unreadable += 1
                continue
            title, author = meta
            if missing_dup:
                relink_candidates.append(
                    (missing_dup[0]["path"], resolved, digest, title, author, fsize, fmtime)
                )
                continue
            store.upsert(resolved, title, author, content_hash=digest)
            store.set_file_stat(resolved, fsize, fmtime)
            new_paths.append(resolved)
            added += 1

        if not cancelled and input_dirs:
            now = time.time()
            store.db.executemany(
                "UPDATE watched_folders SET last_checked=? WHERE path=?",
                [(now, d) for d in input_dirs],
            )
            store.db.commit()
    finally:
        store.db.close()

    return {
        "added": added,
        "skipped_dup": skipped_dup,
        "unchanged": unchanged,
        "modified_paths": modified_paths,
        "new_paths": new_paths,
        "relink_candidates": relink_candidates,
        "missing_paths": missing_paths,
        "unavailable_folders": unavailable_folders,
        "unreadable": unreadable,
        "cancelled": cancelled,
    }


if _HAS_QT:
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
                        from covers import download_cover_online  # noqa: PLC0415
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
