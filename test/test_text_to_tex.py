from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

import text_to_tex as t2t


class TestTextToTex(unittest.TestCase):
    def test_escapar_latex_single_pass_no_double_escape(self) -> None:
        raw = r"a\b{c}~d^e & % $ # _"
        expected = (
            r"a\textbackslash{}b\{c\}\textasciitilde{}d\textasciicircum{}e "
            r"\& \% \$ \# \_"
        )
        self.assertEqual(t2t.escapar_latex(raw), expected)

    def test_headers_removed_before_reflow(self) -> None:
        raw = "Párrafo uno continúa\nENCABEZADO 12\nen la siguiente línea.\n"
        out, rep = t2t.procesar(
            raw,
            patron_header=r"^ENCABEZADO\s+\d+$",
            fuente_pdf=True,
        )
        self.assertEqual(len(rep["headers_eliminados"]), 1)
        self.assertEqual(out, "Párrafo uno continúa en la siguiente línea.\n")

    def test_quotes_after_special_latex_chars_no_stray_brace(self) -> None:
        for prefix in ("\\", "~", "^"):
            raw = f'{prefix}"hola"\n'
            out, rep = t2t.procesar(raw, quote_style="comillas")
            self.assertEqual(rep["anomalias"], [], msg=f"Falló con prefijo {prefix!r}")
            self.assertEqual(rep["balance_comillas"], 0)
            self.assertTrue(out.endswith(r"\comillas{hola}" + "\n"))

    def test_unbalanced_quotes_stay_latex_safe(self) -> None:
        # Cierre sin apertura: nunca debe emitir '}' suelta en comillas/enquote.
        out_close, rep_close = t2t.procesar('hola"\n', quote_style="comillas")
        self.assertEqual(out_close, "hola''\n")
        self.assertEqual(rep_close["anomalias"][0][1], "cierre sin apertura")

        # Apertura sin cierre: se balancea automáticamente al final antes del salto.
        out_open, rep_open = t2t.procesar('hola "mundo\n', quote_style="enquote")
        self.assertEqual(out_open, r"hola \enquote{mundo}" + "\n")
        self.assertEqual(rep_open["anomalias"][0][1], "apertura sin cierre")

        # Doble apertura reportada con número de línea.
        out_dup, rep_dup = t2t.procesar('"uno\n"dos"\n', quote_style="comillas")
        tipos = [tipo for _, tipo, _ in rep_dup["anomalias"]]
        self.assertIn("doble apertura", tipos)
        self.assertIn("apertura sin cierre", tipos)
        self.assertEqual(out_dup.count("{"), out_dup.count("}"))

    def test_quote_styles_and_invalid_style(self) -> None:
        src = 'Dijo "hola".\n'
        self.assertEqual(
            t2t.procesar(src, quote_style="comillas")[0],
            "Dijo \\comillas{hola}.\n",
        )
        self.assertEqual(
            t2t.procesar(src, quote_style="enquote")[0],
            "Dijo \\enquote{hola}.\n",
        )
        self.assertEqual(
            t2t.procesar(src, quote_style="guillemets")[0],
            "Dijo «hola».\n",
        )
        self.assertEqual(
            t2t.procesar(src, quote_style="latex")[0],
            "Dijo ``hola''.\n",
        )
        with self.assertRaises(ValueError):
            t2t.procesar(src, quote_style="desconocido")

    def test_reflow_preserves_dialogues_lists_and_hyphens(self) -> None:
        raw = (
            "pala-\nbra y otra\u00adparte.\n"
            "—Hola.\n"
            "—¿Cómo estás?\n"
            "y dijo\n"
            "\"mañana nos vemos\".\n"
            "\"Listo.\"\n"
            "- Primer punto\n"
            "- Segundo punto\n"
            "Hispano-\nAmérica\n"
        )
        out = t2t.reflow_pdf(raw)
        self.assertIn("palabra y otraparte.", out)
        self.assertIn("—Hola.\n\n—¿Cómo estás?", out)
        self.assertIn('y dijo "mañana nos vemos".\n\n"Listo."', out)
        self.assertIn("- Primer punto\n\n- Segundo punto", out)
        self.assertIn("Hispano-América", out)

        out_keep = t2t.reflow_pdf("socio-\neconómico\n", preserve_hyphens=True)
        self.assertEqual(out_keep, "socio-económico\n")

        out_mid = t2t.reflow_pdf("fue al mercado\n—aunque llovía— y volvió.\n")
        self.assertEqual(out_mid, "fue al mercado —aunque llovía— y volvió.\n")

    def test_strip_repeated_edge_lines_and_procesar_paginas(self) -> None:
        pages = [
            f"Mi Libro   {i}\nInicio del párrafo {i}\nPie {i}"
            if i == 1
            else f"Mi Libro   {i}\ncontinuación página {i}.\nPie {i}"
            for i in range(1, 5)
        ]
        # La mención en el cuerpo de la página 2 no debe eliminarse.
        pages[1] = "Mi Libro   2\nMi Libro   99\ncontinuación página 2.\nPie 2"
        out, rep = t2t.procesar_paginas(pages)
        self.assertEqual(len(rep["headers_borde_paginas"]), 8)
        self.assertIn("Mi Libro   99", out)
        self.assertNotIn("Pie 2", out)

        # Debajo de min_pages no debe tocar nada.
        untouched, removed = t2t.strip_repeated_edge_lines(pages[:3], min_pages=4)
        self.assertEqual(removed, [])
        self.assertEqual(len(untouched), 3)

    def test_split_paragraphs_is_opt_in(self) -> None:
        src = "verso uno\nVerso dos\n"
        default_out, default_rep = t2t.procesar(src)
        self.assertEqual(default_out, "verso uno\nVerso dos\n")
        self.assertEqual(default_rep["saltos_agregados"], 0)

        split_out, split_rep = t2t.procesar(src, split_paragraphs=True)
        self.assertEqual(split_out, "verso uno\n\nVerso dos\n")
        self.assertEqual(split_rep["saltos_agregados"], 1)

    def test_wrap_document_and_invalid_regex(self) -> None:
        tex, rep = t2t.procesar(
            'Dijo "hola".',
            quote_style="comillas",
            wrap_document=True,
            title="Nota & prueba",
            author="A_B",
            lang="spanish!",
        )
        self.assertTrue(rep["envuelto"])
        self.assertIn(r"\newcommand{\comillas}[1]{«#1»}", tex)
        self.assertIn(r"\usepackage[spanish]{babel}", tex)
        self.assertIn(r"\title{Nota \& prueba}", tex)
        self.assertIn(r"\author{A\_B}", tex)
        self.assertIn(r"Dijo \comillas{hola}.", tex)

        tex_cs, _ = t2t.procesar('Dijo "hola".', quote_style="enquote", wrap_document=True)
        self.assertIn(r"\usepackage{csquotes}", tex_cs)

        with self.assertRaises(ValueError):
            t2t.procesar("texto", patron_header="[sin cerrar")

    def test_cli_cp1252_and_backup_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "capitulo.md"
            src.write_bytes('“Café” y "té"'.encode("cp1252"))
            rc = t2t.main([str(src), "--wrap", "--quote-style", "guillemets"])
            self.assertEqual(rc, 0)
            self.assertTrue((Path(tmp) / "capitulo.md.bak").exists())
            out = Path(tmp) / "capitulo_procesado.tex"
            self.assertTrue(out.exists())
            content = out.read_text(encoding="utf-8")
            self.assertIn("Café", content)
            self.assertIn("«té»", content)


if __name__ == "__main__":
    unittest.main()
