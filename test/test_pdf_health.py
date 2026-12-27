"""Pruebas puras de clasificación y mensajes de salud de PDFs."""
from __future__ import annotations

import unittest

from pdf_health import (
    classify_pdf_health,
    health_message,
    parse_warning_lines,
    repair_hint,
)


class TestPdfHealth(unittest.TestCase):
    def test_clean_document_returns_empty(self):
        self.assertEqual(classify_pdf_health(""), ("", ""))
        self.assertEqual(classify_pdf_health(None), ("", ""))
        self.assertEqual(health_message(""), "")
        self.assertEqual(repair_hint(""), "")

    def test_minor_warnings_stay_minor(self):
        warnings = "No default Layer config\nsyntax error: unknown keyword 'foo'\n"
        status, detail = classify_pdf_health(warnings)
        self.assertEqual(status, "minor")
        self.assertIn("No default Layer config", detail)
        self.assertIn("menores", health_message(status, detail).lower())
        self.assertEqual(repair_hint(status, "libro.pdf"), "")

    def test_structural_warnings_are_severe(self):
        for sample in (
            "error: cycle in page tree",
            "error: too many kids in page tree",
            "zlib error: data error",
        ):
            status, detail = classify_pdf_health(sample)
            self.assertEqual(status, "severe", msg=sample)
            self.assertIn("problema de estructura", health_message(status, detail).lower())
            hint = repair_hint(status, "/ruta/mi libro.pdf")
            self.assertIn("qpdf", hint)
            self.assertIn("mutool clean", hint)
            self.assertIn("mi libro_reparado.pdf", hint)

    def test_font_and_cmap_warnings_are_severe_with_specific_message(self):
        status, detail = classify_pdf_health(
            "cannot find CMap 'Adobe-GB1-UCS2'\nfont 'MyFont' is not embedded"
        )
        self.assertEqual(status, "severe")
        msg = health_message(status, detail).lower()
        self.assertIn("fuentes", msg)
        self.assertIn("cmap", msg)

    def test_mixed_warnings_prioritize_severe_first(self):
        warnings = "No default Layer config\nNo default Layer config\nerror: cycle in page tree\n"
        status, detail = classify_pdf_health(warnings)
        self.assertEqual(status, "severe")
        lines = parse_warning_lines(detail)
        self.assertEqual(lines[0], "error: cycle in page tree")
        self.assertEqual(lines.count("No default Layer config"), 1)

    def test_open_error_and_encrypted_distinction(self):
        st_bad, det_bad = classify_pdf_health("", open_error="cannot open broken document")
        self.assertEqual(st_bad, "severe")
        self.assertIn("No se pudo abrir el archivo", det_bad)

        st_enc, det_enc = classify_pdf_health("", open_error="document is encrypted, needs password")
        self.assertEqual(st_enc, "minor")
        self.assertIn("protegido", health_message(st_enc, det_enc).lower())

    def test_page_errors_force_severe_and_long_details_clip(self):
        st_pg, det_pg = classify_pdf_health("No default Layer config", page_errors=2)
        self.assertEqual(st_pg, "severe")
        self.assertIn("2 página(s)", det_pg)

        many = [f"syntax error: item {i}" for i in range(15)]
        st_many, det_many = classify_pdf_health(many)
        self.assertEqual(st_many, "minor")
        self.assertIn("adicional(es)", det_many)


if __name__ == "__main__":
    unittest.main()
