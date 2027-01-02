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
    QStackedWidget,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

if __package__ in (None, "") and not getattr(sys, "frozen", False):
    _repo_root = str(Path(__file__).resolve().parent.parent)
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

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

try:
    import quant_r as _quant_r
except Exception:
    _quant_r = None

R_ECONOMICS_TEMPLATES: dict[str, str] = (
    dict(_quant_r.R_ECONOMICS_TEMPLATES) if _quant_r is not None else {}
)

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

    'Variables instrumentales (IV / 2SLS)': r"""
# Variables instrumentales (IV / 2SLS) con datos simulados (sin linearmodels)
# Para usar tus datos: pulsa "Cargar CSV/TSV…" y ajusta los nombres de columna.
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats
import statsmodels.api as sm

RUTA_DATOS = None

if RUTA_DATOS:
    df = pd.read_csv(RUTA_DATOS)
    y_col, endog_col, exog_cols, z_cols = "log_w", "educ", ["exp"], ["z_dist"]
    true_beta = None
else:
    rng = np.random.default_rng(42)
    n_sim = 800
    habilidad = rng.normal(0.0, 1.0, n_sim)
    z_dist = rng.normal(0.0, 1.0, n_sim)
    exp = rng.uniform(1.0, 20.0, n_sim)
    educ = 11.0 + 0.90 * z_dist + 0.05 * exp + 0.80 * habilidad + rng.normal(0.0, 1.0, n_sim)
    log_w = 1.20 + 0.10 * educ + 0.03 * exp + 0.60 * habilidad + rng.normal(0.0, 0.50, n_sim)
    df = pd.DataFrame({"log_w": log_w, "educ": educ, "exp": exp, "z_dist": z_dist})
    y_col, endog_col, exog_cols, z_cols = "log_w", "educ", ["exp"], ["z_dist"]
    true_beta = 0.10

use_cols = [y_col, endog_col] + exog_cols + z_cols
df = df[use_cols].dropna().reset_index(drop=True)
n = len(df)

y = df[y_col].to_numpy(float)
x_end = df[endog_col].to_numpy(float)
X = np.column_stack([np.ones(n), x_end] + [df[c].to_numpy(float) for c in exog_cols])
Z = np.column_stack([np.ones(n)] + [df[c].to_numpy(float) for c in z_cols] + [df[c].to_numpy(float) for c in exog_cols])
k = X.shape[1]
q_excl = len(z_cols)

# 1) Primera etapa y F parcial de instrumentos excluidos
fs_full = sm.OLS(x_end, Z).fit()
Z_excl_free = np.column_stack([np.ones(n)] + [df[c].to_numpy(float) for c in exog_cols])
fs_rest = sm.OLS(x_end, Z_excl_free).fit()
f_first = float(((fs_rest.ssr - fs_full.ssr) / q_excl) / (fs_full.ssr / fs_full.df_resid))
p_first = float(stats.f.sf(f_first, q_excl, fs_full.df_resid))

# 2) OLS de referencia (HC1, t)
ols_fit = sm.OLS(y, X).fit(cov_type="HC1", use_t=True)

# 3) 2SLS exacto (residuos con X original, NO con X_hat)
gamma_hat = np.linalg.lstsq(Z, X, rcond=None)[0]
X_hat = Z @ gamma_hat
beta_iv = np.linalg.lstsq(X_hat, y, rcond=None)[0]
resid_iv = y - X @ beta_iv
A_iv = np.linalg.pinv(X_hat.T @ X_hat)
meat_iv = (X_hat * (resid_iv[:, None] ** 2)).T @ X_hat
V_iv = (n / (n - k)) * (A_iv @ meat_iv @ A_iv)
se_iv = np.sqrt(np.maximum(np.diag(V_iv), 0.0))
t_iv = beta_iv / se_iv
p_iv = 2.0 * stats.t.sf(np.abs(t_iv), df=n - k)

# 4) Prueba de endogeneidad Wu-Hausman (función de control)
wh_fit = sm.OLS(y, np.column_stack([X, fs_full.resid])).fit(cov_type="HC1", use_t=True)
wh_t, wh_p = float(wh_fit.tvalues[-1]), float(wh_fit.pvalues[-1])

print(f"N = {n} | Instrumentos excluidos = {q_excl}")
print(f"1.a etapa F = {f_first:.2f} (p = {p_first:.4g}) | regla práctica: F > 10")
print(f"OLS ({endog_col})  = {ols_fit.params[1]:.4f} (EE HC1 = {ols_fit.bse[1]:.4f}, p = {ols_fit.pvalues[1]:.4g})")
print(f"2SLS ({endog_col}) = {beta_iv[1]:.4f} (EE HC1 = {se_iv[1]:.4f}, p = {p_iv[1]:.4g})")
print(f"Wu-Hausman t = {wh_t:.3f} (p = {wh_p:.4g})")

# Tabla LaTeX
labels = ["Constante", endog_col] + exog_cols
rows = []
for i, lbl in enumerate(labels):
    lbl_tex = lbl.replace("_", r"\_")
    rows.append(
        f"{lbl_tex} & {ols_fit.params[i]:.4f} & ({ols_fit.bse[i]:.4f}) & "
        f"{beta_iv[i]:.4f} & ({se_iv[i]:.4f}) \\\\"
    )
tex = (
    "\\begin{table}[htbp]\n"
    "\\centering\n"
    "\\caption{Comparación OLS vs. Variables instrumentales (2SLS, EE HC1)}\n"
    "\\label{tab:iv_2sls}\n"
    "\\begin{tabular}{lrrrr}\n"
    "\\hline\n"
    "Variable & OLS & EE (HC1) & 2SLS & EE (HC1) \\\\\n"
    "\\hline\n"
    + "\n".join(rows)
    + "\n\\hline\n"
    f"Observaciones & \\multicolumn{{2}}{{r}}{{{n}}} & \\multicolumn{{2}}{{r}}{{{n}}} \\\\\n"
    f"$F$ 1.\\textsuperscript{{a}} etapa & \\multicolumn{{2}}{{r}}{{—}} & \\multicolumn{{2}}{{r}}{{{f_first:.2f}}} \\\\\n"
    f"Wu-Hausman ($p$-valor) & \\multicolumn{{2}}{{r}}{{—}} & \\multicolumn{{2}}{{r}}{{{wh_p:.4g}}} \\\\\n"
    "\\hline\n"
    "\\end{tabular}\n"
    "\\end{table}"
)
arfex_latex(tex)

# Gráfica diagnóstica: 1.a etapa + comparación OLS vs 2SLS
fig, axes = plt.subplots(1, 2, figsize=(9.2, 3.8))
z0 = df[z_cols[0]].to_numpy(float)
axes[0].scatter(z0, x_end, s=12, alpha=0.35, color="#4A5568", edgecolors="none")
grid_z = np.linspace(z0.min(), z0.max(), 100)
b_line = np.polyfit(z0, x_end, 1)
axes[0].plot(grid_z, b_line[0] * grid_z + b_line[1], color="#6E1423", lw=2.0)
axes[0].set_title(f"1.ª etapa (F = {f_first:.1f})")
axes[0].set_xlabel(z_cols[0])
axes[0].set_ylabel(endog_col)
axes[0].grid(alpha=0.25)

crit = float(stats.t.ppf(0.975, df=n - k))
est = [float(ols_fit.params[1]), float(beta_iv[1])]
ci = [crit * float(ols_fit.bse[1]), crit * float(se_iv[1])]
ypos = [1, 0]
axes[1].errorbar(est, ypos, xerr=ci, fmt="o", color="#6E1423", ecolor="#2C5282", elinewidth=2, capsize=5, ms=7)
if true_beta is not None:
    axes[1].axvline(true_beta, color="#B7791F", ls="--", lw=1.6, label=f"Valor verdadero ({true_beta:.2f})")
    axes[1].legend(frameon=False, fontsize=8)
axes[1].set_yticks(ypos)
axes[1].set_yticklabels(["OLS", "2SLS (IV)"])
axes[1].set_xlabel(f"Efecto estimado de {endog_col} (IC 95%)")
axes[1].set_title("Sesgo por endogeneidad vs. IV")
axes[1].grid(axis="x", alpha=0.25)

fig.tight_layout()
arfex_plot(fig)
plt.close(fig)
""",
    'Datos de panel (efectos fijos y errores agrupados)': r"""
# Datos de panel: OLS agrupado vs. efectos fijos (entidad y doble) con EE agrupados CR1
# Funciona para paneles balanceados y desbalanceados (transformación FWL exacta).
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

RUTA_DATOS = None

if RUTA_DATOS:
    df = pd.read_csv(RUTA_DATOS)
    id_col, t_col, y_col, x_cols = "id", "t", "y", ["x", "z"]
    true_bx = None
else:
    rng = np.random.default_rng(42)
    n_ent, n_per = 60, 10
    ids = np.repeat(np.arange(1, n_ent + 1), n_per)
    ts = np.tile(np.arange(1, n_per + 1), n_ent)
    alpha_i = rng.normal(0.0, 1.5, n_ent)
    alpha_vec = alpha_i[ids - 1]
    lambda_t = 0.08 * ts
    x = 0.90 * alpha_vec + 0.40 * ts + rng.normal(0.0, 1.0, n_ent * n_per)
    z = rng.normal(0.0, 1.0, n_ent * n_per)
    eps = np.zeros(n_ent * n_per)
    for i in range(n_ent):
        s = i * n_per
        e_prev = rng.normal(0.0, 0.8)
        for j in range(n_per):
            e_prev = 0.40 * e_prev + rng.normal(0.0, 0.8)
            eps[s + j] = e_prev
    y = 1.0 + 0.50 * x - 0.30 * z + alpha_vec + lambda_t + eps
    df = pd.DataFrame({"id": ids, "t": ts, "y": y, "x": x, "z": z})
    id_col, t_col, y_col, x_cols = "id", "t", "y", ["x", "z"]
    true_bx = 0.50

df = df[[id_col, t_col, y_col] + x_cols].dropna().reset_index(drop=True)
groups = df[id_col].to_numpy()
n_obs = len(df)
n_groups = int(df[id_col].nunique())
n_periods = int(df[t_col].nunique())


def fit_cluster_ols(y_vec: np.ndarray, X_mat: np.ndarray, grp: np.ndarray, k_eff: int) -> dict:
    beta = np.linalg.lstsq(X_mat, y_vec, rcond=None)[0]
    resid = y_vec - X_mat @ beta
    XtX_inv = np.linalg.pinv(X_mat.T @ X_mat)
    scores = pd.DataFrame(X_mat * resid[:, None]).groupby(grp, sort=False).sum().to_numpy(float)
    G = scores.shape[0]
    scale = (G / (G - 1)) * ((len(y_vec) - 1) / max(len(y_vec) - k_eff, 1))
    V = scale * (XtX_inv @ (scores.T @ scores) @ XtX_inv)
    se = np.sqrt(np.maximum(np.diag(V), 0.0))
    tval = beta / se
    pval = 2.0 * stats.t.sf(np.abs(tval), df=max(G - 1, 1))
    tss = float(np.sum((y_vec - np.mean(y_vec)) ** 2))
    r2 = 1.0 - float(np.sum(resid ** 2)) / tss if tss > 0 else float("nan")
    return {"beta": beta, "se": se, "t": tval, "p": pval, "r2": r2, "G": G}


# 1) OLS agrupado
y_raw = df[y_col].to_numpy(float)
X_pool = np.column_stack([np.ones(n_obs)] + [df[c].to_numpy(float) for c in x_cols])
res_pool = fit_cluster_ols(y_raw, X_pool, groups, k_eff=X_pool.shape[1])

# 2) FE entidad (within)
y_dm = (df[y_col] - df.groupby(id_col)[y_col].transform("mean")).to_numpy(float)
X_dm_df = df[x_cols].astype(float) - df.groupby(id_col)[x_cols].transform("mean")
X_fe = X_dm_df.to_numpy(float)
res_fe = fit_cluster_ols(y_dm, X_fe, groups, k_eff=len(x_cols) + n_groups)

# 3) FE doble (entidad + tiempo, FWL exacto para balanceado o desbalanceado)
t_dummies = pd.get_dummies(df[t_col], drop_first=True, dtype=float)
Z_full = pd.concat([df[x_cols].astype(float), t_dummies], axis=1)
Z_tw_dm = (Z_full - Z_full.groupby(df[id_col]).transform("mean")).to_numpy(float)
res_tw = fit_cluster_ols(y_dm, Z_tw_dm, groups, k_eff=len(x_cols) + n_groups + t_dummies.shape[1])

print(f"Panel: N = {n_obs} obs | G = {n_groups} entidades | T = {n_periods} periodos")
print(f"OLS agrupado  {x_cols[0]} = {res_pool['beta'][1]:.4f} (EE CR1 = {res_pool['se'][1]:.4f}, R2 = {res_pool['r2']:.3f})")
print(f"FE entidad    {x_cols[0]} = {res_fe['beta'][0]:.4f} (EE CR1 = {res_fe['se'][0]:.4f}, R2w = {res_fe['r2']:.3f})")
print(f"FE doble      {x_cols[0]} = {res_tw['beta'][0]:.4f} (EE CR1 = {res_tw['se'][0]:.4f}, R2w = {res_tw['r2']:.3f})")

# Tabla LaTeX
rows = []
for idx, col in enumerate(x_cols):
    col_tex = col.replace("_", r"\_")
    rows.append(
        f"{col_tex} & {res_pool['beta'][idx + 1]:.4f} & {res_fe['beta'][idx]:.4f} & {res_tw['beta'][idx]:.4f} \\\\"
    )
    rows.append(
        f" & ({res_pool['se'][idx + 1]:.4f}) & ({res_fe['se'][idx]:.4f}) & ({res_tw['se'][idx]:.4f}) \\\\"
    )
tex = (
    "\\begin{table}[htbp]\n"
    "\\centering\n"
    "\\caption{Modelos de datos de panel (errores estándar agrupados CR1 por entidad)}\n"
    "\\label{tab:panel_fe}\n"
    "\\begin{tabular}{lrrr}\n"
    "\\hline\n"
    " & OLS agrupado & FE entidad & FE doble \\\\\n"
    "\\hline\n"
    + "\n".join(rows)
    + "\n\\hline\n"
    "EF entidad & No & Sí & Sí \\\\\n"
    "EF tiempo & No & No & Sí \\\\\n"
    f"Observaciones & {n_obs} & {n_obs} & {n_obs} \\\\\n"
    f"Entidades ($G$) & {n_groups} & {n_groups} & {n_groups} \\\\\n"
    f"$R^2$ / $R^2_{{\\text{{within}}}}$ & {res_pool['r2']:.3f} & {res_fe['r2']:.3f} & {res_tw['r2']:.3f} \\\\\n"
    "\\hline\n"
    "\\end{tabular}\n"
    "\\end{table}"
)
arfex_latex(tex)

# Gráfica diagnóstica
fig, axes = plt.subplots(1, 2, figsize=(9.2, 3.8))
crit = float(stats.t.ppf(0.975, df=max(n_groups - 1, 1)))
names = ["OLS agrupado", "FE entidad", "FE doble"]
ests = [float(res_pool["beta"][1]), float(res_fe["beta"][0]), float(res_tw["beta"][0])]
cis = [crit * float(res_pool["se"][1]), crit * float(res_fe["se"][0]), crit * float(res_tw["se"][0])]
ypos = [2, 1, 0]
axes[0].errorbar(ests, ypos, xerr=cis, fmt="o", color="#6E1423", ecolor="#2C5282", elinewidth=2, capsize=5, ms=7)
if true_bx is not None:
    axes[0].axvline(true_bx, color="#B7791F", ls="--", lw=1.6, label=f"Valor verdadero ({true_bx:.2f})")
    axes[0].legend(frameon=False, fontsize=8)
axes[0].set_yticks(ypos)
axes[0].set_yticklabels(names)
axes[0].set_xlabel(f"Efecto estimado de {x_cols[0]} (IC 95% CR1)")
axes[0].set_title("Sesgo por heterogeneidad inobservable")
axes[0].grid(axis="x", alpha=0.25)

ent_means = df.groupby(id_col)[[x_cols[0], y_col]].mean()
axes[1].scatter(ent_means[x_cols[0]], ent_means[y_col], s=22, alpha=0.7, color="#2C5282")
axes[1].set_xlabel(f"Media por entidad de {x_cols[0]}")
axes[1].set_ylabel(f"Media por entidad de {y_col}")
axes[1].set_title("Variación between entre entidades")
axes[1].grid(alpha=0.25)

fig.tight_layout()
arfex_plot(fig)
plt.close(fig)
""",
    'Diferencias en diferencias (DiD y estudio de evento)': r"""
# Diferencias en diferencias (DiD) y estudio de evento con TWFE + EE agrupados CR1
# Referencia omitida en el estudio de evento: k = -1.
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

RUTA_DATOS = None

if RUTA_DATOS:
    df = pd.read_csv(RUTA_DATOS)
    id_col, t_col, y_col, treat_col = "id", "t", "y", "treated"
    t_treat = 0
    true_att = None
else:
    rng = np.random.default_rng(42)
    n_ent = 80
    times = np.arange(-4, 4)
    n_per = len(times)
    t_treat = 0
    true_taus = {0: 1.5, 1: 2.2, 2: 2.6, 3: 2.8}
    true_att = float(np.mean(list(true_taus.values())))

    ids = np.repeat(np.arange(1, n_ent + 1), n_per)
    ts = np.tile(times, n_ent)
    treated_ent = (np.arange(1, n_ent + 1) > n_ent // 2).astype(int)
    treated = treated_ent[ids - 1]
    alpha_i = rng.normal(0.0, 0.8, n_ent) + 2.0 * treated_ent
    lambda_t = 0.25 * ts + 0.15 * np.sin(ts)
    tau_vec = np.array([true_taus.get(int(t), 0.0) for t in ts]) * treated

    eps = np.zeros(n_ent * n_per)
    for i in range(n_ent):
        s = i * n_per
        e_prev = rng.normal(0.0, 0.7)
        for j in range(n_per):
            e_prev = 0.35 * e_prev + rng.normal(0.0, 0.7)
            eps[s + j] = e_prev

    y = 10.0 + alpha_i[ids - 1] + lambda_t + tau_vec + eps
    df = pd.DataFrame({"id": ids, "t": ts, "treated": treated, "y": y})
    id_col, t_col, y_col, treat_col = "id", "t", "y", "treated"

df = df[[id_col, t_col, y_col, treat_col]].dropna().reset_index(drop=True)
df["k"] = df[t_col].astype(int) - int(t_treat)
df["post"] = (df["k"] >= 0).astype(int)
df["did"] = df[treat_col].astype(int) * df["post"]

groups = df[id_col].to_numpy()
n_obs = len(df)
n_groups = int(df[id_col].nunique())


def fit_twfe_cr1(y_s: pd.Series, X_df: pd.DataFrame, t_s: pd.Series, grp_s: pd.Series) -> dict:
    t_dum = pd.get_dummies(t_s, drop_first=True, dtype=float)
    Z_full = pd.concat([X_df.astype(float), t_dum], axis=1)
    y_dm = (y_s - y_s.groupby(grp_s).transform("mean")).to_numpy(float)
    Z_dm = (Z_full - Z_full.groupby(grp_s).transform("mean")).to_numpy(float)
    beta = np.linalg.lstsq(Z_dm, y_dm, rcond=None)[0]
    resid = y_dm - Z_dm @ beta
    XtX_inv = np.linalg.pinv(Z_dm.T @ Z_dm)
    scores = pd.DataFrame(Z_dm * resid[:, None]).groupby(grp_s.to_numpy(), sort=False).sum().to_numpy(float)
    G = scores.shape[0]
    k_eff = X_df.shape[1] + G + t_dum.shape[1]
    scale = (G / (G - 1)) * ((len(y_dm) - 1) / max(len(y_dm) - k_eff, 1))
    V = scale * (XtX_inv @ (scores.T @ scores) @ XtX_inv)
    se = np.sqrt(np.maximum(np.diag(V), 0.0))
    tval = beta / se
    pval = 2.0 * stats.t.sf(np.abs(tval), df=max(G - 1, 1))
    return {"beta": beta, "se": se, "t": tval, "p": pval, "V": V, "G": G}


# 1) Tabla de medias 2x2 y TWFE DiD
means_2x2 = df.groupby([treat_col, "post"])[y_col].mean().unstack()
did_raw = float((means_2x2.loc[1, 1] - means_2x2.loc[1, 0]) - (means_2x2.loc[0, 1] - means_2x2.loc[0, 0]))
res_did = fit_twfe_cr1(df[y_col], df[["did"]], df[t_col], df[id_col])
att_hat, att_se, att_p = float(res_did["beta"][0]), float(res_did["se"][0]), float(res_did["p"][0])

# 2) Estudio de evento (referencia k = -1)
k_vals = sorted(int(k) for k in df["k"].unique() if int(k) != -1)
es_cols = []
es_data = {}
for kv in k_vals:
    cname = f"es_{kv}"
    es_cols.append(cname)
    es_data[cname] = ((df["k"] == kv) & (df[treat_col] == 1)).astype(float)
es_df = pd.DataFrame(es_data, index=df.index)
res_es = fit_twfe_cr1(df[y_col], es_df, df[t_col], df[id_col])

# 3) Prueba conjunta de pre-tendencias (k < -1)
pre_idx = [i for i, kv in enumerate(k_vals) if kv < -1]
if pre_idx:
    b_pre = res_es["beta"][pre_idx]
    V_pre = res_es["V"][np.ix_(pre_idx, pre_idx)]
    w_pre = float(b_pre @ np.linalg.pinv(V_pre) @ b_pre)
    f_pre = w_pre / len(pre_idx)
    p_pre = float(stats.f.sf(f_pre, len(pre_idx), max(n_groups - 1, 1)))
else:
    f_pre, p_pre = float("nan"), float("nan")

print(f"DiD crudo 2x2 = {did_raw:.4f}")
print(f"DiD TWFE ATT  = {att_hat:.4f} (EE CR1 = {att_se:.4f}, p = {att_p:.4g})")
print(f"Pre-tendencias F({len(pre_idx)}, {n_groups - 1}) = {f_pre:.3f} (p = {p_pre:.4g})")

# Tabla LaTeX
rows = [f"ATT (TWFE 2$\\times$2) & {att_hat:.4f} & ({att_se:.4f}) & {att_p:.4g} \\\\", "\\hline"]
for i, kv in enumerate(k_vals):
    rows.append(f"$k = {kv}$ & {res_es['beta'][i]:.4f} & ({res_es['se'][i]:.4f}) & {res_es['p'][i]:.4g} \\\\")
tex = (
    "\\begin{table}[htbp]\n"
    "\\centering\n"
    "\\caption{Diferencias en diferencias (TWFE) y estudio de evento (ref. $k=-1$, EE CR1)}\n"
    "\\label{tab:did_event}\n"
    "\\begin{tabular}{lrrr}\n"
    "\\hline\n"
    "Estimador / periodo & Coef. & EE (CR1) & $p$-valor \\\\\n"
    "\\hline\n"
    + "\n".join(rows)
    + "\n\\hline\n"
    f"Observaciones & \\multicolumn{{3}}{{r}}{{{n_obs}}} \\\\\n"
    f"Unidades ($G$) & \\multicolumn{{3}}{{r}}{{{n_groups}}} \\\\\n"
    f"Pre-tendencias ($F$ / $p$) & \\multicolumn{{3}}{{r}}{{{f_pre:.2f} / {p_pre:.4g}}} \\\\\n"
    "\\hline\n"
    "\\end{tabular}\n"
    "\\end{table}"
)
arfex_latex(tex)

# Gráfica diagnóstica: medias por grupo + estudio de evento
fig, axes = plt.subplots(1, 2, figsize=(9.4, 3.8))
grp_means = df.groupby(["k", treat_col])[y_col].mean().unstack()
axes[0].plot(grp_means.index, grp_means[0], "-o", color="#4A5568", lw=2, ms=5, label="Control")
axes[0].plot(grp_means.index, grp_means[1], "-s", color="#6E1423", lw=2, ms=5, label="Tratados")
axes[0].axvline(-0.5, color="#B7791F", ls="--", lw=1.4, label="Inicio tratamiento")
axes[0].set_title("Evolución media por grupo")
axes[0].set_xlabel("Tiempo relativo al tratamiento ($k$)")
axes[0].set_ylabel(y_col)
axes[0].legend(frameon=False, fontsize=8)
axes[0].grid(alpha=0.25)

crit = float(stats.t.ppf(0.975, df=max(n_groups - 1, 1)))
all_k = sorted(k_vals + [-1])
b_map = {kv: float(res_es["beta"][i]) for i, kv in enumerate(k_vals)}
s_map = {kv: float(res_es["se"][i]) for i, kv in enumerate(k_vals)}
b_plot = [b_map.get(kv, 0.0) for kv in all_k]
c_plot = [crit * s_map.get(kv, 0.0) for kv in all_k]
axes[1].axhline(0.0, color="#4A5568", lw=1.0)
axes[1].axvline(-0.5, color="#B7791F", ls="--", lw=1.4)
axes[1].errorbar(all_k, b_plot, yerr=c_plot, fmt="o", color="#6E1423", ecolor="#2C5282", elinewidth=2, capsize=4, ms=6)
axes[1].set_title(f"Estudio de evento (pre-tend. p = {p_pre:.3f})")
axes[1].set_xlabel("Tiempo relativo ($k$, ref. $k=-1$)")
axes[1].set_ylabel("Efecto estimado (IC 95% CR1)")
axes[1].grid(alpha=0.25)

fig.tight_layout()
arfex_plot(fig)
plt.close(fig)
""",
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

        if mode == "elasticity":
            expr = _parse(expr_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(expr.free_symbols, key=lambda s: s.name)
            if not syms:
                return {"ok": False, "error": "Indica al menos una variable (ej. x, y)."}
            if sp.simplify(expr) == 0:
                return {"ok": False, "error": "La función no puede ser idénticamente cero."}
            lines_txt = []
            lines_tex = []
            elasts = []
            for s in syms:
                el = sp.simplify(sp.diff(expr, s) * s / expr)
                elasts.append(el)
                lines_txt.append(f"E(f, {s}) = {el}")
                lines_tex.append(rf"\varepsilon_{{f,{sp.latex(s)}}} = {sp.latex(el)}")
            if len(elasts) >= 2:
                etot = sp.simplify(sum(elasts))
                lines_txt.append(f"\nSuma (elasticidad de escala) = {etot}")
                lines_tex.append(rf"\sum \varepsilon_{{f,i}} = {sp.latex(etot)}")
            return {
                "ok": True,
                "text": "\n".join(lines_txt),
                "latex": " \\\\\n".join(lines_tex),
                "preview_lines": lines_tex[:6],
            }

        if mode == "mrs":
            expr = _parse(expr_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(expr.free_symbols, key=lambda s: s.name)
            if len(syms) < 2:
                return {"ok": False, "error": "Indica 2 variables (ej. x, y)."}
            x_s, y_s = syms[0], syms[1]
            fx = sp.simplify(sp.diff(expr, x_s))
            fy = sp.simplify(sp.diff(expr, y_s))
            if fy == 0:
                return {"ok": False, "error": f"La derivada respecto a {y_s} es cero; no se puede calcular TMS."}
            tms = sp.simplify(fx / fy)
            txt = (
                f"df/d{x_s} = {fx}\n"
                f"df/d{y_s} = {fy}\n\n"
                f"TMS({x_s}, {y_s}) = f_{x_s} / f_{y_s} = {tms}\n"
                f"Pendiente d{y_s}/d{x_s} = -{tms}"
            )
            tex = (
                rf"\text{{TMS}}_{{{sp.latex(x_s)},{sp.latex(y_s)}}} = "
                rf"\frac{{f_{{{sp.latex(x_s)}}}}}{{f_{{{sp.latex(y_s)}}}}} = {sp.latex(tms)} \\"
                "\n"
                rf"\frac{{d{sp.latex(y_s)}}}{{d{sp.latex(x_s)}}}\bigg|_{{f=\bar{{f}}}} = {sp.latex(-tms)}"
            )
            return {
                "ok": True,
                "text": txt,
                "latex": tex,
                "preview_lines": [rf"\mathrm{{TMS}}_{{{sp.latex(x_s)},{sp.latex(y_s)}}} = {sp.latex(tms)}"],
            }

        if mode == "homogeneity":
            expr = _parse(expr_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(expr.free_symbols, key=lambda s: s.name)
            if not syms:
                return {"ok": False, "error": "Indica las variables de escala (ej. K, L o x, y)."}
            if sp.simplify(expr) == 0:
                return {"ok": False, "error": "La función no puede ser idénticamente cero."}
            euler_sum = sum(s * sp.diff(expr, s) for s in syms)
            k_expr = sp.simplify(euler_sum / expr)
            is_hom = k_expr.free_symbols.isdisjoint(set(syms))
            if is_hom:
                nota = ""
                if k_expr.is_number and k_expr.is_real:
                    try:
                        kv = float(k_expr.evalf())
                        if abs(kv - 1.0) < 1e-12:
                            nota = " → Rendimientos constantes a escala (CRS)."
                        elif kv > 1.0:
                            nota = " → Rendimientos crecientes a escala (IRS)."
                        else:
                            nota = " → Rendimientos decrecientes a escala (DRS)."
                    except Exception:
                        pass
                txt = (
                    f"Teorema de Euler: suma(x_i * f_i) / f = {k_expr}\n"
                    f"Homogénea de grado k = {k_expr}{nota}"
                )
                tex = rf"\frac{{\sum x_i f_{{x_i}}}}{{f}} = {sp.latex(k_expr)} \implies k = {sp.latex(k_expr)}"
            else:
                txt = (
                    f"Teorema de Euler: suma(x_i * f_i) / f = {k_expr}\n"
                    "No homogénea (el grado de escala depende de las variables)."
                )
                tex = rf"\frac{{\sum x_i f_{{x_i}}}}{{f}} = {sp.latex(k_expr)}"
            return {
                "ok": True,
                "text": txt,
                "latex": tex,
                "preview_lines": [rf"k = {sp.latex(k_expr)}" if is_hom else tex],
            }

        if mode == "bordered_hessian":
            if not (constraint_str or "").strip():
                return {"ok": False, "error": "Escribe la restricción g(x, y) = 0 (ej. px*x + py*y - m)."}
            obj = _parse(expr_str)
            cons = _parse(constraint_str)
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(obj.free_symbols, key=lambda s: s.name)
            if len(syms) < 2:
                return {"ok": False, "error": "Indica al menos 2 variables (ej. x, y)."}
            lam = sp.Symbol("lambda")
            L = obj - lam * cons
            g_grad = [sp.simplify(sp.diff(cons, s)) for s in syms]
            L_hess = sp.hessian(L, syms)
            n = len(syms)
            rows = [[sp.Integer(0)] + g_grad]
            for i in range(n):
                rows.append([g_grad[i]] + [sp.simplify(L_hess[i, j]) for j in range(n)])
            Hbar = sp.Matrix(rows)
            minors_txt = []
            minors_tex = []
            for r in range(2, n + 1):
                sub = Hbar[: r + 1, : r + 1]
                dr = sp.simplify(sub.det())
                minors_txt.append(f"|H_orlada({r})| = {dr}")
                minors_tex.append(rf"|\bar{{H}}_{r}| = {sp.latex(dr)}")
            txt = (
                f"Variables: {syms} (restricción g = {cons})\n"
                f"Hessiana orlada:\n{sp.pretty(Hbar)}\n\n"
                + "\n".join(minors_txt)
                + "\n\nCriterio (1 restricción): Máx. local si |H2|>0, |H3|<0, ... (signos alternos). Mín. local si todos <0."
            )
            tex = rf"\bar{{H}} = {sp.latex(Hbar)} \\ " + " \\\\ ".join(minors_tex)
            return {
                "ok": True,
                "text": txt,
                "latex": tex,
                "preview_lines": minors_tex[:4],
            }

        if mode == "jacobian":
            eq_chunks = [c.strip() for c in re.split(r"[;\n]+", expr_str) if c.strip()]
            funcs = [_parse(c) for c in eq_chunks]
            syms = [sp.Symbol(v) for v in raw_vars] or sorted(
                set().union(*(f.free_symbols for f in funcs)), key=lambda s: s.name
            )
            if not syms:
                return {"ok": False, "error": "Indica las variables (ej. x, y)."}
            J = sp.Matrix(funcs).jacobian(syms).applyfunc(sp.simplify)
            txt = f"Variables: {syms}\nJacobiana:\n{sp.pretty(J)}"
            tex = rf"J = {sp.latex(J)}"
            preview = [rf"J \in \mathbb{{R}}^{{{J.rows}\times {J.cols}}}"]
            if J.rows == J.cols:
                det_j = sp.simplify(J.det())
                txt += f"\n\ndet(J) = {det_j}"
                tex += rf" \\ \det(J) = {sp.latex(det_j)}"
                preview = [rf"\det(J) = {sp.latex(det_j)}"]
            return {
                "ok": True,
                "text": txt,
                "latex": tex,
                "preview_lines": preview,
            }

        if mode == "surplus":
            if not (constraint_str or "").strip():
                return {"ok": False, "error": "Escribe la oferta inversa P_s(q) en 'Restricción g=0' (ej. 20 + 2*q)."}

            def _parse_price(raw: str):
                t = raw.strip()
                if "=" in t:
                    parts = t.split("=")
                    if len(parts) == 2 and parts[0].strip().lower() in {"p", "pd", "p_d", "ps", "p_s"}:
                        return _parse(parts[1])
                return _parse(t)

            pd_expr = _parse_price(expr_str)
            ps_expr = _parse_price(constraint_str)
            if raw_vars and raw_vars[0].isidentifier():
                q_sym = sp.Symbol(raw_vars[0])
            else:
                free = sorted((pd_expr - ps_expr).free_symbols, key=lambda s: s.name)
                if not free:
                    return {"ok": False, "error": "Indica la variable de cantidad (ej. q)."}
                q_sym = free[0]
            if len(raw_vars) >= 2:
                q_star = _parse(raw_vars[1])
            else:
                sols = sp.solve(pd_expr - ps_expr, q_sym)
                if not sols:
                    return {"ok": False, "error": "No se encontró equilibrio P_d(q) = P_s(q). Indica q, q*."}
                chosen = None
                for s in sols:
                    if s.is_number and s.is_real is True:
                        try:
                            if float(s.evalf()) > 0:
                                chosen = s
                                break
                        except Exception:
                            pass
                q_star = sp.simplify(chosen if chosen is not None else sols[0])
            p_star = sp.simplify(pd_expr.subs(q_sym, q_star))
            cs = sp.simplify(sp.integrate(pd_expr - p_star, (q_sym, 0, q_star)))
            ps = sp.simplify(sp.integrate(p_star - ps_expr, (q_sym, 0, q_star)))
            ts = sp.simplify(cs + ps)
            txt = (
                f"Equilibrio: {q_sym}* = {q_star},  p* = {p_star}\n"
                f"Excedente del consumidor (EC) = {cs}\n"
                f"Excedente del productor  (EP) = {ps}\n"
                f"Excedente total          (ET) = {ts}"
            )
            tex = (
                rf"{sp.latex(q_sym)}^* = {sp.latex(q_star)}, \quad p^* = {sp.latex(p_star)} \\"
                "\n"
                rf"EC = {sp.latex(cs)}, \quad EP = {sp.latex(ps)}, \quad ET = {sp.latex(ts)}"
            )
            preview = [
                rf"{sp.latex(q_sym)}^* = {sp.latex(q_star)}, \quad p^* = {sp.latex(p_star)}",
                rf"EC = {sp.latex(cs)}, \quad EP = {sp.latex(ps)}",
            ]
            return {
                "ok": True,
                "text": txt,
                "latex": tex,
                "preview_lines": preview,
            }

        if mode == "limit":
            expr = _parse(expr_str)
            var = sp.Symbol(raw_vars[0]) if raw_vars else (
                sorted(expr.free_symbols, key=lambda s: s.name)[0]
                if expr.free_symbols else sp.Symbol("x")
            )
            pt = _parse(raw_vars[1]) if len(raw_vars) >= 2 else sp.oo
            if pt == sp.oo:
                res = sp.limit(expr, var, pt, dir="+")
                tex = rf"\lim_{{{sp.latex(var)} \to \infty}} {sp.latex(expr)} = {sp.latex(res)}"
                txt = f"lim({var}->oo) = {res}"
            elif pt == -sp.oo:
                res = sp.limit(expr, var, pt, dir="-")
                tex = rf"\lim_{{{sp.latex(var)} \to -\infty}} {sp.latex(expr)} = {sp.latex(res)}"
                txt = f"lim({var}->-oo) = {res}"
            else:
                l_pos = sp.limit(expr, var, pt, dir="+")
                l_neg = sp.limit(expr, var, pt, dir="-")
                same = (l_pos == l_neg)
                if not same:
                    try:
                        same = sp.simplify(l_pos - l_neg) == 0
                    except Exception:
                        same = False
                if same:
                    tex = rf"\lim_{{{sp.latex(var)} \to {sp.latex(pt)}}} {sp.latex(expr)} = {sp.latex(l_pos)}"
                    txt = f"lim({var}->{pt}) = {l_pos}"
                else:
                    tex = (
                        rf"\lim_{{{sp.latex(var)} \to {sp.latex(pt)}^+}} = {sp.latex(l_pos)}, \quad "
                        rf"\lim_{{{sp.latex(var)} \to {sp.latex(pt)}^-}} = {sp.latex(l_neg)}"
                    )
                    txt = f"Límites laterales distintos:\n  lim+ = {l_pos}\n  lim- = {l_neg}"
            return {
                "ok": True,
                "text": txt,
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


class RHighlighter(QSyntaxHighlighter):
    """Resaltado de sintaxis R ligero y adaptado al tema activo de ArfeX."""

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
            op_col = "#C5A3FF"
            st_col = "#A7D49B"
            cm_col = "#7C8087"
            nm_col = "#E6B873"
        elif dark:
            kw_col = pal.get("accent_fg", "#D06073")
            bi_col = "#8AB4F8"
            op_col = "#C5A3FF"
            st_col = "#A7D49B"
            cm_col = pal.get("text_muted", "#7C8087")
            nm_col = "#E6B873"
        else:
            kw_col = pal.get("accent_fg", "#6E1423")
            bi_col = "#1D4ED8"
            op_col = "#6D28D9"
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
            r"\b(?:if|else|repeat|while|function|for|in|next|break|return|"
            r"TRUE|FALSE|NULL|Inf|NaN|NA|NA_integer_|NA_real_|NA_complex_|"
            r"NA_character_|library|require|source)\b"
        )
        builtins = (
            r"\b(?:c|data\.frame|lm|glm|summary|predict|plot|lines|points|"
            r"abline|legend|barplot|hist|boxplot|polygon|text|par|grid|rgb|"
            r"print|cat|sprintf|mean|sd|var|median|sum|min|max|seq|rep|"
            r"length|nrow|ncol|head|tail|order|subset|merge|aggregate|"
            r"read\.csv|read\.csv2|read\.table|read\.delim|readRDS|saveRDS|"
            r"write\.csv|write\.table|set\.seed|rnorm|runif|factor|matrix|"
            r"list|apply|sapply|lapply|ggplot|aes|"
            r"arfex_latex|arfex_plot|arfex_read_data)\b"
        )
        self._rules = [
            (re.compile(kws), _fmt(kw_col, bold=True)),
            (re.compile(builtins), _fmt(bi_col)),
            (re.compile(r"<<?-|->>?|\|>|%[^%\s]+%|~"), _fmt(op_col, bold=True)),
            (re.compile(r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?L?\b"), _fmt(nm_col)),
            (re.compile(r'(?:"[^"\\]*(?:\\.[^"\\]*)*"|\'[^\'\\]*(?:\\.[^\'\\]*)*\')'), _fmt(st_col)),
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

    def __init__(
        self,
        dark: bool = True,
        parent=None,
        *,
        theme: str | None = None,
        language: str = "python",
    ):
        super().__init__(parent)
        self._theme_name, self._dark, self._theme_pal = _resolve_ide_theme(
            theme if theme is not None else dark
        )
        self._language = "r" if str(language).strip().lower() == "r" else "python"
        self._gutter = _LineNumberArea(self)

        font = QFont("JetBrains Mono")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setPointSize(11)
        self.setFont(font)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)

        hl_cls = RHighlighter if self._language == "r" else PythonHighlighter
        self._highlighter = hl_cls(self.document(), dark=self._dark, theme=self._theme_name)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._highlight_current_line)
        self._update_gutter_width(0)
        self._highlight_current_line()

    def language(self) -> str:
        return self._language

    def set_language(self, language: str):
        lang = "r" if str(language).strip().lower() == "r" else "python"
        if lang == self._language:
            return
        self._language = lang
        if self._highlighter is not None:
            self._highlighter.setDocument(None)
        hl_cls = RHighlighter if lang == "r" else PythonHighlighter
        self._highlighter = hl_cls(self.document(), dark=self._dark, theme=self._theme_name)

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


def _resolve_script_r() -> tuple[str | None, str | None]:
    """Resuelve el ejecutable Rscript para ScriptWorker usando quant_r/env_manager."""
    if _quant_r is not None:
        return _quant_r.resolve_rscript_executable()
    exe = shutil.which("Rscript")
    if exe:
        return exe, None
    return None, "No se encontró 'Rscript' en el sistema."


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
        language: str = "python",
        rscript_exe: str | None = None,
    ):
        super().__init__(parent)
        self._code = code
        self._plot_dir = plot_dir
        self._cwd = cwd
        self._timeout = timeout
        self._python_exe = python_exe
        self._language = "r" if str(language).strip().lower() == "r" else "python"
        self._rscript_exe = rscript_exe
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
        _qr = globals().get("_quant_r")
        if _qr is None:
            try:
                import quant_r as _qr  # noqa: PLC0415
            except Exception:
                _qr = None
        lang = self._language
        if lang == "r":
            if self._rscript_exe:
                exe, exe_err = self._rscript_exe, None
            else:
                _res_r = globals().get("_resolve_script_r")
                if callable(_res_r):
                    exe, exe_err = _res_r()
                elif _qr is not None:
                    exe, exe_err = _qr.resolve_rscript_executable()
                else:
                    exe = shutil.which("Rscript")
                    exe_err = None if exe else "No se encontró 'Rscript' en el sistema."
            missing_msg = exe_err or "El motor R está deshabilitado o 'Rscript' no está disponible."
        else:
            if self._python_exe:
                exe, exe_err = self._python_exe, None
            else:
                exe, exe_err = _resolve_script_python()
            missing_msg = exe_err or "El motor cuantitativo Python está deshabilitado o no disponible."
        if not exe:
            self.finished_run.emit({
                "ok": False,
                "cancelled": False,
                "timed_out": False,
                "returncode": -1,
                "stdout": "",
                "stderr": missing_msg,
                "latex_blocks": [],
                "plot_paths": [],
                "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
                "language": lang,
                "timeout_s": self._timeout,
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
                "language": lang,
                "timeout_s": self._timeout,
            })
            return
        env = os.environ.copy()
        env["ARFEX_PLOT_DIR"] = self._plot_dir
        if lang == "r":
            if _qr is None:
                self.finished_run.emit({
                    "ok": False,
                    "cancelled": False,
                    "timed_out": False,
                    "returncode": -1,
                    "stdout": "",
                    "stderr": "No se pudo cargar el módulo interno quant_r.py.",
                    "latex_blocks": [],
                    "plot_paths": [],
                    "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
                    "language": lang,
                    "timeout_s": self._timeout,
                })
                return
            script_path, _ = _qr.prepare_r_execution(self._code, self._plot_dir)
            cmd = [exe, "--vanilla", str(script_path)]
        else:
            script_path = Path(self._plot_dir) / "_arfex_run.py"
            script_path.write_text(
                _RUNNER_PREAMBLE + "\n\n" + _ARFEX_PDF_COMPANION_HOOK + "\n\n" + self._code + "\n",
                encoding="utf-8",
            )
            env["MPLBACKEND"] = "Agg"
            env["PYTHONIOENCODING"] = "utf-8"
            cmd = [exe, str(script_path)]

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
                    cmd,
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
        if _qr is not None:
            clean_text, latex_blocks, plot_paths = _qr.parse_quant_stdout(stdout_raw)
        else:
            clean_out: list[str] = []
            latex_blocks = []
            plot_paths = []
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
            clean_text = "\n".join(clean_out)

        self.finished_run.emit({
            "ok": (returncode == 0 and not timed_out and not self._cancelled),
            "cancelled": self._cancelled,
            "timed_out": timed_out,
            "returncode": returncode,
            "stdout": clean_text,
            "stderr": stderr_raw.strip(),
            "latex_blocks": latex_blocks,
            "plot_paths": plot_paths,
            "elapsed_ms": elapsed_ms,
            "language": lang,
            "timeout_s": self._timeout,
        })


from PySide6.QtWidgets import QDialog
import export_proyecto as ep
from ui.export_dialogs import ExportFigureDialog, ExportTableDialog, extract_table_snippet


# BEGIN_DATA_PATH_HELPERS
import json as _data_json
import re as _data_re
from pathlib import Path as _DataPath

_PY_RUTA_DATOS_RE = _data_re.compile(
    r"^(?P<prefix>[ \t]*RUTA_DATOS[ \t]*=[ \t]*)"
    r"(?P<rhs>(?:pathlib\.)?Path\(\s*(?:[rR]?\"(?:\\.|[^\"\\])*\"|[rR]?\'(?:\\.|[^\'\\])*\')\s*\)"
    r"|[rR]?\"(?:\\.|[^\"\\])*\"|[rR]?\'(?:\\.|[^\'\\])*\'"
    r"|None)",
    _data_re.MULTILINE,
)
_PY_PATH_WRAP_RE = _data_re.compile(r"^((?:pathlib\.)?Path\()")

_R_RUTA_DATOS_RE = _data_re.compile(
    r"^(?P<prefix>[ \t]*RUTA_DATOS[ \t]*(?:<-|=)[ \t]*)"
    r"(?P<rhs>\"(?:\\.|[^\"\\])*\"|\'(?:\\.|[^\'\\])*\'|NULL)",
    _data_re.MULTILINE,
)
_R_READ_CALL_RE = _data_re.compile(
    r"^(?P<prefix>[ \t]*[^#\n]*?\b(?P<fn>arfex_read_data|read\.csv2?|read\.delim2?|read\.table)\s*\(\s*)"
    r"(?P<rhs>\"(?:\\.|[^\"\\])*\"|\'(?:\\.|[^\'\\])*\')",
    _data_re.MULTILINE,
)


def _format_r_string(file_path: str) -> str:
    safe = str(file_path).replace("\\", "/").replace('"', '\\"')
    return f'"{safe}"'


def _plan_data_path_edit(code: str, file_path: str, language: str) -> dict[str, object]:
    lang = "r" if str(language).strip().lower() == "r" else "python"
    ext = _DataPath(file_path).suffix.lower()

    if lang == "python":
        py_lit = _data_json.dumps(str(file_path), ensure_ascii=False)
        m = _PY_RUTA_DATOS_RE.search(code)
        if m is not None:
            rhs = m.group("rhs")
            wrap = _PY_PATH_WRAP_RE.match(rhs)
            replacement = f"{wrap.group(1)}{py_lit})" if wrap else py_lit
            return {
                "mode": "replace",
                "target": "RUTA_DATOS",
                "start": m.start("rhs"),
                "end": m.end("rhs"),
                "text": replacement,
            }
        if ext == ".tsv":
            reader = "pd.read_csv(RUTA_DATOS, sep=\"\\t\")"
        elif ext == ".txt":
            reader = "pd.read_csv(RUTA_DATOS, sep=None, engine=\"python\")"
        elif ext in (".xlsx", ".xls"):
            reader = "pd.read_excel(RUTA_DATOS)"
        elif ext == ".parquet":
            reader = "pd.read_parquet(RUTA_DATOS)"
        elif ext == ".json":
            reader = "pd.read_json(RUTA_DATOS)"
        else:
            reader = "pd.read_csv(RUTA_DATOS)"
        snippet = (
            "from pathlib import Path\n"
            "import pandas as pd\n\n"
            f"RUTA_DATOS = Path({py_lit})\n"
            f"df = {reader}\n"
            "print(df.shape)\n"
            "print(df.head())"
        )
        return {"mode": "insert", "target": "RUTA_DATOS", "text": snippet}

    r_lit = _format_r_string(file_path)
    m_ruta = _R_RUTA_DATOS_RE.search(code)
    if m_ruta is not None:
        return {
            "mode": "replace",
            "target": "RUTA_DATOS",
            "start": m_ruta.start("rhs"),
            "end": m_ruta.end("rhs"),
            "text": r_lit,
        }
    m_call = _R_READ_CALL_RE.search(code)
    if m_call is not None:
        return {
            "mode": "replace",
            "target": f"{m_call.group('fn')}(...)",
            "start": m_call.start("rhs"),
            "end": m_call.end("rhs"),
            "text": r_lit,
        }
    if ext == ".csv":
        call = f"read.csv({r_lit})"
        target = "read.csv(...)"
    elif ext in (".tsv", ".txt"):
        call = f"read.delim({r_lit})"
        target = "read.delim(...)"
    elif ext == ".rds":
        call = f"readRDS({r_lit})"
        target = "readRDS(...)"
    else:
        call = f"arfex_read_data({r_lit})"
        target = "arfex_read_data(...)"
    snippet = f"df <- {call}\nstr(df)\nhead(df)"
    return {"mode": "insert", "target": target, "text": snippet}
# END_DATA_PATH_HELPERS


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
        self._language = "python"
        self._r_notice_cache: tuple[bool, str] | None = None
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

        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Python", "python")
        self.lang_combo.addItem("R", "r")
        self.lang_combo.setToolTip("Lenguaje de ejecución del editor (Python o R)")
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)
        tb.addWidget(self.lang_combo)

        self.tpl_combo = QComboBox()
        self.tpl_combo.addItem("Plantillas economía…", "")
        self.tpl_combo.setItemIcon(0, _load_ide_icon("templates.svg", _ide_theme))
        self._themed_combo_icons.append((self.tpl_combo, 0, "templates.svg"))
        self.tpl_combo.currentIndexChanged.connect(self._apply_template)
        self._populate_templates()
        tb.addWidget(self.tpl_combo)

        self.act_load_data = QAction("Cargar CSV/TSV…", self)
        self.act_load_data.setToolTip(
            "Seleccionar CSV/TSV u otro archivo de datos e inyectar su ruta en "
            "RUTA_DATOS (Python) o read.csv(...) / arfex_read_data(...) (R)"
        )
        self.act_load_data.triggered.connect(self._load_data_file_dialog)
        tb.addAction(self.act_load_data)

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
        self.sym_example = QComboBox()
        self.sym_example.addItem("— Cargar ejemplo económico —", None)
        self.sym_example.addItem("Cobb-Douglas: Lagrangiano (CPO)", ("lagrangian", "x^a * y^(1-a)", "x, y", "px*x + py*y - m"))
        self.sym_example.addItem("Cobb-Douglas: Elasticidades", ("elasticity", "x^a * y^(1-a)", "x, y", ""))
        self.sym_example.addItem("Cobb-Douglas: TMS / RMgS", ("mrs", "x^a * y^(1-a)", "x, y", ""))
        self.sym_example.addItem("Cobb-Douglas: Rendimientos a escala", ("homogeneity", "K^a * L^b", "K, L", ""))
        self.sym_example.addItem("Optimización: Hessiana orlada", ("bordered_hessian", "x*y", "x, y", "x + y - 10"))
        self.sym_example.addItem("Mercado: Excedente consumidor / productor", ("surplus", "100 - 2*q", "q", "20 + 2*q"))
        self.sym_example.addItem("Estática comparativa: Jacobiano IS-LM", ("jacobian", "Y - c*(Y - T) - I + b*r; k*Y - h*r - M", "Y, r", ""))
        self.sym_example.addItem("Monopolio: Máximo beneficio (derivada)", ("diff", "(100 - 2*q)*q - (10*q + q^2)", "q", ""))
        self.sym_example.addItem("Cálculo: Límite (capitalización continua)", ("limit", "(1 + r/n)^n", "n, oo", ""))
        self.sym_example.currentIndexChanged.connect(self._apply_sym_example)

        self.sym_mode = QComboBox()
        self.sym_mode.addItem("Derivadas / Gradiente", "diff")
        self.sym_mode.addItem("Lagrangiano (CPO)", "lagrangian")
        self.sym_mode.addItem("Hessiana orlada (restringida)", "bordered_hessian")
        self.sym_mode.addItem("Matriz Hessiana", "hessian")
        self.sym_mode.addItem("Matriz Jacobiana", "jacobian")
        self.sym_mode.addItem("Elasticidades", "elasticity")
        self.sym_mode.addItem("TMS / RMgS", "mrs")
        self.sym_mode.addItem("Homogeneidad / Escala (Euler)", "homogeneity")
        self.sym_mode.addItem("Excedente EC / EP", "surplus")
        self.sym_mode.addItem("Resolver ecuación / sistema", "solve")
        self.sym_mode.addItem("Integral", "integrate")
        self.sym_mode.addItem("Límite", "limit")
        self.sym_mode.addItem("Simplificar", "simplify")
        self.sym_mode.addItem("Serie de Taylor", "series")
        self.sym_mode.currentIndexChanged.connect(self._update_sym_placeholders)

        self.sym_expr = QLineEdit("x^a * y^(1-a)")
        self.sym_vars = QLineEdit("x, y")
        self.sym_cons = QLineEdit("px*x + py*y - m")
        self._sym_expr_lbl = QLabel("Expresión f:")
        self._sym_vars_lbl = QLabel("Variables:")
        self._sym_cons_lbl = QLabel("Restricción g=0:")
        form.addRow("Ejemplo:", self.sym_example)
        form.addRow("Operación:", self.sym_mode)
        form.addRow(self._sym_expr_lbl, self.sym_expr)
        form.addRow(self._sym_vars_lbl, self.sym_vars)
        form.addRow(self._sym_cons_lbl, self.sym_cons)

        sym_btns = QHBoxLayout()
        b_calc = QPushButton("Calcular")
        b_calc.clicked.connect(self.run_symbolic)
        b_copy_tex = QPushButton("Copiar LaTeX")
        b_copy_tex.clicked.connect(lambda: self._copy_tex(self._last_sym_latex))
        b_ins_tex = QPushButton("Enviar a LaTeX")
        b_ins_tex.setToolTip("Envía el resultado LaTeX al puente / pestaña LaTeX")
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

        self.options_stack = QStackedWidget()
        self.options_stack.addWidget(sym_w)
        self.r_options_panel = None
        try:
            from ui.r_macros_panel import ROptionsPanel
            self.r_options_panel = ROptionsPanel(
                parent=self,
                highlighter_factory=lambda doc: RHighlighter(doc, dark=self._dark, theme=self._theme_name),
            )
            self.r_options_panel.insert_requested.connect(self._insert_code_in_editor)
            self.r_options_panel.replace_requested.connect(self._replace_editor_with_code)
            self.r_options_panel.run_requested.connect(self._run_r_snippet)
            self.options_stack.addWidget(self.r_options_panel)
        except Exception as _rop_ex:
            _rop_err = QLabel(f"No se pudo cargar Opciones R:\n{_rop_ex}")
            _rop_err.setWordWrap(True)
            self.options_stack.addWidget(_rop_err)
        self.tabs.addTab(self.options_stack, "Simbólico")
        self.tabs.setTabIcon(self.tabs.indexOf(self.options_stack), _load_ide_icon("symbolic.svg", _ide_theme))
        self._themed_tab_icons.append((self.options_stack, "symbolic.svg"))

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
        self.plot_canvas = QLabel("Ejecuta un script (Python/matplotlib o R/plot/ggplot2) o usa arfex_plot().")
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
        self.macros_stack = QStackedWidget()
        self.tikz_panel = None
        try:
            from ui.tikz_panel import TikzEconomyPanel
            self.tikz_panel = TikzEconomyPanel(parent=self)
            self.tikz_panel.insert_requested.connect(self._on_insert_tikz)
            self.macros_stack.addWidget(self.tikz_panel)
            self._sync_tikz_theme()
            self._tikz_combo_seen = getattr(self.tikz_panel, "_arfex_theme_combo", None) is not None
            if hasattr(self.tikz_panel, "_macro_combo"):
                self.tikz_panel._macro_combo.currentIndexChanged.connect(self._on_tikz_macro_changed)
        except Exception as _tikz_ex:
            from PySide6.QtWidgets import QLabel as _TikzQLabel
            _tikz_err = _TikzQLabel(f"No se pudo cargar Macros TikZ:\n{_tikz_ex}")
            _tikz_err.setWordWrap(True)
            self.macros_stack.addWidget(_tikz_err)
        self.r_macros_panel = None
        try:
            from ui.r_macros_panel import RMacroPanel
            self.r_macros_panel = RMacroPanel(
                parent=self,
                highlighter_factory=lambda doc: RHighlighter(doc, dark=self._dark, theme=self._theme_name),
            )
            self.r_macros_panel.insert_requested.connect(self._insert_code_in_editor)
            self.r_macros_panel.run_requested.connect(self._run_r_snippet)
            self.macros_stack.addWidget(self.r_macros_panel)
        except Exception as _rmac_ex:
            _rmac_err = QLabel(f"No se pudo cargar Macros R:\n{_rmac_ex}")
            _rmac_err.setWordWrap(True)
            self.macros_stack.addWidget(_rmac_err)
        self.tabs.addTab(self.macros_stack, "Macros TikZ")
        self.tabs.setTabIcon(self.tabs.indexOf(self.macros_stack), _load_ide_icon("tikz.svg", _ide_theme))
        self._themed_tab_icons.append((self.macros_stack, "tikz.svg"))

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.editor)
        split.addWidget(self.tabs)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 5)
        self.setCentralWidget(split)
        self._update_sym_placeholders()
        self._sync_language_panels()

    def _current_templates(self) -> dict[str, str]:
        if self._language == "r":
            return R_ECONOMICS_TEMPLATES
        return ECONOMICS_TEMPLATES

    def _populate_templates(self):
        self.tpl_combo.blockSignals(True)
        while self.tpl_combo.count() > 1:
            self.tpl_combo.removeItem(1)
        header = "Plantillas R…" if self._language == "r" else "Plantillas economía…"
        self.tpl_combo.setItemText(0, header)
        for name in self._current_templates():
            self.tpl_combo.addItem(name, name)
        self.tpl_combo.setCurrentIndex(0)
        self.tpl_combo.blockSignals(False)

    def _on_language_changed(self, _idx: int):
        lang = self.lang_combo.currentData() or "python"
        auto_tpl = (not self._dirty) and (self._file_path is None)
        self.set_language(lang, load_default_template=auto_tpl)

    def set_language(self, language: str, *, load_default_template: bool = False):
        lang = "r" if str(language).strip().lower() == "r" else "python"
        changed = (lang != self._language)
        self._language = lang
        if hasattr(self, "lang_combo"):
            idx = self.lang_combo.findData(lang)
            if idx >= 0 and self.lang_combo.currentIndex() != idx:
                self.lang_combo.blockSignals(True)
                self.lang_combo.setCurrentIndex(idx)
                self.lang_combo.blockSignals(False)
        if hasattr(self, "editor"):
            self.editor.set_language(lang)
        if hasattr(self, "tpl_combo"):
            self._populate_templates()
        if load_default_template and changed:
            tpls = self._current_templates()
            if tpls:
                self.editor.setPlainText(next(iter(tpls.values())))
                self._set_dirty(False)
        self._update_title()
        self._sync_language_panels()
        self._refresh_deps_notice()

    def _sync_language_panels(self):
        is_r = (getattr(self, "_language", "python") == "r")
        osw = getattr(self, "options_stack", None)
        if osw is not None and osw.count() >= 2:
            osw.setCurrentIndex(1 if is_r else 0)
            idx = self.tabs.indexOf(osw)
            if idx >= 0:
                self.tabs.setTabText(idx, "Opciones R" if is_r else "Simbólico")
        msw = getattr(self, "macros_stack", None)
        if msw is not None and msw.count() >= 2:
            msw.setCurrentIndex(1 if is_r else 0)
            idx = self.tabs.indexOf(msw)
            if idx >= 0:
                self.tabs.setTabText(idx, "Macros R" if is_r else "Macros TikZ")

    def _insert_code_in_editor(self, code: str):
        snippet = (code or "").strip()
        if not snippet:
            return
        cur = self.editor.textCursor()
        if cur.position() > 0:
            if cur.atBlockStart():
                prev_blk = cur.block().previous()
                prefix = "\n" if (prev_blk.isValid() and prev_blk.text().strip()) else ""
            else:
                prefix = "\n\n"
        else:
            prefix = ""
        cur.insertText(prefix + snippet + "\n")
        self.editor.setTextCursor(cur)
        self.editor.setFocus()

    def _load_data_file_dialog(self) -> None:
        from PySide6.QtWidgets import QFileDialog as _QFD  # noqa: PLC0415

        is_r = getattr(self, "_language", "python") == "r"
        if is_r:
            flt = (
                "CSV / TSV (*.csv *.tsv *.txt);;"
                "CSV (*.csv);;"
                "TSV (*.tsv *.txt);;"
                "Datos econométricos (*.csv *.tsv *.txt *.xlsx *.xls *.dta *.sav *.rds *.RData *.json *.parquet);;"
                "Todos los archivos (*)"
            )
        else:
            flt = (
                "CSV / TSV (*.csv *.tsv *.txt);;"
                "CSV (*.csv);;"
                "TSV (*.tsv *.txt);;"
                "Datos tabulares (*.csv *.tsv *.txt *.xlsx *.xls *.parquet *.json);;"
                "Todos los archivos (*)"
            )
        cur_path = getattr(self, "_current_path", None)
        start_dir = getattr(self, "_last_data_dir", "") or (
            str(_DataPath(cur_path).parent) if cur_path else ""
        )
        chosen, _ = _QFD.getOpenFileName(self, "Cargar archivo de datos", start_dir, flt)
        if not chosen:
            return
        self._last_data_dir = str(_DataPath(chosen).parent)
        self._apply_data_file_path(chosen)

    def _apply_data_file_path(self, file_path: str) -> None:
        from PySide6.QtGui import QTextCursor as _QTC  # noqa: PLC0415

        lang = getattr(self, "_language", "python")
        code = self.editor.toPlainText()
        edit = _plan_data_path_edit(code, file_path, lang)
        fname = _DataPath(file_path).name
        if edit["mode"] == "replace":
            cur = self.editor.textCursor()
            u_start = len(code[: int(edit["start"])].encode("utf-16-le")) // 2
            u_end = len(code[: int(edit["end"])].encode("utf-16-le")) // 2
            cur.setPosition(u_start)
            cur.setPosition(u_end, _QTC.MoveMode.KeepAnchor)
            cur.insertText(str(edit["text"]))
            self.editor.setTextCursor(cur)
            self.editor.setFocus()
            self.statusBar().showMessage(f"Ruta actualizada ({edit['target']}): {fname}", 4000)
        else:
            self._insert_code_in_editor(str(edit["text"]))
            self.statusBar().showMessage(f"Carga insertada ({edit['target']}): {fname}", 4000)

    def _replace_editor_with_code(self, code: str):
        snippet = (code or "").strip()
        if not snippet or not self._confirm_discard():
            return
        self._file_path = None
        self.editor.setPlainText(snippet + "\n")
        self._set_dirty(False)
        self._update_title()

    def _run_r_snippet(self, code: str):
        if self._worker is not None and self._worker.isRunning():
            return
        snippet = (code or "").strip()
        if not snippet:
            return
        self._clear_old_plots()
        self.console.clear()
        self.run_meta_lbl.setText("Ejecutando snippet (R)…")
        self.act_run.setEnabled(False)
        self.act_stop.setEnabled(True)
        self.tabs.setCurrentIndex(0)
        cwd = str(self._file_path.parent) if self._file_path else None
        worker = ScriptWorker(
            snippet,
            self._plot_dir,
            cwd=cwd,
            timeout=30.0,
            parent=self,
            language="r",
        )
        self._worker = worker
        worker.finished_run.connect(self._on_run_finished)
        worker.start()

    def _compute_r_notice(self) -> tuple[bool, str]:
        if self._r_notice_cache is not None:
            return self._r_notice_cache
        try:
            import env_manager as _em  # noqa: PLC0415
            rep = _em.detect_quant_r(_em.load_config())
            if rep.status == "ready":
                res = (False, "")
            elif rep.status == "partial" and rep.missing:
                pkgs = ", ".join(rep.missing)
                vec = ", ".join(f"'{x}'" for x in rep.missing)
                res = (
                    True,
                    f"R listo (base). Paquetes opcionales ausentes: {pkgs} "
                    f"(install.packages(c({vec})))",
                )
            else:
                res = (True, rep.summary)
        except Exception:
            exe, err = _resolve_script_r()
            res = (False, "") if exe else (True, err or "Rscript no encontrado.")
        self._r_notice_cache = res
        return res

    def _refresh_deps_notice(self):
        if self._language == "r":
            show, msg = self._compute_r_notice()
            self.deps_lbl.setText(msg)
            self.deps_lbl.setVisible(show)
            return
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

    def _apply_sym_example(self, _idx: int = 0):
        data = self.sym_example.currentData()
        if not data:
            return
        mode, expr, vars_s, cons_s = data
        i = self.sym_mode.findData(mode)
        if i >= 0:
            self.sym_mode.setCurrentIndex(i)
        self.sym_expr.setText(expr)
        self.sym_vars.setText(vars_s)
        self.sym_cons.setText(cons_s)
        self._update_sym_placeholders()

    def _update_sym_placeholders(self):
        mode = self.sym_mode.currentData()
        needs_cons = mode in ("lagrangian", "bordered_hessian", "surplus")
        self.sym_cons.setEnabled(needs_cons)
        lbl_expr = getattr(self, "_sym_expr_lbl", None)
        lbl_vars = getattr(self, "_sym_vars_lbl", None)
        lbl_cons = getattr(self, "_sym_cons_lbl", None)
        if lbl_expr is not None:
            if mode == "surplus":
                lbl_expr.setText("Demanda P_d(q):")
            elif mode in ("solve", "jacobian"):
                lbl_expr.setText("Sistema F:")
            else:
                lbl_expr.setText("Expresión f:")
        if lbl_vars is not None:
            if mode == "integrate":
                lbl_vars.setText("Var [, a, b]:")
            elif mode == "series":
                lbl_vars.setText("Var [, x0, n]:")
            elif mode == "limit":
                lbl_vars.setText("Var, punto:")
            elif mode == "surplus":
                lbl_vars.setText("Var [, q*]:")
            else:
                lbl_vars.setText("Variables:")
        if lbl_cons is not None:
            lbl_cons.setText("Oferta P_s(q):" if mode == "surplus" else "Restricción g=0:")

        if mode == "integrate":
            self.sym_expr.setPlaceholderText("Ej. 100 - 2*q")
            self.sym_vars.setPlaceholderText("x  o  x, 0, 1")
        elif mode == "series":
            self.sym_expr.setPlaceholderText("Ej. log(1 + x) o exp(x)")
            self.sym_vars.setPlaceholderText("x, 0, 4")
        elif mode == "limit":
            self.sym_expr.setPlaceholderText("Ej. sin(x)/x o (1 + r/n)^n")
            self.sym_vars.setPlaceholderText("x, 0  o  n, oo")
        elif mode in ("solve", "jacobian"):
            self.sym_expr.setPlaceholderText("Separa ecuaciones con ';'  (ej. x + y = 10; x - y = 2)")
            self.sym_vars.setPlaceholderText("Ej. x, y")
        elif mode == "surplus":
            self.sym_expr.setPlaceholderText("Ej. 100 - 2*q  (o p = 100 - 2*q)")
            self.sym_vars.setPlaceholderText("q  o  q, 20")
            self.sym_cons.setPlaceholderText("Ej. 20 + 2*q")
        elif mode == "homogeneity":
            self.sym_expr.setPlaceholderText("Ej. K^a * L^(1-a) o (a*K^r + b*L^r)^(1/r)")
            self.sym_vars.setPlaceholderText("Ej. K, L")
        else:
            self.sym_expr.setPlaceholderText("Ej. x^a * y^(1-a) o p*q - c*q^2")
            self.sym_vars.setPlaceholderText("Ej. x, y")
            self.sym_cons.setPlaceholderText("Ej. px*x + py*y - m")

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
        for _rp in (getattr(self, 'r_options_panel', None), getattr(self, 'r_macros_panel', None)):
            if _rp is not None:
                _rp.set_theme(theme_name)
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
        tn = getattr(self, "_theme_name", "")
        target = tn if tn in ("claro", "sepia", "noche") else ("noche" if self._dark else "claro")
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
        ms = getattr(self, "macros_stack", None)
        tp = getattr(self, "tikz_panel", None)
        if ms is not None and tp is not None:
            ms.setCurrentWidget(tp)
            self.tabs.setCurrentWidget(ms)
        elif tp is not None:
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
        default_name = "Sin título.R" if self._language == "r" else "Sin título.py"
        name = self._file_path.name if self._file_path else default_name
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
            self,
            "Abrir script",
            start,
            "Scripts Python y R (*.py *.R *.r);;Python (*.py);;R (*.R *.r);;Todos (*)",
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
        ext = p.suffix.lower()
        if ext == ".r":
            self.set_language("r")
        elif ext == ".py":
            self.set_language("python")
        self._file_path = p
        self.editor.setPlainText(text)
        self._set_dirty(False)
        self._update_title()

    def _save_file(self, save_as: bool = False) -> bool:
        target = self._file_path
        if save_as or target is None:
            default_fn = "modelo.R" if self._language == "r" else "modelo.py"
            filt = (
                "R (*.R *.r);;Python (*.py);;Todos (*)"
                if self._language == "r"
                else "Python (*.py);;R (*.R *.r);;Todos (*)"
            )
            title = "Guardar script R" if self._language == "r" else "Guardar script Python"
            start = str(target) if target else str(Path.home() / default_fn)
            chosen, _ = QFileDialog.getSaveFileName(self, title, start, filt)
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
        tpls = self._current_templates()
        if not name or name not in tpls:
            return
        if not self._confirm_discard():
            self.tpl_combo.blockSignals(True)
            self.tpl_combo.setCurrentIndex(0)
            self.tpl_combo.blockSignals(False)
            return
        self._file_path = None
        self.editor.setPlainText(tpls[name])
        self._set_dirty(False)
        self.tpl_combo.blockSignals(True)
        self.tpl_combo.setCurrentIndex(0)
        self.tpl_combo.blockSignals(False)

    def _clear_old_plots(self):
        for pat in ("plot_*.png", "plot_*.pdf"):
            for old in Path(self._plot_dir).glob(pat):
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
        lang_tag = "R" if self._language == "r" else "Python"
        self.run_meta_lbl.setText(f"Ejecutando ({lang_tag})…")
        self.act_run.setEnabled(False)
        self.act_stop.setEnabled(True)
        self.tabs.setCurrentIndex(0)

        cwd = str(self._file_path.parent) if self._file_path else None
        timeout_s = 30.0 if self._language == "r" else 20.0
        worker = ScriptWorker(
            code,
            self._plot_dir,
            cwd=cwd,
            timeout=timeout_s,
            parent=self,
            language=self._language,
        )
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
            lim = int(round(res.get("timeout_s", 20)))
            status = f"Tiempo límite excedido ({lim} s)."
        elif res["ok"]:
            status = f"Completado en {res['elapsed_ms']:.0f} ms."
        else:
            status = f"Terminó con código {res['returncode']} ({res['elapsed_ms']:.0f} ms)."
        self.run_meta_lbl.setText(status)

        if res["latex_blocks"]:
            if _quant_r is not None:
                block = _quant_r.format_latex_blocks_for_output(res["latex_blocks"])
            else:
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
            self.plot_canvas.setText("Ejecuta un script (Python/matplotlib o R/plot/ggplot2) o usa arfex_plot().")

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
