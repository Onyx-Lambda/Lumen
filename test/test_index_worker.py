"""Pruebas aisladas (sin PySide6) del worker paralelo de indexación."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import index_worker


class TestIndexWorker(unittest.TestCase):
    def test_no_pyside6_imported_by_index_worker(self) -> None:
        repo_root = str(Path(__file__).resolve().parent.parent)
        probe = (
            "import sys; sys.path.insert(0, sys.argv[1]); "
            "import index_worker; "
            "bad = [m for m in ('PySide6', 'fitz', 'pymupdf') if m in sys.modules]; "
            "assert not bad, f'Importados al cargar módulo: {bad}'"
        )
        res = subprocess.run(
            [sys.executable, "-c", probe, repo_root],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)

    def test_resolve_index_workers_bounds_and_env(self) -> None:
        self.assertEqual(index_worker.resolve_index_workers(3), 1)
        self.assertEqual(index_worker.resolve_index_workers(100, max_workers=4), 4)
        self.assertEqual(index_worker.resolve_index_workers(100, max_workers=99), 16)
        with mock.patch.dict("os.environ", {"LUMEN_INDEX_WORKERS": "5"}):
            self.assertEqual(index_worker.resolve_index_workers(100), 5)

    def test_extract_tex_single_read_hash_and_latin1_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_utf = Path(td) / "doc.tex"
            raw_utf = r"\section{Hola niño}".encode("utf-8")
            p_utf.write_bytes(raw_utf)
            res = index_worker.extract_book_payload(str(p_utf), frozenset({".tex"}), need_hash=True)
            self.assertFalse(res["skipped"])
            self.assertFalse(res["open_failed"])
            self.assertEqual(res["pages"][0][0], 0)
            self.assertIn("niño", res["pages"][0][1])
            self.assertEqual(res["digest"], hashlib.sha256(raw_utf).hexdigest())

            p_lat = Path(td) / "lat.tex"
            raw_lat = "economía".encode("latin-1")
            p_lat.write_bytes(raw_lat)
            res_lat = index_worker.extract_book_payload(str(p_lat), frozenset({".tex"}), need_hash=False)
            self.assertIsNone(res_lat["digest"])
            self.assertIn("economía", res_lat["pages"][0][1])

    def test_missing_tex_marks_skipped(self) -> None:
        res = index_worker.extract_book_payload("/no/existe/archivo.tex", frozenset({".tex"}), need_hash=True)
        self.assertTrue(res["skipped"])
        self.assertEqual(res["fsize"], -1)


if __name__ == "__main__":
    unittest.main()
