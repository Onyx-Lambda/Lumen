"""Detección de Tesseract/tessdata y OCR no destructivo sobre PDFs."""
from __future__ import annotations

import logging  # [lumen-hardening-4b]
import os
import sys
import tempfile
from pathlib import Path

import pymupdf

import env_manager  # [lumen-env-phase2]


def _tesseract_exe(cfg=None) -> str | None:
    config = cfg if cfg is not None else env_manager.load_config()
    return env_manager.resolve_tesseract(config)


def _missing_tesseract_message(cfg=None) -> str:
    config = cfg if cfg is not None else env_manager.load_config()
    if config.ocr.mode == "disabled":
        return "El OCR está deshabilitado en la configuración de Lumen (env_config.json)."
    plan = env_manager.build_ocr_plan(sys_platform=sys.platform)
    lines = [
        "No se encontró 'tesseract' en la ruta configurada ni en el sistema.",
        "Opciones sugeridas para tu sistema:",
    ]
    for step in plan.steps:
        lines.append(f"  [{step.title}] {step.command}")
    return "\n".join(lines)


def has_tesseract() -> bool:
    return _tesseract_exe() is not None

def ocr_pdf_to_file(src_path: str, dst_path: str, lang: str = "spa+eng",
                    dpi: int = 200, progress_cb=None) -> int:
    """
    Aplica OCR a un PDF escaneado usando Tesseract a través de PyMuPDF y guarda
    un nuevo PDF con capa de texto buscable y seleccionable en `dst_path`.
    Devuelve el número de páginas procesadas.
    """
    cfg = env_manager.load_config()
    if not _tesseract_exe(cfg):
        raise RuntimeError(_missing_tesseract_message(cfg))
    if dpi <= 0:
        raise ValueError(f"DPI inválido para OCR: {dpi}")
    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".lumen_ocr_", suffix=".pdf", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    src = None
    out = None
    try:
        src = pymupdf.open(src_path)
        out = pymupdf.open()
        n = src.page_count
        for i in range(n):
            page = src.load_page(i)
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            pdf_bytes = pix.pdfocr_tobytes(language=lang)
            pix = None
            part = pymupdf.open("pdf", pdf_bytes)
            try:
                out.insert_pdf(part)
            finally:
                part.close()
            if progress_cb:
                progress_cb(i + 1, n)
        out.save(str(tmp_path), garbage=3, deflate=True)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        if out is not None:
            out.close()
        if src is not None:
            src.close()
    try:
        os.replace(tmp_path, dst)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return n

def find_tessdata() -> tuple[str | None, list[str]]:
    candidates = []
    try:
        td = pymupdf.get_tessdata()
        if td:
            candidates.append(td)
    except Exception:
        logging.getLogger("lumen.ocr").debug("pymupdf.get_tessdata() falló", exc_info=True)
    if os.environ.get("TESSDATA_PREFIX"):
        candidates.append(os.environ["TESSDATA_PREFIX"])
    cfg = env_manager.load_config()
    exe = _tesseract_exe(cfg)
    exe_dirs: list[str] = []
    if exe:
        exe_dir = Path(exe).resolve().parent
        exe_dirs = [str(exe_dir / "tessdata"), str(exe_dir.parent / "share" / "tessdata")]
    if cfg.ocr.custom_path and exe_dirs:
        candidates = exe_dirs + candidates
    candidates += [
        "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tessdata",
        "/usr/local/share/tessdata",
        "/opt/homebrew/share/tessdata",
        r"C:\Program Files\Tesseract-OCR\tessdata",
        r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
    ]
    if not cfg.ocr.custom_path and exe_dirs:
        candidates += exe_dirs
    for base in candidates:
        for p in (Path(base), Path(base) / "tessdata"):
            if p.is_dir():
                langs = sorted(
                    f.stem for f in p.glob("*.traineddata") if f.stem != "osd"
                )
                if langs:
                    return str(p), langs
    return None, []
