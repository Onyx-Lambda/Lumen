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

import env_manager  # [arfex-env-phase2]
from arfex_core import split_math
from theme import THEMES


_LATEX_CACHE_MAX = 256

_LATEX_CACHE: OrderedDict[str, str] = OrderedDict()

_LATEX_LOCK = threading.Lock()

_LATEX_ENGINE_CHECKED = False

_LATEX_ENGINE: str | None = None

_LATEX_ENGINE_CACHE_KEY: tuple[str, str | None] | None = None

def _normalize_hex_color(color: str | None, default: str = "111111") -> str:
    c = (color or "").strip().lstrip("#")
    if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        return c.upper()
    return default

def _prepend_bin_dir(env: dict, engine_path: str | None) -> dict:
    if not engine_path:
        return env
    bin_dir = str(Path(engine_path).parent)
    cur_path = env.get("PATH", "")
    parts = cur_path.split(os.pathsep) if cur_path else []
    if bin_dir and bin_dir not in parts:
        env["PATH"] = f"{bin_dir}{os.pathsep}{cur_path}" if cur_path else bin_dir
    return env

def _latex_env(engine_path: str | None = None) -> dict:
    env = dict(os.environ)
    env.update(openin_any="p", openout_any="p")
    return _prepend_bin_dir(env, engine_path)

def reset_latex_engine_cache() -> None:
    """Invalida la caché del motor LaTeX (p. ej. tras actualizar env_config.json)."""
    global _LATEX_ENGINE_CHECKED, _LATEX_ENGINE, _LATEX_ENGINE_CACHE_KEY
    with _LATEX_LOCK:
        _LATEX_ENGINE_CHECKED = False
        _LATEX_ENGINE = None
        _LATEX_ENGINE_CACHE_KEY = None

def _resolve_explicit_or_named_bin(name: str, cfg: env_manager.EnvConfig) -> str | None:
    if os.sep in name or "/" in name or "\\" in name:
        p = Path(name).expanduser()
        if p.is_file():
            return str(p)
        return shutil.which(name)
    return env_manager.resolve_latex_bin(name, cfg)

def _find_latex_engine() -> str | None:
    global _LATEX_ENGINE_CHECKED, _LATEX_ENGINE, _LATEX_ENGINE_CACHE_KEY
    cfg = env_manager.load_config()
    cache_key = (cfg.latex.mode, cfg.latex.custom_path)
    with _LATEX_LOCK:
        if _LATEX_ENGINE_CHECKED and _LATEX_ENGINE_CACHE_KEY == cache_key:
            return _LATEX_ENGINE
        _LATEX_ENGINE = None
        for engine in ("xelatex", "pdflatex"):
            found = env_manager.resolve_latex_bin(engine, cfg)
            if found:
                _LATEX_ENGINE = found
                break
        _LATEX_ENGINE_CHECKED = True
        _LATEX_ENGINE_CACHE_KEY = cache_key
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
        with tempfile.TemporaryDirectory(prefix="arfex_tex_") as tmp:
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
                env=_latex_env(engine),
                **extra_kw,
            )
            pdf_path = workdir / "formula.pdf"
            if res.returncode != 0 or not pdf_path.exists():
                return None
            import pymupdf  # noqa: PLC0415

            doc = pymupdf.open(str(pdf_path))
            try:
                pix = doc.load_page(0).get_pixmap(matrix=pymupdf.Matrix(3, 3), alpha=True)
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
    """Devuelve la ruta del ejecutable LaTeX según preferencia y env_config.json."""
    cfg = env_manager.load_config()
    pref = (preferred or "auto").strip()
    if pref and pref != "auto":
        return _resolve_explicit_or_named_bin(pref, cfg)
    for cand in ("xelatex", "pdflatex", "lualatex"):
        found = env_manager.resolve_latex_bin(cand, cfg)
        if found:
            return found
    return None


def _compile_env(engine_path: str | None = None) -> dict:
    """Entorno seguro para compilar .tex del usuario: impide escribir fuera de cwd."""
    env = dict(os.environ)
    env.update(openout_any="p")
    return _prepend_bin_dir(env, engine_path)


def _run_tex_cmd(
    cmd: list[str],
    cwd: Path,
    timeout: float,
    cancel_cb=None,
    env: dict | None = None,
) -> tuple[int, str, bool]:
    """Ejecuta un comando TeX sin bloquear pipes; soporta cancelación cooperativa."""
    import time as _time

    extra_kw = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if sys.platform == "win32" else {}
    )
    deadline = _time.monotonic() + timeout
    with tempfile.TemporaryFile(mode="w+b") as out_f:  # [arfex-hardening-4b]
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=out_f,
                stderr=subprocess.STDOUT,
                env=env if env is not None else _compile_env(),
                **extra_kw,
            )
        except OSError as exc:
            return 127, f"No se pudo ejecutar {cmd[0]}: {exc}", False
        try:
            while proc.poll() is None:
                if cancel_cb and cancel_cb():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            pass
                    return -1, "Compilación cancelada por el usuario.", True
                if _time.monotonic() > deadline:
                    proc.kill()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
                    return -2, f"Tiempo de espera agotado ({int(timeout)} s).", False
                _time.sleep(0.15)
        finally:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass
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
        return {
            "ok": False, "cancelled": False, "pdf": "", "engine": "",
            "log": f"No existe el archivo: {src}", "missing_packages": [],
            "diagnostics": [],
        }

    cfg = env_manager.load_config()
    engine_path = resolve_tex_engine(preferred_engine)
    if not engine_path:
        if cfg.latex.mode == "disabled":
            msg = "LaTeX está deshabilitado en la configuración de ArfeX (env_config.json)."
        elif preferred_engine and preferred_engine != "auto":
            msg = f"No se encontró el motor LaTeX «{preferred_engine}» en la ruta configurada ni en PATH."
        else:
            msg = env_manager.diagnose_capability("latex", cfg)
        return {
            "ok": False,
            "cancelled": False,
            "pdf": "",
            "engine": "",
            "log": msg,
            "missing_packages": [],
            "diagnostics": [],
        }

    def _extract_diagnostics(log_text: str, *, include_warnings: bool = True) -> list[dict]:
        from latex_errors import parse_latex_log

        return [
            {
                "severity": d.severity,
                "file": d.file,
                "line": d.line,
                "title": d.title,
                "message": d.message,
                "hint": d.hint,
                "raw": d.raw,
            }
            for d in parse_latex_log(log_text, include_warnings=include_warnings)
        ]

    def _failure_result(engine_nm: str, log_p: Path, fallback_out: str) -> dict:
        full_log = fallback_out
        if log_p.is_file():
            try:
                full_log = log_p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
        diag_payload = _extract_diagnostics(full_log, include_warnings=True)
        if not diag_payload and fallback_out and fallback_out != full_log:
            diag_payload = _extract_diagnostics(fallback_out, include_warnings=True)
        tail = _read_log_tail(log_p, fallback_out)
        tlmgr_path = env_manager.resolve_latex_bin("tlmgr", cfg)
        missing = env_manager.parse_missing_latex_packages(full_log, tlmgr_path=tlmgr_path)
        missing_payload = [
            {
                "filename": m.filename,
                "kind": m.kind,
                "suggestion_search_cmd": m.suggestion_search_cmd,
                "suggestion_install_cmd": m.suggestion_install_cmd,
            }
            for m in missing
        ]
        if missing:
            hints = [
                "",
                "---",
                "Archivos TeX faltantes detectados (verifica el paquete exacto antes de instalar):",
            ]
            for m in missing[:6]:
                hints.append(f"  - {m.filename}: {m.suggestion_search_cmd}")
            tail = tail + "\n" + "\n".join(hints)
        return {
            "ok": False,
            "cancelled": False,
            "pdf": "",
            "engine": engine_nm,
            "log": tail,
            "missing_packages": missing_payload,
            "diagnostics": diag_payload,
        }

    import os as _os
    import secrets as _secrets
    import shutil as _shutil
    import time as _t

    engine_name = Path(engine_path).name
    compile_env = _compile_env(engine_path)
    workdir = src.parent
    pdf_path = src.with_suffix(".pdf")
    log_path = src.with_suffix(".log")

    def _needs_safe_tex_name(filename: str) -> bool:
        stem = Path(filename).stem
        return (
            "  " in filename
            or filename != filename.strip()
            or stem != stem.strip()
            or filename.startswith("-")
            or any(ch in filename for ch in '\t\r\n#%&~^${}\\"\'')
        )

    staged = False
    stage_stem = ""
    run_tex = src
    if _needs_safe_tex_name(src.name):
        for _ in range(16):
            cand = f"_arfex_tmp_{_secrets.token_hex(4)}"
            if not any(workdir.glob(f"{cand}.*")):
                stage_stem = cand
                break
        if stage_stem:
            stage_tex = workdir / f"{stage_stem}.tex"
            try:
                _os.symlink(src, stage_tex)
            except (OSError, NotImplementedError):
                _shutil.copy2(src, stage_tex)
            run_tex = stage_tex
            staged = True

    job_stem = run_tex.stem
    job_pdf = run_tex.with_suffix(".pdf")
    job_aux = run_tex.with_suffix(".aux")
    job_bcf = run_tex.with_suffix(".bcf")
    job_log = run_tex.with_suffix(".log")
    started_at = _t.time()

    def _pick_log() -> Path:
        if job_log.is_file():
            return job_log
        texput = workdir / "texput.log"
        try:
            if texput.is_file() and texput.stat().st_mtime >= started_at - 1.0:
                return texput
        except OSError:
            pass
        return job_log

    cmd = [
        engine_path,
        "-interaction=nonstopmode",
        "-file-line-error",
        "-halt-on-error",
        "-no-shell-escape",
        run_tex.name,
    ]

    try:
        if emit_cb:
            emit_cb(1, 3, f"Compilando {src.name} con {engine_name} (pasada 1)…")
        rc, out, cancelled = _run_tex_cmd(cmd, workdir, timeout, cancel_cb, env=compile_env)
        if cancelled:
            return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": out, "missing_packages": [], "diagnostics": []}
        if rc != 0:
            return _failure_result(engine_name, _pick_log(), out)

        warnings: list[str] = []
        needs_rerun = False
        aux_txt = job_aux.read_text(encoding="utf-8", errors="ignore") if job_aux.is_file() else ""
        if job_bcf.is_file() and "\\abx@aux@" in aux_txt:
            biber = env_manager.resolve_latex_bin("biber", cfg)
            if biber:
                if emit_cb:
                    emit_cb(2, 3, f"Ejecutando biber para {src.stem}…")
                b_rc, b_out, cancelled = _run_tex_cmd([biber, job_stem], workdir, timeout, cancel_cb, env=compile_env)
                if cancelled:
                    return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": b_out, "missing_packages": [], "diagnostics": []}
                if b_rc != 0:
                    warnings.append("biber reportó avisos; revisa el archivo .blg si faltan citas.")
                needs_rerun = True
        elif "\\bibdata{" in aux_txt and "\\abx@aux@" not in aux_txt:
            bibtex = env_manager.resolve_latex_bin("bibtex", cfg)
            if bibtex:
                if emit_cb:
                    emit_cb(2, 3, f"Ejecutando bibtex para {src.stem}…")
                b_rc, b_out, cancelled = _run_tex_cmd([bibtex, job_stem], workdir, timeout, cancel_cb, env=compile_env)
                if cancelled:
                    return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": b_out, "missing_packages": [], "diagnostics": []}
                if b_rc != 0:
                    warnings.append("bibtex reportó avisos; revisa el archivo .blg si faltan citas.")
                needs_rerun = True

        if not needs_rerun and job_log.is_file():
            log_txt = job_log.read_text(encoding="utf-8", errors="ignore").lower()
            needs_rerun = ("rerun to get" in log_txt) or ("please rerun" in log_txt)

        if needs_rerun:
            if emit_cb:
                emit_cb(3, 3, f"Actualizando referencias con {engine_name} (pasada 2)…")
            rc2, out2, cancelled = _run_tex_cmd(cmd, workdir, timeout, cancel_cb, env=compile_env)
            if cancelled:
                return {"ok": False, "cancelled": True, "pdf": "", "engine": engine_name, "log": out2, "missing_packages": [], "diagnostics": []}
            if rc2 != 0:
                return _failure_result(engine_name, _pick_log(), out2)
            out = out2

        if not job_pdf.is_file():
            return _failure_result(engine_name, _pick_log(), out)

        ok_diags: list[dict] = []
        if job_log.is_file():
            try:
                ok_log = job_log.read_text(encoding="utf-8", errors="replace")
                ok_diags = _extract_diagnostics(ok_log, include_warnings=True)
            except OSError:
                ok_diags = []

        if staged:
            _os.replace(job_pdf, pdf_path)
            if job_log.is_file():
                try:
                    _os.replace(job_log, log_path)
                except OSError:
                    pass

        return {
            "ok": True,
            "cancelled": False,
            "pdf": str(pdf_path),
            "engine": engine_name,
            "log": "\n".join(warnings),
            "missing_packages": [],
            "diagnostics": ok_diags,
        }
    finally:
        if staged:
            for tmp_file in workdir.glob(f"{stage_stem}.*"):
                try:
                    tmp_file.unlink()
                except OSError:
                    pass
