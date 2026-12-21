"""Renderizado de fórmulas LaTeX (motor TeX externo con respaldo matplotlib) y notas HTML."""
from __future__ import annotations

import base64
import html
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

import pymupdf as fitz

from lumen_core import split_math
from theme import THEMES


_LATEX_CACHE_MAX = 256

_LATEX_CACHE: OrderedDict[str, str] = OrderedDict()

_LATEX_LOCK = threading.Lock()

_LATEX_ENGINE_CHECKED = False

_LATEX_ENGINE: str | None = None

def _normalize_hex_color(color: str | None, default: str = "111111") -> str:
    c = (color or "").strip().lstrip("#")
    if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        return c.upper()
    return default

def _latex_env() -> dict:
    env = dict(os.environ)
    env.update(openin_any="p", openout_any="p")
    return env

def _find_latex_engine() -> str | None:
    global _LATEX_ENGINE_CHECKED, _LATEX_ENGINE
    with _LATEX_LOCK:
        if _LATEX_ENGINE_CHECKED:
            return _LATEX_ENGINE
        for engine in ("xelatex", "pdflatex"):
            found = shutil.which(engine)
            if found:
                _LATEX_ENGINE = found
                break
        _LATEX_ENGINE_CHECKED = True
        return _LATEX_ENGINE

def _render_latex_via_engine(expr: str, display: bool, engine: str, fg_color: str = "#111111") -> str | None:
    hex_fg = _normalize_hex_color(fg_color)
    if expr.lstrip().startswith("\\begin{"):
        body = expr
    else:
        body = f"\\[{expr}\\]" if display else f"${expr}$"
    tex_src = (
        "\\documentclass[preview,border=2pt]{standalone}\n"
        "\\usepackage{amsmath,amssymb,amsfonts,xcolor}\n"
        "\\begin{document}\n"
        f"\\color[HTML]{{{hex_fg}}}\n"
        f"{body}\n"
        "\\end{document}\n"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="lumen_tex_") as tmp:
            workdir = Path(tmp)
            texfile = workdir / "formula.tex"
            texfile.write_text(tex_src, encoding="utf-8")
            extra_kw = (
                {"creationflags": subprocess.CREATE_NO_WINDOW}
                if sys.platform == "win32" else {}
            )
            res = subprocess.run(
                [engine, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape",
                 texfile.name],
                cwd=workdir,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                env=_latex_env(),
                **extra_kw,
            )
            pdf_path = workdir / "formula.pdf"
            if res.returncode != 0 or not pdf_path.exists():
                return None
            doc = fitz.open(str(pdf_path))
            try:
                pix = doc.load_page(0).get_pixmap(matrix=fitz.Matrix(3, 3), alpha=True)
                png_bytes = pix.tobytes("png")
            finally:
                doc.close()
    except (subprocess.TimeoutExpired, OSError, RuntimeError):
        return None
    return f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}"

def _render_latex_mathtext(expr: str, display: bool, fg_color: str = "#111111") -> str | None:
    """API orientada a objetos (segura fuera del hilo principal de Qt)."""
    try:
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        hex_fg = f"#{_normalize_hex_color(fg_color)}"
        fig = Figure(figsize=(0.01, 0.01))
        FigureCanvasAgg(fig)
        fig.patch.set_alpha(0.0)
        fontsize = 14 if display else 11
        fig.text(0, 0, f"${expr}$", fontsize=fontsize, color=hex_fg)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", pad_inches=0.04, transparent=True)
        return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    except Exception:
        return None

def _latex_to_data_uri(expr: str, display: bool = False, fg_color: str = "#111111") -> str | None:
    expr = expr.strip()
    if not expr:
        return None
    hex_fg = _normalize_hex_color(fg_color)
    key = f"{int(display)}:{hex_fg}:{expr}"
    with _LATEX_LOCK:
        cached = _LATEX_CACHE.get(key)
        if cached:
            _LATEX_CACHE.move_to_end(key)
            return cached

    engine = _find_latex_engine()
    uri = _render_latex_via_engine(expr, display, engine, f"#{hex_fg}") if engine else None
    if not uri:
        uri = _render_latex_mathtext(expr, display, f"#{hex_fg}")
    if uri:
        with _LATEX_LOCK:
            _LATEX_CACHE[key] = uri
            _LATEX_CACHE.move_to_end(key)
            while len(_LATEX_CACHE) > _LATEX_CACHE_MAX:
                _LATEX_CACHE.popitem(last=False)
    return uri

def render_note_html(text: str, theme: str | None = None,
                     fg_color: str | None = None, muted_bg: str | None = None) -> str:
    if not text:
        return ""
    pal = THEMES.get(theme, THEMES["night"]) if theme else THEMES["day"]
    fg = fg_color or pal["text"]
    code_bg = muted_bg or pal["surface_hover"]
    out = []
    for kind, content in split_math(text):
        if kind == "text":
            out.append(html.escape(content.replace("\\$", "$")).replace("\n", "<br>"))
        elif kind == "block":
            uri = _latex_to_data_uri(content, display=True, fg_color=fg)
            if uri:
                out.append(f"<div style='margin:6px 0; text-align:center;'><img src='{uri}'/></div>")
            else:
                out.append(
                    f"<code style='background:{code_bg};color:{fg};"
                    f"padding:1px 3px;border-radius:3px;'>"
                    f"{html.escape('$' + content + '$')}</code>"
                )
        else:
            uri = _latex_to_data_uri(content, display=False, fg_color=fg)
            if uri:
                out.append(f"<img src='{uri}' style='vertical-align:middle;'/>")
            else:
                out.append(f"<code>{html.escape('$' + content + '$')}</code>")
    return "".join(out)
def resolve_tex_engine(preferred: str = "auto") -> str | None:
    """Devuelve la ruta del ejecutable LaTeX según preferencia ('auto' u otro)."""
    pref = (preferred or "auto").strip()
    if pref and pref != "auto":
        return shutil.which(pref)
    for cand in ("xelatex", "pdflatex", "lualatex"):
        found = shutil.which(cand)
        if found:
            return found
    return None


def _compile_env() -> dict:
    """Entorno seguro para compilar .tex del usuario: impide escribir fuera de cwd."""
    env = dict(os.environ)
    env.update(openout_any="p")
    return env


def _run_tex_cmd(cmd: list[str], cwd: Path, timeout: float, cancel_cb=None) -> tuple[int, str, bool]:
    """Ejecuta un comando TeX sin bloquear pipes; soporta cancelación cooperativa."""
    import time as _time

    extra_kw = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if sys.platform == "win32" else {}
    )
    deadline = _time.monotonic() + timeout
    with tempfile.TemporaryFile(mode="w+b") as out_f:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=out_f,
            stderr=subprocess.STDOUT,
            env=_compile_env(),
            **extra_kw,
        )
        while proc.poll() is None:
            if cancel_cb and cancel_cb():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return -1, "Compilación cancelada por el usuario.", True
            if _time.monotonic() > deadline:
                proc.kill()
                proc.wait()
                return -2, f"Tiempo de espera agotado ({int(timeout)} s).", False
            _time.sleep(0.15)
        out_f.seek(0)
        raw = out_f.read()
    text = raw.decode("utf-8", errors="replace")
    return proc.returncode, text, False


def _read_log_tail(log_path: Path, fallback: str, max_lines: int = 40) -> str:
    src = fallback
    if log_path.is_file():
        try:
            src = log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    lines = [ln for ln in src.splitlines() if ln.strip()]
    return "\n".join(lines[-max_lines:]) if lines else "(sin salida de registro)"


def compile_tex_file(
    tex_path: str | Path,
    preferred_engine: str = "auto",
    timeout: float = 90.0,
    emit_cb=None,
    cancel_cb=None,
) -> dict:
    r"""Compila un .tex a PDF en su carpeta (conserva \input, imágenes y .bib relativos).

    Usa -no-shell-escape y openout_any='p'. Ejecuta bibtex/biber si el proyecto
    declara bibliografía y hace segunda pasada si es necesario.
    """
    src = Path(tex_path).resolve()
    if not src.is_file():
        return {"ok": False, "cancelled": False, "pdf": "", "engine": "", "log": f"No existe el archivo: {src}"}

    engine_path = resolve_tex_engine(preferred_engine)
    if not engine_path:
        return {
            "ok": False,
            "cancelled": False,
            "pdf": "",
            "engine": "",
            "log": (
                f"No se encontró el motor LaTeX «{preferred_engine}» en PATH."
                if preferred_engine and preferred_engine != "auto"
                else "No se detectó ningún motor LaTeX (xelatex, pdflatex o lualatex) en PATH."
            ),
        }

    engine_name = Path(engine_path).name
    workdir = src.parent
    pdf_path = src.with_suffix(".pdf")
    aux_path = src.with_suffix(".aux")
    bcf_path = src.with_suffix(".bcf")
    log_path = src.with_suffix(".log")
    cmd = [
        engine_path,
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-no-shell-escape",
        src.name,
    ]

    if emit_cb:
        emit_cb(1, 3, f"Compilando {src.name} con {engine_name} (pasada 1)…")
    rc, out, cancelled = _run_tex_cmd(cmd, workdir, timeout, cancel_cb)
    if cancelled:
        return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": out}
    if rc != 0:
        return {"ok": False, "cancelled": False, "pdf": "", "engine": engine_name, "log": _read_log_tail(log_path, out)}

    warnings: list[str] = []
    needs_rerun = False
    aux_txt = aux_path.read_text(encoding="utf-8", errors="ignore") if aux_path.is_file() else ""
    if bcf_path.is_file() and "\\abx@aux@" in aux_txt:
        biber = shutil.which("biber")
        if biber:
            if emit_cb:
                emit_cb(2, 3, f"Ejecutando biber para {src.stem}…")
            b_rc, b_out, cancelled = _run_tex_cmd([biber, src.stem], workdir, timeout, cancel_cb)
            if cancelled:
                return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": b_out}
            if b_rc != 0:
                warnings.append("biber reportó avisos; revisa el archivo .blg si faltan citas.")
            needs_rerun = True
    elif "\\bibdata{" in aux_txt and "\\abx@aux@" not in aux_txt:
        bibtex = shutil.which("bibtex")
        if bibtex:
            if emit_cb:
                emit_cb(2, 3, f"Ejecutando bibtex para {src.stem}…")
            b_rc, b_out, cancelled = _run_tex_cmd([bibtex, src.stem], workdir, timeout, cancel_cb)
            if cancelled:
                return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": b_out}
            if b_rc != 0:
                warnings.append("bibtex reportó avisos; revisa el archivo .blg si faltan citas.")
            needs_rerun = True

    if not needs_rerun and log_path.is_file():
        log_txt = log_path.read_text(encoding="utf-8", errors="ignore").lower()
        needs_rerun = ("rerun to get" in log_txt) or ("please rerun" in log_txt)

    if needs_rerun:
        if emit_cb:
            emit_cb(3, 3, f"Actualizando referencias con {engine_name} (pasada 2)…")
        rc2, out2, cancelled = _run_tex_cmd(cmd, workdir, timeout, cancel_cb)
        if cancelled:
            return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": out2}
        if rc2 != 0:
            return {"ok": False, "cancelled": False, "pdf": "", "engine": engine_name, "log": _read_log_tail(log_path, out2)}
        out = out2

    if not pdf_path.is_file():
        return {"ok": False, "cancelled": False, "pdf": "", "engine": engine_name, "log": _read_log_tail(log_path, out)}

    return {
        "ok": True,
        "cancelled": False,
        "pdf": str(pdf_path),
        "engine": engine_name,
        "log": "\n".join(warnings),
    }
