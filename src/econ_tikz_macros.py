"""Catálogo puro de macros TikZ/pgfplots para economía (2D/3D) y utilidades de compilación segura.

Sin dependencias de PySide6, PyMuPDF ni matplotlib para poder probarse en CI solo con pytest.
Incluye:
- Notación personalizable de función y variables (p. ej. U(x,y), Y(K,L), π(q₁,q₂), etc.).
- Términos extra / no homogéneos y variables exógenas adicionales (ceteris paribus)
  con evaluador y derivador simbólico basados en AST seguro (sin eval()).
- Extracción de curvas de nivel por Marching Squares puro en Python cuando hay términos extra
  o funciones personalizadas.
- Cálculo y formateo LaTeX/HTML de la función, homogeneidad y ambas derivadas parciales.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
import hashlib
import math
import re
import shutil
from typing import Any, Callable


SUPPORTED_ENGINES = ("pdflatex", "xelatex", "lualatex")
DEFAULT_TIMEOUT_SECONDS = 20

_FULL_DOC_RE = re.compile(r"\\documentclass(?:\[[^\]]*\])?\{[^}]+\}")
_BEGIN_DOC_RE = re.compile(r"\\begin\{document\}")
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LATEX_SYM_RE = re.compile(r"^[A-Za-z0-9_\\{}^+\-]+$")

_GREEK_LATEX_TO_UNICODE = {
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\delta": "δ",
    r"\theta": "θ",
    r"\lambda": "λ",
    r"\mu": "μ",
    r"\pi": "π",
    r"\rho": "ρ",
    r"\sigma": "σ",
    r"\phi": "φ",
    r"\omega": "ω",
    r"\Pi": "Π",
    r"\Phi": "Φ",
    r"\Omega": "Ω",
}

_GREEK_NAME_TO_LATEX = {
    "alpha": r"\alpha",
    "beta": r"\beta",
    "gamma": r"\gamma",
    "delta": r"\delta",
    "theta": r"\theta",
    "lambda": r"\lambda",
    "mu": r"\mu",
    "pi": r"\pi",
    "rho": r"\rho",
    "sigma": r"\sigma",
    "phi": r"\phi",
    "omega": r"\omega",
}

_SAFE_FUNCS: dict[str, Callable[[float], float]] = {
    "ln": math.log,
    "log": math.log,
    "exp": math.exp,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "abs": abs,
}


@dataclass(frozen=True)
class Notation:
    """Símbolos personalizables para la función, variables, parámetros y precios."""

    fn_name: str = "U"
    var_x: str = "x"
    var_y: str = "y"
    scale_sym: str = "A"
    exp_x_sym: str = r"\alpha"
    exp_y_sym: str = r"\beta"
    rho_sym: str = r"\rho"
    price_x_sym: str = "p_x"
    price_y_sym: str = "p_y"
    budget_sym: str = "M"


NOTATION_PRESETS: dict[str, Notation] = {
    "consumidor": Notation(
        fn_name="U",
        var_x="x",
        var_y="y",
        scale_sym="A",
        exp_x_sym=r"\alpha",
        exp_y_sym=r"\beta",
        rho_sym=r"\rho",
        price_x_sym="p_x",
        price_y_sym="p_y",
        budget_sym="M",
    ),
    "produccion": Notation(
        fn_name="Y",
        var_x="K",
        var_y="L",
        scale_sym="A",
        exp_x_sym=r"\alpha",
        exp_y_sym=r"\beta",
        rho_sym=r"\rho",
        price_x_sym="r",
        price_y_sym="w",
        budget_sym="C",
    ),
    "beneficio": Notation(
        fn_name=r"\pi",
        var_x="q_1",
        var_y="q_2",
        scale_sym="A",
        exp_x_sym=r"\alpha",
        exp_y_sym=r"\beta",
        rho_sym=r"\rho",
        price_x_sym="p_1",
        price_y_sym="p_2",
        budget_sym="B",
    ),
}


@dataclass(frozen=True)
class MacroParam:
    key: str
    label: str
    default: float | int | bool | str
    kind: str = "float"  # "float" | "int" | "bool" | "str"
    min_value: float | None = None
    max_value: float | None = None
    help_text: str = ""


@dataclass(frozen=True)
class EconMacro:
    macro_id: str
    title: str
    dimension: str  # "2D" | "3D"
    description: str
    params: tuple[MacroParam, ...]
    generator: Callable[[dict[str, Any]], str] = field(repr=False)


# ---------------------------------------------------------------------------
# Herramientas TeX y compilación segura
# ---------------------------------------------------------------------------

def detect_tex_tools() -> dict[str, str | None]:
    return {
        "pdflatex": shutil.which("pdflatex"),
        "xelatex": shutil.which("xelatex"),
        "lualatex": shutil.which("lualatex"),
        "dvisvgm": shutil.which("dvisvgm"),
    }


def pick_default_engine(tools: dict[str, str | None] | None = None) -> str | None:
    available = tools if tools is not None else detect_tex_tools()
    for name in ("xelatex", "pdflatex", "lualatex"):
        if available.get(name):
            return name
    return None


def build_tex_command(
    engine: str,
    tex_filename: str,
    output_dir: str,
    *,
    to_xdv: bool = False,
) -> list[str]:
    if engine not in SUPPORTED_ENGINES:
        raise ValueError(f"Motor TeX no soportado: {engine!r}. Usa uno de {SUPPORTED_ENGINES}.")
    cmd = [
        engine,
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-halt-on-error",
        f"-output-directory={output_dir}",
    ]
    if to_xdv:
        if engine != "xelatex":
            raise ValueError("La salida directa .xdv sin Ghostscript requiere xelatex.")
        cmd.append("-no-pdf")
    cmd.append(tex_filename)
    return cmd


def build_dvisvgm_command(xdv_or_dvi_path: str, svg_output_path: str) -> list[str]:
    return ["dvisvgm", "--no-fonts", "-o", svg_output_path, xdv_or_dvi_path]


def compute_cache_key(source: str, engine: str, output_format: str = "pdf") -> str:
    payload = f"v2|{engine}|{output_format}|{source}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def wrap_standalone(
    snippet: str,
    *,
    engine: str = "pdflatex",
    border: str = "6pt",
    use_pgfplots: bool = True,
    extra_preamble: str = "",
) -> str:
    cleaned = snippet.strip()
    if _FULL_DOC_RE.search(cleaned) and _BEGIN_DOC_RE.search(cleaned):
        return cleaned + "\n"

    needs_minipage = bool(re.search(r"\\begin\{(?:align\*?|equation\*?|gather\*?)\}", cleaned))
    lines = [f"\\documentclass[border={border}]{{standalone}}"]
    if engine == "pdflatex":
        lines.extend([
            "\\usepackage[utf8]{inputenc}",
            "\\usepackage[T1]{fontenc}",
        ])
    lines.extend([
        "\\usepackage{amsmath,amssymb}",
        "\\usepackage{tikz}",
        "\\usetikzlibrary{arrows.meta,calc}",
    ])
    if use_pgfplots:
        lines.extend([
            "\\usepackage{pgfplots}",
            "\\pgfplotsset{compat=1.18}",
        ])
    if extra_preamble.strip():
        lines.append(extra_preamble.strip())
    lines.append("\\begin{document}")
    if needs_minipage:
        lines.extend([
            "\\begin{minipage}{12.5cm}",
            "\\centering",
            cleaned,
            "\\end{minipage}",
        ])
    else:
        lines.append(cleaned)
    lines.extend(["\\end{document}", ""])
    return "\n".join(lines)


def extract_tex_error(log_text: str, max_lines: int = 8) -> str:
    if not log_text.strip():
        return "Error de compilación sin salida en el log."
    combined = re.compile(
        r"^(?:!.*|l\.\d+.*|.*(?:LaTeX Error|Package pgfplots Error|Undefined control sequence|Dimension too large).*)$"
    )
    matches: list[str] = []
    seen: set[str] = set()
    for raw_line in log_text.splitlines():
        line = raw_line.strip()
        if line and combined.match(line) and line not in seen:
            seen.add(line)
            matches.append(line)
            if len(matches) >= max_lines:
                break
    if matches:
        return "\n".join(matches)
    tail = [ln.strip() for ln in log_text.splitlines() if ln.strip()][-max_lines:]
    return "\n".join(tail)


# ---------------------------------------------------------------------------
# Utilidades de formato, notación y validación
# ---------------------------------------------------------------------------

def _fmt(val: float, digits: int = 4) -> str:
    if abs(val) < 1e-12:
        val = 0.0
    txt = f"{val:.{digits}f}".rstrip("0").rstrip(".")
    return txt if txt else "0"


def _format_linear_combo(terms: list[tuple[float, str]], digits: int = 2) -> str:
    parts: list[str] = []
    for coef, sym in terms:
        if abs(coef) < 1e-12:
            continue
        mag = _fmt(abs(coef), digits)
        body = sym if (sym and mag == "1") else f"{mag}{sym}"
        if not parts:
            parts.append(f"-{body}" if coef < 0 else body)
        else:
            parts.append(f" - {body}" if coef < 0 else f" + {body}")
    return "".join(parts) if parts else "0"


def _linspace(start: float, stop: float, count: int) -> list[float]:
    if count <= 1:
        return [start]
    step = (stop - start) / (count - 1)
    return [start + i * step for i in range(count)]


def _safe_float(raw: dict[str, Any], key: str, default: float) -> float:
    val = float(raw.get(key, default))
    if not math.isfinite(val):
        raise ValueError(f"El parámetro '{key}' debe ser finito.")
    return val


def _safe_int(raw: dict[str, Any], key: str, default: int, lo: int = 2, hi: int = 80) -> int:
    return max(lo, min(hi, int(raw.get(key, default))))


def _sanitize_symbol(raw: str | None, fallback: str) -> str:
    text = (raw or fallback).strip()
    if not text:
        return fallback
    if any(ch in text for ch in ("\n", "\r", "%", "$", "&", "#")):
        raise ValueError(f"Símbolo no válido: {text!r}")
    if text in _GREEK_NAME_TO_LATEX:
        return _GREEK_NAME_TO_LATEX[text]
    if not _LATEX_SYM_RE.match(text):
        raise ValueError(f"Símbolo no válido para LaTeX: {text!r}")
    return text


def _sym_to_html(sym: str) -> str:
    out = sym.strip()
    for lx, uc in _GREEK_LATEX_TO_UNICODE.items():
        out = out.replace(lx, uc)
    out = re.sub(r"_\{([^}]+)\}", r"<sub>\1</sub>", out)
    out = re.sub(r"_([A-Za-z0-9α-ωΑ-Ω]+)", r"<sub>\1</sub>", out)
    out = re.sub(r"\^\{([^}]+)\}", r"<sup>\1</sup>", out)
    out = re.sub(r"\^([A-Za-z0-9+\-]+)", r"<sup>\1</sup>", out)
    return out


def _sym_to_plain(sym: str) -> str:
    out = sym.strip()
    for lx, uc in _GREEK_LATEX_TO_UNICODE.items():
        out = out.replace(lx, uc)
    return out.replace("{", "").replace("}", "")


def _sym_to_ident(sym: str, fallback: str) -> str:
    plain = sym.strip().lstrip("\\")
    return plain if _IDENT_RE.match(plain) else fallback


def _get_notation(params: dict[str, Any]) -> Notation:
    base = params.get("notation")
    n = base if isinstance(base, Notation) else Notation()
    return Notation(
        fn_name=_sanitize_symbol(params.get("fn_name"), n.fn_name),
        var_x=_sanitize_symbol(params.get("var_x"), n.var_x),
        var_y=_sanitize_symbol(params.get("var_y"), n.var_y),
        scale_sym=_sanitize_symbol(params.get("scale_sym"), n.scale_sym),
        exp_x_sym=_sanitize_symbol(params.get("exp_x_sym"), n.exp_x_sym),
        exp_y_sym=_sanitize_symbol(params.get("exp_y_sym"), n.exp_y_sym),
        rho_sym=_sanitize_symbol(params.get("rho_sym"), n.rho_sym),
        price_x_sym=_sanitize_symbol(params.get("price_x_sym"), n.price_x_sym),
        price_y_sym=_sanitize_symbol(params.get("price_y_sym"), n.price_y_sym),
        budget_sym=_sanitize_symbol(params.get("budget_sym"), n.budget_sym),
    )


def _strip_leading_plus(expr: str) -> str:
    text = (expr or "").strip()
    while text.startswith("+"):
        text = text[1:].strip()
    return text


def parse_extra_vars(raw: Any) -> dict[str, float]:
    if isinstance(raw, dict):
        result: dict[str, float] = {}
        for k, v in raw.items():
            key = str(k).strip()
            if not _IDENT_RE.match(key):
                raise ValueError(f"Nombre de variable extra inválido: {key!r}")
            fval = float(v)
            if not math.isfinite(fval):
                raise ValueError(f"El valor de '{key}' debe ser finito.")
            result[key] = fval
        return result

    text = str(raw or "").strip()
    if not text:
        return {}
    result = {}
    for chunk in re.split(r"[,;\n]+", text):
        part = chunk.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"Formato inválido en variable extra: {part!r}. Usa nombre=valor (ej. Z=2).")
        name, val_str = part.split("=", 1)
        name = name.strip()
        if not _IDENT_RE.match(name):
            raise ValueError(f"Nombre de variable extra inválido: {name!r}.")
        val = float(val_str.strip())
        if not math.isfinite(val):
            raise ValueError(f"El valor de '{name}' debe ser finito.")
        result[name] = val
    return result


# ---------------------------------------------------------------------------
# Parser, evaluador, derivador simbólico y formateador AST seguro
# ---------------------------------------------------------------------------

def _parse_expr_ast(expr_str: str) -> ast.AST:
    cleaned = _strip_leading_plus(expr_str)
    if not cleaned:
        raise ValueError("Expresión vacía.")
    normalized = cleaned.replace("^", "**").replace("−", "-")
    try:
        tree = ast.parse(normalized, mode="eval").body
    except SyntaxError as exc:
        raise ValueError(
            f"Sintaxis inválida en '{expr_str}'. Usa '*' para multiplicar (ej. 0.5*K) y '^' o '**' para potencias."
        ) from exc
    _validate_ast(tree)
    return tree


def _validate_ast(node: ast.AST) -> None:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("Solo se permiten constantes numéricas.")
        if not math.isfinite(float(node.value)):
            raise ValueError("Las constantes deben ser finitas.")
        return
    if isinstance(node, ast.Name):
        if node.id.startswith("_"):
            raise ValueError(f"Identificador no permitido: {node.id!r}")
        return
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        _validate_ast(node.operand)
        return
    if isinstance(node, ast.BinOp) and isinstance(
        node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
    ):
        _validate_ast(node.left)
        _validate_ast(node.right)
        return
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
            fname = getattr(node.func, "id", "?")
            raise ValueError(
                f"Función no soportada: {fname!r}. Permitidas: {', '.join(sorted(_SAFE_FUNCS))}."
            )
        if len(node.args) != 1 or node.keywords:
            raise ValueError(f"'{node.func.id}' recibe exactamente 1 argumento posicional.")
        _validate_ast(node.args[0])
        return
    raise ValueError("Expresión no permitida: usa únicamente operaciones aritméticas y funciones matemáticas básicas.")


def _eval_ast(node: ast.AST, env: dict[str, float]) -> float:
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ValueError(
                f"Variable o parámetro desconocido: '{node.id}'. Añádelo en 'Variables extra' (ej. {node.id}=1)."
            )
        return float(env[node.id])
    if isinstance(node, ast.UnaryOp):
        val = _eval_ast(node.operand, env)
        return val if isinstance(node.op, ast.UAdd) else -val
    if isinstance(node, ast.BinOp):
        left = _eval_ast(node.left, env)
        right = _eval_ast(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            if abs(right) > 50.0:
                raise OverflowError("Exponente demasiado grande.")
            if left < 0 and abs(right - round(right)) > 1e-12:
                raise ValueError("Potencia fraccionaria de número negativo.")
            val = left ** right
            if isinstance(val, complex):
                raise ValueError("Resultado complejo no soportado.")
            return float(val)
    if isinstance(node, ast.Call):
        arg = _eval_ast(node.args[0], env)
        return float(_SAFE_FUNCS[node.func.id](arg))  # type: ignore[attr-defined]
    raise ValueError("Nodo AST no soportado.")


def _ast_vars(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _num_node(val: float) -> ast.AST:
    if val < 0:
        return ast.UnaryOp(op=ast.USub(), operand=ast.Constant(value=-val))
    return ast.Constant(value=val)


def _is_const(node: ast.AST, target: float | None = None) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return True if target is None else abs(float(node.value) - target) < 1e-12
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        if isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, (int, float)):
            val = -float(node.operand.value)
            return True if target is None else abs(val - target) < 1e-12
    return False


def _const_val(node: ast.AST) -> float:
    if isinstance(node, ast.Constant):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        return -float(node.operand.value)
    raise TypeError("No es constante")


def _ast_simplify(node: ast.AST) -> ast.AST:
    if isinstance(node, (ast.Constant, ast.Name)):
        return node
    if isinstance(node, ast.UnaryOp):
        op = _ast_simplify(node.operand)
        if _is_const(op):
            val = _const_val(op)
            return _num_node(val if isinstance(node.op, ast.UAdd) else -val)
        if isinstance(node.op, ast.UAdd):
            return op
        if isinstance(op, ast.UnaryOp) and isinstance(op.op, ast.USub):
            return op.operand
        return ast.UnaryOp(op=node.op, operand=op)
    if isinstance(node, ast.Call):
        return ast.Call(func=node.func, args=[_ast_simplify(a) for a in node.args], keywords=[])
    if isinstance(node, ast.BinOp):
        left = _ast_simplify(node.left)
        right = _ast_simplify(node.right)
        op = node.op
        if _is_const(left) and _is_const(right):
            lv, rv = _const_val(left), _const_val(right)
            try:
                if isinstance(op, ast.Add):
                    return _num_node(lv + rv)
                if isinstance(op, ast.Sub):
                    return _num_node(lv - rv)
                if isinstance(op, ast.Mult):
                    return _num_node(lv * rv)
                if isinstance(op, ast.Div) and abs(rv) > 1e-15:
                    return _num_node(lv / rv)
                if isinstance(op, ast.Pow) and abs(rv) < 20:
                    return _num_node(lv ** rv)
            except (OverflowError, ZeroDivisionError, ValueError):
                pass
        if isinstance(op, ast.Add):
            if _is_const(left, 0.0):
                return right
            if _is_const(right, 0.0):
                return left
        elif isinstance(op, ast.Sub):
            if _is_const(right, 0.0):
                return left
            if _is_const(left, 0.0):
                return _ast_simplify(ast.UnaryOp(op=ast.USub(), operand=right))
        elif isinstance(op, ast.Mult):
            if _is_const(left, 0.0) or _is_const(right, 0.0):
                return ast.Constant(value=0)
            if _is_const(left, 1.0):
                return right
            if _is_const(right, 1.0):
                return left
            if _is_const(left, -1.0):
                return _ast_simplify(ast.UnaryOp(op=ast.USub(), operand=right))
            if _is_const(right, -1.0):
                return _ast_simplify(ast.UnaryOp(op=ast.USub(), operand=left))
        elif isinstance(op, ast.Div):
            if _is_const(left, 0.0):
                return ast.Constant(value=0)
            if _is_const(right, 1.0):
                return left
        elif isinstance(op, ast.Pow):
            if _is_const(right, 0.0):
                return ast.Constant(value=1)
            if _is_const(right, 1.0):
                return left
        return ast.BinOp(left=left, op=op, right=right)
    return node


def _ast_diff(node: ast.AST, var_names: set[str]) -> ast.AST:
    if isinstance(node, ast.Constant):
        return ast.Constant(value=0)
    if isinstance(node, ast.Name):
        return ast.Constant(value=1 if node.id in var_names else 0)
    if isinstance(node, ast.UnaryOp):
        d = _ast_diff(node.operand, var_names)
        return d if isinstance(node.op, ast.UAdd) else ast.UnaryOp(op=ast.USub(), operand=d)
    if isinstance(node, ast.BinOp):
        u, v = node.left, node.right
        du = _ast_diff(u, var_names)
        dv = _ast_diff(v, var_names)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            return ast.BinOp(left=du, op=node.op, right=dv)
        if isinstance(node.op, ast.Mult):
            return ast.BinOp(
                left=ast.BinOp(left=du, op=ast.Mult(), right=v),
                op=ast.Add(),
                right=ast.BinOp(left=u, op=ast.Mult(), right=dv),
            )
        if isinstance(node.op, ast.Div):
            num = ast.BinOp(
                left=ast.BinOp(left=du, op=ast.Mult(), right=v),
                op=ast.Sub(),
                right=ast.BinOp(left=u, op=ast.Mult(), right=dv),
            )
            den = ast.BinOp(left=v, op=ast.Pow(), right=ast.Constant(value=2))
            return ast.BinOp(left=num, op=ast.Div(), right=den)
        if isinstance(node.op, ast.Pow):
            if not (_ast_vars(v) & var_names):
                exp_m1 = ast.BinOp(left=v, op=ast.Sub(), right=ast.Constant(value=1))
                return ast.BinOp(
                    left=ast.BinOp(left=v, op=ast.Mult(), right=ast.BinOp(left=u, op=ast.Pow(), right=exp_m1)),
                    op=ast.Mult(),
                    right=du,
                )
            ln_u = ast.Call(func=ast.Name(id="ln", ctx=ast.Load()), args=[u], keywords=[])
            term1 = ast.BinOp(left=dv, op=ast.Mult(), right=ln_u)
            term2 = ast.BinOp(left=v, op=ast.Mult(), right=ast.BinOp(left=du, op=ast.Div(), right=u))
            return ast.BinOp(left=node, op=ast.Mult(), right=ast.BinOp(left=term1, op=ast.Add(), right=term2))
    if isinstance(node, ast.Call):
        fname = node.func.id  # type: ignore[attr-defined]
        u = node.args[0]
        du = _ast_diff(u, var_names)
        if fname in ("ln", "log"):
            return ast.BinOp(left=du, op=ast.Div(), right=u)
        if fname == "exp":
            return ast.BinOp(left=node, op=ast.Mult(), right=du)
        if fname == "sqrt":
            den = ast.BinOp(left=ast.Constant(value=2), op=ast.Mult(), right=node)
            return ast.BinOp(left=du, op=ast.Div(), right=den)
        if fname == "sin":
            c = ast.Call(func=ast.Name(id="cos", ctx=ast.Load()), args=[u], keywords=[])
            return ast.BinOp(left=c, op=ast.Mult(), right=du)
        if fname == "cos":
            s = ast.Call(func=ast.Name(id="sin", ctx=ast.Load()), args=[u], keywords=[])
            return ast.BinOp(left=ast.UnaryOp(op=ast.USub(), operand=s), op=ast.Mult(), right=du)
        if fname == "abs":
            return ast.BinOp(left=ast.BinOp(left=u, op=ast.Div(), right=node), op=ast.Mult(), right=du)
    return ast.Constant(value=0)


def _prec(node: ast.AST) -> int:
    if isinstance(node, ast.BinOp):
        if isinstance(node.op, (ast.Add, ast.Sub)):
            return 1
        if isinstance(node.op, (ast.Mult, ast.Div)):
            return 2
        if isinstance(node.op, ast.Pow):
            return 4
    if isinstance(node, ast.UnaryOp):
        return 3
    return 5


def _ast_to_latex(node: ast.AST, sym_map: dict[str, str]) -> str:
    if isinstance(node, ast.Constant):
        return _fmt(float(node.value), 3)
    if isinstance(node, ast.Name):
        return sym_map.get(node.id, _GREEK_NAME_TO_LATEX.get(node.id, node.id))
    if isinstance(node, ast.UnaryOp):
        inner = _ast_to_latex(node.operand, sym_map)
        if isinstance(node.op, ast.UAdd):
            return inner
        if isinstance(node.operand, ast.BinOp) and isinstance(node.operand.op, (ast.Add, ast.Sub)):
            return f"-({inner})"
        return f"-{inner}"
    if isinstance(node, ast.Call):
        fname = node.func.id  # type: ignore[attr-defined]
        arg = _ast_to_latex(node.args[0], sym_map)
        if fname == "sqrt":
            return f"\\sqrt{{{arg}}}"
        if fname == "abs":
            return f"|{arg}|"
        return f"\\{fname}({arg})"
    if isinstance(node, ast.BinOp):
        op = node.op
        if isinstance(op, ast.Div):
            return f"\\frac{{{_ast_to_latex(node.left, sym_map)}}}{{{_ast_to_latex(node.right, sym_map)}}}"
        if isinstance(op, ast.Pow):
            lt = _ast_to_latex(node.left, sym_map)
            if _prec(node.left) < 4:
                lt = f"({lt})"
            return f"{lt}^{{{_ast_to_latex(node.right, sym_map)}}}"
        lt = _ast_to_latex(node.left, sym_map)
        rt = _ast_to_latex(node.right, sym_map)
        if isinstance(op, ast.Add):
            return f"{lt} - {rt[1:]}" if rt.startswith("-") else f"{lt} + {rt}"
        if isinstance(op, ast.Sub):
            if _prec(node.right) <= 1:
                rt = f"({rt})"
            return f"{lt} - {rt}"
        if isinstance(op, ast.Mult):
            if _prec(node.left) < 2:
                lt = f"({lt})"
            if _prec(node.right) < 2:
                rt = f"({rt})"
            return f"{lt} \\cdot {rt}"
    return "?"


def _ast_to_html(node: ast.AST, sym_map: dict[str, str]) -> str:
    if isinstance(node, ast.Constant):
        return _fmt(float(node.value), 3)
    if isinstance(node, ast.Name):
        s = sym_map.get(node.id, _GREEK_NAME_TO_LATEX.get(node.id, node.id))
        return _sym_to_html(s)
    if isinstance(node, ast.UnaryOp):
        inner = _ast_to_html(node.operand, sym_map)
        if isinstance(node.op, ast.UAdd):
            return inner
        if isinstance(node.operand, ast.BinOp) and isinstance(node.operand.op, (ast.Add, ast.Sub)):
            return f"-({inner})"
        return f"-{inner}"
    if isinstance(node, ast.Call):
        fname = node.func.id  # type: ignore[attr-defined]
        arg = _ast_to_html(node.args[0], sym_map)
        if fname == "sqrt":
            return f"√({arg})"
        if fname == "abs":
            return f"|{arg}|"
        return f"{fname}({arg})"
    if isinstance(node, ast.BinOp):
        op = node.op
        if isinstance(op, ast.Div):
            return f"({_ast_to_html(node.left, sym_map)})/({_ast_to_html(node.right, sym_map)})"
        if isinstance(op, ast.Pow):
            lt = _ast_to_html(node.left, sym_map)
            if _prec(node.left) < 4:
                lt = f"({lt})"
            return f"{lt}<sup>{_ast_to_html(node.right, sym_map)}</sup>"
        lt = _ast_to_html(node.left, sym_map)
        rt = _ast_to_html(node.right, sym_map)
        if isinstance(op, ast.Add):
            return f"{lt} - {rt[1:]}" if rt.startswith("-") else f"{lt} + {rt}"
        if isinstance(op, ast.Sub):
            if _prec(node.right) <= 1:
                rt = f"({rt})"
            return f"{lt} - {rt}"
        if isinstance(op, ast.Mult):
            if _prec(node.left) < 2:
                lt = f"({lt})"
            if _prec(node.right) < 2:
                rt = f"({rt})"
            return f"{lt}·{rt}"
    return "?"


def _build_env(
    x: float,
    y: float,
    params: dict[str, Any],
    notation: Notation,
    extra_vars: dict[str, float],
) -> dict[str, float]:
    env: dict[str, float] = dict(extra_vars)
    for k in ("A", "alpha", "beta", "rho", "a", "b", "c", "d", "e"):
        if k in params and params[k] is not None:
            try:
                env[k] = float(params[k])
            except (TypeError, ValueError):
                pass
    scale_id = _sym_to_ident(notation.scale_sym, "A")
    env.setdefault(scale_id, env.get("A", 1.0))
    env["x"] = x
    env["y"] = y
    env[_sym_to_ident(notation.var_x, "x")] = x
    env[_sym_to_ident(notation.var_y, "y")] = y
    return env


def _symbol_map(notation: Notation, extra_vars: dict[str, float]) -> dict[str, str]:
    m: dict[str, str] = {
        "x": notation.var_x,
        "y": notation.var_y,
        _sym_to_ident(notation.var_x, "x"): notation.var_x,
        _sym_to_ident(notation.var_y, "y"): notation.var_y,
        "A": notation.scale_sym,
        _sym_to_ident(notation.scale_sym, "A"): notation.scale_sym,
        "alpha": notation.exp_x_sym,
        "beta": notation.exp_y_sym,
        "rho": notation.rho_sym,
    }
    for k in extra_vars:
        m.setdefault(k, _GREEK_NAME_TO_LATEX.get(k, k))
    return m


def _compile_extra(
    params: dict[str, Any],
    notation: Notation,
) -> tuple[ast.AST | None, dict[str, float], bool]:
    raw_extra = _strip_leading_plus(str(params.get("extra_term", "")))
    extra_vars = parse_extra_vars(params.get("extra_vars", ""))
    if not raw_extra:
        return None, extra_vars, False
    tree = _ast_simplify(_parse_expr_ast(raw_extra))
    if _is_const(tree, 0.0):
        return None, extra_vars, False
    vx = _sym_to_ident(notation.var_x, "x")
    vy = _sym_to_ident(notation.var_y, "y")
    used = _ast_vars(tree)
    probe_env = _build_env(1.0, 1.0, params, notation, extra_vars)
    missing = sorted(v for v in used if v not in probe_env)
    if missing:
        raise ValueError(
            f"Faltan valores para {', '.join(missing)}. Añádelos en 'Variables extra' (ej. {missing[0]}=1)."
        )
    depends_xy = bool(used & {"x", "y", vx, vy})
    return tree, extra_vars, depends_xy


# ---------------------------------------------------------------------------
# Evaluadores base (analíticos) + combinación con término extra
# ---------------------------------------------------------------------------

def _cobb_douglas_eval(x: float, y: float, A: float, alpha: float, beta: float) -> tuple[float, float, float]:
    val = A * (x ** alpha) * (y ** beta)
    fx = A * alpha * (x ** (alpha - 1.0)) * (y ** beta)
    fy = A * beta * (x ** alpha) * (y ** (beta - 1.0))
    return val, fx, fy


def _ces_eval(x: float, y: float, alpha: float, rho: float) -> tuple[float, float, float]:
    if abs(rho) < 1e-6:
        return _cobb_douglas_eval(x, y, 1.0, alpha, 1.0 - alpha)
    inner = alpha * (x ** rho) + (1.0 - alpha) * (y ** rho)
    val = inner ** (1.0 / rho)
    factor = inner ** ((1.0 / rho) - 1.0)
    fx = factor * alpha * (x ** (rho - 1.0))
    fy = factor * (1.0 - alpha) * (y ** (rho - 1.0))
    return val, fx, fy


def _quad_eval(x: float, y: float, a: float, b: float, c: float, d: float, e: float) -> tuple[float, float, float]:
    val = a * x * x + b * y * y + c * x * y + d * x + e * y
    fx = 2.0 * a * x + c * y + d
    fy = 2.0 * b * y + c * x + e
    return val, fx, fy
    
_QUASILINEAL_G_ALIASES = {
    "ln": "ln",
    "log": "ln",
    "sqrt": "sqrt",
    "raiz": "sqrt",
    "raíz": "sqrt",
    "pow": "pow",
    "potencia": "pow",
    "power": "pow",
}


def _normalize_g_kind(raw: str | None) -> str:
    key = str(raw or "ln").strip().lower()
    if key not in _QUASILINEAL_G_ALIASES:
        raise ValueError(f"Forma g(x) no soportada: {raw!r}. Usa 'ln', 'sqrt' o 'pow'.")
    return _QUASILINEAL_G_ALIASES[key]


def _leontief_eval(x: float, y: float, A: float, a: float, b: float) -> tuple[float, float, float]:
    if A <= 0.0 or a <= 0.0 or b <= 0.0:
        raise ValueError("En Leontief, A, a y b deben ser > 0.")
    tx = x / a
    ty = y / b
    val = A * min(tx, ty)
    if abs(tx - ty) <= 1e-12 * max(1.0, abs(tx), abs(ty)):
        return val, 0.0, 0.0  # vértice (no diferenciable); _quiver_table_rows lo omite
    if tx < ty:
        return val, A / a, 0.0
    return val, 0.0, A / b


def _quasilineal_g_val(x: float, g_kind: str, alpha: float) -> float:
    if g_kind == "ln":
        if x <= 0.0:
            raise ValueError("ln(x) requiere x > 0.")
        return math.log(x)
    if g_kind == "sqrt":
        if x < 0.0:
            raise ValueError("sqrt(x) requiere x >= 0.")
        return math.sqrt(x)
    if x < 0.0:
        raise ValueError("x^alpha requiere x >= 0.")
    return x ** alpha


def _quasilineal_eval(
    x: float,
    y: float,
    A: float,
    b: float,
    g_kind: str,
    alpha: float,
) -> tuple[float, float, float]:
    if A <= 0.0 or b <= 0.0:
        raise ValueError("En cuasilineal, A y b deben ser > 0.")
    if g_kind == "pow" and not (0.0 < alpha < 1.0):
        raise ValueError("En cuasilineal con potencia, alpha debe estar en (0, 1).")
    val = A * _quasilineal_g_val(x, g_kind, alpha) + b * y
    if g_kind == "ln":
        gx = A / x
    elif g_kind == "sqrt":
        gx = float("inf") if x == 0.0 else A / (2.0 * math.sqrt(x))
    else:
        gx = float("inf") if x == 0.0 else A * alpha * (x ** (alpha - 1.0))
    return val, gx, b


def _make_full_eval(
    base_fn: Callable[[float, float], tuple[float, float, float]],
    extra_ast: ast.AST | None,
    params: dict[str, Any],
    notation: Notation,
    extra_vars: dict[str, float],
    depends_xy: bool,
) -> Callable[[float, float], tuple[float, float, float]]:
    if extra_ast is None:
        return base_fn
    if not depends_xy:
        cval = _eval_ast(extra_ast, _build_env(1.0, 1.0, params, notation, extra_vars))

        def eval_const(x: float, y: float) -> tuple[float, float, float]:
            v, gx, gy = base_fn(x, y)
            return v + cval, gx, gy

        return eval_const

    vx = _sym_to_ident(notation.var_x, "x")
    vy = _sym_to_ident(notation.var_y, "y")
    d_extra_x = _ast_simplify(_ast_diff(extra_ast, {"x", vx}))
    d_extra_y = _ast_simplify(_ast_diff(extra_ast, {"y", vy}))

    def eval_with_extra(x: float, y: float) -> tuple[float, float, float]:
        v, gx, gy = base_fn(x, y)
        env = _build_env(x, y, params, notation, extra_vars)
        return v + _eval_ast(extra_ast, env), gx + _eval_ast(d_extra_x, env), gy + _eval_ast(d_extra_y, env)

    return eval_with_extra


def _check_homogeneity_numeric(
    eval_fn: Callable[[float, float], tuple[float, float, float]],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> tuple[bool, float | None]:
    pts = [
        (xmin + 0.28 * (xmax - xmin), ymin + 0.32 * (ymax - ymin)),
        (xmin + 0.48 * (xmax - xmin), ymin + 0.26 * (ymax - ymin)),
        (xmin + 0.33 * (xmax - xmin), ymin + 0.55 * (ymax - ymin)),
    ]
    ks: list[float] = []
    for x, y in pts:
        for t in (1.35, 1.7):
            try:
                f1 = eval_fn(x, y)[0]
                f2 = eval_fn(t * x, t * y)[0]
            except (ValueError, ZeroDivisionError, OverflowError):
                return False, None
            if not (math.isfinite(f1) and math.isfinite(f2)) or abs(f1) < 1e-8 or (f1 * f2) <= 0:
                return False, None
            ks.append(math.log(f2 / f1) / math.log(t))
    if not ks:
        return False, None
    mean_k = sum(ks) / len(ks)
    if max(abs(k - mean_k) for k in ks) < 1e-3:
        return True, round(mean_k, 4)
    return False, None


# ---------------------------------------------------------------------------
# Marching Squares puro en Python para curvas de nivel generales
# ---------------------------------------------------------------------------

def _marching_squares_polylines(
    xs: list[float],
    ys: list[float],
    Z: list[list[float]],
    level: float,
) -> list[list[tuple[float, float]]]:
    ny = len(ys)
    nx = len(xs)
    segments: list[tuple[tuple[float, float], tuple[float, float]]] = []

    def interp(p1: tuple[float, float], p2: tuple[float, float], v1: float, v2: float) -> tuple[float, float]:
        dv = v2 - v1
        t = 0.5 if abs(dv) < 1e-14 else max(0.0, min(1.0, (level - v1) / dv))
        return (p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1]))

    table: dict[int, list[tuple[int, int]]] = {
        1: [(3, 0)],
        2: [(0, 1)],
        3: [(3, 1)],
        4: [(1, 2)],
        5: [(3, 2), (0, 1)],
        6: [(0, 2)],
        7: [(3, 2)],
        8: [(2, 3)],
        9: [(0, 2)],
        10: [(0, 3), (1, 2)],
        11: [(1, 2)],
        12: [(1, 3)],
        13: [(0, 1)],
        14: [(3, 0)],
    }

    for j in range(ny - 1):
        y0, y1 = ys[j], ys[j + 1]
        for i in range(nx - 1):
            x0, x1 = xs[i], xs[i + 1]
            v00, v10, v11, v01 = Z[j][i], Z[j][i + 1], Z[j + 1][i + 1], Z[j + 1][i]
            if not all(math.isfinite(v) for v in (v00, v10, v11, v01)):
                continue
            code = (
                (1 if v00 >= level else 0)
                | (2 if v10 >= level else 0)
                | (4 if v11 >= level else 0)
                | (8 if v01 >= level else 0)
            )
            if code in (0, 15):
                continue
            edges = (
                interp((x0, y0), (x1, y0), v00, v10),
                interp((x1, y0), (x1, y1), v10, v11),
                interp((x0, y1), (x1, y1), v01, v11),
                interp((x0, y0), (x0, y1), v00, v01),
            )
            for a_idx, b_idx in table[code]:
                segments.append((edges[a_idx], edges[b_idx]))

    if not segments:
        return []
    eps = 1e-6

    def key(pt: tuple[float, float]) -> tuple[int, int]:
        return (round(pt[0] / eps), round(pt[1] / eps))

    adj: dict[tuple[int, int], list[int]] = {}
    for idx, (p, q) in enumerate(segments):
        adj.setdefault(key(p), []).append(idx)
        adj.setdefault(key(q), []).append(idx)

    used = [False] * len(segments)
    polylines: list[list[tuple[float, float]]] = []
    for start_idx in range(len(segments)):
        if used[start_idx]:
            continue
        used[start_idx] = True
        p, q = segments[start_idx]
        line = [p, q]
        while True:
            tail = line[-1]
            nxt = next((si for si in adj.get(key(tail), ()) if not used[si]), None)
            if nxt is None:
                break
            used[nxt] = True
            a, b = segments[nxt]
            line.append(b if key(a) == key(tail) else a)
        while True:
            head = line[0]
            prv = next((si for si in adj.get(key(head), ()) if not used[si]), None)
            if prv is None:
                break
            used[prv] = True
            a, b = segments[prv]
            line.insert(0, b if key(a) == key(head) else a)
        if len(line) >= 2:
            polylines.append(line)
    return polylines


def _parse_levels(raw: str, fallback: list[float]) -> list[float]:
    if not raw or not raw.strip():
        return fallback
    levels = [float(c.strip()) for c in raw.split(",") if c.strip()]
    return sorted(set(levels)) if levels else fallback


def _quiver_table_rows(
    xs: list[float],
    ys: list[float],
    grad_fn: Callable[[float, float], tuple[float, float, float]],
    *,
    normalize: bool,
    arrow_scale: float,
) -> list[str]:
    samples: list[tuple[float, float, float, float]] = []
    max_norm = 0.0
    for x in xs:
        for y in ys:
            try:
                _, gx, gy = grad_fn(x, y)
            except (ValueError, ZeroDivisionError, OverflowError):
                continue
            if not (math.isfinite(gx) and math.isfinite(gy)):
                continue
            norm = math.hypot(gx, gy)
            if norm < 1e-12:
                continue
            max_norm = max(max_norm, norm)
            samples.append((x, y, gx, gy))
    if not samples:
        return []
    rows = ["x y u v"]
    ref = max_norm if max_norm > 0 else 1.0
    for x, y, gx, gy in samples:
        norm = math.hypot(gx, gy)
        u = (gx / (norm if normalize else ref)) * arrow_scale
        v = (gy / (norm if normalize else ref)) * arrow_scale
        rows.append(f"{_fmt(x, 3)} {_fmt(y, 3)} {_fmt(u, 4)} {_fmt(v, 4)}")
    return rows


def _auto_levels_from_grid(Z: list[list[float]], count: int = 4) -> list[float]:
    vals = sorted(v for row in Z for v in row if math.isfinite(v))
    if len(vals) < 4:
        return []
    lo = vals[int(0.18 * (len(vals) - 1))]
    hi = vals[int(0.84 * (len(vals) - 1))]
    return [lo] if hi - lo < 1e-9 else _linspace(lo, hi, count)


def _find_budget_optimum_numeric(
    eval_fn: Callable[[float, float], tuple[float, float, float]],
    px: float,
    py: float,
    income: float,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
) -> tuple[float, float, float] | None:
    lo = max(xmin, (income - py * ymax) / px)
    hi = min(xmax, (income - py * ymin) / px)
    if hi <= lo + 1e-6:
        return None
    n = 160
    xs = _linspace(lo, hi, n)
    best: tuple[float, float, float] | None = None
    best_idx = -1
    for idx, x in enumerate(xs):
        y = (income - px * x) / py
        try:
            v = eval_fn(x, y)[0]
        except (ValueError, ZeroDivisionError, OverflowError):
            continue
        if not math.isfinite(v):
            continue
        if best is None or v > best[2]:
            best = (x, y, v)
            best_idx = idx
    if best is None or best_idx <= 1 or best_idx >= n - 2:
        return None
    a = xs[max(0, best_idx - 2)]
    b = xs[min(n - 1, best_idx + 2)]
    phi = (math.sqrt(5) - 1) / 2
    c = b - phi * (b - a)
    d = a + phi * (b - a)

    def f1(x: float) -> float:
        try:
            v = eval_fn(x, (income - px * x) / py)[0]
            return v if math.isfinite(v) else float("-inf")
        except (ValueError, ZeroDivisionError, OverflowError):
            return float("-inf")

    for _ in range(28):
        if f1(c) < f1(d):
            a = c
            c = d
            d = a + phi * (b - a)
        else:
            b = d
            d = c
            c = b - phi * (b - a)
    x_opt = 0.5 * (a + b)
    y_opt = (income - px * x_opt) / py
    v_opt = f1(x_opt)
    return (x_opt, y_opt, v_opt) if math.isfinite(v_opt) else None


# ---------------------------------------------------------------------------
# Descripción simbólica (función, homogeneidad y ambas derivadas parciales)
# ---------------------------------------------------------------------------

def describe_macro(macro_id: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    if macro_id in _NEW_ECON_MACRO_IDS:
        return _describe_new_econ_macro(macro_id, params)
    if macro_id not in MACROS_BY_ID:
        raise KeyError(f"Macro desconocida: {macro_id!r}")
    macro = MACROS_BY_ID[macro_id]
    p: dict[str, Any] = {pr.key: pr.default for pr in macro.params}
    if params:
        p.update(params)
    if macro_id in _EDGEWORTH_FPP_IDS:
        return _describe_edgeworth_fpp(macro_id, p)
    n = _get_notation(p)
    extra_ast, extra_vars, depends_xy = _compile_extra(p, n)
    sym_map = _symbol_map(n, extra_vars)

    vx_id = _sym_to_ident(n.var_x, "x")
    vy_id = _sym_to_ident(n.var_y, "y")

    extra_latex = ""
    extra_html = ""
    d_extra_x_latex = ""
    d_extra_y_latex = ""
    d_extra_x_html = ""
    d_extra_y_html = ""
    if extra_ast is not None:
        raw_lx = _ast_to_latex(extra_ast, sym_map)
        raw_ht = _ast_to_html(extra_ast, sym_map)
        extra_latex = f" - {raw_lx[1:]}" if raw_lx.startswith("-") else f" + {raw_lx}"
        extra_html = f" - {raw_ht[1:]}" if raw_ht.startswith("-") else f" + {raw_ht}"
        if depends_xy:
            dex = _ast_simplify(_ast_diff(extra_ast, {"x", vx_id}))
            dey = _ast_simplify(_ast_diff(extra_ast, {"y", vy_id}))
            if not _is_const(dex, 0.0):
                lx = _ast_to_latex(dex, sym_map)
                ht = _ast_to_html(dex, sym_map)
                d_extra_x_latex = f" - {lx[1:]}" if lx.startswith("-") else f" + {lx}"
                d_extra_x_html = f" - {ht[1:]}" if ht.startswith("-") else f" + {ht}"
            if not _is_const(dey, 0.0):
                lx = _ast_to_latex(dey, sym_map)
                ht = _ast_to_html(dey, sym_map)
                d_extra_y_latex = f" - {lx[1:]}" if lx.startswith("-") else f" + {lx}"
                d_extra_y_html = f" - {ht[1:]}" if ht.startswith("-") else f" + {ht}"

    extra_arg_names = sorted(k for k in extra_vars if k not in {"x", "y", vx_id, vy_id, "A", "alpha", "beta", "rho"})
    args_latex = ", ".join([n.var_x, n.var_y] + [_GREEK_NAME_TO_LATEX.get(k, k) for k in extra_arg_names])
    args_html = ", ".join([_sym_to_html(n.var_x), _sym_to_html(n.var_y)] + [_sym_to_html(_GREEK_NAME_TO_LATEX.get(k, k)) for k in extra_arg_names])
    lhs_latex = f"{n.fn_name}({args_latex})"
    lhs_html = f"{_sym_to_html(n.fn_name)}({args_html})"
    df_dx_lhs_latex = f"\\frac{{\\partial {n.fn_name}}}{{\\partial {n.var_x}}}"
    df_dy_lhs_latex = f"\\frac{{\\partial {n.fn_name}}}{{\\partial {n.var_y}}}"
    df_dx_lhs_html = f"∂{_sym_to_html(n.fn_name)}/∂{_sym_to_html(n.var_x)}"
    df_dy_lhs_html = f"∂{_sym_to_html(n.fn_name)}/∂{_sym_to_html(n.var_y)}"

    is_homogeneous = False
    homogeneity_label = "No homogénea"
    homogeneity_degree: float | None = None

    if macro_id.startswith("cobb_douglas"):
        A = _safe_float(p, "A", 1.0)
        alpha = _safe_float(p, "alpha", 0.4)
        beta = _safe_float(p, "beta", 0.6)
        k = alpha + beta
        fx_sym = f"{n.scale_sym} {n.var_x}^{{{n.exp_x_sym}}} {n.var_y}^{{{n.exp_y_sym}}}{extra_latex}"
        fx_num = f"{_fmt(A,2)}\\,{n.var_x}^{{{_fmt(alpha,2)}}} {n.var_y}^{{{_fmt(beta,2)}}}{extra_latex}"
        fx_html = f"{_sym_to_html(n.scale_sym)}·{_sym_to_html(n.var_x)}<sup>{_sym_to_html(n.exp_x_sym)}</sup>·{_sym_to_html(n.var_y)}<sup>{_sym_to_html(n.exp_y_sym)}</sup>{extra_html}"
        fx_num_html = f"{_fmt(A,2)}·{_sym_to_html(n.var_x)}<sup>{_fmt(alpha,2)}</sup>·{_sym_to_html(n.var_y)}<sup>{_fmt(beta,2)}</sup>{extra_html}"

        dx_sym = f"{n.exp_x_sym} {n.scale_sym} {n.var_x}^{{{n.exp_x_sym}-1}} {n.var_y}^{{{n.exp_y_sym}}}{d_extra_x_latex}"
        dy_sym = f"{n.exp_y_sym} {n.scale_sym} {n.var_x}^{{{n.exp_x_sym}}} {n.var_y}^{{{n.exp_y_sym}-1}}{d_extra_y_latex}"
        dx_num = f"{_fmt(alpha * A, 3)}\\,{n.var_x}^{{{_fmt(alpha - 1.0, 2)}}} {n.var_y}^{{{_fmt(beta, 2)}}}{d_extra_x_latex}"
        dy_num = f"{_fmt(beta * A, 3)}\\,{n.var_x}^{{{_fmt(alpha, 2)}}} {n.var_y}^{{{_fmt(beta - 1.0, 2)}}}{d_extra_y_latex}"
        dx_html = f"{_fmt(alpha * A, 3)}·{_sym_to_html(n.var_x)}<sup>{_fmt(alpha - 1.0, 2)}</sup>·{_sym_to_html(n.var_y)}<sup>{_fmt(beta, 2)}</sup>{d_extra_x_html}"
        dy_html = f"{_fmt(beta * A, 3)}·{_sym_to_html(n.var_x)}<sup>{_fmt(alpha, 2)}</sup>·{_sym_to_html(n.var_y)}<sup>{_fmt(beta - 1.0, 2)}</sup>{d_extra_y_html}"

        if extra_ast is None:
            is_homogeneous = True
            homogeneity_degree = k
            scale_type = "rendimientos constantes" if abs(k - 1.0) < 1e-6 else ("crecientes" if k > 1.0 else "decrecientes")
            homogeneity_label = f"Homogénea de grado k = {_fmt(k, 3)} ({scale_type})"
        else:
            eval_fn = _make_full_eval(lambda x, y: _cobb_douglas_eval(x, y, A, alpha, beta), extra_ast, p, n, extra_vars, depends_xy)
            ok, hk = _check_homogeneity_numeric(eval_fn, 0.5, 5.5, 0.5, 5.5)
            is_homogeneous = ok
            homogeneity_degree = hk
            homogeneity_label = (
                f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None
                else ("No homogénea (término constante desplaza nivel, conserva RMS)" if not depends_xy else "No homogénea (por término extra)")
            )

    elif macro_id.startswith("ces"):
        alpha = _safe_float(p, "alpha", 0.5)
        rho = _safe_float(p, "rho", -0.5)
        if abs(rho - 1.0) <= 1e-9:
            one_ma = 1.0 - alpha
            fx_sym = f"{n.exp_x_sym} {n.var_x} + (1-{n.exp_x_sym}) {n.var_y}{extra_latex}"
            fx_num = f"{_fmt(alpha,2)}\\,{n.var_x} + {_fmt(one_ma,2)}\\,{n.var_y}{extra_latex}"
            fx_html = f"{_sym_to_html(n.exp_x_sym)}·{_sym_to_html(n.var_x)} + (1-{_sym_to_html(n.exp_x_sym)})·{_sym_to_html(n.var_y)}{extra_html}"
            fx_num_html = f"{_fmt(alpha,2)}·{_sym_to_html(n.var_x)} + {_fmt(one_ma,2)}·{_sym_to_html(n.var_y)}{extra_html}"
            dx_sym = f"{n.exp_x_sym}{d_extra_x_latex}"
            dy_sym = f"(1-{n.exp_x_sym}){d_extra_y_latex}"
            dx_num = f"{_fmt(alpha,2)}{d_extra_x_latex}"
            dy_num = f"{_fmt(one_ma,2)}{d_extra_y_latex}"
            dx_html = f"{_fmt(alpha,2)}{d_extra_x_html}"
            dy_html = f"{_fmt(one_ma,2)}{d_extra_y_html}"
            if extra_ast is None:
                is_homogeneous = True
                homogeneity_degree = 1.0
                homogeneity_label = "Homogénea de grado k = 1 (sustitutos perfectos, σ = ∞)"
            else:
                eval_fn = _make_full_eval(lambda x, y: _ces_eval(x, y, alpha, 1.0), extra_ast, p, n, extra_vars, depends_xy)
                ok, hk = _check_homogeneity_numeric(eval_fn, 0.5, 5.5, 0.5, 5.5)
                is_homogeneous = ok
                homogeneity_degree = hk
                homogeneity_label = (
                    f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None
                    else ("No homogénea (constante aditiva, conserva RMS)" if not depends_xy else "No homogénea (por término extra)")
                )
        else:
            one_ma = 1.0 - alpha
            inv_rho = 1.0 / rho
            base_lx = f"\\left[{n.exp_x_sym} {n.var_x}^{{{n.rho_sym}}} + (1-{n.exp_x_sym}) {n.var_y}^{{{n.rho_sym}}}\\right]"
            fx_sym = f"{base_lx}^{{1/{n.rho_sym}}}{extra_latex}"
            fx_num = f"\\left[{_fmt(alpha,2)}\\,{n.var_x}^{{{_fmt(rho,2)}}} + {_fmt(one_ma,2)}\\,{n.var_y}^{{{_fmt(rho,2)}}}\\right]^{{{_fmt(inv_rho,2)}}}{extra_latex}"
            fx_html = f"[{_sym_to_html(n.exp_x_sym)}·{_sym_to_html(n.var_x)}<sup>{_sym_to_html(n.rho_sym)}</sup> + (1-{_sym_to_html(n.exp_x_sym)})·{_sym_to_html(n.var_y)}<sup>{_sym_to_html(n.rho_sym)}</sup>]<sup>1/{_sym_to_html(n.rho_sym)}</sup>{extra_html}"
            fx_num_html = f"[{_fmt(alpha,2)}·{_sym_to_html(n.var_x)}<sup>{_fmt(rho,2)}</sup> + {_fmt(one_ma,2)}·{_sym_to_html(n.var_y)}<sup>{_fmt(rho,2)}</sup>]<sup>{_fmt(inv_rho,2)}</sup>{extra_html}"

            dx_sym = f"{n.exp_x_sym} {n.var_x}^{{{n.rho_sym}-1}} {base_lx}^{{1/{n.rho_sym}-1}}{d_extra_x_latex}"
            dy_sym = f"(1-{n.exp_x_sym}) {n.var_y}^{{{n.rho_sym}-1}} {base_lx}^{{1/{n.rho_sym}-1}}{d_extra_y_latex}"
            dx_num = f"{_fmt(alpha,2)}\\,{n.var_x}^{{{_fmt(rho-1,2)}}} \\left[{_fmt(alpha,2)}\\,{n.var_x}^{{{_fmt(rho,2)}}} + {_fmt(one_ma,2)}\\,{n.var_y}^{{{_fmt(rho,2)}}}\\right]^{{{_fmt(inv_rho-1,2)}}}{d_extra_x_latex}"
            dy_num = f"{_fmt(one_ma,2)}\\,{n.var_y}^{{{_fmt(rho-1,2)}}} \\left[{_fmt(alpha,2)}\\,{n.var_x}^{{{_fmt(rho,2)}}} + {_fmt(one_ma,2)}\\,{n.var_y}^{{{_fmt(rho,2)}}}\\right]^{{{_fmt(inv_rho-1,2)}}}{d_extra_y_latex}"
            dx_html = f"{_fmt(alpha,2)}·{_sym_to_html(n.var_x)}<sup>{_fmt(rho-1,2)}</sup>·[…]<sup>{_fmt(inv_rho-1,2)}</sup>{d_extra_x_html}"
            dy_html = f"{_fmt(one_ma,2)}·{_sym_to_html(n.var_y)}<sup>{_fmt(rho-1,2)}</sup>·[…]<sup>{_fmt(inv_rho-1,2)}</sup>{d_extra_y_html}"

            if extra_ast is None:
                is_homogeneous = True
                homogeneity_degree = 1.0
                homogeneity_label = "Homogénea de grado k = 1 (rendimientos constantes)"
            else:
                eval_fn = _make_full_eval(lambda x, y: _ces_eval(x, y, alpha, rho), extra_ast, p, n, extra_vars, depends_xy)
                ok, hk = _check_homogeneity_numeric(eval_fn, 0.5, 5.5, 0.5, 5.5)
                is_homogeneous = ok
                homogeneity_degree = hk
                homogeneity_label = (
                    f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None
                    else ("No homogénea (constante aditiva, conserva RMS)" if not depends_xy else "No homogénea (por término extra)")
                )

    elif macro_id.startswith("quadratic"):
        
        a = _safe_float(p, "a", -1.0)
        b = _safe_float(p, "b", -1.0)
        c = _safe_float(p, "c", 0.4)
        d = _safe_float(p, "d", 6.0 if macro.dimension == "3D" else 8.0)
        e = _safe_float(p, "e", 6.0)
        vx, vy = n.var_x, n.var_y
        vx_h, vy_h = _sym_to_html(vx), _sym_to_html(vy)
        fx_sym = f"a {vx}^2 + b {vy}^2 + c {vx} {vy} + d {vx} + e {vy}{extra_latex}"
        fx_num = _format_linear_combo(
            [(a, f"{vx}^2"), (b, f"{vy}^2"), (c, f"{vx}{vy}"), (d, vx), (e, vy)], 2
        ) + extra_latex
        fx_html = f"a·{vx_h}<sup>2</sup> + b·{vy_h}<sup>2</sup> + c·{vx_h}·{vy_h} + d·{vx_h} + e·{vy_h}{extra_html}"
        fx_num_html = _format_linear_combo(
            [(a, f"{vx_h}<sup>2</sup>"), (b, f"{vy_h}<sup>2</sup>"), (c, f"{vx_h}{vy_h}"), (d, vx_h), (e, vy_h)], 2
        ) + extra_html

        dx_sym = f"2a {vx} + c {vy} + d{d_extra_x_latex}"
        dy_sym = f"2b {vy} + c {vx} + e{d_extra_y_latex}"
        dx_num = _format_linear_combo([(2 * a, vx), (c, vy), (d, "")], 2) + d_extra_x_latex
        dy_num = _format_linear_combo([(2 * b, vy), (c, vx), (e, "")], 2) + d_extra_y_latex
        dx_html = _format_linear_combo([(2 * a, vx_h), (c, vy_h), (d, "")], 2) + d_extra_x_html
        dy_html = _format_linear_combo([(2 * b, vy_h), (c, vx_h), (e, "")], 2) + d_extra_y_html

        if extra_ast is None and abs(d) < 1e-12 and abs(e) < 1e-12:
            is_homogeneous = True
            homogeneity_degree = 2.0
            homogeneity_label = "Homogénea de grado k = 2 (sin términos lineales ni constantes)"
        else:
            eval_fn = _make_full_eval(lambda x, y: _quad_eval(x, y, a, b, c, d, e), extra_ast, p, n, extra_vars, depends_xy)
            ok, hk = _check_homogeneity_numeric(eval_fn, 0.8, 5.0, 0.8, 5.0)
            is_homogeneous = ok
            homogeneity_degree = hk
            homogeneity_label = f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None else "No homogénea"
        
    elif macro_id.startswith("leontief"):
        A = _safe_float(p, "A", 1.0)
        a = _safe_float(p, "a", 1.0)
        b = _safe_float(p, "b", 1.5)
        if A <= 0.0 or a <= 0.0 or b <= 0.0:
            raise ValueError("En Leontief, A, a y b deben ser > 0.")
        vx_h, vy_h = _sym_to_html(n.var_x), _sym_to_html(n.var_y)
        fx_sym = f"{n.scale_sym} \\min\\!\\left(\\frac{{{n.var_x}}}{{a}},\\,\\frac{{{n.var_y}}}{{b}}\\right){extra_latex}"
        fx_num = f"{_fmt(A,2)}\\,\\min\\!\\left(\\frac{{{n.var_x}}}{{{_fmt(a,2)}}},\\,\\frac{{{n.var_y}}}{{{_fmt(b,2)}}}\\right){extra_latex}"
        fx_html = f"{_sym_to_html(n.scale_sym)}·min({vx_h}/a, {vy_h}/b){extra_html}"
        fx_num_html = f"{_fmt(A,2)}·min({vx_h}/{_fmt(a,2)}, {vy_h}/{_fmt(b,2)}){extra_html}"

        dx_sym = (
            f"\\begin{{cases}} \\frac{{{n.scale_sym}}}{{a}} & {n.var_x}/a < {n.var_y}/b \\\\ "
            f"0 & {n.var_x}/a > {n.var_y}/b \\end{{cases}}{d_extra_x_latex}"
        )
        dy_sym = (
            f"\\begin{{cases}} 0 & {n.var_x}/a < {n.var_y}/b \\\\ "
            f"\\frac{{{n.scale_sym}}}{{b}} & {n.var_x}/a > {n.var_y}/b \\end{{cases}}{d_extra_y_latex}"
        )
        dx_num = (
            f"\\begin{{cases}} {_fmt(A / a, 3)} & {n.var_x}/{_fmt(a,2)} < {n.var_y}/{_fmt(b,2)} \\\\ "
            f"0 & {n.var_x}/{_fmt(a,2)} > {n.var_y}/{_fmt(b,2)} \\end{{cases}}{d_extra_x_latex}"
        )
        dy_num = (
            f"\\begin{{cases}} 0 & {n.var_x}/{_fmt(a,2)} < {n.var_y}/{_fmt(b,2)} \\\\ "
            f"{_fmt(A / b, 3)} & {n.var_x}/{_fmt(a,2)} > {n.var_y}/{_fmt(b,2)} \\end{{cases}}{d_extra_y_latex}"
        )
        dx_html = f"{_fmt(A / a, 3)} (si {vx_h}/{_fmt(a,2)} &lt; {vy_h}/{_fmt(b,2)}), 0 (si &gt;){d_extra_x_html}"
        dy_html = f"0 (si {vx_h}/{_fmt(a,2)} &lt; {vy_h}/{_fmt(b,2)}), {_fmt(A / b, 3)} (si &gt;){d_extra_y_html}"

        if extra_ast is None:
            is_homogeneous = True
            homogeneity_degree = 1.0
            homogeneity_label = "Homogénea de grado k = 1 (rendimientos constantes; vértice no diferenciable)"
        else:
            eval_fn = _make_full_eval(lambda x, y: _leontief_eval(x, y, A, a, b), extra_ast, p, n, extra_vars, depends_xy)
            ok, hk = _check_homogeneity_numeric(eval_fn, 0.5, 5.5, 0.5, 5.5)
            is_homogeneous = ok
            homogeneity_degree = hk
            homogeneity_label = (
                f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None
                else ("No homogénea (constante aditiva, conserva senda)" if not depends_xy else "No homogénea (por término extra)")
            )

    elif macro_id.startswith("quasilineal"):
        g_kind = _normalize_g_kind(p.get("g_kind", "ln"))
        A = _safe_float(p, "A", 4.0)
        b = _safe_float(p, "b", 1.0)
        alpha = _safe_float(p, "alpha", 0.5)
        if A <= 0.0 or b <= 0.0:
            raise ValueError("En cuasilineal, A y b deben ser > 0.")
        if g_kind == "pow" and not (0.0 < alpha < 1.0):
            raise ValueError("En cuasilineal con potencia, alpha debe estar en (0, 1).")
        vx, vy = n.var_x, n.var_y
        vx_h, vy_h = _sym_to_html(vx), _sym_to_html(vy)
        sc_h = _sym_to_html(n.scale_sym)

        if g_kind == "ln":
            g_sym, g_html = f"\\ln({vx})", f"ln({vx_h})"
            dg_sym, dg_num = f"\\frac{{{n.scale_sym}}}{{{vx}}}", f"\\frac{{{_fmt(A,2)}}}{{{vx}}}"
            dg_html = f"{_fmt(A,2)}/{vx_h}"
        elif g_kind == "sqrt":
            g_sym, g_html = f"\\sqrt{{{vx}}}", f"√({vx_h})"
            dg_sym, dg_num = f"\\frac{{{n.scale_sym}}}{{2\\sqrt{{{vx}}}}}", f"\\frac{{{_fmt(A / 2.0,3)}}}{{\\sqrt{{{vx}}}}}"
            dg_html = f"{_fmt(A / 2.0,3)}/√({vx_h})"
        else:
            g_sym, g_html = f"{vx}^{{{n.exp_x_sym}}}", f"{vx_h}<sup>{_sym_to_html(n.exp_x_sym)}</sup>"
            dg_sym = f"{n.exp_x_sym} {n.scale_sym} {vx}^{{{n.exp_x_sym}-1}}"
            dg_num = f"{_fmt(A * alpha,3)}\\,{vx}^{{{_fmt(alpha - 1.0,2)}}}"
            dg_html = f"{_fmt(A * alpha,3)}·{vx_h}<sup>{_fmt(alpha - 1.0,2)}</sup>"

        g_num = f"{vx}^{{{_fmt(alpha,2)}}}" if g_kind == "pow" else g_sym
        g_num_html = f"{vx_h}<sup>{_fmt(alpha,2)}</sup>" if g_kind == "pow" else g_html

        fx_sym = f"{n.scale_sym} {g_sym} + b {vy}{extra_latex}"
        fx_num = f"{_fmt(A,2)}\\,{g_num} + {_fmt(b,2)}\\,{vy}{extra_latex}"
        fx_html = f"{sc_h}·{g_html} + b·{vy_h}{extra_html}"
        fx_num_html = f"{_fmt(A,2)}·{g_num_html} + {_fmt(b,2)}·{vy_h}{extra_html}"

        dx_sym, dx_num, dx_html = dg_sym + d_extra_x_latex, dg_num + d_extra_x_latex, dg_html + d_extra_x_html
        dy_sym, dy_num, dy_html = f"b{d_extra_y_latex}", f"{_fmt(b,2)}{d_extra_y_latex}", f"{_fmt(b,2)}{d_extra_y_html}"

        if extra_ast is None:
            is_homogeneous = False
            homogeneity_degree = None
            homogeneity_label = f"No homogénea (cuasilineal; RMS independiente de {_sym_to_plain(vy)})"
        else:
            eval_fn = _make_full_eval(lambda x, y: _quasilineal_eval(x, y, A, b, g_kind, alpha), extra_ast, p, n, extra_vars, depends_xy)
            ok, hk = _check_homogeneity_numeric(eval_fn, 0.5, 5.5, 0.5, 5.5)
            is_homogeneous = ok
            homogeneity_degree = hk
            homogeneity_label = f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None else "No homogénea"        
        
    else:
        raw_expr = str(p.get("expr", "A * x^alpha * y^beta")).strip()
        expr_ast = _ast_simplify(_parse_expr_ast(raw_expr))
        dx_ast = _ast_simplify(_ast_diff(expr_ast, {"x", vx_id}))
        dy_ast = _ast_simplify(_ast_diff(expr_ast, {"y", vy_id}))
        fx_sym = _ast_to_latex(expr_ast, sym_map) + extra_latex
        fx_num = fx_sym
        fx_html = _ast_to_html(expr_ast, sym_map) + extra_html
        fx_num_html = fx_html
        dx_sym = _ast_to_latex(dx_ast, sym_map) + d_extra_x_latex
        dy_sym = _ast_to_latex(dy_ast, sym_map) + d_extra_y_latex
        dx_num = dx_sym
        dy_num = dy_sym
        dx_html = _ast_to_html(dx_ast, sym_map) + d_extra_x_html
        dy_html = _ast_to_html(dy_ast, sym_map) + d_extra_y_html

        def custom_base(x: float, y: float) -> tuple[float, float, float]:
            env = _build_env(x, y, p, n, extra_vars)
            return (_eval_ast(expr_ast, env), _eval_ast(dx_ast, env), _eval_ast(dy_ast, env))

        eval_fn = _make_full_eval(custom_base, extra_ast, p, n, extra_vars, depends_xy)
        ok, hk = _check_homogeneity_numeric(eval_fn, 0.5, 5.0, 0.5, 5.0)
        is_homogeneous = ok
        homogeneity_degree = hk
        homogeneity_label = f"Homogénea de grado k ≈ {_fmt(hk, 3)}" if ok and hk is not None else "No homogénea"

    deriv_block_latex = (
        "\\begin{align*}\n"
        f"  {lhs_latex} &= {fx_num} \\\\\n"
        f"  {df_dx_lhs_latex} &= {dx_num} \\\\\n"
        f"  {df_dy_lhs_latex} &= {dy_num}\n"
        "\\end{align*}"
    )

    return {
        "lhs_latex": lhs_latex,
        "lhs_html": lhs_html,
        "formula_latex": f"{lhs_latex} = {fx_sym}",
        "formula_num_latex": f"{lhs_latex} = {fx_num}",
        "formula_html": f"{lhs_html} = {fx_html}",
        "formula_num_html": f"{lhs_html} = {fx_num_html}",
        "dx_lhs_latex": df_dx_lhs_latex,
        "dy_lhs_latex": df_dy_lhs_latex,
        "dx_latex": f"{df_dx_lhs_latex} = {dx_sym}",
        "dy_latex": f"{df_dy_lhs_latex} = {dy_sym}",
        "dx_num_latex": f"{df_dx_lhs_latex} = {dx_num}",
        "dy_num_latex": f"{df_dy_lhs_latex} = {dy_num}",
        "dx_html": f"{df_dx_lhs_html} = {dx_html}",
        "dy_html": f"{df_dy_lhs_html} = {dy_html}",
        "deriv_block_latex": deriv_block_latex,
        "is_homogeneous": is_homogeneous,
        "homogeneity_degree": homogeneity_degree,
        "homogeneity_label": homogeneity_label,
        "notation": n,
        "extra_vars": extra_vars,
    }


def _append_derivatives_block(code: str, info: dict[str, Any], include_derivatives: bool) -> str:
    if not include_derivatives:
        return code
    return f"{code}\n\n% Función y ambas derivadas parciales\n{info['deriv_block_latex']}"


def _format_tikz_deriv_note(info: dict[str, Any]) -> str:
    return (
        "  \\node[anchor=north west, align=left, font=\\scriptsize, fill=white, "
        "fill opacity=0.88, text opacity=1, draw=gray!40, rounded corners=2pt, inner sep=3pt] "
        "at (rel axis cs:0.02,0.98) "
        f"{{${info['dx_num_latex']}$\\\\${info['dy_num_latex']}$}};"
    )


# ---------------------------------------------------------------------------
# Generadores 2D y 3D
# ---------------------------------------------------------------------------

def _add_contour_plots(
    lines: list[str],
    xs_grid: list[float],
    ys_grid: list[float],
    Z: list[list[float]],
    levels: list[float],
    fn_name: str,
    opt_val: float | None = None,
) -> None:
    for lvl in levels:
        polys = _marching_squares_polylines(xs_grid, ys_grid, Z, lvl)
        if not polys:
            continue
        is_opt = opt_val is not None and abs(lvl - opt_val) < 1e-2 * max(1.0, abs(opt_val))
        style = "blue!80!black, very thick" if is_opt else "blue!55!cyan, thick"
        for p_idx, poly in enumerate(polys):
            if len(poly) > 120:
                step = max(1, len(poly) // 90)
                sampled = poly[::step]
                if sampled[-1] != poly[-1]:
                    sampled.append(poly[-1])
                poly = sampled
            coords = " ".join(f"({_fmt(px, 3)},{_fmt(py, 3)})" for px, py in poly)
            forget = "" if p_idx == 0 else ", forget plot"
            lines.append(f"  \\addplot[{style}{forget}] coordinates {{{coords}}};")
            if p_idx == 0:
                lines.append(f"  \\addlegendentry{{${fn_name}={_fmt(lvl, 2)}$}}")


def _build_2d_plot(
    title: str,
    info: dict[str, Any],
    eval_fn: Callable[[float, float], tuple[float, float, float]],
    params: dict[str, Any],
    *,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    exact_opt: tuple[float, float, float] | None = None,
    use_analytical_curves: Callable[[list[float]], list[str]] | None = None,
    show_budget: bool = False,
    crit_point: tuple[float, float, float] | None = None,
    default_normalize: bool = True,
) -> str:
    n: Notation = info["notation"]
    grid_n = _safe_int(params, "grid_n", 6, lo=2, hi=12)
    normalize = bool(params.get("normalize", default_normalize))
    arrow_scale = _safe_float(params, "arrow_scale", 0.75)
    include_derivatives = bool(params.get("include_derivatives", False))
    include_derivs_in_plot = bool(params.get("include_derivs_in_plot", False))
    px = _safe_float(params, "px", 2.0)
    py = _safe_float(params, "py", 1.5)
    income = _safe_float(params, "income", 18.0)

    opt_xy = exact_opt
    if show_budget and opt_xy is None and px > 0 and py > 0 and income > 0:
        opt_xy = _find_budget_optimum_numeric(eval_fn, px, py, income, xmin, xmax, ymin, ymax)

    q_xs = _linspace(xmin + 0.08 * (xmax - xmin), xmax - 0.08 * (xmax - xmin), grid_n)
    q_ys = _linspace(ymin + 0.08 * (ymax - ymin), ymax - 0.08 * (ymax - ymin), grid_n)
    q_rows = _quiver_table_rows(q_xs, q_ys, eval_fn, normalize=normalize, arrow_scale=arrow_scale)

    lines = [
        f"% Macro ArfeX: {info['formula_num_latex']} | {info['homogeneity_label']}",
        "\\begin{tikzpicture}",
        "  \\definecolor{arfexBurgundy}{HTML}{6E1423}",
        "  \\definecolor{arfexSlate}{HTML}{2D4F6C}",
        "  \\definecolor{arfexGold}{HTML}{D9A441}",
        "  \\definecolor{arfexAmber}{HTML}{B45309}",
        "\\begin{axis}[",
        "  width=10.5cm, height=8.2cm,",
        f"  xmin={_fmt(0.0 if xmin > 0 else xmin, 2)}, xmax={_fmt(xmax, 2)},",
        f"  ymin={_fmt(0.0 if ymin > 0 else ymin, 2)}, ymax={_fmt(ymax, 2)},",
        f"  xlabel={{${n.var_x}$}}, ylabel={{${n.var_y}$}},",
        f"  title={{{title}}},",
        "  grid=major, grid style={gray!20},",
        "  legend pos=north east, legend cell align=left,",
        "  clip=true,",
        "]",
    ]

    if use_analytical_curves is not None:
        lines.extend(use_analytical_curves([]))
    else:
        c_xs = _linspace(xmin, xmax, 44)
        c_ys = _linspace(ymin, ymax, 44)
        Z = []
        for y in c_ys:
            row = []
            for x in c_xs:
                try:
                    val = eval_fn(x, y)[0]
                    row.append(val if math.isfinite(val) else float("nan"))
                except (ValueError, ZeroDivisionError, OverflowError):
                    row.append(float("nan"))
            Z.append(row)
        default_levels = (
            [0.65 * opt_xy[2], opt_xy[2], 1.3 * opt_xy[2]]
            if opt_xy is not None and opt_xy[2] > 0
            else _auto_levels_from_grid(Z, 4)
        )
        levels = _parse_levels(str(params.get("levels", "")), default_levels)
        _add_contour_plots(lines, c_xs, c_ys, Z, levels, n.fn_name, opt_val=opt_xy[2] if opt_xy else None)

    if q_rows:
        lines.extend([
            "  \\addplot[",
            "    arfexBurgundy, -{Stealth[length=1.8mm]},",
            "    quiver={u=\\thisrow{u}, v=\\thisrow{v}, scale arrows=1},",
            "  ] table {",
            *[f"    {r}" for r in q_rows],
            "  };",
            f"  \\addlegendentry{{$\\nabla {n.fn_name}({n.var_x},{n.var_y})$}}",
        ])

    if show_budget and px > 0 and py > 0 and income > 0:
        x_end = income / px
        y_end = income / py
        lines.append(
            f"  \\addplot[arfexSlate, thick, dashed] coordinates {{(0,{_fmt(y_end, 3)}) ({_fmt(x_end, 3)},0)}};"
        )
        lines.append(
            f"  \\addlegendentry{{${_fmt(px,2)}{n.var_x}+{_fmt(py,2)}{n.var_y}={_fmt(income,2)}$}}"
        )
        if opt_xy is not None:
            x_s, y_s, _ = opt_xy
            tag = "E^*" if exact_opt is not None else "E^*_{\\text{num}}"
            lines.append(
                f"  \\addplot[only marks, mark=*, mark size=2.4pt, red!80!black] coordinates {{({_fmt(x_s, 3)},{_fmt(y_s, 3)})}};"
            )
            lines.append(
                f"  \\node[anchor=south west, font=\\small, red!80!black] at (axis cs:{_fmt(x_s, 3)},{_fmt(y_s, 3)}) {{${tag}({_fmt(x_s,2)},\\,{_fmt(y_s,2)})$}};"
            )

    if crit_point is not None and xmin <= crit_point[0] <= xmax and ymin <= crit_point[1] <= ymax:
        xc, yc, fc = crit_point
        lines.append(
            f"  \\addplot[only marks, mark=*, mark size=2.6pt, orange!85!black] coordinates {{({_fmt(xc, 3)},{_fmt(yc, 3)})}};"
        )
        lines.append(f"  \\addlegendentry{{Crítico $({_fmt(xc,2)},\\,{_fmt(yc,2)})$}}")
        lines.append(
            f"  \\node[anchor=south west, font=\\small, orange!85!black] at (axis cs:{_fmt(xc, 3)},{_fmt(yc, 3)}) {{${n.fn_name}={_fmt(fc,2)}$}};"
        )

    if include_derivatives and include_derivs_in_plot:
        lines.append(_format_tikz_deriv_note(info))

    lines.extend(["\\end{axis}", "\\end{tikzpicture}"])
    return _append_derivatives_block("\n".join(lines), info, include_derivatives)


def generate_cobb_douglas_2d(params: dict[str, Any]) -> str:
    A = _safe_float(params, "A", 1.0)
    alpha = _safe_float(params, "alpha", 0.4)
    beta = _safe_float(params, "beta", 0.6)
    if A <= 0 or alpha <= 0 or beta <= 0:
        raise ValueError("En Cobb-Douglas, A, alpha y beta deben ser > 0.")
    xmin, xmax = max(0.05, _safe_float(params, "xmin", 0.2)), _safe_float(params, "xmax", 10.0)
    ymin, ymax = max(0.05, _safe_float(params, "ymin", 0.2)), _safe_float(params, "ymax", 10.0)
    if xmax <= xmin or ymax <= ymin:
        raise ValueError("Los límites del dominio deben cumplir xmax > xmin y ymax > ymin.")

    info = describe_macro("cobb_douglas_2d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _cobb_douglas_eval(x, y, A, alpha, beta), extra_ast, params, n, extra_vars, depends_xy)

    show_budget = bool(params.get("show_budget", True))
    px, py, income = _safe_float(params, "px", 2.0), _safe_float(params, "py", 1.5), _safe_float(params, "income", 18.0)

    exact_opt: tuple[float, float, float] | None = None
    if show_budget and not depends_xy:
        if px <= 0 or py <= 0 or income <= 0:
            raise ValueError("En la restricción presupuestaria, los precios y el presupuesto deben ser > 0.")
        x_s = (alpha / (alpha + beta)) * (income / px)
        y_s = (beta / (alpha + beta)) * (income / py)
        exact_opt = (x_s, y_s, eval_fn(x_s, y_s)[0])

    def analytical_curves(_: list[float]) -> list[str]:
        c_shift = _eval_ast(extra_ast, _build_env(1.0, 1.0, params, n, extra_vars)) if (extra_ast is not None and not depends_xy) else 0.0
        default_levels = (
            [0.6 * (exact_opt[2] - c_shift) + c_shift, exact_opt[2], 1.35 * (exact_opt[2] - c_shift) + c_shift]
            if exact_opt is not None
            else [2.0 + c_shift, 4.0 + c_shift, 6.0 + c_shift]
        )
        levels = _parse_levels(str(params.get("levels", "")), default_levels)
        xs_curve = _linspace(xmin, xmax, 90)
        blocks: list[str] = []
        for lvl in levels:
            base_lvl = lvl - c_shift
            if base_lvl <= 0:
                continue
            coords = [
                f"({_fmt(x, 3)},{_fmt(y, 3)})"
                for x in xs_curve
                for y in [(base_lvl / (A * (x ** alpha))) ** (1.0 / beta)]
                if ymin <= y <= ymax and math.isfinite(y)
            ]
            if len(coords) >= 2:
                is_opt = exact_opt is not None and abs(lvl - exact_opt[2]) < 1e-3 * max(1.0, abs(exact_opt[2]))
                style = "blue!80!black, very thick" if is_opt else "blue!55!cyan, thick"
                blocks.append(f"  \\addplot[{style}, smooth] coordinates {{{' '.join(coords)}}};")
                blocks.append(f"  \\addlegendentry{{${n.fn_name}={_fmt(lvl, 2)}$}}")
        return blocks

    return _build_2d_plot(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        exact_opt=exact_opt,
        use_analytical_curves=analytical_curves if not depends_xy else None,
        show_budget=show_budget,
    )

def generate_ces_2d(params: dict[str, Any]) -> str:
    alpha = _safe_float(params, "alpha", 0.5)
    rho = _safe_float(params, "rho", -0.5)
    if not (0.0 < alpha < 1.0) or rho > 1.0:
        raise ValueError("En CES, alpha debe estar en (0, 1) y rho <= 1.")
    if abs(rho) < 1e-6:
        cd = dict(params)
        cd["A"] = 1.0
        cd["beta"] = 1.0 - alpha
        return "% Nota: rho ≈ 0 corresponde al caso límite Cobb-Douglas\n" + generate_cobb_douglas_2d(cd)

    is_linear = abs(rho - 1.0) <= 1e-9
    if is_linear:
        rho = 1.0

    xmin, xmax = max(0.05, _safe_float(params, "xmin", 0.25)), _safe_float(params, "xmax", 10.0)
    ymin, ymax = max(0.05, _safe_float(params, "ymin", 0.25)), _safe_float(params, "ymax", 10.0)
    info = describe_macro("ces_2d", {**params, "rho": rho})
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _ces_eval(x, y, alpha, rho), extra_ast, params, n, extra_vars, depends_xy)

    show_budget = bool(params.get("show_budget", True))
    px, py, income = _safe_float(params, "px", 2.0), _safe_float(params, "py", 1.5), _safe_float(params, "income", 18.0)

    exact_opt: tuple[float, float, float] | None = None
    note_prefix = ""
    if show_budget and not depends_xy:
        if px <= 0 or py <= 0 or income <= 0:
            raise ValueError("Los precios y el presupuesto deben ser > 0.")
        if is_linear:
            bang_x = alpha / px
            bang_y = (1.0 - alpha) / py
            tol = 1e-9 * max(bang_x, bang_y)
            if bang_x > bang_y + tol:
                x_s, y_s = income / px, 0.0
                note_prefix = f"% Nota: sustitutos perfectos (rho = 1) -> solución de esquina en ({_fmt(x_s,2)}, 0)\n"
            elif bang_y > bang_x + tol:
                x_s, y_s = 0.0, income / py
                note_prefix = f"% Nota: sustitutos perfectos (rho = 1) -> solución de esquina en (0, {_fmt(y_s,2)})\n"
            else:
                x_s, y_s = 0.5 * income / px, 0.5 * income / py
                xmax = max(xmax, (income / px) * 1.05)
                ymax = max(ymax, (income / py) * 1.05)
                note_prefix = "% Nota: sustitutos perfectos (rho = 1) con α/(1-α) = p_x/p_y -> infinitos óptimos sobre la recta\n"
            xmax = max(xmax, x_s * 1.1)
            ymax = max(ymax, y_s * 1.1)
        else:
            sigma = 1.0 / (1.0 - rho)
            ratio = ((alpha / (1.0 - alpha)) * (py / px)) ** sigma
            y_s = income / (px * ratio + py)
            x_s = ratio * y_s
        exact_opt = (x_s, y_s, eval_fn(x_s, y_s)[0])

    def analytical_curves(_: list[float]) -> list[str]:
        c_shift = _eval_ast(extra_ast, _build_env(1.0, 1.0, params, n, extra_vars)) if (extra_ast is not None and not depends_xy) else 0.0
        default_levels = (
            [0.65 * (exact_opt[2] - c_shift) + c_shift, exact_opt[2], 1.3 * (exact_opt[2] - c_shift) + c_shift]
            if exact_opt is not None
            else [2.5 + c_shift, 4.5 + c_shift, 6.5 + c_shift]
        )
        levels = _parse_levels(str(params.get("levels", "")), default_levels)
        blocks: list[str] = []

        if is_linear:
            for lvl in levels:
                base_lvl = lvl - c_shift
                if base_lvl <= 0:
                    continue
                x_lo = max(0.0, (base_lvl - (1.0 - alpha) * ymax) / alpha)
                x_hi = min(xmax, base_lvl / alpha)
                if x_hi < x_lo - 1e-12:
                    continue
                y_lo = max(0.0, min(ymax, (base_lvl - alpha * x_lo) / (1.0 - alpha)))
                y_hi = max(0.0, min(ymax, (base_lvl - alpha * x_hi) / (1.0 - alpha)))
                if math.hypot(x_hi - x_lo, y_hi - y_lo) > 1e-9:
                    is_opt = exact_opt is not None and abs(lvl - exact_opt[2]) < 1e-3 * max(1.0, abs(exact_opt[2]))
                    style = "violet!80!black, very thick" if is_opt else "blue!60!violet, thick"
                    blocks.append(
                        f"  \\addplot[{style}] coordinates {{({_fmt(x_lo, 3)},{_fmt(y_lo, 3)}) ({_fmt(x_hi, 3)},{_fmt(y_hi, 3)})}};"
                    )
                    blocks.append(f"  \\addlegendentry{{${n.fn_name}={_fmt(lvl, 2)}$}}")
            return blocks

        xs_curve = _linspace(xmin, xmax, 100)
        for lvl in levels:
            base_lvl = lvl - c_shift
            if base_lvl <= 0:
                continue
            lvl_r = base_lvl ** rho
            coords: list[str] = []
            for x in xs_curve:
                rem = (lvl_r - alpha * (x ** rho)) / (1.0 - alpha)
                if rem <= 1e-10:
                    continue
                y = rem ** (1.0 / rho)
                if ymin <= y <= ymax and math.isfinite(y):
                    coords.append(f"({_fmt(x, 3)},{_fmt(y, 3)})")
            if len(coords) >= 2:
                is_opt = exact_opt is not None and abs(lvl - exact_opt[2]) < 1e-3 * max(1.0, abs(exact_opt[2]))
                style = "violet!80!black, very thick" if is_opt else "blue!60!violet, thick"
                blocks.append(f"  \\addplot[{style}, smooth] coordinates {{{' '.join(coords)}}};")
                blocks.append(f"  \\addlegendentry{{${n.fn_name}={_fmt(lvl, 2)}$}}")
        return blocks

    sigma_txt = "\\infty" if is_linear else _fmt(1.0 / (1.0 - rho), 2)
    return note_prefix + _build_2d_plot(
        f"${info['formula_num_latex']}$ ($\\sigma={sigma_txt}$)", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        exact_opt=exact_opt,
        use_analytical_curves=analytical_curves if not depends_xy else None,
        show_budget=show_budget,
    )

def generate_leontief_2d(params: dict[str, Any]) -> str:
    A = _safe_float(params, "A", 1.0)
    a = _safe_float(params, "a", 1.0)
    b = _safe_float(params, "b", 1.5)
    if A <= 0.0 or a <= 0.0 or b <= 0.0:
        raise ValueError("En Leontief, A, a y b deben ser > 0.")

    xmin, xmax = max(0.0, _safe_float(params, "xmin", 0.0)), _safe_float(params, "xmax", 10.0)
    ymin, ymax = max(0.0, _safe_float(params, "ymin", 0.0)), _safe_float(params, "ymax", 10.0)
    if xmax <= xmin or ymax <= ymin:
        raise ValueError("Los límites del dominio deben cumplir xmax > xmin y ymax > ymin.")

    info = describe_macro("leontief_2d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _leontief_eval(x, y, A, a, b), extra_ast, params, n, extra_vars, depends_xy)

    show_budget = bool(params.get("show_budget", True))
    show_ray = bool(params.get("show_ray", True))
    px, py, income = _safe_float(params, "px", 2.0), _safe_float(params, "py", 1.5), _safe_float(params, "income", 18.0)

    exact_opt: tuple[float, float, float] | None = None
    if show_budget and not depends_xy:
        if px <= 0 or py <= 0 or income <= 0:
            raise ValueError("Los precios y el presupuesto deben ser > 0.")
        denom = a * px + b * py
        x_s = (a * income) / denom
        y_s = (b * income) / denom
        exact_opt = (x_s, y_s, eval_fn(x_s, y_s)[0])
        xmax = max(xmax, x_s * 1.15)
        ymax = max(ymax, y_s * 1.15)

    def analytical_curves(_: list[float]) -> list[str]:
        c_shift = _eval_ast(extra_ast, _build_env(1.0, 1.0, params, n, extra_vars)) if (extra_ast is not None and not depends_xy) else 0.0
        default_levels = (
            [0.6 * (exact_opt[2] - c_shift) + c_shift, exact_opt[2], 1.35 * (exact_opt[2] - c_shift) + c_shift]
            if exact_opt is not None
            else [2.0 + c_shift, 4.0 + c_shift, 6.0 + c_shift]
        )
        levels = _parse_levels(str(params.get("levels", "")), default_levels)
        blocks: list[str] = []

        if show_ray:
            x_ray = min(xmax, (a / b) * ymax)
            y_ray = (b / a) * x_ray
            blocks.append(
                f"  \\addplot[arfexAmber, densely dashed, thick] coordinates {{(0,0) ({_fmt(x_ray, 3)},{_fmt(y_ray, 3)})}};"
            )
            blocks.append(
                f"  \\addlegendentry{{${n.var_y}=\\frac{{{_fmt(b,2)}}}{{{_fmt(a,2)}}}{n.var_x}$}}"
            )

        for lvl in levels:
            base_lvl = lvl - c_shift
            if base_lvl <= 0.0:
                continue
            xv = (a * base_lvl) / A
            yv = (b * base_lvl) / A
            if xv > xmax or yv > ymax:
                continue
            is_opt = exact_opt is not None and abs(lvl - exact_opt[2]) < 1e-3 * max(1.0, abs(exact_opt[2]))
            style = "blue!80!black, very thick" if is_opt else "blue!55!cyan, thick"
            blocks.append(
                f"  \\addplot[{style}] coordinates {{({_fmt(xv, 3)},{_fmt(ymax, 3)}) ({_fmt(xv, 3)},{_fmt(yv, 3)}) ({_fmt(xmax, 3)},{_fmt(yv, 3)})}};"
            )
            blocks.append(f"  \\addlegendentry{{${n.fn_name}={_fmt(lvl, 2)}$}}")
        return blocks

    return _build_2d_plot(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        exact_opt=exact_opt,
        use_analytical_curves=analytical_curves if not depends_xy else None,
        show_budget=show_budget,
    )

def generate_quasilineal_2d(params: dict[str, Any]) -> str:
    g_kind = _normalize_g_kind(params.get("g_kind", "ln"))
    A = _safe_float(params, "A", 4.0)
    b = _safe_float(params, "b", 1.0)
    alpha = _safe_float(params, "alpha", 0.5)
    if A <= 0.0 or b <= 0.0:
        raise ValueError("En cuasilineal, A y b deben ser > 0.")
    if g_kind == "pow" and not (0.0 < alpha < 1.0):
        raise ValueError("En cuasilineal con potencia, alpha debe estar en (0, 1).")

    x_floor = 0.05 if g_kind == "ln" else 0.0
    xmin = max(x_floor, _safe_float(params, "xmin", x_floor))
    xmax = _safe_float(params, "xmax", 10.0)
    ymin = max(0.0, _safe_float(params, "ymin", 0.0))
    ymax = _safe_float(params, "ymax", 10.0)
    if xmax <= xmin or ymax <= ymin:
        raise ValueError("Los límites del dominio deben cumplir xmax > xmin y ymax > ymin.")

    info = describe_macro("quasilineal_2d", {**params, "g_kind": g_kind})
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(
        lambda x, y: _quasilineal_eval(x, y, A, b, g_kind, alpha),
        extra_ast, params, n, extra_vars, depends_xy,
    )

    show_budget = bool(params.get("show_budget", True))
    show_income_path = bool(params.get("show_income_path", True))
    px, py, income = _safe_float(params, "px", 2.0), _safe_float(params, "py", 1.5), _safe_float(params, "income", 18.0)

    exact_opt: tuple[float, float, float] | None = None
    x_int: float | None = None
    is_corner = False
    note_prefix = ""
    if show_budget and not depends_xy:
        if px <= 0 or py <= 0 or income <= 0:
            raise ValueError("Los precios y el presupuesto deben ser > 0.")
        kappa = (b * px) / (A * py)
        if g_kind == "ln":
            x_int = 1.0 / kappa
        elif g_kind == "sqrt":
            x_int = 1.0 / (4.0 * kappa * kappa)
        else:
            x_int = (alpha / kappa) ** (1.0 / (1.0 - alpha))

        x_max_budget = income / px
        if x_int <= x_max_budget:
            x_s = x_int
            y_s = (income - px * x_int) / py
        else:
            x_s = x_max_budget
            y_s = 0.0
            is_corner = True
            note_prefix = (
                f"% Nota: solución de esquina en ({_fmt(x_s,2)}, 0) porque "
                f"M/p_x = {_fmt(x_max_budget,2)} < x_int = {_fmt(x_int,2)}\n"
            )
        exact_opt = (x_s, y_s, eval_fn(x_s, y_s)[0])
        xmax = max(xmax, x_s * 1.15)
        ymax = max(ymax, y_s * 1.15)

    def analytical_curves(_: list[float]) -> list[str]:
        c_shift = _eval_ast(extra_ast, _build_env(1.0, 1.0, params, n, extra_vars)) if (extra_ast is not None and not depends_xy) else 0.0
        step = 0.22 * b * (ymax - ymin)
        if exact_opt is not None:
            default_levels = [exact_opt[2] - step, exact_opt[2], exact_opt[2] + step]
        else:
            x_mid = 0.5 * (xmin + xmax)
            y_mid = 0.5 * (ymin + ymax)
            v_mid = A * _quasilineal_g_val(x_mid, g_kind, alpha) + b * y_mid + c_shift
            default_levels = [v_mid - step, v_mid, v_mid + step]
        levels = _parse_levels(str(params.get("levels", "")), default_levels)

        # Muestreo cuadrático para suavizar la curvatura cerca de x = 0
        xs_curve = [xmin + (xmax - xmin) * (t * t) for t in _linspace(0.0, 1.0, 100)]
        blocks: list[str] = []

        if show_income_path and x_int is not None and xmin <= x_int <= xmax:
            blocks.append(
                f"  \\addplot[arfexAmber, densely dashed, thick] coordinates {{({_fmt(x_int, 3)},0) ({_fmt(x_int, 3)},{_fmt(ymax, 3)})}};"
            )
            blocks.append(f"  \\addlegendentry{{${n.var_x}_{{\\text{{int}}}}={_fmt(x_int, 2)}$}}")

        for lvl in levels:
            base_lvl = lvl - c_shift
            extra_xs: list[float] = []
            for y_edge in (0.0, ymax):
                u_ratio = (base_lvl - b * y_edge) / A
                if g_kind == "ln":
                    if u_ratio <= math.log(max(xmax, 1.0)):
                        x_edge = math.exp(u_ratio)
                        if xmin <= x_edge <= xmax:
                            extra_xs.append(x_edge)
                elif u_ratio >= 0.0:
                    x_edge = (u_ratio * u_ratio) if g_kind == "sqrt" else (u_ratio ** (1.0 / alpha))
                    if xmin <= x_edge <= xmax:
                        extra_xs.append(x_edge)

            coords: list[str] = []
            for x in sorted(set(xs_curve + extra_xs)):
                y = (base_lvl - A * _quasilineal_g_val(x, g_kind, alpha)) / b
                if -1e-9 <= y <= ymax + 1e-9 and math.isfinite(y):
                    coords.append(f"({_fmt(x, 3)},{_fmt(max(0.0, min(ymax, y)), 3)})")
            if len(coords) >= 2:
                is_opt = exact_opt is not None and abs(lvl - exact_opt[2]) < 1e-3 * max(1.0, abs(exact_opt[2]))
                style = "blue!80!black, very thick" if is_opt else "blue!55!cyan, thick"
                blocks.append(f"  \\addplot[{style}, smooth] coordinates {{{' '.join(coords)}}};")
                blocks.append(f"  \\addlegendentry{{${n.fn_name}={_fmt(lvl, 2)}$}}")
        return blocks

    title = f"${info['formula_num_latex']}$" + (" (esquina)" if is_corner else "")
    return note_prefix + _build_2d_plot(
        title, info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        exact_opt=exact_opt,
        use_analytical_curves=analytical_curves if not depends_xy else None,
        show_budget=show_budget,
    )

def generate_quadratic_2d(params: dict[str, Any]) -> str:
    a, b, c = _safe_float(params, "a", -1.0), _safe_float(params, "b", -1.0), _safe_float(params, "c", 0.4)
    d, e = _safe_float(params, "d", 8.0), _safe_float(params, "e", 6.0)
    xmin, xmax = _safe_float(params, "xmin", 0.0), _safe_float(params, "xmax", 8.0)
    ymin, ymax = _safe_float(params, "ymin", 0.0), _safe_float(params, "ymax", 8.0)
    info = describe_macro("quadratic_2d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _quad_eval(x, y, a, b, c, d, e), extra_ast, params, n, extra_vars, depends_xy)

    crit: tuple[float, float, float] | None = None
    if not depends_xy:
        det = 4.0 * a * b - c * c
        if abs(det) > 1e-9:
            xc = (-2.0 * b * d + c * e) / det
            yc = (-2.0 * a * e + c * d) / det
            crit = (xc, yc, eval_fn(xc, yc)[0])

    def analytical_curves(_: list[float]) -> list[str]:
        if abs(b) <= 1e-9 or crit is None:
            return []
        c_shift = _eval_ast(extra_ast, _build_env(1.0, 1.0, params, n, extra_vars)) if (extra_ast is not None and not depends_xy) else 0.0
        base_f = crit[2] - c_shift
        default_levels = (
            [base_f - 12.0 + c_shift, base_f - 6.0 + c_shift, base_f - 2.0 + c_shift]
            if a < 0
            else [base_f + 2.0 + c_shift, base_f + 6.0 + c_shift, base_f + 12.0 + c_shift]
        )
        levels = _parse_levels(str(params.get("levels", "")), default_levels)
        xs = _linspace(xmin, xmax, 110)
        blocks: list[str] = []
        for lvl in levels:
            adj = lvl - c_shift
            upper, lower = [], []
            for x in xs:
                disc = (c * x + e) ** 2 - 4.0 * b * (a * x * x + d * x - adj)
                if disc < 0:
                    continue
                sq = math.sqrt(disc)
                y1 = (-(c * x + e) + sq) / (2.0 * b)
                y2 = (-(c * x + e) - sq) / (2.0 * b)
                if ymin <= y1 <= ymax:
                    upper.append(f"({_fmt(x, 3)},{_fmt(y1, 3)})")
                if ymin <= y2 <= ymax:
                    lower.append(f"({_fmt(x, 3)},{_fmt(y2, 3)})")
            if len(upper) >= 2:
                blocks.append(f"  \\addplot[blue!60!cyan, thick, smooth, forget plot] coordinates {{{' '.join(upper)}}};")
            if len(lower) >= 2:
                blocks.append(f"  \\addplot[blue!60!cyan, thick, smooth, forget plot] coordinates {{{' '.join(lower)}}};")
        return blocks

    return _build_2d_plot(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        use_analytical_curves=analytical_curves if (not depends_xy and crit is not None and abs(b) > 1e-9) else None,
        crit_point=crit,
        default_normalize=False,
    )

def generate_custom_2d(params: dict[str, Any]) -> str:
    xmin, xmax = max(0.05, _safe_float(params, "xmin", 0.25)), _safe_float(params, "xmax", 8.0)
    ymin, ymax = max(0.05, _safe_float(params, "ymin", 0.25)), _safe_float(params, "ymax", 8.0)
    if xmax <= xmin or ymax <= ymin:
        raise ValueError("Los límites deben cumplir xmax > xmin y ymax > ymin.")
    info = describe_macro("custom_2d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    expr_ast = _ast_simplify(_parse_expr_ast(str(params.get("expr", "A * x^alpha * y^beta")).strip()))
    vx_id, vy_id = _sym_to_ident(n.var_x, "x"), _sym_to_ident(n.var_y, "y")
    dx_ast = _ast_simplify(_ast_diff(expr_ast, {"x", vx_id}))
    dy_ast = _ast_simplify(_ast_diff(expr_ast, {"y", vy_id}))

    def custom_base(x: float, y: float) -> tuple[float, float, float]:
        env = _build_env(x, y, params, n, extra_vars)
        return (_eval_ast(expr_ast, env), _eval_ast(dx_ast, env), _eval_ast(dy_ast, env))

    eval_fn = _make_full_eval(custom_base, extra_ast, params, n, extra_vars, depends_xy)
    return _build_2d_plot(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        show_budget=bool(params.get("show_budget", False)),
    )


def _surface_3d_tikzpicture(
    title: str,
    info: dict[str, Any],
    eval_fn: Callable[[float, float], tuple[float, float, float]],
    params: dict[str, Any],
    *,
    xmin: float, xmax: float, ymin: float, ymax: float,
    x0: float, y0: float, samples: int, view_az: int, view_el: int,
    show_tangent: bool, arrow_len: float,
) -> str:
    n: Notation = info["notation"]
    include_derivatives = bool(params.get("include_derivatives", False))
    include_derivs_in_plot = bool(params.get("include_derivs_in_plot", False))
    xs, ys = _linspace(xmin, xmax, samples), _linspace(ymin, ymax, samples)
    zmin, zmax = float("inf"), float("-inf")
    surf_rows: list[str] = []
    for y in ys:
        for x in xs:
            try:
                z = eval_fn(x, y)[0]
            except (ValueError, ZeroDivisionError, OverflowError):
                z = float("nan")
            if math.isfinite(z):
                zmin, zmax = min(zmin, z), max(zmax, z)
                surf_rows.append(f"    {_fmt(x, 3)} {_fmt(y, 3)} {_fmt(z, 3)}")
            else:
                surf_rows.append(f"    {_fmt(x, 3)} {_fmt(y, 3)} nan")
        surf_rows.append("")
    if surf_rows and surf_rows[-1] == "":
        surf_rows.pop()
    if not math.isfinite(zmin) or not math.isfinite(zmax):
        raise ValueError("No se pudo evaluar la superficie en el dominio elegido.")

    z0, gx0, gy0 = eval_fn(x0, y0)
    gnorm = math.hypot(gx0, gy0)
    ux = (gx0 / gnorm) * arrow_len if gnorm > 1e-12 else 0.0
    uy = (gy0 / gnorm) * arrow_len if gnorm > 1e-12 else 0.0
    uz_tan = gx0 * ux + gy0 * uy
    z_base = min(0.0, zmin) if zmin >= 0 else zmin - 0.1 * max(1.0, zmax - zmin)
    z_top = zmax + 0.12 * max(1.0, zmax - zmin)

    lines = [
        f"% Macro ArfeX 3D: {info['formula_num_latex']} | {info['homogeneity_label']}",
        "\\begin{tikzpicture}",
        "  \\definecolor{arfexBurgundy}{HTML}{6E1423}",
        "  \\definecolor{arfexSlate}{HTML}{2D4F6C}",
        "  \\definecolor{arfexGold}{HTML}{D9A441}",
        "  \\definecolor{arfexAmber}{HTML}{B45309}",
        "\\begin{axis}[",
        "  width=10.8cm, height=8.6cm,",
        f"  view={{{view_az}}}{{{view_el}}},",
        f"  xmin={_fmt(xmin, 2)}, xmax={_fmt(xmax, 2)},",
        f"  ymin={_fmt(ymin, 2)}, ymax={_fmt(ymax, 2)},",
        f"  zmin={_fmt(z_base, 2)}, zmax={_fmt(z_top, 2)},",
        f"  xlabel={{${n.var_x}$}}, ylabel={{${n.var_y}$}}, zlabel={{${n.fn_name}({n.var_x},{n.var_y})$}},",
        f"  title={{{title}}},",
        "  colormap={arfex}{rgb255=(24,26,29) rgb255=(110,20,35) rgb255=(208,96,115) rgb255=(244,241,234)},",
        "  grid=major, grid style={gray!20},",
        "]",
        f"  \\addplot3[surf, shader=faceted interp, opacity=0.82, mesh/rows={samples}, mesh/cols={samples}] table {{",
        "    x y z",
        *surf_rows,
        "  };",
    ]
    if show_tangent:
        dx, dy = 0.24 * (xmax - xmin), 0.24 * (ymax - ymin)
        tx0, tx1 = max(xmin, x0 - dx), min(xmax, x0 + dx)
        ty0, ty1 = max(ymin, y0 - dy), min(ymax, y0 + dy)
        z00 = z0 + gx0 * (tx0 - x0) + gy0 * (ty0 - y0)
        z10 = z0 + gx0 * (tx1 - x0) + gy0 * (ty0 - y0)
        z11 = z0 + gx0 * (tx1 - x0) + gy0 * (ty1 - y0)
        z01 = z0 + gx0 * (tx0 - x0) + gy0 * (ty1 - y0)
        lines.append(
            f"  \\draw[fill=arfexGold, draw=arfexAmber, fill opacity=0.35] "
            f"(axis cs:{_fmt(tx0,3)},{_fmt(ty0,3)},{_fmt(z00,3)}) -- "
            f"(axis cs:{_fmt(tx1,3)},{_fmt(ty0,3)},{_fmt(z10,3)}) -- "
            f"(axis cs:{_fmt(tx1,3)},{_fmt(ty1,3)},{_fmt(z11,3)}) -- "
            f"(axis cs:{_fmt(tx0,3)},{_fmt(ty1,3)},{_fmt(z01,3)}) -- cycle;"
        )
    lines.extend([
        f"  \\addplot3[only marks, mark=*, mark size=2.2pt, arfexBurgundy] coordinates {{({_fmt(x0,3)},{_fmt(y0,3)},{_fmt(z0,3)})}};",
        f"  \\draw[dashed, gray!70!black] (axis cs:{_fmt(x0,3)},{_fmt(y0,3)},{_fmt(z_base,3)}) -- (axis cs:{_fmt(x0,3)},{_fmt(y0,3)},{_fmt(z0,3)});",
        f"  \\draw[-{{Stealth[length=2.2mm]}}, very thick, arfexSlate] (axis cs:{_fmt(x0,3)},{_fmt(y0,3)},{_fmt(z_base,3)}) -- (axis cs:{_fmt(x0+ux,3)},{_fmt(y0+uy,3)},{_fmt(z_base,3)}) node[right, font=\\small] {{$\\nabla {n.fn_name}$}};",
        f"  \\draw[-{{Stealth[length=2.2mm]}}, very thick, arfexBurgundy] (axis cs:{_fmt(x0,3)},{_fmt(y0,3)},{_fmt(z0,3)}) -- (axis cs:{_fmt(x0+ux,3)},{_fmt(y0+uy,3)},{_fmt(z0+uz_tan,3)});",
    ])
    if include_derivatives and include_derivs_in_plot:
        lines.append(_format_tikz_deriv_note(info))
    lines.extend(["\\end{axis}", "\\end{tikzpicture}"])
    return _append_derivatives_block("\n".join(lines), info, include_derivatives)


def generate_cobb_douglas_3d(params: dict[str, Any]) -> str:
    A, alpha, beta = _safe_float(params, "A", 1.0), _safe_float(params, "alpha", 0.4), _safe_float(params, "beta", 0.6)
    if A <= 0 or alpha <= 0 or beta <= 0:
        raise ValueError("En Cobb-Douglas 3D, A, alpha y beta deben ser > 0.")
    xmin, xmax = max(0.05, _safe_float(params, "xmin", 0.2)), _safe_float(params, "xmax", 6.0)
    ymin, ymax = max(0.05, _safe_float(params, "ymin", 0.2)), _safe_float(params, "ymax", 6.0)
    info = describe_macro("cobb_douglas_3d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _cobb_douglas_eval(x, y, A, alpha, beta), extra_ast, params, n, extra_vars, depends_xy)
    return _surface_3d_tikzpicture(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        x0=max(xmin, min(xmax, _safe_float(params, "x0", 2.5))),
        y0=max(ymin, min(ymax, _safe_float(params, "y0", 2.5))),
        samples=_safe_int(params, "samples", 14, lo=6, hi=28),
        view_az=_safe_int(params, "view_az", 125, lo=-180, hi=180),
        view_el=_safe_int(params, "view_el", 28, lo=5, hi=85),
        show_tangent=bool(params.get("show_tangent", True)),
        arrow_len=_safe_float(params, "arrow_len", 1.2),
    )


def generate_ces_3d(params: dict[str, Any]) -> str:
    alpha, rho = _safe_float(params, "alpha", 0.5), _safe_float(params, "rho", -0.5)
    if not (0.0 < alpha < 1.0) or rho > 1.0:
        raise ValueError("En CES 3D, alpha debe estar en (0,1) y rho <= 1.")
    xmin, xmax = max(0.05, _safe_float(params, "xmin", 0.25)), _safe_float(params, "xmax", 6.0)
    ymin, ymax = max(0.05, _safe_float(params, "ymin", 0.25)), _safe_float(params, "ymax", 6.0)
    info = describe_macro("ces_3d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _ces_eval(x, y, alpha, rho), extra_ast, params, n, extra_vars, depends_xy)
    return _surface_3d_tikzpicture(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        x0=max(xmin, min(xmax, _safe_float(params, "x0", 2.5))),
        y0=max(ymin, min(ymax, _safe_float(params, "y0", 2.5))),
        samples=_safe_int(params, "samples", 14, lo=6, hi=28),
        view_az=_safe_int(params, "view_az", 130, lo=-180, hi=180),
        view_el=_safe_int(params, "view_el", 26, lo=5, hi=85),
        show_tangent=bool(params.get("show_tangent", True)),
        arrow_len=_safe_float(params, "arrow_len", 1.2),
    )


def generate_quadratic_3d(params: dict[str, Any]) -> str:
    a, b, c = _safe_float(params, "a", -1.0), _safe_float(params, "b", -1.0), _safe_float(params, "c", 0.4)
    d, e = _safe_float(params, "d", 6.0), _safe_float(params, "e", 6.0)
    xmin, xmax = _safe_float(params, "xmin", 0.0), _safe_float(params, "xmax", 6.0)
    ymin, ymax = _safe_float(params, "ymin", 0.0), _safe_float(params, "ymax", 6.0)
    info = describe_macro("quadratic_3d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    eval_fn = _make_full_eval(lambda x, y: _quad_eval(x, y, a, b, c, d, e), extra_ast, params, n, extra_vars, depends_xy)
    return _surface_3d_tikzpicture(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        x0=max(xmin, min(xmax, _safe_float(params, "x0", 1.8))),
        y0=max(ymin, min(ymax, _safe_float(params, "y0", 2.0))),
        samples=_safe_int(params, "samples", 14, lo=6, hi=28),
        view_az=_safe_int(params, "view_az", 125, lo=-180, hi=180),
        view_el=_safe_int(params, "view_el", 28, lo=5, hi=85),
        show_tangent=bool(params.get("show_tangent", True)),
        arrow_len=_safe_float(params, "arrow_len", 1.1),
    )


def generate_custom_3d(params: dict[str, Any]) -> str:
    xmin, xmax = max(0.05, _safe_float(params, "xmin", 0.25)), _safe_float(params, "xmax", 6.0)
    ymin, ymax = max(0.05, _safe_float(params, "ymin", 0.25)), _safe_float(params, "ymax", 6.0)
    info = describe_macro("custom_3d", params)
    n: Notation = info["notation"]
    extra_ast, extra_vars, depends_xy = _compile_extra(params, n)
    expr_ast = _ast_simplify(_parse_expr_ast(str(params.get("expr", "A * x^alpha * y^beta")).strip()))
    vx_id, vy_id = _sym_to_ident(n.var_x, "x"), _sym_to_ident(n.var_y, "y")
    dx_ast = _ast_simplify(_ast_diff(expr_ast, {"x", vx_id}))
    dy_ast = _ast_simplify(_ast_diff(expr_ast, {"y", vy_id}))

    def custom_base(x: float, y: float) -> tuple[float, float, float]:
        env = _build_env(x, y, params, n, extra_vars)
        return (_eval_ast(expr_ast, env), _eval_ast(dx_ast, env), _eval_ast(dy_ast, env))

    eval_fn = _make_full_eval(custom_base, extra_ast, params, n, extra_vars, depends_xy)
    return _surface_3d_tikzpicture(
        f"${info['formula_num_latex']}$", info, eval_fn, params,
        xmin=xmin, xmax=xmax, ymin=ymin, ymax=ymax,
        x0=max(xmin, min(xmax, _safe_float(params, "x0", 2.5))),
        y0=max(ymin, min(ymax, _safe_float(params, "y0", 2.5))),
        samples=_safe_int(params, "samples", 14, lo=6, hi=28),
        view_az=_safe_int(params, "view_az", 125, lo=-180, hi=180),
        view_el=_safe_int(params, "view_el", 28, lo=5, hi=85),
        show_tangent=bool(params.get("show_tangent", True)),
        arrow_len=_safe_float(params, "arrow_len", 1.2),
    )

# ---------------------------------------------------------------------------
# Paleta de colores ArfeX (editable) y helpers TikZ
# ---------------------------------------------------------------------------

_HEX_COLOR_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")

ARFEX_THEMES: dict[str, dict[str, str]] = {
    "claro": {
        "bg": "#F4F1EA",
        "surface": "#EAE5DA",
        "border": "#CEC5B3",
        "text": "#111214",
        "muted": "#57534E",
        "sector_x": "#2D4F6C",
        "sector_y": "#8C583A",
        "contract": "#6E1423",
        "lens": "#D9A441",
        "accent": "#B45309",
        "efficient": "#84192B",
    },
    "sepia": {
        "bg": "#F6F0E4",
        "surface": "#ECE3D2",
        "border": "#C4B49A",
        "text": "#3B3126",
        "muted": "#8B7D6B",
        "sector_x": "#355068",
        "sector_y": "#8A4F34",
        "contract": "#6E1423",
        "lens": "#D49B35",
        "accent": "#A85519",
        "efficient": "#84192B",
    },
    "noche": {
        "bg": "#111214",
        "surface": "#181A1D",
        "border": "#2E3238",
        "text": "#F4F1EA",
        "muted": "#A8A39B",
        "sector_x": "#7BA7C9",
        "sector_y": "#D99471",
        "contract": "#D06073",
        "lens": "#E6BE68",
        "accent": "#E09F3E",
        "efficient": "#E892A1",
    },
}

_ARFEX_THEME_ALIASES = {
    "papel": "sepia",
    "paper": "sepia",
    "light": "claro",
    "dark": "noche",
    "oscuro": "noche",
}

_ARFEX_TIKZ_NAMES: dict[str, str] = {
    "bg": "arfexBg",
    "surface": "arfexSurface",
    "border": "arfexBorder",
    "text": "arfexText",
    "muted": "arfexMuted",
    "sector_x": "arfexSectorX",
    "sector_y": "arfexSectorY",
    "contract": "arfexContract",
    "lens": "arfexLens",
    "accent": "arfexAccent",
    "efficient": "arfexEfficient",
}


def _hex_to_tikz_html(color: str) -> str:
    """Valida un hex #RRGGBB y devuelve RRGGBB en mayúsculas para xcolor {HTML}."""
    m = _HEX_COLOR_RE.match(str(color).strip())
    if not m:
        raise ValueError(f"Color hexadecimal inválido: {color!r}. Usa formato #RRGGBB.")
    return m.group(1).upper()


def get_arfex_palette(
    theme: str = "claro",
    overrides: dict[str, str] | None = None,
) -> dict[str, str]:
    """Devuelve la paleta ArfeX normalizada (#RRGGBB) con sobrescrituras opcionales."""
    raw_name = str(theme or "claro").strip().lower()
    canonical = _ARFEX_THEME_ALIASES.get(raw_name, raw_name)
    if canonical not in ARFEX_THEMES:
        valid = ", ".join(sorted(ARFEX_THEMES))
        raise ValueError(f"Tema ArfeX desconocido: {theme!r}. Usa uno de: {valid}.")
    palette = dict(ARFEX_THEMES[canonical])
    if overrides:
        for k, v in overrides.items():
            if k not in _ARFEX_TIKZ_NAMES:
                raise ValueError(f"Token de color ArfeX desconocido: {k!r}.")
            palette[k] = f"#{_hex_to_tikz_html(v)}"
    return {k: f"#{_hex_to_tikz_html(v)}" for k, v in palette.items()}


def _tikz_arfex_defs(palette: dict[str, str]) -> list[str]:
    """Genera definiciones \\definecolor autocontenidas dentro de tikzpicture."""
    return [
        f"  \\definecolor{{{tikz_name}}}{{HTML}}{{{_hex_to_tikz_html(palette[key])}}}"
        for key, tikz_name in _ARFEX_TIKZ_NAMES.items()
    ]


# ---------------------------------------------------------------------------
# Cálculo numérico exacto: Caja de Edgeworth de Producción y FPP (Cobb-Douglas)
# ---------------------------------------------------------------------------

def _clip_line_to_box(
    x0: float,
    y0: float,
    slope: float,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    half_span: float,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Recorta una recta que pasa por (x0, y0) con pendiente dada al rectángulo."""
    t_lo = max(-half_span, xmin - x0)
    t_hi = min(half_span, xmax - x0)
    if abs(slope) > 1e-12:
        ty1 = (ymin - y0) / slope
        ty2 = (ymax - y0) / slope
        t_lo = max(t_lo, min(ty1, ty2))
        t_hi = min(t_hi, max(ty1, ty2))
    if t_hi < t_lo:
        return (x0, y0), (x0, y0)
    return (x0 + t_lo, y0 + slope * t_lo), (x0 + t_hi, y0 + slope * t_hi)


def _cd_sector(
    k: float,
    l: float,
    scale: float,
    alpha: float,
    beta: float,
) -> tuple[float, float, float, float]:
    """Evalúa sector Cobb-Douglas: (producción, PMg_K, PMg_L, TMST_{K,L})."""
    val = scale * (k ** alpha) * (l ** beta)
    pmg_k = alpha * val / k
    pmg_l = beta * val / l
    tmst = (alpha / beta) * (l / k)
    return val, pmg_k, pmg_l, tmst


def _contract_curve_l(k: float, k_bar: float, l_bar: float, r_x: float, r_y: float) -> float:
    """Curva de contrato exacta L_X*(K_X) para dos sectores Cobb-Douglas."""
    if k <= 0.0:
        return 0.0
    if k >= k_bar:
        return l_bar
    denom = r_x * (k_bar - k) + r_y * k
    return (r_y * l_bar * k) / denom


def _bisect_root(fn: Callable[[float], float], lo: float, hi: float, iters: int = 56) -> float:
    """Bisección segura asumiendo cambio de signo entre lo y hi."""
    f_lo = fn(lo)
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        f_mid = fn(mid)
        if abs(f_mid) < 1e-12 or abs(hi - lo) < 1e-12:
            return mid
        if (f_lo > 0.0) == (f_mid > 0.0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _compute_edgeworth_fpp_data(params: dict[str, Any]) -> dict[str, Any]:
    """Calcula toda la geometría y métricas de Edgeworth + FPP en Python puro."""
    k_bar = _safe_float(params, "K_bar", 10.0)
    l_bar = _safe_float(params, "L_bar", 10.0)
    a_x = _safe_float(params, "A_x", 1.0)
    alpha_x = _safe_float(params, "alpha_x", 0.6)
    beta_x = _safe_float(params, "beta_x", 0.4)
    a_y = _safe_float(params, "A_y", 1.0)
    alpha_y = _safe_float(params, "alpha_y", 0.3)
    beta_y = _safe_float(params, "beta_y", 0.7)

    if min(k_bar, l_bar, a_x, alpha_x, beta_x, a_y, alpha_y, beta_y) <= 0.0:
        raise ValueError("Dotaciones (K_bar, L_bar), escalas y exponentes deben ser > 0.")

    eps_k = 1e-4 * k_bar
    eps_l = 1e-4 * l_bar
    k0 = max(eps_k, min(k_bar - eps_k, _safe_float(params, "K_x", 0.32 * k_bar)))
    l0 = max(eps_l, min(l_bar - eps_l, _safe_float(params, "L_x", 0.68 * l_bar)))
    samples = _safe_int(params, "samples", 48, lo=12, hi=140)

    r_x = alpha_x / beta_x
    r_y = alpha_y / beta_y

    palette = get_arfex_palette(
        theme=str(params.get("theme", "claro")),
        overrides=params.get("arfex_colors") if isinstance(params.get("arfex_colors"), dict) else None,
    )

    x0, pmg_kx, pmg_lx, tmst_x = _cd_sector(k0, l0, a_x, alpha_x, beta_x)
    y0, pmg_ky, pmg_ly, tmst_y = _cd_sector(k_bar - k0, l_bar - l0, a_y, alpha_y, beta_y)

    # Curva de contrato en la caja
    ks_cc = _linspace(0.0, k_bar, samples)
    contract_curve = [(k, _contract_curve_l(k, k_bar, l_bar, r_x, r_y)) for k in ks_cc]

    # Isocuantas que pasan por la asignación actual (k0, l0)
    def l_x_iso(k: float) -> float:
        return (x0 / (a_x * (k ** alpha_x))) ** (1.0 / beta_x)

    def l_y_iso(k: float) -> float:
        return l_bar - (y0 / (a_y * ((k_bar - k) ** alpha_y))) ** (1.0 / beta_y)

    k_min_x = max(eps_k, (x0 / (a_x * (l_bar ** beta_x))) ** (1.0 / alpha_x))
    k_max_y = min(k_bar - eps_k, k_bar - (y0 / (a_y * (l_bar ** beta_y))) ** (1.0 / alpha_y))

    isoquant_x = [
        (k, l)
        for k in _linspace(k_min_x, k_bar - eps_k, samples)
        for l in [l_x_iso(k)]
        if 0.0 <= l <= l_bar and math.isfinite(l)
    ]
    isoquant_y = [
        (k, l)
        for k in _linspace(eps_k, k_max_y, samples)
        for l in [l_y_iso(k)]
        if 0.0 <= l <= l_bar and math.isfinite(l)
    ]

    # Lente de mejora paretiana por bisección (sin autointersecciones)
    def gap(k: float) -> float:
        return l_y_iso(k) - l_x_iso(k)

    is_efficient = abs(tmst_x - tmst_y) <= 1e-4 * max(1.0, tmst_x, tmst_y)
    lens_interval: tuple[float, float] | None = None
    pareto_lens: list[tuple[float, float]] = []

    if not is_efficient and k_max_y > k_min_x:
        if tmst_x > tmst_y and k0 < k_max_y:
            seed = next(
                (
                    k0 + frac * (k_max_y - k0)
                    for frac in (0.02, 0.005, 0.001, 0.0002, 0.08, 0.2)
                    if k0 + frac * (k_max_y - k0) < k_max_y and gap(k0 + frac * (k_max_y - k0)) > 0.0
                ),
                None,
            )
            if seed is not None:
                k_hi = k_max_y if gap(k_max_y) > 0.0 else _bisect_root(gap, seed, k_max_y)
                lens_interval = (k0, k_hi)
        elif tmst_x < tmst_y and k0 > k_min_x:
            seed = next(
                (
                    k0 - frac * (k0 - k_min_x)
                    for frac in (0.02, 0.005, 0.001, 0.0002, 0.08, 0.2)
                    if k0 - frac * (k0 - k_min_x) > k_min_x and gap(k0 - frac * (k0 - k_min_x)) > 0.0
                ),
                None,
            )
            if seed is not None:
                k_lo = k_min_x if gap(k_min_x) > 0.0 else _bisect_root(gap, k_min_x, seed)
                lens_interval = (k_lo, k0)

    if lens_interval is not None and lens_interval[1] - lens_interval[0] > 1e-6 * k_bar:
        ks_lens = _linspace(lens_interval[0], lens_interval[1], max(20, samples // 2))
        upper = [(k, max(0.0, min(l_bar, l_y_iso(k)))) for k in ks_lens]
        lower = [(k, max(0.0, min(l_bar, l_x_iso(k)))) for k in reversed(ks_lens)]
        pareto_lens = upper + lower

    # FPP exacta parametrizada sobre la curva de contrato
    def _ppf_curve_for(kb: float, lb: float, ax: float, ay: float) -> tuple[list[tuple[float, float]], float, float]:
        x_max = ax * (kb ** alpha_x) * (lb ** beta_x)
        y_max = ay * (kb ** alpha_y) * (lb ** beta_y)
        pts: list[tuple[float, float]] = [(0.0, y_max)]
        for k in _linspace(0.005 * kb, 0.995 * kb, samples):
            lk = _contract_curve_l(k, kb, lb, r_x, r_y)
            xv = ax * (k ** alpha_x) * (lk ** beta_x)
            yv = ay * ((kb - k) ** alpha_y) * ((lb - lk) ** beta_y)
            pts.append((xv, yv))
        pts.append((x_max, 0.0))
        return pts, x_max, y_max

    ppf_curve, x_max, y_max = _ppf_curve_for(k_bar, l_bar, a_x, a_y)

    ref_ppf_curve: list[tuple[float, float]] = []
    if bool(params.get("show_ref_fpp", False)):
        ref_kb = max(1e-3, _safe_float(params, "ref_K_bar", k_bar))
        ref_lb = max(1e-3, _safe_float(params, "ref_L_bar", l_bar))
        ref_ax = max(1e-3, _safe_float(params, "ref_A_x", a_x))
        ref_ay = max(1e-3, _safe_float(params, "ref_A_y", a_y))
        ref_ppf_curve, rx_m, ry_m = _ppf_curve_for(ref_kb, ref_lb, ref_ax, ref_ay)
        x_max = max(x_max, rx_m)
        y_max = max(y_max, ry_m)

    # Proyección radial de eficiencia (Farrell) desde (X0, Y0) hacia la FPP
    target_ratio = y0 / x0
    lo_r = 1e-6 * k_bar
    hi_r = (1.0 - 1e-6) * k_bar

    def ratio_diff(k: float) -> float:
        lk = _contract_curve_l(k, k_bar, l_bar, r_x, r_y)
        xv = a_x * (k ** alpha_x) * (lk ** beta_x)
        yv = a_y * ((k_bar - k) ** alpha_y) * ((l_bar - lk) ** beta_y)
        return (yv / xv) - target_ratio

    if ratio_diff(lo_r) <= 0.0:
        k_eff = lo_r
    elif ratio_diff(hi_r) >= 0.0:
        k_eff = hi_r
    else:
        k_eff = _bisect_root(ratio_diff, lo_r, hi_r)

    l_eff = _contract_curve_l(k_eff, k_bar, l_bar, r_x, r_y)
    x_eff, pmg_kx_eff, _, _ = _cd_sector(k_eff, l_eff, a_x, alpha_x, beta_x)
    y_eff, pmg_ky_eff, _, _ = _cd_sector(k_bar - k_eff, l_bar - l_eff, a_y, alpha_y, beta_y)
    tmt_xy = pmg_ky_eff / pmg_kx_eff
    efficiency = min(1.0, x0 / x_eff)

    return {
        "k_bar": k_bar,
        "l_bar": l_bar,
        "a_x": a_x,
        "alpha_x": alpha_x,
        "beta_x": beta_x,
        "a_y": a_y,
        "alpha_y": alpha_y,
        "beta_y": beta_y,
        "k0": k0,
        "l0": l0,
        "x0": x0,
        "y0": y0,
        "x_max": x_max,
        "y_max": y_max,
        "pmg_kx": pmg_kx,
        "pmg_lx": pmg_lx,
        "pmg_ky": pmg_ky,
        "pmg_ly": pmg_ly,
        "tmst_x": tmst_x,
        "tmst_y": tmst_y,
        "tmt_xy": tmt_xy,
        "k_eff": k_eff,
        "l_eff": l_eff,
        "x_eff": x_eff,
        "y_eff": y_eff,
        "efficiency": efficiency,
        "is_efficient": is_efficient,
        "lens_interval": lens_interval,
        "contract_curve": contract_curve,
        "isoquant_x": isoquant_x,
        "isoquant_y": isoquant_y,
        "pareto_lens": pareto_lens,
        "ppf_curve": ppf_curve,
        "ref_ppf_curve": ref_ppf_curve,
        "palette": palette,
    }


def _coords_str(points: list[tuple[float, float]]) -> str:
    return " ".join(f"({_fmt(px, 3)},{_fmt(py, 3)})" for px, py in points)


def _edgeworth_axis_lines(
    data: dict[str, Any],
    n: Notation,
    *,
    show_lens: bool,
    show_tangents: bool,
    name: str | None = None,
    width: str = "8.8cm",
    height: str = "7.2cm",
) -> list[str]:
    k_bar, l_bar = data["k_bar"], data["l_bar"]
    k0, l0 = data["k0"], data["l0"]
    opts = [
        f"name={name}," if name else "",
        f"width={width}, height={height},",
        f"xmin=0, xmax={_fmt(k_bar, 2)},",
        f"ymin=0, ymax={_fmt(l_bar, 2)},",
        f"xlabel={{${n.var_x}_X$ (origen $O_X$)}}, ylabel={{${n.var_y}_X$}},",
        "title={Caja de Edgeworth de Producción},",
        "axis background/.style={fill=arfexBg},",
        "axis line style={draw=arfexBorder, thick},",
        "tick label style={text=arfexText, font=\\scriptsize},",
        "label style={text=arfexText, font=\\small},",
        "title style={text=arfexText, font=\\small\\bfseries},",
        "grid=major, grid style={draw=arfexMuted, opacity=0.25},",
        "legend pos=north west,",
        "legend style={fill=arfexSurface, draw=arfexBorder, text=arfexText, font=\\scriptsize, fill opacity=0.92, text opacity=1},",
        "legend cell align=left, clip=true,",
    ]
    lines = ["\\begin{axis}[", *[f"  {o}" for o in opts if o], "]"]

    if show_lens and len(data["pareto_lens"]) >= 4:
        lines.append(
            f"  \\addplot[fill=arfexLens, fill opacity=0.30, draw=none] coordinates {{{_coords_str(data['pareto_lens'])}}} \\closedcycle;"
        )
        lines.append("  \\addlegendentry{Lente paretiana}")

    lines.append(
        f"  \\addplot[arfexContract, very thick, smooth] coordinates {{{_coords_str(data['contract_curve'])}}};"
    )
    lines.append("  \\addlegendentry{Curva de contrato}")

    if len(data["isoquant_x"]) >= 2:
        lines.append(
            f"  \\addplot[arfexSectorX, thick, smooth] coordinates {{{_coords_str(data['isoquant_x'])}}};"
        )
        lines.append(f"  \\addlegendentry{{$X={_fmt(data['x0'], 2)}$}}")

    if len(data["isoquant_y"]) >= 2:
        lines.append(
            f"  \\addplot[arfexSectorY, thick, smooth] coordinates {{{_coords_str(data['isoquant_y'])}}};"
        )
        lines.append(f"  \\addlegendentry{{${n.fn_name}={_fmt(data['y0'], 2)}$}}")

    if show_tangents:
        p1x, p2x = _clip_line_to_box(k0, l0, -data["tmst_x"], 0.0, k_bar, 0.0, l_bar, 0.24 * k_bar)
        p1y, p2y = _clip_line_to_box(k0, l0, -data["tmst_y"], 0.0, k_bar, 0.0, l_bar, 0.24 * k_bar)
        lines.append(
            f"  \\addplot[arfexSectorX, dashed, thin, forget plot] coordinates {{({_fmt(p1x[0],3)},{_fmt(p1x[1],3)}) ({_fmt(p2x[0],3)},{_fmt(p2x[1],3)})}};"
        )
        lines.append(
            f"  \\addplot[arfexSectorY, dashed, thin, forget plot] coordinates {{({_fmt(p1y[0],3)},{_fmt(p1y[1],3)}) ({_fmt(p2y[0],3)},{_fmt(p2y[1],3)})}};"
        )

    lines.extend([
        f"  \\addplot[only marks, mark=*, mark size=2.6pt, arfexAccent] coordinates {{({_fmt(k0,3)},{_fmt(l0,3)})}};",
        f"  \\node[anchor=south west, font=\\scriptsize, text=arfexAccent] at (axis cs:{_fmt(k0,3)},{_fmt(l0,3)}) {{$A({_fmt(k0,2)},\\,{_fmt(l0,2)})$}};",
        f"  \\addplot[only marks, mark=diamond*, mark size=2.6pt, arfexEfficient, forget plot] coordinates {{({_fmt(data['k_eff'],3)},{_fmt(data['l_eff'],3)})}};",
        f"  \\node[anchor=north east, font=\\scriptsize, text=arfexText] at (axis cs:{_fmt(k_bar,2)},{_fmt(l_bar,2)}) {{$O_Y({_fmt(k_bar,1)},\\,{_fmt(l_bar,1)})$}};",
        "\\end{axis}",
    ])
    return lines


def _fpp_axis_lines(
    data: dict[str, Any],
    n: Notation,
    *,
    show_radial: bool,
    show_tangents: bool,
    at_expr: str | None = None,
    width: str = "8.8cm",
    height: str = "7.2cm",
) -> list[str]:
    x_max = data["x_max"] * 1.06
    y_max = data["y_max"] * 1.06
    x0, y0 = data["x0"], data["y0"]
    xe, ye = data["x_eff"], data["y_eff"]

    opts = [
        at_expr if at_expr else "",
        f"width={width}, height={height},",
        f"xmin=0, xmax={_fmt(x_max, 2)},",
        f"ymin=0, ymax={_fmt(y_max, 2)},",
        f"xlabel={{$X$}}, ylabel={{${n.fn_name}$}},",
        "title={Frontera de Posibilidades (FPP)},",
        "axis background/.style={fill=arfexBg},",
        "axis line style={draw=arfexBorder, thick},",
        "tick label style={text=arfexText, font=\\scriptsize},",
        "label style={text=arfexText, font=\\small},",
        "title style={text=arfexText, font=\\small\\bfseries},",
        "grid=major, grid style={draw=arfexMuted, opacity=0.25},",
        "legend pos=north east,",
        "legend style={fill=arfexSurface, draw=arfexBorder, text=arfexText, font=\\scriptsize, fill opacity=0.92, text opacity=1},",
        "legend cell align=left, clip=true,",
    ]
    lines = ["\\begin{axis}[", *[f"  {o}" for o in opts if o], "]"]

    if len(data["ref_ppf_curve"]) >= 2:
        lines.append(
            f"  \\addplot[arfexMuted, dashed, thick, smooth] coordinates {{{_coords_str(data['ref_ppf_curve'])}}};"
        )
        lines.append("  \\addlegendentry{FPP ref.}")

    lines.append(
        f"  \\addplot[arfexContract, very thick, smooth] coordinates {{{_coords_str(data['ppf_curve'])}}};"
    )
    lines.append("  \\addlegendentry{FPP actual}")

    if show_radial:
        lines.append(
            f"  \\addplot[arfexAccent, dashed, thin, forget plot] coordinates {{(0,0) ({_fmt(xe,3)},{_fmt(ye,3)})}};"
        )

    if show_tangents:
        p1, p2 = _clip_line_to_box(xe, ye, -data["tmt_xy"], 0.0, x_max, 0.0, y_max, 0.25 * x_max)
        lines.append(
            f"  \\addplot[arfexEfficient, thick, densely dotted] coordinates {{({_fmt(p1[0],3)},{_fmt(p1[1],3)}) ({_fmt(p2[0],3)},{_fmt(p2[1],3)})}};"
        )
        lines.append(f"  \\addlegendentry{{TMT={_fmt(data['tmt_xy'], 2)}}}")

    lines.extend([
        f"  \\addplot[only marks, mark=*, mark size=2.6pt, arfexAccent] coordinates {{({_fmt(x0,3)},{_fmt(y0,3)})}};",
        f"  \\node[anchor=north east, font=\\scriptsize, text=arfexAccent] at (axis cs:{_fmt(x0,3)},{_fmt(y0,3)}) {{$A({_fmt(x0,2)},\\,{_fmt(y0,2)})$}};",
        f"  \\addplot[only marks, mark=diamond*, mark size=2.6pt, arfexEfficient] coordinates {{({_fmt(xe,3)},{_fmt(ye,3)})}};",
        f"  \\node[anchor=south west, font=\\scriptsize, text=arfexEfficient] at (axis cs:{_fmt(xe,3)},{_fmt(ye,3)}) {{$E({_fmt(xe,2)},\\,{_fmt(ye,2)})$}};",
        f"  \\node[anchor=south west, align=left, font=\\scriptsize, fill=arfexSurface, fill opacity=0.92, text opacity=1, draw=arfexBorder, text=arfexText, rounded corners=2pt, inner sep=2.5pt] at (rel axis cs:0.03,0.04) {{Ef. radial: {_fmt(100.0 * data['efficiency'], 1)}\\%}};",
        "\\end{axis}",
    ])
    return lines


def _describe_edgeworth_fpp(macro_id: str, params: dict[str, Any]) -> dict[str, Any]:
    """Metadatos simbólicos compatibles con describe_macro()."""
    n = _get_notation(params)
    d = _compute_edgeworth_fpp_data(params)
    k_sum_x = d["alpha_x"] + d["beta_x"]
    k_sum_y = d["alpha_y"] + d["beta_y"]
    both_h = abs(k_sum_x - k_sum_y) < 1e-6
    hom_label = (
        f"Sectores homogéneos k_X = {_fmt(k_sum_x, 2)}, k_Y = {_fmt(k_sum_y, 2)}"
        if not both_h
        else f"Ambos sectores homogéneos de grado k = {_fmt(k_sum_x, 2)}"
    )

    lhs_lx = f"X({n.var_x}_X, {n.var_y}_X),\\;{n.fn_name}({n.var_x}_Y, {n.var_y}_Y)"
    lhs_ht = f"X({_sym_to_html(n.var_x)}<sub>X</sub>, {_sym_to_html(n.var_y)}<sub>X</sub>), {_sym_to_html(n.fn_name)}({_sym_to_html(n.var_x)}<sub>Y</sub>, {_sym_to_html(n.var_y)}<sub>Y</sub>)"
    fx_lx = (
        f"X={_fmt(d['a_x'],2)}{n.var_x}_X^{{{_fmt(d['alpha_x'],2)}}}{n.var_y}_X^{{{_fmt(d['beta_x'],2)}}},\\;"
        f"{n.fn_name}={_fmt(d['a_y'],2)}{n.var_x}_Y^{{{_fmt(d['alpha_y'],2)}}}{n.var_y}_Y^{{{_fmt(d['beta_y'],2)}}}"
    )
    fx_ht = (
        f"X={_fmt(d['a_x'],2)}·{_sym_to_html(n.var_x)}<sub>X</sub><sup>{_fmt(d['alpha_x'],2)}</sup>·{_sym_to_html(n.var_y)}<sub>X</sub><sup>{_fmt(d['beta_x'],2)}</sup>, "
        f"{_sym_to_html(n.fn_name)}={_fmt(d['a_y'],2)}·{_sym_to_html(n.var_x)}<sub>Y</sub><sup>{_fmt(d['alpha_y'],2)}</sup>·{_sym_to_html(n.var_y)}<sub>Y</sub><sup>{_fmt(d['beta_y'],2)}</sup>"
    )
    dx_lx = f"\\text{{TMST}}^X_{{{n.var_x},{n.var_y}}} = \\frac{{{_fmt(d['alpha_x'],2)}}}{{{_fmt(d['beta_x'],2)}}}\\frac{{{n.var_y}_X}}{{{n.var_x}_X}} \\approx {_fmt(d['tmst_x'],3)}"
    dy_lx = f"\\text{{TMST}}^Y_{{{n.var_x},{n.var_y}}} = \\frac{{{_fmt(d['alpha_y'],2)}}}{{{_fmt(d['beta_y'],2)}}}\\frac{{{n.var_y}_Y}}{{{n.var_x}_Y}} \\approx {_fmt(d['tmst_y'],3)}"
    dx_ht = f"TMST<sup>X</sup> ≈ {_fmt(d['tmst_x'],3)}"
    dy_ht = f"TMST<sup>Y</sup> ≈ {_fmt(d['tmst_y'],3)}"

    deriv_block_latex = (
        "\\begin{align*}\n"
        f"  {dx_lx} \\\\\n"
        f"  {dy_lx} \\\\\n"
        f"  \\text{{TMT}}_{{X,{n.fn_name}}}(E) &= {_fmt(d['tmt_xy'], 3)} \\quad (\\text{{Ef. radial }} = {_fmt(100.0 * d['efficiency'], 1)}\\%)\n"
        "\\end{align*}"
    )
    return {
        "lhs_latex": lhs_lx,
        "lhs_html": lhs_ht,
        "formula_latex": fx_lx,
        "formula_num_latex": fx_lx,
        "formula_html": fx_ht,
        "formula_num_html": fx_ht,
        "dx_lhs_latex": f"\\text{{TMST}}^X_{{{n.var_x},{n.var_y}}}",
        "dy_lhs_latex": f"\\text{{TMST}}^Y_{{{n.var_x},{n.var_y}}}",
        "dx_latex": dx_lx,
        "dy_latex": dy_lx,
        "dx_num_latex": dx_lx,
        "dy_num_latex": dy_lx,
        "dx_html": dx_ht,
        "dy_html": dy_ht,
        "deriv_block_latex": deriv_block_latex,
        "is_homogeneous": both_h,
        "homogeneity_degree": k_sum_x if both_h else None,
        "homogeneity_label": hom_label,
        "notation": n,
        "extra_vars": {},
        "edgeworth_metrics": {
            "X0": d["x0"],
            "Y0": d["y0"],
            "tmst_x": d["tmst_x"],
            "tmst_y": d["tmst_y"],
            "tmt_xy": d["tmt_xy"],
            "X_eff": d["x_eff"],
            "Y_eff": d["y_eff"],
            "efficiency": d["efficiency"],
            "is_efficient": d["is_efficient"],
            "lens_interval": d["lens_interval"],
            "arfex_palette": d["palette"],
        },
    }


def generate_edgeworth_produccion_2d(params: dict[str, Any]) -> str:
    info = _describe_edgeworth_fpp("edgeworth_produccion_2d", params)
    data = _compute_edgeworth_fpp_data(params)
    lines = [
        f"% Macro ArfeX Edgeworth: {info['homogeneity_label']}",
        "\\begin{tikzpicture}",
        *_tikz_arfex_defs(data["palette"]),
        *_edgeworth_axis_lines(
            data,
            info["notation"],
            show_lens=bool(params.get("show_lens", True)),
            show_tangents=bool(params.get("show_tangents", True)),
        ),
        "\\end{tikzpicture}",
    ]
    return _append_derivatives_block("\n".join(lines), info, bool(params.get("include_derivatives", False)))


def generate_fpp_2d(params: dict[str, Any]) -> str:
    info = _describe_edgeworth_fpp("fpp_2d", params)
    data = _compute_edgeworth_fpp_data(params)
    lines = [
        f"% Macro ArfeX FPP: {info['homogeneity_label']}",
        "\\begin{tikzpicture}",
        *_tikz_arfex_defs(data["palette"]),
        *_fpp_axis_lines(
            data,
            info["notation"],
            show_radial=bool(params.get("show_radial", True)),
            show_tangents=bool(params.get("show_tangents", True)),
        ),
        "\\end{tikzpicture}",
    ]
    return _append_derivatives_block("\n".join(lines), info, bool(params.get("include_derivatives", False)))


def generate_edgeworth_fpp_2d(params: dict[str, Any]) -> str:
    info = _describe_edgeworth_fpp("edgeworth_fpp_2d", params)
    data = _compute_edgeworth_fpp_data(params)
    lines = [
        f"% Macro ArfeX Edgeworth + FPP: {info['homogeneity_label']}",
        "\\begin{tikzpicture}",
        *_tikz_arfex_defs(data["palette"]),
        *_edgeworth_axis_lines(
            data,
            info["notation"],
            show_lens=bool(params.get("show_lens", True)),
            show_tangents=bool(params.get("show_tangents", True)),
            name="edgeworth_ax",
            width="8.0cm",
            height="6.8cm",
        ),
        *_fpp_axis_lines(
            data,
            info["notation"],
            show_radial=bool(params.get("show_radial", True)),
            show_tangents=bool(params.get("show_tangents", True)),
            at_expr="at={(edgeworth_ax.east)}, anchor=west, xshift=1.9cm,",
            width="8.0cm",
            height="6.8cm",
        ),
        "\\end{tikzpicture}",
    ]
    return _append_derivatives_block("\n".join(lines), info, bool(params.get("include_derivatives", False)))


_EDGEWORTH_FPP_IDS = frozenset({
    "edgeworth_produccion_2d",
    "fpp_2d",
    "edgeworth_fpp_2d",
})

_EDGEWORTH_COMMON_PARAMS: tuple[MacroParam, ...] = (
    MacroParam("K_bar", "Dotación {vx}̄", 10.0, "float", 1.0, 1000.0),
    MacroParam("L_bar", "Dotación {vy}̄", 10.0, "float", 1.0, 1000.0),
    MacroParam("A_x", "Escala sector X", 1.0, "float", 0.05, 100.0),
    MacroParam("alpha_x", "Exponente α_X", 0.6, "float", 0.05, 5.0),
    MacroParam("beta_x", "Exponente β_X", 0.4, "float", 0.05, 5.0),
    MacroParam("A_y", "Escala sector Y", 1.0, "float", 0.05, 100.0),
    MacroParam("alpha_y", "Exponente α_Y", 0.3, "float", 0.05, 5.0),
    MacroParam("beta_y", "Exponente β_Y", 0.7, "float", 0.05, 5.0),
    MacroParam("K_x", "Asignación {vx}_X", 3.2, "float", 0.05, 999.0),
    MacroParam("L_x", "Asignación {vy}_X", 6.8, "float", 0.05, 999.0),
    MacroParam("theme", "Tema ArfeX (claro/sepia/noche)", "claro", "str"),
    MacroParam("samples", "Muestras curva", 48, "int", 12, 140),
)

# BEGIN_NEW_ECON_MACROS_B
_NEW_ECON_MACRO_IDS = frozenset({
    "cournot_stackelberg_2d",
    "phillips_2d",
    "slutsky_hicks_2d",
})


def _resolve_new_econ_palette(params: dict[str, Any]) -> tuple[str, dict[str, str]]:
    raw_theme = str(params.get("theme", "claro") or "claro").strip().lower()
    theme = raw_theme if raw_theme in ARFEX_THEMES else "claro"
    raw_overrides = params.get("arfex_colors")
    overrides = raw_overrides if isinstance(raw_overrides, dict) else None
    return theme, get_arfex_palette(theme, overrides)


def _new_econ_tikz_color_defs(pal: dict[str, str]) -> list[str]:
    mapping = (
        ("arfexSx", "sector_x", "#6E1423"),
        ("arfexSy", "sector_y", "#1F4E79"),
        ("arfexCt", "contract", "#7A4B10"),
        ("arfexLn", "lens", "#B8860B"),
        ("arfexAc", "accent", "#8B2635"),
        ("arfexEf", "efficient", "#1B6E4C"),
        ("arfexBg", "bg", "#FFFFFF"),
        ("arfexSf", "surface", "#F6F3EC"),
        ("arfexBd", "border", "#C9C0B1"),
        ("arfexTx", "text", "#1E1C1A"),
    )
    lines: list[str] = []
    for name, key, fallback in mapping:
        hex_code = str(pal.get(key, fallback)).strip().lstrip("#").upper()
        if len(hex_code) != 6:
            hex_code = fallback.lstrip("#").upper()
        lines.append(f"  \\definecolor{{{name}}}{{HTML}}{{{hex_code}}}")
    return lines


def _clip_line_to_rect(
    fn_y: Callable[[float], float],
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    samples: int = 80,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    xs = _linspace(xmin, xmax, samples)
    prev_x: float | None = None
    prev_y: float | None = None

    def _inside(yv: float) -> bool:
        return ymin - 1e-12 <= yv <= ymax + 1e-12

    for xv in xs:
        yv = fn_y(xv)
        if not math.isfinite(yv):
            prev_x, prev_y = None, None
            continue
        cur_in = _inside(yv)
        if prev_x is not None and prev_y is not None:
            prev_in = _inside(prev_y)
            if cur_in != prev_in and abs(yv - prev_y) > 1e-12:
                for bound in (ymin, ymax):
                    if (prev_y - bound) * (yv - bound) <= 0.0:
                        t = (bound - prev_y) / (yv - prev_y)
                        if 0.0 <= t <= 1.0:
                            xc = prev_x + t * (xv - prev_x)
                            pts.append((xc, bound))
        if cur_in:
            pts.append((xv, min(max(yv, ymin), ymax)))
        prev_x, prev_y = xv, yv
    return pts


def _normalize_slutsky_method(raw: Any) -> str:
    s = str(raw or "both").strip().lower()
    if s in ("hicks", "h", "hicksiana", "hicksian"):
        return "hicks"
    if s in ("slutsky", "s", "slutskyiana", "slutskian"):
        return "slutsky"
    return "both"


def _compute_cournot_stackelberg_data(params: dict[str, Any]) -> dict[str, Any]:
    a = _safe_float(params, "a", 100.0)
    b = _safe_float(params, "b", 1.0)
    c1 = _safe_float(params, "c1", 20.0)
    c2 = _safe_float(params, "c2", 20.0)
    if a <= 0.0 or b <= 0.0:
        raise ValueError("En Cournot/Stackelberg, a y b deben ser > 0.")
    if c1 < 0.0 or c2 < 0.0:
        raise ValueError("En Cournot/Stackelberg, c1 y c2 deben ser >= 0.")
    if c1 >= a or c2 >= a:
        raise ValueError("En Cournot/Stackelberg, los costos marginales deben ser < a.")

    def r1(q2: float) -> float:
        return max(0.0, (a - c1 - b * q2) / (2.0 * b))

    def r2(q1: float) -> float:
        return max(0.0, (a - c2 - b * q1) / (2.0 * b))

    def pi1(q1: float, q2: float) -> float:
        return (a - b * (q1 + q2) - c1) * q1

    def pi2(q1: float, q2: float) -> float:
        return (a - b * (q1 + q2) - c2) * q2

    # Equilibrio de Cournot-Nash (interior o de esquina)
    q1_int = (a - 2.0 * c1 + c2) / (3.0 * b)
    q2_int = (a - 2.0 * c2 + c1) / (3.0 * b)
    nash_regime = "interior"
    if q1_int >= 0.0 and q2_int >= 0.0:
        q1_n, q2_n = q1_int, q2_int
    elif q1_int < 0.0:
        q1_n, q2_n = 0.0, (a - c2) / (2.0 * b)
        nash_regime = "monopolio_firma2"
    else:
        q1_n, q2_n = (a - c1) / (2.0 * b), 0.0
        nash_regime = "monopolio_firma1"

    Q_n = q1_n + q2_n
    P_n = a - b * Q_n
    pi1_n, pi2_n = pi1(q1_n, q2_n), pi2(q1_n, q2_n)

    # Equilibrio de Stackelberg (firma 1 líder, firma 2 seguidora)
    q1_det = (a - c2) / b
    q1_mon = (a - c1) / (2.0 * b)
    q1_s_int = (a + c2 - 2.0 * c1) / (2.0 * b)
    candidates: list[tuple[float, float, str]] = []
    if 0.0 <= q1_s_int <= q1_det:
        candidates.append((q1_s_int, r2(q1_s_int), "interior"))
    if q1_det >= 0.0:
        candidates.append((q1_det, 0.0, "disuasion"))
    if q1_mon >= q1_det:
        candidates.append((q1_mon, 0.0, "monopolio_firma1"))
    candidates.append((0.0, r2(0.0), "cierre_firma1"))

    best_q1, best_q2, stack_regime = max(
        candidates,
        key=lambda item: (pi1(item[0], item[1]), 1 if item[2] == "interior" else 0),
    )
    q1_s, q2_s = best_q1, best_q2
    Q_s = q1_s + q2_s
    P_s = a - b * Q_s
    pi1_s, pi2_s = pi1(q1_s, q2_s), pi2(q1_s, q2_s)

    # Cártel / colusión (punto simétrico si c1 == c2)
    sym_costs = abs(c1 - c2) <= 1e-6 * max(1.0, a)
    cartel: dict[str, float] | None = None
    if sym_costs:
        q_c = (a - c1) / (4.0 * b)
        p_c = a - 2.0 * b * q_c
        cartel = {
            "q1": q_c,
            "q2": q_c,
            "Q": 2.0 * q_c,
            "P": p_c,
            "pi1": pi1(q_c, q_c),
            "pi2": pi2(q_c, q_c),
        }

    # Competencia perfecta de referencia (P = min(c1, c2))
    q_comp = (a - min(c1, c2)) / b
    q_max = max(q_comp, q1_n, q2_n, q1_s, q2_s, 1.0) * 1.08

    # Interceptos de las curvas de reacción
    r1_q2_int = (a - c1) / b  # q1=0
    r1_q1_int = (a - c1) / (2.0 * b)  # q2=0
    r2_q1_int = (a - c2) / b  # q2=0
    r2_q2_int = (a - c2) / (2.0 * b)  # q1=0

    def isoprofit_curve(level: float, samples: int = 90) -> list[tuple[float, float]]:
        if level <= 1e-9:
            return []
        disc = (a - c1) ** 2 - 4.0 * b * level
        if disc < 0.0:
            return []
        root_s = math.sqrt(max(0.0, disc))
        q_lo = max(1e-4, ((a - c1) - root_s) / (2.0 * b))
        q_hi = min(q_max, ((a - c1) + root_s) / (2.0 * b))
        if q_hi <= q_lo:
            return []
        pts: list[tuple[float, float]] = []
        for qv in _linspace(q_lo, q_hi, samples):
            q2v = (a - c1 - b * qv) / b - level / (b * qv)
            if 0.0 <= q2v <= q_max:
                pts.append((qv, q2v))
        return pts

    theme, palette = _resolve_new_econ_palette(params)
    return {
        "a": a, "b": b, "c1": c1, "c2": c2,
        "q1_n": q1_n, "q2_n": q2_n, "Q_n": Q_n, "P_n": P_n,
        "pi1_n": pi1_n, "pi2_n": pi2_n, "nash_regime": nash_regime,
        "q1_s": q1_s, "q2_s": q2_s, "Q_s": Q_s, "P_s": P_s,
        "pi1_s": pi1_s, "pi2_s": pi2_s, "stack_regime": stack_regime,
        "cartel": cartel,
        "q_comp": q_comp,
        "q_max": q_max,
        "r1_line": [(r1_q1_int, 0.0), (0.0, r1_q2_int)],
        "r2_line": [(0.0, r2_q2_int), (r2_q1_int, 0.0)],
        "iso_nash": isoprofit_curve(pi1_n),
        "iso_stack": isoprofit_curve(pi1_s),
        "show_stackelberg": bool(params.get("show_stackelberg", True)),
        "show_isoprofit": bool(params.get("show_isoprofit", True)),
        "show_cartel": bool(params.get("show_cartel", True)),
        "theme": theme,
        "palette": palette,
    }


def _compute_phillips_data(params: dict[str, Any]) -> dict[str, Any]:
    pi_e = _safe_float(params, "pi_e", 3.0)
    u_n = _safe_float(params, "u_n", 5.0)
    alpha = _safe_float(params, "alpha", 0.8)
    shock = _safe_float(params, "shock", 0.0)
    delta_pi_e = _safe_float(params, "delta_pi_e", 2.0)
    u_target = _safe_float(params, "u_target", 3.5)
    if u_n <= 0.0 or u_target <= 0.0:
        raise ValueError("En la curva de Phillips, u_n y u_target deben ser > 0.")
    if alpha <= 0.0:
        raise ValueError("En la curva de Phillips, la pendiente alpha debe ser > 0.")

    def srpc0(u: float) -> float:
        return pi_e - alpha * (u - u_n) + shock

    def srpc1(u: float) -> float:
        return (pi_e + delta_pi_e) - alpha * (u - u_n) + shock

    pt_a = (u_n, pi_e + shock)
    pt_b = (u_target, srpc0(u_target))
    pt_c = (u_n, pi_e + delta_pi_e + shock)
    sacrifice_ratio = 1.0 / alpha

    u_min = max(0.0, min(u_n, u_target) - 3.5)
    u_max = max(u_n, u_target) + 3.5

    ref_pis = [pt_a[1], pt_b[1]]
    show_shift = bool(params.get("show_shift", True)) and abs(delta_pi_e) > 1e-6
    if show_shift:
        ref_pis.append(pt_c[1])
    pi_span = max(max(ref_pis) - min(ref_pis), 4.0)
    pad = max(2.2, 0.55 * pi_span)
    pi_min = min(ref_pis) - pad
    pi_max = max(ref_pis) + pad

    srpc0_pts = _clip_line_to_rect(srpc0, u_min, u_max, pi_min, pi_max)
    srpc1_pts = _clip_line_to_rect(srpc1, u_min, u_max, pi_min, pi_max) if show_shift else []

    theme, palette = _resolve_new_econ_palette(params)
    return {
        "pi_e": pi_e, "u_n": u_n, "alpha": alpha, "shock": shock,
        "delta_pi_e": delta_pi_e, "u_target": u_target,
        "pt_a": pt_a, "pt_b": pt_b, "pt_c": pt_c,
        "sacrifice_ratio": sacrifice_ratio,
        "u_min": u_min, "u_max": u_max,
        "pi_min": pi_min, "pi_max": pi_max,
        "srpc0_pts": srpc0_pts,
        "srpc1_pts": srpc1_pts,
        "show_lrpc": bool(params.get("show_lrpc", True)),
        "show_shift": show_shift,
        "theme": theme,
        "palette": palette,
    }


def _compute_slutsky_hicks_data(params: dict[str, Any]) -> dict[str, Any]:
    alpha = _safe_float(params, "alpha", 0.4)
    px0 = _safe_float(params, "px0", 4.0)
    px1 = _safe_float(params, "px1", 1.5)
    py = _safe_float(params, "py", 2.0)
    income = _safe_float(params, "income", 24.0)
    method = _normalize_slutsky_method(params.get("method", "both"))
    if not (0.05 <= alpha <= 0.95):
        raise ValueError("En Slutsky/Hicks, alpha debe estar en [0.05, 0.95].")
    if px0 <= 0.0 or px1 <= 0.0 or py <= 0.0 or income <= 0.0:
        raise ValueError("En Slutsky/Hicks, precios e ingreso deben ser > 0.")

    beta = 1.0 - alpha

    def util(x: float, y: float) -> float:
        return (x ** alpha) * (y ** beta)

    # Cesta inicial A y final C
    xa, ya = alpha * income / px0, beta * income / py
    ua = util(xa, ya)
    xc, yc = alpha * income / px1, beta * income / py
    uc = util(xc, yc)

    # Hicks: compensación para mantener U_A a nuevos precios (px1, py)
    m_h = income * ((px1 / px0) ** alpha)
    xbh, ybh = alpha * m_h / px1, beta * m_h / py
    ubh = util(xbh, ybh)

    # Slutsky: compensación para poder adquirir la cesta A a nuevos precios
    m_s = px1 * xa + py * ya
    xbs, ybs = alpha * m_s / px1, beta * m_s / py
    ubs = util(xbs, ybs)

    et_x = xc - xa
    es_h, er_h = xbh - xa, xc - xbh
    es_s, er_s = xbs - xa, xc - xbs

    xmax = max(income / px0, income / px1, m_h / px1, m_s / px1) * 1.06
    ymax = max(income / py, m_h / py, m_s / py, ya, yc, ybh, ybs) * 1.12

    def ic_curve(u_level: float, samples: int = 80) -> list[tuple[float, float]]:
        x_lo = max(1e-4, (u_level / (ymax ** beta)) ** (1.0 / alpha))
        if x_lo >= xmax:
            return []
        pts: list[tuple[float, float]] = []
        for idx in range(samples):
            t = idx / (samples - 1)
            xv = x_lo + (xmax - x_lo) * (t ** 1.6)
            yv = (u_level / (xv ** alpha)) ** (1.0 / beta)
            if 0.0 <= yv <= ymax:
                pts.append((xv, yv))
        return pts

    theme, palette = _resolve_new_econ_palette(params)
    return {
        "alpha": alpha, "beta": beta,
        "px0": px0, "px1": px1, "py": py, "income": income,
        "m_h": m_h, "m_s": m_s,
        "A": (xa, ya), "C": (xc, yc),
        "B_H": (xbh, ybh), "B_S": (xbs, ybs),
        "u_a": ua, "u_c": uc, "u_bh": ubh, "u_bs": ubs,
        "et_x": et_x, "es_h": es_h, "er_h": er_h,
        "es_s": es_s, "er_s": er_s,
        "xmax": xmax, "ymax": ymax,
        "ic_a": ic_curve(ua),
        "ic_c": ic_curve(uc),
        "ic_bs": ic_curve(ubs),
        "method": method,
        "show_indifference": bool(params.get("show_indifference", True)),
        "theme": theme,
        "palette": palette,
    }


def _describe_new_econ_macro(macro_id: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    macro = MACROS_BY_ID[macro_id]
    p: dict[str, Any] = {pr.key: pr.default for pr in macro.params}
    if params:
        p.update(params)
    n = _get_notation(p)

    if macro_id == "cournot_stackelberg_2d":
        d = _compute_cournot_stackelberg_data(p)
        lhs_l, lhs_h = "P(Q)", "P(Q)"
        f_sym = "a - b(q_1 + q_2)"
        f_num = f"{_fmt(d['a'], 2)} - {_fmt(d['b'], 2)}(q_1 + q_2)"
        dx_l, dx_n = "R_1(q_2)", f"\\frac{{{_fmt(d['a'] - d['c1'], 2)} - {_fmt(d['b'], 2)} q_2}}{{{_fmt(2 * d['b'], 2)}}}"
        dy_l, dy_n = "R_2(q_1)", f"\\frac{{{_fmt(d['a'] - d['c2'], 2)} - {_fmt(d['b'], 2)} q_1}}{{{_fmt(2 * d['b'], 2)}}}"
        dx_h = f"({_fmt(d['a'] - d['c1'], 2)} - {_fmt(d['b'], 2)}·q₂) / {_fmt(2 * d['b'], 2)}"
        dy_h = f"({_fmt(d['a'] - d['c2'], 2)} - {_fmt(d['b'], 2)}·q₁) / {_fmt(2 * d['b'], 2)}"
        block = (
            "\\begin{align*}\n"
            f"  P(Q) &= {f_num} \\\\\n"
            f"  N &: (q_1^N, q_2^N) = ({_fmt(d['q1_n'], 2)},\\, {_fmt(d['q2_n'], 2)}),\\quad P^N = {_fmt(d['P_n'], 2)},\\quad \\pi_1^N = {_fmt(d['pi1_n'], 2)},\\; \\pi_2^N = {_fmt(d['pi2_n'], 2)} \\\\\n"
            f"  S &: (q_1^S, q_2^S) = ({_fmt(d['q1_s'], 2)},\\, {_fmt(d['q2_s'], 2)}),\\quad P^S = {_fmt(d['P_s'], 2)},\\quad \\pi_1^S = {_fmt(d['pi1_s'], 2)},\\; \\pi_2^S = {_fmt(d['pi2_s'], 2)}\n"
            "\\end{align*}"
        )
        label = f"Duopolio lineal (Nash: {d['nash_regime']} · Stackelberg: {d['stack_regime']})"
        extra_key, extra_data = "cournot", d

    elif macro_id == "phillips_2d":
        d = _compute_phillips_data(p)
        lhs_l, lhs_h = "\\pi_t", "πₜ"
        f_sym = "\\pi^e - \\alpha (u_t - u_n) + \\varepsilon_t"
        f_num = f"{_fmt(d['pi_e'], 2)} - {_fmt(d['alpha'], 2)}(u_t - {_fmt(d['u_n'], 2)}) + {_fmt(d['shock'], 2)}"
        dx_l, dx_n = "\\frac{\\partial \\pi_t}{\\partial u_t}", f"-{_fmt(d['alpha'], 2)}"
        dy_l, dy_n = "\\text{Razón de sacrificio}", f"1/\\alpha = {_fmt(d['sacrifice_ratio'], 2)}"
        dx_h = f"-{_fmt(d['alpha'], 2)}"
        dy_h = f"1/α = {_fmt(d['sacrifice_ratio'], 2)}"
        block = (
            "\\begin{align*}\n"
            f"  \\text{{CP}}_0 &: \\pi_t = {f_num} \\\\\n"
            f"  A &= ({_fmt(d['pt_a'][0], 2)},\\, {_fmt(d['pt_a'][1], 2)}),\\quad B = ({_fmt(d['pt_b'][0], 2)},\\, {_fmt(d['pt_b'][1], 2)}),\\quad C = ({_fmt(d['pt_c'][0], 2)},\\, {_fmt(d['pt_c'][1], 2)}) \\\\\n"
            f"  \\text{{LP}} &: u = u_n = {_fmt(d['u_n'], 2)}\\%,\\quad \\text{{razón de sacrificio}} = {_fmt(d['sacrifice_ratio'], 2)}\n"
            "\\end{align*}"
        )
        label = f"Curva de Phillips ampliada (sacrificio ≈ {_fmt(d['sacrifice_ratio'], 2)})"
        extra_key, extra_data = "phillips", d

    else:
        d = _compute_slutsky_hicks_data(p)
        lhs_l, lhs_h = "U(x, y)", "U(x, y)"
        f_sym = "x^{\\alpha} y^{1-\\alpha}"
        f_num = f"x^{{{_fmt(d['alpha'], 2)}}} y^{{{_fmt(d['beta'], 2)}}}"
        dx_l, dx_n = "ET_x", f"{_fmt(d['et_x'], 3)}"
        dy_l, dy_n = "ES_H / ER_H", f"{_fmt(d['es_h'], 3)} / {_fmt(d['er_h'], 3)}"
        dx_h = f"ET = {_fmt(d['et_x'], 3)}"
        dy_h = f"Hicks: ES={_fmt(d['es_h'], 3)}, ER={_fmt(d['er_h'], 3)} · Slutsky: ES={_fmt(d['es_s'], 3)}, ER={_fmt(d['er_s'], 3)}"
        block = (
            "\\begin{align*}\n"
            f"  U(x,y) &= {f_num},\\quad A = ({_fmt(d['A'][0], 2)}, {_fmt(d['A'][1], 2)}),\\quad C = ({_fmt(d['C'][0], 2)}, {_fmt(d['C'][1], 2)}) \\\\\n"
            f"  \\text{{Hicks}} &: M_H = {_fmt(d['m_h'], 2)},\\; B_H = ({_fmt(d['B_H'][0], 2)}, {_fmt(d['B_H'][1], 2)}),\\; ES_H = {_fmt(d['es_h'], 3)},\\; ER_H = {_fmt(d['er_h'], 3)} \\\\\n"
            f"  \\text{{Slutsky}} &: M_S = {_fmt(d['m_s'], 2)},\\; B_S = ({_fmt(d['B_S'][0], 2)}, {_fmt(d['B_S'][1], 2)}),\\; ES_S = {_fmt(d['es_s'], 3)},\\; ER_S = {_fmt(d['er_s'], 3)}\n"
            "\\end{align*}"
        )
        label = f"Homogénea grado 1 · ET = {_fmt(d['et_x'], 3)} ({d['method']})"
        extra_key, extra_data = "slutsky", d

    return {
        "lhs_latex": lhs_l,
        "lhs_html": lhs_h,
        "formula_latex": f"{lhs_l} = {f_sym}",
        "formula_num_latex": f"{lhs_l} = {f_num}",
        "formula_html": f"{lhs_h} = {f_sym}",
        "formula_num_html": f"{lhs_h} = {f_num}",
        "dx_lhs_latex": dx_l,
        "dy_lhs_latex": dy_l,
        "dx_latex": f"{dx_l} = {dx_n}",
        "dy_latex": f"{dy_l} = {dy_n}",
        "dx_num_latex": f"{dx_l} = {dx_n}",
        "dy_num_latex": f"{dy_l} = {dy_n}",
        "dx_html": dx_h,
        "dy_html": dy_h,
        "deriv_block_latex": block,
        "is_homogeneous": (macro_id == "slutsky_hicks_2d"),
        "homogeneity_degree": (1.0 if macro_id == "slutsky_hicks_2d" else None),
        "homogeneity_label": label,
        "notation": n,
        "extra_vars": {},
        extra_key: extra_data,
    }


def generate_cournot_stackelberg_2d(params: dict[str, Any]) -> str:
    d = _compute_cournot_stackelberg_data(params)
    info = _describe_new_econ_macro("cournot_stackelberg_2d", params)
    qmax = d["q_max"]
    lines = [
        "% Oligopolio: Cournot-Nash vs. Stackelberg (ArfeX)",
        "\\begin{tikzpicture}",
    ]
    lines.extend(_new_econ_tikz_color_defs(d["palette"]))
    lines.extend([
        "  \\begin{axis}[",
        "    width=10.5cm, height=8.2cm,",
        "    axis lines=left,",
        f"    xmin=0, xmax={_fmt(qmax, 3)}, ymin=0, ymax={_fmt(qmax, 3)},",
        "    xlabel={$q_1$ (Firma 1 / Líder)}, ylabel={$q_2$ (Firma 2 / Seguidora)},",
        "    grid=major, grid style={arfexBd!45, dashed},",
        "    axis background/.style={fill=arfexBg},",
        "    tick label style={font=\\footnotesize, color=arfexTx},",
        "    label style={font=\\small, color=arfexTx},",
        "    legend style={at={(0.98,0.98)}, anchor=north east, font=\\scriptsize, fill=arfexBg, draw=arfexBd, fill opacity=0.92, text opacity=1},",
        "    title={Cournot-Nash vs. Stackelberg},",
        "  ]",
        f"    \\addplot[arfexSx, very thick] coordinates {{{_coords_str(d['r1_line'])}}};",
        "    \\addlegendentry{$R_1(q_2)$}",
        f"    \\addplot[arfexSy, very thick] coordinates {{{_coords_str(d['r2_line'])}}};",
        "    \\addlegendentry{$R_2(q_1)$}",
    ])
    if d["show_isoprofit"] and d["iso_nash"]:
        lines.append(f"    \\addplot[arfexCt, dashed, thick] coordinates {{{_coords_str(d['iso_nash'])}}};")
        lines.append("    \\addlegendentry{$\\bar{\\pi}_1^N$}")
    if d["show_isoprofit"] and d["show_stackelberg"] and d["iso_stack"]:
        lines.append(f"    \\addplot[arfexEf, thick] coordinates {{{_coords_str(d['iso_stack'])}}};")
        lines.append("    \\addlegendentry{$\\bar{\\pi}_1^S$}")
    lines.append(
        f"    \\addplot[only marks, mark=*, mark size=2.8pt, arfexAc] coordinates {{({_fmt(d['q1_n'], 4)}, {_fmt(d['q2_n'], 4)})}};"
    )
    lines.append(f"    \\addlegendentry{{Nash $N$ ({_fmt(d['q1_n'], 1)}, {_fmt(d['q2_n'], 1)})}}")
    lines.append(
        f"    \\node[above right, font=\\scriptsize, color=arfexAc] at (axis cs:{_fmt(d['q1_n'], 4)},{_fmt(d['q2_n'], 4)}) {{$N$}};"
    )
    if d["show_stackelberg"]:
        lines.append(
            f"    \\addplot[only marks, mark=square*, mark size=2.7pt, arfexEf] coordinates {{({_fmt(d['q1_s'], 4)}, {_fmt(d['q2_s'], 4)})}};"
        )
        lines.append(f"    \\addlegendentry{{Stackelberg $S$ ({_fmt(d['q1_s'], 1)}, {_fmt(d['q2_s'], 1)})}}")
        lines.append(
            f"    \\node[below left, font=\\scriptsize, color=arfexEf] at (axis cs:{_fmt(d['q1_s'], 4)},{_fmt(d['q2_s'], 4)}) {{$S$}};"
        )
    if d["show_cartel"] and d["cartel"] is not None:
        c = d["cartel"]
        lines.append(
            f"    \\addplot[only marks, mark=diamond*, mark size=3pt, arfexLn] coordinates {{({_fmt(c['q1'], 4)}, {_fmt(c['q2'], 4)})}};"
        )
        lines.append(f"    \\addlegendentry{{Cártel $M$ ({_fmt(c['q1'], 1)}, {_fmt(c['q2'], 1)})}}")
        lines.append(
            f"    \\node[below left, font=\\scriptsize, color=arfexLn] at (axis cs:{_fmt(c['q1'], 4)},{_fmt(c['q2'], 4)}) {{$M$}};"
        )
    lines.extend(["  \\end{axis}", "\\end{tikzpicture}"])
    return _append_derivatives_block("\n".join(lines), info, bool(params.get("include_derivatives", False)))


def generate_phillips_2d(params: dict[str, Any]) -> str:
    d = _compute_phillips_data(params)
    info = _describe_new_econ_macro("phillips_2d", params)
    lines = [
        "% Curva de Phillips ampliada por expectativas (ArfeX)",
        "\\begin{tikzpicture}",
    ]
    lines.extend(_new_econ_tikz_color_defs(d["palette"]))
    lines.extend([
        "  \\begin{axis}[",
        "    width=10.5cm, height=7.8cm,",
        "    axis lines=left,",
        f"    xmin={_fmt(d['u_min'], 3)}, xmax={_fmt(d['u_max'], 3)}, ymin={_fmt(d['pi_min'], 3)}, ymax={_fmt(d['pi_max'], 3)},",
        "    xlabel={Tasa de desempleo $u$ (\\%)}, ylabel={Inflación $\\pi$ (\\%)},",
        "    grid=major, grid style={arfexBd!45, dashed},",
        "    axis background/.style={fill=arfexBg},",
        "    tick label style={font=\\footnotesize, color=arfexTx},",
        "    label style={font=\\small, color=arfexTx},",
        "    legend style={at={(0.98,0.98)}, anchor=north east, font=\\scriptsize, fill=arfexBg, draw=arfexBd, fill opacity=0.92, text opacity=1},",
        "    title={Curva de Phillips (Corto y Largo Plazo)},",
        "  ]",
    ])
    if d["show_lrpc"]:
        lines.append(
            f"    \\addplot[arfexTx, very thick, densely dashed] coordinates {{({_fmt(d['u_n'], 4)}, {_fmt(d['pi_min'], 4)}) ({_fmt(d['u_n'], 4)}, {_fmt(d['pi_max'], 4)})}};"
        )
        lines.append(f"    \\addlegendentry{{LP ($u_n = {_fmt(d['u_n'], 1)}\\%$)}}")
    if d["srpc0_pts"]:
        lines.append(f"    \\addplot[arfexSx, very thick] coordinates {{{_coords_str(d['srpc0_pts'])}}};")
        lines.append(f"    \\addlegendentry{{CP$_0$ ($\\pi^e = {_fmt(d['pi_e'], 1)}\\%$)}}")
    if d["show_shift"] and d["srpc1_pts"]:
        lines.append(f"    \\addplot[arfexSy, very thick, dashed] coordinates {{{_coords_str(d['srpc1_pts'])}}};")
        lines.append(f"    \\addlegendentry{{CP$_1$ ($\\pi^e = {_fmt(d['pi_e'] + d['delta_pi_e'], 1)}\\%$)}}")

    xa, ya = d["pt_a"]
    xb, yb = d["pt_b"]
    xc, yc = d["pt_c"]
    lines.append(
        f"    \\addplot[only marks, mark=*, mark size=2.8pt, arfexAc] coordinates {{({_fmt(xa, 4)}, {_fmt(ya, 4)})}};"
    )
    lines.append(f"    \\node[below right, font=\\scriptsize, color=arfexAc] at (axis cs:{_fmt(xa, 4)},{_fmt(ya, 4)}) {{$A$}};")
    if abs(xb - xa) > 1e-4:
        lines.append(
            f"    \\addplot[only marks, mark=square*, mark size=2.6pt, arfexEf] coordinates {{({_fmt(xb, 4)}, {_fmt(yb, 4)})}};"
        )
        lines.append(f"    \\node[above left, font=\\scriptsize, color=arfexEf] at (axis cs:{_fmt(xb, 4)},{_fmt(yb, 4)}) {{$B$}};")
        lines.append(
            f"    \\draw[->, thick, arfexEf] (axis cs:{_fmt(xa, 4)},{_fmt(ya, 4)}) -- (axis cs:{_fmt(xb, 4)},{_fmt(yb, 4)});"
        )
    if d["show_shift"]:
        lines.append(
            f"    \\addplot[only marks, mark=diamond*, mark size=3pt, arfexSy] coordinates {{({_fmt(xc, 4)}, {_fmt(yc, 4)})}};"
        )
        lines.append(f"    \\node[above right, font=\\scriptsize, color=arfexSy] at (axis cs:{_fmt(xc, 4)},{_fmt(yc, 4)}) {{$C$}};")
        lines.append(
            f"    \\draw[->, thick, densely dotted, arfexSy] (axis cs:{_fmt(xa, 4)},{_fmt(ya, 4)}) -- (axis cs:{_fmt(xc, 4)},{_fmt(yc, 4)});"
        )
    lines.extend(["  \\end{axis}", "\\end{tikzpicture}"])
    return _append_derivatives_block("\n".join(lines), info, bool(params.get("include_derivatives", False)))


def generate_slutsky_hicks_2d(params: dict[str, Any]) -> str:
    d = _compute_slutsky_hicks_data(params)
    info = _describe_new_econ_macro("slutsky_hicks_2d", params)
    method = d["method"]
    xmax, ymax = d["xmax"], d["ymax"]
    lines = [
        "% Descomposición de Slutsky y Hicks (ArfeX)",
        "\\begin{tikzpicture}",
    ]
    lines.extend(_new_econ_tikz_color_defs(d["palette"]))
    lines.extend([
        "  \\begin{axis}[",
        "    width=10.8cm, height=8.2cm,",
        "    axis lines=left,",
        f"    xmin=0, xmax={_fmt(xmax, 3)}, ymin=0, ymax={_fmt(ymax, 3)},",
        "    xlabel={Bien $x$}, ylabel={Bien $y$},",
        "    grid=major, grid style={arfexBd!45, dashed},",
        "    axis background/.style={fill=arfexBg},",
        "    tick label style={font=\\footnotesize, color=arfexTx},",
        "    label style={font=\\small, color=arfexTx},",
        "    legend style={at={(0.98,0.98)}, anchor=north east, font=\\scriptsize, fill=arfexBg, draw=arfexBd, fill opacity=0.92, text opacity=1},",
        "    title={Descomposición de Slutsky / Hicks},",
        "  ]",
        f"    \\addplot[arfexTx, thick] coordinates {{(0, {_fmt(d['income'] / d['py'], 4)}) ({_fmt(d['income'] / d['px0'], 4)}, 0)}};",
        "    \\addlegendentry{Restr. inicial}",
        f"    \\addplot[arfexSx, very thick] coordinates {{(0, {_fmt(d['income'] / d['py'], 4)}) ({_fmt(d['income'] / d['px1'], 4)}, 0)}};",
        "    \\addlegendentry{Restr. final}",
    ])
    if method in ("hicks", "both"):
        lines.append(
            f"    \\addplot[arfexEf, thick, dashed] coordinates {{(0, {_fmt(d['m_h'] / d['py'], 4)}) ({_fmt(d['m_h'] / d['px1'], 4)}, 0)}};"
        )
        lines.append("    \\addlegendentry{Comp. Hicks}")
    if method in ("slutsky", "both"):
        lines.append(
            f"    \\addplot[arfexSy, thick, densely dotted] coordinates {{(0, {_fmt(d['m_s'] / d['py'], 4)}) ({_fmt(d['m_s'] / d['px1'], 4)}, 0)}};"
        )
        lines.append("    \\addlegendentry{Comp. Slutsky}")
    if d["show_indifference"]:
        if d["ic_a"]:
            lines.append(f"    \\addplot[arfexCt, thick] coordinates {{{_coords_str(d['ic_a'])}}};")
            lines.append("    \\addlegendentry{$U_A$}")
        if d["ic_c"]:
            lines.append(f"    \\addplot[arfexLn, thick] coordinates {{{_coords_str(d['ic_c'])}}};")
            lines.append("    \\addlegendentry{$U_C$}")
        if method in ("slutsky", "both") and d["ic_bs"] and abs(d["px1"] - d["px0"]) > 1e-6:
            lines.append(f"    \\addplot[arfexSy!70, thin, dashed] coordinates {{{_coords_str(d['ic_bs'])}}};")

    # Puntos y guías verticales al eje x
    points = [("A", d["A"], "arfexTx", "*", "above left")]
    if method in ("hicks", "both"):
        points.append(("B_H", d["B_H"], "arfexEf", "square*", "below left"))
    if method in ("slutsky", "both"):
        points.append(("B_S", d["B_S"], "arfexSy", "triangle*", "above right"))
    points.append(("C", d["C"], "arfexSx", "diamond*", "above right"))

    for lbl, (pxv, pyv), col, mk, pos in points:
        lines.append(
            f"    \\draw[densely dotted, {col}!75] (axis cs:{_fmt(pxv, 4)},0) -- (axis cs:{_fmt(pxv, 4)},{_fmt(pyv, 4)});"
        )
        lines.append(
            f"    \\addplot[only marks, mark={mk}, mark size=2.8pt, {col}, forget plot] coordinates {{({_fmt(pxv, 4)}, {_fmt(pyv, 4)})}};"
        )
        lines.append(
            f"    \\node[{pos}, font=\\scriptsize, color={col}] at (axis cs:{_fmt(pxv, 4)},{_fmt(pyv, 4)}) {{${lbl}$}};"
        )

    lines.extend(["  \\end{axis}", "\\end{tikzpicture}"])
    return _append_derivatives_block("\n".join(lines), info, bool(params.get("include_derivatives", False)))


def _sample_new_econ_macro(
    macro_id: str,
    p: dict[str, Any],
    n: Notation,
    title: str,
    *,
    grid_n: int = 25,
    quiver_n: int = 9,
) -> dict[str, Any]:
    if macro_id == "cournot_stackelberg_2d":
        d = _compute_cournot_stackelberg_data(p)
        a, b, c1 = d["a"], d["b"], d["c1"]
        qmax = d["q_max"]
        xs = _linspace(0.02 * qmax, 0.98 * qmax, grid_n)
        ys = _linspace(0.02 * qmax, 0.98 * qmax, grid_n)
        Z = [[(a - b * (x + y) - c1) * x for x in xs] for y in ys]
        qxs = _linspace(0.08 * qmax, 0.92 * qmax, quiver_n)
        qys = _linspace(0.08 * qmax, 0.92 * qmax, quiver_n)
        U = [[a - c1 - 2.0 * b * x - b * y for x in qxs] for y in qys]
        V = [[-b * x for x in qxs] for _y in qys]
        return {
            "dimension": "2D",
            "title": title,
            "xlabel": _sym_to_plain(n.var_x),
            "ylabel": _sym_to_plain(n.var_y),
            "zlabel": _sym_to_plain(n.fn_name),
            "xs": xs, "ys": ys, "Z": Z,
            "qxs": qxs, "qys": qys, "U": U, "V": V,
            "x0": d["q1_n"], "y0": d["q2_n"],
            "cournot": d,
        }

    if macro_id == "phillips_2d":
        d = _compute_phillips_data(p)
        xs = _linspace(d["u_min"], d["u_max"], grid_n)
        ys = _linspace(d["pi_min"], d["pi_max"], grid_n)
        Z = [[y - (d["pi_e"] - d["alpha"] * (x - d["u_n"]) + d["shock"]) for x in xs] for y in ys]
        qxs = _linspace(d["u_min"], d["u_max"], quiver_n)
        qys = _linspace(d["pi_min"], d["pi_max"], quiver_n)
        U = [[d["alpha"] for _x in qxs] for _y in qys]
        V = [[1.0 for _x in qxs] for _y in qys]
        return {
            "dimension": "2D",
            "title": title,
            "xlabel": _sym_to_plain(n.var_x),
            "ylabel": _sym_to_plain(n.var_y),
            "zlabel": _sym_to_plain(n.fn_name),
            "xs": xs, "ys": ys, "Z": Z,
            "qxs": qxs, "qys": qys, "U": U, "V": V,
            "x0": d["pt_a"][0], "y0": d["pt_a"][1],
            "phillips": d,
        }

    d = _compute_slutsky_hicks_data(p)
    alpha, beta = d["alpha"], d["beta"]
    xs = _linspace(0.05 * d["xmax"], 0.98 * d["xmax"], grid_n)
    ys = _linspace(0.05 * d["ymax"], 0.98 * d["ymax"], grid_n)
    Z = [[_cobb_douglas_eval(x, y, 1.0, alpha, beta)[0] for x in xs] for y in ys]
    qxs = _linspace(0.1 * d["xmax"], 0.9 * d["xmax"], quiver_n)
    qys = _linspace(0.1 * d["ymax"], 0.9 * d["ymax"], quiver_n)
    U, V = [], []
    for y in qys:
        ru, rv = [], []
        for x in qxs:
            _, gx, gy = _cobb_douglas_eval(x, y, 1.0, alpha, beta)
            ru.append(gx)
            rv.append(gy)
        U.append(ru)
        V.append(rv)
    return {
        "dimension": "2D",
        "title": title,
        "xlabel": _sym_to_plain(n.var_x),
        "ylabel": _sym_to_plain(n.var_y),
        "zlabel": _sym_to_plain(n.fn_name),
        "xs": xs, "ys": ys, "Z": Z,
        "qxs": qxs, "qys": qys, "U": U, "V": V,
        "x0": d["A"][0], "y0": d["A"][1],
        "slutsky": d,
    }
# END_NEW_ECON_MACROS_B


MACROS: tuple[EconMacro, ...] = (
    EconMacro(
        macro_id="cobb_douglas_2d",
        title="Cobb-Douglas 2D + Gradiente",
        dimension="2D",
        description="Curvas de indiferencia/isocuantas, campo gradiente y óptimo con recta presupuestaria.",
        params=(
            MacroParam("A", "Escala {scale}", 1.0, "float", 0.05, 100.0),
            MacroParam("alpha", "{exp_x} (exponente {vx})", 0.4, "float", 0.05, 5.0),
            MacroParam("beta", "{exp_y} (exponente {vy})", 0.6, "float", 0.05, 5.0),
            MacroParam("px", "{px} (precio de {vx})", 2.0, "float", 0.05, 1000.0),
            MacroParam("py", "{py} (precio de {vy})", 1.5, "float", 0.05, 1000.0),
            MacroParam("income", "{budget} (presupuesto)", 18.0, "float", 0.5, 10000.0),
            MacroParam("show_budget", "Mostrar recta y óptimo", True, "bool"),
            MacroParam("normalize", "Normalizar flechas", True, "bool"),
            MacroParam("grid_n", "Malla del gradiente", 6, "int", 2, 12),
        ),
        generator=generate_cobb_douglas_2d,
    ),
    EconMacro(
        macro_id="ces_2d",
        title="CES 2D + Gradiente",
        dimension="2D",
        description="Utilidad/producción con elasticidad de sustitución constante (σ = 1/(1-ρ)).",
        params=(
            MacroParam("alpha", "Peso {exp_x}", 0.5, "float", 0.05, 0.95),
            MacroParam("rho", "Sustitución {rho}", -0.5, "float", -5.0, 1.0),
            MacroParam("px", "{px} (precio de {vx})", 2.0, "float", 0.05, 1000.0),
            MacroParam("py", "{py} (precio de {vy})", 1.5, "float", 0.05, 1000.0),
            MacroParam("income", "{budget} (presupuesto)", 18.0, "float", 0.5, 10000.0),
            MacroParam("show_budget", "Mostrar recta y óptimo", True, "bool"),
            MacroParam("normalize", "Normalizar flechas", True, "bool"),
        ),
        generator=generate_ces_2d,
    ),
    EconMacro(
        macro_id="quadratic_2d",
        title="Cuadrática / Beneficio 2D",
        dimension="2D",
        description="Curvas de nivel, gradiente y punto crítico estacionario.",
        params=(
            MacroParam("a", "Coef. a ({vx}²)", -1.0, "float", -50.0, 50.0),
            MacroParam("b", "Coef. b ({vy}²)", -1.0, "float", -50.0, 50.0),
            MacroParam("c", "Coef. c ({vx}·{vy})", 0.4, "float", -50.0, 50.0),
            MacroParam("d", "Coef. d ({vx})", 8.0, "float", -500.0, 500.0),
            MacroParam("e", "Coef. e ({vy})", 6.0, "float", -500.0, 500.0),
            MacroParam("normalize", "Normalizar flechas", False, "bool"),
        ),
        generator=generate_quadratic_2d,
    ),
    EconMacro(
        macro_id="custom_2d",
        title="Personalizada 2D + Gradiente",
        dimension="2D",
        description="Define cualquier función con tus variables (ej. A * K^alpha * L^beta + 0.3*K + g*Z).",
        params=(
            MacroParam("expr", "Expresión {fn}({vx}, {vy})", "A * x^alpha * y^beta", "str"),
            MacroParam("A", "Escala {scale}", 1.0, "float", -1000.0, 1000.0),
            MacroParam("alpha", "{exp_x}", 0.4, "float", -10.0, 10.0),
            MacroParam("beta", "{exp_y}", 0.6, "float", -10.0, 10.0),
            MacroParam("show_budget", "Mostrar recta y óptimo", False, "bool"),
            MacroParam("px", "{px} (precio de {vx})", 2.0, "float", 0.05, 1000.0),
            MacroParam("py", "{py} (precio de {vy})", 1.5, "float", 0.05, 1000.0),
            MacroParam("income", "{budget} (presupuesto)", 18.0, "float", 0.5, 10000.0),
            MacroParam("normalize", "Normalizar flechas", True, "bool"),
            MacroParam("grid_n", "Malla del gradiente", 6, "int", 2, 12),
        ),
        generator=generate_custom_2d,
    ),
    EconMacro(
        macro_id="cobb_douglas_3d",
        title="Cobb-Douglas 3D + Plano tangente",
        dimension="3D",
        description="Superficie de utilidad/producción 3D, plano tangente y vector gradiente.",
        params=(
            MacroParam("A", "Escala {scale}", 1.0, "float", 0.05, 100.0),
            MacroParam("alpha", "{exp_x} (exponente {vx})", 0.4, "float", 0.05, 5.0),
            MacroParam("beta", "{exp_y} (exponente {vy})", 0.6, "float", 0.05, 5.0),
            MacroParam("x0", "Punto {vx}₀", 2.5, "float", 0.2, 6.0),
            MacroParam("y0", "Punto {vy}₀", 2.5, "float", 0.2, 6.0),
            MacroParam("samples", "Resolución malla", 14, "int", 6, 28),
            MacroParam("show_tangent", "Plano tangente", True, "bool"),
        ),
        generator=generate_cobb_douglas_3d,
    ),
    EconMacro(
        macro_id="ces_3d",
        title="CES 3D + Plano tangente",
        dimension="3D",
        description="Superficie CES 3D con plano tangente y proyección del gradiente en la base.",
        params=(
            MacroParam("alpha", "Peso {exp_x}", 0.5, "float", 0.05, 0.95),
            MacroParam("rho", "Sustitución {rho}", -0.5, "float", -5.0, 1.0),
            MacroParam("x0", "Punto {vx}₀", 2.5, "float", 0.25, 6.0),
            MacroParam("y0", "Punto {vy}₀", 2.5, "float", 0.25, 6.0),
            MacroParam("samples", "Resolución malla", 14, "int", 6, 28),
            MacroParam("show_tangent", "Plano tangente", True, "bool"),
        ),
        generator=generate_ces_3d,
    ),
    EconMacro(
        macro_id="quadratic_3d",
        title="Cuadrática / Beneficio 3D",
        dimension="3D",
        description="Paraboloide o punto silla 3D con plano tangente y gradiente en (v₁₀, v₂₀).",
        params=(
            MacroParam("a", "Coef. a ({vx}²)", -1.0, "float", -50.0, 50.0),
            MacroParam("b", "Coef. b ({vy}²)", -1.0, "float", -50.0, 50.0),
            MacroParam("c", "Coef. c ({vx}·{vy})", 0.4, "float", -50.0, 50.0),
            MacroParam("d", "Coef. d ({vx})", 6.0, "float", -500.0, 500.0),
            MacroParam("e", "Coef. e ({vy})", 6.0, "float", -500.0, 500.0),
            MacroParam("x0", "Punto {vx}₀", 1.8, "float", 0.0, 6.0),
            MacroParam("y0", "Punto {vy}₀", 2.0, "float", 0.0, 6.0),
            MacroParam("samples", "Resolución malla", 14, "int", 6, 28),
            MacroParam("show_tangent", "Plano tangente", True, "bool"),
        ),
        generator=generate_quadratic_3d,
    ),
    EconMacro(
        macro_id="custom_3d",
        title="Personalizada 3D + Plano tangente",
        dimension="3D",
        description="Superficie libre con tus variables, términos extra y derivadas simbólicas.",
        params=(
            MacroParam("expr", "Expresión {fn}({vx}, {vy})", "A * x^alpha * y^beta", "str"),
            MacroParam("A", "Escala {scale}", 1.0, "float", -1000.0, 1000.0),
            MacroParam("alpha", "{exp_x}", 0.4, "float", -10.0, 10.0),
            MacroParam("beta", "{exp_y}", 0.6, "float", -10.0, 10.0),
            MacroParam("x0", "Punto {vx}₀", 2.5, "float", 0.25, 6.0),
            MacroParam("y0", "Punto {vy}₀", 2.5, "float", 0.25, 6.0),
            MacroParam("samples", "Resolución malla", 14, "int", 6, 28),
            MacroParam("show_tangent", "Plano tangente", True, "bool"),
        ),
        generator=generate_custom_3d,
    ),
    EconMacro(
        macro_id="edgeworth_produccion_2d",
        title="Caja de Edgeworth (Producción)",
        dimension="2D",
        description="Curva de contrato exacta, isocuantas, tangentes TMST y lente de mejora paretiana con paleta ArfeX.",
        params=(
            *_EDGEWORTH_COMMON_PARAMS,
            MacroParam("show_lens", "Mostrar lente paretiana", True, "bool"),
            MacroParam("show_tangents", "Mostrar tangentes TMST", True, "bool"),
        ),
        generator=generate_edgeworth_produccion_2d,
    ),
    EconMacro(
        macro_id="fpp_2d",
        title="FPP (Frontera de Posibilidades)",
        dimension="2D",
        description="FPP exacta derivada de la curva de contrato, proyección radial de eficiencia y TMT.",
        params=(
            *_EDGEWORTH_COMMON_PARAMS,
            MacroParam("show_radial", "Mostrar proyección radial", True, "bool"),
            MacroParam("show_tangents", "Mostrar pendiente TMT", True, "bool"),
            MacroParam("show_ref_fpp", "Mostrar FPP de referencia", False, "bool"),
        ),
        generator=generate_fpp_2d,
    ),
    EconMacro(
        macro_id="edgeworth_fpp_2d",
        title="Caja de Edgeworth + FPP (ArfeX)",
        dimension="2D",
        description="Vista acoplada sin groupplots: Caja de Edgeworth y FPP sincronizadas con colores ArfeX.",
        params=(
            *_EDGEWORTH_COMMON_PARAMS,
            MacroParam("show_lens", "Mostrar lente paretiana", True, "bool"),
            MacroParam("show_tangents", "Mostrar tangentes TMST/TMT", True, "bool"),
            MacroParam("show_radial", "Mostrar proyección radial", True, "bool"),
            MacroParam("show_ref_fpp", "Mostrar FPP de referencia", False, "bool"),
        ),
        generator=generate_edgeworth_fpp_2d,
    ),
    EconMacro(
        macro_id="leontief_2d",
        title="Leontief 2D (Proporciones fijas)",
        dimension="2D",
        description="Curvas en L exactas, senda de expansión y óptimo en el vértice.",
        params=(
            MacroParam("A", "Escala {scale}", 1.0, "float", 0.05, 100.0),
            MacroParam("a", "Coef. a (en {vx}/a)", 1.0, "float", 0.05, 100.0),
            MacroParam("b", "Coef. b (en {vy}/b)", 1.5, "float", 0.05, 100.0),
            MacroParam("px", "{px} (precio de {vx})", 2.0, "float", 0.05, 1000.0),
            MacroParam("py", "{py} (precio de {vy})", 1.5, "float", 0.05, 1000.0),
            MacroParam("income", "{budget} (presupuesto)", 18.0, "float", 0.5, 10000.0),
            MacroParam("show_budget", "Mostrar recta y óptimo", True, "bool"),
            MacroParam("show_ray", "Mostrar senda de expansión", True, "bool"),
            MacroParam("normalize", "Normalizar flechas", True, "bool"),
            MacroParam("grid_n", "Malla del gradiente", 6, "int", 2, 12),
        ),
        generator=generate_leontief_2d,
    ),
    EconMacro(
        macro_id="quasilineal_2d",
        title="Cuasilineal 2D + Esquinas",
        dimension="2D",
        description="Curvas exactas A·g(x) + b·y (ln/sqrt/pow) con detección de óptimo interior o de esquina.",
        params=(
            MacroParam("g_kind", "Forma g({vx}) (ln/sqrt/pow)", "ln", "str", help_text="Valores: ln, sqrt o pow"),
            MacroParam("A", "Peso {scale} de g({vx})", 4.0, "float", 0.05, 100.0),
            MacroParam("b", "Peso b de {vy}", 1.0, "float", 0.05, 100.0),
            MacroParam("alpha", "Exponente {exp_x} (solo pow)", 0.5, "float", 0.05, 0.95),
            MacroParam("px", "{px} (precio de {vx})", 2.0, "float", 0.05, 1000.0),
            MacroParam("py", "{py} (precio de {vy})", 1.5, "float", 0.05, 1000.0),
            MacroParam("income", "{budget} (presupuesto)", 18.0, "float", 0.5, 10000.0),
            MacroParam("show_budget", "Mostrar recta y óptimo", True, "bool"),
            MacroParam("show_income_path", "Mostrar senda x* constante", True, "bool"),
            MacroParam("normalize", "Normalizar flechas", True, "bool"),
            MacroParam("grid_n", "Malla del gradiente", 6, "int", 2, 12),
        ),
        generator=generate_quasilineal_2d,
    ),
    EconMacro(
        macro_id="cournot_stackelberg_2d",
        title="Oligopolio: Cournot vs. Stackelberg",
        dimension="2D",
        description="Funciones de reacción, isobeneficio líder, equilibrio de Nash, Stackelberg y cártel.",
        params=(
            MacroParam("a", "Intercepto demanda a", 100.0, "float", 5.0, 10000.0),
            MacroParam("b", "Pendiente demanda b", 1.0, "float", 0.05, 1000.0),
            MacroParam("c1", "Costo marginal firma 1 (c₁)", 20.0, "float", 0.0, 9999.0),
            MacroParam("c2", "Costo marginal firma 2 (c₂)", 20.0, "float", 0.0, 9999.0),
            MacroParam("show_stackelberg", "Mostrar equilibrio Stackelberg", True, "bool"),
            MacroParam("show_isoprofit", "Mostrar curvas isobeneficio", True, "bool"),
            MacroParam("show_cartel", "Mostrar cártel (si c₁=c₂)", True, "bool"),
            MacroParam("theme", "Tema ArfeX (claro/sepia/noche)", "claro", "str"),
        ),
        generator=generate_cournot_stackelberg_2d,
    ),
    EconMacro(
        macro_id="phillips_2d",
        title="Curva de Phillips (CP y LP)",
        dimension="2D",
        description="Curva ampliada por expectativas, NAIRU vertical, choque de oferta y desplazamiento.",
        params=(
            MacroParam("pi_e", "Inflación esperada πᵉ (%)", 3.0, "float", -10.0, 50.0),
            MacroParam("u_n", "Desempleo natural uₙ (%)", 5.0, "float", 0.5, 30.0),
            MacroParam("alpha", "Pendiente α", 0.8, "float", 0.05, 10.0),
            MacroParam("shock", "Choque de oferta ε", 0.0, "float", -20.0, 20.0),
            MacroParam("delta_pi_e", "Desplazamiento Δπᵉ", 2.0, "float", -20.0, 20.0),
            MacroParam("u_target", "Desempleo corto plazo uₜ (%)", 3.5, "float", 0.5, 30.0),
            MacroParam("show_lrpc", "Mostrar curva LP (uₙ)", True, "bool"),
            MacroParam("show_shift", "Mostrar desplazamiento CP₁", True, "bool"),
            MacroParam("theme", "Tema ArfeX (claro/sepia/noche)", "claro", "str"),
        ),
        generator=generate_phillips_2d,
    ),
    EconMacro(
        macro_id="slutsky_hicks_2d",
        title="Descomposición Slutsky / Hicks",
        dimension="2D",
        description="Efecto sustitución y renta exactos (Cobb-Douglas) con compensación de Hicks y Slutsky.",
        params=(
            MacroParam("alpha", "Peso α de x (β = 1−α)", 0.4, "float", 0.05, 0.95),
            MacroParam("px0", "Precio inicial pₓ₀", 4.0, "float", 0.05, 1000.0),
            MacroParam("px1", "Precio nuevo pₓ₁", 1.5, "float", 0.05, 1000.0),
            MacroParam("py", "Precio de y (pᵧ)", 2.0, "float", 0.05, 1000.0),
            MacroParam("income", "Ingreso M", 24.0, "float", 0.5, 10000.0),
            MacroParam("method", "Método (both/hicks/slutsky)", "both", "str", help_text="Valores: both, hicks o slutsky"),
            MacroParam("show_indifference", "Mostrar curvas de indiferencia", True, "bool"),
            MacroParam("theme", "Tema ArfeX (claro/sepia/noche)", "claro", "str"),
        ),
        generator=generate_slutsky_hicks_2d,
    ),
)

MACROS_BY_ID: dict[str, EconMacro] = {m.macro_id: m for m in MACROS}


def format_param_label(template: str, notation: Notation) -> str:
    return template.format(
        fn=_sym_to_plain(notation.fn_name),
        vx=_sym_to_plain(notation.var_x),
        vy=_sym_to_plain(notation.var_y),
        scale=_sym_to_plain(notation.scale_sym),
        exp_x=_sym_to_plain(notation.exp_x_sym),
        exp_y=_sym_to_plain(notation.exp_y_sym),
        rho=_sym_to_plain(notation.rho_sym),
        px=_sym_to_plain(notation.price_x_sym),
        py=_sym_to_plain(notation.price_y_sym),
        budget=_sym_to_plain(notation.budget_sym),
    )


def generate_macro(macro_id: str, params: dict[str, Any] | None = None) -> str:
    if macro_id not in MACROS_BY_ID:
        raise KeyError(f"Macro desconocida: {macro_id!r}")
    macro = MACROS_BY_ID[macro_id]
    merged: dict[str, Any] = {p.key: p.default for p in macro.params}
    if params:
        merged.update(params)
    return macro.generator(merged)


def sample_for_matplotlib(
    macro_id: str,
    params: dict[str, Any] | None = None,
    *,
    grid_n: int = 25,
    quiver_n: int = 9,
) -> dict[str, Any]:
    if macro_id not in MACROS_BY_ID:
        raise KeyError(f"Macro desconocida: {macro_id!r}")
    macro = MACROS_BY_ID[macro_id]
    p: dict[str, Any] = {pr.key: pr.default for pr in macro.params}
    if params:
        p.update(params)

    n = _get_notation(p)
    if macro_id in _NEW_ECON_MACRO_IDS:
        return _sample_new_econ_macro(macro_id, p, n, macro.title, grid_n=grid_n, quiver_n=quiver_n)
    if macro_id in _EDGEWORTH_FPP_IDS:
        d = _compute_edgeworth_fpp_data(p)
        xs = _linspace(0.02 * d["k_bar"], 0.98 * d["k_bar"], grid_n)
        ys = _linspace(0.02 * d["l_bar"], 0.98 * d["l_bar"], grid_n)
        Z = [
            [_cd_sector(x, y, d["a_x"], d["alpha_x"], d["beta_x"])[0] for x in xs]
            for y in ys
        ]
        qxs = _linspace(0.08 * d["k_bar"], 0.92 * d["k_bar"], quiver_n)
        qys = _linspace(0.08 * d["l_bar"], 0.92 * d["l_bar"], quiver_n)
        U, V = [], []
        for y in qys:
            ru, rv = [], []
            for x in qxs:
                _, gx, gy, _ = _cd_sector(x, y, d["a_x"], d["alpha_x"], d["beta_x"])
                ru.append(gx)
                rv.append(gy)
            U.append(ru)
            V.append(rv)
        return {
            "dimension": "2D",
            "title": "Caja de Edgeworth + FPP" if macro_id == "edgeworth_fpp_2d" else macro.title,
            "xlabel": _sym_to_plain(n.var_x),
            "ylabel": _sym_to_plain(n.var_y),
            "zlabel": _sym_to_plain(n.fn_name),
            "xs": xs,
            "ys": ys,
            "Z": Z,
            "qxs": qxs,
            "qys": qys,
            "U": U,
            "V": V,
            "x0": d["k0"],
            "y0": d["l0"],
            "edgeworth": d,
        }
    extra_ast, extra_vars, depends_xy = _compile_extra(p, n)

    if macro_id.startswith("cobb_douglas"):
        A, alpha, beta = _safe_float(p, "A", 1.0), _safe_float(p, "alpha", 0.4), _safe_float(p, "beta", 0.6)
        base_fn = lambda x, y: _cobb_douglas_eval(x, y, A, alpha, beta)
        xmin, xmax, ymin, ymax = 0.2, (6.0 if macro.dimension == "3D" else 10.0), 0.2, (6.0 if macro.dimension == "3D" else 10.0)
    elif macro_id.startswith("ces"):
        alpha, rho = _safe_float(p, "alpha", 0.5), _safe_float(p, "rho", -0.5)
        base_fn = lambda x, y: _ces_eval(x, y, alpha, rho)
        xmin, xmax, ymin, ymax = 0.25, (6.0 if macro.dimension == "3D" else 10.0), 0.25, (6.0 if macro.dimension == "3D" else 10.0)
    elif macro_id.startswith("quadratic"):
        a, b, c = _safe_float(p, "a", -1.0), _safe_float(p, "b", -1.0), _safe_float(p, "c", 0.4)
        d, e = _safe_float(p, "d", 6.0 if macro.dimension == "3D" else 8.0), _safe_float(p, "e", 6.0)
        base_fn = lambda x, y: _quad_eval(x, y, a, b, c, d, e)
        xmin, xmax, ymin, ymax = 0.0, (6.0 if macro.dimension == "3D" else 8.0), 0.0, (6.0 if macro.dimension == "3D" else 8.0)
    elif macro_id.startswith("leontief"):
        A, a, b = _safe_float(p, "A", 1.0), _safe_float(p, "a", 1.0), _safe_float(p, "b", 1.5)
        base_fn = lambda x, y: _leontief_eval(x, y, A, a, b)
        xmin, xmax, ymin, ymax = 0.0, (6.0 if macro.dimension == "3D" else 10.0), 0.0, (6.0 if macro.dimension == "3D" else 10.0)
    elif macro_id.startswith("quasilineal"):
        g_kind = _normalize_g_kind(p.get("g_kind", "ln"))
        A, b, alpha = _safe_float(p, "A", 4.0), _safe_float(p, "b", 1.0), _safe_float(p, "alpha", 0.5)
        base_fn = lambda x, y: _quasilineal_eval(x, y, A, b, g_kind, alpha)
        x_lo = 0.05 if g_kind == "ln" else 0.0
        xmin, xmax, ymin, ymax = x_lo, (6.0 if macro.dimension == "3D" else 10.0), 0.0, (6.0 if macro.dimension == "3D" else 10.0)
    else:
        expr_ast = _ast_simplify(_parse_expr_ast(str(p.get("expr", "A * x^alpha * y^beta")).strip()))
        vx_id, vy_id = _sym_to_ident(n.var_x, "x"), _sym_to_ident(n.var_y, "y")
        dx_ast = _ast_simplify(_ast_diff(expr_ast, {"x", vx_id}))
        dy_ast = _ast_simplify(_ast_diff(expr_ast, {"y", vy_id}))

        def base_fn(x: float, y: float) -> tuple[float, float, float]:
            env = _build_env(x, y, p, n, extra_vars)
            return (_eval_ast(expr_ast, env), _eval_ast(dx_ast, env), _eval_ast(dy_ast, env))

        xmin, xmax, ymin, ymax = 0.25, (6.0 if macro.dimension == "3D" else 8.0), 0.25, (6.0 if macro.dimension == "3D" else 8.0)

    fn = _make_full_eval(base_fn, extra_ast, p, n, extra_vars, depends_xy)
    xs, ys = _linspace(xmin, xmax, grid_n), _linspace(ymin, ymax, grid_n)
    Z = []
    for y in ys:
        row = []
        for x in xs:
            try:
                v = fn(x, y)[0]
                row.append(v if math.isfinite(v) else float("nan"))
            except (ValueError, ZeroDivisionError, OverflowError):
                row.append(float("nan"))
        Z.append(row)

    qxs = _linspace(xmin + 0.08 * (xmax - xmin), xmax - 0.08 * (xmax - xmin), quiver_n)
    qys = _linspace(ymin + 0.08 * (ymax - ymin), ymax - 0.08 * (ymax - ymin), quiver_n)
    U, V = [], []
    for y in qys:
        ru, rv = [], []
        for x in qxs:
            try:
                _, gx, gy = fn(x, y)
                ru.append(gx if math.isfinite(gx) else 0.0)
                rv.append(gy if math.isfinite(gy) else 0.0)
            except (ValueError, ZeroDivisionError, OverflowError):
                ru.append(0.0)
                rv.append(0.0)
        U.append(ru)
        V.append(rv)

    return {
        "dimension": macro.dimension,
        "title": f"{_sym_to_plain(n.fn_name)}({_sym_to_plain(n.var_x)}, {_sym_to_plain(n.var_y)})",
        "xlabel": _sym_to_plain(n.var_x),
        "ylabel": _sym_to_plain(n.var_y),
        "zlabel": _sym_to_plain(n.fn_name),
        "xs": xs, "ys": ys, "Z": Z,
        "qxs": qxs, "qys": qys, "U": U, "V": V,
        "x0": float(p.get("x0", 0.5 * (xmin + xmax))),
        "y0": float(p.get("y0", 0.5 * (ymin + ymax))),
    }
    
    if macro_id not in MACROS_BY_ID:
        raise KeyError(f"Macro desconocida: {macro_id!r}")
    macro = MACROS_BY_ID[macro_id]
    p: dict[str, Any] = {pr.key: pr.default for pr in macro.params}
    if params:
        p.update(params)

    n = _get_notation(p)
    if macro_id in _EDGEWORTH_FPP_IDS:
        d = _compute_edgeworth_fpp_data(p)
        xs = _linspace(0.02 * d["k_bar"], 0.98 * d["k_bar"], grid_n)
        ys = _linspace(0.02 * d["l_bar"], 0.98 * d["l_bar"], grid_n)
        Z = [
            [_cd_sector(x, y, d["a_x"], d["alpha_x"], d["beta_x"])[0] for x in xs]
            for y in ys
        ]
        qxs = _linspace(0.08 * d["k_bar"], 0.92 * d["k_bar"], quiver_n)
        qys = _linspace(0.08 * d["l_bar"], 0.92 * d["l_bar"], quiver_n)
        U, V = [], []
        for y in qys:
            ru, rv = [], []
            for x in qxs:
                _, gx, gy, _ = _cd_sector(x, y, d["a_x"], d["alpha_x"], d["beta_x"])
                ru.append(gx)
                rv.append(gy)
            U.append(ru)
            V.append(rv)
        return {
            "dimension": "2D",
            "title": "Caja de Edgeworth + FPP" if macro_id == "edgeworth_fpp_2d" else macro.title,
            "xlabel": _sym_to_plain(n.var_x),
            "ylabel": _sym_to_plain(n.var_y),
            "zlabel": _sym_to_plain(n.fn_name),
            "xs": xs,
            "ys": ys,
            "Z": Z,
            "qxs": qxs,
            "qys": qys,
            "U": U,
            "V": V,
            "x0": d["k0"],
            "y0": d["l0"],
            "edgeworth": d,
        }
    extra_ast, extra_vars, depends_xy = _compile_extra(p, n)

    if macro_id.startswith("cobb_douglas"):
        A, alpha, beta = _safe_float(p, "A", 1.0), _safe_float(p, "alpha", 0.4), _safe_float(p, "beta", 0.6)
        base_fn = lambda x, y: _cobb_douglas_eval(x, y, A, alpha, beta)
        xmin, xmax, ymin, ymax = 0.2, (6.0 if macro.dimension == "3D" else 10.0), 0.2, (6.0 if macro.dimension == "3D" else 10.0)
    elif macro_id.startswith("ces"):
        alpha, rho = _safe_float(p, "alpha", 0.5), _safe_float(p, "rho", -0.5)
        base_fn = lambda x, y: _ces_eval(x, y, alpha, rho)
        xmin, xmax, ymin, ymax = 0.25, (6.0 if macro.dimension == "3D" else 10.0), 0.25, (6.0 if macro.dimension == "3D" else 10.0)
    elif macro_id.startswith("quadratic"):
        a, b, c = _safe_float(p, "a", -1.0), _safe_float(p, "b", -1.0), _safe_float(p, "c", 0.4)
        d, e = _safe_float(p, "d", 6.0 if macro.dimension == "3D" else 8.0), _safe_float(p, "e", 6.0)
        base_fn = lambda x, y: _quad_eval(x, y, a, b, c, d, e)
        xmin, xmax, ymin, ymax = 0.0, (6.0 if macro.dimension == "3D" else 8.0), 0.0, (6.0 if macro.dimension == "3D" else 8.0)
    else:
        expr_ast = _ast_simplify(_parse_expr_ast(str(p.get("expr", "A * x^alpha * y^beta")).strip()))
        vx_id, vy_id = _sym_to_ident(n.var_x, "x"), _sym_to_ident(n.var_y, "y")
        dx_ast = _ast_simplify(_ast_diff(expr_ast, {"x", vx_id}))
        dy_ast = _ast_simplify(_ast_diff(expr_ast, {"y", vy_id}))

        def base_fn(x: float, y: float) -> tuple[float, float, float]:
            env = _build_env(x, y, p, n, extra_vars)
            return (_eval_ast(expr_ast, env), _eval_ast(dx_ast, env), _eval_ast(dy_ast, env))

        xmin, xmax, ymin, ymax = 0.25, (6.0 if macro.dimension == "3D" else 8.0), 0.25, (6.0 if macro.dimension == "3D" else 8.0)

    fn = _make_full_eval(base_fn, extra_ast, p, n, extra_vars, depends_xy)
    xs, ys = _linspace(xmin, xmax, grid_n), _linspace(ymin, ymax, grid_n)
    Z = []
    for y in ys:
        row = []
        for x in xs:
            try:
                v = fn(x, y)[0]
                row.append(v if math.isfinite(v) else float("nan"))
            except (ValueError, ZeroDivisionError, OverflowError):
                row.append(float("nan"))
        Z.append(row)

    qxs = _linspace(xmin + 0.08 * (xmax - xmin), xmax - 0.08 * (xmax - xmin), quiver_n)
    qys = _linspace(ymin + 0.08 * (ymax - ymin), ymax - 0.08 * (ymax - ymin), quiver_n)
    U, V = [], []
    for y in qys:
        ru, rv = [], []
        for x in qxs:
            try:
                _, gx, gy = fn(x, y)
                ru.append(gx if math.isfinite(gx) else 0.0)
                rv.append(gy if math.isfinite(gy) else 0.0)
            except (ValueError, ZeroDivisionError, OverflowError):
                ru.append(0.0)
                rv.append(0.0)
        U.append(ru)
        V.append(rv)

    return {
        "dimension": macro.dimension,
        "title": f"{_sym_to_plain(n.fn_name)}({_sym_to_plain(n.var_x)}, {_sym_to_plain(n.var_y)})",
        "xlabel": _sym_to_plain(n.var_x),
        "ylabel": _sym_to_plain(n.var_y),
        "zlabel": _sym_to_plain(n.fn_name),
        "xs": xs, "ys": ys, "Z": Z,
        "qxs": qxs, "qys": qys, "U": U, "V": V,
        "x0": float(p.get("x0", 0.5 * (xmin + xmax))),
        "y0": float(p.get("y0", 0.5 * (ymin + ymax))),
    }
