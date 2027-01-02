"""Exportador local de la biblioteca de ArfeX (carpeta ligera o respaldo .zip).

Adaptado al esquema SQLite de ``store.py``:
- ``books`` (PK ``path`` + columnas migradas ``_NEW_COLUMNS``)
- ``bookmarks``
- ``annotations`` (incluye ``rects`` JSON, ``frac``, ``fontsize``, ``note``)
- ``collections`` (árbol con ``parent_id``)
- ``book_collections``

Usa únicamente librería estándar de Python para ejecutarse sin acoplarse a Qt
(ideal desde un QThread en PySide6) y probarse directo con unittest/pytest.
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
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from arfex_core import bibtex_escape as _escape_bib, make_bibkey, render_bibtex

SCHEMA_VERSION = "1.0.0"
APP_NAME = "ArfeX"

BOOK_COLUMNS = (
    "path",
    "title",
    "author",
    "progress",
    "fontsize",
    "last_opened",
    "added",
    "subject",
    "semester",
    "tags",
    "task_desc",
    "task_done",
    "due_date",
    "custom_cover",
    "identifier",
    "indexed_at",
    "bibkey",
    "year",
    "venue",
    "content_hash",
)

CSV_COLUMNS = (
    "path",
    "title",
    "author",
    "year",
    "venue",
    "identifier",
    "bibkey",
    "format",
    "subject",
    "semester",
    "tags",
    "collections",
    "progress",
    "task_desc",
    "task_done",
    "due_date",
    "last_opened",
    "added",
    "content_hash",
)


@dataclass(slots=True)
class ExportOptions:
    """Configuración de exportación ligera o completa."""

    include_files: bool = False         # True -> .zip portable con files/ y manifest
    include_covers: bool = True         # Copia custom_cover en covers/ si include_files=True
    include_sqlite_copy: bool = False   # True -> snapshot consistente via conn.backup()
    formats: tuple[str, ...] = ("json", "csv", "markdown", "bibtex")
    verify_sha256: bool = True


@dataclass(slots=True)
class ExportReport:
    """Resumen auditable de la exportación."""

    output_path: Path
    mode: str
    books_count: int = 0
    bookmarks_count: int = 0
    annotations_count: int = 0
    collections_count: int = 0
    files_copied: int = 0
    covers_copied: int = 0
    missing_files: list[str] = field(default_factory=list)
    missing_covers: list[str] = field(default_factory=list)
    hash_mismatches: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Utilidades internas
# ---------------------------------------------------------------------------

def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _fmt_timestamp(value: Any) -> str:
    """Convierte epoch float/int de SQLite a fecha ISO UTC legible ('' si 0/None)."""
    if not value:
        return ""
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return str(value)
    if ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OSError, OverflowError, ValueError):
        return str(value)


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _slugify(value: str, fallback: str = "documento") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", value.strip()).strip("_").lower()
    return cleaned[:64] or fallback


def _split_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in re.split(r"[,;]", text) if part.strip()]


def _parse_identifier(raw: Any) -> tuple[str | None, str | None]:
    """Separa `identifier` en (doi, isbn)."""
    text = str(raw or "").strip()
    if not text:
        return None, None
    if text.lower().startswith("doi:"):
        return text[4:].strip(), None
    if re.search(r"10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+", text):
        return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.I).strip(), None
    return None, text


def _bib_key(book: dict[str, Any]) -> str:
    raw = re.sub(r"[^a-zA-Z0-9:_-]", "", str(book.get("bibkey") or "").strip())
    if raw:
        return raw
    return make_bibkey(
        str(book.get("author") or ""),
        str(book.get("year") or ""),
        str(book.get("title") or ""),
    )

def _csv_safe(value: Any) -> Any:
    """Neutraliza prefijos de fórmula al abrir el CSV en LibreOffice/Excel."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _book_md_filename(index: int, book: dict[str, Any]) -> str:
    stem = book.get("title") or Path(str(book.get("path") or "doc")).stem
    return f"notes/{index:04d}_{_slugify(stem)}.md"


def _format_progress(raw: Any) -> str:
    """Formatea valores 0..1 (frac/progress) o 0..100 a porcentaje legible."""
    try:
        val = float(raw or 0)
    except (TypeError, ValueError):
        return str(raw or "")
    if 0 < val <= 1.0:
        return f"{val * 100:.1f} %"
    return f"{val:.1f} %"


def _build_collection_paths(collections: list[dict[str, Any]]) -> dict[int, str]:
    """Convierte `collections` (id, name, parent_id) a rutas 'Padre / Hijo'."""
    by_id = {c["id"]: c for c in collections if "id" in c}
    cache: dict[int, str] = {}

    def resolve(cid: int, visiting: set[int]) -> str:
        if cid in cache:
            return cache[cid]
        if cid not in by_id or cid in visiting:
            return ""
        visiting.add(cid)
        node = by_id[cid]
        name = str(node.get("name") or "").strip()
        pid = node.get("parent_id")
        parent_path = resolve(pid, visiting) if pid is not None else ""
        full = f"{parent_path} / {name}" if parent_path else name
        cache[cid] = full
        visiting.discard(cid)
        return full

    for cid in by_id:
        resolve(cid, set())
    return cache


def _parse_rects(raw: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


# ---------------------------------------------------------------------------
# Lectura SQLite tolerante a esquemas anteriores
# ---------------------------------------------------------------------------

def _existing_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    return {row[1] for row in rows}


def _existing_tables(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    return {row[0] for row in rows}


def _select_existing(
    conn: sqlite3.Connection,
    table: str,
    wanted_cols: tuple[str, ...],
    order_by: str,
    tables: set[str],
) -> list[dict[str, Any]]:
    if table not in tables:
        return []
    present = _existing_columns(conn, table)
    cols = [c for c in wanted_cols if c in present]
    if not cols:
        return []
    col_sql = ", ".join(f'"{c}"' for c in cols)
    rows = conn.execute(f'SELECT {col_sql} FROM "{table}" ORDER BY {order_by}').fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = {c: None for c in wanted_cols}
        for c, v in zip(cols, row):
            item[c] = v
        result.append(item)
    return result


def load_snapshot_from_sqlite(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Lee las tablas de `store.py` tolerando columnas opcionales ausentes."""
    tables = _existing_tables(conn)

    books = _select_existing(
        conn, "books", BOOK_COLUMNS, "COALESCE(title, ''), path", tables
    )
    bookmarks = _select_existing(
        conn, "bookmarks", ("id", "path", "frac", "label", "created"), "path, frac, id", tables
    )
    annotations = _select_existing(
        conn,
        "annotations",
        ("id", "path", "kind", "color", "text", "note", "frac", "fontsize", "rects", "created"),
        "path, frac, id",
        tables,
    )
    collections = _select_existing(
        conn, "collections", ("id", "name", "parent_id"), "id", tables
    )
    book_collections = _select_existing(
        conn, "book_collections", ("path", "collection_id"), "path, collection_id", tables
    )

    col_paths = _build_collection_paths(collections)
    cols_by_book: dict[str, list[str]] = {}
    for link in book_collections:
        cpath = col_paths.get(link.get("collection_id"))
        if cpath and link.get("path"):
            cols_by_book.setdefault(link["path"], []).append(cpath)

    for book in books:
        book["tags"] = _split_tags(book.get("tags"))
        book["collections"] = sorted(set(cols_by_book.get(book.get("path") or "", [])))
        book["file_format"] = Path(str(book.get("path") or "")).suffix.lstrip(".").upper()

    for ann in annotations:
        ann["rects"] = _parse_rects(ann.get("rects"))

    return {
        "books": books,
        "bookmarks": bookmarks,
        "annotations": annotations,
        "collections": collections,
        "book_collections": book_collections,
    }


# ---------------------------------------------------------------------------
# Serializadores
# ---------------------------------------------------------------------------


def render_book_markdown(
    book: dict[str, Any],
    bookmarks: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
) -> str:
    title = book.get("title") or Path(str(book.get("path") or "Sin título")).stem
    tags = ", ".join(f"`{t}`" for t in book.get("tags", [])) or "—"
    collections = ", ".join(book.get("collections", [])) or "—"
    doi, isbn = _parse_identifier(book.get("identifier"))
    ident_str = f"DOI: `{doi}`" if doi else (f"ISBN: `{isbn}`" if isbn else "—")

    lines = [
        f"# {title}",
        "",
        f"- **Autor:** {book.get('author') or '—'}",
        f"- **Año:** {book.get('year') or '—'}",
        f"- **Revista / Editorial:** {book.get('venue') or '—'}",
        f"- **Identificador:** {ident_str}",
        f"- **Clave BibTeX:** `{book.get('bibkey') or '—'}`",
        f"- **Formato:** {book.get('file_format') or '—'}",
        f"- **Materia / Semestre:** {book.get('subject') or '—'} / {book.get('semester') or '—'}",
        f"- **Colecciones:** {collections}",
        f"- **Etiquetas:** {tags}",
        f"- **Progreso:** {_format_progress(book.get('progress'))}",
        f"- **Última apertura:** {_fmt_timestamp(book.get('last_opened')) or '—'}",
        f"- **SHA-256:** `{book.get('content_hash') or '—'}`",
        f"- **Ruta original:** `{book.get('path') or '—'}`",
        "",
    ]

    if book.get("task_desc"):
        mark = "x" if book.get("task_done") else " "
        due = _fmt_timestamp(book.get("due_date"))
        due_txt = f" *(vence: {due})*" if due else ""
        lines.extend([
            "## Tarea",
            "",
            f"- [{mark}] {book['task_desc']}{due_txt}",
            "",
        ])

    if bookmarks:
        lines.extend(["## Marcadores", ""])
        for bm in bookmarks:
            label = bm.get("label") or "Marcador"
            frac_txt = _format_progress(bm.get("frac"))
            created = _fmt_timestamp(bm.get("created"))
            suffix = f" ({created})" if created else ""
            lines.append(f"- **{label}** — {frac_txt}{suffix}")
        lines.append("")

    if annotations:
        lines.extend(["## Subrayados y notas", ""])
        for ann in annotations:
            kind = ann.get("kind") or "nota"
            color = ann.get("color") or "default"
            pos = _format_progress(ann.get("frac"))
            pages = ""
            if isinstance(ann.get("rects"), dict) and ann["rects"]:
                page_list = ", ".join(
                    sorted(
                        ann["rects"].keys(),
                        key=lambda x: (0, int(x)) if str(x).isdigit() else (1, str(x)),
                    )
                )
                pages = f" · p. {page_list}"
            lines.append(f"### {kind} · {color} · {pos}{pages}")
            if ann.get("text"):
                lines.append(f"> {ann['text']}")
                lines.append("")
            if ann.get("note"):
                lines.append(str(ann["note"]))
                lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _csv_to_string(books: list[dict[str, Any]]) -> str:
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


# ---------------------------------------------------------------------------
# API pública
# ---------------------------------------------------------------------------

def export_library(
    db_path: str | Path,
    destination: str | Path,
    options: ExportOptions | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> ExportReport:
    """Exporta la biblioteca a una carpeta ligera o a un .zip portable."""
    opts = options or ExportOptions()
    db_file = Path(db_path)
    if not db_file.exists():
        raise FileNotFoundError(f"No existe la base de datos: {db_file}")

    uri = f"{db_file.resolve().as_uri()}?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        snapshot = load_snapshot_from_sqlite(conn)
        books = snapshot["books"]
        bookmarks = snapshot["bookmarks"]
        annotations = snapshot["annotations"]
        collections = snapshot["collections"]

        bm_by_book: dict[str, list[dict[str, Any]]] = {}
        for bm in bookmarks:
            bm_by_book.setdefault(bm.get("path") or "", []).append(bm)

        ann_by_book: dict[str, list[dict[str, Any]]] = {}
        for ann in annotations:
            ann_by_book.setdefault(ann.get("path") or "", []).append(ann)

        dest = Path(destination)
        mode = "full-zip" if opts.include_files else "lightweight-dir"
        report = ExportReport(
            output_path=dest,
            mode=mode,
            books_count=len(books),
            bookmarks_count=len(bookmarks),
            annotations_count=len(annotations),
            collections_count=len(collections),
        )

        if not opts.include_files:
            _write_lightweight_bundle(
                dest, snapshot, bm_by_book, ann_by_book, opts
            )
            return report

        zip_path = dest if dest.suffix.lower() == ".zip" else Path(f"{dest}.zip")
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        report.output_path = zip_path

        file_entries: list[dict[str, Any]] = []
        cover_entries: list[dict[str, Any]] = []
        seen_file_hashes: dict[str, str] = {}
        seen_cover_hashes: dict[str, str] = {}
        total = max(len(books), 1)

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            if "json" in opts.formats:
                zf.writestr(
                    "data/library.json",
                    json.dumps(snapshot, ensure_ascii=False, indent=2),
                )
            if "csv" in opts.formats:
                zf.writestr("data/library.csv", _csv_to_string(books))
            if "bibtex" in opts.formats:
                zf.writestr("data/references.bib", render_bibtex(books))
            if "markdown" in opts.formats:
                for idx, book in enumerate(books, start=1):
                    bpath = book.get("path") or ""
                    zf.writestr(
                        _book_md_filename(idx, book),
                        render_book_markdown(
                            book,
                            bm_by_book.get(bpath, []),
                            ann_by_book.get(bpath, []),
                        ),
                    )

            if opts.include_sqlite_copy:
                with tempfile.TemporaryDirectory() as tmp_dir:
                    snap_path = Path(tmp_dir) / "arfex_backup.sqlite"
                    with contextlib.closing(sqlite3.connect(snap_path)) as dst_conn:
                        conn.backup(dst_conn)
                    zf.write(snap_path, arcname="data/arfex_backup.sqlite")

            for idx, book in enumerate(books, start=1):
                raw_path = book.get("path") or ""
                if progress_cb:
                    progress_cb(idx, total, str(book.get("title") or raw_path))

                src = Path(raw_path)
                if not raw_path or not src.exists() or not src.is_file():
                    report.missing_files.append(raw_path)
                else:
                    actual_hash = _sha256_file(src)
                    expected_hash = (book.get("content_hash") or "").strip().lower()
                    if opts.verify_sha256 and expected_hash and actual_hash != expected_hash:
                        report.hash_mismatches.append(raw_path)

                    if actual_hash in seen_file_hashes:
                        arcname = seen_file_hashes[actual_hash]
                    else:
                        ext = src.suffix.lower() or ".bin"
                        arcname = f"files/{actual_hash[:12]}_{_slugify(src.stem)}{ext}"
                        zf.write(src, arcname=arcname)
                        seen_file_hashes[actual_hash] = arcname
                        report.files_copied += 1

                    file_entries.append({
                        "path": raw_path,
                        "archive_path": arcname,
                        "original_name": src.name,
                        "sha256": actual_hash,
                        "size_bytes": src.stat().st_size,
                    })

                cover_raw = (book.get("custom_cover") or "").strip()
                if opts.include_covers and cover_raw:
                    csrc = Path(cover_raw)
                    if not csrc.exists() or not csrc.is_file():
                        report.missing_covers.append(cover_raw)
                    else:
                        chash = _sha256_file(csrc)
                        if chash in seen_cover_hashes:
                            carc = seen_cover_hashes[chash]
                        else:
                            cext = csrc.suffix.lower() or ".png"
                            carc = f"covers/{chash[:12]}_{_slugify(csrc.stem)}{cext}"
                            zf.write(csrc, arcname=carc)
                            seen_cover_hashes[chash] = carc
                            report.covers_copied += 1
                        cover_entries.append({
                            "book_path": raw_path,
                            "original_cover": cover_raw,
                            "archive_path": carc,
                            "sha256": chash,
                        })

            manifest = {
                "app": APP_NAME,
                "schema_version": SCHEMA_VERSION,
                "exported_at": _utc_now_iso(),
                "mode": mode,
                "counts": {
                    "books": report.books_count,
                    "bookmarks": report.bookmarks_count,
                    "annotations": report.annotations_count,
                    "collections": report.collections_count,
                    "files_copied": report.files_copied,
                    "covers_copied": report.covers_copied,
                },
                "files": file_entries,
                "covers": cover_entries,
                "missing_files": report.missing_files,
                "missing_covers": report.missing_covers,
                "hash_mismatches": report.hash_mismatches,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

        return report


def _write_lightweight_bundle(
    dest: Path,
    snapshot: dict[str, list[dict[str, Any]]],
    bm_by_book: dict[str, list[dict[str, Any]]],
    ann_by_book: dict[str, list[dict[str, Any]]],
    opts: ExportOptions,
) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    books = snapshot["books"]

    if "json" in opts.formats:
        (dest / "library.json").write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    if "csv" in opts.formats:
        with (dest / "library.csv").open("w", encoding="utf-8", newline="") as fh:
            fh.write(_csv_to_string(books))
    if "bibtex" in opts.formats:
        (dest / "references.bib").write_text(render_bibtex(books), encoding="utf-8")
    if "markdown" in opts.formats:
        (dest / "notes").mkdir(exist_ok=True)
        for idx, book in enumerate(books, start=1):
            bpath = book.get("path") or ""
            (dest / _book_md_filename(idx, book)).write_text(
                render_book_markdown(
                    book,
                    bm_by_book.get(bpath, []),
                    ann_by_book.get(bpath, []),
                ),
                encoding="utf-8",
            )

    manifest = {
        "app": APP_NAME,
        "schema_version": SCHEMA_VERSION,
        "exported_at": _utc_now_iso(),
        "mode": "lightweight-dir",
        "counts": {
            "books": len(books),
            "bookmarks": len(snapshot["bookmarks"]),
            "annotations": len(snapshot["annotations"]),
            "collections": len(snapshot["collections"]),
        },
        "formats": list(opts.formats),
    }
    (dest / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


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
    # Exporta la biblioteca de ArfeX en segundo plano (contrato de TaskWorker).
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
