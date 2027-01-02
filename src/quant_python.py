"""Núcleo puro (sin PySide6 ni PyMuPDF) para scripts y plantillas cuantitativas Python."""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

try:
    from quant_r import LATEX_TAG_RE as _LATEX_TAG_RE
    from quant_r import PLOT_TAG_RE as _PLOT_TAG_RE
except Exception:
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


def run_quant_script(
    code: str,
    plot_dir: str,
    *,
    cwd: str | None = None,
    timeout: float = 20.0,
    python_exe: str | None = None,
    language: str = "python",
    rscript_exe: str | None = None,
    resolve_python: Callable[[], tuple[str | None, str | None]] | None = None,
    resolve_r: Callable[[], tuple[str | None, str | None]] | None = None,
    quant_r_mod=None,
    is_cancelled: Callable[[], bool] | None = None,
    set_proc: Callable[[subprocess.Popen | None], None] | None = None,
    proc_lock=None,
    runner_preamble: str | None = None,
    pdf_companion_hook: str | None = None,
) -> dict[str, object]:
    """Ejecuta un script Python o R y devuelve el diccionario de resultados sin depender de Qt."""
    t0 = time.perf_counter()
    _qr = quant_r_mod
    if _qr is None:
        try:
            import quant_r as _qr  # noqa: PLC0415
        except Exception:
            _qr = None

    lang = "r" if str(language).strip().lower() == "r" else "python"
    if lang == "r":
        if rscript_exe:
            exe, exe_err = rscript_exe, None
        elif callable(resolve_r):
            exe, exe_err = resolve_r()
        elif _qr is not None:
            exe, exe_err = _qr.resolve_rscript_executable()
        else:
            exe = shutil.which("Rscript")
            exe_err = None if exe else "No se encontró 'Rscript' en el sistema."
        missing_msg = exe_err or "El motor R está deshabilitado o 'Rscript' no está disponible."
    else:
        if python_exe:
            exe, exe_err = python_exe, None
        else:
            _res_py = resolve_python or _resolve_script_python
            exe, exe_err = _res_py()
        missing_msg = exe_err or "El motor cuantitativo Python está deshabilitado o no disponible."

    if not exe:
        return {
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
            "timeout_s": timeout,
        }

    if is_cancelled is not None and is_cancelled():
        return {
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
            "timeout_s": timeout,
        }

    env = os.environ.copy()
    env["ARFEX_PLOT_DIR"] = plot_dir
    if lang == "r":
        if _qr is None:
            return {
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
                "timeout_s": timeout,
            }
        script_path, _ = _qr.prepare_r_execution(code, plot_dir)
        cmd = [exe, "--vanilla", str(script_path)]
    else:
        preamble = _RUNNER_PREAMBLE if runner_preamble is None else runner_preamble
        companion_hook = _ARFEX_PDF_COMPANION_HOOK if pdf_companion_hook is None else pdf_companion_hook
        script_path = Path(plot_dir) / "_arfex_run.py"
        script_path.write_text(
            preamble + "\n\n" + companion_hook + "\n\n" + code + "\n",
            encoding="utf-8",
        )
        env["MPLBACKEND"] = "Agg"
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = [exe, str(script_path)]

    run_cwd = cwd if (cwd and Path(cwd).is_dir()) else plot_dir
    timed_out = False
    stdout_raw = ""
    stderr_raw = ""
    returncode = -1
    lock_ctx = proc_lock if proc_lock is not None else contextlib.nullcontext()

    try:
        import signal as _signal  # noqa: PLC0415

        extra_kw = {"start_new_session": True} if sys.platform != "win32" else {}
        with lock_ctx:
            if is_cancelled is not None and is_cancelled():
                return {
                    "ok": False,
                    "cancelled": True,
                    "timed_out": False,
                    "returncode": -1,
                    "stdout": "",
                    "stderr": "",
                    "latex_blocks": [],
                    "plot_paths": [],
                    "elapsed_ms": (time.perf_counter() - t0) * 1000.0,
                }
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
            if set_proc is not None:
                set_proc(proc)
        try:
            stdout_raw, stderr_raw = proc.communicate(timeout=timeout)
            returncode = proc.returncode
        except subprocess.TimeoutExpired:
            timed_out = True
            pid = getattr(proc, "pid", None)
            try:
                if (
                    sys.platform != "win32"
                    and isinstance(pid, int)
                    and hasattr(os, "killpg")
                    and os.getpgid(pid) == pid
                ):
                    os.killpg(pid, _signal.SIGKILL)
                else:
                    proc.kill()
            except OSError:
                proc.kill()
            stdout_raw, stderr_raw = proc.communicate()
    except Exception as ex:
        stderr_raw = str(ex)
    finally:
        if set_proc is not None:
            set_proc(None)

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

    cancelled_now = bool(is_cancelled()) if is_cancelled is not None else False
    return {
        "ok": (returncode == 0 and not timed_out and not cancelled_now),
        "cancelled": cancelled_now,
        "timed_out": timed_out,
        "returncode": returncode,
        "stdout": clean_text,
        "stderr": stderr_raw.strip(),
        "latex_blocks": latex_blocks,
        "plot_paths": plot_paths,
        "elapsed_ms": elapsed_ms,
        "language": lang,
        "timeout_s": timeout,
    }
