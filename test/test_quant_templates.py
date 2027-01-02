"""Validaciones sin Qt ni Rscript de plantillas y helpers del IDE cuantitativo."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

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
    templates = _extract_dict_literal(SRC_DIR / "ui" / "quant_ide.py", "ECONOMICS_TEMPLATES")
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
    quant_ide_path = SRC_DIR / "ui" / "quant_ide.py"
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
        path = SRC_DIR / rel
        ast.parse(path.read_text(encoding="utf-8"), filename=rel)
def _load_data_path_helpers() -> dict[str, object]:
    src = (SRC_DIR / "ui" / "quant_ide.py").read_text(encoding="utf-8")
    start = src.index("# BEGIN_DATA_PATH_HELPERS")
    end = src.index("# END_DATA_PATH_HELPERS")
    ns: dict[str, object] = {}
    exec(compile(src[start:end], "ui/quant_ide.py::<data_helpers>", "exec"), ns)
    return ns


def test_plan_data_path_edit_python():
    plan = _load_data_path_helpers()["_plan_data_path_edit"]

    # Inserción nueva para CSV, TSV y Excel
    ins_csv = plan("import numpy as np\n", "/tmp/mi encuesta.csv", "python")
    assert ins_csv["mode"] == "insert"
    assert 'RUTA_DATOS = Path("/tmp/mi encuesta.csv")' in ins_csv["text"]
    assert "pd.read_csv(RUTA_DATOS)" in ins_csv["text"]

    ins_tsv = plan("", "/tmp/datos.tsv", "python")
    assert 'sep="\\t"' in ins_tsv["text"]

    ins_xlsx = plan("", r"C:\datos\panel.xlsx", "python")
    assert "pd.read_excel(RUTA_DATOS)" in ins_xlsx["text"]
    assert r"C:\\datos\\panel.xlsx" in ins_xlsx["text"]

    # Reemplazo preservando Path(...), ignorando comentario
    code_path = '# RUTA_DATOS = "no_tocar.csv"\nRUTA_DATOS = Path("viejo.csv")\n'
    rep = plan(code_path, "/tmp/nuevo.csv", "python")
    assert rep["mode"] == "replace"
    updated = code_path[: rep["start"]] + rep["text"] + code_path[rep["end"] :]
    assert '# RUTA_DATOS = "no_tocar.csv"' in updated
    assert 'RUTA_DATOS = Path("/tmp/nuevo.csv")' in updated

    # Reemplazo de literal string y None
    code_str = 'RUTA_DATOS = "viejo.csv"\n'
    rep_s = plan(code_str, "/tmp/a'b.csv", "python")
    assert code_str[: rep_s["start"]] + rep_s["text"] + code_str[rep_s["end"] :] == (
        'RUTA_DATOS = "/tmp/a\'b.csv"\n'
    )
    code_none = "RUTA_DATOS = None\n"
    rep_n = plan(code_none, "/tmp/ok.csv", "python")
    assert code_none[: rep_n["start"]] + rep_n["text"] + code_none[rep_n["end"] :] == (
        'RUTA_DATOS = "/tmp/ok.csv"\n'
    )


def test_plan_data_path_edit_r():
    plan = _load_data_path_helpers()["_plan_data_path_edit"]

    # Inserción nueva
    ins_csv = plan("", r"C:\datos\base.csv", "r")
    assert ins_csv["mode"] == "insert"
    assert 'read.csv("C:/datos/base.csv")' in ins_csv["text"]

    ins_tsv = plan("", "/tmp/base.tsv", "r")
    assert 'read.delim("/tmp/base.tsv")' in ins_tsv["text"]

    ins_rds = plan("", "/tmp/base.rds", "r")
    assert 'readRDS("/tmp/base.rds")' in ins_rds["text"]

    ins_dta = plan("", "/tmp/base.dta", "r")
    assert 'arfex_read_data("/tmp/base.dta")' in ins_dta["text"]

    # Reemplazo en read.csv preservando argumentos e ignorando comentario
    code_r = (
        '# df <- read.csv("ignorar.csv")\n'
        'df <- read.csv("viejo.csv", header = TRUE)\n'
    )
    rep = plan(code_r, "/tmp/nuevo.csv", "r")
    assert rep["mode"] == "replace"
    updated = code_r[: rep["start"]] + rep["text"] + code_r[rep["end"] :]
    assert '# df <- read.csv("ignorar.csv")' in updated
    assert 'df <- read.csv("/tmp/nuevo.csv", header = TRUE)' in updated

    # No altera arfex_read_data(variable)
    code_var = "df_csv <- arfex_read_data(ruta_csv)\n"
    assert plan(code_var, "/tmp/real.csv", "r")["mode"] == "insert"

    # Sí actualiza arfex_read_data("literal")
    code_lit = 'df <- arfex_read_data("/viejo.xlsx")\n'
    rep_l = plan(code_lit, "/nuevo.csv", "r")
    assert rep_l["mode"] == "replace"
    assert code_lit[: rep_l["start"]] + rep_l["text"] + code_lit[rep_l["end"] :] == (
        'df <- arfex_read_data("/nuevo.csv")\n'
    )
def test_new_econometrics_templates_python_execute():
    import os
    import pytest

    pytest.importorskip("numpy")
    pytest.importorskip("pandas")
    pytest.importorskip("scipy")
    pytest.importorskip("statsmodels")
    pytest.importorskip("matplotlib")

    os.environ.setdefault("MPLBACKEND", "Agg")
    templates = _extract_dict_literal(SRC_DIR / "ui" / "quant_ide.py", "ECONOMICS_TEMPLATES")
    targets = (
        ("Variables instrumentales (IV / 2SLS)", "beta_iv", 1, 0.10, 0.08),
        ("Datos de panel (efectos fijos y errores agrupados)", "res_tw", "beta", 0.50, 0.12),
        ("Diferencias en diferencias (DiD y estudio de evento)", "att_hat", None, 2.275, 0.35),
    )
    for name, var_name, idx, truth, tol in targets:
        assert name in templates
        tex_calls = []
        plot_calls = []
        ns = {
            "__name__": "__main__",
            "arfex_latex": lambda expr: tex_calls.append(str(expr)),
            "arfex_plot": lambda fig=None: plot_calls.append(fig),
        }
        exec(compile(templates[name], f"ECONOMICS_TEMPLATES[{name}]", "exec"), ns)
        assert tex_calls and "\\begin{table}" in tex_calls[0]
        assert len(plot_calls) == 1
        if idx is None:
            est = float(ns[var_name])
        elif isinstance(idx, int):
            est = float(ns[var_name][idx])
        else:
            est = float(ns[var_name][idx][0])
        assert abs(est - truth) < tol, f"{name}: est={est}, esperado≈{truth}"


def test_new_econometrics_templates_r_execute(tmp_path):
    import subprocess
    import pytest

    resolved = quant_r.resolve_rscript_executable()
    r_exe = resolved[0] if isinstance(resolved, tuple) else resolved
    if not r_exe:
        pytest.skip("Rscript no disponible")

    names = (
        "Variables instrumentales (IV / 2SLS)",
        "Datos de panel (efectos fijos y errores agrupados)",
        "Diferencias en diferencias (DiD y estudio de evento)",
    )
    for idx, name in enumerate(names):
        assert name in quant_r.R_ECONOMICS_TEMPLATES
        wdir = tmp_path / f"r_tpl_{idx}"
        wdir.mkdir()
        runner_path, _user_script = quant_r.prepare_r_execution(
            quant_r.R_ECONOMICS_TEMPLATES[name], wdir
        )
        proc = subprocess.run(
            [r_exe, "--vanilla", str(runner_path)],
            cwd=str(wdir),
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        assert proc.returncode == 0, f"{name} falló:\n{proc.stdout}\n{proc.stderr}"
        parsed = quant_r.parse_quant_stdout(proc.stdout)
        plots = parsed[1] if isinstance(parsed, tuple) and len(parsed) >= 2 else []
        assert plots, f"{name} no generó gráfica"
        assert "ARFEX_LATEX" in proc.stdout or (len(parsed) >= 3 and parsed[2]), f"{name} sin bloque LaTeX"
