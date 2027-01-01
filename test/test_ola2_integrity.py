"""Pruebas de regresión de la Ola 2: BibTeX unificado, esquema SQL único y límite por RAM."""
from __future__ import annotations

import sqlite3
import unittest
from unittest import mock

import db_schema
import index_worker
import library_exporter
import arfex_core
import packages


class TestOla2Integrity(unittest.TestCase):
    def test_bibtex_single_source_authors_escape_and_key(self) -> None:
        books = [
            {
                "title": "Oferta & Demanda al 100% #1",
                "author": "Paul Krugman, Maurice Obstfeld",
                "year": 2018,
                "identifier": "978-0-13-444960-9",
                "venue": "Pearson",
            },
            {
                "title": "Oferta & Demanda al 100% #1",
                "author": "Paul Krugman, Maurice Obstfeld",
                "year": "2018",
            },
        ]
        bib_core = arfex_core.render_bibtex(books)
        bib_exp = library_exporter.render_bibtex(books)
        bib_pkg = packages._render_bibtex(books)

        self.assertEqual(bib_core, bib_exp)
        self.assertEqual(bib_core, bib_pkg)
        self.assertIn("@book{krugman2018oferta,", bib_core)
        self.assertIn("@misc{krugman2018oferta_2,", bib_core)
        self.assertIn("author    = {Paul Krugman and Maurice Obstfeld},", bib_core)
        self.assertIn(r"Oferta \& Demanda al 100\% \#1", bib_core)
        self.assertNotIn("krugman_2018_oferta", bib_core)

    def test_packages_schema_matches_db_schema(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            packages._ensure_store_schema(conn)
            cols = {row[1] for row in conn.execute('PRAGMA table_info("books")').fetchall()}
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertIn("watched_folders", tables)
            for col in db_schema.BOOK_EXTRA_COLUMNS:
                self.assertIn(col, cols)
        finally:
            conn.close()

    def test_resolve_index_workers_respects_ram(self) -> None:
        gib = 1024**3
        with mock.patch("os.cpu_count", return_value=12):
            with mock.patch.dict("os.environ", {}, clear=False):
                # Quitar override si existe en entorno
                import os
                os.environ.pop("ARFEX_INDEX_WORKERS", None)
                self.assertEqual(index_worker.resolve_index_workers(100, available_ram_bytes=3 * gib), 1)
                self.assertEqual(index_worker.resolve_index_workers(100, available_ram_bytes=5 * gib), 2)
                self.assertEqual(index_worker.resolve_index_workers(100, available_ram_bytes=7 * gib), 3)
                self.assertEqual(index_worker.resolve_index_workers(100, available_ram_bytes=12 * gib), 6)
                self.assertEqual(index_worker.resolve_index_workers(100, available_ram_bytes=64 * gib), 6)
                with mock.patch.object(index_worker, "detect_available_ram_bytes", return_value=None):
                    self.assertEqual(index_worker.resolve_index_workers(100), 2)


    def test_render_bibtex_avoids_suffix_collision(self) -> None:
        bib_a = arfex_core.render_bibtex([
            {"title": "Uno", "bibkey": "foo"},
            {"title": "Dos", "bibkey": "foo"},
            {"title": "Tres", "bibkey": "foo_2"},
        ])
        self.assertIn("@misc{foo,", bib_a)
        self.assertIn("@misc{foo_2,", bib_a)
        self.assertIn("@misc{foo_2_2,", bib_a)

        bib_b = arfex_core.render_bibtex([
            {"title": "Uno", "bibkey": "foo"},
            {"title": "Dos", "bibkey": "foo_2"},
            {"title": "Tres", "bibkey": "foo"},
        ])
        self.assertIn("@misc{foo,", bib_b)
        self.assertIn("@misc{foo_2,", bib_b)
        self.assertIn("@misc{foo_3,", bib_b)

if __name__ == "__main__":
    unittest.main()
