"""Parser y traductor puro de logs de compilación LaTeX a mensajes accionables.

Solo usa biblioteca estándar para poder probarse de forma aislada desde
unittest y reutilizarse desde ``latex.py`` y ``ui/editor.py``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_TEX_SOURCE_EXTS = {
    ".tex", ".ltx", ".sty", ".cls", ".bib", ".tikz",
    ".inc", ".def", ".cfg", ".dtx", ".ins", ".rnw",
}

_KNOWN_ERR_PREFIX_RE = re.compile(
    r"^(?:LaTeX Error:|Package\s+\S+\s+Error:|Class\s+\S+\s+Error:|"
    r"Undefined control sequence|Missing\s+|Extra\s+|Emergency stop|"
    r"Dimension too large|Runaway argument|Double\s+(?:sub|super)script|"
    r"Misplaced\s+|Bad math|Display math|Use of\s+|Illegal\s+|"
    r"Paragraph ended|TeX capacity|Fatal error|I can't\s+|"
    r"Too deeply nested|Lonely\s+\\item|Something's wrong|"
    r"Paragraph|Font\s+)",
    re.IGNORECASE,
)

_FILE_LINE_RE = re.compile(
    r"^(?P<file>(?:[A-Za-z]:[\\/]|[./\\])?[^\n:]*?\.[A-Za-z0-9]{1,8}):(?P<line>\d+):\s+(?P<msg>.+)$"
)
_BANG_ERR_RE = re.compile(r"^!\s+(.+)$")
_L_LINE_RE = re.compile(r"^l\.(\d+)\b(.*)$")
_INPUT_LINE_RE = re.compile(r"\bon input line\s+(\d+)\b", re.IGNORECASE)
_WARN_LINE_RE = re.compile(
    r"^(?:LaTeX(?: Font)? Warning|Package\s+\S+\s+Warning|Class\s+\S+\s+Warning|"
    r"Warning--I didn't find a database entry|ERROR\s+-\s+Cannot find)\s*:?\s*(.*)$"
)
_OVERFULL_RE = re.compile(
    r"^(Overfull \\[hv]box)\s+\(([^)]+)\)\s+.*?(?:at lines?\s+(\d+)|detected at line\s+(\d+))"
)

_COMMON_ENV_PACKAGES = {
    "align": "amsmath",
    "align*": "amsmath",
    "gather": "amsmath",
    "gather*": "amsmath",
    "cases": "amsmath",
    "bmatrix": "amsmath",
    "pmatrix": "amsmath",
    "split": "amsmath",
    "multline": "amsmath",
    "tikzpicture": "tikz",
    "axis": "pgfplots",
    "algorithm": "algorithm",
    "algorithmic": "algpseudocode",
    "lstlisting": "listings",
    "minted": "minted",
    "tabularx": "tabularx",
    "longtable": "longtable",
    "multirow": "multirow",
}

_SUMMARY_WARNINGS_RE = re.compile(
    r"^There were (?:undefined references|undefined citations|multiply-defined labels)\.?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LatexDiagnostic:
    severity: str       # "error" | "warning"
    file: str           # nombre/ruta reportada por TeX (o "")
    line: int | None    # número de línea base 1, si se conoce
    title: str          # resumen corto en español
    message: str        # mensaje original de TeX
    hint: str           # sugerencia accionable en español
    raw: str = ""       # fragmento compacto del log


def _is_probable_file_line_error(file_part: str, msg: str) -> bool:
    fp = file_part.strip()
    if not fp or "://" in fp:
        return False
    ext = Path(fp).suffix.lower()
    if ext in _TEX_SOURCE_EXTS:
        return True
    return bool(_KNOWN_ERR_PREFIX_RE.search(msg.strip()))


def _last_control_seq(snippet: str) -> str:
    found = re.findall(r"\\[A-Za-z@]+|\\[^A-Za-z\s]", snippet or "")
    return found[-1] if found else ""


def _clean_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def explain_latex_error(message: str, context: str = "") -> tuple[str, str]:
    """Traduce un error de TeX/LaTeX a ``(titulo_es, sugerencia_es)``."""
    msg = _clean_space(message)
    low = msg.lower()

    # 1. Archivo faltante (.sty / .cls / imagen / .tex / .bib)
    m_file = re.search(r"file\s+[`'\"]?([^`'\"\s]+)[`'\"]?\s+not found", msg, re.IGNORECASE)
    if m_file:
        fname = m_file.group(1)
        ext = Path(fname).suffix.lower()
        if ext in (".sty", ".cls"):
            pkg = Path(fname).stem
            return (
                f"Paquete no instalado: {fname}",
                f"Instala el paquete «{pkg}» en tu distribución TeX "
                f"(por ejemplo con `tlmgr install {pkg}` o desde Ajustes → Entorno).",
            )
        if ext in (".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg"):
            return (
                f"Imagen no encontrada: {fname}",
                "Verifica que la ruta, la extensión y las mayúsculas/minúsculas coincidan "
                "con el archivo en disco (o revisa `\\graphicspath`).",
            )
        return (
            f"Archivo no encontrado: {fname}",
            "Comprueba que el archivo exista en la misma carpeta del proyecto o "
            "que la ruta relativa indicada sea correcta.",
        )

    # 2. Comando no definido
    if "undefined control sequence" in low:
        cmd = _last_control_seq(context)
        if cmd:
            return (
                f"Comando no definido: {cmd}",
                f"Revisa si `{cmd}` tiene un error de escritura o si falta cargar el "
                "paquete que lo define con `\\usepackage{...}` en el preámbulo.",
            )
        return (
            "Comando no definido",
            "Revisa la ortografía del comando (`\\...`) o si falta cargar el paquete correspondiente.",
        )

    # 3. Entorno no definido
    m_env = re.search(r"environment\s+([A-Za-z0-9*@_-]+)\s+undefined", msg, re.IGNORECASE)
    if m_env:
        env = m_env.group(1)
        pkg = _COMMON_ENV_PACKAGES.get(env)
        if pkg:
            return (
                f"Entorno no definido: {env}",
                f"Carga `\\usepackage{{{pkg}}}` en el preámbulo o revisa el nombre de `\\begin{{{env}}}`.",
            )
        return (
            f"Entorno no definido: {env}",
            f"Revisa si `{env}` está bien escrito o si falta el paquete que define ese entorno.",
        )

    # 4. \begin{A} cerrado por \end{B}
    m_pair = re.search(
        r"\\begin\{([^}]+)\}\s+on input line\s+(\d+)\s+ended by\s+\\end\{([^}]+)\}",
        msg,
        re.IGNORECASE,
    )
    if m_pair:
        opened, open_line, closed = m_pair.groups()
        return (
            f"Entorno desbalanceado: {opened} vs. {closed}",
            f"`\\begin{{{opened}}}` (línea {open_line}) se cerró con `\\end{{{closed}}}`. "
            f"Cambia el cierre a `\\end{{{opened}}}` o revisa un entorno anterior sin cerrar.",
        )

    # 5. Modo matemático / delimitadores / llaves
    if "missing $ inserted" in low:
        return (
            "Falta delimitador matemático ($)",
            "Usaste un símbolo matemático (como `_`, `^`, `\\alpha` o `\\frac`) fuera de modo "
            "matemático, o dejaste un `$` sin cerrar. Para guiones bajos de texto escribe `\\_`.",
        )
    if "display math should end with $$" in low or "bad math environment delimiter" in low:
        return (
            "Delimitador de ecuación incorrecto",
            "Revisa que `\\[...\\]`, `\\(...\\)` y `$...$` abran y cierren con el mismo par.",
        )
    if "missing } inserted" in low:
        return (
            "Falta llave de cierre (})",
            "Comprueba que cada `{` tenga su `}` correspondiente antes de esta línea.",
        )
    if "missing { inserted" in low:
        return (
            "Falta llave de apertura ({)",
            "Revisa un subíndice/superíndice o un argumento de comando incompleto cerca de esta línea.",
        )
    if "extra }, or forgotten $" in low:
        return (
            "Llave de cierre sobrante (}) o falta $",
            "Hay una `}` de más o se cerró modo matemático antes de tiempo.",
        )
    if "missing \\right. inserted" in low or "extra \\right" in low:
        return (
            "Delimitadores \\left / \\right desbalanceados",
            "Cada `\\left` debe emparejarse con un `\\right` (usa `\\right.` si no quieres símbolo visible).",
        )
    if "missing \\begin{document}" in low:
        return (
            "Falta \\begin{document} o hay texto en el preámbulo",
            "Asegúrate de no escribir texto visible antes de `\\begin{document}` ni olvidar esa línea.",
        )
    if "can be used only in preamble" in low:
        return (
            "Comando permitido solo en el preámbulo",
            "Mueve `\\usepackage`, `\\newcommand` o la configuración antes de `\\begin{document}`.",
        )

    # 6. Tablas y alineación
    if "misplaced alignment tab character &" in low:
        return (
            "Carácter `&` fuera de tabla o alineación",
            "Si querías escribir el símbolo literal `&` en texto normal, escríbelo como `\\&`.",
        )
    if "extra alignment tab" in low:
        return (
            "Demasiadas columnas (&) en una fila",
            "La fila tiene más `&` de los declarados en `tabular`/`array` o falta `\\\\` al final de la fila anterior.",
        )

    # 7. Subíndices / superíndices
    if "double subscript" in low:
        return (
            "Doble subíndice",
            "Agrupa con llaves en lugar de encadenar dos `_` (por ejemplo: `x_{a_b}`).",
        )
    if "double superscript" in low:
        return (
            "Doble superíndice",
            "Agrupa con llaves en lugar de encadenar dos `^` (por ejemplo: `x^{a^b}`).",
        )

    # 8. Unicode y codificación
    m_uni = re.search(r"unicode character\s+(.+?)\s+not set up", msg, re.IGNORECASE)
    if m_uni:
        ch = m_uni.group(1)
        return (
            f"Carácter Unicode no soportado: {ch}",
            "Cambia el motor a XeLaTeX/LuaLaTeX o reemplaza ese carácter por su comando LaTeX equivalente.",
        )

    # 9. Paquetes con conflicto de opciones
    m_clash = re.search(r"option clash for package\s+([A-Za-z0-9_.-]+)", msg, re.IGNORECASE)
    if m_clash:
        pkg = m_clash.group(1)
        return (
            f"Conflicto de opciones en el paquete {pkg}",
            f"El paquete `{pkg}` se cargó dos veces con opciones distintas. "
            "Unifica todas sus opciones en una sola línea `\\usepackage[...]{...}`.",
        )

    # 10. Listas, argumentos y límites
    if "something's wrong--perhaps a missing \\item" in low or "lonely \\item" in low:
        return (
            "Error en lista (`\\item`)",
            "Verifica que `\\item` esté dentro de `itemize`/`enumerate` y que la lista no esté vacía.",
        )
    if "too deeply nested" in low:
        return (
            "Demasiados niveles anidados",
            "LaTeX permite hasta 4 niveles de listas del mismo tipo; reduce el anidamiento.",
        )
    if "runaway argument" in low or "paragraph ended before" in low:
        return (
            "Argumento sin cerrar",
            "Falta una llave `}` en un comando abierto antes de esta línea (p. ej. `\\textbf{...` o `\\frac{...}`).",
        )
    if "dimension too large" in low:
        return (
            "Dimensión demasiado grande",
            "Una coordenada o tamaño (frecuente en TikZ/pgfplots o figuras) supera el límite numérico de TeX.",
        )
    if "illegal parameter number" in low:
        return (
            "Número de parámetro inválido (`#`)",
            "Si querías escribir el símbolo `#` en texto normal, usa `\\#`.",
        )
    if "emergency stop" in low:
        return (
            "Compilación detenida por un error grave",
            "Corrige primero el error anterior en el log o revisa si hay un archivo o entorno sin cerrar.",
        )
    if "fatal error occurred" in low:
        return (
            "No se pudo generar el PDF",
            "Revisa los errores anteriores y el log completo para identificar la causa.",
        )

    # 11. Errores de paquete genéricos
    m_pkg = re.match(r"^Package\s+(\S+)\s+Error:\s*(.+)$", msg, re.IGNORECASE)
    if m_pkg:
        pkg, detail = m_pkg.groups()
        return (
            f"Error en el paquete {pkg}",
            f"Detalle reportado por `{pkg}`: {detail}",
        )

    m_lx = re.match(r"^LaTeX Error:\s*(.+)$", msg, re.IGNORECASE)
    if m_lx:
        return (
            f"Error de LaTeX: {m_lx.group(1).rstrip('.')}",
            "Revisa la línea indicada y el contexto del log para confirmar la sintaxis.",
        )

    return (
        msg.rstrip(".") or "Error de compilación LaTeX",
        "Abre el log completo si necesitas ver más líneas de contexto alrededor de este error.",
    )


def _explain_warning(message: str) -> tuple[str, str, int | None]:
    msg = _clean_space(message)
    line_m = _INPUT_LINE_RE.search(msg)
    line_no = int(line_m.group(1)) if line_m else None

    m_cit = re.search(r"citation\s+[`'\"]?([^`'\"]+)[`'\"]?\s+.*?undefined", msg, re.IGNORECASE)
    if m_cit:
        key = m_cit.group(1)
        return (
            f"Cita no definida: {key}",
            f"Revisa que la clave `{key}` exista en tu `.bib` y vuelve a compilar para actualizar referencias.",
            line_no,
        )

    m_ref = re.search(r"reference\s+[`'\"]?([^`'\"]+)[`'\"]?\s+.*?undefined", msg, re.IGNORECASE)
    if m_ref:
        key = m_ref.group(1)
        return (
            f"Referencia no definida: {key}",
            f"Comprueba que exista `\\label{{{key}}}` (y compila una segunda vez si acabas de añadirla).",
            line_no,
        )

    m_lbl = re.search(r"label\s+[`'\"]?([^`'\"]+)[`'\"]?\s+multiply defined", msg, re.IGNORECASE)
    if m_lbl:
        key = m_lbl.group(1)
        return (
            f"Etiqueta duplicada: {key}",
            f"El `\\label{{{key}}}` aparece más de una vez; usa nombres únicos para evitar referencias ambiguas.",
            line_no,
        )

    m_bib = re.search(r"didn't find a database entry for\s+\"([^\"]+)\"", msg, re.IGNORECASE)
    if m_bib:
        key = m_bib.group(1)
        return (
            f"Entrada .bib faltante: {key}",
            f"No se encontró `{key}` en la bibliografía cargada.",
            line_no,
        )

    m_file = re.search(r"file\s+[`'\"]?([^`'\"\s]+)[`'\"]?\s+not found", msg, re.IGNORECASE)
    if m_file:
        fname = m_file.group(1)
        return (
            f"Archivo no encontrado: {fname}",
            "Verifica la ruta o el nombre exacto del archivo referenciado.",
            line_no,
        )

    if "rerun to get" in msg.lower():
        return (
            "Se requiere recompilar",
            "Vuelve a compilar para actualizar el índice, las citas o las referencias cruzadas.",
            line_no,
        )

    return (
        msg[:120].rstrip(".") or "Aviso de LaTeX",
        "Aviso informativo; normalmente no impide generar el PDF.",
        line_no,
    )


def parse_latex_log(
    log_text: str,
    *,
    include_warnings: bool = True,
    include_layout_warnings: bool = False,
) -> list[LatexDiagnostic]:
    """Extrae errores y avisos accionables desde la salida/log de LaTeX."""
    if not log_text or not log_text.strip():
        return []

    lines = log_text.splitlines()
    results: list[LatexDiagnostic] = []
    seen: set[tuple[str, str, int | None, str]] = set()
    i = 0
    n = len(lines)

    def _add(diag: LatexDiagnostic) -> None:
        key = (diag.severity, diag.file, diag.line, diag.message)
        if key in seen:
            return
        seen.add(key)
        results.append(diag)

    def _consume_error_context(start_idx: int) -> tuple[int, int | None, str, list[str]]:
        j = start_idx
        found_line: int | None = None
        l_snippet = ""
        raw_ctx: list[str] = []
        limit = min(n, start_idx + 10)
        while j < limit:
            nxt = lines[j]
            stripped = nxt.strip()
            if not stripped:
                j += 1
                break
            if _BANG_ERR_RE.match(nxt):
                break
            fl_next = _FILE_LINE_RE.match(nxt)
            if fl_next and _is_probable_file_line_error(fl_next.group("file"), fl_next.group("msg")):
                break
            lm = _L_LINE_RE.match(stripped)
            if lm:
                found_line = int(lm.group(1))
                l_snippet = lm.group(2)
                raw_ctx.append(nxt)
                j += 1
                # La línea siguiente suele mostrar el resto truncado tras el error
                if j < n and lines[j].startswith((" ", "\t")):
                    raw_ctx.append(lines[j])
                    j += 1
                break
            raw_ctx.append(nxt)
            j += 1
        return j, found_line, l_snippet, raw_ctx

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # 1. Formato -file-line-error
        m_fl = _FILE_LINE_RE.match(line)
        if m_fl and _is_probable_file_line_error(m_fl.group("file"), m_fl.group("msg")):
            fpath = m_fl.group("file").strip()
            lineno = int(m_fl.group("line"))
            msg = m_fl.group("msg").strip()
            nxt_i, _ctx_line, l_snip, raw_ctx = _consume_error_context(i + 1)
            title, hint = explain_latex_error(msg, context=l_snip or "\n".join(raw_ctx))
            raw = "\n".join([line, *raw_ctx[:3]])
            _add(LatexDiagnostic("error", fpath, lineno, title, msg, hint, raw))
            i = nxt_i
            continue

        # 2. Formato clásico "! ..."
        m_bang = _BANG_ERR_RE.match(line)
        if m_bang:
            msg = m_bang.group(1).strip()
            nxt_i, ctx_line, l_snip, raw_ctx = _consume_error_context(i + 1)
            if ctx_line is None:
                m_in = _INPUT_LINE_RE.search(msg)
                if m_in:
                    ctx_line = int(m_in.group(1))
            title, hint = explain_latex_error(msg, context=l_snip or "\n".join(raw_ctx))
            raw = "\n".join([line, *raw_ctx[:3]])
            _add(LatexDiagnostic("error", "", ctx_line, title, msg, hint, raw))
            i = nxt_i
            continue

        # 3. Avisos LaTeX / paquetes / BibTeX / Biber
        if include_warnings:
            m_warn = _WARN_LINE_RE.match(stripped)
            if m_warn:
                parts = [m_warn.group(1).strip() or stripped]
                j = i + 1
                while j < min(n, i + 3):
                    nxt = lines[j].strip()
                    if not nxt or parts[-1].endswith("."):
                        break
                    if _WARN_LINE_RE.match(nxt) or _BANG_ERR_RE.match(lines[j]):
                        break
                    fl_w = _FILE_LINE_RE.match(lines[j])
                    if fl_w and _is_probable_file_line_error(fl_w.group("file"), fl_w.group("msg")):
                        break
                    parts.append(nxt)
                    j += 1
                full_msg = _clean_space(" ".join(parts))
                is_biber_err = stripped.startswith("ERROR -")
                title, hint, lineno = _explain_warning(full_msg)
                if is_biber_err:
                    _add(LatexDiagnostic("error", "", lineno, title, full_msg, hint, full_msg))
                else:
                    _add(LatexDiagnostic("warning", "", lineno, title, full_msg, hint, full_msg))
                i = j
                continue

        # 4. Avisos de maquetación opcionales (desactivados por defecto)
        if include_layout_warnings:
            m_ov = _OVERFULL_RE.match(stripped)
            if m_ov:
                kind, amount, ln1, ln2 = m_ov.groups()
                lineno = int(ln1 or ln2)
                _add(
                    LatexDiagnostic(
                        "warning",
                        "",
                        lineno,
                        f"Texto desbordado ({amount})",
                        stripped,
                        f"`{kind}` detectado cerca de la línea {lineno}. Acorta el texto, añade un salto o ajusta la ecuación.",
                        stripped,
                    )
                )
        i += 1

    # Limpiar mensajes resumen redundantes si ya hay diagnósticos concretos
    has_specific_err = any(
        d.severity == "error" and "fatal error occurred" not in d.message.lower()
        for d in results
    )
    if has_specific_err:
        results = [
            d for d in results
            if not (d.severity == "error" and "fatal error occurred" in d.message.lower())
        ]

    has_specific_ref_warn = any(
        d.severity == "warning" and not _SUMMARY_WARNINGS_RE.match(d.message)
        for d in results
    )
    if has_specific_ref_warn:
        results = [
            d for d in results
            if not (d.severity == "warning" and _SUMMARY_WARNINGS_RE.match(d.message))
        ]

    return results


def summarize_diagnostics(diagnostics: list[LatexDiagnostic]) -> dict[str, int]:
    errors = sum(1 for d in diagnostics if d.severity == "error")
    warnings = sum(1 for d in diagnostics if d.severity == "warning")
    return {"errors": errors, "warnings": warnings}


def format_diagnostics_text(diagnostics: list[LatexDiagnostic], max_items: int = 12) -> str:
    """Resumen en texto plano legible (útil como respaldo en logs o CLI)."""
    if not diagnostics:
        return ""
    lines: list[str] = []
    for d in diagnostics[:max_items]:
        loc = ""
        if d.file and d.line is not None:
            loc = f"{Path(d.file).name}:{d.line}"
        elif d.line is not None:
            loc = f"Línea {d.line}"
        elif d.file:
            loc = Path(d.file).name
        prefix = "Error" if d.severity == "error" else "Aviso"
        head = f"{prefix} ({loc}): {d.title}" if loc else f"{prefix}: {d.title}"
        lines.append(head)
        if d.hint:
            lines.append(f"  → {d.hint}")
    extra = len(diagnostics) - max_items
    if extra > 0:
        lines.append(f"(+{extra} diagnóstico(s) adicional(es))")
    return "\n".join(lines)
