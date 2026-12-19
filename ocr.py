"""Detección de Tesseract/tessdata y OCR no destructivo sobre PDFs."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pymupdf as fitz


def has_tesseract() -> bool:
    return shutil.which("tesseract") is not None

def ocr_pdf_to_file(src_path: str, dst_path: str, lang: str = "spa+eng",
                    dpi: int = 200, progress_cb=None) -> int:
    """
    Aplica OCR a un PDF escaneado usando Tesseract a través de PyMuPDF y guarda
    un nuevo PDF con capa de texto buscable y seleccionable en `dst_path`.
    Devuelve el número de páginas procesadas.
    """
    if not has_tesseract():
        raise RuntimeError(
            "No se encontró 'tesseract' en el sistema.\n"
            "Instálalo en Linux con:\n"
            "  sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng"
        )
    src = fitz.open(src_path)
    out = fitz.open()
    n = src.page_count
    try:
        for i in range(n):
            page = src.load_page(i)
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            pdf_bytes = pix.pdfocr_tobytes(language=lang)
            part = fitz.open("pdf", pdf_bytes)
            out.insert_pdf(part)
            part.close()
            if progress_cb:
                progress_cb(i + 1, n)
        out.save(dst_path, garbage=3, deflate=True)
    finally:
        out.close()
        src.close()
    return n

def find_tessdata() -> tuple[str | None, list[str]]:
    candidates = []
    try:
        td = fitz.get_tessdata()
        if td:
            candidates.append(td)
    except Exception:
        pass
    if os.environ.get("TESSDATA_PREFIX"):
        candidates.append(os.environ["TESSDATA_PREFIX"])
    candidates += [
        "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tessdata",
        "/usr/local/share/tessdata",
        "/opt/homebrew/share/tessdata",
        r"C:\Program Files\Tesseract-OCR\tessdata",
        r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
    ]
    exe = shutil.which("tesseract")
    if exe:
        candidates.append(str(Path(exe).resolve().parent / "tessdata"))
    for base in candidates:
        for p in (Path(base), Path(base) / "tessdata"):
            if p.is_dir():
                langs = sorted(
                    f.stem for f in p.glob("*.traineddata") if f.stem != "osd"
                )
                if langs:
                    return str(p), langs
    return None, []
