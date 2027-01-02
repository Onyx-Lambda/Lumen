"""Clasificación pura de avisos de MuPDF y errores de lectura de PDFs.

No importa PySide6 ni PyMuPDF para poder probarse de forma aislada y
reutilizarse desde workers, diálogos y la vista de biblioteca.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Iterable

MAX_DETAIL_LINES = 6
MAX_DETAIL_CHARS = 500

_STRUCTURAL_PATTERNS = (
    re.compile(r"cycle in page tree", re.IGNORECASE),
    re.compile(r"too many kids in page tree", re.IGNORECASE),
    re.compile(r"page tree.*(?:broken|corrupt|invalid|error|missing)", re.IGNORECASE),
    re.compile(r"\bzlib error\b", re.IGNORECASE),
    re.compile(r"\bcannot find (?:page|object|startxref|trailer)\b", re.IGNORECASE),
    re.compile(r"\b(?:corrupt|damaged|truncated)\b", re.IGNORECASE),
    re.compile(r"\bno objects found\b", re.IGNORECASE),
    re.compile(r"\bpage\s+\d+\s+not found\b", re.IGNORECASE),
    re.compile(r"\binvalid number of pages\b", re.IGNORECASE),
    re.compile(r"\bformat error\b", re.IGNORECASE),
)

_BENIGN_FORMAT_PATTERNS = (
    re.compile(r"cannot locate font\b.*\bspecified by css", re.IGNORECASE),
    re.compile(r"cannot find entry\b.*\.(?:otf|ttf|woff2?|ttc)\b", re.IGNORECASE),
    re.compile(r"cannot find entry\b.*(?:[/\\]|\s)fonts[/\\][^\s]+\.dat\b", re.IGNORECASE),
    re.compile(r"cannot load font-face\b", re.IGNORECASE),
    re.compile(r"no default layer config", re.IGNORECASE),
)

_FONT_CMAP_PATTERNS = (
    re.compile(r"\b(?:cannot|could not|failed to)\s+(?:find|load|open|parse)\s+(?:cmap|font)\b(?!-face\b)", re.IGNORECASE),
    re.compile(r"\bunknown\s+cmap\b", re.IGNORECASE),
    re.compile(r"\bmissing\s+(?:cmap|tounicode|font)\b", re.IGNORECASE),
    re.compile(r"\binvalid\s+(?:cmap|font)\b", re.IGNORECASE),
    re.compile(r"\bfont\b.*\bnot embedded\b", re.IGNORECASE),
)

_ENCRYPTED_PATTERN = re.compile(
    r"\b(?:password|encrypted|cannot authenticate|needs? password)\b",
    re.IGNORECASE,
)


def parse_warning_lines(raw: str | Iterable[str] | None) -> list[str]:
    """Divide, limpia y deduplica líneas de aviso preservando el orden."""
    if raw is None:
        return []
    chunks = [raw] if isinstance(raw, str) else list(raw)
    seen: set[str] = set()
    out: list[str] = []
    for chunk in chunks:
        if not chunk:
            continue
        for line in str(chunk).splitlines():
            clean = re.sub(r"\s+", " ", line).strip()
            if not clean or clean in seen or clean.lower().startswith("... repeated "):
                continue
            seen.add(clean)
            out.append(clean)
    return out


def _matches_any(line: str, patterns: tuple[re.Pattern[str], ...]) -> bool:
    return any(p.search(line) for p in patterns)


def _is_severe_line(line: str) -> bool:
    if _matches_any(line, _BENIGN_FORMAT_PATTERNS):
        return False
    return _matches_any(line, _STRUCTURAL_PATTERNS) or _matches_any(line, _FONT_CMAP_PATTERNS)


def _format_detail(lines: list[str]) -> str:
    if not lines:
        return ""
    clipped = lines[:MAX_DETAIL_LINES]
    extra = len(lines) - len(clipped)
    text = "\n".join(clipped)
    if len(text) > MAX_DETAIL_CHARS:
        text = text[:MAX_DETAIL_CHARS - 1].rstrip() + "…"
    elif extra > 0:
        text += f"\n(+{extra} aviso(s) adicional(es))"
    return text


def classify_pdf_health(
    warnings: str | Iterable[str] | None,
    *,
    open_error: str = "",
    page_errors: int = 0,
) -> tuple[str, str]:
    """Clasifica el estado de salud de un documento.

    Devuelve ``(status, detail)`` donde ``status`` es ``""`` (sin problemas),
    ``"minor"`` (avisos menores de MuPDF) o ``"severe"`` (problema estructural,
    de fuentes/CMap o fallo al abrir/leer páginas).
    """
    err = re.sub(r"\s+", " ", str(open_error or "")).strip()
    if err:
        if _ENCRYPTED_PATTERN.search(err):
            return ("minor", f"Archivo protegido o cifrado: {err[:240]}")
        return ("severe", _format_detail([f"No se pudo abrir el archivo: {err}"]))

    lines = parse_warning_lines(warnings)
    severe_lines = [ln for ln in lines if _is_severe_line(ln)]
    minor_lines = [ln for ln in lines if ln not in severe_lines]

    if page_errors > 0 or severe_lines:
        ordered: list[str] = []
        if page_errors > 0:
            ordered.append(f"Falló la lectura de {page_errors} página(s).")
        ordered.extend(severe_lines)
        ordered.extend(minor_lines)
        return ("severe", _format_detail(ordered))

    if minor_lines:
        return ("minor", _format_detail(minor_lines))

    return ("", "")


def health_message(status: str, detail: str = "") -> str:
    """Mensaje breve y accionable en español para mostrar en la interfaz."""
    if status == "severe":
        lines = parse_warning_lines(detail)
        has_structural = any(
            (not _matches_any(ln, _BENIGN_FORMAT_PATTERNS) and _matches_any(ln, _STRUCTURAL_PATTERNS))
            or ln.startswith("No se pudo abrir el archivo:")
            or ln.startswith("Falló la lectura de ")
            for ln in lines
        )
        has_font = any(_matches_any(ln, _FONT_CMAP_PATTERNS) for ln in lines)
        if has_font and not has_structural:
            return (
                "Este archivo tiene problemas con fuentes o mapas de caracteres (CMap); "
                "parte del texto puede verse mal o faltar al copiar o buscar."
            )
        if has_font and has_structural:
            return (
                "Este archivo tiene problemas de estructura y de fuentes; "
                "puede faltar texto o imágenes."
            )
        return "Este archivo tiene un problema de estructura; puede faltar texto o imágenes."
    if status == "minor":
        lines = parse_warning_lines(detail)
        if lines and _ENCRYPTED_PATTERN.search(lines[0]):
            return "Este archivo está protegido o cifrado; puede requerir contraseña para abrirse."
        return "Avisos técnicos menores del archivo (normalmente no afectan la lectura)."
    return ""


def _quote_arg(arg: str) -> str:
    return subprocess.list2cmdline([arg]) if os.name == "nt" else shlex.quote(arg)


def format_repair_command(tool: str, path: str = "", *, full_path: bool = False) -> str:
    """Construye un comando seguro de reparación a copia externa (nunca sobrescribe el original)."""
    p = Path(path) if path else Path("archivo.pdf")
    name = p.name or "archivo.pdf"
    stem = p.stem or "archivo"
    repaired_name = f"{stem}_reparado.pdf"
    if full_path and path:
        src_arg = str(p)
        dst_arg = str(p.with_name(repaired_name))
    else:
        src_arg = name
        dst_arg = repaired_name
    if tool == "qpdf":
        return f"qpdf {_quote_arg(src_arg)} {_quote_arg(dst_arg)}"
    if tool == "mutool":
        return f"mutool clean {_quote_arg(src_arg)} {_quote_arg(dst_arg)}"
    raise ValueError(f"Herramienta no soportada: {tool!r}")


def repair_hint(status: str, path: str = "") -> str:
    """Sugerencia opcional para reparar una copia externa (nunca sobrescribe el original)."""
    if status != "severe":
        return ""
    return (
        "Si notas páginas en blanco o texto faltante, puedes probar a reparar una copia con:\n"
        f"{format_repair_command('qpdf', path)}\n"
        f"o {format_repair_command('mutool', path)}"
    )
