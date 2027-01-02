"""Pruebas unitarias e integración del soporte R para ArfeX Quant IDE."""
from __future__ import annotations

import os
import sys
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import quant_r as qr


HAS_RSCRIPT = bool(shutil.which("Rscript"))


def test_parse_quant_stdout_handles_plots_single_and_multiline_latex(tmp_path: Path):
    p1 = tmp_path / "plot_001.png"
    p1.write_bytes(b"\x89PNG\r\n\x1a\n")

    raw = "\n".join([
        "Linea normal 1",
        f"[[ARFEX_PLOT:{p1}]]",
        f"[[ARFEX_PLOT:{p1}]]",
        "[[ARFEX_LATEX:Q^* = 57.14]]",
        "[[ARFEX_LATEX_BEGIN]]",
        r"\begin{table}[htbp]",
        r"\centering",
        r"\end{table}",
        "[[ARFEX_LATEX_END]]",
        "Linea normal 2",
    ])
    clean, latex_blocks, plot_paths = qr.parse_quant_stdout(raw)
    assert clean == "Linea normal 1\nLinea normal 2"
    assert plot_paths == [str(p1)]
    assert len(latex_blocks) == 2
    assert latex_blocks[0] == "Q^* = 57.14"
    assert latex_blocks[1].startswith(r"\begin{table}")
    assert latex_blocks[1].endswith(r"\end{table}")


def test_format_latex_blocks_preserves_environments_and_wraps_equations():
    blocks = [
        r"Y^* = \frac{A}{1-c}",
        "\\begin{table}[htbp]\n\\centering\n\\end{table}",
    ]
    out = qr.format_latex_blocks_for_output(blocks)
    assert "\\[\nY^* = \\frac{A}{1-c}\n\\]" in out
    assert "\\[\n\\begin{table}" not in out
    assert "\\begin{table}[htbp]\n\\centering\n\\end{table}" in out


def test_prepare_r_execution_writes_runner_and_user_script(tmp_path: Path):
    runner, user = qr.prepare_r_execution("x <- 1 + 1\nprint(x)", tmp_path)
    assert runner.is_file()
    assert user.is_file()
    assert "x <- 1 + 1" in user.read_text(encoding="utf-8")
    runner_txt = runner.read_text(encoding="utf-8")
    assert "arfex_latex" in runner_txt
    assert "arfex_read_data" in runner_txt
    assert "arfex_plot" in runner_txt
    assert "_arfex_user.R" in runner_txt


def test_r_templates_cover_regression_import_and_plots():
    names = list(qr.R_ECONOMICS_TEMPLATES.keys())
    assert len(names) >= 4
    joined = "\n".join(qr.R_ECONOMICS_TEMPLATES.values())
    assert "lm(" in joined
    assert "arfex_read_data(" in joined
    assert "arfex_latex(" in joined
    assert "arfex_plot(" in joined


def _run_r_code(code: str, tmp_path: Path) -> tuple[int, str, str, list[str], list[str]]:
    runner, _ = qr.prepare_r_execution(code, tmp_path)
    env = os.environ.copy()
    env["ARFEX_PLOT_DIR"] = str(tmp_path)
    proc = subprocess.run(
        [shutil.which("Rscript"), "--vanilla", str(runner)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(tmp_path),
        env=env,
        timeout=25,
    )
    clean, latex_blocks, plot_paths = qr.parse_quant_stdout(proc.stdout)
    return proc.returncode, clean, proc.stderr, latex_blocks, plot_paths


@pytest.mark.skipif(not HAS_RSCRIPT, reason="Rscript no instalado")
def test_r_ols_template_executes_and_generates_png_pdf_and_latex(tmp_path: Path):
    code = qr.R_ECONOMICS_TEMPLATES["Regresión OLS + gráfica y LaTeX"]
    rc, clean, stderr, latex_blocks, plot_paths = _run_r_code(code, tmp_path)
    assert rc == 0, f"stderr:\n{stderr}"
    assert "Coefficients:" in clean
    assert len(latex_blocks) == 1
    assert r"\begin{table}" in latex_blocks[0]
    assert r"\toprule" in latex_blocks[0]
    assert len(plot_paths) == 1
    png = Path(plot_paths[0])
    assert png.is_file() and png.stat().st_size > 100
    pdf = png.with_suffix(".pdf")
    assert pdf.is_file() and pdf.stat().st_size > 100


@pytest.mark.skipif(not HAS_RSCRIPT, reason="Rscript no instalado")
def test_r_import_template_reads_csv_tsv_rds_and_exports_latex(tmp_path: Path):
    code = qr.R_ECONOMICS_TEMPLATES["Importar datos (CSV / TSV / Excel / Stata / RDS)"]
    rc, clean, stderr, latex_blocks, plot_paths = _run_r_code(code, tmp_path)
    assert rc == 0, f"stderr:\n{stderr}"
    assert "CSV: 8 | TSV: 8 | RDS: 8" in clean
    assert len(latex_blocks) == 1
    assert r"\begin{tabular}" in latex_blocks[0]
    assert len(plot_paths) == 1


@pytest.mark.skipif(not HAS_RSCRIPT, reason="Rscript no instalado")
def test_r_auto_capture_base_plot_without_explicit_helper(tmp_path: Path):
    code = "x <- 1:10; y <- x^2; plot(x, y, main = 'Auto')\n"
    rc, _clean, stderr, _latex, plot_paths = _run_r_code(code, tmp_path)
    assert rc == 0, f"stderr:\n{stderr}"
    assert len(plot_paths) == 1
    assert Path(plot_paths[0]).name.startswith("plot_")


@pytest.mark.skipif(not HAS_RSCRIPT, reason="Rscript no instalado")
def test_r_error_returns_nonzero_exit_code(tmp_path: Path):
    rc, _clean, stderr, _latex, _plots = _run_r_code("stop('fallo controlado')", tmp_path)
    assert rc != 0
    assert "fallo controlado" in stderr
