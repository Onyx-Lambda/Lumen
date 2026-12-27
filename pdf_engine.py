"""Punto único de acceso a PyMuPDF para Lumen.

Centraliza ``import pymupdf`` para evitar warnings de deprecación de ``fitz``,
colisiones con el paquete homónimo en PyPI y cambios de API entre versiones.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf

# Reexportes convenientes para el resto de la aplicación
Document = pymupdf.Document
Page = pymupdf.Page
Rect = pymupdf.Rect
Matrix = pymupdf.Matrix
Annot = pymupdf.Annot
Pixmap = pymupdf.Pixmap
Identity = pymupdf.Identity
csRGB = pymupdf.csRGB


def get_pymupdf_version() -> str:
    """Devuelve la versión instalada de PyMuPDF."""
    return getattr(pymupdf, "VersionBind", "unknown")


def open_document(
    path: str | Path,
    *,
    filetype: str | None = None,
) -> pymupdf.Document:
    """Abre un documento compatible (PDF, EPUB, XPS, CBZ, FB2, MOBI, TXT, etc.)."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"No existe el documento: {file_path}")
    return pymupdf.open(str(file_path), filetype=filetype)


def render_page_pixmap(
    page: pymupdf.Page,
    *,
    zoom: float = 1.0,
    dpi: int | None = None,
    alpha: bool = False,
    annots: bool = True,
    clip: pymupdf.Rect | None = None,
) -> pymupdf.Pixmap:
    """Renderiza una página a Pixmap usando dpi o factor de zoom."""
    if dpi is not None:
        return page.get_pixmap(
            dpi=dpi,
            colorspace=pymupdf.csRGB,
            clip=clip,
            alpha=alpha,
            annots=annots,
        )
    matrix = pymupdf.Matrix(zoom, zoom)
    return page.get_pixmap(
        matrix=matrix,
        colorspace=pymupdf.csRGB,
        clip=clip,
        alpha=alpha,
        annots=annots,
    )


def extract_page_text(
    page: pymupdf.Page,
    mode: str = "text",
    *,
    sort: bool = True,
) -> Any:
    """Extrae texto en modo 'text', 'blocks', 'words', 'dict', 'json' o 'html'."""
    if mode == "text":
        return page.get_text("text", sort=sort)
    return page.get_text(mode)


def get_annot_bounds(annot: pymupdf.Annot) -> pymupdf.Rect:
    """Devuelve el rectángulo delimitador real (compatible con PyMuPDF <2.3 y >=2.3)."""
    bounds = getattr(annot, "bounds", None)
    return bounds if bounds is not None else annot.rect


def reset_mupdf_warnings() -> None:
    """Vacía el búfer global de avisos/errores de MuPDF."""
    tools = getattr(pymupdf, "TOOLS", None)
    if tools is None:
        return
    reset_fn = getattr(tools, "reset_mupdf_warnings", None)
    if reset_fn is not None:
        reset_fn()
        return
    warn_fn = getattr(tools, "mupdf_warnings", None)
    if warn_fn is not None:
        try:
            warn_fn(reset=True)
        except TypeError:
            pass


def drain_mupdf_warnings() -> str:
    """Lee y limpia el búfer global de avisos de MuPDF (seguro en un solo worker)."""
    tools = getattr(pymupdf, "TOOLS", None)
    if tools is None:
        return ""
    warn_fn = getattr(tools, "mupdf_warnings", None)
    if warn_fn is None:
        return ""
    try:
        return warn_fn(reset=True) or ""
    except TypeError:
        out = warn_fn() or ""
        reset_fn = getattr(tools, "reset_mupdf_warnings", None)
        if reset_fn is not None:
            reset_fn()
        return out
