import sqlite3
import unittest

import citas


class TestCitas(unittest.TestCase):
    def test_resolve_bibkey_prefers_frozen_project_key(self):
        book = {"path": "/docs/a.pdf", "title": "Nuevo título", "author": "Doe, J.", "year": "2026", "bibkey": ""}
        key, synced = citas.resolve_bibkey(book, {"/docs/a.pdf": "doe2020old"})
        self.assertEqual(key, "doe2020old")
        self.assertTrue(synced)

        key2, synced2 = citas.resolve_bibkey(book, {})
        self.assertEqual(key2, "doe2026nuevo")
        self.assertFalse(synced2)

    def test_format_cite_command_bibtex_and_biber(self):
        self.assertEqual(
            citas.format_cite_command("doe2020inf", mode="paren", bib_backend="bibtex", citation_style="apa"),
            r"\citep{doe2020inf}",
        )
        self.assertEqual(
            citas.format_cite_command("doe2020inf", mode="narrative", bib_backend="bibtex", citation_style="apa", page=42),
            r"\citet[p.~42]{doe2020inf}",
        )
        self.assertEqual(
            citas.format_cite_command("doe2020inf", mode="paren", bib_backend="bibtex", citation_style="ieee", page="12-15"),
            r"\cite[pp.~12-15]{doe2020inf}",
        )
        self.assertEqual(
            citas.format_cite_command(["k1", "k2"], mode="paren", bib_backend="biber", citation_style="apa", page=7),
            r"\parencite[7]{k1,k2}",
        )
        self.assertEqual(
            citas.format_cite_command("k1", mode="narrative", bib_backend="biber", citation_style="chicago", page=3),
            r"\textcite[3]{k1}",
        )
        self.assertEqual(citas.format_cite_command("   "), "")

    def test_format_quote_snippet_preserves_math_and_sanitizes_note(self):
        raw = "La elasticidad es 10% &\n$y_t = \\alpha + x_t$."
        out = citas.format_quote_snippet(
            raw,
            bibkey="doe2020inf",
            note="Revisar tabla 2\ncomparar con Banxico",
            page=18,
            bib_backend="bibtex",
            citation_style="apa",
        )
        self.assertIn(r"\begin{quote}", out)
        self.assertIn(r"10\% \& $y_t = \alpha + x_t$.", out)
        self.assertIn(r"\hfill \citep[p.~18]{doe2020inf}", out)
        self.assertIn(r"\end{quote}", out)
        comment_line = [ln for ln in out.splitlines() if ln.startswith("% Nota:")][0]
        self.assertEqual(comment_line, "% Nota: Revisar tabla 2 comparar con Banxico")

    def test_format_quote_snippet_note_only(self):
        out = citas.format_quote_snippet(
            "",
            bibkey="solow1956growth",
            note="Idea clave sobre estado estacionario.",
            page=5,
        )
        self.assertEqual(out, r"Idea clave sobre estado estacionario. \citep[p.~5]{solow1956growth}")

    def test_filter_sources_accepts_sqlite_row(self):
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)  # [lumen-hardening-4c]
        con.row_factory = sqlite3.Row
        con.execute("CREATE TABLE books (path TEXT, title TEXT, author TEXT, year TEXT, subject TEXT, semester TEXT, tags TEXT)")
        con.execute("CREATE TABLE anns (path TEXT, text TEXT, note TEXT, page INTEGER, kind TEXT)")
        con.execute("INSERT INTO books VALUES ('/a.pdf', 'Política Monetaria', 'Pérez, Ana', '2024', 'Macro', '2026-1', 'tesis')")
        con.execute("INSERT INTO anns VALUES ('/a.pdf', 'Tasa neutral', 'marco teórico', 11, 'highlight')")
        books = con.execute("SELECT * FROM books").fetchall()
        anns = {"/a.pdf": con.execute("SELECT * FROM anns").fetchall()}

        res = citas.filter_sources_and_annotations(books, anns, "perez neutral", project_bibkeys={"/a.pdf": "perez2024pol"})
        self.assertEqual(len(res), 1)
        self.assertTrue(res[0]["synced"])
        self.assertTrue(res[0]["matched_in_anns"])
        self.assertEqual(res[0]["annotations"][0]["page"], 11)

    def test_filter_sources_meta_and_disabled_anns(self):
        books = [
            {"path": "/a.pdf", "title": "Política Monetaria", "author": "Pérez, Ana", "year": "2024", "tags": "tesis"},
            {"path": "/b.pdf", "title": "Teoría de Juegos", "author": "Nash, John", "year": "1950", "tags": "micro"},
        ]
        anns = {
            "/a.pdf": [
                {"text": "Tasa de interés neutral", "note": "usar en marco teórico", "page": 11, "kind": "highlight"},
                {"text": "Canal de crédito", "note": "", "page": 24, "kind": "highlight"},
            ],
        }
        res_meta = citas.filter_sources_and_annotations(books, anns, "politica")
        self.assertEqual(len(res_meta), 1)
        self.assertFalse(res_meta[0]["matched_in_anns"])
        self.assertEqual(len(res_meta[0]["annotations"]), 2)

        res_no_ann = citas.filter_sources_and_annotations(books, anns, "neutral", search_annotations=False)
        self.assertEqual(res_no_ann, [])


if __name__ == "__main__":
    unittest.main()
