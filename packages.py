"""Exportación selectiva de paquetes portables ``.lumenpkg`` (Nivel 1, Fase 1).

Módulo puro (solo librería estándar, sin Qt ni PyMuPDF) compatible con el esquema
de ``store.py``. No modifica ``library_exporter.export_library()``.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import re
import sqlite3
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

APP_NAME = "Lumen"
PACKAGE_FORMAT = "lumen-package"
PACKAGE_SCHEMA_VERSION = "1.0.0"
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

_ISBN_CLEAN_RE = re.compile(r"[^0-9X]+")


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


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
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


def _split_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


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
        pct = float(book["progress"]) * (100.0 if 0 < float(book["progress"]) <= 1.0 else 1.0)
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
# API pública (Fase 1)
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
                            zf.write(src, arcname=archive_file)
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
                            zf.write(csrc, arcname=archive_cover)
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
