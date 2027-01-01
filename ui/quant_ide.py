"""IDE cuantitativo ligero de ArfeX (Python, SymPy, gráficas y salida LaTeX).

Pensado para economía aplicada, optimización y ciencias cuantitativas.
Todas las dependencias científicas (sympy, numpy, matplotlib, pandas,
statsmodels) se importan bajo demanda para no penalizar el arranque de ArfeX.
"""
from __future__ import annotations

import ast
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QRect, QSize, QThread, QTimer, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QKeySequence,
    QPainter,
    QPixmap,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

# Paleta de respaldo idéntica a theme.py para permitir ejecución independiente.
_FALLBACK_THEMES = {
    "night": {
        "bg": "#111214",
        "surface": "#181A1D",
        "surface_hover": "#22252A",
        "border": "#2E3238",
        "text": "#F4F1EA",
        "text_muted": "#A8A39B",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_fg": "#D06073",
        "on_accent": "#F4F1EA",
    },
    "day": {
        "bg": "#F4F1EA",
        "surface": "#EAE5DA",
        "surface_hover": "#E0D9CB",
        "border": "#CEC5B3",
        "text": "#111214",
        "text_muted": "#57534E",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_fg": "#6E1423",
        "on_accent": "#F4F1EA",
    },
}

try:
    from theme import (
        THEMES as _ARFEX_THEMES,
        build_qss as _build_arfex_qss,
        get_theme_palette as _get_arfex_palette,
        is_dark_theme as _is_arfex_dark,
        load_icon as _load_ide_icon,
    )
except Exception:
    _ARFEX_THEMES = _FALLBACK_THEMES
    _build_arfex_qss = None

    def _get_arfex_palette(theme: str = "night") -> dict[str, str]:
        key = str(theme or "night").strip().lower()
        return dict(_ARFEX_THEMES.get(key, _ARFEX_THEMES["night"]))

    def _is_arfex_dark(theme: str) -> bool:
        return str(theme or "night").strip().lower() != "day"

    def _load_ide_icon(name: str, theme: str = "day"):
        from PySide6.QtGui import QIcon
        return QIcon()


def _resolve_ide_theme(theme: bool | str) -> tuple[str, bool, dict[str, str]]:
    if isinstance(theme, bool):
        name = "night" if theme else "day"
        dark = theme
    else:
        raw = str(theme or "night").strip().lower()
        if raw == "dark":
            name = "night"
        elif raw == "light":
            name = "day"
        elif raw in _ARFEX_THEMES:
            name = raw
        else:
            name = "night"
        dark = _is_arfex_dark(name)
    return name, dark, _get_arfex_palette(name)

OPTIONAL_PACKAGES = ("sympy", "numpy", "matplotlib", "scipy", "pandas", "statsmodels")

_PLOT_TAG_RE = re.compile(r"^\[\[ARFEX_PLOT:(.+)\]\]$")
_LATEX_TAG_RE = re.compile(r"^\[\[ARFEX_LATEX:(.+)\]\]$")

_RUNNER_PREAMBLE = r'''
import atexit as _arfex_atexit
import os as _arfex_os
import sys as _arfex_sys
from pathlib import Path as _ArfeXPath

_ARFEX_PLOT_DIR = _ArfeXPath(_arfex_os.environ.get("ARFEX_PLOT_DIR", "."))
_ARFEX_PLOT_DIR.mkdir(parents=True, exist_ok=True)
_arfex_plot_idx = 0
_arfex_saved_figs = set()

def arfex_latex(expr):
    """Emite una expresión SymPy o cadena LaTeX hacia el panel de resultados."""
    try:
        import sympy as _sp
        if isinstance(expr, _sp.Basic) or isinstance(expr, (_sp.MatrixBase, _sp.Equality)):
            s = _sp.latex(expr)
        else:
            s = str(expr)
    except Exception:
        s = str(expr)
    s_one_line = s.replace("\n", " ").strip()
    print(f"[[ARFEX_LATEX:{s_one_line}]]", flush=True)

def arfex_plot(fig=None):
    """Guarda una figura Matplotlib en PNG y la envía a la pestaña Gráficas."""
    global _arfex_plot_idx
    import matplotlib.pyplot as _plt
    target = fig if fig is not None else _plt.gcf()
    if id(target) in _arfex_saved_figs:
        return
    _arfex_plot_idx += 1
    out = _ARFEX_PLOT_DIR / f"plot_{_arfex_plot_idx:03d}.png"
    target.savefig(out, dpi=140, bbox_inches="tight")
    _arfex_saved_figs.add(id(target))
    print(f"[[ARFEX_PLOT:{out}]]", flush=True)

def _arfex_flush_plots():
    if "matplotlib.pyplot" not in _arfex_sys.modules:
        return
    import matplotlib.pyplot as _plt
    for num in _plt.get_fignums():
        fig = _plt.figure(num)
        if id(fig) not in _arfex_saved_figs and fig.get_axes():
            arfex_plot(fig)

_arfex_atexit.register(_arfex_flush_plots)
'''

ECONOMICS_TEMPLATES: dict[str, str] = {
    "Cobb-Douglas (Lagrangiano)": '''"""Maximización de utilidad Cobb-Douglas con SymPy."""
import sympy as sp

x, y, px, py, m, lam = sp.symbols("x y p_x p_y m lambda", positive=True)
alpha, beta = sp.symbols("alpha beta", positive=True)

U = x**alpha * y**beta
g = px * x + py * y - m
L = U - lam * g

focs = [sp.Eq(sp.diff(L, v), 0) for v in (x, y, lam)]
sol = sp.solve(focs, (x, y, lam), dict=True)

print("Lagrangiano:")
print("  L =", L)
arfex_latex(sp.Eq(sp.Symbol(r"\\mathcal{L}"), L))

print("\\nCondiciones de primer orden:")
for eq in focs:
    print(" ", eq)
    arfex_latex(eq)

print("\\nDemandas marshallianas:")
if sol:
    for k, val in sol[0].items():
        val_s = sp.simplify(val)
        print(f"  {k}* = {val_s}")
        arfex_latex(sp.Eq(k, val_s))
''',
    "Oferta y demanda (gráfica)": '''"""Equilibrio de mercado lineal y desplazamiento de demanda."""
import numpy as np
import matplotlib.pyplot as plt

q = np.linspace(0, 120, 300)
p_d1 = 100 - 0.8 * q
p_d2 = 120 - 0.8 * q   # expansión de demanda
p_s = 20 + 0.6 * q

q1 = (100 - 20) / (0.8 + 0.6)
p1 = 20 + 0.6 * q1
q2 = (120 - 20) / (0.8 + 0.6)
p2 = 20 + 0.6 * q2

print(f"Equilibrio inicial: Q* = {q1:.2f}, P* = {p1:.2f}")
print(f"Equilibrio final:   Q* = {q2:.2f}, P* = {p2:.2f}")
arfex_latex(rf"Q_1^* = {q1:.2f}, \\quad P_1^* = {p1:.2f}")
arfex_latex(rf"Q_2^* = {q2:.2f}, \\quad P_2^* = {p2:.2f}")

fig, ax = plt.subplots(figsize=(6.4, 4.2))
ax.plot(q, p_d1, label="Demanda D1")
ax.plot(q, p_d2, linestyle="--", label="Demanda D2")
ax.plot(q, p_s, label="Oferta S")
ax.scatter([q1, q2], [p1, p2], zorder=5)
ax.set_xlabel("Cantidad (Q)")
ax.set_ylabel("Precio (P)")
ax.set_title("Estática comparativa: desplazamiento de demanda")
ax.grid(alpha=0.25)
ax.legend()
arfex_plot(fig)
''',
    "Regresión OLS rápida": '''"""Estimación OLS con tabla LaTeX (statsmodels o respaldo NumPy)."""
import numpy as np

rng = np.random.default_rng(42)
n = 120
educ = rng.normal(12, 2.5, n)
exper = rng.uniform(0, 20, n)
log_w = 1.2 + 0.085 * educ + 0.025 * exper + rng.normal(0, 0.25, n)

try:
    import statsmodels.api as sm
    X = sm.add_constant(np.column_stack([educ, exper]))
    res = sm.OLS(log_w, X).fit()
    print(res.summary().as_text())
    arfex_latex(
        rf"\\widehat{{\\ln w}} = {res.params[0]:.3f} + {res.params[1]:.3f}\\,\\text{{educ}}"
        rf" + {res.params[2]:.3f}\\,\\text{{exper}} \\quad (R^2 = {res.rsquared:.3f})"
    )
except ImportError:
    X = np.column_stack([np.ones(n), educ, exper])
    beta, *_ = np.linalg.lstsq(X, log_w, rcond=None)
    resid = log_w - X @ beta
    r2 = 1.0 - np.sum(resid**2) / np.sum((log_w - log_w.mean())**2)
    print(f"beta = {beta}")
    print(f"R^2  = {r2:.4f}")
    arfex_latex(
        rf"\\widehat{{\\ln w}} = {beta[0]:.3f} + {beta[1]:.3f}\\,\\text{{educ}}"
        rf" + {beta[2]:.3f}\\,\\text{{exper}} \\quad (R^2 = {r2:.3f})"
    )
''',
    "Modelo IS-LM": '''"""Equilibrio macroeconómico IS-LM simbólico."""
import sympy as sp

Y, r = sp.symbols("Y r", real=True)
C0, c, I0, b, G, T, M, P, k, h = sp.symbols(
    "C_0 c I_0 b G T M P k h", positive=True
)

IS = sp.Eq(Y, C0 + c * (Y - T) + I0 - b * r + G)
LM = sp.Eq(M / P, k * Y - h * r)

sol = sp.solve((IS, LM), (Y, r), dict=True)[0]
Y_star = sp.simplify(sol[Y])
r_star = sp.simplify(sol[r])
mult_G = sp.simplify(sp.diff(Y_star, G))

print("Y* =", Y_star)
print("r* =", r_star)
print("Multiplicador dY*/dG =", mult_G)
arfex_latex(sp.Eq(sp.Symbol("Y^*"), Y_star))
arfex_latex(sp.Eq(sp.Symbol("r^*"), r_star))
arfex_latex(sp.Eq(sp.Symbol(r"\\frac{\\partial Y^*}{\\partial G}"), mult_G))
''',
}


def check_quant_deps() -> dict[str, bool]:
    """Comprueba qué paquetes científicos opcionales están disponibles."""
    return {name: (importlib.util.find_spec(name) is not None) for name in OPTIONAL_PACKAGES}


def _check_safe_symbolic_ast(expr_text: str) -> None:
    """Rechaza sintaxis no matemática (atributos, lambdas, comprehensions, etc.)."""
    cleaned = expr_text.replace("^", "**")
    tree = ast.parse(cleaned, mode="eval")
    allowed = (
        ast.Expression,
        ast.BinOp,
        ast.UnaryOp,
        ast.Call,
        ast.Name,
        ast.Constant,
        ast.Add,
        ast.Sub,
        ast.Mult,
        ast.Div,
        ast.Pow,
        ast.USub,
        ast.UAdd,
        ast.Load,
    )
    for node in ast.walk(tree):
        if not isinstance(node, allowed):
            raise ValueError(f"Expresión no permitida: {type(node).__name__}")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError("No se permiten identificadores con '__'.")


def compute_symbolic(
    mode: str,
    expr_str: str,
    vars_str: str = "",
    constraint_str: str = "",
) -> dict:
    """Evalúa operaciones simbólicas frecuentes en economía usando SymPy."""
    if not check_quant_deps()["sympy"]:
        return {
            "ok": False,
            "error": "SymPy no está instalado.\nInstala con: pip install sympy numpy matplotlib",
        }

    import sympy as sp
    from sympy.parsing.sympy_parser import (
        convert_xor,
        implicit_multiplication_application,
        parse_expr,
        standard_transformations,
    )

    expr_str = (expr_str or "").strip()
    if not expr_str:
        return {"ok": False, "error": "Introduce una expresión."}

    raw_vars = [v.strip() for v in re.split(r"[,;\s]+", (vars_str or "").strip()) if v.strip()]
    transforms = standard_transformations + (implicit_multiplication_application, convert_xor)

    safe_globals = {
        "__builtins__": {},
        "Symbol": sp.Symbol,
        "Integer": sp.Integer,
        "Float": sp.Float,
        "Rational": sp.Rational,
    }
    safe_locals = {
        "sqrt": sp.sqrt,
        "log": sp.log,
        "ln": sp.log,
        "exp": sp.exp,
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "asin": sp.asin,
        "acos": sp.acos,
        "atan": sp.atan,
        "Abs": sp.Abs,
        "abs": sp.Abs,
        "pi": sp.pi,
        "E": sp.E,
        "oo": sp.oo,
    }

    def _parse(text: str):
        t = text.strip()
        if "=" in t:
            parts = t.split("=")
            if len(parts) != 2:
                raise ValueError(f"Ecuación inválida: {t}")
            lhs_t, rhs_t = parts[0].strip(), parts[1].strip()
            _check_safe_symbolic_ast(lhs_t)
            _check_safe_symbolic_ast(rhs_t)
            return parse_expr(lhs_t, local_dict=safe_locals, global_dict=safe_globals, transformations=transforms) - \
                   parse_expr(rhs_t, local_dict=safe_locals, global_dict=safe_globals, transformations=transforms)
        _check_safe_symbolic_ast(t)
        return parse_expr(t, local_dict=safe_locals, global_dict=safe_globals, transformations=transforms)

    try:
        for v in raw_vars:
            if v.isidentifier() and v not in safe_locals:
                safe_locals[v] = sp.Symbol(v)

        if mode == "simplify":
            expr = _parse(expr_str)
            res = sp.simplify(expr)
            return {
                "ok": True,
                "text": str(res),
                "latex": sp.latex(res),
                "preview_lines": [sp.latex(res)],
            }

        if mode == "diff":
            expr = _parse(expr_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(expr.free_symbols, key=lambda s: s.name)
            if not syms:
                return {"ok": False, "error": "No se encontraron variables para derivar."}
            lines_txt = []
            lines_tex = []
            for s in syms:
                d = sp.simplify(sp.diff(expr, s))
                lines_txt.append(f"d/d{s} = {d}")
                lines_tex.append(rf"\frac{{\partial f}}{{\partial {sp.latex(s)}}} = {sp.latex(d)}")
            return {
                "ok": True,
                "text": "\n".join(lines_txt),
                "latex": " \\\\\n".join(lines_tex),
                "preview_lines": lines_tex,
            }

        if mode == "hessian":
            expr = _parse(expr_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(expr.free_symbols, key=lambda s: s.name)
            if not syms:
                return {"ok": False, "error": "Especifica variables (ej. x, y)."}
            H = sp.hessian(expr, syms)
            det_h = sp.simplify(H.det())
            txt = f"Variables: {syms}\nHessiana:\n{sp.pretty(H)}\n\ndet(H) = {det_h}"
            tex = rf"H = {sp.latex(H)} \\ \det(H) = {sp.latex(det_h)}"
            return {
                "ok": True,
                "text": txt,
                "latex": tex,
                "preview_lines": [rf"\det(H) = {sp.latex(det_h)}"],
            }

        if mode == "lagrangian":
            if not (constraint_str or "").strip():
                return {"ok": False, "error": "Escribe la restricción g(x, y) = 0 (ej. px*x + py*y - m)."}
            obj = _parse(expr_str)
            cons = _parse(constraint_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(obj.free_symbols, key=lambda s: s.name)
            lam = sp.Symbol("lambda")
            L = obj - lam * cons
            unknowns = syms + [lam]
            focs = [sp.simplify(sp.diff(L, u)) for u in unknowns]
            txt_parts = [f"L = {L}", "", "CPO:"]
            preview_lines = [rf"\mathcal{{L}} = {sp.latex(L)}"]
            latex_parts = [rf"\mathcal{{L}} = {sp.latex(L)}"]
            for u, f_u in zip(unknowns, focs):
                txt_parts.append(f"  dL/d{u} = {f_u} = 0")
                eq_tex = rf"\frac{{\partial \mathcal{{L}}}}{{\partial {sp.latex(u)}}} = {sp.latex(f_u)} = 0"
                preview_lines.append(eq_tex)
                latex_parts.append(eq_tex)
            try:
                sols = sp.solve(focs, unknowns, dict=True)
            except Exception:
                sols = []
            if sols:
                txt_parts.append("\nSolución simbólica:")
                for idx, sdict in enumerate(sols[:3], 1):
                    txt_parts.append(f"  Caso {idx}:")
                    for k, val in sdict.items():
                        sv = sp.simplify(val)
                        txt_parts.append(f"    {k}* = {sv}")
                        sol_tex = rf"{sp.latex(k)}^* = {sp.latex(sv)}"
                        preview_lines.append(sol_tex)
                        latex_parts.append(sol_tex)
            else:
                txt_parts.append("\n(No se encontró solución cerrada automática; simplifica o define parámetros.)")
            return {
                "ok": True,
                "text": "\n".join(txt_parts),
                "latex": " \\\\\n".join(latex_parts),
                "preview_lines": preview_lines[:6],
            }

        if mode == "solve":
            eq_chunks = [c.strip() for c in re.split(r"[;\n]+", expr_str) if c.strip()]
            eqs = [_parse(c) for c in eq_chunks]
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(
                set().union(*(e.free_symbols for e in eqs)), key=lambda s: s.name
            )
            if not syms:
                return {"ok": False, "error": "Indica al menos una incógnita."}
            sol = sp.solve(eqs if len(eqs) > 1 else eqs[0], syms if len(syms) > 1 else syms[0], dict=True)
            if not sol:
                return {"ok": True, "text": "Sin solución simbólica encontrada.", "latex": "", "preview_lines": []}
            txt_lines = []
            tex_lines = []
            for idx, item in enumerate(sol[:5], 1):
                if len(sol) > 1:
                    txt_lines.append(f"Solución {idx}:")
                for k, val in item.items():
                    sv = sp.simplify(val)
                    txt_lines.append(f"  {k} = {sv}")
                    tex_lines.append(rf"{sp.latex(k)} = {sp.latex(sv)}")
            return {
                "ok": True,
                "text": "\n".join(txt_lines),
                "latex": " \\\\\n".join(tex_lines),
                "preview_lines": tex_lines[:6],
            }

        if mode == "integrate":
            expr = _parse(expr_str)
            if not raw_vars:
                syms = sorted(expr.free_symbols, key=lambda s: s.name)
                if not syms:
                    return {"ok": False, "error": "Indica la variable de integración (ej. x o x, 0, 1)."}
                var = syms[0]
                res = sp.integrate(expr, var)
                tex = rf"\int {sp.latex(expr)}\,d{sp.latex(var)} = {sp.latex(res)} + C"
            elif len(raw_vars) >= 3:
                var = sp.Symbol(raw_vars[0])
                a = _parse(raw_vars[1])
                b = _parse(raw_vars[2])
                res = sp.simplify(sp.integrate(expr, (var, a, b)))
                tex = rf"\int_{{{sp.latex(a)}}}^{{{sp.latex(b)}}} {sp.latex(expr)}\,d{sp.latex(var)} = {sp.latex(res)}"
            else:
                var = sp.Symbol(raw_vars[0])
                res = sp.integrate(expr, var)
                tex = rf"\int {sp.latex(expr)}\,d{sp.latex(var)} = {sp.latex(res)} + C"
            return {
                "ok": True,
                "text": str(res),
                "latex": tex,
                "preview_lines": [tex],
            }

        if mode == "series":
            expr = _parse(expr_str)
            var = sp.Symbol(raw_vars[0]) if raw_vars else (
                sorted(expr.free_symbols, key=lambda s: s.name)[0]
                if expr.free_symbols else sp.Symbol("x")
            )
            pt = _parse(raw_vars[1]) if len(raw_vars) >= 2 else sp.Integer(0)
            order = int(raw_vars[2]) if len(raw_vars) >= 3 else 4
            order = max(1, min(12, order))
            res = sp.series(expr, var, pt, order)
            tex = sp.latex(res)
            return {
                "ok": True,
                "text": str(res),
                "latex": tex,
                "preview_lines": [tex],
            }

        return {"ok": False, "error": f"Modo no soportado: {mode}"}
    except Exception as ex:
        return {"ok": False, "error": str(ex)}


def render_latex_to_png(
    latex_lines: list[str],
    dark: bool = True,
    dpi: int = 150,
    *,
    theme: str | None = None,
) -> bytes | None:
    """Renderiza líneas LaTeX simples vía matplotlib mathtext sin QWebEngine."""
    if not latex_lines or not check_quant_deps()["matplotlib"]:
        return None
    try:
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.figure import Figure

        _, _, pal = _resolve_ide_theme(theme if theme is not None else dark)
        fg = pal["text"]
        bg = pal["surface"]

        n = len(latex_lines)
        fig = Figure(figsize=(6.0, max(1.0, 0.58 * n)), dpi=dpi, facecolor=bg)
        FigureCanvasAgg(fig)
        ax = fig.add_axes([0.02, 0.02, 0.96, 0.96])
        ax.set_facecolor(bg)
        ax.axis("off")

        for idx, raw in enumerate(latex_lines):
            clean = raw.strip().strip("$").replace(r"\displaystyle", "").strip()
            y = 1.0 - (idx + 0.5) / n
            ax.text(
                0.02,
                y,
                f"${clean}$",
                color=fg,
                fontsize=12,
                va="center",
                ha="left",
                transform=ax.transAxes,
            )

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, facecolor=bg, bbox_inches="tight", pad_inches=0.14)
        return buf.getvalue()
    except Exception:
        return None


class PythonHighlighter(QSyntaxHighlighter):
    """Resaltado de sintaxis Python ligero y adaptado al tema activo de ArfeX."""

    def __init__(self, document, dark: bool = True, *, theme: str | None = None):
        super().__init__(document)
        self._rules: list[tuple[re.Pattern, QTextCharFormat]] = []
        self._theme_name = ""
        self._dark = bool(dark)
        self._palette_sig: tuple[str, ...] = ()
        self.set_theme(theme if theme is not None else dark)

    def set_dark(self, dark: bool | str):
        self.set_theme(dark)

    def set_theme(self, theme: bool | str):
        theme_name, dark, pal = _resolve_ide_theme(theme)
        if theme_name == "night":
            kw_col = pal.get("accent_fg", "#D06073")
            bi_col = "#8AB4F8"
            st_col = "#A7D49B"
            cm_col = "#7C8087"
            nm_col = "#E6B873"
        elif dark:
            kw_col = pal.get("accent_fg", "#D06073")
            bi_col = "#8AB4F8"
            st_col = "#A7D49B"
            cm_col = pal.get("text_muted", "#7C8087")
            nm_col = "#E6B873"
        else:
            kw_col = pal.get("accent_fg", "#6E1423")
            bi_col = "#1D4ED8"
            st_col = "#166534"
            cm_col = "#6B7280" if theme_name == "day" else pal.get("text_muted", "#6B7280")
            nm_col = "#9A3412"

        sig = (theme_name, pal["bg"], pal["text"], kw_col, cm_col)
        if sig == self._palette_sig and self._rules:
            return
        self._theme_name = theme_name
        self._dark = dark
        self._palette_sig = sig

        def _fmt(color: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
            f = QTextCharFormat()
            f.setForeground(QColor(color))
            if bold:
                f.setFontWeight(QFont.Weight.Bold)
            if italic:
                f.setFontItalic(True)
            return f

        kws = (
            r"\b(?:and|as|assert|break|class|continue|def|del|elif|else|except|"
            r"False|finally|for|from|global|if|import|in|is|lambda|None|nonlocal|"
            r"not|or|pass|raise|return|True|try|while|with|yield)\b"
        )
        builtins = (
            r"\b(?:abs|dict|enumerate|float|int|len|list|max|min|print|range|"
            r"round|set|sorted|str|sum|tuple|zip|arfex_latex|arfex_plot)\b"
        )
        self._rules = [
            (re.compile(kws), _fmt(kw_col, bold=True)),
            (re.compile(builtins), _fmt(bi_col)),
            (re.compile(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b"), _fmt(nm_col)),
            (re.compile(r'r?(?:"[^"\\]*(?:\\.[^"\\]*)*"|\'[^\'\\]*(?:\\.[^\'\\]*)*\')'), _fmt(st_col)),
            (re.compile(r"#[^\n]*"), _fmt(cm_col, italic=True)),
        ]
        self.rehighlight()

    def highlightBlock(self, text: str):
        for pat, fmt in self._rules:
            for m in pat.finditer(text):
                self.setFormat(m.start(), m.end() - m.start(), fmt)


class _LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self._editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self._editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self._editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    runRequested = Signal()

    def __init__(self, dark: bool = True, parent=None, *, theme: str | None = None):
        super().__init__(parent)
        self._theme_name, self._dark, self._theme_pal = _resolve_ide_theme(
            theme if theme is not None else dark
        )
        self._gutter = _LineNumberArea(self)

        font = QFont("JetBrains Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(11)
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        self._highlighter = PythonHighlighter(self.document(), dark=self._dark, theme=self._theme_name)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_gutter_width(0)
        self._highlight_current_line()

    def set_dark(self, dark: bool | str):
        self.set_theme(dark)

    def set_theme(self, theme: bool | str):
        self._theme_name, self._dark, self._theme_pal = _resolve_ide_theme(theme)
        self._highlighter.set_theme(self._theme_name)
        self._highlight_current_line()
        self._gutter.update()

    def line_number_area_width(self) -> int:
        digits = max(2, len(str(max(1, self.blockCount()))))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self, _count: int):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def _update_gutter(self, rect: QRect, dy: int):
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def _highlight_current_line(self):
        if self.isReadOnly():
            self.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        pal = self._theme_pal
        sel.format.setBackground(QColor(pal["surface_hover"]))
        sel.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        sel.cursor = self.textCursor()
        sel.cursor.clearSelection()
        self.setExtraSelections([sel])

    def line_number_area_paint_event(self, event):
        pal = self._theme_pal
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(pal["bg"]))
        painter.setPen(QColor(pal["text_muted"]))

        block = self.firstVisibleBlock()
        block_num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        w = self._gutter.width() - 6
        fh = self.fontMetrics().height()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(0, top, w, fh, Qt.AlignmentFlag.AlignRight, str(block_num + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            block_num += 1

    def keyPressEvent(self, event):
        mods = event.modifiers()
        key = event.key()
        if key == Qt.Key.Key_F5 or (
            key in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and (mods & Qt.KeyboardModifier.ControlModifier)
        ):
            self.runRequested.emit()
            return
        if key == Qt.Key.Key_Tab and not (mods & Qt.KeyboardModifier.ControlModifier):
            self.insertPlainText("    ")
            return
        super().keyPressEvent(event)


_ARFEX_PDF_COMPANION_HOOK = r"""
def _arfex_install_pdf_companion():
    import os as _os
    from pathlib import Path as _Path
    _plot_dir_raw = _os.environ.get("ARFEX_PLOT_DIR", "")
    if not _plot_dir_raw:
        return
    try:
        _plot_dir = _Path(_plot_dir_raw).resolve()
        from matplotlib.figure import Figure as _Figure
    except Exception:
        return
    if getattr(_Figure.savefig, "_arfex_pdf_wrapped", False):
        return
    _orig_savefig = _Figure.savefig
    _state = {"busy": False}

    def _wrapped_savefig(self, fname, *args, **kwargs):
        res = _orig_savefig(self, fname, *args, **kwargs)
        if _state["busy"] or not isinstance(fname, (str, _os.PathLike)):
            return res
        try:
            _out = _Path(fname).expanduser()
            if not _out.is_absolute():
                _out = (_Path.cwd() / _out).resolve()
            else:
                _out = _out.resolve()
            if _out.parent == _plot_dir and _out.suffix.lower() == ".png":
                _pdf = _out.with_suffix(".pdf")
                if _pdf.exists():
                    try:
                        _pdf.unlink()
                    except OSError:
                        pass
                _pdf_kw = {"format": "pdf"}
                for _k in ("bbox_inches", "pad_inches", "facecolor", "edgecolor", "transparent"):
                    if _k in kwargs:
                        _pdf_kw[_k] = kwargs[_k]
                _state["busy"] = True
                try:
                    _orig_savefig(self, str(_pdf), **_pdf_kw)
                finally:
                    _state["busy"] = False
        except Exception:
            pass
        return res

    _wrapped_savefig._arfex_pdf_wrapped = True
    _Figure.savefig = _wrapped_savefig

_arfex_install_pdf_companion()
del _arfex_install_pdf_companion
"""


def _resolve_script_python() -> tuple[str | None, str | None]:  # [arfex-env-phase2]
    """Resuelve el intérprete Python para ScriptWorker usando env_manager."""
    try:
        import env_manager as _em  # noqa: PLC0415
    except ImportError:
        if getattr(sys, "frozen", False):
            return None, "No se pudo cargar env_manager para resolver Python."
        return sys.executable, None
    cfg = _em.load_config()
    py_exe = _em.resolve_quant_python(cfg)
    if not py_exe:
        return None, _em.diagnose_capability("quant_python", cfg)
    return py_exe, None


_ACTIVE_QUANT_WORKERS: set = set()  # [arfex-hardening-4c]
_QUANT_QUIT_HOOK_INSTALLED = False


def _ensure_quant_quit_hook() -> None:
    global _QUANT_QUIT_HOOK_INSTALLED
    if _QUANT_QUIT_HOOK_INSTALLED:
        return
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            def _wait_all_quant() -> None:
                for _w in list(_ACTIVE_QUANT_WORKERS):
                    try:
                        if _w.isRunning():
                            _w.wait(3000)
                    except RuntimeError:
                        pass
            app.aboutToQuit.connect(_wait_all_quant)
            _QUANT_QUIT_HOOK_INSTALLED = True
    except Exception:
        pass


def _retire_quant_worker(worker, plot_dir: str | None = None) -> None:
    _ensure_quant_quit_hook()
    _ACTIVE_QUANT_WORKERS.add(worker)

    def _cleanup() -> None:
        _ACTIVE_QUANT_WORKERS.discard(worker)
        if plot_dir:
            shutil.rmtree(plot_dir, ignore_errors=True)
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    try:
        worker.finished.connect(_cleanup)
        if not worker.isRunning():
            _cleanup()
    except RuntimeError:
        _cleanup()


class ScriptWorker(QThread):
    finished_run = Signal(dict)

    def __init__(
        self,
        code: str,
        plot_dir: str,
        cwd: str | None = None,
        timeout: float = 20.0,
        parent=None,
        python_exe: str | None = None,
    ):
        super().__init__(parent)
        self._code = code
        self._plot_dir = plot_dir
        self._cwd = cwd
        self._timeout = timeout
        self._python_exe = python_exe
        import threading as _threading
        self._proc: subprocess.Popen | None = None
        self._cancelled = False
        self._proc_lock = _threading.Lock()

    def cancel(self):
        import signal as _signal
        with self._proc_lock:
            self._cancelled = True
            proc = self._proc
        if proc is not None and proc.poll() is None:
            pid = getattr(proc, "pid", None)
            use_pg = (sys.platform != "win32" and isinstance(pid, int) and hasattr(os, "killpg"))
            try:
                if use_pg and os.getpgid(pid) == pid:
                    os.killpg(pid, _signal.SIGTERM)
                else:
                    proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    if use_pg and os.getpgid(pid) == pid:
                        os.killpg(pid, _signal.SIGKILL)
                    else:
                        proc.kill()
                except Exception:
                    pass

    def run(self):
        t0 = time.perf_counter()
        if self._python_exe:
            py_exe, py_err = self._python_exe, None
        else:
            py_exe, py_err = _resolve_script_python()
        if not py_exe:
            self.finished_run.emit({
                "ok": False,
                "cancelled": False,
                "timed_out": False,
                "returncode": -1,
                "stdout": "",
                "stderr": py_err or "El motor cuantitativo Python está deshabilitado o no disponible.",
                "latex_blocks": [],
                "plot_paths": [],
                "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
            })
            return
        if self._cancelled:
            self.finished_run.emit({
                "ok": False,
                "cancelled": True,
                "timed_out": False,
                "returncode": -1,
                "stdout": "",
                "stderr": "",
                "latex_blocks": [],
                "plot_paths": [],
                "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
            })
            return
        script_path = Path(self._plot_dir) / "_arfex_run.py"
        script_path.write_text(
            _RUNNER_PREAMBLE + "\n\n" + _ARFEX_PDF_COMPANION_HOOK + "\n\n" + self._code + "\n",
            encoding="utf-8",
        )

        env = os.environ.copy()
        env["MPLBACKEND"] = "Agg"
        env["PYTHONIOENCODING"] = "utf-8"
        env["ARFEX_PLOT_DIR"] = self._plot_dir

        run_cwd = self._cwd if (self._cwd and Path(self._cwd).is_dir()) else self._plot_dir
        timed_out = False
        stdout_raw = ""
        stderr_raw = ""
        returncode = -1

        try:
            import signal as _signal
            extra_kw = {"start_new_session": True} if sys.platform != "win32" else {}
            with self._proc_lock:
                if self._cancelled:
                    self.finished_run.emit({
                        "ok": False,
                        "cancelled": True,
                        "timed_out": False,
                        "returncode": -1,
                        "stdout": "",
                        "stderr": "",
                        "latex_blocks": [],
                        "plot_paths": [],
                        "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
                    })
                    return
                proc = subprocess.Popen(
                    [py_exe, str(script_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=run_cwd,
                    env=env,
                    **extra_kw,
                )
                self._proc = proc
            try:
                stdout_raw, stderr_raw = proc.communicate(timeout=self._timeout)
                returncode = proc.returncode
            except subprocess.TimeoutExpired:
                timed_out = True
                pid = getattr(proc, "pid", None)
                try:
                    if sys.platform != "win32" and isinstance(pid, int) and hasattr(os, "killpg") and os.getpgid(pid) == pid:
                        os.killpg(pid, _signal.SIGKILL)
                    else:
                        proc.kill()
                except OSError:
                    proc.kill()
                stdout_raw, stderr_raw = proc.communicate()
        except Exception as ex:
            stderr_raw = str(ex)
        finally:
            self._proc = None

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        clean_out: list[str] = []
        latex_blocks: list[str] = []
        plot_paths: list[str] = []

        for line in stdout_raw.splitlines():
            mp = _PLOT_TAG_RE.match(line.strip())
            if mp:
                p = mp.group(1).strip()
                if Path(p).is_file():
                    plot_paths.append(p)
                continue
            ml = _LATEX_TAG_RE.match(line.strip())
            if ml:
                latex_blocks.append(ml.group(1).strip())
                continue
            clean_out.append(line)

        self.finished_run.emit({
            "ok": (returncode == 0 and not timed_out and not self._cancelled),
            "cancelled": self._cancelled,
            "timed_out": timed_out,
            "returncode": returncode,
            "stdout": "\n".join(clean_out),
            "stderr": stderr_raw.strip(),
            "latex_blocks": latex_blocks,
            "plot_paths": plot_paths,
            "elapsed_ms": elapsed_ms,
        })


from PySide6.QtWidgets import QDialog
import export_proyecto as ep
from ui.export_dialogs import ExportFigureDialog, ExportTableDialog, extract_table_snippet


class QuantIdeWindow(QMainWindow):
    """Ventana independiente para código Python/SymPy, gráficas y LaTeX."""

    def __init__(
        self,
        path: str | Path | None = None,
        dark: bool = True,
        parent=None,
        on_insert_tex: Callable[[str], None] | None = None,
        project_dir: str | Path | None = None,
        on_asset_saved: Callable[[Path], None] | None = None,
        *,
        theme: str | None = None,
    ):
        super().__init__(parent)
        self._theme_name, self._dark, _ = _resolve_ide_theme(
            theme if theme is not None else dark
        )
        self._theme = self._theme_name
        self._themed_icons: list[tuple[object, str]] = []
        self._themed_combo_icons: list[tuple[object, int, str]] = []
        self._themed_tab_icons: list[tuple[object, str]] = []
        self._last_sym_preview_lines: list[str] = []
        self._file_path: Path | None = None
        self._dirty = False
        self._worker: ScriptWorker | None = None
        self._on_insert_tex = on_insert_tex
        self._project_dir: Path | None = (
            Path(project_dir).expanduser().resolve() if project_dir else None
        )
        self._on_asset_saved = on_asset_saved
        self._plot_dir = tempfile.mkdtemp(prefix="arfex_ide_")
        self._plot_paths: list[str] = []
        self._plot_idx = 0
        self._doc_title = ""
        self._doc_bibkey = ""
        self._doc_page: int | None = None
        self._last_sym_latex = ""

        self.resize(1120, 720)
        self._build_ui()
        self.set_theme(self._theme_name)

        if path is not None and Path(path).is_file():
            self.load_path(path)
        else:
            self.editor.setPlainText(next(iter(ECONOMICS_TEMPLATES.values())))
            self._set_dirty(False)

        self._update_title()
        self._refresh_deps_notice()

    def _build_ui(self):
        tb = self._tb = QToolBar("IDE cuantitativo")
        tb.setMovable(False)
        tb.setFloatable(False)
        self.addToolBar(tb)

        from PySide6.QtCore import QSize as _IdeQSize
        from theme import load_icon as _load_ide_icon
        _ide_theme = getattr(self, "_theme", None) or getattr(getattr(self.parent(), "library", None), "_theme", None) or ("night" if self.palette().color(self.backgroundRole()).lightness() < 128 else "day")
        act_new = QAction("Nuevo", self)
        act_new.setIcon(_load_ide_icon("file-plus.svg", _ide_theme))
        self._themed_icons.append((act_new, "file-plus.svg"))
        act_new.setShortcut(QKeySequence.StandardKey.New)
        act_new.triggered.connect(self._new_file)
        tb.addAction(act_new)

        act_open = QAction("Abrir…", self)
        act_open.setIcon(_load_ide_icon("folder-open.svg", _ide_theme))
        self._themed_icons.append((act_open, "folder-open.svg"))
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self._open_dialog)
        tb.addAction(act_open)

        act_save = self._act_save = QAction("Guardar", self)
        act_save.setIcon(_load_ide_icon("save.svg", _ide_theme))
        self._themed_icons.append((act_save, "save.svg"))
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        act_save.triggered.connect(lambda: self._save_file(save_as=False))
        tb.addAction(act_save)

        tb.addSeparator()

        self.tpl_combo = QComboBox()
        self.tpl_combo.addItem("Plantillas economía…", "")
        self.tpl_combo.setItemIcon(0, _load_ide_icon("templates.svg", _ide_theme))
        self._themed_combo_icons.append((self.tpl_combo, 0, "templates.svg"))
        for name in ECONOMICS_TEMPLATES:
            self.tpl_combo.addItem(name, name)
        self.tpl_combo.currentIndexChanged.connect(self._apply_template)
        tb.addWidget(self.tpl_combo)

        tb.addSeparator()

        self.act_run = QAction("Ejecutar (F5)", self)
        self.act_run.setIcon(_load_ide_icon("play.svg", _ide_theme))
        self._themed_icons.append((self.act_run, "play.svg"))
        self.act_run.triggered.connect(self.run_script)
        tb.addAction(self.act_run)

        self.act_stop = QAction("Detener", self)
        self.act_stop.setIcon(_load_ide_icon("square.svg", _ide_theme))
        self._themed_icons.append((self.act_stop, "square.svg"))
        self.act_stop.setEnabled(False)
        self.act_stop.triggered.connect(self.stop_script)
        tb.addAction(self.act_stop)

        self.ctx_lbl = QLabel("")
        self.ctx_lbl.setContentsMargins(12, 0, 8, 0)
        tb.addWidget(self.ctx_lbl)

        from PySide6.QtCore import Qt as _Qt  # noqa: PLC0415
        from PySide6.QtWidgets import QMenu as _QMenu, QToolButton as _QToolButton  # noqa: PLC0415
        self._act_guide = QAction("Guía de botones…", self)
        self._act_guide.setShortcut(QKeySequence("F1"))
        self._act_guide.setShortcutContext(_Qt.ShortcutContext.WindowShortcut)
        self._act_guide.triggered.connect(self.open_button_guide)
        self.addAction(self._act_guide)
        _act_ide_tour = QAction("Tutorial del IDE", self)
        _act_ide_tour.triggered.connect(self.start_ide_tour)
        self._btn_help = _QToolButton(tb)
        self._btn_help.setText("?")
        self._btn_help.setToolTip("Tutorial del IDE y guía de botones (F1)")
        self._btn_help.setPopupMode(_QToolButton.ToolButtonPopupMode.InstantPopup)
        from PySide6.QtCore import QSize as _IdeHelpQSize, Qt as _IdeHelpQt
        from theme import load_icon as _load_ide_help_icon
        _ih_theme = getattr(self, "_theme", None) or getattr(getattr(self.parent(), "library", None), "_theme", None) or ("night" if self.palette().color(self.backgroundRole()).lightness() < 128 else "day")
        self._btn_help.setToolButtonStyle(_IdeHelpQt.ToolButtonStyle.ToolButtonIconOnly)
        self._btn_help.setIconSize(_IdeHelpQSize(16, 16))
        self._btn_help.setIcon(_load_ide_help_icon("help-circle.svg", _ih_theme))
        self._themed_icons.append((self._btn_help, "help-circle.svg"))
        _help_menu = _QMenu(self._btn_help)
        _help_menu.addAction(_act_ide_tour)
        _help_menu.addAction(self._act_guide)
        self._btn_help.setMenu(_help_menu)
        tb.addSeparator()
        tb.addWidget(self._btn_help)

        self.editor = CodeEditor(dark=self._dark, theme=self._theme_name)
        self.editor.textChanged.connect(lambda: self._set_dirty(True))
        self.editor.runRequested.connect(self.run_script)

        # Panel derecho con pestañas
        self.tabs = QTabWidget()

        # 1. Consola
        console_w = QWidget()
        c_lay = QVBoxLayout(console_w)
        c_lay.setContentsMargins(8, 8, 8, 8)
        self.deps_lbl = QLabel("")
        self.deps_lbl.setWordWrap(True)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        mono = QFont("JetBrains Mono")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self.console.setFont(mono)
        self.run_meta_lbl = QLabel("Listo.")
        self.b_table_export = QPushButton("Tabla → proyecto…")
        self.b_table_export.setIconSize(_IdeQSize(15, 15))
        self.b_table_export.setIcon(_load_ide_icon("table-export.svg", _ide_theme))
        self._themed_icons.append((self.b_table_export, "table-export.svg"))
        self.b_table_export.setToolTip(
            "Convierte la selección o salida (CSV/TSV/tabular) en tablas/<nombre>.tex"
        )
        self.b_table_export.clicked.connect(self._export_table_to_project)
        c_foot = QHBoxLayout()
        c_foot.addWidget(self.run_meta_lbl, 1)
        c_foot.addWidget(self.b_table_export)
        c_lay.addWidget(self.deps_lbl)
        c_lay.addWidget(self.console, 1)
        c_lay.addLayout(c_foot)
        self.tabs.addTab(console_w, "Consola")
        self.tabs.setIconSize(_IdeQSize(15, 15))
        self.tabs.setTabIcon(self.tabs.indexOf(console_w), _load_ide_icon("console.svg", _ide_theme))
        self._themed_tab_icons.append((console_w, "console.svg"))

        # 2. Simbólico (SymPy)
        sym_w = QWidget()
        s_lay = QVBoxLayout(sym_w)
        s_lay.setContentsMargins(10, 10, 10, 10)
        form = QFormLayout()
        self.sym_mode = QComboBox()
        self.sym_mode.addItem("Derivadas / Gradiente", "diff")
        self.sym_mode.addItem("Lagrangiano (CPO)", "lagrangian")
        self.sym_mode.addItem("Matriz Hessiana", "hessian")
        self.sym_mode.addItem("Resolver ecuación / sistema", "solve")
        self.sym_mode.addItem("Integral", "integrate")
        self.sym_mode.addItem("Simplificar", "simplify")
        self.sym_mode.addItem("Serie de Taylor", "series")
        self.sym_mode.currentIndexChanged.connect(self._update_sym_placeholders)

        self.sym_expr = QLineEdit("x^a * y^(1-a)")
        self.sym_vars = QLineEdit("x, y")
        self.sym_cons = QLineEdit("px*x + py*y - m")
        form.addRow("Operación:", self.sym_mode)
        form.addRow("Expresión f:", self.sym_expr)
        form.addRow("Variables:", self.sym_vars)
        form.addRow("Restricción g=0:", self.sym_cons)

        sym_btns = QHBoxLayout()
        b_calc = QPushButton("Calcular")
        b_calc.clicked.connect(self.run_symbolic)
        b_copy_tex = QPushButton("Copiar LaTeX")
        b_copy_tex.clicked.connect(lambda: self._copy_tex(self._last_sym_latex))
        b_ins_tex = QPushButton("Insertar en editor")
        b_ins_tex.clicked.connect(lambda: self._send_tex(self._last_sym_latex))
        sym_btns.addWidget(b_calc)
        sym_btns.addWidget(b_copy_tex)
        sym_btns.addWidget(b_ins_tex)

        self.sym_preview = QLabel("Vista previa de fórmulas (requiere matplotlib).")
        self.sym_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sym_preview.setMinimumHeight(88)
        self.sym_out = QPlainTextEdit()
        self.sym_out.setReadOnly(True)
        self.sym_out.setFont(mono)

        s_lay.addLayout(form)
        s_lay.addLayout(sym_btns)
        s_lay.addWidget(self.sym_preview)
        s_lay.addWidget(self.sym_out, 1)
        self.tabs.addTab(sym_w, "Simbólico")
        self.tabs.setTabIcon(self.tabs.indexOf(sym_w), _load_ide_icon("symbolic.svg", _ide_theme))
        self._themed_tab_icons.append((sym_w, "symbolic.svg"))

        # 3. Gráficas
        plot_w = QWidget()
        p_lay = QVBoxLayout(plot_w)
        p_lay.setContentsMargins(8, 8, 8, 8)
        p_bar = QHBoxLayout()
        self.b_plot_prev = QPushButton("Anterior")
        self.b_plot_next = QPushButton("Siguiente")
        self.plot_info_lbl = QLabel("Sin gráficas todavía.")
        self.b_plot_save = QPushButton("Guardar PNG…")
        self.b_plot_save.setIconSize(_IdeQSize(15, 15))
        self.b_plot_save.setIcon(_load_ide_icon("save.svg", _ide_theme))
        self._themed_icons.append((self.b_plot_save, "save.svg"))
        self.b_plot_export = QPushButton("Enviar al proyecto…")
        self.b_plot_export.setToolTip(
            r"Guarda la gráfica en <proyecto>/figuras/ (.pdf vectorial o .png) y genera \begin{figure}"
        )
        self.b_plot_export.setEnabled(False)
        self.b_plot_prev.clicked.connect(lambda: self._step_plot(-1))
        self.b_plot_next.clicked.connect(lambda: self._step_plot(+1))
        self.b_plot_save.clicked.connect(self._save_current_plot)
        self.b_plot_export.clicked.connect(self._export_current_plot_to_project)
        p_bar.addWidget(self.b_plot_prev)
        p_bar.addWidget(self.b_plot_next)
        p_bar.addWidget(self.plot_info_lbl, 1)
        p_bar.addWidget(self.b_plot_save)
        p_bar.addWidget(self.b_plot_export)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.plot_canvas = QLabel("Ejecuta un script con matplotlib o arfex_plot(fig).")
        self.plot_canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll.setWidget(self.plot_canvas)

        p_lay.addLayout(p_bar)
        p_lay.addWidget(scroll, 1)
        self.tabs.addTab(plot_w, "Gráficas")
        self.tabs.setTabIcon(self.tabs.indexOf(plot_w), _load_ide_icon("chart.svg", _ide_theme))
        self._themed_tab_icons.append((plot_w, "chart.svg"))

        # 4. LaTeX acumulado
        tex_w = QWidget()
        t_lay = QVBoxLayout(tex_w)
        t_lay.setContentsMargins(8, 8, 8, 8)
        self.tex_out = QPlainTextEdit()
        self.tex_out.setReadOnly(True)
        self.tex_out.setFont(mono)
        t_btns = QHBoxLayout()
        b_t_copy = QPushButton("Copiar todo")
        b_t_ins = QPushButton("Insertar en editor .tex")
        b_t_clear = QPushButton("Limpiar")
        b_t_copy.clicked.connect(lambda: self._copy_tex(self.tex_out.toPlainText()))
        b_t_ins.clicked.connect(lambda: self._send_tex(self.tex_out.toPlainText()))
        b_t_clear.clicked.connect(self.tex_out.clear)
        t_btns.addWidget(b_t_copy)
        t_btns.addWidget(b_t_ins)
        t_btns.addStretch(1)
        t_btns.addWidget(b_t_clear)
        t_lay.addWidget(self.tex_out, 1)
        t_lay.addLayout(t_btns)
        self.tabs.addTab(tex_w, "LaTeX")
        self.tikz_panel = None
        try:
            from ui.tikz_panel import TikzEconomyPanel
            self.tikz_panel = TikzEconomyPanel(parent=self)
            self.tikz_panel.insert_requested.connect(self._on_insert_tikz)
            self.tabs.addTab(self.tikz_panel, "Macros TikZ")
            self.tabs.setTabIcon(self.tabs.indexOf(self.tikz_panel), _load_ide_icon("tikz.svg", _ide_theme))
            self._themed_tab_icons.append((self.tikz_panel, "tikz.svg"))
            self._sync_tikz_theme()
            self._tikz_combo_seen = getattr(self.tikz_panel, "_arfex_theme_combo", None) is not None
            if hasattr(self.tikz_panel, "_macro_combo"):
                self.tikz_panel._macro_combo.currentIndexChanged.connect(self._on_tikz_macro_changed)
        except Exception as _tikz_ex:
            from PySide6.QtWidgets import QLabel as _TikzQLabel
            _tikz_err = _TikzQLabel(f"No se pudo cargar Macros TikZ:\n{_tikz_ex}")
            _tikz_err.setWordWrap(True)
            self.tabs.addTab(_tikz_err, "Macros TikZ")
            self.tabs.setTabIcon(self.tabs.indexOf(_tikz_err), _load_ide_icon("tikz.svg", _ide_theme))
            self._themed_tab_icons.append((_tikz_err, "tikz.svg"))

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.editor)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 5)
        self.setCentralWidget(split)
        self._update_sym_placeholders()

    def _refresh_deps_notice(self):
        deps = check_quant_deps()
        missing = [k for k, ok in deps.items() if not ok]
        if missing:
            self.deps_lbl.setText(
                f"Paquetes opcionales ausentes: {', '.join(missing)} "
                f"(pip install {' '.join(missing)})"
            )
            self.deps_lbl.setVisible(True)
        else:
            self.deps_lbl.setVisible(False)

    def _update_sym_placeholders(self):
        mode = self.sym_mode.currentData()
        self.sym_cons.setEnabled(mode == "lagrangian")
        if mode == "integrate":
            self.sym_vars.setPlaceholderText("x  o  x, 0, 1")
        elif mode == "series":
            self.sym_vars.setPlaceholderText("x, 0, 4")
        elif mode == "solve":
            self.sym_expr.setPlaceholderText("Separa ecuaciones con ';'  (ej. x + y = 10; x - y = 2)")
        else:
            self.sym_expr.setPlaceholderText("Ej. x^a * y^(1-a) o p*q - c*q^2")
            self.sym_vars.setPlaceholderText("Ej. x, y")

    def _refresh_icons(self, theme_name: str) -> None:
        for target, icon_name in getattr(self, "_themed_icons", ()):
            target.setIcon(_load_ide_icon(icon_name, theme_name))
        for combo, idx, icon_name in getattr(self, "_themed_combo_icons", ()):
            combo.setItemIcon(idx, _load_ide_icon(icon_name, theme_name))
        for widget, icon_name in getattr(self, "_themed_tab_icons", ()):
            idx = self.tabs.indexOf(widget)
            if idx >= 0:
                self.tabs.setTabIcon(idx, _load_ide_icon(icon_name, theme_name))

    def set_theme(self, theme: bool | str):
        theme_name, dark, pal = _resolve_ide_theme(theme)
        self._theme_name = theme_name
        self._theme = theme_name
        self._dark = dark
        self._sync_tikz_theme()
        self.editor.set_theme(theme_name)
        self._refresh_icons(theme_name)

        app = QApplication.instance()
        if app is not None and app.property("arfex_theme") == theme_name and app.styleSheet():
            # Hereda la hoja QSS completa ya aplicada por theme.apply_palette en ArfeX
            self.setStyleSheet("")
        elif _build_arfex_qss is not None:
            self.setStyleSheet(_build_arfex_qss(theme_name))
        else:
            self.setStyleSheet(
                f"QMainWindow, QWidget {{ background: {pal['bg']}; color: {pal['text']}; }}"
                f"QPlainTextEdit, QLineEdit, QComboBox {{ background: {pal['surface']}; "
                f"color: {pal['text']}; border: 1px solid {pal['border']}; border-radius: 4px; }}"
                f"QPushButton {{ background: {pal['surface']}; color: {pal['text']}; "
                f"border: 1px solid {pal['border']}; border-radius: 4px; padding: 5px 10px; }}"
                f"QPushButton:hover {{ background: {pal['surface_hover']}; }}"
            )

        prev_lines = getattr(self, "_last_sym_preview_lines", None)
        if prev_lines:
            png = render_latex_to_png(prev_lines, dark=self._dark, theme=theme_name)
            if png:
                pm = QPixmap()
                pm.loadFromData(png, "PNG")
                self.sym_preview.setPixmap(pm)

    def _on_insert_tikz(self, code: str) -> None:
        if self._on_insert_tex is not None:
            self._on_insert_tex(code)

    def _sync_tikz_theme(self) -> None:
        tp = getattr(self, "tikz_panel", None)
        if tp is None:
            return
        if getattr(tp, "_arfex_color_overrides", None):
            return
        target = "noche" if self._dark else "claro"
        combo = getattr(tp, "_arfex_theme_combo", None)
        if combo is not None:
            idx = combo.findData(target)
            if idx >= 0 and combo.currentIndex() != idx:
                combo.setCurrentIndex(idx)

    def _on_tikz_macro_changed(self) -> None:
        tp = getattr(self, "tikz_panel", None)
        if tp is None:
            return
        has_combo = getattr(tp, "_arfex_theme_combo", None) is not None
        was_present = getattr(self, "_tikz_combo_seen", False)
        self._tikz_combo_seen = has_combo
        if has_combo and not was_present:
            self._sync_tikz_theme()

    def show_tikz_tab(self) -> None:
        tp = getattr(self, "tikz_panel", None)
        if tp is not None:
            self.tabs.setCurrentWidget(tp)

    def set_document_context(self, title: str = "", bibkey: str = "", page: int | None = None):
        self._doc_title = (title or "").strip()
        self._doc_bibkey = (bibkey or "").strip()
        self._doc_page = page
        parts = []
        if self._doc_bibkey:
            parts.append(f"@{self._doc_bibkey}")
        elif self._doc_title:
            short = self._doc_title if len(self._doc_title) <= 28 else self._doc_title[:25] + "…"
            parts.append(short)
        if page is not None:
            parts.append(f"p. {page}")
        self.ctx_lbl.setText(" · ".join(parts))

    def _set_dirty(self, dirty: bool):
        if self._dirty != dirty:
            self._dirty = dirty
            self._update_title()

    def _update_title(self):
        name = self._file_path.name if self._file_path else "Sin título.py"
        mark = " *" if self._dirty else ""
        self.setWindowTitle(f"IDE — {name}{mark} · ArfeX")

    def _confirm_discard(self) -> bool:
        if not self._dirty:
            return True
        resp = QMessageBox.question(
            self,
            "ArfeX IDE",
            "Hay cambios sin guardar en el script. ¿Deseas descartarlos?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return resp == QMessageBox.StandardButton.Yes

    def _new_file(self):
        if not self._confirm_discard():
            return
        self._file_path = None
        self.editor.clear()
        self._set_dirty(False)

    def _open_dialog(self):
        if not self._confirm_discard():
            return
        start = str(self._file_path.parent) if self._file_path else str(Path.home())
        chosen, _ = QFileDialog.getOpenFileName(
            self, "Abrir script Python", start, "Python (*.py);;Todos (*)"
        )
        if chosen:
            self.load_path(chosen)

    def load_path(self, path: str | Path):
        p = Path(path)
        try:
            text = p.read_text(encoding="utf-8")
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX IDE", f"No se pudo abrir el archivo:\n{ex}")
            return
        self._file_path = p
        self.editor.setPlainText(text)
        self._set_dirty(False)
        self._update_title()

    def _save_file(self, save_as: bool = False) -> bool:
        target = self._file_path
        if save_as or target is None:
            start = str(target) if target else str(Path.home() / "modelo.py")
            chosen, _ = QFileDialog.getSaveFileName(
                self, "Guardar script Python", start, "Python (*.py);;Todos (*)"
            )
            if not chosen:
                return False
            target = Path(chosen)
        try:
            target.write_text(self.editor.toPlainText(), encoding="utf-8")
        except OSError as ex:
            QMessageBox.warning(self, "ArfeX IDE", f"No se pudo guardar el archivo:\n{ex}")
            return False
        self._file_path = target
        self._set_dirty(False)
        self._update_title()
        return True

    def _apply_template(self, idx: int):
        name = self.tpl_combo.itemData(idx)
        if not name or name not in ECONOMICS_TEMPLATES:
            return
        if not self._confirm_discard():
            self.tpl_combo.blockSignals(True)
            self.tpl_combo.setCurrentIndex(0)
            self.tpl_combo.blockSignals(False)
            return
        self._file_path = None
        self.editor.setPlainText(ECONOMICS_TEMPLATES[name])
        self._set_dirty(False)
        self.tpl_combo.blockSignals(True)
        self.tpl_combo.setCurrentIndex(0)
        self.tpl_combo.blockSignals(False)

    def _clear_old_plots(self):
        for old in Path(self._plot_dir).glob("plot_*.png"):
            try:
                old.unlink()
            except OSError:
                pass
        self._plot_paths.clear()
        self._plot_idx = 0

    def run_script(self):
        if self._worker is not None and self._worker.isRunning():
            return
        code = self.editor.toPlainText().strip()
        if not code:
            return
        self._clear_old_plots()
        self.console.clear()
        self.run_meta_lbl.setText("Ejecutando…")
        self.act_run.setEnabled(False)
        self.act_stop.setEnabled(True)
        self.tabs.setCurrentIndex(0)

        cwd = str(self._file_path.parent) if self._file_path else None
        worker = ScriptWorker(code, self._plot_dir, cwd=cwd, parent=self)
        self._worker = worker
        worker.finished_run.connect(self._on_run_finished)
        worker.start()

    def stop_script(self):
        if self._worker is not None and self._worker.isRunning():
            self.run_meta_lbl.setText("Deteniendo…")
            self._worker.cancel()

    def _on_run_finished(self, res: dict):
        self._worker = None
        self.act_run.setEnabled(True)
        self.act_stop.setEnabled(False)

        chunks = []
        if res["stdout"]:
            chunks.append(res["stdout"])
        if res["stderr"]:
            chunks.append("--- stderr ---\n" + res["stderr"])
        self.console.setPlainText("\n\n".join(chunks) if chunks else "(sin salida de texto)")

        if res["cancelled"]:
            status = "Cancelado por el usuario."
        elif res["timed_out"]:
            status = "Tiempo límite excedido (20 s)."
        elif res["ok"]:
            status = f"Completado en {res['elapsed_ms']:.0f} ms."
        else:
            status = f"Terminó con código {res['returncode']} ({res['elapsed_ms']:.0f} ms)."
        self.run_meta_lbl.setText(status)

        if res["latex_blocks"]:
            block = "\n".join(f"\\[\n{ln}\n\\]" for ln in res["latex_blocks"])
            self._append_tex_output(block)

        if res["plot_paths"]:
            self._plot_paths = list(res["plot_paths"])
            self._plot_idx = 0
            self._show_plot()
            self.b_plot_export.setEnabled(True)
            self.tabs.setCurrentIndex(2)
        else:
            self._plot_paths = []
            self._plot_idx = 0
            self.b_plot_export.setEnabled(False)
            self.plot_info_lbl.setText("Sin gráficas en la última ejecución.")
            self.plot_canvas.clear()
            self.plot_canvas.setText("Ejecuta un script con matplotlib o arfex_plot(fig).")

    def _append_tex_output(self, snippet: str):
        cur = self.tex_out.toPlainText().strip()
        header = ""
        if self._doc_bibkey:
            header = f"% Fuente: \\cite{{{self._doc_bibkey}}}" + (
                f" (p. {self._doc_page})\n" if self._doc_page is not None else "\n"
            )
        new_text = (cur + "\n\n" if cur else "") + header + snippet.strip()
        self.tex_out.setPlainText(new_text)

    def run_symbolic(self):
        mode = self.sym_mode.currentData()
        res = compute_symbolic(
            mode=mode,
            expr_str=self.sym_expr.text(),
            vars_str=self.sym_vars.text(),
            constraint_str=self.sym_cons.text(),
        )
        if not res["ok"]:
            self._last_sym_preview_lines = []
            self.sym_out.setPlainText(f"Error: {res['error']}")
            self.sym_preview.clear()
            self.sym_preview.setText("No se pudo evaluar la expresión.")
            return
        self._last_sym_latex = res["latex"]
        self.sym_out.setPlainText(res["text"] + ("\n\nLaTeX:\n" + res["latex"] if res["latex"] else ""))
        if res["latex"]:
            self._append_tex_output(f"\\[\n{res['latex']}\n\\]")
        self._last_sym_preview_lines = list(res.get("preview_lines", []))
        png = render_latex_to_png(self._last_sym_preview_lines, dark=self._dark, theme=self._theme_name)
        if png:
            pm = QPixmap()
            pm.loadFromData(png, "PNG")
            self.sym_preview.setPixmap(pm)
        else:
            self.sym_preview.clear()
            self.sym_preview.setText(res["latex"] or "(vista previa no disponible)")

    def _copy_tex(self, text: str):
        clean = (text or "").strip()
        if not clean:
            return
        QApplication.clipboard().setText(clean)
        self.run_meta_lbl.setText("LaTeX copiado al portapapeles.")

    def _send_tex(self, text: str):
        clean = (text or "").strip()
        if not clean:
            return
        if self._doc_bibkey and r"\cite{" not in clean:
            cite_tail = f" % \\cite{{{self._doc_bibkey}}}" + (
                f" p. {self._doc_page}" if self._doc_page is not None else ""
            )
            payload = clean + cite_tail
        else:
            payload = clean
        if self._on_insert_tex is not None:
            self._on_insert_tex(payload)
            self.run_meta_lbl.setText("Insertado en el editor de ArfeX.")
        else:
            self._copy_tex(payload)

    def _show_plot(self):
        if not self._plot_paths:
            return
        p = Path(self._plot_paths[self._plot_idx])
        pm = QPixmap(str(p))
        if not pm.isNull():
            self.plot_canvas.setPixmap(pm)
        self.plot_info_lbl.setText(f"Gráfica {self._plot_idx + 1} de {len(self._plot_paths)} — {p.name}")

    def _step_plot(self, delta: int):
        if not self._plot_paths:
            return
        self._plot_idx = (self._plot_idx + delta) % len(self._plot_paths)
        self._show_plot()

    def _save_current_plot(self):
        if not self._plot_paths:
            return
        src = Path(self._plot_paths[self._plot_idx])
        dest, _ = QFileDialog.getSaveFileName(
            self, "Guardar gráfica", str(Path.home() / src.name), "PNG (*.png)"
        )
        if dest:
            try:
                shutil.copy2(src, dest)
                self.run_meta_lbl.setText(f"Gráfica guardada: {dest}")
            except OSError as ex:
                QMessageBox.warning(self, "ArfeX IDE", f"No se pudo guardar la gráfica:\n{ex}")

    def set_project_dir(self, project_dir: str | Path | None) -> None:
        if project_dir:
            cand = Path(project_dir).expanduser().resolve()
            self._project_dir = cand if ep.is_project_dir(cand) else None
        else:
            self._project_dir = None

    def _active_project_dir(self) -> Path | None:
        if self._project_dir and ep.is_project_dir(self._project_dir):
            return self._project_dir
        if self._file_path:
            found = ep.find_project_root(self._file_path)
            if found:
                return found
        return None

    def _notify_asset_saved(self, proj_dir: Path) -> None:
        cb = self._on_asset_saved
        if cb is not None:
            try:
                cb(proj_dir)
            except Exception:
                import logging as _logging
                _logging.getLogger("arfex.quant_ide").exception("Error en callback _on_asset_saved")

    def _available_plot_sources(self, plot_path: Path) -> dict[str, Path]:
        sources: dict[str, Path] = {}
        pdf_cand = plot_path.with_suffix(".pdf")
        if pdf_cand.is_file() and pdf_cand.stat().st_size > 0:
            sources[".pdf"] = pdf_cand
        if plot_path.is_file():
            ext = plot_path.suffix.lower() or ".png"
            sources[ext] = plot_path
        return sources

    def _export_current_plot_to_project(self) -> None:
        if not self._plot_paths:
            QMessageBox.information(
                self, "ArfeX IDE", "Ejecuta un script con gráficas antes de exportar."
            )
            return
        src = Path(self._plot_paths[self._plot_idx])
        sources = self._available_plot_sources(src)
        if not sources:
            QMessageBox.warning(
                self, "ArfeX IDE", f"No se encontró el archivo temporal de la gráfica:\n{src}"
            )
            return
        default_name = (
            f"{self._file_path.stem}_{self._plot_idx + 1}"
            if self._file_path
            else src.stem
        )
        dlg = ExportFigureDialog(
            project_dir=self._active_project_dir(),
            default_name=default_name,
            available_exts=list(sources.keys()),
            can_insert=(self._on_insert_tex is not None),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        proj: Path = vals["project_dir"]
        ext: str = vals["ext"]
        chosen_src = sources[ext]
        try:
            dest = ep.resolve_asset_path(
                proj, "figuras", vals["name"], ext, overwrite=vals["overwrite"]
            )
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(chosen_src, dest)
            snippet = ep.build_figure_tex_for_project(
                proj,
                dest,
                caption=vals["caption"],
                label=vals["label"],
                width=vals["width"],
                placement=vals["placement"],
                source_note=vals["source_note"],
            )
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX IDE", f"No se pudo exportar la figura:\n{ex}")
            return

        self._project_dir = proj
        rel = ep.latex_relpath(proj, dest)
        self._append_tex_output(snippet)
        if vals["insert_now"] and self._on_insert_tex is not None:
            self._on_insert_tex(snippet)
        self._notify_asset_saved(proj)
        self.run_meta_lbl.setText(f"Figura exportada: {rel}")
        self.statusBar().showMessage(f"Figura exportada: {rel}", 5000)

    def _initial_table_text(self) -> str:
        sel = self.console.textCursor().selectedText().replace("\u2029", "\n").strip()
        if sel:
            return sel
        con = self.console.toPlainText().strip()
        if con and con != "(sin salida de texto)":
            return con
        tex_widget = getattr(self, "tex_out", None)
        if tex_widget is not None:
            tex_txt = tex_widget.toPlainText().strip()
            snippet = extract_table_snippet(tex_txt)
            if r"\begin{" in snippet:
                return snippet
        return ""

    def _export_table_to_project(self) -> None:
        default_name = f"{self._file_path.stem}_tabla" if self._file_path else "tabla"
        dlg = ExportTableDialog(
            project_dir=self._active_project_dir(),
            initial_body=self._initial_table_text(),
            default_name=default_name,
            can_insert=(self._on_insert_tex is not None),
            parent=self,
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        proj: Path = vals["project_dir"]
        try:
            res = ep.save_table_asset(
                proj,
                vals["name"],
                vals["body"],
                caption=vals["caption"],
                label=vals["label"],
                placement=vals["placement"],
                source_note=vals["source_note"],
                size_cmd=vals["size_cmd"],
                booktabs=vals["booktabs"],
                has_header=vals["has_header"],
                overwrite=vals["overwrite"],
            )
        except Exception as ex:
            QMessageBox.warning(self, "ArfeX IDE", f"No se pudo exportar la tabla:\n{ex}")
            return

        self._project_dir = proj
        rel = res["rel_path"]
        self._append_tex_output(res["input_tex"])
        if vals["insert_now"] and self._on_insert_tex is not None:
            self._on_insert_tex(res["input_tex"])
        self._notify_asset_saved(proj)
        self.run_meta_lbl.setText(f"Tabla exportada: {rel}")
        self.statusBar().showMessage(f"Tabla exportada: {rel}", 5000)

    def closeEvent(self, event):
        _tp = getattr(self, "tikz_panel", None)
        _tw = getattr(_tp, "_worker", None) if _tp is not None else None
        if _tw is not None and _tw.isRunning():
            _tw.wait(1500)
        if not self._confirm_discard():
            event.ignore()
            return
        worker = self._worker
        self._worker = None
        if worker is not None:
            try:
                worker.cancel()
            except Exception:
                pass
            try:
                worker.setParent(None)
                if worker.isRunning() and not worker.wait(2500):
                    _retire_quant_worker(worker, self._plot_dir)
                    super().closeEvent(event)
                    return
            except RuntimeError:
                pass
        shutil.rmtree(self._plot_dir, ignore_errors=True)
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_tour_checked", False):
            self._tour_checked = True
            from PySide6.QtCore import QTimer as _QTimer  # noqa: PLC0415
            _QTimer.singleShot(200, self._maybe_show_tour)

    def _maybe_show_tour(self):
        if not self.isVisible():
            return
        from ui.tour import maybe_start_first_time_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_QUANT_IDE, ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        maybe_start_first_time_tour(self, SCOPE_QUANT_IDE, tour_state_path())

    def start_ide_tour(self):
        from ui.tour import start_tour  # noqa: PLC0415
        from ui.tour_catalog import SCOPE_QUANT_IDE, ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        start_tour(self, SCOPE_QUANT_IDE, state_path=tour_state_path())

    def open_button_guide(self):
        from ui.tour import show_button_guide  # noqa: PLC0415
        from ui.tour_catalog import ensure_registered, tour_state_path  # noqa: PLC0415
        ensure_registered()
        show_button_guide(
            self,
            state_path=tour_state_path(),
            on_start_scope=lambda _sc: self.start_ide_tour(),
        )



def _main():
    app = QApplication(sys.argv)
    win = QuantIdeWindow(dark=True)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    _main()
