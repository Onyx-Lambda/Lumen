from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import pdf_to_tex as p2t


def _blk(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    text: str,
    *,
    size: float = 10.0,
    font: str = "LiberationSerif",
    flags: int = 0,
) -> p2t.TextBlock:
    return p2t.TextBlock(
        bbox=(x0, y0, x1, y1),
        lines=[
            p2t.TextLine(
                bbox=(x0, y0, x1, y1),
                spans=[p2t.TextSpan(text=text, font=font, size=size, flags=flags)],
            )
        ],
    )


class TestPdfToTex(unittest.TestCase):
    def test_normalize_ligatures_and_unicode_hyphens(self) -> None:
        raw = "con\ufb01gura\u2010ci\u00f3n\u00a0de\u00a0\ufb02u\u200bjos\u2011claves"
        self.assertEqual(p2t.normalize_pdf_text(raw), "configura-ción de flujos-claves")

    def test_two_column_order_with_spanning_title(self) -> None:
        page = p2t.PageData(
            page_num=1,
            width=600.0,
            height=800.0,
            text_blocks=[
                _blk(60, 120, 540, 160, "Título principal del artículo", size=18.0, flags=16),
                _blk(320, 220, 540, 320, "Derecha uno. " + ("texto " * 14)),
                _blk(60, 220, 280, 320, "Izquierda uno. " + ("texto " * 14)),
                _blk(320, 340, 540, 440, "Derecha dos. " + ("texto " * 14)),
                _blk(60, 340, 280, 440, "Izquierda dos. " + ("texto " * 14)),
            ],
        )
        ordered, is_multi = p2t.order_page_items(page, two_column=True)
        self.assertTrue(is_multi)
        texts = [payload.text for kind, _, payload in ordered if kind == "text"]
        self.assertEqual(
            [t.split(".")[0] for t in texts],
            ["Título principal del artículo", "Izquierda uno", "Izquierda dos", "Derecha uno", "Derecha dos"],
        )

    def test_alternating_even_odd_headers_and_page_numbers(self) -> None:
        pages = []
        for n in range(1, 7):
            header = "Autor del libro" if n % 2 == 0 else "Capítulo Uno"
            pages.append(
                p2t.PageData(
                    page_num=n,
                    width=600.0,
                    height=800.0,
                    text_blocks=[
                        _blk(60, 30, 540, 45, header, size=9.0),
                        _blk(60, 200, 540, 260, f"Cuerpo normal de la página {n}. " * 4, size=11.0),
                        _blk(280, 760, 320, 775, str(n), size=9.0),
                    ],
                )
            )
        cleaned, removed = p2t.strip_geometric_edge_blocks(pages, body_size=11.0)
        self.assertEqual(len(removed), 12)
        for p in cleaned:
            self.assertEqual(len(p.text_blocks), 1)
            self.assertIn("Cuerpo normal", p.text_blocks[0].text)

    def test_quotes_crossing_inline_styles_stay_balanced(self) -> None:
        runs = [
            p2t.StyledRun('Dijo "hola ', p2t.SpanStyle()),
            p2t.StyledRun("mundo", p2t.SpanStyle(bold=True)),
            p2t.StyledRun('".', p2t.SpanStyle()),
        ]
        rendered, events, anoms = p2t.render_styled_runs(runs, quote_style="comillas")
        self.assertEqual(rendered, r"Dijo \comillas{hola \textbf{mundo}}.")
        self.assertEqual(len(events), 2)
        self.assertEqual(anoms, [])
        self.assertEqual(rendered.count("{"), rendered.count("}"))

    def test_table_excludes_overlapping_text_and_emits_booktabs(self) -> None:
        tbl = p2t.TableBlock(
            bbox=(60, 200, 400, 320),
            rows=[["Modelo", "Puntaje"], ["Base", "12.5"], ["ArfeX", "99.0%"]],
        )
        page = p2t.PageData(
            page_num=1,
            width=600.0,
            height=800.0,
            text_blocks=[
                _blk(60, 120, 500, 145, "1. Resultados", size=16.0, flags=16),
                _blk(70, 220, 380, 280, "Modelo Puntaje Base 12.5"),
                _blk(60, 350, 500, 380, "Fin del análisis."),
            ],
            tables=[tbl],
        )
        tex, rep = p2t.convert_pages_to_tex([page], wrap_document=True, title="Prueba")
        self.assertEqual(rep["tables_detected"], 1)
        self.assertEqual(rep["headings_detected"], 1)
        self.assertIn(r"\usepackage{booktabs}", tex)
        self.assertIn(r"\section{Resultados}", tex)
        self.assertIn(r"\begin{tabular}{lr}", tex)
        self.assertNotIn("Modelo Puntaje Base", tex)

    def test_math_block_flagged_and_not_reflowed(self) -> None:
        math_blk = p2t.TextBlock(
            bbox=(60, 200, 300, 230),
            lines=[
                p2t.TextLine(
                    bbox=(60, 200, 300, 230),
                    spans=[p2t.TextSpan(text="∫ f(x) dx = α + β", font="CMMI10", size=11.0, is_math_font=True)],
                )
            ],
        )
        page = p2t.PageData(page_num=1, width=600.0, height=800.0, text_blocks=[math_blk])
        tex, rep = p2t.convert_pages_to_tex([page], wrap_document=True)
        self.assertEqual(rep["math_blocks_flagged"], 1)
        self.assertIn("Posible fórmula/símbolo matemático", tex)
        self.assertIn(r"\usepackage{amsmath,amssymb}", tex)

    def test_end_to_end_synthetic_pdf_with_pymupdf(self) -> None:
        try:
            import pymupdf
        except ImportError:
            self.skipTest("pymupdf no instalado")
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "muestra.pdf"
            doc = pymupdf.open()
            p = doc.new_page(width=595, height=842)
            p.insert_text((72, 110), "1. Introducción", fontsize=18)
            p.insert_text((72, 150), 'Una frase con "comillas" y texto con fi ligadura.', fontsize=11)
            doc.save(str(pdf_path))
            doc.close()

            pages = p2t.extract_pdf_structured(pdf_path)
            assert pages is not None
            tex, rep = p2t.convert_pages_to_tex(pages, wrap_document=True)
            self.assertEqual(rep["headings_detected"], 1)
            self.assertIn(r"\section{Introducción}", tex)
            self.assertIn(r"\comillas{comillas}", tex)


if __name__ == "__main__":
    unittest.main()
