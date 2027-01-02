"""Rutas virtuales, huellas deterministas y operaciones SQLite locales."""
from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from db_schema import ensure_core_schema

from .models import BOOK_COLUMNS, PACKAGE_EXT, VIRTUAL_REF_PREFIX
from .helpers import _norm_token, _normalize_doi, _normalize_isbn, _parse_identifier, _parse_rects, _split_tags


def is_virtual_path(path: str | None) -> bool:
    return bool(path) and str(path).startswith(VIRTUAL_REF_PREFIX)


def virtual_path_for_ref(ref_id: str) -> str:
    """URI temporal compatible con ``store.py`` para referencias sin PDF local."""
    return f"{VIRTUAL_REF_PREFIX}{ref_id}"


def compute_ref_id(
    book: dict[str, Any],
    *,
    content_hash: str = "",
    doi: str = "",
    isbn: str = "",
) -> str:
    """Calcula un ID portable independiente de la ruta en disco."""
    digest = (content_hash or book.get("content_hash") or "").strip().lower()
    if digest:
        return f"sha256:{digest}"
    norm_doi = _normalize_doi(doi)
    if norm_doi:
        return f"doi:{norm_doi}"
    norm_isbn = _normalize_isbn(isbn)
    if norm_isbn:
        return f"isbn:{norm_isbn}"
    raw_path = str(book.get("path") or "")
    raw_name = "" if is_virtual_path(raw_path) else Path(raw_path).name
    fp_payload = "|".join([
        _norm_token(book.get("title")),
        _norm_token(book.get("author")),
        _norm_token(book.get("year")),
        _norm_token(raw_name),
    ])
    return f"fp:{hashlib.sha256(fp_payload.encode('utf-8')).hexdigest()[:24]}"


def _entry_id(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p or "") for p in parts).encode("utf-8")).hexdigest()[:16]


def _bookmark_fingerprint(frac: Any, label: Any) -> tuple[str, str]:
    try:
        f = float(frac or 0.0)
    except (TypeError, ValueError):
        f = 0.0
    return (f"{f:.5f}", _norm_token(label))


def _annotation_fingerprint(kind: Any, frac: Any, text: Any, note: Any) -> tuple[str, str, str, str]:
    try:
        f = float(frac or 0.0)
    except (TypeError, ValueError):
        f = 0.0
    return (_norm_token(kind), f"{f:.5f}", _norm_token(text), _norm_token(note))


def _book_meta_key(title: Any, author: Any, year: Any) -> tuple[str, str, str] | None:
    nt = _norm_token(title)
    na = _norm_token(author)
    ny = _norm_token(year)
    if not nt or (not na and not ny):
        return None
    return (nt, na, ny)


def _select_existing(
    conn: sqlite3.Connection,
    table: str,
    wanted_cols: tuple[str, ...],
    order_by: str,
    tables: set[str],
) -> list[dict[str, Any]]:
    if table not in tables:
        return []
    present = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")').fetchall()}
    cols = [c for c in wanted_cols if c in present]
    if not cols:
        return []
    col_sql = ", ".join(f'"{c}"' for c in cols)
    rows = conn.execute(f'SELECT {col_sql} FROM "{table}" ORDER BY {order_by}').fetchall()
    return [{c: None for c in wanted_cols} | dict(zip(cols, row)) for row in rows]


def _load_snapshot(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    books = _select_existing(conn, "books", BOOK_COLUMNS, "COALESCE(title, ''), path", tables)
    bookmarks = _select_existing(conn, "bookmarks", ("id", "path", "frac", "label", "created"), "path, frac, id", tables)
    annotations = _select_existing(
        conn, "annotations",
        ("id", "path", "kind", "color", "text", "note", "frac", "fontsize", "rects", "created"),
        "path, frac, id", tables,
    )
    collections = _select_existing(conn, "collections", ("id", "name", "parent_id"), "id", tables)
    book_collections = _select_existing(conn, "book_collections", ("path", "collection_id"), "path, collection_id", tables)
    for book in books:
        book["tags"] = _split_tags(book.get("tags"))
        raw_p = str(book.get("path") or "")
        book["file_format"] = "" if is_virtual_path(raw_p) else Path(raw_p).suffix.lstrip(".").upper()
    for ann in annotations:
        ann["rects"] = _parse_rects(ann.get("rects"))
    return {
        "books": books,
        "bookmarks": bookmarks,
        "annotations": annotations,
        "collections": collections,
        "book_collections": book_collections,
    }


def _ensure_store_schema(conn: sqlite3.Connection) -> None:
    """Asegura el esquema canónico definido en ``db_schema.py``."""
    ensure_core_schema(conn)


def _subtree_ids(collections: list[dict[str, Any]], root_id: int, include_children: bool) -> list[int]:
    by_id = {c["id"]: c for c in collections if "id" in c}
    if root_id not in by_id:
        raise ValueError(f"No existe la colección con id={root_id}.")
    if not include_children:
        return [root_id]
    children: dict[int | None, list[int]] = {}
    for col in collections:
        children.setdefault(col.get("parent_id"), []).append(col["id"])
    ordered: list[int] = []
    seen: set[int] = set()
    queue = [root_id]
    while queue:
        cur = queue.pop(0)
        if cur in seen or cur not in by_id:
            continue
        seen.add(cur)
        ordered.append(cur)
        queue.extend(children.get(cur, []))
    return ordered


def _ancestor_ids(collections: list[dict[str, Any]], target_ids: set[int]) -> set[int]:
    by_id = {c["id"]: c for c in collections if "id" in c}
    keep: set[int] = set()
    for cid in target_ids:
        cur: int | None = cid
        visiting: set[int] = set()
        while cur is not None and cur in by_id and cur not in visiting:
            visiting.add(cur)
            keep.add(cur)
            cur = by_id[cur].get("parent_id")
    return keep


def _export_collection_nodes(
    collections: list[dict[str, Any]],
    keep_ids: set[int],
) -> tuple[list[dict[str, Any]], dict[int, str], dict[int, str]]:
    by_id = {c["id"]: c for c in collections if c.get("id") in keep_ids}
    ordered_ids = [c["id"] for c in collections if c.get("id") in keep_ids]
    key_map = {cid: f"c{idx}" for idx, cid in enumerate(ordered_ids, start=1)}
    path_cache: dict[int, str] = {}

    def resolve_rel_path(cid: int, visiting: set[int]) -> str:
        if cid in path_cache:
            return path_cache[cid]
        if cid not in by_id or cid in visiting:
            return ""
        visiting.add(cid)
        node = by_id[cid]
        name = str(node.get("name") or "").strip()
        pid = node.get("parent_id")
        parent_path = resolve_rel_path(pid, visiting) if pid in by_id else ""
        full = f"{parent_path} / {name}" if parent_path else name
        path_cache[cid] = full
        visiting.discard(cid)
        return full

    nodes: list[dict[str, Any]] = []
    for cid in ordered_ids:
        node = by_id[cid]
        pid = node.get("parent_id")
        nodes.append({
            "key": key_map[cid],
            "name": str(node.get("name") or "").strip(),
            "parent_key": key_map[pid] if pid in by_id else None,
            "path": resolve_rel_path(cid, set()),
        })
    return nodes, key_map, path_cache


def _resolve_package_path(destination: str | Path) -> Path:
    dest = Path(destination).expanduser()
    if dest.suffix.lower() not in (PACKAGE_EXT, ".zip"):
        dest = Path(f"{dest}{PACKAGE_EXT}")
    return dest


class _LocalIndex:
    """Índice en memoria de la BD local para emparejar libros y notas."""

    def __init__(self, snapshot: dict[str, list[dict[str, Any]]]) -> None:
        self.by_path: dict[str, dict[str, Any]] = {}
        self.by_hash: dict[str, list[str]] = {}
        self.by_doi: dict[str, list[str]] = {}
        self.by_isbn: dict[str, list[str]] = {}
        self.by_meta: dict[tuple[str, str, str], list[str]] = {}
        self.bookmarks_by_path: dict[str, set[tuple[str, str]]] = {}
        self.anns_by_path: dict[str, set[tuple[str, str, str, str]]] = {}

        for book in snapshot["books"]:
            self.index_book(book)
        for bm in snapshot["bookmarks"]:
            bp = str(bm.get("path") or "")
            if bp:
                self.bookmarks_by_path.setdefault(bp, set()).add(
                    _bookmark_fingerprint(bm.get("frac"), bm.get("label"))
                )
        for ann in snapshot["annotations"]:
            bp = str(ann.get("path") or "")
            if bp:
                self.anns_by_path.setdefault(bp, set()).add(
                    _annotation_fingerprint(ann.get("kind"), ann.get("frac"), ann.get("text"), ann.get("note"))
                )

    def index_book(self, book: dict[str, Any]) -> None:
        bp = str(book.get("path") or "")
        if not bp:
            return
        self.by_path[bp] = book
        ch = str(book.get("content_hash") or "").strip().lower()
        if ch:
            self.by_hash.setdefault(ch, []).append(bp)
        doi, isbn = _parse_identifier(book.get("identifier"))
        nd = _normalize_doi(doi)
        if nd:
            self.by_doi.setdefault(nd, []).append(bp)
        ni = _normalize_isbn(isbn)
        if ni:
            self.by_isbn.setdefault(ni, []).append(bp)
        mk = _book_meta_key(book.get("title"), book.get("author"), book.get("year"))
        if mk:
            self.by_meta.setdefault(mk, []).append(bp)

    def find_match(self, rec: dict[str, Any]) -> tuple[str | None, str | None]:
        """Empareja en cascada: virtual_path -> sha256 -> doi -> isbn -> (title, author, year)."""
        ref_id = str(rec.get("ref_id") or "")
        if ref_id:
            vp = virtual_path_for_ref(ref_id)
            if vp in self.by_path:
                return vp, "virtual_path"
        ch = str(rec.get("content_hash") or "").strip().lower()
        if ch and ch in self.by_hash:
            return self.by_hash[ch][0], "hash"
        doi = _normalize_doi(rec.get("doi"))
        if not doi:
            parsed_doi, _ = _parse_identifier(rec.get("identifier"))
            doi = _normalize_doi(parsed_doi)
        if doi and doi in self.by_doi:
            return self.by_doi[doi][0], "doi"
        isbn = _normalize_isbn(rec.get("isbn"))
        if not isbn:
            _, parsed_isbn = _parse_identifier(rec.get("identifier"))
            isbn = _normalize_isbn(parsed_isbn)
        if isbn and isbn in self.by_isbn:
            return self.by_isbn[isbn][0], "isbn"
        mk = _book_meta_key(rec.get("title"), rec.get("author"), rec.get("year"))
        if mk and mk in self.by_meta:
            return self.by_meta[mk][0], "metadata"
        return None, None


def _relocate_book_sql(conn: sqlite3.Connection, old_path: str, new_path: str, new_hash: str) -> None:
    """Equivalente transaccional a ``Store.relocate_book`` (sin hacer commit propio)."""
    tables = {
        row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    conn.execute(
        "UPDATE books SET path=?, content_hash=? WHERE path=?",
        (new_path, new_hash, old_path),
    )
    for fts_tbl in ("fts_pages", "plain_pages"):
        if fts_tbl in tables:
            conn.execute(f"UPDATE {fts_tbl} SET path=? WHERE path=?", (new_path, old_path))
    conn.execute("UPDATE bookmarks SET path=? WHERE path=?", (new_path, old_path))
    conn.execute("UPDATE annotations SET path=? WHERE path=?", (new_path, old_path))
    conn.execute(
        "UPDATE OR IGNORE book_collections SET path=? WHERE path=?",
        (new_path, old_path),
    )
    conn.execute("DELETE FROM book_collections WHERE path=?", (old_path,))


def _create_sqlite_backup(conn: sqlite3.Connection, db_file: Path, backup_dir: Path | None) -> Path:
    dest_dir = Path(backup_dir).expanduser() if backup_dir else (db_file.parent / "backups")
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_path = dest_dir / f"{db_file.stem}_pre_import_{stamp}_{uuid.uuid4().hex[:6]}.db"
    with contextlib.closing(sqlite3.connect(backup_path)) as dst:
        conn.backup(dst)
    return backup_path
