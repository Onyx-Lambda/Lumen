"""Pruebas puras (sin Qt) para econ_tikz_macros."""
import math
import pytest

import econ_tikz_macros as etm


def test_build_tex_command_security_and_xdv():
    cmd = etm.build_tex_command("xelatex", "a.tex", "/tmp/out", to_xdv=True)
    assert "-no-shell-escape" in cmd
    assert "-interaction=nonstopmode" in cmd
    assert "-halt-on-error" in cmd
    assert "-no-pdf" in cmd
    with pytest.raises(ValueError):
        etm.build_tex_command("pdflatex", "a.tex", "/tmp/out", to_xdv=True)
    with pytest.raises(ValueError):
        etm.build_tex_command("latex_evil", "a.tex", "/tmp/out")


def test_wrap_standalone_uses_minipage_for_align():
    snippet = "\\begin{tikzpicture}\\end{tikzpicture}\n\\begin{align*}\na&=b\n\\end{align*}"
    doc = etm.wrap_standalone(snippet, engine="xelatex")
    assert "\\begin{minipage}" in doc
    assert "\\end{minipage}" in doc
    assert "varwidth" not in doc


def test_extract_tex_error_preserves_order():
    log = (
        "info line\n"
        "! Undefined control sequence.\n"
        "l.42 \\badcmd\n"
        "! Package pgfplots Error: boom.\n"
    )
    lines = etm.extract_tex_error(log).splitlines()
    assert lines[0] == "! Undefined control sequence."
    assert lines[1] == "l.42 \\badcmd"
    assert lines[2].startswith("! Package pgfplots Error:")


def test_custom_notation_labels_and_tikz():
    params = {
        "fn_name": "Y",
        "var_x": "K",
        "var_y": "L",
        "price_x_sym": "r",
        "price_y_sym": "w",
        "budget_sym": "C",
        "A": 2.0,
        "alpha": 0.3,
        "beta": 0.7,
        "px": 2.0,
        "py": 1.5,
        "income": 18.0,
    }
    info = etm.describe_macro("cobb_douglas_2d", params)
    assert info["is_homogeneous"] is True
    assert math.isclose(info["homogeneity_degree"], 1.0)
    assert "Y(K, L)" in info["formula_latex"]
    assert r"\frac{\partial Y}{\partial K}" in info["dx_latex"]
    assert r"\frac{\partial Y}{\partial L}" in info["dy_latex"]
    assert etm.format_param_label("{px} (precio de {vx})", info["notation"]) == "r (precio de K)"

    tikz = etm.generate_macro("cobb_douglas_2d", params)
    assert "xlabel={$K$}, ylabel={$L$}" in tikz
    assert "gnuplot" not in tikz.lower()
    assert "E^*(2.7,\\,8.4)" in tikz


def test_non_homogeneous_extra_term_and_derivatives_block():
    params = {
        "fn_name": "Y",
        "var_x": "K",
        "var_y": "L",
        "A": 1.0,
        "alpha": 0.4,
        "beta": 0.6,
        "extra_term": "+ 0.5*K + gamma*Z + 2",
        "extra_vars": {"gamma": 0.4, "Z": 3.0},
        "include_derivatives": True,
        "include_derivs_in_plot": True,
    }
    info = etm.describe_macro("cobb_douglas_2d", params)
    assert info["is_homogeneous"] is False
    assert "No homogénea" in info["homogeneity_label"]
    assert "0.5" in info["dx_num_latex"]
    assert "Z" in info["lhs_latex"]

    tikz = etm.generate_macro("cobb_douglas_2d", params)
    assert r"\begin{tikzpicture}" in tikz
    assert r"\begin{align*}" in tikz
    assert r"\frac{\partial Y}{\partial K}" in tikz
    assert r"\frac{\partial Y}{\partial L}" in tikz
    assert "rel axis cs:0.02,0.98" in tikz


def test_constant_extra_term_preserves_exact_optimum_xy():
    params = {
        "A": 1.0, "alpha": 0.4, "beta": 0.6,
        "px": 2.0, "py": 1.5, "income": 18.0,
        "extra_term": "+ 5",
    }
    info = etm.describe_macro("cobb_douglas_2d", params)
    assert info["is_homogeneous"] is False
    assert "conserva RMS" in info["homogeneity_label"]
    tikz = etm.generate_macro("cobb_douglas_2d", params)
    assert "E^*(3.6,\\,7.2)" in tikz


def test_quadratic_zero_coefficient_formatting():
    info = etm.describe_macro("quadratic_2d", {"a": -1.0, "b": -1.0, "c": 0.0, "d": 0.0, "e": 4.0})
    assert "0x" not in info["formula_num_latex"]
    assert "xy" not in info["formula_num_latex"]
    assert info["formula_num_latex"].endswith("+ 4y")


def test_ast_differentiation_matches_finite_differences():
    raw = "0.5*K + 0.1*K*L + gamma*ln(K) + exp(0.1*L)"
    tree = etm._ast_simplify(etm._parse_expr_ast(raw))
    dx_t = etm._ast_simplify(etm._ast_diff(tree, {"K", "x"}))
    dy_t = etm._ast_simplify(etm._ast_diff(tree, {"L", "y"}))
    env = {"K": 2.3, "L": 1.9, "x": 2.3, "y": 1.9, "gamma": 0.4}
    h = 1e-6
    num_dx = (
        etm._eval_ast(tree, {**env, "K": 2.3 + h, "x": 2.3 + h})
        - etm._eval_ast(tree, {**env, "K": 2.3 - h, "x": 2.3 - h})
    ) / (2 * h)
    num_dy = (
        etm._eval_ast(tree, {**env, "L": 1.9 + h, "y": 1.9 + h})
        - etm._eval_ast(tree, {**env, "L": 1.9 - h, "y": 1.9 - h})
    ) / (2 * h)
    assert math.isclose(etm._eval_ast(dx_t, env), num_dx, rel_tol=1e-6)
    assert math.isclose(etm._eval_ast(dy_t, env), num_dy, rel_tol=1e-6)


@pytest.mark.parametrize(
    "bad_expr",
    [
        "__import__('os').system('echo 1')",
        "open('/etc/passwd')",
        "K.__class__",
        "lambda x: x",
    ],
)
def test_ast_rejects_unsafe_expressions(bad_expr):
    with pytest.raises(ValueError):
        etm._parse_expr_ast(bad_expr)


def test_all_macros_generate_and_sample():
    for mid in etm.MACROS_BY_ID:
        out = etm.generate_macro(mid, {"fn_name": "Y", "var_x": "K", "var_y": "L", "include_derivatives": True})
        assert r"\begin{tikzpicture}" in out
        assert r"\begin{align*}" in out
        data = etm.sample_for_matplotlib(mid, {"fn_name": "Y", "var_x": "K", "var_y": "L"}, grid_n=7, quiver_n=3)
        assert len(data["Z"]) == 7
        assert data["xlabel"] == "K"
        assert data["ylabel"] == "L"


def test_arfex_palette_themes_and_overrides():
    claro = etm.get_arfex_palette("claro")
    assert claro["bg"].startswith("#") and len(claro["bg"]) == 7

    sepia = etm.get_arfex_palette("papel")  # alias
    assert sepia == etm.get_arfex_palette("sepia")

    custom = etm.get_arfex_palette("noche", {"contract": "#11aa99"})
    assert custom["contract"] == "#11AA99"

    with pytest.raises(ValueError):
        etm.get_arfex_palette("tema_inexistente")
    with pytest.raises(ValueError):
        etm.get_arfex_palette("claro", {"bg": "no_es_hex"})


def test_edgeworth_contract_curve_and_lens_properties():
    params = {
        "K_bar": 10.0, "L_bar": 10.0,
        "A_x": 1.0, "alpha_x": 0.6, "beta_x": 0.4,
        "A_y": 1.0, "alpha_y": 0.3, "beta_y": 0.7,
        "K_x": 3.2, "L_x": 6.8,
    }
    d = etm._compute_edgeworth_fpp_data(params)

    # Igualdad exacta de TMST en todos los puntos interiores de la curva de contrato
    for k, l in d["contract_curve"][1:-1]:
        _, _, _, tx = etm._cd_sector(k, l, 1.0, 0.6, 0.4)
        _, _, _, ty = etm._cd_sector(10.0 - k, 10.0 - l, 1.0, 0.3, 0.7)
        assert math.isclose(tx, ty, rel_tol=1e-6, abs_tol=1e-6)

    # Punto ineficiente -> lente no vacía y eficiencia radial en (0, 1)
    assert not d["is_efficient"]
    assert d["lens_interval"] is not None
    assert len(d["pareto_lens"]) >= 20
    assert 0.0 < d["efficiency"] < 1.0
    assert math.isclose(d["y_eff"] / d["x_eff"], d["y0"] / d["x0"], rel_tol=1e-5)

    # Punto sobre la curva de contrato -> lente vacía y eficiencia radial == 1
    l_star = etm._contract_curve_l(4.0, 10.0, 10.0, 0.6 / 0.4, 0.3 / 0.7)
    d_eff = etm._compute_edgeworth_fpp_data({**params, "K_x": 4.0, "L_x": l_star})
    assert d_eff["is_efficient"] is True
    assert d_eff["pareto_lens"] == []
    assert math.isclose(d_eff["efficiency"], 1.0, rel_tol=1e-5)


def test_edgeworth_fpp_tikz_uses_arfex_colors_and_two_axes():
    tikz = etm.generate_macro(
        "edgeworth_fpp_2d",
        {
            "theme": "noche",
            "arfex_colors": {"accent": "ff5533"},
            "show_ref_fpp": True,
            "include_derivatives": True,
        },
    )
    assert tikz.count(r"\begin{axis}[") == 2
    assert "name=edgeworth_ax," in tikz
    assert r"\definecolor{arfexAccent}{HTML}{FF5533}" in tikz
    assert "groupplot" not in tikz
    assert "gnuplot" not in tikz.lower()
    assert r"\begin{align*}" in tikz
    assert r"\text{TMT}" in tikz


def test_ces_perfect_substitutes_corners_tie_and_near_one():
    # Esquina en y (alpha/px < (1-alpha)/py)
    tikz_y = etm.generate_macro(
        "ces_2d",
        {"rho": 1.0, "alpha": 0.5, "px": 2.0, "py": 1.5, "income": 18.0},
    )
    assert "E^*(0,\\,12)" in tikz_y
    assert "solución de esquina en (0, 12)" in tikz_y
    assert r"\sigma=\infty" in tikz_y
    curve_lines = [ln for ln in tikz_y.splitlines() if "violet" in ln]
    assert curve_lines and all("smooth" not in ln for ln in curve_lines)

    # Tolerancia cerca de rho = 1 (no debe lanzar ZeroDivisionError por 0**(-eps))
    tikz_near = etm.generate_macro(
        "ces_2d",
        {"rho": 1.0 - 1e-12, "alpha": 0.5, "px": 2.0, "py": 1.5, "income": 18.0},
    )
    assert "E^*(0,\\,12)" in tikz_near
    assert r"\sigma=\infty" in tikz_near

    # Esquina en x (alpha/px > (1-alpha)/py)
    tikz_x = etm.generate_macro(
        "ces_2d",
        {"rho": 1.0, "alpha": 0.7, "px": 2.0, "py": 1.5, "income": 18.0},
    )
    assert "E^*(9,\\,0)" in tikz_x
    assert "solución de esquina en (9, 0)" in tikz_x

    # Empate (infinitos óptimos sobre la recta presupuestaria)
    tikz_tie = etm.generate_macro(
        "ces_2d",
        {"rho": 1.0, "alpha": 0.5, "px": 2.0, "py": 2.0, "income": 16.0},
    )
    assert "infinitos óptimos" in tikz_tie
    assert "E^*(4,\\,4)" in tikz_tie

    # Fórmula simbólica sin exponentes ^1 innecesarios
    info = etm.describe_macro("ces_2d", {"rho": 1.0, "alpha": 0.4})
    assert info["is_homogeneous"] is True
    assert math.isclose(info["homogeneity_degree"], 1.0)
    assert "sustitutos perfectos" in info["homogeneity_label"]
    assert "^" not in info["formula_num_latex"]
    assert "0.4" in info["dx_num_latex"] and "0.6" in info["dy_num_latex"]


def test_leontief_eval_regimes_kink_and_validation():
    assert etm._leontief_eval(1.0, 3.0, 2.0, 1.0, 2.0) == (2.0, 2.0, 0.0)
    assert etm._leontief_eval(3.0, 2.0, 2.0, 1.0, 2.0) == (2.0, 0.0, 1.0)
    assert etm._leontief_eval(2.0, 4.0, 2.0, 1.0, 2.0) == (4.0, 0.0, 0.0)  # vértice

    for bad in ((0.0, 1.0, 1.0), (1.0, -1.0, 1.0), (1.0, 1.0, 0.0)):
        with pytest.raises(ValueError):
            etm._leontief_eval(1.0, 1.0, *bad)


def test_leontief_2d_optimum_ray_constant_shift_and_sampling():
    info = etm.describe_macro("leontief_2d")
    assert info["is_homogeneous"] is True
    assert math.isclose(info["homogeneity_degree"], 1.0)
    assert r"\min" in info["formula_latex"]
    assert r"\begin{cases}" in info["dx_latex"]
    assert r"\begin{cases}" in info["dy_latex"]

    tikz = etm.generate_macro(
        "leontief_2d",
        {"A": 1.0, "a": 1.0, "b": 1.5, "px": 2.0, "py": 1.5, "income": 18.0},
    )
    assert "E^*(4.24,\\,6.35)" in tikz
    assert r"\frac{1.5}{1}x" in tikz
    iso_lines = [ln for ln in tikz.splitlines() if "blue!" in ln]
    assert iso_lines and all("smooth" not in ln for ln in iso_lines)

    tikz_no_ray = etm.generate_macro("leontief_2d", {"show_ray": False})
    assert r"\frac{1.5}{1}x" not in tikz_no_ray

    # Óptimo entero exacto en el vértice
    tikz_int = etm.generate_macro(
        "leontief_2d",
        {"A": 2.0, "a": 1.0, "b": 2.0, "px": 2.0, "py": 1.0, "income": 16.0},
    )
    assert "E^*(4,\\,8)" in tikz_int

    # Constante aditiva conserva la senda de expansión y el (x*, y*)
    shift_params = {"extra_term": "+ 5", "px": 2.0, "py": 1.5, "income": 18.0}
    info_shift = etm.describe_macro("leontief_2d", shift_params)
    assert info_shift["is_homogeneous"] is False
    assert "conserva senda" in info_shift["homogeneity_label"]
    assert "E^*(4.24,\\,6.35)" in etm.generate_macro("leontief_2d", shift_params)

    # Muestreo sin NaNs incluso incluyendo x = 0, y = 0
    data = etm.sample_for_matplotlib("leontief_2d", grid_n=9, quiver_n=5)
    assert all(math.isfinite(v) for row in data["Z"] for v in row)
    assert all(math.isfinite(v) for row in data["U"] for v in row)
    assert all(math.isfinite(v) for row in data["V"] for v in row)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ln", "ln"),
        ("LOG", "ln"),
        ("sqrt", "sqrt"),
        ("raíz", "sqrt"),
        ("raiz", "sqrt"),
        ("pow", "pow"),
        ("potencia", "pow"),
        ("power", "pow"),
    ],
)
def test_quasilineal_g_kind_aliases(raw, expected):
    assert etm._normalize_g_kind(raw) == expected


@pytest.mark.parametrize("g_kind", ["ln", "sqrt", "pow"])
def test_quasilineal_eval_matches_finite_differences(g_kind):
    x, y, A, b, alpha, h = 2.3, 1.9, 4.0, 1.5, 0.25, 1e-6
    _, gx, gy = etm._quasilineal_eval(x, y, A, b, g_kind, alpha)
    f_plus = etm._quasilineal_eval(x + h, y, A, b, g_kind, alpha)[0]
    f_minus = etm._quasilineal_eval(x - h, y, A, b, g_kind, alpha)[0]
    assert math.isclose(gx, (f_plus - f_minus) / (2 * h), rel_tol=1e-6)
    assert math.isclose(gy, b, rel_tol=1e-12)


def test_quasilineal_eval_boundary_and_validation():
    assert etm._quasilineal_eval(0.0, 2.0, 4.0, 1.5, "sqrt", 0.5) == (3.0, float("inf"), 1.5)
    assert etm._quasilineal_eval(0.0, 2.0, 4.0, 1.5, "pow", 0.5) == (3.0, float("inf"), 1.5)

    with pytest.raises(ValueError):
        etm._quasilineal_eval(0.0, 2.0, 4.0, 1.5, "ln", 0.5)
    with pytest.raises(ValueError):
        etm._normalize_g_kind("exp")
    with pytest.raises(ValueError):
        etm._quasilineal_eval(1.0, 1.0, 0.0, 1.0, "ln", 0.5)
    with pytest.raises(ValueError):
        etm._quasilineal_eval(1.0, 1.0, 1.0, 0.0, "ln", 0.5)
    for bad_alpha in (0.0, 1.0, 1.2):
        with pytest.raises(ValueError):
            etm._quasilineal_eval(1.0, 1.0, 4.0, 1.0, "pow", bad_alpha)


def test_quasilineal_2d_interior_corner_and_sampling():
    info = etm.describe_macro("quasilineal_2d", {"g_kind": "ln"})
    assert info["is_homogeneous"] is False
    assert info["homogeneity_degree"] is None
    assert "cuasilineal" in info["homogeneity_label"]

    # ln: interior vs esquina
    ql_int = etm.generate_macro(
        "quasilineal_2d",
        {"g_kind": "ln", "A": 4.0, "b": 1.0, "px": 2.0, "py": 1.5, "income": 18.0},
    )
    assert "E^*(3,\\,8)" in ql_int and "(esquina)" not in ql_int
    assert r"\text{int}}=3" in ql_int

    ql_corner = etm.generate_macro(
        "quasilineal_2d",
        {"g_kind": "ln", "A": 4.0, "b": 1.0, "px": 2.0, "py": 1.5, "income": 4.0},
    )
    assert "E^*(2,\\,0)" in ql_corner and "(esquina)" in ql_corner
    assert "solución de esquina" in ql_corner

    ql_no_path = etm.generate_macro("quasilineal_2d", {"show_income_path": False})
    assert r"\text{int}" not in ql_no_path

    # sqrt: interior (x*=4, y*=4) vs esquina (x*=3, y*=0)
    sqrt_int = etm.generate_macro(
        "quasilineal_2d",
        {"g_kind": "sqrt", "A": 4.0, "b": 1.0, "px": 2.0, "py": 2.0, "income": 16.0},
    )
    assert "E^*(4,\\,4)" in sqrt_int and "(esquina)" not in sqrt_int

    sqrt_corner = etm.generate_macro(
        "quasilineal_2d",
        {"g_kind": "sqrt", "A": 4.0, "b": 1.0, "px": 2.0, "py": 2.0, "income": 6.0},
    )
    assert "E^*(3,\\,0)" in sqrt_corner and "(esquina)" in sqrt_corner

    # pow (alpha != 0.5): alpha=0.75 -> x_int=1
    pow_int = etm.generate_macro(
        "quasilineal_2d",
        {"g_kind": "pow", "alpha": 0.75, "A": 4.0, "b": 1.0, "px": 3.0, "py": 1.0, "income": 9.0},
    )
    assert "E^*(1,\\,6)" in pow_int and "(esquina)" not in pow_int

    pow_corner = etm.generate_macro(
        "quasilineal_2d",
        {"g_kind": "pow", "alpha": 0.75, "A": 4.0, "b": 1.0, "px": 3.0, "py": 1.0, "income": 1.5},
    )
    assert "E^*(0.5,\\,0)" in pow_corner and "(esquina)" in pow_corner

    # Muestreo para las tres formas con derivada en y constante == b
    for g_kind in ("ln", "sqrt", "pow"):
        data = etm.sample_for_matplotlib(
            "quasilineal_2d",
            {"g_kind": g_kind, "b": 1.5},
            grid_n=9,
            quiver_n=5,
        )
        assert all(math.isfinite(v) for row in data["Z"] for v in row)
        assert all(math.isclose(v, 1.5) for row in data["V"] for v in row)
def _assert_finite_numbers(obj, path: str = "root") -> None:
    if isinstance(obj, bool) or obj is None or isinstance(obj, str):
        return
    if isinstance(obj, (int, float)):
        assert math.isfinite(obj), f"Valor no finito en {path}: {obj!r}"
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            _assert_finite_numbers(v, f"{path}[{k!r}]")
        return
    if isinstance(obj, (list, tuple)):
        for idx, v in enumerate(obj):
            _assert_finite_numbers(v, f"{path}[{idx}]")


def test_catalog_describe_generate_and_sample_complete():
    expected_ids = {
        "cobb_douglas_2d",
        "ces_2d",
        "quadratic_2d",
        "custom_2d",
        "cobb_douglas_3d",
        "ces_3d",
        "quadratic_3d",
        "custom_3d",
        "edgeworth_produccion_2d",
        "fpp_2d",
        "edgeworth_fpp_2d",
        "leontief_2d",
        "quasilineal_2d",
    }
    catalog_ids = [m.macro_id for m in etm.MACROS]
    assert len(catalog_ids) == len(set(catalog_ids))
    assert set(catalog_ids) == set(etm.MACROS_BY_ID.keys())
    assert expected_ids.issubset(etm.MACROS_BY_ID.keys())

    for macro in etm.MACROS:
        defaults = {p.key: p.default for p in macro.params}

        info_none = etm.describe_macro(macro.macro_id)
        assert isinstance(info_none, dict) and info_none
        _assert_finite_numbers(info_none, f"describe_none:{macro.macro_id}")

        info = etm.describe_macro(macro.macro_id, defaults)
        assert isinstance(info, dict) and info
        _assert_finite_numbers(info, f"describe:{macro.macro_id}")

        code = etm.generate_macro(macro.macro_id, defaults)
        assert isinstance(code, str)
        assert r"\begin{tikzpicture}" in code and r"\end{tikzpicture}" in code

        sampled = etm.sample_for_matplotlib(
            macro.macro_id, defaults, grid_n=9, quiver_n=5
        )
        assert isinstance(sampled, dict) and sampled
        _assert_finite_numbers(sampled, f"sample:{macro.macro_id}")


def test_edgeworth_fpp_describe_and_sample_all_themes():
    for macro_id in ("edgeworth_produccion_2d", "fpp_2d", "edgeworth_fpp_2d"):
        for theme in ("claro", "sepia", "noche"):
            params = {"theme": theme}
            info = etm.describe_macro(macro_id, params)
            assert isinstance(info, dict) and info
            _assert_finite_numbers(info, f"describe:{macro_id}:{theme}")

            code = etm.generate_macro(macro_id, params)
            assert r"\begin{tikzpicture}" in code and r"\end{tikzpicture}" in code

            sampled = etm.sample_for_matplotlib(
                macro_id, params, grid_n=9, quiver_n=5
            )
            assert isinstance(sampled, dict) and sampled
            _assert_finite_numbers(sampled, f"sample:{macro_id}:{theme}")


def test_leontief_and_quasilineal_describe_macro():
    leo = etm.describe_macro(
        "leontief_2d",
        {"a": 1.0, "b": 1.5, "px": 2.0, "py": 1.5, "income": 18.0},
    )
    assert isinstance(leo, dict) and leo
    _assert_finite_numbers(leo, "describe:leontief_2d")

    for g_kind in ("ln", "sqrt", "pow"):
        ql = etm.describe_macro("quasilineal_2d", {"g_kind": g_kind})
        assert isinstance(ql, dict) and ql
        _assert_finite_numbers(ql, f"describe:quasilineal_2d:{g_kind}")
def test_cournot_stackelberg_regimes_and_tangency():
    # Simétrico: a=100, b=1, c1=c2=20
    sym = etm.describe_macro("cournot_stackelberg_2d", {"a": 100.0, "b": 1.0, "c1": 20.0, "c2": 20.0})["cournot"]
    assert math.isclose(sym["q1_n"], 80.0 / 3.0) and math.isclose(sym["q2_n"], 80.0 / 3.0)
    assert math.isclose(sym["q1_s"], 40.0) and math.isclose(sym["q2_s"], 20.0)
    assert sym["pi1_s"] > sym["pi1_n"] and sym["pi2_s"] < sym["pi2_n"]
    assert sym["cartel"] is not None and math.isclose(sym["cartel"]["q1"], 20.0)

    # Asimétrico interior: c1=10, c2=25
    asy = etm.describe_macro("cournot_stackelberg_2d", {"a": 100.0, "b": 1.0, "c1": 10.0, "c2": 25.0})["cournot"]
    assert math.isclose(asy["q1_n"], 35.0) and math.isclose(asy["q2_n"], 20.0)
    assert math.isclose(asy["q1_s"], 52.5) and math.isclose(asy["q2_s"], 11.25)
    assert asy["cartel"] is None

    # Disuasión: c1=10, c2=50 -> q1_det=50, q2_s=0
    det = etm.describe_macro("cournot_stackelberg_2d", {"a": 100.0, "b": 1.0, "c1": 10.0, "c2": 50.0})["cournot"]
    assert det["stack_regime"] == "disuasion"
    assert math.isclose(det["q1_s"], 50.0) and math.isclose(det["q2_s"], 0.0)

    # Monopolio natural de la líder: c1=10, c2=60 -> q1_m=45, q2_s=0
    mon = etm.describe_macro("cournot_stackelberg_2d", {"a": 100.0, "b": 1.0, "c1": 10.0, "c2": 60.0})["cournot"]
    assert mon["stack_regime"] == "monopolio_firma1"
    assert math.isclose(mon["q1_s"], 45.0) and math.isclose(mon["q2_s"], 0.0)

    tex = etm.generate_macro("cournot_stackelberg_2d", {"include_derivatives": True})
    assert r"\begin{tikzpicture}" in tex and r"\begin{align*}" in tex

    with pytest.raises(ValueError):
        etm.generate_macro("cournot_stackelberg_2d", {"a": 20.0, "c1": 25.0})


def test_phillips_curve_tradeoff_shift_and_validation():
    d = etm.describe_macro(
        "phillips_2d",
        {"pi_e": 3.0, "u_n": 5.0, "alpha": 0.8, "shock": 0.0, "delta_pi_e": 2.0, "u_target": 3.5},
    )["phillips"]
    assert d["pt_a"] == (5.0, 3.0)
    assert math.isclose(d["pt_b"][1], 4.2)
    assert d["pt_c"] == (5.0, 5.0)
    assert math.isclose(d["sacrifice_ratio"], 1.25)

    tex = etm.generate_macro("phillips_2d", {"theme": "noche", "include_derivatives": True})
    assert r"\begin{tikzpicture}" in tex and r"\begin{align*}" in tex
    assert "CP$_0$" in tex and "CP$_1$" in tex

    with pytest.raises(ValueError):
        etm.generate_macro("phillips_2d", {"alpha": 0.0})


def test_slutsky_hicks_identities_and_price_regimes():
    # Bajada de precio (normal good): ES > 0, ER > 0, U(B_H)=U(A), U(B_S)>U(A)
    d = etm.describe_macro(
        "slutsky_hicks_2d",
        {"alpha": 0.4, "px0": 4.0, "px1": 1.5, "py": 2.0, "income": 24.0},
    )["slutsky"]
    assert math.isclose(d["es_h"] + d["er_h"], d["et_x"], rel_tol=1e-9)
    assert math.isclose(d["es_s"] + d["er_s"], d["et_x"], rel_tol=1e-9)
    assert math.isclose(d["u_bh"], d["u_a"], rel_tol=1e-9)
    assert d["u_bs"] > d["u_a"] and d["m_s"] > d["m_h"]
    assert d["es_h"] > 0 and d["er_h"] > 0 and d["es_s"] > 0 and d["er_s"] > 0
    assert math.isclose(d["px1"] * d["A"][0] + d["py"] * d["A"][1], d["m_s"], rel_tol=1e-9)

    # Subida de precio: efectos negativos
    up = etm.describe_macro(
        "slutsky_hicks_2d",
        {"alpha": 0.4, "px0": 1.5, "px1": 4.0, "py": 2.0, "income": 24.0, "method": "hicksiana"},
    )["slutsky"]
    assert up["method"] == "hicks"
    assert up["es_h"] < 0 and up["er_h"] < 0 and up["et_x"] < 0

    # Sin cambio de precio: degenerado estable
    eq = etm.describe_macro(
        "slutsky_hicks_2d",
        {"alpha": 0.4, "px0": 2.0, "px1": 2.0, "py": 2.0, "income": 24.0},
    )["slutsky"]
    assert math.isclose(eq["et_x"], 0.0, abs_tol=1e-9)

    tex = etm.generate_macro("slutsky_hicks_2d", {"method": "both", "include_derivatives": True})
    assert r"\begin{tikzpicture}" in tex and r"\begin{align*}" in tex

    with pytest.raises(ValueError):
        etm.generate_macro("slutsky_hicks_2d", {"alpha": 1.0})
