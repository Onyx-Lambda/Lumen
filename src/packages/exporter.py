"""Exportación selectiva de la biblioteca a paquetes .arfexpkg."""
from __future__ import annotations

import contextlib
import json
import sqlite3
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable

from arfex_core import render_bibtex as _render_bibtex

from .models import (
    APP_NAME,
    PACKAGE_FORMAT,
    PACKAGE_SCHEMA_VERSION,
    PACKAGE_TYPES,
    PackageExportOptions,
    PackageExportReport,
)
from .helpers import (
    _norm_token,
    _normalize_doi,
    _normalize_isbn,
    _parse_identifier,
    _render_csv,
    _render_markdown,
    _sha256_file,
    _slugify,
    _utc_now_iso,
)
from .db import (
    _ancestor_ids,
    _entry_id,
    _export_collection_nodes,
    _load_snapshot,
    _resolve_package_path,
    _subtree_ids,
    compute_ref_id,
    is_virtual_path,
)


def export_package(
    db_path: str | Path,
    destination: str | Path,
    options: PackageExportOptions | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> PackageExportReport:
    """Exporta una colección, selección, bibliografía o biblioteca a ``.arfexpkg``."""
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
