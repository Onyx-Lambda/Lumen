"""Suite de casos borde y estabilidad (Fase 4) para paquetes .arfexpkg."""
from __future__ import annotations

import json
import os
import sqlite3
import stat
import zipfile
from pathlib import Path
from typing import Callable

import pytest

from packages import (
    PACKAGE_FORMAT,
    PACKAGE_SCHEMA_VERSION,
    PackageError,
    PackageExportOptions,
    PackageImportOptions,
    _ensure_store_schema,
    _validate_zip_member_name,
    export_package,
    import_package,
    inspect_package,
    is_virtual_path,
)


def _create_store_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    _ensure_store_schema(conn)
    conn.commit()
    return conn


def _seed_book(
    conn: sqlite3.Connection,
    path: str,
    *,
    title: str,
    author: str = "",
    year: str = "",
    venue: str = "",
    identifier: str = "",
    tags: str = "",
    progress: float = 0.0,
    task_desc: str = "",
    task_done: int = 0,
    due_date: float = 0.0,
    content_hash: str = "",
) -> None:
    conn.execute(
        """INSERT INTO books(
            path, title, author, progress, fontsize, last_opened, added,
            subject, semester, tags, task_desc, task_done, due_date,
            custom_cover, identifier, indexed_at, bibkey, year, venue, content_hash
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            path, title, author, progress, 12.0, 1700000000.0 if progress else 0.0, 1700000000.0,
            "", "", tags, task_desc, task_done, due_date,
            "", identifier, 0.0, "", year, venue, content_hash,
        ),
    )
    conn.commit()


def _rewrite_zip(
    src_zip: Path,
    dst_zip: Path,
    mutator: Callable[[dict[str, bytes]], None],
) -> Path:
    entries: dict[str, bytes] = {}
    with zipfile.ZipFile(src_zip, "r") as zin:
        for name in zin.namelist():
            entries[name] = zin.read(name)
    mutator(entries)
    with zipfile.ZipFile(dst_zip, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, payload in entries.items():
            zinfo = zipfile.ZipInfo(name)
            zinfo.filename = name
            zinfo.compress_type = zipfile.ZIP_DEFLATED
            zinfo.external_attr = (0o40775 << 16) | 0x10 if name.endswith("/") else 0o600 << 16
            zout.writestr(zinfo, payload)
    return dst_zip


def _make_two_book_pkg(tmp_path: Path, *, include_files: bool = True) -> tuple[Path, Path, Path, Path]:
    src_db = tmp_path / "src" / "library.db"
    conn = _create_store_db(src_db)
    pdf_a = tmp_path / "src_pdfs" / "alpha.pdf"
    pdf_b = tmp_path / "src_pdfs" / "beta.pdf"
    pdf_a.parent.mkdir(parents=True, exist_ok=True)
    pdf_a.write_bytes(b"%PDF-1.4\nBook Alpha\n")
    pdf_b.write_bytes(b"%PDF-1.4\nBook Beta\n")

    col_id = conn.execute("INSERT INTO collections(name, parent_id) VALUES(?, NULL)", ("Seminario",)).lastrowid
    _seed_book(
        conn, str(pdf_a), title="Alpha", author="Ana Ruiz", year="2025",
        identifier="10.1000/alpha", tags="macro, teoria", progress=0.45,
        task_desc="Leer cap 1", task_done=1,
    )
    _seed_book(
        conn, str(pdf_b), title="Beta", author="Luis Soto", year="2024",
        identifier="ISBN 978-0-306-40615-7", tags="historia",
    )
    conn.execute("INSERT INTO book_collections(path, collection_id) VALUES(?, ?)", (str(pdf_a), col_id))
    conn.execute(
        "INSERT INTO bookmarks(path, frac, label, created) VALUES(?,?,?,?)",
        (str(pdf_a), 0.25, "Inicio", 1700000001.0),
    )
    conn.execute(
        "INSERT INTO annotations(path, kind, color, text, note, frac, fontsize, rects, created)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (str(pdf_a), "highlight", "#ff0", "Cita clave", "Revisar", 0.30, 12.0, "{}", 1700000002.0),
    )
    conn.commit()
    conn.close()

    pkg = tmp_path / ("two_books_files.arfexpkg" if include_files else "two_books_meta.arfexpkg")
    export_package(
        src_db,
        pkg,
        PackageExportOptions(package_type="library", include_files=include_files),
    )
    return src_db, pkg, pdf_a, pdf_b


def test_import_into_nonexistent_db(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=True)
    new_db = tmp_path / "nueva_carpeta" / "library.db"
    files_dir = tmp_path / "files_out"

    report = import_package(pkg, new_db, PackageImportOptions(files_dir=files_dir))
    assert new_db.exists()
    assert report.backup_path is None
    assert report.books_added == 2
    assert report.collections_created == 1
    assert report.bookmarks_added == 1
    assert report.annotations_added == 1
    assert report.files_extracted == 2


def test_virtual_ref_full_upgrade_cycle(tmp_path: Path) -> None:
    src_db, meta_pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=False)
    dst_db = tmp_path / "dst" / "library.db"
    files_dir = tmp_path / "dst_files"

    rep1 = import_package(meta_pkg, dst_db, PackageImportOptions(files_dir=files_dir))
    assert rep1.books_added == 2
    assert rep1.books_needing_local_file == 2
    assert all(is_virtual_path(p) for p in rep1.virtual_paths)

    full_pkg = tmp_path / "full.arfexpkg"
    export_package(src_db, full_pkg, PackageExportOptions(package_type="library", include_files=True))

    ins = inspect_package(full_pkg, dst_db)
    assert ins.upgrade_virtual_count == 2
    assert ins.new_books_count == 0
    assert all(b["match_status"] == "upgrade_virtual" for b in ins.books)

    rep2 = import_package(full_pkg, dst_db, PackageImportOptions(files_dir=files_dir))
    assert rep2.books_added == 0
    assert rep2.books_matched == 2
    assert rep2.books_upgraded_from_virtual == 2
    assert rep2.bookmarks_added == 0
    assert rep2.annotations_added == 0

    with sqlite3.connect(dst_db) as conn:
        paths = [r[0] for r in conn.execute("SELECT path FROM books").fetchall()]
        assert len(paths) == 2
        assert all(not is_virtual_path(p) and Path(p).is_file() for p in paths)
        bm_paths = [r[0] for r in conn.execute("SELECT path FROM bookmarks").fetchall()]
        ann_paths = [r[0] for r in conn.execute("SELECT path FROM annotations").fetchall()]
        col_paths = [r[0] for r in conn.execute("SELECT path FROM book_collections").fetchall()]
        assert bm_paths and all(not is_virtual_path(p) for p in bm_paths)
        assert ann_paths and all(not is_virtual_path(p) for p in ann_paths)
        assert col_paths and all(not is_virtual_path(p) for p in col_paths)


def test_with_files_extract_false_creates_virtual_ref(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=True)
    dst_db = tmp_path / "dst" / "library.db"
    rep = import_package(pkg, dst_db, PackageImportOptions(extract_files=False))
    assert rep.books_added == 2
    assert rep.files_extracted == 0
    assert rep.books_needing_local_file == 2
    assert all(is_virtual_path(p) for p in rep.virtual_paths)


def test_sha256_mismatch_rolls_back_and_cleans_files(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=True)
    tampered = tmp_path / "tampered.arfexpkg"

    def corrupt_second(entries: dict[str, bytes]) -> None:
        bundle = json.loads(entries["data/bundle.json"].decode("utf-8"))
        beta_arc = next(b["archive_file"] for b in bundle["books"] if b["title"] == "Beta")
        entries[beta_arc] = entries[beta_arc] + b"X"

    _rewrite_zip(pkg, tampered, corrupt_second)

    dst_db = tmp_path / "dst" / "library.db"
    conn = _create_store_db(dst_db)
    _seed_book(conn, "/existente/libro.pdf", title="Local previo")
    conn.close()

    files_dir = tmp_path / "extracted"
    with pytest.raises(PackageError, match="SHA-256"):
        import_package(tampered, dst_db, PackageImportOptions(files_dir=files_dir))

    with sqlite3.connect(dst_db) as conn:
        rows = conn.execute("SELECT title FROM books").fetchall()
        assert rows == [("Local previo",)]
    assert not files_dir.exists() or list(files_dir.iterdir()) == []


@pytest.mark.parametrize(
    "bad_name",
    ["../../evil.pdf", "/etc/passwd", "files\\..\\evil.pdf", "C:/evil.pdf"],
)
def test_rejects_unsafe_zip_paths(tmp_path: Path, bad_name: str) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=False)
    evil_pkg = tmp_path / "evil.arfexpkg"

    def inject_bad_path(entries: dict[str, bytes]) -> None:
        bundle = json.loads(entries["data/bundle.json"].decode("utf-8"))
        bundle["books"][0]["archive_file"] = bad_name
        entries["data/bundle.json"] = json.dumps(bundle).encode("utf-8")
        entries[bad_name] = b"%PDF-1.4\nmalicioso\n"

    _rewrite_zip(pkg, evil_pkg, inject_bad_path)

    ins = inspect_package(evil_pkg)
    assert ins.warnings

    with pytest.raises(PackageError):
        import_package(evil_pkg, tmp_path / "dst.db", PackageImportOptions(files_dir=tmp_path / "out"))


def test_rejects_null_byte_member_name() -> None:
    with pytest.raises(PackageError):
        _validate_zip_member_name("files/a\x00.pdf", allowed_prefixes=("files/",))


@pytest.mark.parametrize("symlink_target", ["manifest.json", "files/fake.pdf"])
def test_rejects_symlink_members(tmp_path: Path, symlink_target: str) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=False)
    sym_pkg = tmp_path / "symlink.arfexpkg"

    with zipfile.ZipFile(pkg, "r") as zin, zipfile.ZipFile(sym_pkg, "w") as zout:
        if symlink_target == "files/fake.pdf":
            for item in zin.infolist():
                if item.filename == "data/bundle.json":
                    bundle = json.loads(zin.read(item.filename).decode("utf-8"))
                    bundle["books"][0]["archive_file"] = symlink_target
                    zout.writestr("data/bundle.json", json.dumps(bundle).encode("utf-8"))
                else:
                    zout.writestr(item, zin.read(item.filename))
        else:
            for item in zin.infolist():
                if item.filename == symlink_target:
                    continue
                zout.writestr(item, zin.read(item.filename))
        zi = zipfile.ZipInfo(symlink_target)
        zi.create_system = 3
        zi.external_attr = (stat.S_IFLNK | 0o777) << 16
        zout.writestr(zi, "/etc/passwd")

    with pytest.raises(PackageError, match="simbólicos"):
        import_package(sym_pkg, tmp_path / "dst.db", PackageImportOptions(files_dir=tmp_path / "out"))


def test_rejects_bad_archive_and_manifest_versions(tmp_path: Path) -> None:
    not_zip = tmp_path / "not_a_zip.arfexpkg"
    not_zip.write_bytes(b"esto no es un zip")
    with pytest.raises(PackageError):
        inspect_package(not_zip)

    missing_manifest = tmp_path / "no_manifest.arfexpkg"
    with zipfile.ZipFile(missing_manifest, "w") as zf:
        zf.writestr("data/bundle.json", "{}")
    with pytest.raises(PackageError, match="manifest.json"):
        inspect_package(missing_manifest)

    missing_bundle = tmp_path / "no_bundle.arfexpkg"
    with zipfile.ZipFile(missing_bundle, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps({"format": PACKAGE_FORMAT, "format_version": PACKAGE_SCHEMA_VERSION}),
        )
    with pytest.raises(PackageError, match="bundle.json"):
        inspect_package(missing_bundle)

    bad_format = tmp_path / "bad_fmt.arfexpkg"
    with zipfile.ZipFile(bad_format, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": "otro", "format_version": "1.0.0"}))
        zf.writestr("data/bundle.json", json.dumps({"books": []}))
    with pytest.raises(PackageError, match="Formato"):
        inspect_package(bad_format)

    bad_version = tmp_path / "bad_ver.arfexpkg"
    with zipfile.ZipFile(bad_version, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": PACKAGE_FORMAT, "format_version": "2.0.0"}))
        zf.writestr("data/bundle.json", json.dumps({"books": []}))
    with pytest.raises(PackageError, match="incompatible"):
        inspect_package(bad_version)

    bad_books_type = tmp_path / "bad_books.arfexpkg"
    with zipfile.ZipFile(bad_books_type, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": PACKAGE_FORMAT, "format_version": "1.0.0"}))
        zf.writestr("data/bundle.json", json.dumps({"books": "no-es-lista"}))
    with pytest.raises(PackageError, match="debe ser una lista"):
        inspect_package(bad_books_type)


def test_enforces_size_limits(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=True)
    with pytest.raises(PackageError, match="límite"):
        inspect_package(pkg, max_json_bytes=32)

    files_dir = tmp_path / "out_lim"
    with pytest.raises(PackageError, match="límite"):
        import_package(pkg, tmp_path / "lim1.db", PackageImportOptions(files_dir=files_dir, max_member_bytes=5))
    assert not files_dir.exists() or list(files_dir.iterdir()) == []

    with pytest.raises(PackageError, match="límite"):
        import_package(pkg, tmp_path / "lim2.db", PackageImportOptions(files_dir=files_dir, max_total_bytes=20))
    assert not files_dir.exists() or list(files_dir.iterdir()) == []


@pytest.mark.parametrize(
    "section,field,bad_value",
    [
        ("books", "progress", "oops"),
        ("bookmarks", "frac", "no-num"),
        ("annotations", "frac", float("nan")),
        ("annotations", "fontsize", True),
    ],
)
def test_malformed_numeric_fields_raise_package_error(
    tmp_path: Path, section: str, field: str, bad_value
) -> None:
    src_db, _, _, _ = _make_two_book_pkg(tmp_path, include_files=False)
    pkg = tmp_path / "personal.arfexpkg"
    export_package(
        src_db,
        pkg,
        PackageExportOptions(package_type="library", include_personal_state=True),
    )
    corrupt = tmp_path / "bad_num.arfexpkg"

    def mutate(entries: dict[str, bytes]) -> None:
        bundle = json.loads(entries["data/bundle.json"].decode("utf-8"))
        bundle[section][0][field] = bad_value
        entries["data/bundle.json"] = json.dumps(bundle).encode("utf-8")

    _rewrite_zip(pkg, corrupt, mutate)

    with pytest.raises(PackageError):
        import_package(
            corrupt,
            tmp_path / "dst.db",
            PackageImportOptions(import_personal_state=True),
        )


def test_basename_collision_and_idempotent_reimport(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=True)
    with zipfile.ZipFile(pkg, "r") as zf:
        bundle = json.loads(zf.read("data/bundle.json").decode("utf-8"))
    alpha_arc_name = Path(bundle["books"][0]["archive_file"]).name

    files_dir = tmp_path / "collision_dir"
    files_dir.mkdir(parents=True, exist_ok=True)
    foreign_file = files_dir / alpha_arc_name
    foreign_file.write_bytes(b"ARCHIVO PREVIO AJENO")

    dst_db = tmp_path / "dst.db"
    rep1 = import_package(pkg, dst_db, PackageImportOptions(files_dir=files_dir))
    assert foreign_file.read_bytes() == b"ARCHIVO PREVIO AJENO"
    assert rep1.files_extracted == 2

    with sqlite3.connect(dst_db) as conn:
        alpha_path = conn.execute("SELECT path FROM books WHERE title='Alpha'").fetchone()[0]
    assert Path(alpha_path).name.endswith("_2.pdf")

    rep2 = import_package(pkg, dst_db, PackageImportOptions(files_dir=files_dir))
    assert rep2.books_added == 0
    assert rep2.books_matched == 2
    assert rep2.files_extracted == 0
    assert rep2.bookmarks_added == 0
    assert rep2.annotations_added == 0
    assert not any(p.name.endswith("_3.pdf") for p in files_dir.iterdir())


def test_cyclic_and_case_insensitive_collections(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=False)
    dst_db = tmp_path / "dst.db"
    conn = _create_store_db(dst_db)
    existing_col = conn.execute("INSERT INTO collections(name, parent_id) VALUES(?, NULL)", ("física",)).lastrowid
    conn.commit()
    conn.close()

    with pytest.raises(ValueError, match="colección destino"):
        import_package(
            pkg,
            dst_db,
            PackageImportOptions(target_parent_collection_id=99999, backup_dir=tmp_path / "bk_none"),
        )
    assert not (tmp_path / "bk_none").exists()

    cyclic_pkg = tmp_path / "cyclic.arfexpkg"

    def make_cycle(entries: dict[str, bytes]) -> None:
        bundle = json.loads(entries["data/bundle.json"].decode("utf-8"))
        bundle["collections"] = [
            {"key": "c1", "name": "  Física  ", "parent_key": None},
            {"key": "c2", "name": "CicloA", "parent_key": "c3"},
            {"key": "c3", "name": "CicloB", "parent_key": "c2"},
            {"key": "c4", "name": "CicloB", "parent_key": "c1"},
        ]
        entries["data/bundle.json"] = json.dumps(bundle).encode("utf-8")

    _rewrite_zip(pkg, cyclic_pkg, make_cycle)

    rep = import_package(cyclic_pkg, dst_db)
    assert rep.collections_reused == 1
    assert rep.collections_created == 3
    with sqlite3.connect(dst_db) as conn:
        cols = conn.execute("SELECT id, name, parent_id FROM collections ORDER BY id").fetchall()
        assert any(cid == existing_col for cid, _, _ in cols)
        ciclob_rows = [r for r in cols if r[1] == "CicloB"]
        assert len(ciclob_rows) == 2
        assert {r[2] for r in ciclob_rows} == {None, existing_col}


def test_empty_library_and_missing_files_export(tmp_path: Path) -> None:
    empty_db = tmp_path / "empty.db"
    _create_store_db(empty_db).close()
    empty_pkg = tmp_path / "empty.arfexpkg"
    exp = export_package(empty_db, empty_pkg, PackageExportOptions(package_type="library"))
    assert exp.books_count == 0
    imp = import_package(empty_pkg, tmp_path / "empty_dst.db")
    assert imp.books_added == 0

    miss_db = tmp_path / "miss.db"
    conn = _create_store_db(miss_db)
    _seed_book(conn, str(tmp_path / "no_existe.pdf"), title="Fantasma", author="Anon", year="2020")
    conn.close()
    miss_pkg = tmp_path / "miss.arfexpkg"
    exp_m = export_package(miss_db, miss_pkg, PackageExportOptions(package_type="library", include_files=True))
    assert exp_m.missing_files == ["no_existe.pdf"]
    imp_m = import_package(miss_pkg, tmp_path / "miss_dst.db")
    assert imp_m.books_added == 1
    assert imp_m.books_needing_local_file == 1


def test_privacy_and_non_destructive_merge(tmp_path: Path) -> None:
    src_db, _, _, _ = _make_two_book_pkg(tmp_path, include_files=False)

    clean_pkg = tmp_path / "clean.arfexpkg"
    export_package(src_db, clean_pkg, PackageExportOptions(package_type="library"))
    with zipfile.ZipFile(clean_pkg, "r") as zf:
        clean_bundle = json.loads(zf.read("data/bundle.json").decode("utf-8"))
    alpha_clean = next(b for b in clean_bundle["books"] if b["title"] == "Alpha")
    for hidden in ("original_path", "progress", "fontsize", "last_opened", "added", "task_desc", "task_done", "due_date"):
        assert hidden not in alpha_clean

    full_personal_pkg = tmp_path / "personal.arfexpkg"
    export_package(
        src_db,
        full_personal_pkg,
        PackageExportOptions(
            package_type="library",
            include_personal_state=True,
            include_tasks=True,
        ),
    )

    dst_db = tmp_path / "dst.db"
    conn = _create_store_db(dst_db)
    _seed_book(
        conn, "/local/alpha_local.pdf", title="Mi Alpha Local", author="",
        year="2025", identifier="10.1000/alpha", tags="Teoria, local",
        progress=0.88, task_desc="Tarea local", task_done=0,
    )
    conn.close()

    import_package(
        full_personal_pkg,
        dst_db,
        PackageImportOptions(import_personal_state=True, import_tasks=True),
    )
    with sqlite3.connect(dst_db) as conn:
        row = conn.execute(
            "SELECT title, author, tags, progress, task_desc, task_done FROM books WHERE path=?",
            ("/local/alpha_local.pdf",),
        ).fetchone()
    title, author, tags, progress, task_desc, task_done = row
    assert title == "Mi Alpha Local"
    assert author == "Ana Ruiz"
    assert tags == "Teoria, local, macro"
    assert progress == pytest.approx(0.88)
    assert task_desc == "Tarea local"
    assert task_done == 0


def test_unicode_bibtex_escaping_and_csv_injection(tmp_path: Path) -> None:
    src_db = tmp_path / "uni.db"
    conn = _create_store_db(src_db)
    weird_title = "=SUM(A1) {C++} \\ Café 📚"
    _seed_book(conn, "/x/doc.pdf", title=weird_title, author="+Mal", year="2026")
    conn.close()

    pkg = tmp_path / "uni.arfexpkg"
    export_package(src_db, pkg, PackageExportOptions(package_type="library"))
    with zipfile.ZipFile(pkg, "r") as zf:
        bib = zf.read("data/references.bib").decode("utf-8")
        csv_txt = zf.read("data/library.csv").decode("utf-8")
    assert r"title     = {=SUM(A1) {C++} \ Café 📚}" in bib
    assert "author    = {+Mal}" in bib
    assert "'=SUM(A1)" in csv_txt
    assert "'+Mal" in csv_txt

    dst_db = tmp_path / "uni_dst.db"
    import_package(pkg, dst_db)
    with sqlite3.connect(dst_db) as conn:
        got = conn.execute("SELECT title FROM books").fetchone()[0]
    assert got == weird_title


def test_backup_created_and_wal_visibility(tmp_path: Path) -> None:
    _, pkg, _, _ = _make_two_book_pkg(tmp_path, include_files=False)
    dst_db = tmp_path / "wal.db"
    conn = _create_store_db(dst_db)
    _seed_book(conn, "/pre/uno.pdf", title="Uno previo")

    no_bk = tmp_path / "no_bk"
    rep_no_bk = import_package(pkg, dst_db, PackageImportOptions(create_backup=False, backup_dir=no_bk))
    assert rep_no_bk.backup_path is None
    assert not no_bk.exists()

    conn.close()
    dst_db2 = tmp_path / "wal2.db"
    conn2 = _create_store_db(dst_db2)
    _seed_book(conn2, "/pre/uno.pdf", title="Uno previo")
    bk_dir = tmp_path / "backups"
    rep = import_package(pkg, dst_db2, PackageImportOptions(create_backup=True, backup_dir=bk_dir))
    assert rep.backup_path is not None and rep.backup_path.is_file()

    with sqlite3.connect(rep.backup_path) as bk_conn:
        assert bk_conn.execute("SELECT count(*) FROM books").fetchone()[0] == 1
    assert conn2.execute("SELECT count(*) FROM books").fetchone()[0] == 3
    conn2.close()


def test_import_dialog_escapes_html_metadata(tmp_path: Path) -> None:
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from ui.package_dialogs import ImportPackageDialog

    src_db = tmp_path / "html.db"
    _create_store_db(src_db).close()
    pkg = tmp_path / "html.arfexpkg"
    export_package(
        src_db,
        pkg,
        PackageExportOptions(
            package_type="library",
            title="C++ <script>alert(1)</script>",
            author="<b>Mal</b>",
            description="<a href='https://evil.example'>link</a>",
        ),
    )

    _app = QApplication.instance() or QApplication([])
    dlg = ImportPackageDialog(src_db, package_path=pkg)
    meta_html = dlg.lbl_meta.text()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in meta_html
    assert "&lt;b&gt;Mal&lt;/b&gt;" in meta_html
    assert "&lt;a href=" in meta_html
    assert dlg.lbl_warnings.textFormat() == Qt.TextFormat.PlainText
    dlg.close()
