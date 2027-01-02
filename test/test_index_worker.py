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
from index_worker import (
    classify_text_sample,
    count_useful_chars,
    sample_page_indices,
)


class TestIndexWorker(unittest.TestCase):
    def test_no_pyside6_imported_by_index_worker(self) -> None:
        repo_root = str(Path(__file__).resolve().parent.parent / "src")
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
        with mock.patch.dict("os.environ", {"ARFEX_INDEX_WORKERS": "5"}):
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

    def test_sample_page_indices_spread_and_unique(self):
        idx = sample_page_indices(200, max_samples=10)
        assert len(idx) == 10
        assert len(set(idx)) == 10
        assert 0 in idx and 199 in idx
        assert all(0 <= i < 200 for i in idx)
        # Interiores primero, extremos al final
        assert idx[-2:] == [0, 199] or set(idx[-2:]) == {0, 199}

    def test_classify_manga_with_single_credits_page_stays_image_only(self):
        assert classify_text_sample(180, text_pages=1, image_pages=9, checked_pages=10) == "image_only"

    def test_classify_text_needs_two_pages_when_multipage(self):
        assert classify_text_sample(180, text_pages=2, image_pages=0, checked_pages=2) == "text"

    def test_classify_single_page_pdf(self):
        assert classify_text_sample(1, text_pages=1, image_pages=0, checked_pages=1) == "text"
        assert classify_text_sample(1, text_pages=0, image_pages=1, checked_pages=1) == "image_only"
        assert classify_text_sample(1, text_pages=0, image_pages=0, checked_pages=1) == "empty"

    def test_classify_blank_and_unreadable(self):
        assert classify_text_sample(20, text_pages=0, image_pages=0, checked_pages=10) == "empty"
        assert classify_text_sample(20, text_pages=0, image_pages=0, checked_pages=0) == ""

    def test_count_useful_chars_ignores_whitespace_and_noise(self):
        assert count_useful_chars("... ---   \n\t 12") == 2
        assert count_useful_chars("日本語のテスト文字123") == 12

_MISSING_PDF_DEP: str | None = None
try:
    import pdf_engine as _pdf_engine
except ModuleNotFoundError as _exc:
    if (_exc.name or "").split(".")[0] not in ("pymupdf", "fitz"):
        raise
    _pdf_engine = None  # type: ignore[assignment]
    _MISSING_PDF_DEP = _exc.name

import unittest as _unittest_probe  # noqa: E402
from unittest import mock as _mock_probe  # noqa: E402


class _FakeDoc:
    def __init__(self, page_count: int, fail_pages: set[int] | None = None):
        self.page_count = page_count
        self._fail_pages = fail_pages or set()
        self.loaded: list[int] = []

    def load_page(self, idx: int):
        self.loaded.append(idx)
        if idx in self._fail_pages:
            raise RuntimeError(f"página dañada {idx}")
        return idx


def _make_clock(ticks: list[float]):
    seq = list(ticks)

    def _monotonic() -> float:
        return seq.pop(0) if len(seq) > 1 else seq[0]

    return _monotonic


@_unittest_probe.skipIf(
    _MISSING_PDF_DEP is not None,
    f"Dependencia opcional no disponible: {_MISSING_PDF_DEP}",
)
class TestProbeTextLayer(_unittest_probe.TestCase):
    _TEXT = "Contenido de ejemplo para verificar capa de texto real en pdf. " * 2

    def test_early_stop_reuses_cached_pages(self):
        doc = _FakeDoc(10)
        with (
            _mock_probe.patch.object(_pdf_engine.time, "monotonic", side_effect=_make_clock([0.0, 0.1, 0.2])),
            _mock_probe.patch.object(_pdf_engine, "extract_page_text", return_value=self._TEXT),
            _mock_probe.patch.object(_pdf_engine, "page_has_images", return_value=True) as m_img,
        ):
            res = _pdf_engine.probe_text_layer(
                doc, max_samples=10, min_chars=60, min_pages_with_text=2, budget_s=5.0
            )

        self.assertEqual(res["text_status"], "text")
        self.assertEqual(res["checked_pages"], 2)
        self.assertEqual(res["text_pages"], 2)
        self.assertEqual(res["page_errors"], 0)
        self.assertEqual(res["failed_pages"], set())
        self.assertEqual(len(res["cached_pages"]), 2)
        self.assertEqual(len(doc.loaded), 2)
        m_img.assert_not_called()

    def test_budget_aborts_after_page_errors(self):
        doc = _FakeDoc(6, fail_pages=set(range(6)))
        with _mock_probe.patch.object(_pdf_engine.time, "monotonic", side_effect=_make_clock([0.0, 0.6])):
            res = _pdf_engine.probe_text_layer(
                doc, max_samples=6, min_chars=60, min_pages_with_text=2, budget_s=0.5
            )

        self.assertEqual(res["text_status"], "")
        self.assertEqual(res["page_errors"], 1)
        self.assertEqual(res["checked_pages"], 0)
        self.assertEqual(len(res["failed_pages"]), 1)
        self.assertEqual(len(doc.loaded), 1)

    def test_partial_abort_with_text_resets_image_only_to_unknown(self):
        doc = _FakeDoc(10)

        def fake_extract(_page, *_args, **_kwargs):
            return self._TEXT if len(doc.loaded) == 1 else ""

        with (
            _mock_probe.patch.object(
                _pdf_engine.time, "monotonic", side_effect=_make_clock([0.0, 0.1, 0.2, 0.3, 0.6])
            ),
            _mock_probe.patch.object(_pdf_engine, "extract_page_text", side_effect=fake_extract),
            _mock_probe.patch.object(_pdf_engine, "page_has_images", return_value=True),
        ):
            res = _pdf_engine.probe_text_layer(
                doc, max_samples=10, min_chars=60, min_pages_with_text=2, budget_s=0.5
            )

        self.assertEqual(res["text_status"], "")
        self.assertEqual(res["checked_pages"], 4)
        self.assertEqual(res["text_pages"], 1)
        self.assertEqual(res["image_pages"], 3)
        self.assertEqual(res["cached_pages"], {doc.loaded[0]: self._TEXT})
        self.assertEqual(len(doc.loaded), 4)


if __name__ == "__main__":
    unittest.main()
