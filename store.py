"""Persistencia SQLite, búsqueda FTS5, migraciones y hash de archivos."""
from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path


from annotations import spans_to_json
from paths import DATA


def compute_file_hash(path: str, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            while chunk := fh.read(chunk_size):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()

class Store:
    """Biblioteca, progreso de lectura y marcadores en SQLite."""

    def __init__(self):
        self.db_path = DATA / "library.db"
        self.db = sqlite3.connect(self.db_path)
        self.db.execute("PRAGMA journal_mode=WAL;")
        self.db.execute("PRAGMA busy_timeout=5000;")
        self.db.execute("PRAGMA foreign_keys=ON;")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS books(
                path TEXT PRIMARY KEY, title TEXT, author TEXT,
                progress REAL DEFAULT 0, fontsize REAL DEFAULT 12,
                last_opened REAL DEFAULT 0, added REAL);
            CREATE TABLE IF NOT EXISTS bookmarks(
                id INTEGER PRIMARY KEY, path TEXT, frac REAL,
                label TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS annotations(
                id INTEGER PRIMARY KEY, path TEXT, kind TEXT, color TEXT,
                text TEXT, note TEXT, frac REAL, fontsize REAL,
                rects TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS collections(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                parent_id INTEGER,
                FOREIGN KEY(parent_id) REFERENCES collections(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS book_collections(
                path TEXT NOT NULL,
                collection_id INTEGER NOT NULL,
                PRIMARY KEY(path, collection_id)
            );
            CREATE TABLE IF NOT EXISTS watched_folders(
                path TEXT PRIMARY KEY,
                added REAL DEFAULT 0,
                last_checked REAL DEFAULT 0
            );
            """
        )
        self.db.commit()
        self._migrate()
        self.fts = self._init_fts()

    _NEW_COLUMNS = {
        "subject": "TEXT DEFAULT ''",
        "semester": "TEXT DEFAULT ''",
        "tags": "TEXT DEFAULT ''",
        "task_desc": "TEXT DEFAULT ''",
        "task_done": "INTEGER DEFAULT 0",
        "due_date": "REAL DEFAULT 0",
        "custom_cover": "TEXT DEFAULT ''",
        "identifier": "TEXT DEFAULT ''",      # ISBN o DOI, para metadatos y citas
        "indexed_at": "REAL DEFAULT 0",       # última vez que se indexó su texto
        "bibkey": "TEXT DEFAULT ''",          # clave de cita BibTeX
        "year": "TEXT DEFAULT ''",            # año de publicación
        "venue": "TEXT DEFAULT ''",           # revista (artículos) o editorial (libros)
        "content_hash": "TEXT DEFAULT ''",    # SHA-256 del archivo para duplicados/reubicación
        "favorite": "INTEGER DEFAULT 0",        # marcado con estrella en la barra lateral
        "file_size": "INTEGER DEFAULT -1",    # tamaño en bytes al último escaneo/indexación
        "file_mtime": "REAL DEFAULT 0",       # st_mtime al último escaneo/indexación
        "health_status": "TEXT DEFAULT ''",    # estado local: "", "minor" o "severe"
        "health_detail": "TEXT DEFAULT ''",    # detalle técnico local de MuPDF/lectura
        "text_status": "TEXT DEFAULT ''",      # capa de texto: "", "text", "image_only" o "empty"
    }

    def _migrate(self):
        for col, decl in self._NEW_COLUMNS.items():
            try:
                self.db.execute(f"ALTER TABLE books ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                pass  # la columna ya existe
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_books_hash ON books(content_hash)")
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_books_text_status ON books(text_status)")
        self.db.commit()

    @staticmethod
    def ensure_fts_page_map(conn: sqlite3.Connection) -> None:
        """Mantiene un índice auxiliar (fts_rowid -> path) para evitar escaneos
        completos sobre fts_pages (donde path es UNINDEXED)."""
        conn.execute(
            "CREATE TABLE IF NOT EXISTS fts_page_map("
            "fts_rowid INTEGER PRIMARY KEY, path TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_fts_page_map_path ON fts_page_map(path)"
        )
        if conn.isolation_level is not None:
            conn.commit()
        has_map = conn.execute("SELECT 1 FROM fts_page_map LIMIT 1").fetchone() is not None
        if has_map:
            return
        has_fts = conn.execute("SELECT 1 FROM fts_pages LIMIT 1").fetchone() is not None
        if not has_fts:
            return
        if conn.isolation_level is None:
            conn.execute("BEGIN IMMEDIATE")
            try:
                if conn.execute("SELECT 1 FROM fts_page_map LIMIT 1").fetchone() is None:
                    conn.execute(
                        "INSERT OR IGNORE INTO fts_page_map(fts_rowid, path) "
                        "SELECT rowid, path FROM fts_pages"
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        else:
            conn.execute(
                "INSERT OR IGNORE INTO fts_page_map(fts_rowid, path) "
                "SELECT rowid, path FROM fts_pages"
            )
            conn.commit()

    @staticmethod
    def _delete_pages_conn(conn: sqlite3.Connection, use_fts: bool, path: str) -> None:
        if use_fts:
            conn.execute(
                "DELETE FROM fts_pages WHERE rowid IN "
                "(SELECT fts_rowid FROM fts_page_map WHERE path=?)",
                (path,),
            )
            conn.execute("DELETE FROM fts_page_map WHERE path=?", (path,))
        else:
            conn.execute("DELETE FROM plain_pages WHERE path=?", (path,))

    @staticmethod
    def _replace_pages_conn(
        conn: sqlite3.Connection,
        use_fts: bool,
        path: str,
        pages: list[tuple[int, str]],
    ) -> None:
        Store._delete_pages_conn(conn, use_fts, path)
        if not pages:
            return
        if use_fts:
            max_fts = conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM fts_pages").fetchone()[0] or 0
            max_map = conn.execute("SELECT COALESCE(MAX(fts_rowid), 0) FROM fts_page_map").fetchone()[0] or 0
            base_rid = max(max_fts, max_map) + 1
            conn.executemany(
                "INSERT INTO fts_pages(rowid, path, page, body) VALUES(?,?,?,?)",
                [(base_rid + k, path, pg, body) for k, (pg, body) in enumerate(pages)],
            )
            conn.executemany(
                "INSERT INTO fts_page_map(fts_rowid, path) VALUES(?,?)",
                [(base_rid + k, path) for k in range(len(pages))],
            )
        else:
            conn.executemany(
                "INSERT INTO plain_pages(path, page, body) VALUES(?,?,?)",
                [(path, pg, body) for pg, body in pages],
            )

    @staticmethod
    def _update_pages_path_conn(
        conn: sqlite3.Connection,
        use_fts: bool,
        old_path: str,
        new_path: str,
    ) -> None:
        if use_fts:
            conn.execute(
                "UPDATE fts_pages SET path=? WHERE rowid IN "
                "(SELECT fts_rowid FROM fts_page_map WHERE path=?)",
                (new_path, old_path),
            )
            conn.execute(
                "UPDATE fts_page_map SET path=? WHERE path=?",
                (new_path, old_path),
            )
        else:
            conn.execute(
                "UPDATE plain_pages SET path=? WHERE path=?",
                (new_path, old_path),
            )

    def _init_fts(self) -> bool:
        """Crea la tabla de búsqueda de texto completo. Si FTS5 no está disponible
        en este SQLite, la búsqueda global cae a un LIKE simple (más lenta)."""
        try:
            self.db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS fts_pages USING "
                "fts5(path UNINDEXED, page UNINDEXED, body)"
            )
            self.db.commit()
            Store.ensure_fts_page_map(self.db)
            return True
        except sqlite3.OperationalError:
            self.db.executescript(
                "CREATE TABLE IF NOT EXISTS plain_pages("
                "path TEXT, page INTEGER, body TEXT);"
                "CREATE INDEX IF NOT EXISTS idx_plain_pages_path ON plain_pages(path);"
            )
            self.db.commit()
            return False

    @staticmethod
    def _sanitize_fts_query(query: str) -> str:
        words = [w.replace('"', '""') for w in query.split() if w.strip()]
        return " ".join(f'"{w}"' for w in words)

    # --- indexación y búsqueda de texto completo ---
    @staticmethod
    def _row_needs_reindex(row) -> bool:
        try:
            st = Path(row["path"]).stat()
        except OSError:
            return False
        indexed_at = row["indexed_at"] or 0
        if not indexed_at:
            return True
        fsize = row["file_size"] if row["file_size"] is not None else -1
        fmtime = row["file_mtime"] or 0.0
        if fsize >= 0:
            return st.st_size != fsize or abs(st.st_mtime - fmtime) > 1e-3
        return st.st_mtime > indexed_at

    def needs_reindex(self, path: str) -> bool:
        row = self.get(path)
        if not row:
            return False
        return self._row_needs_reindex(row)

    def paths_needing_reindex(self) -> list[str]:
        """Consulta única SQLite para detectar archivos nuevos o modificados."""
        rows = self.db.execute(
            "SELECT path, indexed_at, file_size, file_mtime FROM books"
        ).fetchall()
        return [r["path"] for r in rows if self._row_needs_reindex(r)]

    def set_file_stat(self, path: str, file_size: int, file_mtime: float) -> None:
        self.db.execute(
            "UPDATE books SET file_size=?, file_mtime=? WHERE path=?",
            (int(file_size), float(file_mtime), path),
        )
        self.db.commit()

    def set_health(self, path: str, status: str, detail: str) -> None:
        self.db.execute(
            "UPDATE books SET health_status=?, health_detail=? WHERE path=?",
            (status or "", detail or "", path),
        )
        self.db.commit()

    def set_text_status(self, path: str, status: str) -> None:
        self.db.execute(
            "UPDATE books SET text_status=? WHERE path=?",
            (status or "", path),
        )
        self.db.commit()

    def upsert_watched_folder(self, path: str, checked: bool = True) -> None:
        now = time.time()
        checked_at = now if checked else 0.0
        self.db.execute(
            "INSERT INTO watched_folders(path, added, last_checked) VALUES(?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET last_checked=CASE WHEN ? > 0 THEN ? ELSE last_checked END",
            (path, now, checked_at, checked_at, checked_at),
        )
        self.db.commit()

    def watched_folders(self) -> list[str]:
        rows = self.db.execute(
            "SELECT path FROM watched_folders ORDER BY path"
        ).fetchall()
        return [r["path"] for r in rows]

    def remove_watched_folder(self, path: str) -> None:
        self.db.execute("DELETE FROM watched_folders WHERE path=?", (path,))
        self.db.commit()

    def index_book(self, path: str, progress_cb=None) -> int:
        """(Re)indexa el texto de un documento fuera del bloqueo de escritura
        e inserta por lotes en una sola transacción corta."""
        try:
            _st = Path(path).stat()
            fsize, fmtime = int(_st.st_size), float(_st.st_mtime)
        except OSError:
            fsize, fmtime = -1, 0.0
        from index_worker import (
            DEFAULT_MIN_TEXT_CHARS,
            DEFAULT_MIN_TEXT_PAGES,
            DEFAULT_SAMPLE_BUDGET_S,
            DEFAULT_SAMPLE_PAGES,
            TEXT_STATUS_TEXT,
        )
        from pdf_engine import drain_mupdf_warnings, probe_text_layer, reset_mupdf_warnings
        from pdf_health import classify_pdf_health

        reset_mupdf_warnings()
        try:  # [lumen-hardening-4b]
            import pymupdf  # noqa: PLC0415
            doc = pymupdf.open(path)
        except Exception as ex:
            raw_warns = drain_mupdf_warnings()
            h_status, h_detail = classify_pdf_health(raw_warns, open_error=str(ex))
            if h_status:
                self.set_health(path, h_status, h_detail)
            return 0
        pages: list[tuple[int, str]] = []
        page_errors = 0
        text_status = ""
        try:
            n = doc.page_count
            if getattr(doc, "needs_pass", False):
                text_status = ""
            else:
                probe = probe_text_layer(
                    doc,
                    max_samples=DEFAULT_SAMPLE_PAGES,
                    min_chars=DEFAULT_MIN_TEXT_CHARS,
                    min_pages_with_text=DEFAULT_MIN_TEXT_PAGES,
                    budget_s=DEFAULT_SAMPLE_BUDGET_S,
                )
                text_status = probe["text_status"]
                page_errors += probe["page_errors"]
                if text_status == TEXT_STATUS_TEXT:
                    cached = probe["cached_pages"]
                    failed = probe["failed_pages"]
                    for i in range(n):
                        if i in failed:
                            if progress_cb and (i % 5 == 0 or i + 1 == n):
                                progress_cb(i + 1, n)
                            continue
                        if i in cached:
                            body = cached[i]
                        else:
                            try:
                                body = doc.load_page(i).get_text("text")
                            except Exception:
                                body = ""
                                page_errors += 1
                        if body.strip():
                            pages.append((i, body))
                        if progress_cb and (i % 5 == 0 or i + 1 == n):
                            progress_cb(i + 1, n)
                elif progress_cb and n > 0:
                    progress_cb(n, n)
        finally:
            doc.close()
        raw_warns = drain_mupdf_warnings()
        h_status, h_detail = classify_pdf_health(raw_warns, page_errors=page_errors)
        try:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            Store._replace_pages_conn(self.db, self.fts, path, pages)
            if fsize >= 0:
                self.db.execute(
                    "UPDATE books SET indexed_at=?, file_size=?, file_mtime=?, "
                    "health_status=?, health_detail=?, text_status=? WHERE path=?",
                    (time.time(), fsize, fmtime, h_status, h_detail, text_status, path),
                )
            else:
                self.db.execute(
                    "UPDATE books SET indexed_at=?, health_status=?, health_detail=?, "
                    "text_status=? WHERE path=?",
                    (time.time(), h_status, h_detail, text_status, path),
                )
            self.db.commit()
        except Exception:
            try:
                if self.db.in_transaction:
                    self.db.rollback()
            except sqlite3.Error:
                pass
            raise
        return n

    def search_library(self, query: str, limit: int = 300):
        """Busca `query` en el texto indexado de toda la biblioteca.
        Devuelve filas (path, title, page, snippet)."""
        query = query.strip()
        if not query:
            return []
        if self.fts:
            fts_q = self._sanitize_fts_query(query) or query
            rows = self.db.execute(
                "SELECT fts_pages.path AS path, books.title AS title, "
                "fts_pages.page AS page, "
                "snippet(fts_pages, 2, '〈', '〉', '…', 10) AS snippet "
                "FROM fts_pages JOIN books ON books.path = fts_pages.path "
                "WHERE fts_pages.body MATCH ? LIMIT ?",
                (fts_q, limit),
            ).fetchall()
        else:
            like = f"%{query}%"
            rows = self.db.execute(
                "SELECT plain_pages.path AS path, books.title AS title, "
                "plain_pages.page AS page, plain_pages.body AS snippet "
                "FROM plain_pages JOIN books ON books.path = plain_pages.path "
                "WHERE plain_pages.body LIKE ? LIMIT ?",
                (like, limit),
            ).fetchall()
        return rows

    def upsert(self, path, title, author, content_hash: str = ""):
        self.db.execute(
            "INSERT OR IGNORE INTO books(path,title,author,added,content_hash) VALUES(?,?,?,?,?)",
            (path, title, author, time.time(), content_hash),
        )
        if content_hash:
            self.db.execute(
                "UPDATE books SET content_hash=? WHERE path=? AND (content_hash IS NULL OR content_hash='')",
                (content_hash, path),
            )
        self.db.commit()

    def set_content_hash(self, path: str, digest: str):
        self.db.execute("UPDATE books SET content_hash=? WHERE path=?", (digest, path))
        self.db.commit()

    def find_by_hash(self, digest: str, exclude_path: str | None = None):
        if not digest:
            return []
        if exclude_path is not None:
            return self.db.execute(
                "SELECT * FROM books WHERE content_hash=? AND path!=?",
                (digest, exclude_path),
            ).fetchall()
        return self.db.execute(
            "SELECT * FROM books WHERE content_hash=?", (digest,)
        ).fetchall()

    def relocate_book(self, old_path: str, new_path: str, new_hash: str = ""):
        """Mueve un libro a una nueva ruta conservando progreso, marcadores, notas y categorías."""
        if old_path == new_path:
            if new_hash:
                self.set_content_hash(old_path, new_hash)
            return
        row = self.get(old_path)
        if not row:
            raise ValueError("El libro original no existe en la base de datos.")
        if self.get(new_path):
            raise ValueError("Ya existe otro libro registrado con esa misma ruta.")

        old_hash = row["content_hash"] or ""
        same_content = (not old_hash) or (not new_hash) or (old_hash == new_hash)
        final_hash = new_hash or old_hash
        with self.db:
            if same_content:
                self.db.execute(
                    "UPDATE books SET path=?, content_hash=? WHERE path=?",
                    (new_path, final_hash, old_path),
                )
                Store._update_pages_path_conn(self.db, self.fts, old_path, new_path)
            else:
                self.db.execute(
                    "UPDATE books SET path=?, content_hash=?, indexed_at=0 WHERE path=?",
                    (new_path, final_hash, old_path),
                )
                Store._delete_pages_conn(self.db, self.fts, old_path)
            self.db.execute("UPDATE bookmarks SET path=? WHERE path=?", (new_path, old_path))
            self.db.execute("UPDATE annotations SET path=? WHERE path=?", (new_path, old_path))
            self.db.execute(
                "UPDATE OR IGNORE book_collections SET path=? WHERE path=?",
                (new_path, old_path),
            )
            self.db.execute("DELETE FROM book_collections WHERE path=?", (old_path,))

    def all(self):
        return self.db.execute("SELECT * FROM books").fetchall()

    def get(self, path):
        return self.db.execute("SELECT * FROM books WHERE path=?", (path,)).fetchone()

    def update_meta(self, path, **kw):
        """Actualiza cualquier combinación de metadatos de catalogación/productividad."""
        allowed = {"title", "author", "subject", "semester", "tags",
                   "task_desc", "task_done", "due_date", "custom_cover",
                   "identifier", "bibkey", "year", "venue"}
        keys = [k for k in kw if k in allowed]
        if not keys:
            return
        self.db.execute(
            f"UPDATE books SET {','.join(k + '=?' for k in keys)} WHERE path=?",
            [kw[k] for k in keys] + [path],
        )
        self.db.commit()

    def distinct_values(self, column: str) -> list[str]:
        """Valores distintos no vacíos de una columna simple (subject, semester)."""
        rows = self.db.execute(f"SELECT DISTINCT {column} FROM books WHERE {column}!=''").fetchall()
        return sorted({r[0] for r in rows}, key=str.lower)

    def distinct_tags(self) -> list[str]:
        """Etiquetas distintas: la columna tags guarda una lista separada por comas."""
        out = set()
        for r in self.db.execute("SELECT tags FROM books WHERE tags!=''"):
            out.update(t.strip() for t in (r[0] or "").split(",") if t.strip())
        return sorted(out, key=str.lower)

    def set_favorite(self, path: str, enabled: bool):
        self.db.execute(
            "UPDATE books SET favorite=? WHERE path=?",
            (1 if enabled else 0, path),
        )
        self.db.commit()

    def batch_summary(self, paths: list[str]) -> dict:
        """Resumen de metadatos, etiquetas, favoritos y categorías para edición en lote."""
        uniq_paths = list(dict.fromkeys(p for p in paths if p))
        common: dict[str, str] = {}
        tag_counts: dict[str, int] = {}
        tag_label: dict[str, str] = {}
        col_counts: dict[int, int] = {}
        fav_count = 0
        fields = ("author", "subject", "semester", "year", "venue")
        if not uniq_paths:
            return {
                "count": 0,
                "common": common,
                "tag_counts": {},
                "col_counts": {},
                "fav_count": 0,
            }
        rows = []
        chunk = 900
        for i in range(0, len(uniq_paths), chunk):
            part = uniq_paths[i:i + chunk]
            qm = ",".join("?" for _ in part)
            rows.extend(
                self.db.execute(
                    f"SELECT path, author, subject, semester, year, venue, tags, favorite "
                    f"FROM books WHERE path IN ({qm})",
                    part,
                ).fetchall()
            )
        total = len(rows)
        if total:
            for f in fields:
                vals = {(r[f] or "") for r in rows}
                if len(vals) == 1:
                    common[f] = next(iter(vals))
            for r in rows:
                if r["favorite"]:
                    fav_count += 1
                seen_cf: set[str] = set()
                for tok in (r["tags"] or "").split(","):
                    t = tok.strip()
                    if not t:
                        continue
                    cf = t.casefold()
                    if cf in seen_cf:
                        continue
                    seen_cf.add(cf)
                    tag_label.setdefault(cf, t)
                    tag_counts[cf] = tag_counts.get(cf, 0) + 1
            for i in range(0, len(uniq_paths), chunk):
                part = uniq_paths[i:i + chunk]
                qm = ",".join("?" for _ in part)
                for cr in self.db.execute(
                    f"SELECT collection_id, COUNT(*) FROM book_collections "
                    f"WHERE path IN ({qm}) GROUP BY collection_id",
                    part,
                ).fetchall():
                    cid = int(cr[0])
                    col_counts[cid] = col_counts.get(cid, 0) + int(cr[1])
        return {
            "count": total,
            "common": common,
            "tag_counts": {tag_label[cf]: cnt for cf, cnt in tag_counts.items()},
            "col_counts": col_counts,
            "fav_count": fav_count,
        }

    def batch_update_books(
        self,
        paths: list[str],
        *,
        meta: dict | None = None,
        tags_add: list[str] | None = None,
        tags_remove: list[str] | None = None,
        favorite: bool | None = None,
        collections_add: list[int] | None = None,
        collections_remove: list[int] | None = None,
    ) -> int:
        """Actualiza metadatos, etiquetas, favorito y categorías en una sola transacción."""
        uniq_paths = list(dict.fromkeys(p for p in paths if p))
        if not uniq_paths:
            return 0
        allowed_meta = {
            "author", "subject", "semester", "year", "venue",
            "task_desc", "task_done", "due_date",
        }
        clean_meta = {k: v for k, v in (meta or {}).items() if k in allowed_meta}
        add_tags = [t.strip() for t in (tags_add or []) if t and t.strip()]
        rm_tags_cf = {t.strip().casefold() for t in (tags_remove or []) if t and t.strip()}
        c_add = list(dict.fromkeys(int(c) for c in (collections_add or [])))
        c_rm = list(dict.fromkeys(int(c) for c in (collections_remove or [])))

        if not (clean_meta or add_tags or rm_tags_cf or favorite is not None or c_add or c_rm):
            return 0

        chunk = 900
        with self.db:
            if clean_meta:
                set_clause = ",".join(f"{k}=?" for k in clean_meta)
                vals = list(clean_meta.values())
                for i in range(0, len(uniq_paths), chunk):
                    part = uniq_paths[i:i + chunk]
                    qm = ",".join("?" for _ in part)
                    self.db.execute(
                        f"UPDATE books SET {set_clause} WHERE path IN ({qm})",
                        vals + part,
                    )

            if favorite is not None:
                fav_val = 1 if favorite else 0
                for i in range(0, len(uniq_paths), chunk):
                    part = uniq_paths[i:i + chunk]
                    qm = ",".join("?" for _ in part)
                    self.db.execute(
                        f"UPDATE books SET favorite=? WHERE path IN ({qm})",
                        [fav_val] + part,
                    )

            if add_tags or rm_tags_cf:
                rows = []
                for i in range(0, len(uniq_paths), chunk):
                    part = uniq_paths[i:i + chunk]
                    qm = ",".join("?" for _ in part)
                    rows.extend(
                        self.db.execute(
                            f"SELECT path, tags FROM books WHERE path IN ({qm})",
                            part,
                        ).fetchall()
                    )
                updates: list[tuple[str, str]] = []
                for r in rows:
                    cur_raw = r["tags"] or ""
                    tokens = [t.strip() for t in cur_raw.split(",") if t.strip()]
                    kept: list[str] = []
                    seen_cf: set[str] = set()
                    for t in tokens:
                        cf = t.casefold()
                        if cf in rm_tags_cf or cf in seen_cf:
                            continue
                        seen_cf.add(cf)
                        kept.append(t)
                    for t in add_tags:
                        cf = t.casefold()
                        if cf not in seen_cf:
                            seen_cf.add(cf)
                            kept.append(t)
                    new_raw = ", ".join(kept)
                    if new_raw != cur_raw:
                        updates.append((new_raw, r["path"]))
                if updates:
                    self.db.executemany(
                        "UPDATE books SET tags=? WHERE path=?", updates
                    )

            if c_rm:
                for cid in c_rm:
                    for i in range(0, len(uniq_paths), chunk):
                        part = uniq_paths[i:i + chunk]
                        qm = ",".join("?" for _ in part)
                        self.db.execute(
                            f"DELETE FROM book_collections WHERE collection_id=? AND path IN ({qm})",
                            [cid] + part,
                        )

            if c_add:
                pairs = [(p, cid) for cid in c_add for p in uniq_paths]
                self.db.executemany(
                    "INSERT OR IGNORE INTO book_collections(path, collection_id) VALUES(?, ?)",
                    pairs,
                )

        return len(uniq_paths)

    def batch_remove(self, paths: list[str]) -> int:
        """Elimina varios libros de la biblioteca en una sola transacción (no borra archivos en disco)."""
        uniq_paths = list(dict.fromkeys(p for p in paths if p))
        if not uniq_paths:
            return 0
        chunk = 900
        with self.db:
            for i in range(0, len(uniq_paths), chunk):
                part = uniq_paths[i:i + chunk]
                qm = ",".join("?" for _ in part)
                for tbl in ("books", "bookmarks", "book_collections", "annotations"):
                    self.db.execute(f"DELETE FROM {tbl} WHERE path IN ({qm})", part)
            for p in uniq_paths:
                Store._delete_pages_conn(self.db, self.fts, p)
        return len(uniq_paths)

    def set_progress(self, path, frac):
        self.db.execute("UPDATE books SET progress=? WHERE path=?", (frac, path))
        self.db.commit()

    def set_font(self, path, size):
        self.db.execute("UPDATE books SET fontsize=? WHERE path=?", (size, path))
        self.db.commit()

    def touch(self, path):
        self.db.execute("UPDATE books SET last_opened=? WHERE path=?", (time.time(), path))
        self.db.commit()

    def remove(self, path):
        self.db.execute("DELETE FROM books WHERE path=?", (path,))
        self.db.execute("DELETE FROM bookmarks WHERE path=?", (path,))
        self.db.execute("DELETE FROM book_collections WHERE path=?", (path,))
        Store._delete_pages_conn(self.db, self.fts, path)
        # Descomenta la siguiente línea si también quieres borrar sus anotaciones:
        self.db.execute("DELETE FROM annotations WHERE path=?", (path,))
        self.db.commit()

    def add_bookmark(self, path, frac, label):
        self.db.execute(
            "INSERT INTO bookmarks(path,frac,label,created) VALUES(?,?,?,?)",
            (path, frac, label, time.time()),
        )
        self.db.commit()

    def bookmarks(self, path):
        return self.db.execute(
            "SELECT * FROM bookmarks WHERE path=? ORDER BY frac", (path,)
        ).fetchall()

    def del_bookmark(self, bid):
        self.db.execute("DELETE FROM bookmarks WHERE id=?", (bid,))
        self.db.commit()

    # --- anotaciones (resaltados, subrayados, notas) ---
    def add_ann(self, path, kind, color, text, note, frac, fontsize, spans):
        cur = self.db.execute(
            "INSERT INTO annotations(path,kind,color,text,note,frac,fontsize,rects,created)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (path, kind, color, text, note, frac, fontsize, spans_to_json(spans), time.time()),
        )
        self.db.commit()
        return cur.lastrowid

    def anns(self, path):
        return self.db.execute(
            "SELECT * FROM annotations WHERE path=? ORDER BY frac, id", (path,)
        ).fetchall()

    def update_ann(self, aid, **kw):
        keys = [k for k in kw if k in {"kind", "color", "note", "fontsize", "rects", "frac"}]
        if not keys:
            return
        self.db.execute(
            f"UPDATE annotations SET {','.join(k + '=?' for k in keys)} WHERE id=?",
            [kw[k] for k in keys] + [aid],
        )
        self.db.commit()

    def get_ann(self, aid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM annotations WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def restore_ann(self, data: dict):
        self.db.execute(
            "INSERT OR REPLACE INTO annotations"
            "(id, path, kind, color, text, note, frac, fontsize, rects, created)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                data["id"], data["path"], data["kind"], data["color"],
                data["text"], data["note"], data["frac"], data["fontsize"],
                data["rects"], data["created"],
            ),
        )
        self.db.commit()

    def del_ann(self, aid):
        self.db.execute("DELETE FROM annotations WHERE id=?", (aid,))
        self.db.commit()

    def all_anns_with_books(self):
        return self.db.execute(
            """
            SELECT a.*, b.title AS book_title, b.author AS book_author,
                   b.subject AS subject, b.semester AS semester, b.tags AS tags
            FROM annotations a
            JOIN books b ON b.path = a.path
            ORDER BY b.title COLLATE NOCASE, a.frac, a.id
            """
        ).fetchall()

    # --- categorías y subcarpetas (colecciones en árbol) ---
    def collections(self):
        return self.db.execute(
            "SELECT * FROM collections ORDER BY name COLLATE NOCASE"
        ).fetchall()

    def add_collection(self, name: str, parent_id: int | None = None) -> int:
        name = name.strip()
        if not name:
            return 0
        cur = self.db.execute(
            "INSERT INTO collections(name, parent_id) VALUES(?, ?)",
            (name, parent_id),
        )
        self.db.commit()
        return cur.lastrowid

    def rename_collection(self, cid: int, name: str):
        name = name.strip()
        if not name:
            return
        self.db.execute("UPDATE collections SET name=? WHERE id=?", (name, cid))
        self.db.commit()

    def delete_collection(self, cid: int):
        """Elimina la carpeta, sus subcarpetas y sus enlaces a libros (no borra los archivos)."""
        ids = self.collection_subtree_ids(cid)
        qmarks = ",".join("?" for _ in ids)
        self.db.execute(f"DELETE FROM book_collections WHERE collection_id IN ({qmarks})", ids)
        self.db.execute(f"DELETE FROM collections WHERE id IN ({qmarks})", ids)
        self.db.commit()

    def collection_subtree_ids(self, root_id: int) -> list[int]:
        """Devuelve [root_id] más los id de todas sus subcarpetas descendientes."""
        rows = self.db.execute("SELECT id, parent_id FROM collections").fetchall()
        children: dict[int | None, list[int]] = {}
        for r in rows:
            children.setdefault(r["parent_id"], []).append(r["id"])
        out, stack = [], [root_id]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(children.get(cur, []))
        return out

    def book_collection_ids(self, path: str) -> set[int]:
        rows = self.db.execute(
            "SELECT collection_id FROM book_collections WHERE path=?", (path,)
        ).fetchall()
        return {r[0] for r in rows}

    def set_book_collection(self, path: str, cid: int, enabled: bool):
        if enabled:
            self.db.execute(
                "INSERT OR IGNORE INTO book_collections(path, collection_id) VALUES(?, ?)",
                (path, cid),
            )
        else:
            self.db.execute(
                "DELETE FROM book_collections WHERE path=? AND collection_id=?",
                (path, cid),
            )
        self.db.commit()

    def books_in_collection_tree(self, cid: int) -> set[str]:
        """Rutas de todos los libros dentro de la carpeta o cualquiera de sus subcarpetas."""
        ids = self.collection_subtree_ids(cid)
        if not ids:
            return set()
        qmarks = ",".join("?" for _ in ids)
        rows = self.db.execute(
            f"SELECT DISTINCT path FROM book_collections WHERE collection_id IN ({qmarks})",
            ids,
        ).fetchall()
        return {r[0] for r in rows}
