import sqlite3
import tempfile
import unittest
from pathlib import Path

import proyectos


class TestProyectos(unittest.TestCase):
    def _tmp(self) -> Path:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return Path(td.name)

    def test_escape_latex_single_pass(self):
        raw = "Crecimiento 10% & $GDP_t$ {a} #1 ~ ^ \\"
        out = proyectos.escape_latex(raw)
        self.assertIn(r"\%", out)
        self.assertIn(r"\&", out)
        self.assertIn(r"\$GDP\_t\$", out)
        self.assertIn(r"\{a\}", out)
        self.assertIn(r"\#1", out)
        self.assertIn(r"\textasciitilde{}", out)
        self.assertIn(r"\textasciicircum{}", out)
        self.assertIn(r"\textbackslash{}", out)
        self.assertNotIn(r"\textbackslash\{", out)

    def test_create_and_load_tesis(self):
        proj_dir = self._tmp() / "mi_tesis"
        proj = proyectos.create_project(
            proj_dir,
            "Política monetaria y productividad (2015–2025)",
            template="tesis",
            author="Arturo & Equipo",
            institution="Universidad de Prueba",
            engine="xelatex",
            citation_style="apa",
            bib_backend="bibtex",
        )
        self.assertEqual(proj["template"], "tesis")
        self.assertTrue((proj_dir / proyectos.PROJECT_FILE).is_file())
        self.assertTrue((proj_dir / "main.tex").is_file())
        self.assertTrue((proj_dir / "referencias.bib").is_file())
        for sub in proyectos.PROJECT_SUBDIRS:
            self.assertTrue((proj_dir / sub).is_dir())

        main_tex = (proj_dir / "main.tex").read_text(encoding="utf-8")
        self.assertIn(r"\documentclass[12pt,letterpaper]{report}", main_tex)
        self.assertIn(r"\usepackage{fontspec}", main_tex)
        self.assertIn(r"Arturo \& Equipo", main_tex)
        self.assertIn(r"\input{secciones/01_introduccion.tex}", main_tex)
        self.assertIn(proyectos.SECTIONS_START_MARKER, main_tex)

        loaded = proyectos.load_project(proj_dir)
        self.assertEqual(loaded["title"], proj["title"])
        self.assertEqual(len(loaded["sections"]), 6)

    def test_create_articulo_pdflatex_ieee(self):
        proj_dir = self._tmp() / "paper"
        proyectos.create_project(
            proj_dir,
            "Un artículo corto",
            template="articulo",
            engine="pdflatex",
            citation_style="ieee",
            bib_backend="bibtex",
        )
        main_tex = (proj_dir / "main.tex").read_text(encoding="utf-8")
        self.assertIn(r"\documentclass[11pt,letterpaper]{article}", main_tex)
        self.assertIn(r"\usepackage[utf8]{inputenc}", main_tex)
        self.assertIn(r"\bibliographystyle{ieeetr}", main_tex)
        self.assertNotIn(r"\tableofcontents", main_tex)

    def test_refuses_overwrite_by_default(self):
        proj_dir = self._tmp() / "dup"
        proyectos.create_project(proj_dir, "Primero", template="articulo")
        with self.assertRaises(FileExistsError):
            proyectos.create_project(proj_dir, "Segundo", template="articulo")

    def test_add_section_preserves_custom_preamble(self):
        proj_dir = self._tmp() / "tesis"
        proyectos.create_project(proj_dir, "Tesis base", template="tesis")
        main_path = proj_dir / "main.tex"
        main_path.write_text(
            main_path.read_text(encoding="utf-8").replace(
                r"\usepackage{booktabs}",
                "\\usepackage{booktabs}\n\\newcommand{\\customCmd}{42}",
            ),
            encoding="utf-8",
        )

        sec = proyectos.add_section(proj_dir, "Apéndice estadístico")
        self.assertTrue((proj_dir / sec["file"]).is_file())
        updated_main = main_path.read_text(encoding="utf-8")
        self.assertIn(r"\newcommand{\customCmd}{42}", updated_main)
        self.assertIn(f"\\input{{{sec['file']}}}", updated_main)

    def test_sync_bibliography_preserves_keys_and_order(self):
        proj_dir = self._tmp() / "paper"
        proyectos.create_project(proj_dir, "Paper", template="articulo")

        r_a = {
            "path": "/docs/a.pdf",
            "title": "Inflation Dynamics",
            "author": "Jane Doe",
            "year": "2020",
            "identifier": "10.1000/abc",
            "venue": "Journal of Macro",
            "bibkey": "",
        }
        r_b = {
            "path": "/docs/b.pdf",
            "title": "Inflation Notes",
            "author": "Jane Doe",
            "year": "2020",
            "identifier": "",
            "venue": "Journal of Macro",
            "bibkey": "",
        }
        res1 = proyectos.sync_bibliography(proj_dir, [r_a])
        self.assertEqual(res1["written"], 1)
        key_a = proyectos.load_project(proj_dir)["bibkeys"]["/docs/a.pdf"]

        r_a_edit = {**r_a, "title": "Revised Title", "year": "2026"}
        res2 = proyectos.sync_bibliography(proj_dir, [r_b, r_a_edit])
        self.assertEqual(res2["written"], 2)
        self.assertEqual(res2["preserved"], 1)
        self.assertEqual(res2["new"], 1)
        bibkeys = proyectos.load_project(proj_dir)["bibkeys"]
        self.assertEqual(bibkeys["/docs/a.pdf"], key_a)
        self.assertNotEqual(bibkeys["/docs/b.pdf"], key_a)

        bib_text = (proj_dir / "referencias.bib").read_text(encoding="utf-8")
        self.assertIn(f"{{{key_a},", bib_text)
        self.assertIn("Revised Title", bib_text)

    def test_sync_bibliography_accepts_sqlite_row(self):
        proj_dir = self._tmp() / "sql"
        proyectos.create_project(proj_dir, "SQL Test", template="articulo")
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)  # [lumen-hardening-4c]
        con.row_factory = sqlite3.Row
        con.execute(
            "CREATE TABLE books (path TEXT, title TEXT, author TEXT, year TEXT, "
            "identifier TEXT, venue TEXT, bibkey TEXT)"
        )
        con.execute(
            "INSERT INTO books VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("/docs/x.pdf", "Growth Theory", "Solow, Robert", "1956", "", "QJE", ""),
        )
        rows = con.execute("SELECT * FROM books").fetchall()
        res = proyectos.sync_bibliography(proj_dir, rows)
        self.assertEqual(res["written"], 1)
        self.assertIn("Growth Theory", (proj_dir / "referencias.bib").read_text(encoding="utf-8"))

    def test_discover_and_list_files(self):
        base = self._tmp()
        p1 = base / "proj_a"
        p2 = base / "not_a_project"
        p2.mkdir()
        proyectos.create_project(p1, "Proyecto A", template="articulo")
        self.assertEqual(proyectos.discover_projects(base), [p1.resolve()])
        files = proyectos.list_project_files(p1)
        self.assertEqual(len(files["secciones"]), 6)
        self.assertEqual(files["figuras"], [])


if __name__ == "__main__":
    unittest.main()
