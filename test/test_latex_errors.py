"""Pruebas puras del parser y traductor de errores/avisos de LaTeX."""
from __future__ import annotations

import unittest

from latex_errors import (
    format_diagnostics_text,
    parse_latex_log,
    summarize_diagnostics,
)


class TestLatexErrors(unittest.TestCase):
    def test_file_line_error_undefined_control_sequence_extracts_macro(self):
        log = (
            "This is XeTeX, Version 3.141592653\n"
            "./tesis.tex:42: Undefined control sequence.\n"
            "l.42 El valor es \\alpha + \\comandonuevo\n"
            "                                         {x}\n"
            "==> Fatal error occurred, no output PDF file produced!\n"
        )
        diags = parse_latex_log(log)
        self.assertEqual(len(diags), 1)
        d = diags[0]
        self.assertEqual(d.severity, "error")
        self.assertEqual(d.file, "./tesis.tex")
        self.assertEqual(d.line, 42)
        self.assertIn("\\comandonuevo", d.title)
        self.assertIn("\\usepackage", d.hint)

    def test_missing_style_file_and_image_give_different_hints(self):
        log = (
            "./main.tex:5: LaTeX Error: File `booktabs.sty' not found.\n"
            "\n"
            "./cap1/intro.tex:18: Package pdftex.def Error: File `fig/curva.png' not found.\n"
        )
        diags = parse_latex_log(log)
        self.assertEqual(len(diags), 2)
        self.assertIn("booktabs.sty", diags[0].title)
        self.assertIn("tlmgr install booktabs", diags[0].hint)
        self.assertIn("Imagen no encontrada", diags[1].title)
        self.assertEqual(diags[1].line, 18)
        self.assertEqual(diags[1].file, "./cap1/intro.tex")

    def test_classic_bang_format_reads_l_line(self):
        log = (
            "! Missing $ inserted.\n"
            "<inserted text>\n"
            "                $\n"
            "l.19 La variable x_1 se define aquí.\n"
        )
        diags = parse_latex_log(log)
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].line, 19)
        self.assertIn("$", diags[0].title)
        self.assertIn("\\_", diags[0].hint)

    def test_mismatched_environment_and_undefined_env(self):
        log = (
            "./doc.tex:25: LaTeX Error: \\begin{align} on input line 10 ended by \\end{itemize}.\n"
            "./doc.tex:30: LaTeX Error: Environment tikzpicture undefined.\n"
        )
        diags = parse_latex_log(log)
        self.assertEqual(len(diags), 2)
        self.assertIn("align vs. itemize", diags[0].title)
        self.assertIn("línea 10", diags[0].hint)
        self.assertIn("tikzpicture", diags[1].title)
        self.assertIn("tikz", diags[1].hint)

    def test_wrapped_warnings_and_summary_dedup(self):
        log = (
            "LaTeX Warning: Reference `eq:euler' on page 3 undefined on input line\n"
            "47.\n"
            "LaTeX Warning: Citation `arrow1951' on page 1 undefined on input line 12.\n"
            "LaTeX Warning: Label `sec:intro' multiply defined.\n"
            "LaTeX Warning: There were undefined references.\n"
            "LaTeX Warning: There were multiply-defined labels.\n"
        )
        diags = parse_latex_log(log)
        self.assertEqual(len(diags), 3)
        self.assertEqual(diags[0].line, 47)
        self.assertIn("eq:euler", diags[0].title)
        self.assertEqual(diags[1].line, 12)
        self.assertIn("arrow1951", diags[1].title)
        self.assertIn("sec:intro", diags[2].title)
        self.assertEqual(summarize_diagnostics(diags), {"errors": 0, "warnings": 3})

    def test_windows_path_and_url_false_positive_filter(self):
        log = (
            "See https://example.com:8080: for details.\n"
            "C:\\Users\\Onyx\\tesis.tex:12: Misplaced alignment tab character &.\n"
        )
        diags = parse_latex_log(log)
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].file, "C:\\Users\\Onyx\\tesis.tex")
        self.assertEqual(diags[0].line, 12)
        self.assertIn("\\&", diags[0].hint)

    def test_overfull_only_when_requested_and_format_summary(self):
        log = "Overfull \\hbox (14.2pt too wide) in paragraph at lines 20--25\n"
        self.assertEqual(parse_latex_log(log), [])
        diags = parse_latex_log(log, include_layout_warnings=True)
        self.assertEqual(len(diags), 1)
        self.assertEqual(diags[0].line, 20)
        text = format_diagnostics_text(diags)
        self.assertIn("Línea 20", text)
        self.assertIn("14.2pt", text)


if __name__ == "__main__":
    unittest.main()
