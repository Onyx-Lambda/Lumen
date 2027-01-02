"""Generación, detección de identificadores, descarga y guardado de portadas."""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtGui import QImage, QPixmap

from arfex_core import USER_AGENT, find_identifier_in_text
from paths import COVERS


MAX_COVER_BYTES = 5_000_000

def make_text_cover(path: str, title: str) -> QPixmap:
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap  # noqa: PLC0415

    ext = Path(path).suffix.lower()
    pm = QPixmap(300, 420)
    pm.fill(QColor("#1E2228"))
    p = QPainter(pm)
    # Franja lateral burdeos ArfeX
    p.fillRect(0, 0, 12, 420, QColor("#6E1423"))
    # Líneas sutiles estilo documento de código
    line_col = QColor(244, 241, 234, 24)
    for i, w in enumerate((190, 150, 210, 120)):
        p.fillRect(32, 82 + i * 16, w, 5, line_col)
    # Etiqueta superior (TEX / MD)
    badge = ext.lstrip(".").upper() or "TXT"
    p.fillRect(32, 30, 68, 28, QColor("#6E1423"))
    p.setPen(QColor("#F4F1EA"))
    p.setFont(QFont("sans", 11, QFont.Bold))
    p.drawText(32, 30, 68, 28, Qt.AlignCenter, badge)
    # Título
    p.setPen(QColor("#F4F1EA"))
    p.setFont(QFont("sans", 19, QFont.Bold))
    p.drawText(pm.rect().adjusted(30, 150, -24, -66),
               Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, title)
    # Nombre de archivo al pie
    p.setPen(QColor("#A8A39B"))
    p.setFont(QFont("monospace", 9))
    p.drawText(pm.rect().adjusted(30, 368, -20, -18),
               Qt.AlignLeft | Qt.AlignVCenter, Path(path).name[:30])
    p.end()
    return pm


def make_fallback_cover(path: str, title: str) -> QPixmap:
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap  # noqa: PLC0415

    pm = QPixmap(300, 420)
    hue = int(hashlib.md5(path.encode()).hexdigest()[:2], 16) * 360 // 255
    pm.fill(QColor.fromHsl(hue, 90, 70))
    p = QPainter(pm)
    p.setPen(QColor("white"))
    p.setFont(QFont("sans", 22, QFont.Bold))
    p.drawText(pm.rect().adjusted(20, 20, -20, -20),
               Qt.AlignCenter | Qt.TextWordWrap, title)
    p.end()
    return pm


def _ensure_pdf_cover_file(path: str) -> Path:
    f = COVERS / (hashlib.md5(path.encode()).hexdigest() + ".png")
    try:
        needs_render = f.stat().st_size == 0
    except OSError:
        needs_render = True
    if needs_render and Path(path).exists():
        import logging as _logging, os as _os, tempfile as _tempfile  # [arfex-hardening-4b]
        tmp_cover = None
        doc = None
        try:
            COVERS.mkdir(parents=True, exist_ok=True)
            import pymupdf  # noqa: PLC0415

            doc = pymupdf.open(path)
            page = doc.load_page(0)
            s = 320 / max(page.rect.width, 1)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(s, s), alpha=False)
            fd, tmp_name = _tempfile.mkstemp(prefix=".cover_", suffix=".png", dir=str(COVERS))
            _os.close(fd)
            tmp_cover = Path(tmp_name)
            pix.save(str(tmp_cover))
            _os.replace(tmp_cover, f)
            tmp_cover = None
        except Exception:
            _logging.getLogger("arfex.covers").debug("No se pudo generar portada para %s", path, exc_info=True)
        finally:
            if doc is not None:
                doc.close()
            if tmp_cover is not None:
                try:
                    tmp_cover.unlink(missing_ok=True)
                except OSError:
                    pass
    return f


def load_cover_qimage(
    path: str,
    title: str,
    custom_cover: str = "",
    target_w: int = 150,
    target_h: int = 210,
) -> tuple[str, QImage | None]:
    """Versión segura para hilos: devuelve ('image', QImage) o ('text'|'fallback', None)."""
    from PySide6.QtCore import Qt  # noqa: PLC0415
    from PySide6.QtGui import QImage  # noqa: PLC0415

    if custom_cover and Path(custom_cover).exists():
        img = QImage(custom_cover)
        if not img.isNull():
            return "image", img.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ext = Path(path).suffix.lower()
    from config import TEXT_EXTS
    if ext in TEXT_EXTS:
        return "text", None
    f = _ensure_pdf_cover_file(path)
    if f.exists():
        img = QImage(str(f))
        if not img.isNull():
            return "image", img.scaled(target_w, target_h, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return "fallback", None


def make_cover(path: str, title: str, custom_cover: str = "") -> QPixmap:
    from PySide6.QtGui import QPixmap  # noqa: PLC0415

    if custom_cover and Path(custom_cover).exists():
        pm = QPixmap(custom_cover)
        if not pm.isNull():
            return pm
    ext = Path(path).suffix.lower()
    from config import TEXT_EXTS
    if ext in TEXT_EXTS:
        return make_text_cover(path, title)
    f = _ensure_pdf_cover_file(path)
    if f.exists():
        pm = QPixmap(str(f))
        if not pm.isNull():
            return pm
    return make_fallback_cover(path, title)

def detect_identifier_in_doc(path: str, max_pages: int = 4) -> str:
    """Busca el primer DOI, o ISBN con dígito de control válido, en las primeras páginas."""
    import pymupdf  # noqa: PLC0415

    try:
        doc = pymupdf.open(path)
    except Exception:
        return ""
    try:
        text = ""
        for i in range(min(max_pages, doc.page_count)):
            try:
                text += "\n" + doc.load_page(i).get_text("text")
            except Exception:
                continue
    finally:
        doc.close()
    return find_identifier_in_text(text)

def download_cover_online(book_path: str, url: str, timeout: float = 8.0) -> str:
    """Descarga una portada desde una URL (máx. 5 MB) y la guarda en COVERS."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_COVER_BYTES + 1)
    if len(data) > MAX_COVER_BYTES:
        return ""
    from PySide6.QtGui import QImage  # noqa: PLC0415

    img = QImage()
    if not img.loadFromData(data) or img.isNull():
        return ""
    dest = COVERS / (hashlib.md5((book_path + "custom").encode()).hexdigest() + ".png")
    img.save(str(dest), "PNG")
    return str(dest)

def store_custom_cover(book_path: str, image_path: str) -> str:
    """Copia la imagen elegida por el usuario a la carpeta de portadas y devuelve su ruta."""
    ext = Path(image_path).suffix.lower() or ".png"
    dest = COVERS / (hashlib.md5((book_path + "custom").encode()).hexdigest() + ext)
    from PySide6.QtGui import QPixmap  # noqa: PLC0415

    pm = QPixmap(image_path)
    if pm.isNull():
        raise ValueError("No se pudo leer la imagen seleccionada.")
    pm.save(str(dest))
    return str(dest)
