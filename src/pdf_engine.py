"""Punto único de acceso a PyMuPDF para ArfeX.

Centraliza ``import pymupdf`` para evitar warnings de deprecación de ``fitz``,
colisiones con el paquete homónimo en PyPI y cambios de API entre versiones.
"""

from __future__ import annotations

from pathlib import Path
import time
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


_MUPDF_QUIET = False


def silence_mupdf_console() -> None:
    """Desactiva la salida de errores/avisos de MuPDF en consola sin vaciar el búfer."""
    global _MUPDF_QUIET
    if _MUPDF_QUIET:
        return
    tools = getattr(pymupdf, "TOOLS", None)
    if tools is not None:
        for fn_name in ("mupdf_display_errors", "mupdf_display_warnings"):
            fn = getattr(tools, fn_name, None)
            if callable(fn):
                try:
                    fn(False)
                except Exception:
                    pass
    _MUPDF_QUIET = True


def open_document(
    path: str | Path,
    *,
    filetype: str | None = None,
) -> pymupdf.Document:
    """Abre un documento compatible (PDF, EPUB, XPS, CBZ, FB2, MOBI, TXT, etc.)."""
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"No existe el documento: {file_path}")
    silence_mupdf_console()
    return pymupdf.open(str(file_path), filetype=filetype)


def open_document_bytes(
    data: bytes,
    *,
    filetype: str = "pdf",
) -> pymupdf.Document:
    """Abre un documento desde memoria (evita bloquear el archivo en disco)."""
    silence_mupdf_console()
    return pymupdf.open(stream=data, filetype=filetype)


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


def page_has_images(page: pymupdf.Page) -> bool:
    """Indica si la página referencia al menos una imagen (sin decodificar píxeles)."""
    try:
        return bool(page.get_images(full=False))
    except Exception:
        return False


def probe_text_layer(
    doc: pymupdf.Document,
    *,
    max_samples: int = 10,
    min_chars: int = 60,
    min_pages_with_text: int = 2,
    budget_s: float = 0.5,
) -> dict[str, Any]:
    """Muestrea páginas distribuidas y clasifica la capa de texto del documento."""
    from index_worker import (  # noqa: PLC0415
        TEXT_STATUS_EMPTY,
        TEXT_STATUS_IMAGE_ONLY,
        TEXT_STATUS_TEXT,
        classify_text_sample,
        count_useful_chars,
        sample_page_indices,
    )

    page_count = doc.page_count
    if page_count <= 0:
        return {
            "text_status": TEXT_STATUS_EMPTY,
            "cached_pages": {},
            "failed_pages": set(),
            "page_errors": 0,
            "checked_pages": 0,
            "text_pages": 0,
            "image_pages": 0,
        }

    indices = sample_page_indices(page_count, max_samples=max_samples)
    required = min(max(1, int(min_pages_with_text)), page_count)
    cached_pages: dict[int, str] = {}
    failed_pages: set[int] = set()
    page_errors = 0
    checked_pages = 0
    text_pages = 0
    image_pages = 0
    aborted = False
    t0 = time.monotonic()

    for idx in indices:
        if (checked_pages + page_errors) > 0 and budget_s > 0 and (time.monotonic() - t0) >= budget_s:
            aborted = True
            break
        try:
            page = doc.load_page(idx)
            body = extract_page_text(page, "text", sort=False)
        except Exception:
            page_errors += 1
            failed_pages.add(idx)
            continue

        checked_pages += 1
        if body.strip():
            cached_pages[idx] = body

        if count_useful_chars(body) >= min_chars:
            text_pages += 1
            if text_pages >= required:
                break
        elif page_has_images(page):
            image_pages += 1

    status = classify_text_sample(
        page_count,
        text_pages=text_pages,
        image_pages=image_pages,
        checked_pages=checked_pages,
        min_pages_with_text=min_pages_with_text,
    )
    if aborted and (
        status == TEXT_STATUS_EMPTY
        or (status == TEXT_STATUS_IMAGE_ONLY and text_pages > 0)
    ):
        status = ""

    return {
        "text_status": status,
        "cached_pages": cached_pages,
        "failed_pages": failed_pages,
        "page_errors": page_errors,
        "checked_pages": checked_pages,
        "text_pages": text_pages,
        "image_pages": image_pages,
    }
