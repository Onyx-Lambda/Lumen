#!/usr/bin/env python3
"""Pipeline puro de limpieza de texto plano / PDF extraído hacia LaTeX (.tex)."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
import math
from pathlib import Path
import re
import shutil
import sys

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
_LATEX_RE = re.compile(r"[\\&%$#_{}~^]")

_SENTENCE_END_CHARS = ".?!…:»”\""
_LIST_START_RE = re.compile(r"^(?:[-*•]\s+|\d+[.)]\s+)")
_NUM_TOKEN = "\x00NUM\x00"

# estilo -> (apertura, cierre, cierre_de_respaldo_si_depth_0, usa_llaves)
_QUOTE_DELIMS: dict[str, tuple[str, str, str, bool]] = {
    "comillas": (r"\comillas{", "}", "''", True),
    "enquote": (r"\enquote{", "}", "''", True),
    "guillemets": ("«", "»", "»", False),
    "latex": ("``", "''", "''", False),
}
QUOTE_STYLES = tuple(_QUOTE_DELIMS.keys())


def _normalize_newlines(texto: str) -> str:
    return texto.replace("\r\n", "\n").replace("\r", "\n")


def escapar_latex(texto: str) -> str:
    """Escapa caracteres especiales de LaTeX en una sola pasada (sin doble escape)."""
    return _LATEX_RE.sub(lambda m: _LATEX_ESCAPES[m.group(0)], texto)


def compilar_patron_header(
    patron: str | re.Pattern[str] | None,
) -> re.Pattern[str] | None:
    """Compila un regex opcional para encabezados/pies; lanza ValueError si es inválido."""
    if patron is None:
        return None
    if isinstance(patron, re.Pattern):
        return patron
    limpio = patron.strip()
    if not limpio:
        return None
    try:
        return re.compile(limpio)
    except re.error as exc:
        raise ValueError(f"Expresión regular de encabezado inválida: {exc}") from exc


def eliminar_headers(
    texto: str,
    patron: str | re.Pattern[str] | None = None,
) -> tuple[str, list[tuple[int, str]]]:
    """Elimina líneas que coinciden con `patron` (antes del reflow de párrafos)."""
    regex = compilar_patron_header(patron)
    if regex is None:
        return texto, []
    lineas = texto.splitlines(keepends=True)
    limpias: list[str] = []
    eliminadas: list[tuple[int, str]] = []
    for num, linea in enumerate(lineas, start=1):
        sin_salto = linea.rstrip("\r\n")
        if regex.match(sin_salto):
            eliminadas.append((num, sin_salto.strip()))
        else:
            limpias.append(linea)
    return "".join(limpias), eliminadas


def _normalize_edge_line(linea: str) -> str:
    colapsada = re.sub(r"\s+", " ", linea.strip())
    if not colapsada:
        return ""
    return re.sub(r"\d+", _NUM_TOKEN, colapsada)


def strip_repeated_edge_lines(
    pages: Sequence[str],
    *,
    edge_lines: int = 2,
    min_ratio: float = 0.5,
    min_pages: int = 4,
    max_header_len: int = 160,
) -> tuple[list[str], list[tuple[int, str]]]:
    """Detecta y elimina encabezados/pies repetidos solo en los bordes de cada página."""
    total = len(pages)
    if total < min_pages or edge_lines <= 0:
        return [_normalize_newlines(p) for p in pages], []

    norm_pages: list[list[str]] = []
    counts: dict[tuple[str, int, str], int] = {}

    for raw_page in pages:
        lines = _normalize_newlines(raw_page).splitlines()
        norm_pages.append(lines)
        non_empty = [idx for idx, ln in enumerate(lines) if ln.strip()]
        if not non_empty:
            continue
        seen: set[tuple[str, int, str]] = set()
        for pos, idx in enumerate(non_empty[:edge_lines]):
            sig = _normalize_edge_line(lines[idx])
            if sig and len(sig) <= max_header_len:
                seen.add(("top", pos, sig))
        for pos, idx in enumerate(reversed(non_empty[-edge_lines:])):
            sig = _normalize_edge_line(lines[idx])
            if sig and len(sig) <= max_header_len:
                seen.add(("bottom", pos, sig))
        for key in seen:
            counts[key] = counts.get(key, 0) + 1

    needed = max(min_pages, math.ceil(total * min_ratio))
    repeated = {key for key, cnt in counts.items() if cnt >= needed}
    if not repeated:
        return ["\n".join(lines) for lines in norm_pages], []

    cleaned_pages: list[str] = []
    eliminadas: list[tuple[int, str]] = []
    for page_num, lines in enumerate(norm_pages, start=1):
        non_empty = [idx for idx, ln in enumerate(lines) if ln.strip()]
        top_pos = {idx: pos for pos, idx in enumerate(non_empty[:edge_lines])}
        bottom_pos = {idx: pos for pos, idx in enumerate(reversed(non_empty[-edge_lines:]))}
        kept: list[str] = []
        for idx, ln in enumerate(lines):
            sig = _normalize_edge_line(ln)
            drop = (
                (idx in top_pos and ("top", top_pos[idx], sig) in repeated)
                or (idx in bottom_pos and ("bottom", bottom_pos[idx], sig) in repeated)
            )
            if drop:
                eliminadas.append((page_num, ln.strip()))
            else:
                kept.append(ln)
        cleaned_pages.append("\n".join(kept))

    return cleaned_pages, eliminadas


def _starts_new_turn(prev_line: str, next_line: str) -> bool:
    """Heurística para no fusionar turnos de diálogo ni elementos de lista en reflow."""
    if _LIST_START_RE.match(next_line):
        return True
    if next_line.startswith(("—", "–", "―")):
        rest = next_line[1:].lstrip()
        if (prev_line and prev_line[-1] in _SENTENCE_END_CHARS) or (
            bool(rest) and (rest[0].isupper() or rest[0] in "¿¡")
        ):
            return True
        return False
    if (
        next_line.startswith(('"', "“", "«"))
        and prev_line
        and prev_line[-1] in _SENTENCE_END_CHARS
    ):
        return True
    return False


def reflow_pdf(texto: str, *, preserve_hyphens: bool = False) -> str:
    """Une líneas partidas por ancho de página conservando diálogos y listas.

    Con preserve_hyphens=False se eliminan guiones de fin de línea cuando la
    continuación empieza en minúscula (si necesitas conservar todas las palabras
    compuestas en textos técnicos, usa preserve_hyphens=True). El guion blando
    (U+00AD) siempre se elimina al unir.
    """
    bloques = re.split(r"\n\s*\n", _normalize_newlines(texto))
    salida: list[str] = []
    for bloque in bloques:
        lineas = [ln.strip() for ln in bloque.splitlines() if ln.strip()]
        if not lineas:
            continue
        unido = lineas[0]
        for linea in lineas[1:]:
            if _starts_new_turn(unido, linea):
                salida.append(unido.replace("\u00ad", ""))
                unido = linea
            elif unido.endswith("\u00ad"):
                unido = unido[:-1] + linea
            elif (
                unido.endswith("-")
                and len(unido) > 1
                and unido[-2].isalpha()
                and not preserve_hyphens
                and linea[0].islower()
            ):
                unido = unido[:-1] + linea
            elif unido.endswith("-") and len(unido) > 1 and unido[-2].isalpha():
                unido += linea
            else:
                unido += " " + linea
        salida.append(unido.replace("\u00ad", ""))
    return "\n\n".join(salida) + "\n" if salida else ""


def clasificar_comilla(texto: str, i: int) -> str:
    """Clasifica una comilla recta ASCII en el texto original (sin escapar)."""
    ant = texto[i - 1] if i > 0 else "\n"
    sig = texto[i + 1] if i + 1 < len(texto) else "\n"
    if ant in "\n\r\t":
        return "abre"
    if sig in "\n\r.,;:?!)]}»”":
        return "cierra"
    if ant in "¿¡([{—–―«-":
        return "abre"
    if ant.isalnum() or ant in ")]}»”":
        return "cierra"
    if ant in ".?!…":
        return "abre" if (sig.isalnum() or sig in "¿¡([{—–―") else "cierra"
    if ant == " ":
        if i >= 2:
            ant2 = texto[i - 2]
            if ant2 == "…" or (ant2 == "." and i >= 3 and texto[i - 3] == "."):
                if sig in " \n\r.,;:?!":
                    return "cierra"
        return "abre"
    if ant in ",;:":
        return "abre"
    return "abre"


def convertir_comillas(
    texto: str,
    *,
    quote_style: str = "comillas",
    escape: bool = False,
) -> tuple[str, list[tuple[int, str]], list[tuple[int, str, str]]]:
    """Convierte comillas rectas ASCII y (opcionalmente) escapa LaTeX en una sola pasada.

    Clasifica cada comilla sobre `texto` original para evitar falsos cierres
    cuando el texto previo contiene `\\`, `~` o `^`. En estilos con llaves
    (`comillas`, `enquote`) evita emitir `}` huérfanas y cierra aperturas
    pendientes al final para conservar sintaxis LaTeX válida.
    """
    if quote_style not in _QUOTE_DELIMS:
        opciones = ", ".join(QUOTE_STYLES)
        raise ValueError(f"Estilo de comillas inválido: {quote_style!r}. Usa: {opciones}.")
    abre_tok, cierra_tok, fallback_cierra, brace_based = _QUOTE_DELIMS[quote_style]

    out: list[str] = []
    eventos: list[tuple[int, str]] = []
    anomalias: list[tuple[int, str, str]] = []
    depth = 0
    linea = 1
    chunk_start = 0

    def _flush(end: int) -> None:
        if end > chunk_start:
            seg = texto[chunk_start:end]
            out.append(escapar_latex(seg) if escape else seg)

    for i, c in enumerate(texto):
        if c == "\n":
            linea += 1
            continue
        if c != '"':
            continue
        _flush(i)
        chunk_start = i + 1
        k = clasificar_comilla(texto, i)
        ctx = texto[max(0, i - 25):i + 25].replace("\n", "\\n")
        if k == "abre":
            if depth > 0:
                anomalias.append((linea, "doble apertura", ctx))
            depth += 1
            out.append(abre_tok)
        else:
            if depth == 0:
                anomalias.append((linea, "cierre sin apertura", ctx))
                out.append(fallback_cierra)
            else:
                depth -= 1
                out.append(cierra_tok)
        eventos.append((i, k))

    _flush(len(texto))

    if depth > 0:
        anomalias.append(
            (linea, "apertura sin cierre", f"{depth} apertura(s) sin cerrar al final del texto")
        )
        if brace_based:
            joined = "".join(out).rstrip("\n")
            out = [joined + ("}" * depth)]
            if texto.endswith("\n"):
                out.append("\n")

    return "".join(out), eventos, anomalias


def separar_parrafos(texto: str) -> tuple[str, int]:
    """Inserta líneas en blanco antes de inicios de bloque (usar antes de escapar/comillas)."""
    lineas = texto.splitlines(keepends=True)
    resultado: list[str] = []
    saltos = 0
    for i, linea in enumerate(lineas):
        limpia = linea.lstrip()
        inicia_bloque = bool(limpia) and (
            limpia[0].isupper() or limpia[0] in "¿¡—–―\"“«"
        )
        if inicia_bloque and i > 0 and resultado and resultado[-1].strip() != "":
            resultado.append("\n")
            saltos += 1
        resultado.append(linea)
    return "".join(resultado), saltos


def limpiar_saltos(texto: str) -> str:
    texto = _normalize_newlines(texto)
    texto = re.sub(r"[ \t]+$", "", texto, flags=re.MULTILINE)
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    return texto.strip() + "\n" if texto.strip() else ""


def envolver_documento_latex(
    cuerpo: str,
    *,
    title: str = "",
    author: str = "",
    quote_style: str = "comillas",
    lang: str = "spanish",
) -> str:
    """Envuelve el cuerpo procesado en un documento .tex compilable (pdflatex/xelatex)."""
    if quote_style not in _QUOTE_DELIMS:
        opciones = ", ".join(QUOTE_STYLES)
        raise ValueError(f"Estilo de comillas inválido: {quote_style!r}. Usa: {opciones}.")
    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage{iftex}",
        r"\ifPDFTeX",
        r"  \usepackage[utf8]{inputenc}",
        r"  \usepackage[T1]{fontenc}",
        r"\fi",
    ]
    if lang:
        safe_lang = re.sub(r"[^a-zA-Z0-9-]", "", lang) or "spanish"
        lines.append(rf"\usepackage[{safe_lang}]{{babel}}")
    if quote_style == "comillas":
        lines.append(r"\newcommand{\comillas}[1]{«#1»}")
    elif quote_style == "enquote":
        lines.append(r"\usepackage{csquotes}")
    if title:
        lines.append(rf"\title{{{escapar_latex(title)}}}")
    if author:
        lines.append(rf"\author{{{escapar_latex(author)}}}")
    if title or author:
        lines.append(r"\date{}")
    lines.append(r"\begin{document}")
    if title or author:
        lines.append(r"\maketitle")
    body = cuerpo.strip()
    if body:
        lines.append(body)
    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


def _join_pages_for_reflow(pages: Sequence[str]) -> str:
    partes: list[str] = []
    for p in pages:
        limpio = p.strip("\n")
        if not limpio.strip():
            continue
        if not partes:
            partes.append(limpio)
            continue
        prev = partes[-1].rstrip()
        if prev and prev[-1] in _SENTENCE_END_CHARS:
            partes.append("\n\n" + limpio)
        else:
            partes.append("\n" + limpio)
    return "".join(partes)


def procesar(
    texto: str,
    *,
    patron_header: str | re.Pattern[str] | None = None,
    fuente_pdf: bool = False,
    preserve_hyphens: bool = False,
    quote_style: str = "comillas",
    split_paragraphs: bool = False,
    wrap_document: bool = False,
    title: str = "",
    author: str = "",
    lang: str = "spanish",
) -> tuple[str, dict]:
    """Ejecuta el pipeline completo de texto plano hacia LaTeX."""
    normalizado = _normalize_newlines(texto)
    # 1) Headers primero, antes de que reflow los fusione con un párrafo adyacente.
    limpio, headers_eliminados = eliminar_headers(normalizado, patron_header)
    # 2) Reflow opcional para texto recién extraído de PDF.
    if fuente_pdf:
        limpio = reflow_pdf(limpio, preserve_hyphens=preserve_hyphens)
    # 3) Separación opcional de párrafos antes de escapar y transformar comillas.
    saltos = 0
    if split_paragraphs:
        limpio, saltos = separar_parrafos(limpio)
    # 4) Clasificación de comillas sobre texto original + escape LaTeX en una pasada.
    limpio, eventos, anomalias = convertir_comillas(
        limpio, quote_style=quote_style, escape=True
    )
    # 5) Normalización final de saltos.
    limpio = limpiar_saltos(limpio)
    if wrap_document:
        limpio = envolver_documento_latex(
            limpio,
            title=title,
            author=author,
            quote_style=quote_style,
            lang=lang,
        )

    abren = sum(1 for _, k in eventos if k == "abre")
    cierran = len(eventos) - abren
    reporte = {
        "headers_eliminados": headers_eliminados,
        "headers_borde_paginas": [],
        "total_comillas": len(eventos),
        "comillas_abren": abren,
        "comillas_cierran": cierran,
        "balance_comillas": abren - cierran,
        "saltos_agregados": saltos,
        "anomalias": anomalias,
        "estilo_comillas": quote_style,
        "envuelto": wrap_document,
    }
    return limpio, reporte


def procesar_paginas(
    pages: Sequence[str],
    *,
    patron_header: str | re.Pattern[str] | None = None,
    strip_repeated_edges: bool = True,
    edge_lines: int = 2,
    min_ratio: float = 0.5,
    min_pages: int = 4,
    preserve_hyphens: bool = False,
    quote_style: str = "comillas",
    split_paragraphs: bool = False,
    wrap_document: bool = False,
    title: str = "",
    author: str = "",
    lang: str = "spanish",
) -> tuple[str, dict]:
    """Variante por páginas (pensada para extracción de PDF en worker de ArfeX)."""
    if strip_repeated_edges:
        cleaned_pages, borde_eliminados = strip_repeated_edge_lines(
            pages,
            edge_lines=edge_lines,
            min_ratio=min_ratio,
            min_pages=min_pages,
        )
    else:
        cleaned_pages = [_normalize_newlines(p) for p in pages]
        borde_eliminados = []

    combinado = _join_pages_for_reflow(cleaned_pages)
    salida, reporte = procesar(
        combinado,
        patron_header=patron_header,
        fuente_pdf=True,
        preserve_hyphens=preserve_hyphens,
        quote_style=quote_style,
        split_paragraphs=split_paragraphs,
        wrap_document=wrap_document,
        title=title,
        author=author,
        lang=lang,
    )
    reporte["headers_borde_paginas"] = borde_eliminados
    return salida, reporte


def format_report(reporte: dict) -> str:
    """Devuelve un resumen sobrio en texto plano (sin emojis) para UI y CLI."""
    def _count(val) -> int:
        if val is None:
            return 0
        if isinstance(val, int) and not isinstance(val, bool):
            return val
        return len(val)

    headers_regex = _count(reporte.get("headers_eliminados", ()))
    headers_borde = _count(reporte.get("headers_borde_paginas", ()))
    lines = [
        "Reporte de conversión a LaTeX",
        f"- Headers eliminados (regex): {headers_regex}",
        f"- Headers/pies repetidos (bordes de página): {headers_borde}",
        (
            f"- Comillas: {reporte['total_comillas']} "
            f"(aperturas: {reporte['comillas_abren']} | "
            f"cierres: {reporte['comillas_cierran']} | "
            f"balance: {reporte['balance_comillas']:+d})"
        ),
        f"- Saltos de párrafo agregados: {reporte['saltos_agregados']}",
        f"- Estilo de comillas: {reporte['estilo_comillas']}",
    ]
    anomalias = reporte.get("anomalias", ())
    if anomalias:
        lines.append(f"- Posibles desbalances de comillas ({len(anomalias)}), primeros 10:")
        for lin, tipo, ctx in anomalias[:10]:
            lines.append(f"  Línea {lin} ({tipo}): {ctx!r}")
    return "\n".join(lines)


def leer_texto_seguro(ruta: Path) -> tuple[str, str]:
    """Lee un archivo intentando UTF-8 (con o sin BOM), cp1252 y latin-1."""
    raw = ruta.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Limpia texto plano y genera contenido LaTeX (.tex)."
    )
    parser.add_argument("entrada", type=Path, help="Ruta al archivo de texto.")
    parser.add_argument("-o", "--output", type=Path, help="Ruta de salida opcional.")
    parser.add_argument(
        "--header-regex",
        default=None,
        help="Expresión regular para eliminar líneas de encabezado/pie.",
    )
    parser.add_argument(
        "--pdf",
        action="store_true",
        help="Aplica reflow de líneas cortadas por ancho de página.",
    )
    parser.add_argument(
        "--preserve-hyphens",
        action="store_true",
        help="Conserva guiones al final de línea al hacer reflow.",
    )
    parser.add_argument(
        "--split-paragraphs",
        action="store_true",
        help="Inserta líneas en blanco antes de inicios de bloque.",
    )
    parser.add_argument(
        "--quote-style",
        choices=QUOTE_STYLES,
        default="comillas",
        help="Estilo de salida para comillas rectas ASCII.",
    )
    parser.add_argument(
        "--wrap",
        action="store_true",
        help="Envuelve la salida en un documento LaTeX compilable.",
    )
    parser.add_argument("--title", default="", help="Título para --wrap.")
    parser.add_argument("--author", default="", help="Autor para --wrap.")
    parser.add_argument("--lang", default="spanish", help="Idioma babel para --wrap.")
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="No crear respaldo .bak junto al archivo de entrada.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    ruta: Path = args.entrada
    if not ruta.exists():
        print(f"No existe: {ruta}", file=sys.stderr)
        return 1

    ext = ".tex" if args.wrap else ".txt"
    salida = args.output or ruta.with_name(f"{ruta.stem}_procesado{ext}")

    if not args.no_backup:
        respaldo = ruta.with_name(ruta.name + ".bak")
        shutil.copy2(ruta, respaldo)
        print(f"Respaldo: {respaldo}")

    texto, encoding = leer_texto_seguro(ruta)
    try:
        resultado, reporte = procesar(
            texto,
            patron_header=args.header_regex,
            fuente_pdf=args.pdf,
            preserve_hyphens=args.preserve_hyphens,
            quote_style=args.quote_style,
            split_paragraphs=args.split_paragraphs,
            wrap_document=args.wrap,
            title=args.title,
            author=args.author,
            lang=args.lang,
        )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    salida.write_text(resultado, encoding="utf-8")
    print(f"Entrada ({encoding}): {ruta}")
    print(f"Salida: {salida}")
    print(format_report(reporte))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
