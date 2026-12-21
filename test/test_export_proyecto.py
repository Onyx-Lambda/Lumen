import tempfile
import unittest
from pathlib import Path

import export_proyecto as ep
from proyectos import PROJECT_FILE


class TestExportProyecto(unittest.TestCase):
    def _make_project(self, base: Path) -> Path:
        proj = base / "mi_tesis"
        proj.mkdir(parents=True)
        (proj / PROJECT_FILE).write_text("{}", encoding="utf-8")
        return proj

    def test_find_project_root_from_nested_script(self):
        with tempfile.TemporaryDirectory() as td:
            proj = self._make_project(Path(td))
            nested = proj / "scripts" / "modelo"
            nested.mkdir(parents=True)
            script = nested / "estimacion.py"
            script.write_text("print(1)\n", encoding="utf-8")

            self.assertTrue(ep.is_project_dir(proj))
            self.assertFalse(ep.is_project_dir(nested))
            self.assertEqual(ep.find_project_root(script), proj.resolve())
            self.assertIsNone(ep.find_project_root(Path(td)))

    def test_resolve_asset_path_slug_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            proj = self._make_project(Path(td))
            p1 = ep.resolve_asset_path(proj, "figuras", "Gráfica Inflación 2026.PDF", ".pdf")
            self.assertEqual(p1.name, "grafica_inflacion_2026.pdf")
            self.assertEqual(ep.latex_relpath(proj, p1), "figuras/grafica_inflacion_2026.pdf")

            p1.parent.mkdir(parents=True)
            p1.write_bytes(b"%PDF")
            p2 = ep.resolve_asset_path(proj, "figuras", "Gráfica Inflación 2026.PDF", ".pdf")
            self.assertEqual(p2.name, "grafica_inflacion_2026_2.pdf")

            p3 = ep.resolve_asset_path(proj, "figuras", "Gráfica Inflación 2026.PDF", ".pdf", overwrite=True)
            self.assertEqual(p3, p1)

            p4 = ep.resolve_asset_path(proj, "figuras", "Fig. 1.2 precios", ".png")
            self.assertEqual(p4.name, "fig_1_2_precios.png")

            with self.assertRaises(ValueError):
                ep.resolve_asset_path(proj, "figuras", "bad", ".bmp")

    def test_build_figure_tex_preserves_math_and_caption_before_label(self):
        tex = ep.build_figure_tex(
            "./figuras/irf_tasa.pdf",
            caption="Respuesta ante choque de 25% & $\\sigma_t$",
            source_note="Elaboración propia (datos Banxico 2025).",
        )
        self.assertIn(r"\includegraphics[width=0.85\linewidth]{figuras/irf_tasa.pdf}", tex)
        self.assertIn(r"\caption{Respuesta ante choque de 25\% \& $\sigma_t$}", tex)
        self.assertIn(r"\label{fig:irf-tasa}", tex)
        self.assertIn(r"Fuente: Elaboración propia (datos Banxico 2025).", tex)
        self.assertLess(tex.index(r"\caption{"), tex.index(r"\label{"))

    def test_rows_to_tabular_and_csv_detection(self):
        csv_raw = (
            "Variable,Coef.,Error est.\n"
            "PIB real,0.452***,(0.102)\n"
            "Inflación_sub,-0.12%,(0.05)\n"
            "$\\alpha_0$,1.23,0.45\n"
        )
        rows = ep.parse_delimited_table(csv_raw)
        tab = ep.rows_to_tabular(rows, booktabs=True)
        self.assertIn(r"\begin{tabular}{lrr}", tab)
        self.assertIn(r"\toprule", tab)
        self.assertIn(r"\midrule", tab)
        self.assertIn(r"\bottomrule", tab)
        self.assertIn(r"Inflación\_sub", tab)
        self.assertIn(r"$\alpha_0$", tab)

    def test_save_table_asset_wraps_tabular_and_returns_input(self):
        with tempfile.TemporaryDirectory() as td:
            proj = self._make_project(Path(td))
            tabular = "\\begin{tabular}{lr}\nA & 1 \\\\\n\\end{tabular}"
            res = ep.save_table_asset(
                proj,
                "Resultados OLS",
                tabular,
                caption="Estimación modelo base & controles",
                source_note="Cálculos propios.",
            )
            self.assertEqual(res["rel_path"], "tablas/resultados_ols.tex")
            self.assertEqual(res["input_tex"], r"\input{tablas/resultados_ols.tex}")
            saved = res["path"].read_text(encoding="utf-8")
            self.assertIn(r"\begin{table}[htbp]", saved)
            self.assertIn(r"\caption{Estimación modelo base \& controles}", saved)
            self.assertLess(saved.index(r"\caption{"), saved.index(r"\begin{tabular}"))

            lt = "\\begin{longtable}{ll}\nA & B \\\\\n\\end{longtable}"
            self.assertEqual(ep.build_table_tex(lt), lt)
            tb = "\\begin{table}[H]\n\\centering\n\\begin{tabular}{l}\nX \\\\\n\\end{tabular}\n\\end{table}"
            self.assertEqual(ep.build_table_tex(tb), tb)


if __name__ == "__main__":
    unittest.main()
