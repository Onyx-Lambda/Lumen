"""Inspección e importación con fusión segura de paquetes .arfexpkg."""
from __future__ import annotations

import contextlib
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .models import (
    PackageError,
    PackageImportOptions,
    PackageImportReport,
    PackageInspection,
    _MERGEABLE_TEXT_FIELDS,
)
from .helpers import _merge_tags, _norm_token, _serialize_rects, _to_float
from .db import (
    _LocalIndex,
    _annotation_fingerprint,
    _bookmark_fingerprint,
    _create_sqlite_backup,
    _ensure_store_schema,
    _load_snapshot,
    _relocate_book_sql,
    compute_ref_id,
    is_virtual_path,
    virtual_path_for_ref,
)
from .zip_io import _extract_member_safely, _open_package_and_load, _validate_zip_member_name


def inspect_package(
    package_path: str | Path,
    db_path: str | Path | None = None,
    *,
    max_json_bytes: int = 64 * 1024 * 1024,
) -> PackageInspection:
    """Inspecciona un ``.arfexpkg`` en solo lectura y calcula qué cambiaría al fusionar."""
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
    """Importa y fusiona un ``.arfexpkg`` en ``db_path`` sin pisar datos locales."""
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

                    def _try_extract_book_file(
                        arc_file=arc_file,
                        has_embedded_file=has_embedded_file,
                        title=title,
                        expected_hash=expected_hash,
                    ) -> tuple[Path | None, str]:
                        nonlocal total_extracted_bytes
                        if not (opts.extract_files and arc_file):
                            return None, ""
                        _validate_zip_member_name(str(arc_file), allowed_prefixes=("files/",))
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

                    def _try_extract_cover(rec=rec) -> str:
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
