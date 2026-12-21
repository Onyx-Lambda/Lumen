"""Generación pura de reportes de lectura y citas en LaTeX para Lumen.

No depende de Qt ni de PyMuPDF, así que se puede probar con pytest.
"""
from __future__ import annotations

from datetime import date
import re
from typing import Iterable, Mapping

from lumen_core import format_bibtex, make_bibkey, split_authors, split_math

TEMPLATES: dict[str, str] = {
    "reporte": "Reporte de lectura",
    "resena": "Reseña crítica",
    "ficha": "Ficha de artículo / libro",
}

_KIND_LABELS = {
    "highlight": "Resaltado",
    "underline": "Subrayado",
    "strike": "Tachado",
}

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_SPECIALS_RE = re.compile(r"([\\&%$#_{}~^])")


def escape_latex(text: str) -> str:
    """Escapa caracteres especiales de LaTeX en una sola pasada."""
    return _LATEX_SPECIALS_RE.sub(lambda m: _LATEX_ESCAPES[m.group(1)], text or "")


def escape_latex_preserving_math(text: str) -> str:
    """Escapa texto normal conservando fórmulas $...$ y $$...$$ de las notas."""
    out: list[str] = []
    for kind, content in split_math(text or ""):
        if kind == "text":
            out.append(escape_latex(content.replace("\\$", "$")))
        elif kind == "inline":
            out.append(f"${content.strip()}$")
        else:
            out.append(f"\n\\[\n{content.strip()}\n\\]\n")
    return "".join(out)


def safe_bibkey(book: Mapping[str, object]) -> str:
    existing = str(book.get("bibkey") or "").strip()
    if existing:
        return existing
    return make_bibkey(
        str(book.get("author") or ""),
        str(book.get("year") or ""),
        str(book.get("title") or ""),
    )


def format_annotation_tex(
    text: str,
    note: str = "",
    *,
    bibkey: str = "",
    page: int | None = None,
    kind: str = "highlight",
) -> str:
    """Convierte una anotación de Lumen en un bloque LaTeX listo para insertar."""
    parts: list[str] = []
    body = (text or "").strip()
    note_clean = (note or "").strip()

    cite = ""
    if bibkey:
        cite = f" \\cite[p.~{page}]{{{bibkey}}}" if page and page > 0 else f" \\cite{{{bibkey}}}"

    label = _KIND_LABELS.get(kind, "Nota")
    if body:
        quoted = escape_latex_preserving_math(body)
        parts.append(
            f"% [{label}]\n"
            "\\begin{quote}\n"
            f"«{quoted}»{cite}\n"
            "\\end{quote}"
        )
    elif cite:
        parts.append(f"% [{label}]{cite}")

    if note_clean:
        note_tex = escape_latex_preserving_math(note_clean)
        parts.append(f"\\noindent\\textbf{{Nota:}} {note_tex}")

    return "\n".join(parts)


def _format_reference_item(book: Mapping[str, object], key: str) -> str:
    authors = ", ".join(split_authors(str(book.get("author") or ""))) or "Autor s/d"
    year = str(book.get("year") or "").strip() or "s.f."
    title = str(book.get("title") or "").strip() or "Sin título"
    venue = str(book.get("venue") or "").strip()
    ident = str(book.get("identifier") or "").strip()

    chunks = [
        f"{escape_latex(authors)} ({escape_latex(year)}).",
        f"\\textit{{{escape_latex(title)}}}.",
    ]
    if venue:
        chunks.append(f"{escape_latex(venue)}.")
    if ident:
        chunks.append(f"\\texttt{{{escape_latex(ident)}}}.")
    return f"\\bibitem{{{key}}} " + " ".join(chunks)


def _sections_for(template: str, anns_block: str) -> str:
    if template == "resena":
        return (
            "\\section{Contexto y tesis del autor}\n"
            "% Describe brevemente el problema y la postura central de la obra.\n\n"
            "\\section{Desarrollo argumentativo}\n"
            "% Resume los ejes principales del texto.\n\n"
            "\\section{Citas y apuntes de lectura}\n"
            f"{anns_block}\n\n"
            "\\section{Valoración crítica}\n"
            "% Fortalezas, límites, supuestos y diálogo con otras lecturas del curso.\n\n"
            "\\section{Conclusión}\n"
            "% Síntesis final e interrogantes abiertos.\n"
        )
    if template == "ficha":
        return (
            "\\section{Idea central}\n"
            "% En una o dos frases, ¿qué sostiene el documento?\n\n"
            "\\section{Conceptos clave y metodología}\n"
            "\\begin{itemize}\n"
            "  \\item Concepto 1:\n"
            "  \\item Concepto 2:\n"
            "\\end{itemize}\n\n"
            "\\section{Resultados o aportes principales}\n"
            "% Hallazgos relevantes, teoremas, datos o argumentos.\n\n"
            "\\section{Citas recuperadas}\n"
            f"{anns_block}\n\n"
            "\\section{Utilidad para el trabajo actual}\n"
            "% Cómo conectarás esta fuente con tu investigación o clase.\n"
        )
    return (
        "\\section{Ideas principales}\n"
        "% Resume en tus palabras los puntos centrales de la lectura.\n\n"
        "\\section{Citas y anotaciones seleccionadas}\n"
        f"{anns_block}\n\n"
        "\\section{Análisis y preguntas}\n"
        "% Dudas, conexiones con otros temas o ideas por verificar.\n\n"
        "\\section{Síntesis}\n"
        "% Conclusión breve.\n"
    )


def build_report_tex(
    book: Mapping[str, object],
    annotations: Iterable[Mapping[str, object]] = (),
    *,
    template: str = "reporte",
    student_name: str = "",
    report_date: date | None = None,
) -> str:
    """Construye un documento LaTeX completo a partir de un libro y sus anotaciones."""
    tpl = template if template in TEMPLATES else "reporte"
    key = safe_bibkey(book)
    title = str(book.get("title") or "").strip() or "Documento sin título"
    authors = ", ".join(split_authors(str(book.get("author") or ""))) or "Autor s/d"
    year = str(book.get("year") or "").strip()
    subject = str(book.get("subject") or "").strip()
    semester = str(book.get("semester") or "").strip()
    tags = str(book.get("tags") or "").strip()
    today_str = (report_date or date.today()).isoformat()

    ann_blocks: list[str] = []
    for ann in annotations:
        page_raw = ann.get("page")
        page = int(page_raw) if isinstance(page_raw, int) and page_raw > 0 else None
        block = format_annotation_tex(
            str(ann.get("text") or ""),
            str(ann.get("note") or ""),
            bibkey=key,
            page=page,
            kind=str(ann.get("kind") or "highlight"),
        )
        if block:
            ann_blocks.append(block)

    anns_section = (
        "\n\n".join(ann_blocks)
        if ann_blocks
        else "% Sin anotaciones aún. Usa «Enviar al editor» desde el PDF para añadir citas."
    )

    meta_rows = [
        f"\\textbf{{Obra:}} & {escape_latex(title)}" + (f" ({escape_latex(year)})" if year else "") + r" \\",
        f"\\textbf{{Autor(es):}} & {escape_latex(authors)} \\\\",
        f"\\textbf{{Clave de cita:}} & \\texttt{{{escape_latex(key)}}} \\\\",
    ]
    if subject:
        meta_rows.append(f"\\textbf{{Materia:}} & {escape_latex(subject)} \\\\")
    if semester:
        meta_rows.append(f"\\textbf{{Periodo:}} & {escape_latex(semester)} \\\\")
    if tags:
        meta_rows.append(f"\\textbf{{Etiquetas:}} & {escape_latex(tags)} \\\\")

    bibtex_entry = format_bibtex(
        title=title,
        author=str(book.get("author") or ""),
        year=year,
        identifier=str(book.get("identifier") or ""),
        bibkey=key,
        venue=str(book.get("venue") or ""),
    )
    bibtex_commented = "\n".join(f"% {line}" for line in bibtex_entry.splitlines())

    doc_title = f"{TEMPLATES[tpl]}: {escape_latex(title)}"
    doc_author = escape_latex(student_name) if student_name else "% Tu nombre"

    return (
        "\\documentclass[11pt,letterpaper]{article}\n"
        "\\usepackage{iftex}\n"
        "\\ifPDFTeX\n"
        "  \\usepackage[utf8]{inputenc}\n"
        "  \\usepackage[T1]{fontenc}\n"
        "\\fi\n"
        "\\usepackage[spanish,es-tabla]{babel}\n"
        "\\usepackage[margin=2.5cm]{geometry}\n"
        "\\usepackage{amsmath,amssymb}\n"
        "\\usepackage[hidelinks]{hyperref}\n\n"
        f"\\title{{{doc_title}}}\n"
        f"\\author{{{doc_author}}}\n"
        f"\\date{{{today_str}}}\n\n"
        "\\begin{document}\n"
        "\\maketitle\n\n"
        "\\noindent\n"
        "\\begin{tabular}{@{}lp{0.76\\textwidth}@{}}\n"
        + "\n".join(meta_rows)
        + "\n\\end{tabular}\n\n"
        "\\vspace{0.8em}\n\n"
        + _sections_for(tpl, anns_section)
        + "\n\\begin{thebibliography}{9}\n"
        + _format_reference_item(book, key)
        + "\n\\end{thebibliography}\n\n"
        "\\end{document}\n\n"
        "% Entrada BibTeX lista para tu archivo .bib:\n"
        + bibtex_commented
        + "\n"
    )
