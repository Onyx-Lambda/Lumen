"""Worker ligero de extracción y hash para indexación paralela (sin PySide6)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pdf_health import classify_pdf_health

_HASH_CHUNK_BYTES = 1024 * 1024  # 1 MiB
_MUPDF_QUIET = False


def resolve_index_workers(path_count: int, max_workers: int | None = None) -> int:
    """Calcula cuántos procesos usar (1 para lotes pequeños o si se fuerza)."""
    if path_count < 4:
        return 1
    if max_workers is not None:
        return max(1, min(16, int(max_workers)))
    env_raw = (os.environ.get("LUMEN_INDEX_WORKERS") or "").strip()
    if env_raw:
        try:
            return max(1, min(16, int(env_raw)))
        except ValueError:
            pass
    cpus = os.cpu_count() or 1
    if cpus <= 2:
        return 1
    return min(6, max(1, cpus // 2))


def sha256_file(path: str | Path) -> str | None:
    """Calcula el SHA-256 en hexadecimal leyendo el archivo en bloques de 1 MiB."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(_HASH_CHUNK_BYTES)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _silence_mupdf_console(pymupdf_mod) -> None:
    global _MUPDF_QUIET
    if _MUPDF_QUIET:
        return
    tools = getattr(pymupdf_mod, "TOOLS", None)
    if tools is not None:
        for fn_name in ("mupdf_display_errors", "mupdf_display_warnings"):
            fn = getattr(tools, fn_name, None)
            if callable(fn):
                try:
                    fn(False)
                except Exception:
                    pass
    _MUPDF_QUIET = True


def init_index_worker() -> None:
    """Inicializa cada subproceso de indexación silenciando avisos por consola."""
    try:
        import pymupdf  # noqa: PLC0415

        _silence_mupdf_console(pymupdf)
    except Exception:
        pass


def classify_worker_crash(reason: str) -> tuple[str, str]:
    """Genera el estado de salud canónico cuando un archivo tumba un subproceso."""
    from pdf_engine import drain_mupdf_warnings, reset_mupdf_warnings  # noqa: PLC0415

    reset_mupdf_warnings()
    raw_warns = drain_mupdf_warnings()
    return classify_pdf_health(raw_warns, open_error=reason)


def extract_book_payload(
    path: str,
    text_exts: frozenset[str],
    need_hash: bool = False,
) -> dict:
    """Extrae páginas, salud y SHA-256 opcional de un archivo (picklable)."""
    p_obj = Path(path)
    try:
        st = p_obj.stat()
        fsize, fmtime = int(st.st_size), float(st.st_mtime)
    except OSError:
        fsize, fmtime = -1, 0.0

    pages: list[tuple[int, str]] = []
    h_status, h_detail = "", ""
    digest: str | None = None

    if p_obj.suffix.lower() in text_exts:
        try:
            raw = p_obj.read_bytes()
        except Exception:
            return {
                "path": path,
                "fsize": fsize,
                "fmtime": fmtime,
                "pages": [],
                "digest": None,
                "h_status": "",
                "h_detail": "",
                "skipped": True,
                "open_failed": False,
            }
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            body = raw.decode("latin-1", errors="replace")
        if body.strip():
            pages.append((0, body))
        if need_hash:
            digest = hashlib.sha256(raw).hexdigest()
        return {
            "path": path,
            "fsize": fsize,
            "fmtime": fmtime,
            "pages": pages,
            "digest": digest,
            "h_status": h_status,
            "h_detail": h_detail,
            "skipped": False,
            "open_failed": False,
        }

    import pymupdf  # noqa: PLC0415
    from pdf_engine import drain_mupdf_warnings, reset_mupdf_warnings  # noqa: PLC0415

    _silence_mupdf_console(pymupdf)
    reset_mupdf_warnings()
    try:
        doc = pymupdf.open(path)
    except Exception as ex:
        raw_warns = drain_mupdf_warnings()
        h_status, h_detail = classify_pdf_health(raw_warns, open_error=str(ex))
        return {
            "path": path,
            "fsize": fsize,
            "fmtime": fmtime,
            "pages": [],
            "digest": None,
            "h_status": h_status,
            "h_detail": h_detail,
            "skipped": False,
            "open_failed": True,
        }

    page_errors = 0
    try:
        n = doc.page_count
        for i in range(n):
            try:
                body = doc.load_page(i).get_text("text")
            except Exception:
                body = ""
                page_errors += 1
            if body.strip():
                pages.append((i, body))
    finally:
        doc.close()

    raw_warns = drain_mupdf_warnings()
    h_status, h_detail = classify_pdf_health(raw_warns, page_errors=page_errors)
    if need_hash:
        raw_digest = sha256_file(path)
        if raw_digest:
            digest = raw_digest

    return {
        "path": path,
        "fsize": fsize,
        "fmtime": fmtime,
        "pages": pages,
        "digest": digest,
        "h_status": h_status,
        "h_detail": h_detail,
        "skipped": False,
        "open_failed": False,
    }
