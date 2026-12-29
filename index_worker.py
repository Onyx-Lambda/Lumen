"""Worker ligero de extracción y hash para indexación paralela (sin PySide6)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pdf_health import classify_pdf_health

_HASH_CHUNK_BYTES = 1024 * 1024  # 1 MiB
_MUPDF_QUIET = False

TEXT_STATUS_TEXT = "text"
TEXT_STATUS_IMAGE_ONLY = "image_only"
TEXT_STATUS_EMPTY = "empty"

DEFAULT_SAMPLE_PAGES = 10
DEFAULT_MIN_TEXT_CHARS = 60
DEFAULT_MIN_TEXT_PAGES = 2
DEFAULT_SAMPLE_BUDGET_S = 0.5


def sample_page_indices(
    page_count: int,
    max_samples: int = DEFAULT_SAMPLE_PAGES,
) -> list[int]:
    """Devuelve índices de página únicos y repartidos (interiores primero, extremos al final)."""
    if page_count <= 0 or max_samples <= 0:
        return []
    if page_count == 1:
        return [0]
    if page_count <= max_samples:
        return list(range(1, page_count - 1)) + [0, page_count - 1]
    if max_samples == 1:
        return [page_count // 2]
    if max_samples == 2:
        return [0, page_count - 1]
    interior_count = max_samples - 2
    interiors: list[int] = []
    seen: set[int] = {0, page_count - 1}
    for k in range(1, interior_count + 1):
        idx = round(k * (page_count - 1) / (interior_count + 1))
        if 0 < idx < page_count - 1 and idx not in seen:
            interiors.append(idx)
            seen.add(idx)
    if len(interiors) < interior_count:
        for idx in range(1, page_count - 1):
            if idx not in seen:
                interiors.append(idx)
                seen.add(idx)
                if len(interiors) == interior_count:
                    break
    return interiors + [0, page_count - 1]


def count_useful_chars(text: str) -> int:
    """Cuenta caracteres alfanuméricos Unicode (incluyendo CJK), ignorando ruido y espacios."""
    if not text:
        return 0
    return sum(1 for ch in text if ch.isalnum())


def classify_text_sample(
    page_count: int,
    *,
    text_pages: int,
    image_pages: int,
    checked_pages: int,
    min_pages_with_text: int = DEFAULT_MIN_TEXT_PAGES,
) -> str:
    """Clasifica un documento según el muestreo de páginas."""
    if page_count <= 0:
        return TEXT_STATUS_EMPTY
    if checked_pages <= 0:
        return ""
    required = min(max(1, int(min_pages_with_text)), page_count)
    if text_pages >= required:
        return TEXT_STATUS_TEXT
    if image_pages > 0:
        return TEXT_STATUS_IMAGE_ONLY
    return TEXT_STATUS_EMPTY


MIN_SYSTEM_RAM_BYTES = 2 * 1024**3          # Reserva para SO, UI y SQLite escritor
EST_WORKER_RAM_BYTES = int(1.5 * 1024**3) # ~9.1 GiB / 6 workers en prueba de 96k registros


def detect_available_ram_bytes() -> int | None:
    """Detecta la RAM disponible usando solo stdlib (None si no puede determinarse)."""
    import sys

    if sys.platform.startswith("linux"):
        try:
            meminfo: dict[str, int] = {}
            with open("/proc/meminfo", "r", encoding="ascii", errors="ignore") as fh:
                for line in fh:
                    parts = line.split()
                    if len(parts) >= 2 and parts[0] in ("MemAvailable:", "MemTotal:"):
                        meminfo[parts[0]] = int(parts[1]) * 1024
            if "MemAvailable:" in meminfo:
                return meminfo["MemAvailable:"]
            if "MemTotal:" in meminfo:
                return int(meminfo["MemTotal:"] * 0.6)
        except OSError:
            pass
        except ValueError:
            pass

    if sys.platform == "win32":
        try:
            import ctypes

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullAvailPhys)
        except Exception:
            pass

    if sys.platform == "darwin":
        try:
            import subprocess

            out = subprocess.check_output(
                ["sysctl", "-n", "hw.memsize"],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=2,
            ).strip()
            total = int(out)
            if total > 0:
                return int(total * 0.6)
        except Exception:
            pass

    if hasattr(os, "sysconf"):
        try:
            page_size = os.sysconf("SC_PAGE_SIZE")
            if "SC_AVPHYS_PAGES" in os.sysconf_names:
                return int(page_size * os.sysconf("SC_AVPHYS_PAGES"))
            if "SC_PHYS_PAGES" in os.sysconf_names:
                return int(page_size * os.sysconf("SC_PHYS_PAGES") * 0.6)
        except (OSError, ValueError):
            pass

    return None


def resolve_index_workers(
    path_count: int,
    max_workers: int | None = None,
    *,
    available_ram_bytes: int | None = None,
) -> int:
    """Calcula cuántos procesos usar según lote, CPU y RAM disponible."""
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
    cpu_cap = min(6, max(1, cpus // 2))
    avail = (
        available_ram_bytes
        if available_ram_bytes is not None
        else detect_available_ram_bytes()
    )
    if avail is None:
        return min(cpu_cap, 2)
    usable = max(0, int(avail) - MIN_SYSTEM_RAM_BYTES)
    ram_cap = max(1, usable // EST_WORKER_RAM_BYTES)
    return min(cpu_cap, ram_cap)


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
    return classify_pdf_health("", open_error=reason)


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
                "text_status": "",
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
            "text_status": TEXT_STATUS_TEXT if pages else TEXT_STATUS_EMPTY,
        }

    import pymupdf  # noqa: PLC0415
    from pdf_engine import (  # noqa: PLC0415
        drain_mupdf_warnings,
        probe_text_layer,
        reset_mupdf_warnings,
    )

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
            "text_status": "",
        }

    page_errors = 0
    text_status = ""
    try:
        n = doc.page_count
        if getattr(doc, "needs_pass", False):
            text_status = ""
        else:
            probe = probe_text_layer(
                doc,
                max_samples=DEFAULT_SAMPLE_PAGES,
                min_chars=DEFAULT_MIN_TEXT_CHARS,
                min_pages_with_text=DEFAULT_MIN_TEXT_PAGES,
                budget_s=DEFAULT_SAMPLE_BUDGET_S,
            )
            text_status = probe["text_status"]
            page_errors += probe["page_errors"]
            if text_status == TEXT_STATUS_TEXT:
                cached = probe["cached_pages"]
                failed = probe["failed_pages"]
                for i in range(n):
                    if i in failed:
                        continue
                    if i in cached:
                        body = cached[i]
                    else:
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
        "text_status": text_status,
    }
