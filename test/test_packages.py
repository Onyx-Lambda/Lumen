import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from packages import (
    PACKAGE_FORMAT,
    PACKAGE_SCHEMA_VERSION,
    PackageError,
    PackageExportOptions,
    PackageImportOptions,
    compute_ref_id,
    export_package,
    import_package,
    inspect_package,
    is_virtual_path,
    virtual_path_for_ref,
)


def _create_sample_db(db_path: Path, pdf_a: Path, pdf_b: Path, pdf_c: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE books(
            path TEXT PRIMARY KEY, title TEXT, author TEXT,
            progress REAL DEFAULT 0, fontsize REAL DEFAULT 12,
            last_opened REAL DEFAULT 0, added REAL,
            subject TEXT DEFAULT '', semester TEXT DEFAULT '',
            tags TEXT DEFAULT '', task_desc TEXT DEFAULT '',
            task_done INTEGER DEFAULT 0, due_date REAL DEFAULT 0,
            custom_cover TEXT DEFAULT '', identifier TEXT DEFAULT '',
            indexed_at REAL DEFAULT 0, bibkey TEXT DEFAULT '',
            year TEXT DEFAULT '', venue TEXT DEFAULT '',
            content_hash TEXT DEFAULT ''
        );
        CREATE TABLE bookmarks(
            id INTEGER PRIMARY KEY, path TEXT, frac REAL, label TEXT, created REAL
        );
        CREATE TABLE annotations(
            id INTEGER PRIMARY KEY, path TEXT, kind TEXT, color TEXT,
            text TEXT, note TEXT, frac REAL, fontsize REAL, rects TEXT, created REAL
        );
        CREATE TABLE collections(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER
        );
        CREATE TABLE book_collections(
            path TEXT NOT NULL, collection_id INTEGER NOT NULL,
            PRIMARY KEY(path, collection_id)
        );
    """)
    conn.executemany(
        "INSERT INTO collections(id, name, parent_id) VALUES(?,?,?)",
        [
            (1, "Universidad", None),
            (2, "Semana 3", 1),
            (3, "Lecturas extra", 2),
            (4, "Personal", None),
        ],
    )
    conn.executemany(
        """INSERT INTO books(
            path, title, author, progress, fontsize, last_opened, added,
            tags, task_desc, task_done, identifier, bibkey, year, venue, content_hash
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        [
            (str(pdf_a), "Keynes General Theory", "John M. Keynes", 0.72, 14, 1700000000, 1699990000,
             "macro, clasicos", "Leer cap. 12", 1, "ISBN: 978-0-230-00476-4", "keynes1936", "1936", "Macmillan", ""),
            (str(pdf_b), "IS-LM Revisited", "John Hicks", 0.25, 11, 1700000500, 1699990100,
             "macro", "Resumir modelo", 0, "10.2307/1907242", "hicks1937", "1937", "Econometrica", ""),
            (str(pdf_c), "Novela Personal", "Autor X", 0.90, 13, 1700001000, 1699990200,
             "ocio", "", 0, "", "", "2020", "", ""),
            ("arfex-ref://doi:10.1000/xyz", "Ref Virtual", "Autor V", 0, 12, 0, 1699990300,
             "macro", "", 0, "doi:10.1000/xyz", "autorv2025", "2025", "Journal", ""),
        ],
    )
    conn.executemany(
        "INSERT INTO book_collections(path, collection_id) VALUES(?,?)",
        [
            (str(pdf_a), 2),
            (str(pdf_b), 3),
            (str(pdf_b), 4),
            ("arfex-ref://doi:10.1000/xyz", 2),
            (str(pdf_c), 4),
        ],
    )
    conn.execute(
        "INSERT INTO bookmarks(path, frac, label, created) VALUES(?,?,?,?)",
        (str(pdf_a), 0.33, "Definición clave", 1700000100),
    )
    conn.execute(
        "INSERT INTO annotations(path, kind, color, text, note, frac, fontsize, rects, created) VALUES(?,?,?,?,?,?,?,?,?)",
        (str(pdf_b), "highlight", "yellow", "Equilibrio simultáneo", "Comparar con Blanchard", 0.45, 11, json.dumps({"2": [[10, 20, 30, 40]]}), 1700000200),
    )
    conn.commit()
    conn.close()


class TestPackagesPhase1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pdf_a = self.root / "keynes.pdf"
        self.pdf_b = self.root / "hicks.pdf"
        self.pdf_c = self.root / "novela.pdf"
        self.pdf_a.write_bytes(b"%PDF-1.4 keynes content")
        self.pdf_b.write_bytes(b"%PDF-1.4 hicks content")
        self.pdf_c.write_bytes(b"%PDF-1.4 novela content")
        self.db_path = self.root / "library.db"
        _create_sample_db(self.db_path, self.pdf_a, self.pdf_b, self.pdf_c)

    def tearDown(self):
        self.tmp.cleanup()

    def test_collection_metadata_only_strips_private_data_and_parent(self):
        out = self.root / "semana3"
        report = export_package(
            self.db_path, out,
            PackageExportOptions(package_type="collection", collection_id=2),
        )
        self.assertEqual(report.output_path.suffix, ".arfexpkg")
        self.assertEqual(report.mode, "metadata-only")
        self.assertEqual(report.books_count, 3)
        self.assertEqual(report.collections_count, 2)
        self.assertEqual(report.bookmarks_count, 1)
        self.assertEqual(report.annotations_count, 1)
        self.assertEqual(report.files_included, 0)

        with zipfile.ZipFile(report.output_path) as zf:
            names = set(zf.namelist())
            self.assertTrue({"manifest.json", "data/bundle.json", "data/references.bib", "data/library.csv"} <= names)
            self.assertFalse(any(n.startswith("files/") for n in names))

            manifest = json.loads(zf.read("manifest.json"))
            self.assertEqual(manifest["format"], PACKAGE_FORMAT)
            self.assertEqual(manifest["format_version"], PACKAGE_SCHEMA_VERSION)
            self.assertEqual(manifest["title"], "Semana 3")
            self.assertFalse(manifest["privacy"]["include_personal_state"])
            self.assertFalse(manifest["privacy"]["include_local_paths"])

            bundle = json.loads(zf.read("data/bundle.json"))
            self.assertEqual([c["path"] for c in bundle["collections"]], ["Semana 3", "Semana 3 / Lecturas extra"])
            self.assertIsNone(bundle["collections"][0]["parent_key"])
            self.assertEqual(bundle["collections"][1]["parent_key"], "c1")

            bundle_txt = zf.read("data/bundle.json").decode("utf-8")
            self.assertNotIn(str(self.root), bundle_txt)
            self.assertNotIn("Leer cap. 12", bundle_txt)
            vbook = next(b for b in bundle["books"] if b["title"] == "Ref Virtual")
            self.assertEqual(vbook["ref_id"], "doi:10.1000/xyz")
            self.assertEqual(vbook["original_filename"], "")

            for txt_name in ("data/library.csv",) + tuple(n for n in names if n.startswith("notes/")):
                txt = zf.read(txt_name).decode("utf-8")
                self.assertNotIn(str(self.root), txt)
                self.assertNotIn("Leer cap. 12", txt)

    def test_collection_with_files_skips_virtual_from_missing(self):
        out = self.root / "semana3_full.arfexpkg"
        report = export_package(
            self.db_path, out,
            PackageExportOptions(
                package_type="collection", collection_id=2,
                include_files=True, include_personal_state=True,
            ),
        )
        self.assertEqual(report.mode, "with-files")
        self.assertEqual(report.files_included, 2)
        self.assertEqual(report.missing_files, [])

    def test_bibliography_forces_clean_metadata_only(self):
        out = self.root / "bib_curso.arfexpkg"
        report = export_package(
            self.db_path, out,
            PackageExportOptions(
                package_type="bibliography",
                book_paths=(str(self.pdf_a), str(self.pdf_b)),
                include_files=True, include_annotations=True,
                include_bookmarks=True, include_personal_state=True,
                include_local_paths=True, include_collections=False,
                title="Bibliografía del curso",
            ),
        )
        self.assertEqual(report.mode, "metadata-only")
        self.assertEqual(report.files_included, 0)
        self.assertEqual(report.collections_count, 0)
        self.assertEqual(report.bookmarks_count, 0)
        self.assertEqual(report.annotations_count, 0)
        with zipfile.ZipFile(report.output_path) as zf:
            bib_txt = zf.read("data/references.bib").decode("utf-8")
            self.assertIn("@misc{keynes1936,", bib_txt)
            self.assertIn("@article{hicks1937,", bib_txt)

    def test_virtual_ref_and_fallback_ids(self):
        self.assertEqual(compute_ref_id({"title": "X"}, doi="https://doi.org/10.2307/1907242."), "doi:10.2307/1907242")
        self.assertEqual(compute_ref_id({"title": "Y"}, isbn="ISBN: 978-0-230-00476-4"), "isbn:9780230004764")
        self.assertTrue(compute_ref_id({"title": "Apuntes", "author": "Ana", "year": "2026"}).startswith("fp:"))
        vp = virtual_path_for_ref("doi:10.2307/1907242")
        self.assertTrue(is_virtual_path(vp))
        self.assertFalse(is_virtual_path(str(self.pdf_a)))


class TestPackagesPhase2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pdf_a = self.root / "keynes.pdf"
        self.pdf_b = self.root / "hicks.pdf"
        self.pdf_c = self.root / "novela.pdf"
        self.pdf_a.write_bytes(b"%PDF-1.4 keynes content")
        self.pdf_b.write_bytes(b"%PDF-1.4 hicks content")
        self.pdf_c.write_bytes(b"%PDF-1.4 novela content")
        self.src_db = self.root / "source.db"
        _create_sample_db(self.src_db, self.pdf_a, self.pdf_b, self.pdf_c)
        self.dst_db = self.root / "friend.db"
        self.files_dir = self.root / "friend_files"

    def tearDown(self):
        self.tmp.cleanup()

    def test_inspect_and_import_metadata_into_empty_db_is_idempotent(self):
        pkg = export_package(
            self.src_db, self.root / "semana3_meta.arfexpkg",
            PackageExportOptions(package_type="collection", collection_id=2),
        ).output_path

        preview = inspect_package(pkg, self.dst_db)
        self.assertEqual(preview.new_books_count, 3)
        self.assertEqual(preview.matched_books_count, 0)
        self.assertEqual(preview.needs_local_file_count, 3)
        self.assertEqual(preview.new_bookmarks_count, 1)
        self.assertEqual(preview.new_annotations_count, 1)
        self.assertFalse(self.dst_db.exists())

        rep1 = import_package(pkg, self.dst_db, PackageImportOptions(files_dir=self.files_dir))
        self.assertIsNone(rep1.backup_path)
        self.assertEqual(rep1.books_added, 3)
        self.assertEqual(rep1.books_needing_local_file, 3)
        self.assertEqual(rep1.collections_created, 2)
        self.assertEqual(rep1.collection_links_added, 3)
        self.assertEqual(rep1.bookmarks_added, 1)
        self.assertEqual(rep1.annotations_added, 1)
        self.assertTrue(all(is_virtual_path(p) for p in rep1.virtual_paths))

        preview2 = inspect_package(pkg, self.dst_db)
        self.assertEqual(preview2.new_books_count, 0)
        self.assertEqual(preview2.matched_books_count, 3)
        self.assertEqual(preview2.duplicate_bookmarks_count, 1)
        self.assertEqual(preview2.duplicate_annotations_count, 1)

        rep2 = import_package(pkg, self.dst_db, PackageImportOptions(files_dir=self.files_dir))
        self.assertIsNotNone(rep2.backup_path)
        self.assertTrue(rep2.backup_path.is_file())
        self.assertEqual(rep2.books_added, 0)
        self.assertEqual(rep2.books_matched, 3)
        self.assertEqual(rep2.collections_created, 0)
        self.assertEqual(rep2.collections_reused, 2)
        self.assertEqual(rep2.collection_links_added, 0)
        self.assertEqual(rep2.bookmarks_added, 0)
        self.assertEqual(rep2.bookmarks_skipped, 1)
        self.assertEqual(rep2.annotations_added, 0)
        self.assertEqual(rep2.annotations_skipped, 1)

    def test_merge_preserves_local_progress_notes_and_upgrades_virtual(self):
        conn = sqlite3.connect(self.dst_db)
        conn.executescript("""
            CREATE TABLE books(
                path TEXT PRIMARY KEY, title TEXT, author TEXT,
                progress REAL DEFAULT 0, fontsize REAL DEFAULT 12,
                last_opened REAL DEFAULT 0, added REAL,
                subject TEXT DEFAULT '', semester TEXT DEFAULT '',
                tags TEXT DEFAULT '', task_desc TEXT DEFAULT '',
                task_done INTEGER DEFAULT 0, due_date REAL DEFAULT 0,
                custom_cover TEXT DEFAULT '', identifier TEXT DEFAULT '',
                indexed_at REAL DEFAULT 0, bibkey TEXT DEFAULT '',
                year TEXT DEFAULT '', venue TEXT DEFAULT '',
                content_hash TEXT DEFAULT ''
            );
            CREATE TABLE bookmarks(id INTEGER PRIMARY KEY, path TEXT, frac REAL, label TEXT, created REAL);
            CREATE TABLE annotations(id INTEGER PRIMARY KEY, path TEXT, kind TEXT, color TEXT, text TEXT, note TEXT, frac REAL, fontsize REAL, rects TEXT, created REAL);
            CREATE TABLE collections(id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER);
            CREATE TABLE book_collections(path TEXT NOT NULL, collection_id INTEGER NOT NULL, PRIMARY KEY(path, collection_id));
        """)
        friend_hicks = self.root / "mi_hicks_local.pdf"
        friend_hicks.write_bytes(b"otra copia local de hicks")
        conn.execute(
            "INSERT INTO books(path, title, author, progress, fontsize, tags, task_desc, identifier) VALUES(?,?,?,?,?,?,?,?)",
            (str(friend_hicks), "IS-LM Local", "John Hicks", 0.88, 16, "Macro, Examen", "Mi tarea", "https://doi.org/10.2307/1907242"),
        )
        conn.execute(
            "INSERT INTO annotations(path, kind, color, text, note, frac, fontsize, rects, created) VALUES(?,?,?,?,?,?,?,?,?)",
            (str(friend_hicks), "highlight", "green", "Mi cita", "Nota propia", 0.12, 16, "{}", 1700009000),
        )
        conn.commit()
        conn.close()

        pkg_meta = export_package(
            self.src_db, self.root / "semana3_v1.arfexpkg",
            PackageExportOptions(package_type="collection", collection_id=2),
        ).output_path
        import_package(pkg_meta, self.dst_db, PackageImportOptions(files_dir=self.files_dir))

        conn = sqlite3.connect(self.dst_db)
        conn.row_factory = sqlite3.Row
        hrow = conn.execute("SELECT * FROM books WHERE path=?", (str(friend_hicks),)).fetchone()
        self.assertEqual(hrow["title"], "IS-LM Local")
        self.assertAlmostEqual(hrow["progress"], 0.88)
        self.assertEqual(hrow["fontsize"], 16)
        self.assertEqual(hrow["task_desc"], "Mi tarea")
        self.assertEqual(hrow["venue"], "Econometrica")
        self.assertEqual(hrow["tags"], "Macro, Examen")
        anns = conn.execute("SELECT note FROM annotations WHERE path=? ORDER BY frac", (str(friend_hicks),)).fetchall()
        self.assertEqual([a["note"] for a in anns], ["Nota propia", "Comparar con Blanchard"])
        conn.close()

        pkg_full = export_package(
            self.src_db, self.root / "semana3_v2.arfexpkg",
            PackageExportOptions(package_type="collection", collection_id=2, include_files=True),
        ).output_path
        prev = inspect_package(pkg_full, self.dst_db)
        self.assertEqual(prev.upgrade_virtual_count, 1)

        rep = import_package(pkg_full, self.dst_db, PackageImportOptions(files_dir=self.files_dir))
        self.assertEqual(rep.books_upgraded_from_virtual, 1)
        self.assertEqual(rep.files_extracted, 1)

        conn = sqlite3.connect(self.dst_db)
        conn.row_factory = sqlite3.Row
        krow = conn.execute("SELECT * FROM books WHERE title='Keynes General Theory'").fetchone()
        self.assertFalse(is_virtual_path(krow["path"]))
        self.assertTrue(Path(krow["path"]).is_file())
        bms = conn.execute("SELECT label FROM bookmarks WHERE path=?", (krow["path"],)).fetchall()
        self.assertEqual([b["label"] for b in bms], ["Definición clave"])
        conn.close()

    def test_rejects_zip_slip_and_bad_sha256(self):
        slip_pkg = self.root / "slip.arfexpkg"
        with zipfile.ZipFile(slip_pkg, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "format": PACKAGE_FORMAT, "format_version": PACKAGE_SCHEMA_VERSION,
                "package_type": "selection", "package_id": "x", "title": "bad",
            }))
            zf.writestr("data/bundle.json", json.dumps({
                "collections": [],
                "books": [{"ref_id": "fp:1", "title": "Evil", "archive_file": "files/../../evil.pdf"}],
                "bookmarks": [], "annotations": [],
            }))
            zf.writestr("files/../../evil.pdf", b"bad")

        with self.assertRaises(PackageError):
            import_package(slip_pkg, self.dst_db, PackageImportOptions(files_dir=self.files_dir))

        tampered_pkg = self.root / "tampered.arfexpkg"
        with zipfile.ZipFile(tampered_pkg, "w") as zf:
            zf.writestr("manifest.json", json.dumps({
                "format": PACKAGE_FORMAT, "format_version": PACKAGE_SCHEMA_VERSION,
                "package_type": "selection", "package_id": "y", "title": "badhash",
            }))
            zf.writestr("data/bundle.json", json.dumps({
                "collections": [],
                "books": [{
                    "ref_id": "sha256:0000", "title": "Corrupt",
                    "content_hash": "0" * 64, "archive_file": "files/doc.pdf",
                }],
                "bookmarks": [], "annotations": [],
            }))
            zf.writestr("files/doc.pdf", b"tampered bytes")

        with self.assertRaises(PackageError):
            import_package(tampered_pkg, self.dst_db, PackageImportOptions(files_dir=self.files_dir))
        self.assertFalse((self.files_dir / "doc.pdf").exists())
        conn = sqlite3.connect(self.dst_db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM books").fetchone()[0], 0)
        conn.close()
