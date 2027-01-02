"""Pruebas unitarias puras de library_exporter y export_library_bg (sin PySide6 ni PyMuPDF)."""
from __future__ import annotations

import ast
import contextlib
import csv
import hashlib
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

import library_exporter as le


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_workers_export_symbols():
    """Extrae _ExportCancelled y export_library_bg de workers.py sin importar Qt/PyMuPDF."""
    workers_path = Path(__file__).resolve().parent.parent / "src" / "workers.py"
    source = workers_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(workers_path))
    wanted_names = {"_ExportCancelled", "export_library_bg"}
    selected = [
        node for node in tree.body
        if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in wanted_names
    ]
    missing = wanted_names - {n.name for n in selected}
    if missing:
        raise AssertionError(f"Faltan símbolos en workers.py: {sorted(missing)}")

    mod = ast.Module(body=selected, type_ignores=[])
    ns = {
        "Path": Path,
        "ExportOptions": le.ExportOptions,
        "ExportReport": le.ExportReport,
        "export_library": le.export_library,
    }
    exec(compile(mod, str(workers_path), "exec"), ns)
    return ns["_ExportCancelled"], ns["export_library_bg"]


def _create_full_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE books(
            path TEXT PRIMARY KEY,
            title TEXT,
            author TEXT,
            progress REAL DEFAULT 0,
            fontsize REAL DEFAULT 12,
            last_opened REAL DEFAULT 0,
            added REAL,
            subject TEXT DEFAULT '',
            semester TEXT DEFAULT '',
            tags TEXT DEFAULT '',
            task_desc TEXT DEFAULT '',
            task_done INTEGER DEFAULT 0,
            due_date REAL DEFAULT 0,
            custom_cover TEXT DEFAULT '',
            identifier TEXT DEFAULT '',
            indexed_at REAL DEFAULT 0,
            bibkey TEXT DEFAULT '',
            year TEXT DEFAULT '',
            venue TEXT DEFAULT '',
            content_hash TEXT DEFAULT ''
        );
        CREATE TABLE bookmarks(
            id INTEGER PRIMARY KEY,
            path TEXT,
            frac REAL,
            label TEXT,
            created REAL
        );
        CREATE TABLE annotations(
            id INTEGER PRIMARY KEY,
            path TEXT,
            kind TEXT,
            color TEXT,
            text TEXT,
            note TEXT,
            frac REAL,
            fontsize REAL,
            rects TEXT,
            created REAL
        );
        CREATE TABLE collections(
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            parent_id INTEGER
        );
        CREATE TABLE book_collections(
            path TEXT NOT NULL,
            collection_id INTEGER NOT NULL,
            PRIMARY KEY(path, collection_id)
        );
        """
    )
    conn.commit()


def _seed_sample_library(tmp: Path) -> tuple[Path, dict[str, Path]]:
    docs = tmp / "docs"
    docs.mkdir()
    covers = tmp / "covers"
    covers.mkdir()

    shared_bytes = b"%PDF-1.4 contenido compartido para dedupe\n"
    shared_hash = _sha256_bytes(shared_bytes)
    pdf_a = docs / "micro_teoria.pdf"
    pdf_a.write_bytes(shared_bytes)
    pdf_a_dup = docs / "micro_copia.pdf"
    pdf_a_dup.write_bytes(shared_bytes)

    pdf_mismatch = docs / "macro_corrupto.pdf"
    pdf_mismatch.write_bytes(b"%PDF-1.4 bytes modificados\n")

    cover_bytes = b"\x89PNG\r\n\x1a\nportada_unica"
    cover_a = covers / "portada1.png"
    cover_a.write_bytes(cover_bytes)
    cover_a_dup = covers / "portada1_dup.png"
    cover_a_dup.write_bytes(cover_bytes)

    missing_pdf = docs / "no_existe.pdf"
    missing_cover = covers / "portada_faltante.png"

    db_path = tmp / "library.db"
    with contextlib.closing(sqlite3.connect(db_path)) as conn:
        _create_full_schema(conn)
        conn.executemany(
            """
            INSERT INTO books(
                path, title, author, progress, last_opened, added,
                subject, semester, tags, task_desc, task_done, due_date,
                custom_cover, identifier, bibkey, year, venue, content_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(pdf_a),
                    "=Microeconomía {Avanzada}",
                    "Mas-Colell, Andreu",
                    0.5,
                    1735000000.0,
                    1734000000.0,
                    "Microeconomía",
                    "2026-2",
                    '["equilibrio", "utilidad"]',
                    "Resolver ejercicios cap. 3",
                    1,
                    1735500000.0,
                    str(cover_a),
                    "978-0-19-507340-9",
                    "mascolell1995",
                    "1995",
                    "Oxford University Press",
                    shared_hash,
                ),
                (
                    str(pdf_a_dup),
                    "Microeconomía {Copia}",
                    "Mas-Colell, Andreu",
                    0.25,
                    0.0,
                    1734100000.0,
                    "Microeconomía",
                    "2026-2",
                    "duplicado; repaso",
                    "",
                    0,
                    0.0,
                    str(cover_a_dup),
                    "doi:10.1234/micro.2026",
                    "mascolell1995",  # misma clave -> debe sufijarse _2
                    "2026",
                    "Journal of Econ",
                    shared_hash,
                ),
                (
                    str(pdf_mismatch),
                    "@Macroeconomía Dinámica",
                    "Romer, David",
                    0.1,
                    0.0,
                    1734200000.0,
                    "Macro",
                    "2026-2",
                    "crecimiento, modelos",
                    "Leer cap. 2",
                    0,
                    0.0,
                    str(missing_cover),
                    "https://doi.org/10.5678/macro.2025",
                    "",
                    "2025",
                    "AER",
                    "0" * 64,  # hash intencionalmente inválido
                ),
                (
                    str(missing_pdf),
                    "Apunte Faltante",
                    "",
                    0.0,
                    0.0,
                    1734300000.0,
                    "",
                    "",
                    "",
                    "",
                    0,
                    0.0,
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                ),
            ],
        )
        conn.executemany(
            "INSERT INTO bookmarks(id, path, frac, label, created) VALUES (?, ?, ?, ?, ?)",
            [
                (1, str(pdf_a), 0.25, "Teorema del bienestar", 1734500000.0),
                (2, str(pdf_a), 0.75, "Caja de Edgeworth", 0.0),
            ],
        )
        conn.executemany(
            """
            INSERT INTO annotations(
                id, path, kind, color, text, note, frac, fontsize, rects, created
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    str(pdf_a),
                    "highlight",
                    "yellow",
                    "Toda asignación de equilibrio walrasiano es óptima en Pareto.",
                    "Revisar supuestos de monotonicidad local.",
                    0.5,
                    12.0,
                    json.dumps({"10": [[0, 0, 1, 1]], "2": [[0, 0, 1, 1]]}),
                    1734600000.0,
                ),
                (
                    2,
                    str(pdf_a),
                    "underline",
                    "blue",
                    "Preferencias convexas",
                    "",
                    0.6,
                    12.0,
                    "no-es-json",
                    1734700000.0,
                ),
            ],
        )
        conn.executemany(
            "INSERT INTO collections(id, name, parent_id) VALUES (?, ?, ?)",
            [
                (1, "Economía", None),
                (2, "Micro", 1),
                (3, "Ciclo A", 4),
                (4, "Ciclo B", 3),
            ],
        )
        conn.executemany(
            "INSERT INTO book_collections(path, collection_id) VALUES (?, ?)",
            [
                (str(pdf_a), 2),
                (str(pdf_mismatch), 1),
            ],
        )
        conn.commit()

    return db_path, {
        "pdf_a": pdf_a,
        "pdf_a_dup": pdf_a_dup,
        "pdf_mismatch": pdf_mismatch,
        "missing_pdf": missing_pdf,
        "cover_a": cover_a,
        "missing_cover": missing_cover,
    }


class LibraryExporterHelperTests(unittest.TestCase):
    def test_split_tags_formats(self) -> None:
        self.assertEqual(le._split_tags(None), [])
        self.assertEqual(le._split_tags([" a ", "", "b"]), ["a", "b"])
        self.assertEqual(le._split_tags('["uno", " dos "]'), ["uno", "dos"])
        self.assertEqual(le._split_tags("a, b; c , "), ["a", "b", "c"])
        self.assertEqual(le._split_tags("[no-json, x"), ["[no-json", "x"])

    def test_parse_identifier_and_csv_safe(self) -> None:
        self.assertEqual(le._parse_identifier("doi:10.1234/abc"), ("10.1234/abc", None))
        self.assertEqual(
            le._parse_identifier("https://dx.doi.org/10.5678/xyz"),
            ("10.5678/xyz", None),
        )
        self.assertEqual(le._parse_identifier("978-0-19-507340-9"), (None, "978-0-19-507340-9"))
        self.assertEqual(le._parse_identifier(""), (None, None))

        for dangerous in ("=1+1", "+cmd", "-2", "@SUM(A1)", "\ttab", "\rcr"):
            self.assertEqual(le._csv_safe(dangerous), "'" + dangerous)
        self.assertEqual(le._csv_safe("Texto normal"), "Texto normal")
        self.assertEqual(le._csv_safe(42), 42)

    def test_collection_paths_handle_hierarchy_and_cycles(self) -> None:
        paths = le._build_collection_paths([
            {"id": 1, "name": "Economía", "parent_id": None},
            {"id": 2, "name": "Micro", "parent_id": 1},
            {"id": 3, "name": "Ciclo A", "parent_id": 4},
            {"id": 4, "name": "Ciclo B", "parent_id": 3},
        ])
        self.assertEqual(paths[1], "Economía")
        self.assertEqual(paths[2], "Economía / Micro")
        self.assertIn("Ciclo A", paths[3])
        self.assertIn("Ciclo B", paths[4])

    def test_render_bibtex_deduplicates_keys_and_escapes(self) -> None:
        bib = le.render_bibtex([
            {
                "title": "Micro {Uno}",
                "author": "Mas-Colell, Andreu",
                "year": "1995",
                "venue": "OUP",
                "identifier": "978-0-19-507340-9",
                "bibkey": "clave1",
            },
            {
                "title": "Paper \\ Dos",
                "author": "Romer, David",
                "year": "2025",
                "venue": "AER",
                "identifier": "https://doi.org/10.5678/abc",
                "bibkey": "clave1",
            },
            {
                "title": "Sin clave",
                "author": "",
                "year": "",
                "identifier": "",
                "bibkey": "",
            },
        ])
        self.assertIn("@book{clave1,", bib)
        self.assertIn("@article{clave1_2,", bib)
        self.assertIn("isbn      = {9780195073409}", bib)
        self.assertIn("doi       = {10.5678/abc}", bib)
        self.assertIn("journal   = {AER}", bib)
        self.assertIn("publisher = {OUP}", bib)
        self.assertIn("title     = {Micro {Uno}}", bib)
        self.assertIn(r"title     = {Paper \ Dos}", bib)
        self.assertIn("@misc{anonndclave,", bib)


class LibraryExporterIntegrationTests(unittest.TestCase):
    def test_missing_database_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                le.export_library(Path(tmp) / "missing.db", Path(tmp) / "out")

    def test_lightweight_bundle_exports_all_formats_and_sanitizes_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, _ = _seed_sample_library(tmp)
            out_dir = tmp / "export_light"

            report = le.export_library(db_path, out_dir)
            self.assertEqual(report.mode, "lightweight-dir")
            self.assertEqual(report.output_path, out_dir)
            self.assertEqual(report.books_count, 4)
            self.assertEqual(report.bookmarks_count, 2)
            self.assertEqual(report.annotations_count, 2)
            self.assertEqual(report.collections_count, 4)

            manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["app"], le.APP_NAME)
            self.assertEqual(manifest["schema_version"], le.SCHEMA_VERSION)
            self.assertEqual(manifest["mode"], "lightweight-dir")
            self.assertEqual(manifest["counts"]["books"], 4)
            self.assertEqual(set(manifest["formats"]), {"json", "csv", "markdown", "bibtex"})

            snapshot = json.loads((out_dir / "library.json").read_text(encoding="utf-8"))
            self.assertEqual(len(snapshot["books"]), 4)
            by_title = {b["title"]: b for b in snapshot["books"]}
            self.assertEqual(
                by_title["=Microeconomía {Avanzada}"]["collections"],
                ["Economía / Micro"],
            )
            self.assertEqual(
                by_title["=Microeconomía {Avanzada}"]["tags"],
                ["equilibrio", "utilidad"],
            )

            with (out_dir / "library.csv").open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 4)
            if "title" in rows[0]:
                titles = {r["title"] for r in rows}
                self.assertIn("'=Microeconomía {Avanzada}", titles)
                self.assertIn("'@Macroeconomía Dinámica", titles)
            if "task_done" in rows[0]:
                done_vals = {r["task_done"] for r in rows}
                self.assertEqual(done_vals, {"0", "1"})

            bib = (out_dir / "references.bib").read_text(encoding="utf-8")
            self.assertIn("@book{mascolell1995,", bib)
            self.assertIn("@article{mascolell1995_2,", bib)
            self.assertIn("@article{romer2025macroeconomia,", bib)

            md_files = sorted((out_dir / "notes").glob("*.md"))
            self.assertEqual(len(md_files), 4)
            combined_md = "\n".join(p.read_text(encoding="utf-8") for p in md_files)
            self.assertIn("50.0 %", combined_md)
            self.assertIn("- [x] Resolver ejercicios cap. 3", combined_md)
            self.assertIn("p. 2, 10", combined_md)
            self.assertIn("Teorema del bienestar", combined_md)

    def test_subset_formats_only_writes_requested_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, _ = _seed_sample_library(tmp)
            out_dir = tmp / "only_json"

            opts = le.ExportOptions(include_files=False, formats=("json",))
            le.export_library(db_path, out_dir, options=opts)
            self.assertTrue((out_dir / "library.json").exists())
            self.assertTrue((out_dir / "manifest.json").exists())
            self.assertFalse((out_dir / "library.csv").exists())
            self.assertFalse((out_dir / "references.bib").exists())
            self.assertFalse((out_dir / "notes").exists())

    def test_full_zip_deduplicates_files_and_covers_and_detects_issues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, paths = _seed_sample_library(tmp)
            progress_events: list[tuple[int, int, str]] = []

            opts = le.ExportOptions(
                include_files=True,
                include_covers=True,
                include_sqlite_copy=True,
                verify_sha256=True,
            )
            # Sin extensión .zip para verificar que export_library la añade
            report = le.export_library(
                db_path,
                tmp / "respaldo_arfex",
                options=opts,
                progress_cb=lambda c, t, m: progress_events.append((c, t, m)),
            )

            self.assertEqual(report.mode, "full-zip")
            self.assertEqual(report.output_path, tmp / "respaldo_arfex.zip")
            self.assertTrue(report.output_path.exists())
            self.assertEqual(report.files_copied, 2)   # pdf_a + pdf_a_dup deduped, + pdf_mismatch
            self.assertEqual(report.covers_copied, 1)  # cover_a + cover_a_dup deduped
            self.assertEqual(report.missing_files, [str(paths["missing_pdf"])])
            self.assertEqual(report.missing_covers, [str(paths["missing_cover"])])
            self.assertEqual(report.hash_mismatches, [str(paths["pdf_mismatch"])])
            self.assertEqual([e[0] for e in progress_events], [1, 2, 3, 4])

            with zipfile.ZipFile(report.output_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("manifest.json", names)
                self.assertIn("data/library.json", names)
                self.assertIn("data/library.csv", names)
                self.assertIn("data/references.bib", names)
                self.assertIn("data/arfex_backup.sqlite", names)
                self.assertEqual(len([n for n in names if n.startswith("files/")]), 2)
                self.assertEqual(len([n for n in names if n.startswith("covers/")]), 1)
                self.assertEqual(len([n for n in names if n.startswith("notes/")]), 4)

                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["counts"]["files_copied"], 2)
                self.assertEqual(manifest["counts"]["covers_copied"], 1)
                self.assertEqual(len(manifest["files"]), 3)
                self.assertEqual(len(manifest["covers"]), 2)
                arc_by_path = {e["path"]: e["archive_path"] for e in manifest["files"]}
                self.assertEqual(
                    arc_by_path[str(paths["pdf_a"])],
                    arc_by_path[str(paths["pdf_a_dup"])],
                )

                restored_db = tmp / "restored.sqlite"
                restored_db.write_bytes(zf.read("data/arfex_backup.sqlite"))
                with contextlib.closing(sqlite3.connect(restored_db)) as rconn:
                    chk = rconn.execute("PRAGMA integrity_check").fetchone()[0]
                    count = rconn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
                self.assertEqual(chk, "ok")
                self.assertEqual(count, 4)

    def test_full_zip_respects_no_covers_and_no_sha_verify(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, _ = _seed_sample_library(tmp)
            opts = le.ExportOptions(
                include_files=True,
                include_covers=False,
                include_sqlite_copy=False,
                verify_sha256=False,
            )
            report = le.export_library(db_path, tmp / "sin_portadas.zip", options=opts)
            self.assertEqual(report.covers_copied, 0)
            self.assertEqual(report.missing_covers, [])
            self.assertEqual(report.hash_mismatches, [])
            with zipfile.ZipFile(report.output_path, "r") as zf:
                names = set(zf.namelist())
                self.assertNotIn("data/arfex_backup.sqlite", names)
                self.assertEqual([n for n in names if n.startswith("covers/")], [])

    def test_legacy_minimal_schema_exports_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path = tmp / "legacy.db"
            with contextlib.closing(sqlite3.connect(db_path)) as conn:
                conn.execute(
                    "CREATE TABLE books(path TEXT PRIMARY KEY, title TEXT, author TEXT)"
                )
                conn.execute(
                    "INSERT INTO books(path, title, author) VALUES (?, ?, ?)",
                    (str(tmp / "libro.pdf"), "Libro Viejo", "Autor X"),
                )
                conn.commit()
            report = le.export_library(db_path, tmp / "legacy_out")
            self.assertEqual(report.books_count, 1)
            self.assertEqual(report.bookmarks_count, 0)
            self.assertEqual(report.annotations_count, 0)
            self.assertEqual(report.collections_count, 0)
            self.assertTrue((tmp / "legacy_out" / "library.json").exists())

    def test_empty_library_full_zip_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path = tmp / "empty.db"
            with contextlib.closing(sqlite3.connect(db_path)) as conn:
                _create_full_schema(conn)
            report = le.export_library(
                db_path,
                tmp / "empty.zip",
                options=le.ExportOptions(include_files=True),
            )
            self.assertEqual(report.books_count, 0)
            self.assertEqual(report.files_copied, 0)
            with zipfile.ZipFile(report.output_path, "r") as zf:
                self.assertIn("manifest.json", zf.namelist())


class ExportLibraryBgTests(unittest.TestCase):
    def test_pre_cancelled_raises_without_creating_output(self) -> None:
        cancelled_exc, export_bg = _load_workers_export_symbols()
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, _ = _seed_sample_library(tmp)
            target = tmp / "cancelado.zip"
            with self.assertRaises(cancelled_exc):
                export_bg(
                    str(db_path),
                    str(target),
                    include_files=True,
                    cancel_cb=lambda: True,
                )
            self.assertFalse(target.exists())

    def test_mid_export_cancellation_deletes_partial_zip(self) -> None:
        cancelled_exc, export_bg = _load_workers_export_symbols()
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, _ = _seed_sample_library(tmp)
            # Sin .zip para comprobar que limpia dest + ".zip"
            target_no_ext = tmp / "parcial"
            zip_expected = tmp / "parcial.zip"
            checks = {"n": 0}

            def cancel_after_start() -> bool:
                checks["n"] += 1
                return checks["n"] >= 3

            emitted: list[tuple[int, int, str]] = []
            with self.assertRaises(cancelled_exc):
                export_bg(
                    str(db_path),
                    str(target_no_ext),
                    include_files=True,
                    emit_cb=lambda c, t, m: emitted.append((c, t, m)),
                    cancel_cb=cancel_after_start,
                )
            self.assertFalse(zip_expected.exists())
            self.assertEqual(len(emitted), 1)

    def test_bg_export_emits_progress_and_returns_report(self) -> None:
        _, export_bg = _load_workers_export_symbols()
        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            db_path, _ = _seed_sample_library(tmp)
            target = tmp / "bg_ok.zip"
            emitted: list[tuple[int, int, str]] = []

            report = export_bg(
                str(db_path),
                str(target),
                include_files=True,
                emit_cb=lambda c, t, m: emitted.append((c, t, m)),
                cancel_cb=lambda: False,
            )
            self.assertEqual(report.output_path, target)
            self.assertTrue(target.exists())
            self.assertEqual(len(emitted), 4)


if __name__ == "__main__":
    unittest.main()
