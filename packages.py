"""Paquetes portables ``.lumenpkg``: exportación selectiva e importación con fusión.

Módulo puro (solo librería estándar, sin Qt ni PyMuPDF) compatible con el esquema
SQLite de ``store.py``. No modifica ``library_exporter.export_library()``.

- Fase 1: ``export_package()`` (collection, selection, bibliography, library).
- Fase 2: ``inspect_package()`` e ``import_package()`` con protección zip-slip,
  verificación SHA-256, respaldo SQLite automático, fusión sin sobrescribir
  datos locales y deduplicación determinista.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import math
import re
import sqlite3
import stat
import tempfile
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Callable

APP_NAME = "Lumen"
PACKAGE_FORMAT = "lumen-package"
PACKAGE_SCHEMA_VERSION = "1.0.0"
SUPPORTED_MAJOR_VERSION = 1
PACKAGE_EXT = ".lumenpkg"
PACKAGE_TYPES = ("collection", "selection", "bibliography", "library")
VIRTUAL_REF_PREFIX = "lumen-ref://"

BOOK_COLUMNS = (
    "path", "title", "author", "progress", "fontsize", "last_opened", "added",
    "subject", "semester", "tags", "task_desc", "task_done", "due_date",
    "custom_cover", "identifier", "indexed_at", "bibkey", "year", "venue",
    "content_hash",
)
CSV_COLUMNS = (
    "path", "title", "author", "year", "venue", "identifier", "bibkey", "format",
    "subject", "semester", "tags", "collections", "progress", "task_desc",
    "task_done", "due_date", "last_opened", "added", "content_hash",
)
_MERGEABLE_TEXT_FIELDS = (
    "title", "author", "subject", "semester", "identifier",
    "bibkey", "year", "venue", "content_hash",
)

_ISBN_CLEAN_RE = re.compile(r"[^0-9X]+")
_WIN_DRIVE_RE = re.compile(r"^[a-zA-Z]:")
_READ_CHUNK_BYTES = 1024 * 1024


class PackageError(ValueError):
    """Error de validación, seguridad o formato de un paquete ``.lumenpkg``."""


# ---------------------------------------------------------------------------
# Dataclasses públicas
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class PackageExportOptions:
    """Opciones de exportación para un paquete ``.lumenpkg``."""

    package_type: str = "selection"
    title: str = ""
    description: str = ""
    author: str = ""
    # Alcance
    collection_id: int | None = None
    include_subcollections: bool = True
    book_paths: tuple[str, ...] | None = None
    include_collections: bool = True
    # Contenido
    include_files: bool = False
    include_covers: bool | None = None        # None -> True si include_files else False
    include_annotations: bool | None = None   # None -> False si bibliography else True
    include_bookmarks: bool | None = None     # None -> False si bibliography else True
    # Privacidad (limpio por defecto para compartir)
    include_personal_state: bool = False      # progress, fontsize, last_opened, added
    include_tasks: bool = False               # task_desc, task_done, due_date
    include_local_paths: bool = False         # ruta absoluta en disco del remitente
    # Integridad y vistas interoperables
    hash_existing_files: bool = True
    verify_sha256: bool = True
    extra_formats: tuple[str, ...] = ("bibtex", "csv", "markdown")


@dataclass(slots=True)
class PackageExportReport:
    """Resumen auditable del paquete generado."""

    output_path: Path
    package_id: str
    package_type: str
    mode: str
    books_count: int = 0
    collections_count: int = 0
    bookmarks_count: int = 0
    annotations_count: int = 0
    files_included: int = 0
    covers_included: int = 0
    missing_files: list[str] = field(default_factory=list)
    missing_covers: list[str] = field(default_factory=list)
    hash_mismatches: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PackageInspection:
    """Vista previa de solo lectura antes de importar un ``.lumenpkg``."""

    package_path: Path
    format: str
    format_version: str
    package_type: str
    package_id: str
    title: str
    description: str
    author: str
    created_at: str
    mode: str
    privacy: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    collections: list[dict[str, Any]] = field(default_factory=list)
    books: list[dict[str, Any]] = field(default_factory=list)
    new_books_count: int = 0
    matched_books_count: int = 0
    upgrade_virtual_count: int = 0
    needs_local_file_count: int = 0
    new_bookmarks_count: int = 0
    duplicate_bookmarks_count: int = 0
    new_annotations_count: int = 0
    duplicate_annotations_count: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PackageImportOptions:
    """Opciones para importar y fusionar un ``.lumenpkg`` en la biblioteca local."""

    files_dir: str | Path | None = None
    covers_dir: str | Path | None = None
    backup_dir: str | Path | None = None
    create_backup: bool = True
    extract_files: bool = True
    extract_covers: bool = True
    import_collections: bool = True
    target_parent_collection_id: int | None = None
    import_annotations: bool = True
    import_bookmarks: bool = True
    import_personal_state: bool = False       # solo aplica a libros nuevos
    import_tasks: bool = False                # solo aplica a libros nuevos
    merge_metadata: bool = True               # solo rellena campos vacíos + une tags
    verify_sha256: bool = True
    max_member_bytes: int = 512 * 1024 * 1024
    max_total_bytes: int = 2 * 1024 * 1024 * 1024
    max_json_bytes: int = 64 * 1024 * 1024


@dataclass(slots=True)
class PackageImportReport:
    """Resumen auditable tras fusionar un ``.lumenpkg``."""

    package_path: Path
    package_id: str
    db_path: Path
    backup_path: Path | None = None
    books_added: int = 0
    books_matched: int = 0
    books_upgraded_from_virtual: int = 0
    books_needing_local_file: int = 0
    collections_created: int = 0
    collections_reused: int = 0
    collection_links_added: int = 0
    bookmarks_added: int = 0
    bookmarks_skipped: int = 0
    annotations_added: int = 0
    annotations_skipped: int = 0
    files_extracted: int = 0
    files_reused: int = 0
    covers_extracted: int = 0
    hash_mismatches: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    virtual_paths: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Utilidades puras
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _fmt_timestamp(value: Any) -> str:
    if not value:
        return ""
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return str(value)
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _sha256_file(path: Path, chunk_size: int = _READ_CHUNK_BYTES) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _slugify(value: str, fallback: str = "documento") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (value or "").strip()).strip("_").lower()
    return cleaned[:64] or fallback


def _norm_token(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _to_float(value: Any, default: float = 0.0, *, field_name: str = "") -> float:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise PackageError(f"Valor numérico inválido en '{field_name or 'campo'}': {value!r}")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise PackageError(
            f"Valor numérico inválido en '{field_name or 'campo'}': {value!r}"
        ) from exc
    if not math.isfinite(parsed):
        raise PackageError(f"Valor no finito en '{field_name or 'campo'}': {value!r}")
    return parsed


def _split_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _merge_tags(existing_raw: Any, incoming_raw: Any) -> str:
    """Une etiquetas evitando duplicados sin importar mayúsculas/espacios."""
    out: list[str] = []
    seen: set[str] = set()
    for tag in _split_tags(existing_raw) + _split_tags(incoming_raw):
        norm = _norm_token(tag)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(tag)
    return ", ".join(out)


def _parse_identifier(raw: Any) -> tuple[str | None, str | None]:
    text = str(raw or "").strip()
    if not text:
        return None, None
    if text.lower().startswith("doi:"):
        return text[4:].strip(), None
    if re.search(r"10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+", text):
        return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.I).strip(), None
    return None, text


def _normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi.strip(), flags=re.I)
    cleaned = re.sub(r"^doi:\s*", "", cleaned, flags=re.I)
    return cleaned.strip().rstrip(".,;)").lower()


def _normalize_isbn(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"^isbn(?:[-\s]*(?:10|13))?[:\s]*", "", raw.strip(), flags=re.I)
    digits = _ISBN_CLEAN_RE.sub("", cleaned.upper())
    return digits if len(digits) in (10, 13) else ""


def _parse_rects(raw: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _serialize_rects(raw: Any) -> str:
    if raw is None or raw == "":
        return "{}"
    if isinstance(raw, str):
        return raw
    return json.dumps(raw, ensure_ascii=False)


def _csv_safe(value: Any) -> Any:
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _escape_bib(value: Any) -> str:
    return str(value or "").strip().replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def _bib_key(book: dict[str, Any]) -> str:
    if book.get("bibkey"):
        cleaned = re.sub(r"[^a-zA-Z0-9:_-]", "", str(book["bibkey"]))
        if cleaned:
            return cleaned
    first_author = (book.get("author") or "").split(",")[0].strip()
    tokens = first_author.split()
    author = tokens[-1] if tokens else "anon"
    year = re.sub(r"\D+", "", str(book.get("year") or "")) or "nd"
    title_tokens = (book.get("title") or "").split()
    word = title_tokens[0] if title_tokens else "obra"
    return f"{_slugify(author, 'anon')}_{year}_{_slugify(word, 'obra')}"


def _render_bibtex(books: list[dict[str, Any]]) -> str:
    entries: list[str] = []
    used: dict[str, int] = {}
    for book in books:
        base_key = _bib_key(book)
        count = used.get(base_key, 0)
        used[base_key] = count + 1
        key = base_key if count == 0 else f"{base_key}_{count + 1}"
        doi, isbn = _parse_identifier(book.get("identifier"))
        entry_type = "article" if doi else "book"
        venue_field = "journal" if entry_type == "article" else "publisher"
        fields = (
            ("title", book.get("title")),
            ("author", book.get("author")),
            ("year", book.get("year")),
            (venue_field, book.get("venue")),
            ("doi", _normalize_doi(doi) or None),
            ("isbn", _normalize_isbn(isbn) or None),
        )
        lines = [f"@{entry_type}{{{key},"]
        for name, val in fields:
            if val is not None and str(val).strip():
                lines.append(f"  {name} = {{{_escape_bib(val)}}},")
        lines.append("}")
        entries.append("\n".join(lines))
    return "\n\n".join(entries) + ("\n" if entries else "")


def _render_csv(books: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for book in books:
        row = {col: _csv_safe(book.get(col, "")) for col in CSV_COLUMNS}
        row["format"] = _csv_safe(book.get("file_format", ""))
        row["tags"] = _csv_safe(", ".join(book.get("tags", [])))
        row["collections"] = _csv_safe(" | ".join(book.get("collections", [])))
        row["task_done"] = "1" if book.get("task_done") else "0"
        row["due_date"] = _fmt_timestamp(book.get("due_date"))
        row["last_opened"] = _fmt_timestamp(book.get("last_opened"))
        row["added"] = _fmt_timestamp(book.get("added"))
        writer.writerow(row)
    return buf.getvalue()


def _render_markdown(
    book: dict[str, Any],
    bookmarks: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
) -> str:
    title = book.get("title") or "Sin título"
    tags = ", ".join(f"`{t}`" for t in book.get("tags", [])) or "—"
    cols = ", ".join(book.get("collections", [])) or "—"
    doi, isbn = _parse_identifier(book.get("identifier"))
    ident_str = f"DOI: `{_normalize_doi(doi)}`" if doi else (f"ISBN: `{isbn}`" if isbn else "—")
    lines = [
        f"# {title}",
        "",
        f"- **Autor:** {book.get('author') or '—'}",
        f"- **Año:** {book.get('year') or '—'}",
        f"- **Revista / Editorial:** {book.get('venue') or '—'}",
        f"- **Identificador:** {ident_str}",
        f"- **Colecciones:** {cols}",
        f"- **Etiquetas:** {tags}",
    ]
    if book.get("path"):
        lines.append(f"- **Ruta original:** `{book['path']}`")
    if book.get("last_opened"):
        lines.append(f"- **Última apertura:** {_fmt_timestamp(book['last_opened'])}")
    if book.get("progress"):
        try:
            prog = _to_float(book["progress"], 0.0, field_name="progress")
        except PackageError:
            prog = 0.0
        if prog:
            pct = prog * (100.0 if 0 < prog <= 1.0 else 1.0)
            lines.append(f"- **Progreso:** {pct:.1f} %")
    lines.append("")
    if book.get("task_desc"):
        mark = "x" if book.get("task_done") else " "
        lines += ["## Tarea", "", f"- [{mark}] {book['task_desc']}", ""]
    if bookmarks:
        lines += ["## Marcadores", ""]
        for bm in bookmarks:
            pct = float(bm.get("frac") or 0) * 100.0
            lines.append(f"- **{bm.get('label') or 'Marcador'}** ({pct:.1f} %)")
        lines.append("")
    if annotations:
        lines += ["## Subrayados y notas", ""]
        for ann in annotations:
            kind = ann.get("kind") or "nota"
            pct = float(ann.get("frac") or 0) * 100.0
            lines.append(f"### {kind} ({pct:.1f} %)")
            if ann.get("text"):
                lines.append(f"> {ann['text']}")
            if ann.get("note"):
                lines.append("")
                lines.append(str(ann["note"]))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Identificadores portables y lectura tolerante de SQLite
# ---------------------------------------------------------------------------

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
    """Asegura el esquema compatible con ``store.py`` en bibliotecas nuevas o mínimas."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS books(
            path TEXT PRIMARY KEY, title TEXT, author TEXT,
            progress REAL DEFAULT 0, fontsize REAL DEFAULT 12,
            last_opened REAL DEFAULT 0, added REAL
        );
        CREATE TABLE IF NOT EXISTS bookmarks(
            id INTEGER PRIMARY KEY, path TEXT, frac REAL,
            label TEXT, created REAL
        );
        CREATE TABLE IF NOT EXISTS annotations(
            id INTEGER PRIMARY KEY, path TEXT, kind TEXT, color TEXT,
            text TEXT, note TEXT, frac REAL, fontsize REAL,
            rects TEXT, created REAL
        );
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
        """
    )
    extra_cols = {
        "subject": "TEXT DEFAULT ''",
        "semester": "TEXT DEFAULT ''",
        "tags": "TEXT DEFAULT ''",
        "task_desc": "TEXT DEFAULT ''",
        "task_done": "INTEGER DEFAULT 0",
        "due_date": "REAL DEFAULT 0",
        "custom_cover": "TEXT DEFAULT ''",
        "identifier": "TEXT DEFAULT ''",
        "indexed_at": "REAL DEFAULT 0",
        "bibkey": "TEXT DEFAULT ''",
        "year": "TEXT DEFAULT ''",
        "venue": "TEXT DEFAULT ''",
        "content_hash": "TEXT DEFAULT ''",
    }
    present = {row[1] for row in conn.execute('PRAGMA table_info("books")').fetchall()}
    for col, decl in extra_cols.items():
        if col not in present:
            conn.execute(f'ALTER TABLE books ADD COLUMN "{col}" {decl}')
    conn.execute("CREATE INDEX IF NOT EXISTS idx_books_hash ON books(content_hash)")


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


# ---------------------------------------------------------------------------
# Seguridad ZIP e indexación local para emparejamiento
# ---------------------------------------------------------------------------

def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return stat.S_ISLNK(mode)


def _validate_zip_member_name(name: str, *, allowed_prefixes: tuple[str, ...] | None = None) -> PurePosixPath:
    if not name or "\x00" in name:
        raise PackageError(f"Entrada ZIP inválida: {name!r}")
    if "\\" in name or _WIN_DRIVE_RE.match(name) or name.startswith("/"):
        raise PackageError(f"Ruta insegura dentro del paquete: {name!r}")
    pure = PurePosixPath(name)
    if any(part in ("..", "") for part in pure.parts):
        raise PackageError(f"Ruta de escape ('..') detectada en el paquete: {name!r}")
    if allowed_prefixes is not None:
        if not any(name.startswith(pref) for pref in allowed_prefixes):
            raise PackageError(f"Entrada fuera de carpetas permitidas: {name!r}")
    return pure


def _read_zip_json_safe(zf: zipfile.ZipFile, member_name: str, max_bytes: int) -> dict[str, Any]:
    _validate_zip_member_name(member_name)
    try:
        info = zf.getinfo(member_name)
    except KeyError as exc:
        raise PackageError(f"Falta el archivo obligatorio '{member_name}' en el paquete.") from exc
    if _is_symlink_info(info):
        raise PackageError(f"No se permiten enlaces simbólicos en el paquete: {member_name!r}")
    if info.file_size > max_bytes:
        raise PackageError(f"'{member_name}' excede el límite permitido ({max_bytes} bytes).")

    chunks: list[bytes] = []
    total = 0
    with zf.open(info, "r") as src:
        while chunk := src.read(_READ_CHUNK_BYTES):
            total += len(chunk)
            if total > max_bytes:
                raise PackageError(f"'{member_name}' excede el límite al descomprimirse ({max_bytes} bytes).")
            chunks.append(chunk)
    try:
        data = json.loads(b"".join(chunks).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackageError(f"'{member_name}' no es un JSON UTF-8 válido: {exc}") from exc
    if not isinstance(data, dict):
        raise PackageError(f"'{member_name}' debe contener un objeto JSON.")
    return data


def _validate_manifest_and_bundle(
    manifest: dict[str, Any],
    bundle: dict[str, Any],
) -> None:
    fmt = manifest.get("format")
    if fmt != PACKAGE_FORMAT:
        raise PackageError(f"Formato de paquete no reconocido: {fmt!r} (se esperaba {PACKAGE_FORMAT!r}).")
    version_raw = str(manifest.get("format_version") or "").strip()
    if not version_raw:
        raise PackageError("Falta 'format_version' en manifest.json.")
    major_str = version_raw.split(".", 1)[0]
    if not major_str.isdigit() or int(major_str) != SUPPORTED_MAJOR_VERSION:
        raise PackageError(
            f"Versión de formato incompatible: {version_raw!r} (major soportado: {SUPPORTED_MAJOR_VERSION})."
        )
    for key in ("collections", "books", "bookmarks", "annotations"):
        val = bundle.get(key, [])
        if not isinstance(val, list):
            raise PackageError(f"data/bundle.json['{key}'] debe ser una lista.")


def _extract_member_safely(
    zf: zipfile.ZipFile,
    member_name: str,
    target_dir: Path,
    *,
    allowed_prefixes: tuple[str, ...],
    expected_sha256: str = "",
    verify_sha256: bool = True,
    max_member_bytes: int,
    max_total_bytes: int,
    bytes_extracted_so_far: int,
) -> tuple[Path, str, bool, int]:
    """Extrae un miembro ZIP de forma segura con streaming y verificación SHA-256."""
    pure = _validate_zip_member_name(member_name, allowed_prefixes=allowed_prefixes)
    try:
        info = zf.getinfo(member_name)
    except KeyError as exc:
        raise PackageError(f"El paquete referencia un archivo inexistente: {member_name!r}") from exc
    if _is_symlink_info(info):
        raise PackageError(f"No se permiten enlaces simbólicos en el paquete: {member_name!r}")
    if info.is_dir():
        raise PackageError(f"Se esperaba un archivo y se encontró carpeta: {member_name!r}")
    if info.file_size > max_member_bytes:
        raise PackageError(f"'{member_name}' excede el límite por archivo ({max_member_bytes} bytes).")
    if bytes_extracted_so_far + info.file_size > max_total_bytes:
        raise PackageError(f"La extracción excedería el límite total ({max_total_bytes} bytes).")

    root_resolved = target_dir.resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)
    safe_filename = Path(pure.name).name
    if not safe_filename or safe_filename in (".", ".."):
        raise PackageError(f"Nombre de archivo inseguro: {member_name!r}")
    candidate = (root_resolved / safe_filename).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise PackageError(f"La ruta destino escapa del directorio permitido: {member_name!r}")

    with tempfile.NamedTemporaryFile(
        dir=root_resolved,
        prefix=f".{candidate.stem}.",
        suffix=".tmp",
        delete=False,
    ) as tmp_fh:
        tmp_path = Path(tmp_fh.name)
        digest = hashlib.sha256()
        read_bytes = 0
        try:
            with zf.open(info, "r") as src:
                while chunk := src.read(_READ_CHUNK_BYTES):
                    read_bytes += len(chunk)
                    if read_bytes > max_member_bytes:
                        raise PackageError(f"'{member_name}' excedió el límite al descomprimirse.")
                    if bytes_extracted_so_far + read_bytes > max_total_bytes:
                        raise PackageError("El paquete excedió el límite total de extracción.")
                    digest.update(chunk)
                    tmp_fh.write(chunk)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    actual_sha = digest.hexdigest()
    expected = (expected_sha256 or "").strip().lower()
    if verify_sha256 and expected and actual_sha != expected:
        tmp_path.unlink(missing_ok=True)
        raise PackageError(f"SHA-256 inválido para '{member_name}' (posible corrupción o alteración).")

    if candidate.exists() and candidate.is_file():
        if _sha256_file(candidate) == actual_sha:
            tmp_path.unlink(missing_ok=True)
            return candidate, actual_sha, True, read_bytes
        idx = 2
        while True:
            alt = (root_resolved / f"{candidate.stem}_{idx}{candidate.suffix}").resolve()
            if not alt.is_relative_to(root_resolved):
                tmp_path.unlink(missing_ok=True)
                raise PackageError("No se pudo generar un nombre destino seguro.")
            if not alt.exists():
                candidate = alt
                break
            if alt.is_file() and _sha256_file(alt) == actual_sha:
                tmp_path.unlink(missing_ok=True)
                return alt, actual_sha, True, read_bytes
            idx += 1

    tmp_path.replace(candidate)
    return candidate, actual_sha, False, read_bytes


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


def _open_package_and_load(
    package_path: str | Path,
    *,
    max_json_bytes: int,
) -> tuple[Path, zipfile.ZipFile, dict[str, Any], dict[str, Any]]:
    pkg = Path(package_path).expanduser()
    if not pkg.is_file():
        raise FileNotFoundError(f"No existe el paquete: {pkg}")
    try:
        zf = zipfile.ZipFile(pkg, "r")
    except zipfile.BadZipFile as exc:
        raise PackageError(f"El archivo no es un ZIP/.lumenpkg válido: {exc}") from exc
    try:
        manifest = _read_zip_json_safe(zf, "manifest.json", max_json_bytes)
        bundle = _read_zip_json_safe(zf, "data/bundle.json", max_json_bytes)
        _validate_manifest_and_bundle(manifest, bundle)
    except Exception:
        zf.close()
        raise
    return pkg, zf, manifest, bundle


# ---------------------------------------------------------------------------
# API pública: Exportación (Fase 1)
# ---------------------------------------------------------------------------

def export_package(
    db_path: str | Path,
    destination: str | Path,
    options: PackageExportOptions | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> PackageExportReport:
    """Exporta una colección, selección, bibliografía o biblioteca a ``.lumenpkg``."""
    opts = options or PackageExportOptions()
    if opts.package_type not in PACKAGE_TYPES:
        raise ValueError(f"package_type inválido: {opts.package_type!r}. Opciones: {PACKAGE_TYPES}.")

    db_file = Path(db_path).expanduser()
    if not db_file.exists():
        raise FileNotFoundError(f"No existe la base de datos: {db_file}")

    is_bib_only = opts.package_type == "bibliography"
    include_files = False if is_bib_only else bool(opts.include_files)
    include_covers = False if is_bib_only else (include_files if opts.include_covers is None else bool(opts.include_covers))
    include_annotations = False if is_bib_only else (True if opts.include_annotations is None else bool(opts.include_annotations))
    include_bookmarks = False if is_bib_only else (True if opts.include_bookmarks is None else bool(opts.include_bookmarks))
    include_personal = False if is_bib_only else bool(opts.include_personal_state)
    include_tasks = False if is_bib_only else bool(opts.include_tasks)
    include_local_paths = False if is_bib_only else bool(opts.include_local_paths)

    mode = "with-files" if include_files else "metadata-only"
    package_id = str(uuid.uuid4())
    output_path = _resolve_package_path(destination)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    uri = f"{db_file.resolve().as_uri()}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        snapshot = _load_snapshot(conn)

    all_books = snapshot["books"]
    all_collections = snapshot["collections"]
    all_links = snapshot["book_collections"]
    all_bookmarks = snapshot["bookmarks"]
    all_annotations = snapshot["annotations"]

    root_col_name = ""
    if opts.package_type == "collection":
        if opts.collection_id is None:
            raise ValueError("package_type='collection' requiere collection_id.")
        keep_col_ids = set(_subtree_ids(all_collections, opts.collection_id, opts.include_subcollections))
        selected_paths = {
            lnk["path"] for lnk in all_links if lnk.get("collection_id") in keep_col_ids and lnk.get("path")
        }
        selected_books = [b for b in all_books if b.get("path") in selected_paths]
        root_node = next((c for c in all_collections if c.get("id") == opts.collection_id), None)
        root_col_name = str(root_node.get("name") or "").strip() if root_node else ""
    elif opts.collection_id is not None:
        keep_col_ids = set(_subtree_ids(all_collections, opts.collection_id, opts.include_subcollections))
        selected_paths = {
            lnk["path"] for lnk in all_links if lnk.get("collection_id") in keep_col_ids and lnk.get("path")
        }
        if opts.book_paths is not None:
            selected_paths &= set(opts.book_paths)
        selected_books = [b for b in all_books if b.get("path") in selected_paths]
        root_node = next((c for c in all_collections if c.get("id") == opts.collection_id), None)
        root_col_name = str(root_node.get("name") or "").strip() if root_node else ""
        if not opts.include_collections:
            keep_col_ids = set()
    elif opts.book_paths is not None:
        selected_paths = set(opts.book_paths)
        selected_books = [b for b in all_books if b.get("path") in selected_paths]
        if opts.include_collections:
            direct_cols = {
                lnk["collection_id"]
                for lnk in all_links
                if lnk.get("path") in selected_paths and lnk.get("collection_id") is not None
            }
            keep_col_ids = _ancestor_ids(all_collections, direct_cols)
        else:
            keep_col_ids = set()
    else:
        selected_books = list(all_books)
        selected_paths = {b["path"] for b in selected_books if b.get("path")}
        keep_col_ids = {c["id"] for c in all_collections} if opts.include_collections else set()

    pkg_collections, col_key_map, col_rel_paths = _export_collection_nodes(all_collections, keep_col_ids)
    col_ids_by_book: dict[str, list[int]] = {}
    for lnk in all_links:
        cid = lnk.get("collection_id")
        bp = lnk.get("path")
        if bp in selected_paths and cid in keep_col_ids:
            col_ids_by_book.setdefault(bp, []).append(cid)

    pkg_title = (opts.title or "").strip() or (root_col_name if root_col_name else f"Paquete {APP_NAME}")

    report = PackageExportReport(
        output_path=output_path,
        package_id=package_id,
        package_type=opts.package_type,
        mode=mode,
        books_count=len(selected_books),
        collections_count=len(pkg_collections),
    )

    with tempfile.NamedTemporaryFile(
        dir=output_path.parent,
        prefix=f".{output_path.stem}.",
        suffix=".tmp",
        delete=False,
    ) as tmp_fh:
        tmp_path = Path(tmp_fh.name)

    try:
        portable_books: list[dict[str, Any]] = []
        view_books: list[dict[str, Any]] = []
        ref_by_local_path: dict[str, str] = {}
        used_refs: dict[str, int] = {}
        seen_file_hashes: dict[str, str] = {}
        seen_cover_hashes: dict[str, str] = {}
        total = max(len(selected_books), 1)

        _precompressed_exts = {
            ".pdf", ".epub", ".cbz", ".cbr", ".zip", ".7z", ".rar",
            ".gz", ".bz2", ".xz", ".png", ".jpg", ".jpeg", ".webp",
            ".gif", ".avif", ".djvu", ".djv",
        }
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for idx, book in enumerate(selected_books, start=1):
                raw_path = str(book.get("path") or "")
                if progress_cb:
                    progress_cb(idx, total, str(book.get("title") or raw_path))

                is_virtual = is_virtual_path(raw_path)
                src = None if (is_virtual or not raw_path) else Path(raw_path)
                file_exists = bool(src and src.is_file())
                db_hash = (book.get("content_hash") or "").strip().lower()
                actual_hash = ""
                size_bytes: int | None = None
                archive_file: str | None = None

                if file_exists and src is not None:
                    if include_files or (opts.hash_existing_files and not db_hash):
                        actual_hash = _sha256_file(src)
                        if opts.verify_sha256 and db_hash and actual_hash != db_hash:
                            report.hash_mismatches.append(raw_path if include_local_paths else src.name)
                    if include_files:
                        size_bytes = src.stat().st_size
                        arc_hash = actual_hash or _sha256_file(src)
                        if arc_hash in seen_file_hashes:
                            archive_file = seen_file_hashes[arc_hash]
                        else:
                            ext = src.suffix.lower() or ".bin"
                            archive_file = f"files/{arc_hash[:12]}_{_slugify(src.stem)}{ext}"
                            zf.write(
                                src,
                                arcname=archive_file,
                                compress_type=(
                                    zipfile.ZIP_STORED
                                    if ext in _precompressed_exts
                                    else zipfile.ZIP_DEFLATED
                                ),
                            )
                            seen_file_hashes[arc_hash] = archive_file
                            report.files_included += 1
                elif include_files and not is_virtual:
                    report.missing_files.append(raw_path if include_local_paths else (src.name if src else ""))

                final_hash = actual_hash or db_hash
                doi, isbn = _parse_identifier(book.get("identifier"))
                base_ref = compute_ref_id(book, content_hash=final_hash, doi=doi or "", isbn=isbn or "")
                count = used_refs.get(base_ref, 0)
                used_refs[base_ref] = count + 1
                ref_id = base_ref if count == 0 else f"{base_ref}~{count + 1}"
                if raw_path:
                    ref_by_local_path[raw_path] = ref_id

                archive_cover: str | None = None
                cover_raw = str(book.get("custom_cover") or "").strip()
                if include_covers and cover_raw:
                    csrc = Path(cover_raw)
                    if csrc.is_file():
                        chash = _sha256_file(csrc)
                        if chash in seen_cover_hashes:
                            archive_cover = seen_cover_hashes[chash]
                        else:
                            cext = csrc.suffix.lower() or ".png"
                            archive_cover = f"covers/{chash[:12]}_{_slugify(csrc.stem)}{cext}"
                            zf.write(
                                csrc,
                                arcname=archive_cover,
                                compress_type=(
                                    zipfile.ZIP_STORED
                                    if cext in _precompressed_exts
                                    else zipfile.ZIP_DEFLATED
                                ),
                            )
                            seen_cover_hashes[chash] = archive_cover
                            report.covers_included += 1
                    else:
                        report.missing_covers.append(cover_raw if include_local_paths else csrc.name)

                book_cids = sorted(set(col_ids_by_book.get(raw_path, [])))
                rel_col_paths = sorted(col_rel_paths[cid] for cid in book_cids)
                col_keys = [col_key_map[cid] for cid in book_cids]

                rec: dict[str, Any] = {
                    "ref_id": ref_id,
                    "title": book.get("title") or "",
                    "author": book.get("author") or "",
                    "year": book.get("year") or "",
                    "venue": book.get("venue") or "",
                    "identifier": book.get("identifier") or "",
                    "doi": _normalize_doi(doi) or None,
                    "isbn": _normalize_isbn(isbn) or None,
                    "bibkey": book.get("bibkey") or "",
                    "subject": book.get("subject") or "",
                    "semester": book.get("semester") or "",
                    "tags": list(book.get("tags") or []),
                    "file_format": book.get("file_format") or "",
                    "original_filename": src.name if src else "",
                    "content_hash": final_hash,
                    "size_bytes": size_bytes,
                    "collections": rel_col_paths,
                    "collection_keys": col_keys,
                    "archive_file": archive_file,
                    "archive_cover": archive_cover,
                }
                if include_local_paths and not is_virtual:
                    rec["original_path"] = raw_path
                if include_personal:
                    rec["progress"] = book.get("progress")
                    rec["fontsize"] = book.get("fontsize")
                    rec["last_opened"] = book.get("last_opened")
                    rec["added"] = book.get("added")
                if include_tasks:
                    rec["task_desc"] = book.get("task_desc") or ""
                    rec["task_done"] = bool(book.get("task_done"))
                    rec["due_date"] = book.get("due_date") or 0
                portable_books.append(rec)

                vb = dict(book)
                vb["content_hash"] = final_hash
                vb["collections"] = rel_col_paths
                if not include_local_paths or is_virtual:
                    vb["path"] = ""
                if not include_personal:
                    vb["progress"] = 0
                    vb["fontsize"] = None
                    vb["last_opened"] = 0
                    vb["added"] = 0
                if not include_tasks:
                    vb["task_desc"] = ""
                    vb["task_done"] = 0
                    vb["due_date"] = 0
                view_books.append(vb)

            portable_bookmarks: list[dict[str, Any]] = []
            bm_by_local_path: dict[str, list[dict[str, Any]]] = {}
            if include_bookmarks:
                for bm in all_bookmarks:
                    lp = str(bm.get("path") or "")
                    ref_id = ref_by_local_path.get(lp)
                    if not ref_id:
                        continue
                    frac = float(bm.get("frac") or 0.0)
                    label = str(bm.get("label") or "")
                    portable_bookmarks.append({
                        "entry_id": _entry_id(ref_id, f"{frac:.5f}", _norm_token(label)),
                        "book_ref_id": ref_id,
                        "frac": frac,
                        "label": label,
                        "created": bm.get("created") or 0,
                    })
                    bm_by_local_path.setdefault(lp, []).append(bm)
            report.bookmarks_count = len(portable_bookmarks)

            portable_annotations: list[dict[str, Any]] = []
            ann_by_local_path: dict[str, list[dict[str, Any]]] = {}
            if include_annotations:
                for ann in all_annotations:
                    lp = str(ann.get("path") or "")
                    ref_id = ref_by_local_path.get(lp)
                    if not ref_id:
                        continue
                    frac = float(ann.get("frac") or 0.0)
                    kind = str(ann.get("kind") or "")
                    text = str(ann.get("text") or "")
                    note = str(ann.get("note") or "")
                    portable_annotations.append({
                        "entry_id": _entry_id(
                            ref_id, _norm_token(kind), f"{frac:.5f}",
                            _norm_token(text), _norm_token(note),
                        ),
                        "book_ref_id": ref_id,
                        "kind": kind,
                        "color": str(ann.get("color") or ""),
                        "text": text,
                        "note": note,
                        "frac": frac,
                        "fontsize": ann.get("fontsize"),
                        "rects": ann.get("rects"),
                        "created": ann.get("created") or 0,
                    })
                    ann_by_local_path.setdefault(lp, []).append(ann)
            report.annotations_count = len(portable_annotations)

            zf.writestr(
                "data/bundle.json",
                json.dumps(
                    {
                        "collections": pkg_collections,
                        "books": portable_books,
                        "bookmarks": portable_bookmarks,
                        "annotations": portable_annotations,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            )
            if "bibtex" in opts.extra_formats:
                zf.writestr("data/references.bib", _render_bibtex(view_books))
            if "csv" in opts.extra_formats:
                zf.writestr("data/library.csv", _render_csv(view_books))
            if "markdown" in opts.extra_formats:
                for idx, (orig_book, safe_book) in enumerate(zip(selected_books, view_books), start=1):
                    lp = str(orig_book.get("path") or "")
                    stem = safe_book.get("title") or "doc"
                    zf.writestr(
                        f"notes/{idx:04d}_{_slugify(stem)}.md",
                        _render_markdown(
                            safe_book,
                            bm_by_local_path.get(lp, []) if include_bookmarks else [],
                            ann_by_local_path.get(lp, []) if include_annotations else [],
                        ),
                    )

            manifest = {
                "format": PACKAGE_FORMAT,
                "format_version": PACKAGE_SCHEMA_VERSION,
                "package_type": opts.package_type,
                "app": APP_NAME,
                "package_id": package_id,
                "title": pkg_title,
                "description": (opts.description or "").strip(),
                "author": (opts.author or "").strip(),
                "created_at": _utc_now_iso(),
                "mode": mode,
                "privacy": {
                    "include_personal_state": include_personal,
                    "include_tasks": include_tasks,
                    "include_local_paths": include_local_paths,
                    "include_annotations": include_annotations,
                    "include_bookmarks": include_bookmarks,
                    "include_covers": include_covers,
                },
                "counts": {
                    "books": report.books_count,
                    "collections": report.collections_count,
                    "bookmarks": report.bookmarks_count,
                    "annotations": report.annotations_count,
                    "files_included": report.files_included,
                    "covers_included": report.covers_included,
                },
                "missing_files": report.missing_files,
                "missing_covers": report.missing_covers,
                "hash_mismatches": report.hash_mismatches,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

        tmp_path.replace(output_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return report


# ---------------------------------------------------------------------------
# API pública: Inspección e importación con fusión (Fase 2)
# ---------------------------------------------------------------------------

def inspect_package(
    package_path: str | Path,
    db_path: str | Path | None = None,
    *,
    max_json_bytes: int = 64 * 1024 * 1024,
) -> PackageInspection:
    """Inspecciona un ``.lumenpkg`` en solo lectura y calcula qué cambiaría al fusionar."""
    pkg, zf, manifest, bundle = _open_package_and_load(package_path, max_json_bytes=max_json_bytes)
    warnings: list[str] = []
    with zf:
        zip_names = set(zf.namelist())
        local_index: _LocalIndex | None = None
        if db_path is not None:
            db_file = Path(db_path).expanduser()
            if db_file.exists():
                uri = f"{db_file.resolve().as_uri()}?mode=ro"
                with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
                    local_index = _LocalIndex(_load_snapshot(conn))

        books_preview: list[dict[str, Any]] = []
        ref_status: dict[str, tuple[str, str | None]] = {}
        new_books = 0
        matched_books = 0
        upgrade_virtual = 0
        needs_local = 0

        for rec in bundle.get("books", []):
            if not isinstance(rec, dict):
                warnings.append("Se omitió una entrada de libro mal formada en data/bundle.json.")
                continue
            ref_id = str(rec.get("ref_id") or "")
            arc_file = rec.get("archive_file")
            has_file = False
            if arc_file:
                try:
                    _validate_zip_member_name(str(arc_file), allowed_prefixes=("files/",))
                    has_file = str(arc_file) in zip_names
                    if not has_file:
                        warnings.append(f"Falta archivo empaquetado declarado: {arc_file}")
                except PackageError as exc:
                    warnings.append(str(exc))

            matched_path: str | None = None
            match_by: str | None = None
            if local_index is not None:
                matched_path, match_by = local_index.find_match(rec)

            if matched_path is None:
                status = "new"
                new_books += 1
                need_local = not has_file
            elif is_virtual_path(matched_path) and has_file:
                status = "upgrade_virtual"
                upgrade_virtual += 1
                matched_books += 1
                need_local = False
            else:
                status = "matched"
                matched_books += 1
                need_local = is_virtual_path(matched_path) and not has_file

            if need_local:
                needs_local += 1
            if ref_id:
                ref_status[ref_id] = (status, matched_path)

            books_preview.append({
                "ref_id": ref_id,
                "title": rec.get("title") or "",
                "author": rec.get("author") or "",
                "year": rec.get("year") or "",
                "match_status": status,
                "match_by": match_by,
                "matched_path": matched_path,
                "has_embedded_file": has_file,
                "needs_local_file": need_local,
                "collections": list(rec.get("collections") or []),
            })

        new_bm = dup_bm = 0
        for bm in bundle.get("bookmarks", []):
            if not isinstance(bm, dict):
                continue
            _, matched_path = ref_status.get(str(bm.get("book_ref_id") or ""), ("new", None))
            fp = _bookmark_fingerprint(bm.get("frac"), bm.get("label"))
            if matched_path and local_index and fp in local_index.bookmarks_by_path.get(matched_path, set()):
                dup_bm += 1
            else:
                new_bm += 1

        new_ann = dup_ann = 0
        for ann in bundle.get("annotations", []):
            if not isinstance(ann, dict):
                continue
            _, matched_path = ref_status.get(str(ann.get("book_ref_id") or ""), ("new", None))
            fp = _annotation_fingerprint(ann.get("kind"), ann.get("frac"), ann.get("text"), ann.get("note"))
            if matched_path and local_index and fp in local_index.anns_by_path.get(matched_path, set()):
                dup_ann += 1
            else:
                new_ann += 1

    return PackageInspection(
        package_path=pkg,
        format=str(manifest.get("format") or ""),
        format_version=str(manifest.get("format_version") or ""),
        package_type=str(manifest.get("package_type") or ""),
        package_id=str(manifest.get("package_id") or ""),
        title=str(manifest.get("title") or ""),
        description=str(manifest.get("description") or ""),
        author=str(manifest.get("author") or ""),
        created_at=str(manifest.get("created_at") or ""),
        mode=str(manifest.get("mode") or ""),
        privacy=dict(manifest.get("privacy") or {}),
        counts=dict(manifest.get("counts") or {}),
        collections=list(bundle.get("collections") or []),
        books=books_preview,
        new_books_count=new_books,
        matched_books_count=matched_books,
        upgrade_virtual_count=upgrade_virtual,
        needs_local_file_count=needs_local,
        new_bookmarks_count=new_bm,
        duplicate_bookmarks_count=dup_bm,
        new_annotations_count=new_ann,
        duplicate_annotations_count=dup_ann,
        warnings=warnings,
    )


def import_package(
    package_path: str | Path,
    db_path: str | Path,
    options: PackageImportOptions | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> PackageImportReport:
    """Importa y fusiona un ``.lumenpkg`` en ``db_path`` sin pisar datos locales."""
    opts = options or PackageImportOptions()
    db_file = Path(db_path).expanduser()
    pkg, zf, manifest, bundle = _open_package_and_load(
        package_path, max_json_bytes=opts.max_json_bytes
    )

    report = PackageImportReport(
        package_path=pkg,
        package_id=str(manifest.get("package_id") or ""),
        db_path=db_file,
    )

    files_root = Path(opts.files_dir).expanduser() if opts.files_dir else (db_file.parent / "imported_files")
    covers_root = Path(opts.covers_dir).expanduser() if opts.covers_dir else (files_root / "covers")
    newly_created_files: list[Path] = []
    total_extracted_bytes = 0

    db_existed = db_file.exists()
    db_file.parent.mkdir(parents=True, exist_ok=True)

    with zf:
        zip_names = set(zf.namelist())
        conn = sqlite3.connect(db_file)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")

            if opts.import_collections and opts.target_parent_collection_id is not None:
                has_cols_tbl = bool(
                    db_existed and conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='collections'"
                    ).fetchone()
                )
                row = (
                    conn.execute(
                        "SELECT id FROM collections WHERE id=?",
                        (opts.target_parent_collection_id,),
                    ).fetchone()
                    if has_cols_tbl
                    else None
                )
                if not row:
                    raise ValueError(
                        f"No existe la colección destino id={opts.target_parent_collection_id}."
                    )

            if opts.create_backup and db_existed:
                report.backup_path = _create_sqlite_backup(
                    conn, db_file, Path(opts.backup_dir) if opts.backup_dir else None
                )

            _ensure_store_schema(conn)
            snapshot = _load_snapshot(conn)
            local_index = _LocalIndex(snapshot)

            col_lookup: dict[tuple[int | None, str], int] = {}
            for col in snapshot["collections"]:
                col_lookup[(col.get("parent_id"), _norm_token(col.get("name")))] = int(col["id"])

            conn.execute("BEGIN IMMEDIATE")
            try:
                # 1. Crear/reutilizar árbol de colecciones
                pkg_col_key_to_id: dict[str, int] = {}
                if opts.import_collections:
                    pkg_cols = [c for c in bundle.get("collections", []) if isinstance(c, dict)]
                    cols_by_key = {str(c.get("key") or ""): c for c in pkg_cols if c.get("key")}

                    def ensure_col(col_key: str, visiting: set[str]) -> int | None:
                        if col_key in pkg_col_key_to_id:
                            return pkg_col_key_to_id[col_key]
                        node = cols_by_key.get(col_key)
                        if not node or col_key in visiting:
                            return opts.target_parent_collection_id
                        name = str(node.get("name") or "").strip()
                        if not name:
                            return opts.target_parent_collection_id
                        visiting.add(col_key)
                        parent_key = node.get("parent_key")
                        if parent_key and str(parent_key) in cols_by_key:
                            parent_id = ensure_col(str(parent_key), visiting)
                        else:
                            parent_id = opts.target_parent_collection_id
                        visiting.discard(col_key)

                        lkey = (parent_id, _norm_token(name))
                        if lkey in col_lookup:
                            cid = col_lookup[lkey]
                            report.collections_reused += 1
                        else:
                            cur = conn.execute(
                                "INSERT INTO collections(name, parent_id) VALUES(?, ?)",
                                (name, parent_id),
                            )
                            cid = int(cur.lastrowid)
                            col_lookup[lkey] = cid
                            report.collections_created += 1
                        pkg_col_key_to_id[col_key] = cid
                        return cid

                    for cnode in pkg_cols:
                        ck = str(cnode.get("key") or "")
                        if ck:
                            ensure_col(ck, set())

                # 2. Libros (emparejar, actualizar vacíos, extraer o crear URI virtual)
                books = [b for b in bundle.get("books", []) if isinstance(b, dict)]
                ref_to_local_path: dict[str, str] = {}
                total_steps = max(len(books), 1)
                now_ts = time.time()

                for idx, rec in enumerate(books, start=1):
                    ref_id = str(rec.get("ref_id") or "")
                    title = str(rec.get("title") or "").strip()
                    if progress_cb:
                        progress_cb(idx, total_steps, title or ref_id)

                    matched_path, _match_by = local_index.find_match(rec)
                    arc_file = rec.get("archive_file")
                    has_embedded_file = bool(arc_file and str(arc_file) in zip_names)
                    expected_hash = str(rec.get("content_hash") or "").strip().lower()

                    def _try_extract_book_file() -> tuple[Path | None, str]:
                        nonlocal total_extracted_bytes
                        if not (opts.extract_files and arc_file):
                            return None, ""
                        if not has_embedded_file:
                            report.warnings.append(f"Falta archivo empaquetado '{arc_file}' para '{title}'.")
                            return None, ""
                        try:
                            dest, sha_real, reused, nbytes = _extract_member_safely(
                                zf,
                                str(arc_file),
                                files_root,
                                allowed_prefixes=("files/",),
                                expected_sha256=expected_hash,
                                verify_sha256=opts.verify_sha256,
                                max_member_bytes=opts.max_member_bytes,
                                max_total_bytes=opts.max_total_bytes,
                                bytes_extracted_so_far=total_extracted_bytes,
                            )
                        except PackageError as exc:
                            if "SHA-256" in str(exc):
                                report.hash_mismatches.append(str(arc_file))
                            raise
                        total_extracted_bytes += nbytes
                        if reused:
                            report.files_reused += 1
                        else:
                            newly_created_files.append(dest)
                            report.files_extracted += 1
                        return dest, sha_real

                    def _try_extract_cover() -> str:
                        nonlocal total_extracted_bytes
                        arc_cover = rec.get("archive_cover")
                        if not (opts.extract_covers and arc_cover and str(arc_cover) in zip_names):
                            return ""
                        dest, _sha_real, reused, nbytes = _extract_member_safely(
                            zf,
                            str(arc_cover),
                            covers_root,
                            allowed_prefixes=("covers/",),
                            expected_sha256="",
                            verify_sha256=False,
                            max_member_bytes=opts.max_member_bytes,
                            max_total_bytes=opts.max_total_bytes,
                            bytes_extracted_so_far=total_extracted_bytes,
                        )
                        total_extracted_bytes += nbytes
                        if not reused:
                            newly_created_files.append(dest)
                            report.covers_extracted += 1
                        return str(dest)

                    if matched_path is None:
                        extracted_path, sha_real = _try_extract_book_file()
                        if extracted_path is not None:
                            local_path = str(extracted_path)
                            final_hash = sha_real or expected_hash
                        else:
                            if not ref_id:
                                ref_id = compute_ref_id(
                                    rec,
                                    content_hash=expected_hash,
                                    doi=str(rec.get("doi") or ""),
                                    isbn=str(rec.get("isbn") or ""),
                                )
                            local_path = virtual_path_for_ref(ref_id)
                            while local_path in local_index.by_path:
                                ref_id = f"{ref_id}~{uuid.uuid4().hex[:4]}"
                                local_path = virtual_path_for_ref(ref_id)
                            final_hash = expected_hash
                            report.books_needing_local_file += 1
                            report.virtual_paths.append(local_path)

                        cover_path = _try_extract_cover()
                        tags_str = _merge_tags("", rec.get("tags"))
                        progress = _to_float(rec.get("progress"), 0.0, field_name="progress") if opts.import_personal_state else 0.0
                        fontsize = _to_float(rec.get("fontsize"), 12.0, field_name="fontsize") if opts.import_personal_state else 12.0
                        last_opened = _to_float(rec.get("last_opened"), 0.0, field_name="last_opened") if opts.import_personal_state else 0.0
                        added = (_to_float(rec.get("added"), now_ts, field_name="added") or now_ts) if opts.import_personal_state else now_ts
                        task_desc = str(rec.get("task_desc") or "") if opts.import_tasks else ""
                        task_done = (1 if rec.get("task_done") else 0) if opts.import_tasks else 0
                        due_date = _to_float(rec.get("due_date"), 0.0, field_name="due_date") if opts.import_tasks else 0.0

                        conn.execute(
                            """INSERT INTO books(
                                path, title, author, progress, fontsize, last_opened, added,
                                subject, semester, tags, task_desc, task_done, due_date,
                                custom_cover, identifier, indexed_at, bibkey, year, venue, content_hash
                            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (
                                local_path,
                                title,
                                str(rec.get("author") or ""),
                                progress,
                                fontsize,
                                last_opened,
                                added,
                                str(rec.get("subject") or ""),
                                str(rec.get("semester") or ""),
                                tags_str,
                                task_desc,
                                task_done,
                                due_date,
                                cover_path,
                                str(rec.get("identifier") or ""),
                                0.0,
                                str(rec.get("bibkey") or ""),
                                str(rec.get("year") or ""),
                                str(rec.get("venue") or ""),
                                final_hash,
                            ),
                        )
                        local_index.index_book({
                            "path": local_path,
                            "title": title,
                            "author": str(rec.get("author") or ""),
                            "year": str(rec.get("year") or ""),
                            "venue": str(rec.get("venue") or ""),
                            "subject": str(rec.get("subject") or ""),
                            "semester": str(rec.get("semester") or ""),
                            "identifier": str(rec.get("identifier") or ""),
                            "bibkey": str(rec.get("bibkey") or ""),
                            "tags": tags_str,
                            "custom_cover": cover_path,
                            "content_hash": final_hash,
                        })
                        report.books_added += 1
                    else:
                        local_path = matched_path
                        existing_row = dict(local_index.by_path[local_path])
                        report.books_matched += 1

                        if is_virtual_path(local_path) and has_embedded_file and opts.extract_files:
                            extracted_path, sha_real = _try_extract_book_file()
                            if extracted_path is not None:
                                new_lp = str(extracted_path)
                                if new_lp not in local_index.by_path:
                                    final_hash = sha_real or expected_hash or str(existing_row.get("content_hash") or "")
                                    _relocate_book_sql(conn, local_path, new_lp, final_hash)
                                    local_index.by_path.pop(local_path, None)
                                    existing_row["path"] = new_lp
                                    existing_row["content_hash"] = final_hash
                                    local_index.index_book(existing_row)
                                    if local_path in local_index.bookmarks_by_path:
                                        local_index.bookmarks_by_path.setdefault(new_lp, set()).update(
                                            local_index.bookmarks_by_path.pop(local_path)
                                        )
                                    if local_path in local_index.anns_by_path:
                                        local_index.anns_by_path.setdefault(new_lp, set()).update(
                                            local_index.anns_by_path.pop(local_path)
                                        )
                                    local_path = new_lp
                                    report.books_upgraded_from_virtual += 1
                        elif is_virtual_path(local_path):
                            report.books_needing_local_file += 1
                            report.virtual_paths.append(local_path)

                        if opts.merge_metadata:
                            updates: dict[str, Any] = {}
                            for fld in _MERGEABLE_TEXT_FIELDS:
                                cur_val = str(existing_row.get(fld) or "").strip()
                                inc_val = str(rec.get(fld) or "").strip()
                                if not cur_val and inc_val:
                                    updates[fld] = inc_val
                            merged_tags = _merge_tags(existing_row.get("tags"), rec.get("tags"))
                            old_tags_str = _merge_tags(existing_row.get("tags"), "")
                            if merged_tags != old_tags_str:
                                updates["tags"] = merged_tags
                            if not str(existing_row.get("custom_cover") or "").strip():
                                new_cover = _try_extract_cover()
                                if new_cover:
                                    updates["custom_cover"] = new_cover
                            if updates:
                                set_clause = ", ".join(f'"{k}"=?' for k in updates)
                                conn.execute(
                                    f"UPDATE books SET {set_clause} WHERE path=?",
                                    list(updates.values()) + [local_path],
                                )
                                existing_row.update(updates)
                                local_index.index_book(existing_row)

                    if ref_id:
                        ref_to_local_path[ref_id] = local_path

                    if opts.import_collections:
                        for ckey in rec.get("collection_keys", []) or []:
                            cid = pkg_col_key_to_id.get(str(ckey))
                            if cid is not None:
                                cur = conn.execute(
                                    "INSERT OR IGNORE INTO book_collections(path, collection_id) VALUES(?, ?)",
                                    (local_path, cid),
                                )
                                if cur.rowcount == 1:
                                    report.collection_links_added += 1

                # 3. Marcadores deduplicados
                if opts.import_bookmarks:
                    for bm in bundle.get("bookmarks", []):
                        if not isinstance(bm, dict):
                            continue
                        lp = ref_to_local_path.get(str(bm.get("book_ref_id") or ""))
                        if not lp:
                            report.bookmarks_skipped += 1
                            continue
                        frac = _to_float(bm.get("frac"), 0.0, field_name="bookmark.frac")
                        label = str(bm.get("label") or "")
                        fp = _bookmark_fingerprint(frac, label)
                        seen_bms = local_index.bookmarks_by_path.setdefault(lp, set())
                        if fp in seen_bms:
                            report.bookmarks_skipped += 1
                            continue
                        created = _to_float(bm.get("created"), now_ts, field_name="bookmark.created") or now_ts
                        conn.execute(
                            "INSERT INTO bookmarks(path, frac, label, created) VALUES(?,?,?,?)",
                            (lp, frac, label, created),
                        )
                        seen_bms.add(fp)
                        report.bookmarks_added += 1

                # 4. Anotaciones deduplicadas
                if opts.import_annotations:
                    for ann in bundle.get("annotations", []):
                        if not isinstance(ann, dict):
                            continue
                        lp = ref_to_local_path.get(str(ann.get("book_ref_id") or ""))
                        if not lp:
                            report.annotations_skipped += 1
                            continue
                        frac = _to_float(ann.get("frac"), 0.0, field_name="annotation.frac")
                        kind = str(ann.get("kind") or "")
                        color = str(ann.get("color") or "")
                        text = str(ann.get("text") or "")
                        note = str(ann.get("note") or "")
                        fp = _annotation_fingerprint(kind, frac, text, note)
                        seen_anns = local_index.anns_by_path.setdefault(lp, set())
                        if fp in seen_anns:
                            report.annotations_skipped += 1
                            continue
                        fontsize = _to_float(ann.get("fontsize"), 12.0, field_name="annotation.fontsize")
                        rects_json = _serialize_rects(ann.get("rects"))
                        created = _to_float(ann.get("created"), now_ts, field_name="annotation.created") or now_ts
                        conn.execute(
                            "INSERT INTO annotations(path, kind, color, text, note, frac, fontsize, rects, created)"
                            " VALUES(?,?,?,?,?,?,?,?,?)",
                            (lp, kind, color, text, note, frac, fontsize, rects_json, created),
                        )
                        seen_anns.add(fp)
                        report.annotations_added += 1

                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                for created_f in newly_created_files:
                    created_f.unlink(missing_ok=True)
                raise
        finally:
            conn.close()

    return report
