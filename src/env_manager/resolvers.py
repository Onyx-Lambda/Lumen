"""Resolución de binarios (LaTeX, Python, Rscript y Tesseract)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Mapping

from .models import EnvConfig, WhichFn
from .platform_paths import (
    _is_executable_file,
    _is_existing_file,
    _probe_binary_in_dirs,
    candidate_tinytex_bin_dirs,
    detect_platform_key,
    managed_quant_venv_dir,
    venv_python_path,
)


def _resolve_custom_executable(custom_path: str | None, *, plat: str) -> str | None:
    if not custom_path:
        return None
    p = Path(custom_path).expanduser()
    if plat == "win32":
        return str(p) if _is_existing_file(p) else None
    return str(p) if _is_executable_file(p) else None


def _resolve_latex_bin_with_source(
    name: str,
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    sys_platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[str | None, str]:
    cfg = (config or EnvConfig()).latex
    plat = detect_platform_key(sys_platform)
    if cfg.mode == "disabled":
        return None, "disabled"

    # 1. Ruta personalizada (si apunta a un archivo ejecutable o carpeta bin/)
    if cfg.custom_path:
        cp = Path(cfg.custom_path).expanduser()
        if cp.is_dir():
            hit = _probe_binary_in_dirs(name, [cp], plat=plat)
            if hit:
                return hit, "custom"
        else:
            # Si custom_path apunta directamente al ejecutable pedido
            if cp.stem.lower() == name.lower() or cp.name.lower() == name.lower():
                hit = _resolve_custom_executable(str(cp), plat=plat)
                if hit:
                    return hit, "custom"
            # O a otro binario del mismo directorio TeX (p. ej. pdflatex -> buscar biber al lado)
            sibling = _probe_binary_in_dirs(name, [cp.parent], plat=plat)
            if sibling:
                return sibling, "custom"

    tinytex_dirs = candidate_tinytex_bin_dirs(sys_platform=plat, home=home, env=env)

    # 2. Prioridad según modo elegido ("managed" busca TinyTeX primero; "system" busca PATH primero)
    if cfg.mode == "managed":
        managed_hit = _probe_binary_in_dirs(name, tinytex_dirs, plat=plat)
        if managed_hit:
            return managed_hit, "managed"
        sys_hit = which(name)
        if sys_hit:
            return sys_hit, "system"
        return None, "none"

    # modo == "system"
    sys_hit = which(name)
    if sys_hit:
        return sys_hit, "system"
    managed_hit = _probe_binary_in_dirs(name, tinytex_dirs, plat=plat)
    if managed_hit:
        return managed_hit, "managed"
    return None, "none"


def resolve_latex_bin(
    name: str,
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    sys_platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Resuelve un binario de LaTeX (``pdflatex``, ``xelatex``, ``lualatex``, ``bibtex``, ``biber``, ``tlmgr``)."""
    path, _ = _resolve_latex_bin_with_source(
        name,
        config,
        which=which,
        sys_platform=sys_platform,
        home=home,
        env=env,
    )
    return path


def _resolve_quant_python_with_source(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    data_dir: Path | str | None = None,
    sys_platform: str | None = None,
    current_python: str | None = None,
) -> tuple[str | None, str]:
    cfg = (config or EnvConfig()).quant_python
    plat = detect_platform_key(sys_platform)
    if cfg.mode == "disabled":
        return None, "disabled"

    # 1. Ruta personalizada (puede ser ejecutable python o carpeta venv)
    if cfg.custom_path:
        cp = Path(cfg.custom_path).expanduser()
        if cp.is_dir():
            cand = venv_python_path(cp, sys_platform=plat)
            hit = _resolve_custom_executable(str(cand), plat=plat)
            if hit:
                return hit, "custom"
        else:
            hit = _resolve_custom_executable(str(cp), plat=plat)
            if hit:
                return hit, "custom"

    managed_py = venv_python_path(managed_quant_venv_dir(data_dir), sys_platform=plat)
    managed_ok = _is_existing_file(managed_py) if plat == "win32" else _is_executable_file(managed_py)

    cur_py = (
        current_python
        if current_python is not None
        else (None if getattr(sys, "frozen", False) else sys.executable)
    )

    def _find_system_python() -> str | None:
        if cur_py and Path(cur_py).name.lower().startswith("python"):
            return cur_py
        for cmd in ("python3", "python"):
            hit = which(cmd)
            if hit:
                return hit
        return None

    if cfg.mode == "managed":
        if managed_ok:
            return str(managed_py), "managed"
        sys_py = _find_system_python()
        if sys_py:
            return sys_py, "system"
        return None, "none"

    sys_py = _find_system_python()
    if sys_py:
        return sys_py, "system"
    if managed_ok:
        return str(managed_py), "managed"
    return None, "none"


def resolve_quant_python(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    data_dir: Path | str | None = None,
    sys_platform: str | None = None,
    current_python: str | None = None,
) -> str | None:
    """Resuelve el intérprete Python para ejecutar scripts y SymPy en ``quant_ide``."""
    path, _ = _resolve_quant_python_with_source(
        config,
        which=which,
        data_dir=data_dir,
        sys_platform=sys_platform,
        current_python=current_python,
    )
    return path


def _resolve_rscript_with_source(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    sys_platform: str | None = None,
) -> tuple[str | None, str]:
    cfg = (config or EnvConfig()).quant_r
    plat = detect_platform_key(sys_platform)
    if cfg.mode == "disabled":
        return None, "disabled"
    if cfg.custom_path:
        cp = Path(cfg.custom_path).expanduser()
        if cp.is_dir():
            hit = _probe_binary_in_dirs("Rscript", [cp], plat=plat)
            if hit:
                return hit, "custom"
        else:
            hit = _resolve_custom_executable(str(cp), plat=plat)
            if hit:
                return hit, "custom"
    hit = which("Rscript")
    if hit:
        return hit, "system"
    return None, "none"


def resolve_rscript(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    sys_platform: str | None = None,
) -> str | None:
    """Resuelve el ejecutable ``Rscript`` si el motor R está habilitado."""
    path, _ = _resolve_rscript_with_source(config, which=which, sys_platform=sys_platform)
    return path


def _resolve_tesseract_with_source(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    sys_platform: str | None = None,
) -> tuple[str | None, str]:
    cfg = (config or EnvConfig()).ocr
    plat = detect_platform_key(sys_platform)
    if cfg.mode == "disabled":
        return None, "disabled"
    if cfg.custom_path:
        cp = Path(cfg.custom_path).expanduser()
        if cp.is_dir():
            hit = _probe_binary_in_dirs("tesseract", [cp], plat=plat)
            if hit:
                return hit, "custom"
        else:
            hit = _resolve_custom_executable(str(cp), plat=plat)
            if hit:
                return hit, "custom"
    hit = which("tesseract")
    if hit:
        return hit, "system"
    return None, "none"


def resolve_tesseract(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    sys_platform: str | None = None,
) -> str | None:
    """Resuelve el ejecutable ``tesseract`` para OCR."""
    path, _ = _resolve_tesseract_with_source(config, which=which, sys_platform=sys_platform)
    return path
