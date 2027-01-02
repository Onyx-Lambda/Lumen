"""Validaciones sin Qt ni Rscript de plantillas y helpers del IDE cuantitativo."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import quant_r


def _extract_dict_literal(py_path: Path, var_name: str) -> dict[str, str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    for node in tree.body:
        target = value = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        if isinstance(target, ast.Name) and target.id == var_name and value is not None:
            result = ast.literal_eval(value)
            assert isinstance(result, dict)
            return result
    raise AssertionError(f"No se encontró {var_name} en {py_path}")


def test_python_economics_templates_parse_and_cover_catalog():
    templates = _extract_dict_literal(ROOT / "ui" / "quant_ide.py", "ECONOMICS_TEMPLATES")
    expected = {
        "Cobb-Douglas (Lagrangiano)",
        "Oferta y demanda (gráfica)",
        "Regresión OLS rápida",
        "Modelo IS-LM",
    }
    assert expected.issubset(templates.keys())
    for name, code in templates.items():
        assert isinstance(code, str) and code.strip(), f"Plantilla vacía: {name}"
        ast.parse(code, filename=f"ECONOMICS_TEMPLATES[{name}]")


def test_r_economics_templates_cover_catalog():
    expected = {
        "Regresión OLS + gráfica y LaTeX",
        "Importar datos (CSV / TSV / Excel / Stata / RDS)",
        "Regresión múltiple y diagnóstico",
        "Gráfica económica y exportación",
        "Cobb-Douglas (optimización y tabla LaTeX)",
        "Oferta y demanda (equilibrio y excedentes)",
        "Modelo IS-LM (equilibrio y política fiscal)",
        "Series de tiempo (ADF, ARIMA y pronóstico)",
    }
    assert expected.issubset(quant_r.R_ECONOMICS_TEMPLATES.keys())
    for name, code in quant_r.R_ECONOMICS_TEMPLATES.items():
        assert isinstance(code, str) and code.strip(), f"Plantilla R vacía: {name}"


def test_quant_modules_define_expected_helpers_and_parse():
    quant_ide_path = ROOT / "ui" / "quant_ide.py"
    source = quant_ide_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(quant_ide_path))

    found_defs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            val = node.value
            if "def arfex_latex(" in val and "def arfex_plot(" in val:
                runner_tree = ast.parse(val, filename="ui/quant_ide.py::<runner>")
                found_defs.update(
                    n.name for n in runner_tree.body if isinstance(n, ast.FunctionDef)
                )

    assert {"arfex_latex", "arfex_plot"}.issubset(found_defs)

    for rel in ("ui/tikz_panel.py", "ui/r_macros_panel.py"):
        path = ROOT / rel
        ast.parse(path.read_text(encoding="utf-8"), filename=rel)
