"""Utilidades puras de búsqueda de fuentes y formateo de citas LaTeX para Lumen.

No depende de Qt ni de PyMuPDF, por lo que se puede probar directamente con unittest.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence
import unicodedata

from reportes import escape_latex_preserving_math, safe_bibkey

CITE_MODES: dict[str, str] = {
    "paren": "Paréntesis",
    "narrative": "Narrativa",
    "plain": "Simple (\\cite)",
}

_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_SINGLE_NL_RE = re.compile(r"(?<!\n)\n(?!\n)")
_WHITESPACE_KEY_RE = re.compile(r"\s+")


def _row_to_dict(row: Any) -> dict[str, Any]:
    if isinstance(row, dict):
        return dict(row)
    return dict(row)


def normalize_search_text(text: str) -> str:
    """Normaliza texto a minúsculas sin diacríticos para búsquedas tolerantes."""
    norm = unicodedata.normalize("NFKD", str(text or ""))
    no_marks = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return _SPACE_RE.sub(" ", no_marks.lower()).strip()


def resolve_bibkey(
    book: Mapping[str, Any],
    project_bibkeys: Mapping[str, str] | None = None,
) -> tuple[str, bool]:
    """Devuelve ``(bibkey, synced)`` priorizando la clave congelada del proyecto.

    ``synced`` es ``True`` cuando la ruta del documento ya existe en ``project_bibkeys``
    (es decir, ya está registrada en ``referencias.bib`` del proyecto activo).
    """
    path = str(book.get("path") or "").strip()
    if project_bibkeys and path and path in project_bibkeys:
        frozen = _WHITESPACE_KEY_RE.sub("", str(project_bibkeys[path] or ""))
        if frozen:
            return frozen, True
    fallback = _WHITESPACE_KEY_RE.sub("", str(safe_bibkey(book) or ""))
    return fallback or "sinclave", False


def default_cite_mode(citation_style: str = "apa") -> str:
    """Modo de cita predeterminado según el estilo bibliográfico del proyecto."""
    return "plain" if str(citation_style or "").lower() == "ieee" else "paren"


def _parse_page(page: int | str | None) -> str:
    if page is None or isinstance(page, bool):
        return ""
    if isinstance(page, int):
        return str(page) if page > 0 else ""
    cleaned = str(page).strip()
    if not cleaned:
        return ""
    if cleaned.isdigit():
        return cleaned if int(cleaned) > 0 else ""
    return cleaned


def format_cite_command(
    keys: str | Sequence[str],
    *,
    mode: str = "paren",
    bib_backend: str = "bibtex",
    citation_style: str = "apa",
    page: int | str | None = None,
) -> str:
    """Construye un comando de cita LaTeX compatible con el proyecto activo."""
    if isinstance(keys, str):
        raw_keys = [k.strip() for k in keys.split(",")]
    else:
        raw_keys = [str(k).strip() for k in keys]
    clean_keys = [_WHITESPACE_KEY_RE.sub("", k) for k in raw_keys if k and k.strip()]
    if not clean_keys:
        return ""

    effective_mode = mode if mode in CITE_MODES else default_cite_mode(citation_style)
    backend = str(bib_backend or "bibtex").lower()

    if backend == "biber":
        cmd_map = {"paren": "parencite", "narrative": "textcite", "plain": "cite"}
    else:
        cmd_map = {"paren": "citep", "narrative": "citet", "plain": "cite"}
        if str(citation_style or "").lower() == "ieee":
            cmd_map["paren"] = "cite"

    cmd = cmd_map[effective_mode]
    key_list = ",".join(clean_keys)
    page_str = _parse_page(page)
    if page_str:
        if backend == "biber":
            return f"\\{cmd}[{page_str}]{{{key_list}}}"
        prefix = "pp.~" if "-" in page_str or "–" in page_str else "p.~"
        return f"\\{cmd}[{prefix}{page_str}]{{{key_list}}}"
    return f"\\{cmd}{{{key_list}}}"


def clean_quote_text(text: str) -> str:
    """Limpia saltos de línea sueltos típicos de texto copiado de un PDF."""
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""
    raw = _MULTI_NL_RE.sub("\n\n", raw)
    raw = _SINGLE_NL_RE.sub(" ", raw)
    paragraphs = [_SPACE_RE.sub(" ", p).strip() for p in raw.split("\n\n")]
    return "\n\n".join(p for p in paragraphs if p)


def format_quote_snippet(
    text: str,
    *,
    bibkey: str,
    note: str = "",
    page: int | str | None = None,
    bib_backend: str = "bibtex",
    citation_style: str = "apa",
    mode: str = "paren",
    include_note_comment: bool = True,
) -> str:
    """Formatea un subrayado/nota como bloque ``quote`` estándar de LaTeX."""
    cite = format_cite_command(
        bibkey,
        mode="plain" if mode == "narrative" else mode,
        bib_backend=bib_backend,
        citation_style=citation_style,
        page=page,
    )
    cleaned = clean_quote_text(text)
    note_clean = _SPACE_RE.sub(" ", str(note or "").replace("\r", " ").replace("\n", " ")).strip()

    lines: list[str] = []
    if cleaned:
        escaped_text = escape_latex_preserving_math(cleaned)
        lines.append("\\begin{quote}")
        lines.append(escaped_text)
        if cite:
            lines.append(f"\\hfill {cite}")
        lines.append("\\end{quote}")
    elif note_clean:
        escaped_note = escape_latex_preserving_math(note_clean)
        lines.append(f"{escaped_note} {cite}".strip() if cite else escaped_note)
        return "\n".join(lines)
    elif cite:
        return cite
    else:
        return ""

    if include_note_comment and note_clean:
        lines.append(f"% Nota: {note_clean}")
    return "\n".join(lines)


def filter_sources_and_annotations(
    books: Iterable[Any],
    anns_by_path: Mapping[str, Sequence[Any]],
    query: str,
    *,
    project_bibkeys: Mapping[str, str] | None = None,
    search_annotations: bool = True,
) -> list[dict[str, Any]]:
    """Filtra fuentes (y sus anotaciones) por texto libre sin acentos ni mayúsculas."""
    q_norm = normalize_search_text(query)
    terms = [t for t in q_norm.split(" ") if t]
    results: list[dict[str, Any]] = []

    for row in books:
        book = _row_to_dict(row)
        path = str(book.get("path") or "").strip()
        if not path:
            continue
        bibkey, synced = resolve_bibkey(book, project_bibkeys)
        all_anns = [_row_to_dict(a) for a in anns_by_path.get(path, ())]

        if not terms:
            results.append({
                "book": book,
                "path": path,
                "bibkey": bibkey,
                "synced": synced,
                "annotations": all_anns,
                "matched_in_anns": False,
            })
            continue

        meta_hay = normalize_search_text(
            " ".join(
                str(book.get(k) or "")
                for k in ("title", "author", "year", "subject", "semester", "tags", "venue")
            )
            + f" {bibkey}"
        )
        meta_hit = all(term in meta_hay for term in terms)

        ann_hits: list[dict[str, Any]] = []
        if search_annotations:
            for ann in all_anns:
                ann_hay = normalize_search_text(
                    f"{ann.get('text') or ''} {ann.get('note') or ''} {ann.get('page') or ''}"
                )
                combined = f"{meta_hay} {ann_hay}"
                if all(term in combined for term in terms):
                    ann_hits.append(ann)

        if meta_hit:
            results.append({
                "book": book,
                "path": path,
                "bibkey": bibkey,
                "synced": synced,
                "annotations": all_anns,
                "matched_in_anns": False,
            })
        elif ann_hits:
            results.append({
                "book": book,
                "path": path,
                "bibkey": bibkey,
                "synced": synced,
                "annotations": ann_hits,
                "matched_in_anns": True,
            })

    return results
