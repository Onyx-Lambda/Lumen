"""Utilidades puras de LaTeX para ui/editor.py (sin dependencias de Qt)."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

try:
    from paths import DATA
except Exception:
    DATA = Path.home() / ".local" / "share" / "lumen"

try:
    from lumen_core import parse_bibtex_entries
except Exception:
    parse_bibtex_entries = None


@dataclass
class LogIssue:
    level: str          # "error" | "warning"
    line: int | None
    file: str
    message: str


@dataclass
class MacroItem:
    label: str
    insert_text: str    # plantilla con tabstops (${1:...}, $0) o clave literal
    detail: str
    kind: str           # "macro" | "snippet" | "cmd" | "bib" | "label"
    search_text: str = ""

    def __post_init__(self) -> None:
        if not self.search_text:
            self.search_text = f"{self.label} {self.detail}".lower()


# ---------------------------------------------------------------------------
# Snippets por defecto (~/.local/share/lumen/snippets.json)
# ---------------------------------------------------------------------------

DEFAULT_SNIPPETS: list[dict[str, str]] = [
    {
        "prefix": "\\fig",
        "description": "Entorno figure con caption y label",
        "body": (
            "\\begin{figure}[htbp]\n"
            "    \\centering\n"
            "    \\includegraphics[width=${1:0.8}\\linewidth]{${2:ruta.pdf}}\n"
            "    \\caption{${3:Descripción}}\n"
            "    \\label{fig:${4:etiqueta}}\n"
            "\\end{figure}$0"
        ),
    },
    {
        "prefix": "\\tab",
        "description": "Entorno table básico",
        "body": (
            "\\begin{table}[htbp]\n"
            "    \\centering\n"
            "    \\caption{${1:Título}}\n"
            "    \\label{tab:${2:etiqueta}}\n"
            "    \\begin{tabular}{${3:lcc}}\n"
            "        \\hline\n"
            "        ${4:Col 1} & ${5:Col 2} & ${6:Col 3} \\\\\n"
            "        \\hline\n"
            "        ${7:a} & ${8:b} & ${9:c} \\\\\n"
            "        \\hline\n"
            "    \\end{tabular}\n"
            "\\end{table}$0"
        ),
    },
    {
        "prefix": "\\eq",
        "description": "Ecuación numerada con label",
        "body": (
            "\\begin{equation}\n"
            "    ${1:f(x) = }\n"
            "    \\label{eq:${2:etiqueta}}\n"
            "\\end{equation}$0"
        ),
    },
    {
        "prefix": "\\align",
        "description": "Entorno align de varias líneas",
        "body": (
            "\\begin{align}\n"
            "    ${1:a} &= ${2:b} \\\\\n"
            "    ${3:c} &= ${4:d}\n"
            "\\end{align}$0"
        ),
    },
    {
        "prefix": "\\item",
        "description": "Lista con viñetas (itemize)",
        "body": "\\begin{itemize}\n    \\item ${1:}\n\\end{itemize}$0",
    },
    {
        "prefix": "\\enum",
        "description": "Lista numerada (enumerate)",
        "body": "\\begin{enumerate}\n    \\item ${1:}\n\\end{enumerate}$0",
    },
    {
        "prefix": "\\frac",
        "description": "Fracción",
        "body": "\\frac{${1:num}}{${2:den}}$0",
    },
    {
        "prefix": "\\pd",
        "description": "Derivada parcial",
        "body": "\\frac{\\partial ${1:f}}{\\partial ${2:x}}$0",
    },
    {
        "prefix": "\\sum",
        "description": "Sumatoria con límites",
        "body": "\\sum_{${1:i=1}}^{${2:n}} ${3:a_i}$0",
    },
    {
        "prefix": "\\int",
        "description": "Integral definida",
        "body": "\\int_{${1:a}}^{${2:b}} ${3:f(x)}\\,d${4:x}$0",
    },
    {
        "prefix": "\\mat",
        "description": "Matriz con paréntesis (pmatrix)",
        "body": (
            "\\begin{pmatrix}\n"
            "    ${1:a} & ${2:b} \\\\\n"
            "    ${3:c} & ${4:d}\n"
            "\\end{pmatrix}$0"
        ),
    },
    {
        "prefix": "\\thm",
        "description": "Entorno theorem",
        "body": "\\begin{theorem}[${1:Nombre}]\n    ${2:Enunciado}\n\\end{theorem}$0",
    },
    {
        "prefix": "\\prf",
        "description": "Entorno proof",
        "body": "\\begin{proof}\n    ${1:}\n\\end{proof}$0",
    },
    {
        "prefix": "\\tikz",
        "description": "Bloque tikzpicture",
        "body": (
            "\\begin{tikzpicture}\n"
            "    ${1:\\draw (0,0) -- (2,1);}\n"
            "\\end{tikzpicture}$0"
        ),
    },
    {
        "prefix": "\\frame",
        "description": "Diapositiva Beamer (frame)",
        "body": "\\begin{frame}{${1:Título}}\n    ${2:}\n\\end{frame}$0",
    },
    {
        "prefix": "\\sec",
        "description": "Sección con label",
        "body": "\\section{${1:Título}}\\label{sec:${2:clave}}$0",
    },
    {
        "prefix": "\\sub",
        "description": "Subsección con label",
        "body": "\\subsection{${1:Título}}\\label{sec:${2:clave}}$0",
    },
]

BUILTIN_LATEX_ITEMS: list[MacroItem] = [
    MacroItem(r"\textbf", r"\textbf{${1:}}$0", "Negrita", "cmd"),
    MacroItem(r"\emph", r"\emph{${1:}}$0", "Énfasis / cursiva", "cmd"),
    MacroItem(r"\textit", r"\textit{${1:}}$0", "Cursiva", "cmd"),
    MacroItem(r"\underline", r"\underline{${1:}}$0", "Subrayado", "cmd"),
    MacroItem(r"\texttt", r"\texttt{${1:}}$0", "Monoespaciado", "cmd"),
    MacroItem(r"\section", r"\section{${1:Título}}$0", "Sección", "cmd"),
    MacroItem(r"\subsection", r"\subsection{${1:Título}}$0", "Subsección", "cmd"),
    MacroItem(r"\subsubsection", r"\subsubsection{${1:Título}}$0", "Subsubsección", "cmd"),
    MacroItem(r"\begin", r"\begin{${1:entorno}}\n    ${2:}\n\end{${1:entorno}}$0", "Entorno", "cmd"),
    MacroItem(r"\cite", r"\cite{${1:}}$0", "Cita bibliográfica", "cmd"),
    MacroItem(r"\citep", r"\citep{${1:}}$0", "Cita entre paréntesis", "cmd"),
    MacroItem(r"\citet", r"\citet{${1:}}$0", "Cita textual", "cmd"),
    MacroItem(r"\ref", r"\ref{${1:}}$0", "Referencia cruzada", "cmd"),
    MacroItem(r"\eqref", r"\eqref{${1:}}$0", "Referencia a ecuación", "cmd"),
    MacroItem(r"\label", r"\label{${1:}}$0", "Etiqueta", "cmd"),
    MacroItem(r"\includegraphics", r"\includegraphics[width=${1:0.8}\linewidth]{${2:archivo}}$0", "Insertar imagen", "cmd"),
    MacroItem(r"\input", r"\input{${1:archivo}}$0", "Incluir archivo .tex", "cmd"),
    MacroItem(r"\usepackage", r"\usepackage{${1:paquete}}$0", "Cargar paquete", "cmd"),
    MacroItem(r"\sqrt", r"\sqrt{${1:x}}$0", "Raíz cuadrada", "cmd"),
    MacroItem(r"\lim", r"\lim_{${1:x \to 0}} ${2:}$0", "Límite", "cmd"),
    MacroItem(r"\mathbb", r"\mathbb{${1:R}}$0", "Pizarra (ℝ, ℕ, ℤ)", "cmd"),
    MacroItem(r"\mathcal", r"\mathcal{${1:L}}$0", "Caligráfica", "cmd"),
    MacroItem(r"\mathrm", r"\mathrm{${1:}}$0", "Romana en math", "cmd"),
    MacroItem(r"\newcommand", r"\newcommand{\${1:cmd}}[${2:1}]{${3:definición}}$0", "Definir macro", "cmd"),
    MacroItem(r"\DeclareMathOperator", r"\DeclareMathOperator{\${1:op}}{${2:nombre}}$0", "Operador math", "cmd"),
    MacroItem(r"\alpha", r"\alpha$0", "Letra griega α", "cmd"),
    MacroItem(r"\beta", r"\beta$0", "Letra griega β", "cmd"),
    MacroItem(r"\gamma", r"\gamma$0", "Letra griega γ", "cmd"),
    MacroItem(r"\delta", r"\delta$0", "Letra griega δ", "cmd"),
    MacroItem(r"\epsilon", r"\varepsilon$0", "Letra griega ε", "cmd"),
    MacroItem(r"\theta", r"\theta$0", "Letra griega θ", "cmd"),
    MacroItem(r"\lambda", r"\lambda$0", "Letra griega λ", "cmd"),
    MacroItem(r"\mu", r"\mu$0", "Letra griega μ", "cmd"),
    MacroItem(r"\sigma", r"\sigma$0", "Letra griega σ", "cmd"),
    MacroItem(r"\omega", r"\omega$0", "Letra griega ω", "cmd"),
    MacroItem(r"\infty", r"\infty$0", "Infinito ∞", "cmd"),
    MacroItem(r"\partial", r"\partial$0", "Derivada parcial ∂", "cmd"),
    MacroItem(r"\nabla", r"\nabla$0", "Nabla ∇", "cmd"),
]


def snippets_file_path() -> Path:
    DATA.mkdir(parents=True, exist_ok=True)
    return DATA / "snippets.json"


def load_user_snippets(create_if_missing: bool = True) -> list[MacroItem]:
    path = snippets_file_path()
    if not path.is_file() and create_if_missing:
        try:
            path.write_text(
                json.dumps(DEFAULT_SNIPPETS, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass
    raw_items = DEFAULT_SNIPPETS
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                raw_items = loaded
        except Exception:
            raw_items = DEFAULT_SNIPPETS

    items: list[MacroItem] = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        prefix = str(entry.get("prefix", "")).strip()
        body = str(entry.get("body", ""))
        desc = str(entry.get("description", "Snippet"))
        if prefix and body:
            items.append(MacroItem(label=prefix, insert_text=body, detail=desc, kind="snippet"))
    return items


# ---------------------------------------------------------------------------
# Expansión de plantillas con tabstops (${1:texto}, ${2}, $0)
# ---------------------------------------------------------------------------

_TABSTOP_TOKEN_RE = re.compile(r"\\\$|\$\{(\d+)(?::([^}]*))?\}|\$(\d+)")


def expand_tabstop_template(template: str) -> tuple[str, list[tuple[int, int]]]:
    """Convierte una plantilla con tabstops a (texto_plano, [(ini, fin), ...]).

    El orden de salto es 1, 2, 3, ... y al final 0 (si existe).
    """
    out: list[str] = []
    stops: dict[int, tuple[int, int]] = {}
    pos = 0
    cursor = 0

    for m in _TABSTOP_TOKEN_RE.finditer(template):
        literal = template[pos:m.start()]
        if literal:
            out.append(literal)
            cursor += len(literal)
        tok = m.group(0)
        if tok == r"\$":
            out.append("$")
            cursor += 1
        elif m.group(1) is not None:
            idx = int(m.group(1))
            default = m.group(2) or ""
            start = cursor
            out.append(default)
            cursor += len(default)
            stops.setdefault(idx, (start, cursor))
        elif m.group(3) is not None:
            idx = int(m.group(3))
            stops.setdefault(idx, (cursor, cursor))
        pos = m.end()

    tail = template[pos:]
    if tail:
        out.append(tail)

    ordered = [stops[k] for k in sorted(k for k in stops if k > 0)]
    if 0 in stops:
        ordered.append(stops[0])
    return "".join(out), ordered


# ---------------------------------------------------------------------------
# Escáner de comentarios, macros, operadores, etiquetas y archivos .bib
# ---------------------------------------------------------------------------

def strip_latex_comment(line: str) -> str:
    i = 0
    n = len(line)
    while i < n:
        if line[i] == "%":
            bs = 0
            j = i - 1
            while j >= 0 and line[j] == "\\":
                bs += 1
                j -= 1
            if bs % 2 == 0:
                return line[:i]
        i += 1
    return line


_CMD_DEF_RE = re.compile(
    r"\\(?:re|provide)?newcommand\*?\s*"
    r"(?:\{\s*(\\[A-Za-z@]+)\s*\}|(\\[A-Za-z@]+))\s*"
    r"(?:\[\s*(\d+)\s*\])?"
    r"(?:\[\s*([^\]]*)\s*\])?"
)
_MATH_OP_RE = re.compile(
    r"\\DeclareMathOperator\*?\s*\{\s*(\\[A-Za-z@]+)\s*\}\s*\{([^}]*)\}"
)
_LABEL_RE = re.compile(r"\\label\s*\{\s*([^}]+?)\s*\}")
_BIB_RE = re.compile(r"\\(?:bibliography|addbibresource)\s*\{\s*([^}]+?)\s*\}")
_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{\s*([^}]+?)\s*\}")


def _build_macro_template(cmd: str, nargs: int, opt_default: str | None) -> tuple[str, str]:
    if nargs <= 0:
        return f"{cmd}$0", "Macro definida"
    parts: list[str] = [cmd]
    sig_parts: list[str] = [cmd]
    start_idx = 1
    if opt_default is not None:
        parts.append(f"[${{1:{opt_default}}}]")
        sig_parts.append(f"[{opt_default}]")
        start_idx = 2
    for idx in range(start_idx, nargs + 1):
        parts.append(f"{{${{{idx}:arg{idx}}}}}")
        sig_parts.append(f"{{#{idx}}}")
    parts.append("$0")
    return "".join(parts), f"Macro: {''.join(sig_parts)}"


def scan_latex_project(
    text: str,
    main_path: Path | None = None,
    *,
    max_depth: int = 3,
    max_files: int = 20,
) -> dict:
    """Escanea el .tex actual y sus \\input/\\include en busca de macros, labels y .bib."""
    macros: dict[str, MacroItem] = {}
    labels: dict[str, MacroItem] = {}
    bib_files: list[Path] = []
    seen_bibs: set[Path] = set()
    visited: set[Path] = set()
    root_dir = main_path.parent.resolve() if main_path is not None else None
    if main_path is not None:
        visited.add(main_path.resolve())

    def _add_bib(raw_spec: str, base_dir: Path | None) -> None:
        if base_dir is None:
            return
        for chunk in raw_spec.split(","):
            name = chunk.strip()
            if not name:
                continue
            cand = (base_dir / name).resolve()
            if not cand.suffix:
                cand = cand.with_suffix(".bib")
            if cand.is_file() and cand not in seen_bibs:
                seen_bibs.add(cand)
                bib_files.append(cand)

    def _walk(content: str, base_dir: Path | None, depth: int, src_name: str) -> None:
        clean = "\n".join(strip_latex_comment(ln) for ln in content.splitlines())

        for m in _CMD_DEF_RE.finditer(clean):
            cmd = m.group(1) or m.group(2)
            nargs = int(m.group(3)) if m.group(3) else 0
            opt_default = m.group(4)
            tmpl, detail = _build_macro_template(cmd, nargs, opt_default)
            macros[cmd] = MacroItem(
                label=cmd,
                insert_text=tmpl,
                detail=f"{detail} ({src_name})",
                kind="macro",
            )

        for m in _MATH_OP_RE.finditer(clean):
            cmd, body = m.group(1), m.group(2).strip()
            macros[cmd] = MacroItem(
                label=cmd,
                insert_text=f"{cmd}$0",
                detail=f"Operador: {body} ({src_name})",
                kind="macro",
            )

        for m in _LABEL_RE.finditer(clean):
            lbl = m.group(1).strip()
            if lbl:
                labels[lbl] = MacroItem(
                    label=lbl,
                    insert_text=lbl,
                    detail=f"Etiqueta ({src_name})",
                    kind="label",
                )

        for m in _BIB_RE.finditer(clean):
            _add_bib(m.group(1), root_dir or base_dir)

        if depth >= max_depth or base_dir is None:
            return
        for m in _INPUT_RE.finditer(clean):
            if len(visited) >= max_files:
                return
            inc = m.group(1).strip()
            if not inc:
                continue
            cand = (root_dir / inc).resolve() if root_dir else (base_dir / inc).resolve()
            if not cand.suffix:
                cand = cand.with_suffix(".tex")
            if not cand.is_file():
                cand = (base_dir / inc).resolve()
                if not cand.suffix:
                    cand = cand.with_suffix(".tex")
            if not cand.is_file() or cand in visited:
                continue
            try:
                if cand.stat().st_size > 512 * 1024:
                    continue
                inc_text = cand.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            visited.add(cand)
            _walk(inc_text, cand.parent, depth + 1, cand.name)

    _walk(text, root_dir, 0, main_path.name if main_path else "actual")

    # Respaldo: detectar .bib en la misma carpeta si no hubo \bibliography explícito
    if not bib_files and root_dir is not None and root_dir.is_dir():
        for b in sorted(root_dir.glob("*.bib"))[:8]:
            if b.resolve() not in seen_bibs:
                bib_files.append(b.resolve())

    return {
        "macros": list(macros.values()),
        "labels": list(labels.values()),
        "bib_files": bib_files,
    }


def _fallback_parse_bib(text: str) -> list[dict]:
    entries: list[dict] = []
    for m in re.finditer(r"@\w+\s*\{\s*([^,\s]+)\s*,", text or ""):
        key = m.group(1).strip()
        if key:
            entries.append({"bibkey": key, "title": "", "author": "", "year": ""})
    return entries


def load_bib_items(
    bib_files: list[Path],
    extra_entries: list[dict] | None = None,
) -> list[MacroItem]:
    """Combina entradas de archivos .bib locales y metadatos de library.db."""
    seen: set[str] = set()
    items: list[MacroItem] = []

    def _add(ent: dict, source: str) -> None:
        key = str(ent.get("bibkey") or "").strip()
        if not key or key.lower() in seen:
            return
        seen.add(key.lower())
        title = str(ent.get("title") or "").strip()
        author = str(ent.get("author") or "").strip()
        year = str(ent.get("year") or "").strip()
        short_author = author.split(",")[0].split(" and ")[0].strip() if author else ""
        meta = ", ".join(p for p in (short_author, year) if p)
        if title and meta:
            label = f"{key} — {title[:48]} ({meta})"
        elif title:
            label = f"{key} — {title[:56]}"
        elif meta:
            label = f"{key} ({meta})"
        else:
            label = key
        items.append(
            MacroItem(
                label=label,
                insert_text=key,
                detail=f"Cita ({source})",
                kind="bib",
                search_text=f"{key} {title} {author} {year}".lower(),
            )
        )

    parser = parse_bibtex_entries or _fallback_parse_bib
    for bf in bib_files:
        try:
            raw = bf.read_bytes()
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("latin-1", errors="replace")
            for ent in parser(txt):
                _add(ent, bf.name)
        except OSError:
            continue

    for ent in extra_entries or []:
        _add(ent, "Lumen")
    return items


# ---------------------------------------------------------------------------
# Detección de contexto para autocompletado
# ---------------------------------------------------------------------------

_CITE_CTX_RE = re.compile(
    r"\\(?:auto|paren|text|foot|full)?cite[pt]?\*?(?:\[[^\]]*\])*\{([^}]*)$"
)
_REF_CTX_RE = re.compile(r"\\(?:eq|page|auto|name|c)?ref\*?\{([^}]*)$")
_CMD_CTX_RE = re.compile(r"(\\[A-Za-z@]*)$")
_WORD_CTX_RE = re.compile(r"([A-Za-z@]+)$")


def completion_context(line_before: str) -> tuple[str, str]:
    """Devuelve ('bib'|'label'|'cmd'|'word'|'none', prefijo_a_reemplazar)."""
    m = _CITE_CTX_RE.search(line_before)
    if m:
        part = m.group(1).split(",")[-1].lstrip()
        return "bib", part
    m = _REF_CTX_RE.search(line_before)
    if m:
        part = m.group(1).split(",")[-1].lstrip()
        return "label", part
    m = _CMD_CTX_RE.search(line_before)
    if m:
        return "cmd", m.group(1)
    m = _WORD_CTX_RE.search(line_before)
    if m:
        return "word", m.group(1)
    return "none", ""


# ---------------------------------------------------------------------------
# Parser de errores y avisos desde el registro .log de LaTeX
# ---------------------------------------------------------------------------

_FILE_LINE_ERR_RE = re.compile(r"^([^\s:]+\.(?:tex|sty|cls)):(\d+):\s*(.+)$")
_LINE_NUM_RE = re.compile(r"^l\.(\d+)\b(.*)$")
_WARN_RE = re.compile(r"^(?:LaTeX|Package\s+\S+)\s+Warning:\s*(.+)$")
_INPUT_LINE_RE = re.compile(r"on input line (\d+)")
_OVERFULL_RE = re.compile(r"^(Overfull \\hbox .+?) in paragraph at lines (\d+)--\d+")
_OPEN_TEX_RE = re.compile(r"\(([^()\s]+\.(?:tex|sty|cls))")


def parse_latex_log(log_text: str, main_tex: Path | None = None) -> list[LogIssue]:
    """Extrae errores y avisos principales con su número de línea."""
    issues: list[LogIssue] = []
    main_name = main_tex.name if main_tex is not None else ""
    cur_file = main_name
    lines = (log_text or "").splitlines()
    i, n = 0, len(lines)

    while i < n:
        ln = lines[i].strip()
        if not ln:
            i += 1
            continue

        # Rastreo ligero del archivo .tex activo
        for fm in _OPEN_TEX_RE.finditer(ln):
            tok = fm.group(1).strip()
            if tok.startswith("./"):
                tok = tok[2:]
            cur_file = Path(tok).name

        m_fle = _FILE_LINE_ERR_RE.match(ln)
        if m_fle:
            issues.append(
                LogIssue("error", int(m_fle.group(2)), Path(m_fle.group(1)).name, m_fle.group(3).strip())
            )
            i += 1
            continue

        if ln.startswith("! "):
            msg = ln[2:].strip()
            line_no: int | None = None
            snippet = ""
            for j in range(i + 1, min(i + 8, n)):
                m_ln = _LINE_NUM_RE.match(lines[j].strip())
                if m_ln:
                    line_no = int(m_ln.group(1))
                    snippet = m_ln.group(2).strip()
                    break
            if snippet:
                msg = f"{msg} — {snippet[:60]}"
            issues.append(LogIssue("error", line_no, cur_file or main_name, msg))
            i += 1
            continue

        m_ov = _OVERFULL_RE.match(ln)
        if m_ov:
            issues.append(LogIssue("warning", int(m_ov.group(2)), cur_file or main_name, m_ov.group(1)))
            i += 1
            continue

        m_warn = _WARN_RE.match(ln)
        if m_warn:
            msg = m_warn.group(1).strip()
            # Unir posible segunda línea de aviso
            if i + 1 < n and lines[i + 1].startswith(("(", " ")) and "Warning:" not in lines[i + 1]:
                extra = lines[i + 1].strip()
                if extra:
                    msg = f"{msg} {extra}"
            m_in = _INPUT_LINE_RE.search(msg)
            line_no = int(m_in.group(1)) if m_in else None
            issues.append(LogIssue("warning", line_no, cur_file or main_name, msg[:160]))

        i += 1

    # Errores primero, preservando orden interno
    errors = [x for x in issues if x.level == "error"]
    warnings = [x for x in issues if x.level == "warning"][:25]
    return errors + warnings
