"""Utilidades puras para exportar figuras y tablas al proyecto LaTeX activo.

No depende de Qt, PyMuPDF ni Matplotlib, por lo que puede probarse con unittest
y reutilizarse desde ui/quant_ide.py o cualquier otra herramienta de Lumen.
"""
from __future__ import annotations

import csv
import io
from pathlib import Path, PurePosixPath
import re
from typing import Any, Sequence

from proyectos import PROJECT_FILE, slugify
from reportes import escape_latex_preserving_math

ASSET_KINDS = ("figuras", "tablas")
FIGURE_EXTS = (".pdf", ".png", ".svg", ".eps")
TABLE_EXT = ".tex"
_KNOWN_STRIP_EXTS = FIGURE_EXTS + (".tex", ".csv", ".tsv", ".txt")
_NUMERIC_CELL_RE = re.compile(
    r"^\s*[\(\[\-\+−]?\$?\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?%?\s*[\)\]]?(?:\*{1,3}|[†‡])?\s*$"
    r"|^\s*[\-\+−]?\d+(?:\.\d+)?(?:[eE][\-\+]?\d+)?%?(?:\*{1,3})?\s*$"
)
_LABEL_SAFE_RE = re.compile(r"[^a-z0-9\-]+")


def is_project_dir(path: str | Path | None) -> bool:
    """Devuelve True si ``path`` es una carpeta con el manifiesto de proyecto."""
    if not path:
        return False
    p = Path(path).expanduser()
    return p.is_dir() and (p / PROJECT_FILE).is_file()


def find_project_root(start_path: str | Path | None) -> Path | None:
    """Busca hacia arriba la carpeta del proyecto que contiene ``PROJECT_FILE``."""
    if not start_path:
        return None
    p = Path(start_path).expanduser().resolve()
    cur = p if p.is_dir() else p.parent
    for candidate in (cur, *cur.parents):
        if (candidate / PROJECT_FILE).is_file():
            return candidate
    return None


def next_available_path(target: Path) -> Path:
    """Evita sobrescrituras agregando sufijos ``_2``, ``_3``, ... si ya existe."""
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    parent = target.parent
    idx = 2
    while True:
        cand = parent / f"{stem}_{idx}{suffix}"
        if not cand.exists():
            return cand
        idx += 1


def _normalize_ext(kind: str, ext: str) -> str:
    if kind == "tablas":
        return TABLE_EXT
    raw = str(ext or ".pdf").strip().lower()
    if raw and not raw.startswith("."):
        raw = f".{raw}"
    if raw not in FIGURE_EXTS:
        raise ValueError(f"Extensión de figura no soportada: {raw!r}. Usa {', '.join(FIGURE_EXTS)}.")
    return raw


def _strip_known_suffix(name: str) -> str:
    raw = str(name or "").strip()
    if not raw:
        return ""
    p = Path(raw)
    if p.suffix.lower() in _KNOWN_STRIP_EXTS:
        return p.stem
    return raw


def resolve_asset_path(
    project_dir: str | Path,
    kind: str,
    name: str,
    ext: str = ".pdf",
    *,
    overwrite: bool = False,
) -> Path:
    """Resuelve la ruta destino dentro de ``<proyecto>/figuras`` o ``tablas``."""
    if kind not in ASSET_KINDS:
        raise ValueError(f"Carpeta de recurso inválida: {kind!r}. Esperaba {ASSET_KINDS}.")
    proj = Path(project_dir).expanduser().resolve()
    norm_ext = _normalize_ext(kind, ext)
    fallback = "figura" if kind == "figuras" else "tabla"
    stem = slugify(_strip_known_suffix(name), fallback)
    target = proj / kind / f"{stem}{norm_ext}"
    return target if overwrite else next_available_path(target)


def latex_relpath(project_dir: str | Path, asset_path: str | Path) -> str:
    """Ruta relativa con barras ``/`` para usar en ``\\includegraphics`` o ``\\input``."""
    proj = Path(project_dir).expanduser().resolve()
    asset = Path(asset_path).expanduser().resolve()
    rel = asset.relative_to(proj)
    return PurePosixPath(*rel.parts).as_posix()


def slugify_label(prefix: str, text: str, fallback: str = "item") -> str:
    """Construye una etiqueta LaTeX segura del tipo ``fig:mi-grafica``."""
    body = slugify(text, fallback).replace("_", "-")
    body = _LABEL_SAFE_RE.sub("-", body).strip("-") or fallback
    clean_prefix = str(prefix or "").strip().rstrip(":")
    return f"{clean_prefix}:{body}" if clean_prefix else body


def _clean_tex_rel(rel_path: str) -> str:
    cleaned = str(rel_path or "").strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _format_source_note(source_note: str) -> str:
    clean = " ".join(str(source_note or "").splitlines()).strip()
    if not clean:
        return ""
    return f"  \\par\\smallskip\\footnotesize\\textit{{Fuente: {escape_latex_preserving_math(clean)}}}"


def build_figure_tex(
    rel_path: str,
    *,
    caption: str = "",
    label: str | None = "",
    width: str = r"0.85\linewidth",
    placement: str = "htbp",
    source_note: str = "",
) -> str:
    """Genera un bloque ``figure`` con ``\\caption`` antes de ``\\label``."""
    posix = _clean_tex_rel(rel_path)
    if not posix:
        raise ValueError("rel_path no puede estar vacío.")
    width_str = str(width or r"0.85\linewidth").strip()
    place_str = str(placement or "htbp").strip().strip("[]")
    cap_clean = " ".join(str(caption or "").splitlines()).strip()

    resolved_label = ""
    if label is not None:
        raw_lbl = str(label).strip()
        if raw_lbl:
            resolved_label = raw_lbl if ":" in raw_lbl else slugify_label("fig", raw_lbl, "figura")
        else:
            resolved_label = slugify_label("fig", Path(posix).stem, "figura")

    lines = [
        f"\\begin{{figure}}[{place_str}]" if place_str else "\\begin{figure}",
        "  \\centering",
        f"  \\includegraphics[width={width_str}]{{{posix}}}",
    ]
    if cap_clean:
        lines.append(f"  \\caption{{{escape_latex_preserving_math(cap_clean)}}}")
    else:
        lines.append("  \\caption{Descripción de la figura}")
    if resolved_label:
        lines.append(f"  \\label{{{resolved_label}}}")
    src_line = _format_source_note(source_note)
    if src_line:
        lines.append(src_line)
    lines.append("\\end{figure}")
    return "\n".join(lines)


def build_figure_tex_for_project(
    project_dir: str | Path,
    asset_path: str | Path,
    *,
    caption: str = "",
    label: str | None = "",
    width: str = r"0.85\linewidth",
    placement: str = "htbp",
    source_note: str = "",
) -> str:
    """Atajo que calcula la ruta relativa al proyecto y arma el bloque ``figure``."""
    rel = latex_relpath(project_dir, asset_path)
    return build_figure_tex(
        rel,
        caption=caption,
        label=label,
        width=width,
        placement=placement,
        source_note=source_note,
    )


def _detect_delimiter(sample: str) -> str:
    counts = {d: sample.count(d) for d in ("\t", ";", ",")}
    best = max(counts, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def parse_delimited_table(raw: str, delimiter: str | None = None) -> list[list[str]]:
    """Convierte texto CSV/TSV en una matriz de celdas de texto."""
    lines = [ln for ln in str(raw or "").splitlines() if ln.strip()]
    if not lines:
        return []
    delim = delimiter if delimiter is not None else _detect_delimiter("\n".join(lines[:5]))
    reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=delim)
    return [[cell.strip() for cell in row] for row in reader if any(c.strip() for c in row)]


def _infer_alignments(rows: Sequence[Sequence[str]], has_header: bool) -> str:
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    data_rows = rows[1:] if has_header and len(rows) > 1 else rows
    aligns: list[str] = []
    for col in range(ncols):
        vals = [r[col].strip() for r in data_rows if col < len(r) and r[col].strip()]
        if vals and all(_NUMERIC_CELL_RE.match(v) for v in vals):
            aligns.append("r")
        else:
            aligns.append("l")
    return "".join(aligns)


def rows_to_tabular(
    rows: Sequence[Sequence[Any]],
    *,
    has_header: bool = True,
    booktabs: bool = True,
    alignments: str | None = None,
) -> str:
    """Construye un entorno ``tabular`` desde una lista de filas."""
    norm_rows = [[str(c if c is not None else "").strip() for c in r] for r in rows if r]
    if not norm_rows:
        raise ValueError("No hay filas para construir la tabla.")
    ncols = max(len(r) for r in norm_rows)
    padded = [r + [""] * (ncols - len(r)) for r in norm_rows]
    col_spec = (alignments or _infer_alignments(padded, has_header)).strip()
    if not col_spec:
        col_spec = "l" * ncols

    def _fmt_row(cells: Sequence[str], *, bold: bool = False) -> str:
        escaped = []
        for c in cells:
            txt = escape_latex_preserving_math(c)
            escaped.append(f"\\textbf{{{txt}}}" if bold and txt else txt)
        return "  " + " & ".join(escaped) + r" \\"

    lines = [f"\\begin{{tabular}}{{{col_spec}}}"]
    lines.append("  \\toprule" if booktabs else "  \\hline")
    if has_header:
        lines.append(_fmt_row(padded[0], bold=True))
        lines.append("  \\midrule" if booktabs else "  \\hline")
        body_rows = padded[1:]
    else:
        body_rows = padded
    for r in body_rows:
        lines.append(_fmt_row(r))
    lines.append("  \\bottomrule" if booktabs else "  \\hline")
    lines.append("\\end{tabular}")
    return "\n".join(lines)


def build_table_tex(
    body: str,
    *,
    caption: str = "",
    label: str | None = "",
    placement: str = "htbp",
    source_note: str = "",
    size_cmd: str = r"\small",
    booktabs: bool = True,
    has_header: bool = True,
) -> str:
    """Envuelve un ``tabular`` (o convierte CSV/TSV) en un entorno ``table``."""
    raw = str(body or "").strip()
    if not raw:
        raise ValueError("El contenido de la tabla está vacío.")

    # Si ya es un entorno table completo o longtable, no volver a envolver
    if re.search(r"\\begin\{(?:table\*?|longtable)\}", raw):
        return raw

    if re.search(r"\\begin\{(?:tabular\*?|tabularx)\}", raw):
        inner = raw
    else:
        rows = parse_delimited_table(raw)
        inner = rows_to_tabular(rows, has_header=has_header, booktabs=booktabs)

    place_str = str(placement or "htbp").strip().strip("[]")
    cap_clean = " ".join(str(caption or "").splitlines()).strip()

    resolved_label = ""
    if label is not None:
        raw_lbl = str(label).strip()
        if raw_lbl:
            resolved_label = raw_lbl if ":" in raw_lbl else slugify_label("tab", raw_lbl, "tabla")
        elif cap_clean:
            resolved_label = slugify_label("tab", cap_clean, "tabla")

    lines = [
        f"\\begin{{table}}[{place_str}]" if place_str else "\\begin{table}",
        "  \\centering",
    ]
    if size_cmd and str(size_cmd).strip():
        lines.append(f"  {str(size_cmd).strip()}")
    if cap_clean:
        lines.append(f"  \\caption{{{escape_latex_preserving_math(cap_clean)}}}")
    else:
        lines.append("  \\caption{Título de la tabla}")
    if resolved_label:
        lines.append(f"  \\label{{{resolved_label}}}")
    for ln in inner.splitlines():
        lines.append(f"  {ln}" if ln.strip() else "")
    src_line = _format_source_note(source_note)
    if src_line:
        lines.append(src_line)
    lines.append("\\end{table}")
    return "\n".join(lines)


def save_table_asset(
    project_dir: str | Path,
    name: str,
    body: str,
    *,
    caption: str = "",
    label: str | None = "",
    placement: str = "htbp",
    source_note: str = "",
    size_cmd: str = r"\small",
    booktabs: bool = True,
    has_header: bool = True,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Guarda la tabla en ``<proyecto>/tablas/<slug>.tex`` y devuelve el ``\\input``."""
    fallback_label = label
    if label == "" and not str(caption or "").strip():
        fallback_label = slugify_label("tab", _strip_known_suffix(name), "tabla")

    tex = build_table_tex(
        body,
        caption=caption,
        label=fallback_label,
        placement=placement,
        source_note=source_note,
        size_cmd=size_cmd,
        booktabs=booktabs,
        has_header=has_header,
    )
    target = resolve_asset_path(project_dir, "tablas", name, TABLE_EXT, overwrite=overwrite)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(tex + "\n", encoding="utf-8")
    rel = latex_relpath(project_dir, target)
    return {
        "path": target,
        "rel_path": rel,
        "input_tex": f"\\input{{{rel}}}",
        "content": tex,
    }
