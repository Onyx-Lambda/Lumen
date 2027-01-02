"""Diagnóstico y detección de capacidades del entorno."""
from __future__ import annotations

import platform as _platform
import shutil
from pathlib import Path
from typing import Any, Mapping, Sequence

from .models import (
    CapabilityReport,
    EnvConfig,
    EnvironmentReport,
    LATEX_BINARIES,
    LATEX_CORE_ENGINES,
    OCR_REQUIRED_LANGS,
    QUANT_DEFAULT_PACKAGES,
    QUANT_MINIMAL_PACKAGES,
    R_OPTIONAL_PACKAGES,
    RunnerFn,
    WhichFn,
)
from .platform_paths import _is_tinytex_root, candidate_tinytex_roots, detect_platform_key
from .probes import (
    _first_nonempty_line,
    _parse_tesseract_langs,
    _resolve_default_runner,
    check_perl_full,
    parse_requirements_file,
    probe_python_packages,
    probe_r_packages,
)
from .resolvers import (
    _resolve_latex_bin_with_source,
    _resolve_quant_python_with_source,
    _resolve_rscript_with_source,
    _resolve_tesseract_with_source,
)


def detect_latex(
    config: EnvConfig | None = None,
    *,
    which: WhichFn = shutil.which,
    runner: RunnerFn | None = None,
    sys_platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> CapabilityReport:
    """Diagnostica los motores LaTeX, gestor ``tlmgr``, TinyTeX y requisito ``perl``."""
    cfg = config or EnvConfig()
    if cfg.latex.mode == "disabled":
        return CapabilityReport(
            capability="latex",
            status="disabled",
            source="disabled",
            summary="LaTeX deshabilitado en la configuración.",
        )

    plat = detect_platform_key(sys_platform)
    found_bins: dict[str, str] = {}
    sources: dict[str, str] = {}
    for b in LATEX_BINARIES:
        path, src = _resolve_latex_bin_with_source(
            b,
            cfg,
            which=which,
            sys_platform=plat,
            home=home,
            env=env,
        )
        if path:
            found_bins[b] = path
            sources[b] = src

    tinytex_roots = [
        str(r)
        for r in candidate_tinytex_roots(sys_platform=plat, home=home, env=env)
        if _is_tinytex_root(r)
    ]

    warnings: list[str] = []
    perl_ok = True
    if plat != "win32" and ("tlmgr" in found_bins or cfg.latex.mode == "managed"):
        perl_ok, perl_warn = check_perl_full(which=which, runner=runner, sys_platform=plat)
        if not perl_ok and perl_warn:
            warnings.append(perl_warn)

    primary = next((found_bins[e] for e in ("pdflatex", "lualatex", "xelatex") if e in found_bins), None)
    primary_source = (
        next((sources[e] for e in ("pdflatex", "lualatex", "xelatex") if e in sources), "none")
        if primary
        else "none"
    )

    version: str | None = None
    if primary:
        run = runner or _resolve_default_runner()  # [arfex-env-phase2]
        rc, out, _ = run([primary, "--version"], 5.0)
        if rc == 0:
            version = _first_nonempty_line(out)

    missing: list[str] = []
    if not any(e in found_bins for e in LATEX_CORE_ENGINES):
        missing.extend(LATEX_CORE_ENGINES)
    else:
        for e in ("pdflatex", "lualatex"):
            if e not in found_bins:
                missing.append(e)
    if cfg.latex.include_biber and "biber" not in found_bins:
        missing.append("biber")

    if not primary:
        status = "missing"
        summary = "No se encontró ningún motor LaTeX (pdflatex, xelatex o lualatex)."
    elif cfg.latex.include_biber and "biber" not in found_bins:
        status = "partial"
        summary = "Motor LaTeX disponible, pero falta 'biber' requerido por tu configuración."
    elif "bibtex" not in found_bins and "biber" not in found_bins:
        status = "partial"
        missing.append("bibtex")
        summary = "Motor LaTeX disponible, pero no se encontró ni 'bibtex' ni 'biber'."
    elif not perl_ok and "tlmgr" in found_bins:
        status = "partial"
        summary = "Motor LaTeX disponible, pero 'perl' completo falta para operar tlmgr."
    else:
        status = "ready"
        engine_list = ", ".join(e for e in LATEX_CORE_ENGINES if e in found_bins)
        summary = f"LaTeX listo ({engine_list})."

    return CapabilityReport(
        capability="latex",
        status=status,
        resolved_path=primary,
        source=primary_source,
        version=version,
        available={
            "binaries": found_bins,
            "tinytex_roots": tinytex_roots,
            "perl_full": perl_ok,
        },
        missing=missing,
        warnings=warnings,
        summary=summary,
    )


def detect_quant_python(
    config: EnvConfig | None = None,
    *,
    requirements_path: Path | str | None = None,
    which: WhichFn = shutil.which,
    runner: RunnerFn | None = None,
    data_dir: Path | str | None = None,
    sys_platform: str | None = None,
    current_python: str | None = None,
) -> CapabilityReport:
    """Diagnostica el intérprete Python del IDE cuantitativo y sus paquetes."""
    cfg = config or EnvConfig()
    if cfg.quant_python.mode == "disabled":
        return CapabilityReport(
            capability="quant_python",
            status="disabled",
            source="disabled",
            summary="Motor cuantitativo Python deshabilitado en la configuración.",
        )

    plat = detect_platform_key(sys_platform)
    py_path, src = _resolve_quant_python_with_source(
        cfg,
        which=which,
        data_dir=data_dir,
        sys_platform=plat,
        current_python=current_python,
    )
    uv_path = which("uv")
    packages = (
        parse_requirements_file(requirements_path)
        if requirements_path is not None
        else list(QUANT_DEFAULT_PACKAGES)
    ) or list(QUANT_DEFAULT_PACKAGES)

    if not py_path:
        return CapabilityReport(
            capability="quant_python",
            status="missing",
            source="none",
            available={"packages": {}, "uv": uv_path},
            missing=list(packages),
            summary="No se encontró un intérprete Python para el IDE cuantitativo.",
        )

    version, pkg_map, err = probe_python_packages(py_path, packages, runner=runner)
    warnings: list[str] = []
    if err:
        warnings.append(f"No se pudo inspeccionar {py_path}: {err}")
        return CapabilityReport(
            capability="quant_python",
            status="partial",
            resolved_path=py_path,
            source=src,
            version=version,
            available={"packages": pkg_map, "uv": uv_path},
            missing=list(packages),
            warnings=warnings,
            summary="Python encontrado, pero falló la comprobación de paquetes cuantitativos.",
        )

    missing = [pkg for pkg, ok in pkg_map.items() if not ok]
    core_missing = [pkg for pkg in QUANT_MINIMAL_PACKAGES if pkg in missing]
    if not missing:
        status = "ready"
        summary = f"Entorno Python cuantitativo listo ({len(packages)}/{len(packages)} paquetes)."
    elif len(core_missing) == len(QUANT_MINIMAL_PACKAGES):
        status = "missing"
        summary = "Python encontrado, pero faltan los paquetes básicos (sympy, numpy, matplotlib)."
    else:
        status = "partial"
        summary = f"Python disponible, faltan paquetes: {', '.join(missing)}."

    return CapabilityReport(
        capability="quant_python",
        status=status,
        resolved_path=py_path,
        source=src,
        version=version,
        available={"packages": pkg_map, "uv": uv_path},
        missing=missing,
        warnings=warnings,
        summary=summary,
    )


def detect_quant_r(
    config: EnvConfig | None = None,
    *,
    packages: Sequence[str] = R_OPTIONAL_PACKAGES,
    which: WhichFn = shutil.which,
    runner: RunnerFn | None = None,
    sys_platform: str | None = None,
) -> CapabilityReport:
    """Diagnostica la disponibilidad opcional de ``Rscript`` y paquetes de economía."""
    cfg = config or EnvConfig()
    if cfg.quant_r.mode == "disabled":
        return CapabilityReport(
            capability="quant_r",
            status="disabled",
            source="disabled",
            summary="Motor alternativo R deshabilitado (opcional).",
        )

    r_path, src = _resolve_rscript_with_source(cfg, which=which, sys_platform=sys_platform)
    if not r_path:
        return CapabilityReport(
            capability="quant_r",
            status="missing",
            source="none",
            available={"packages": {}},
            missing=list(packages),
            summary="No se encontró 'Rscript' en el sistema (opcional para econometría en R).",
        )

    version, pkg_map, err = probe_r_packages(r_path, packages, runner=runner)
    warnings: list[str] = []
    if err:
        warnings.append(f"No se pudo consultar paquetes de R: {err}")
        return CapabilityReport(
            capability="quant_r",
            status="partial",
            resolved_path=r_path,
            source=src,
            version=version,
            available={"packages": pkg_map},
            missing=list(packages),
            warnings=warnings,
            summary="Rscript encontrado, pero falló la comprobación de paquetes.",
        )

    missing = [pkg for pkg, ok in pkg_map.items() if not ok]
    if not missing:
        status = "ready"
        summary = "R listo con paquetes opcionales instalados."
    else:
        status = "partial"
        summary = f"Rscript disponible; paquetes opcionales faltantes: {', '.join(missing)}."

    return CapabilityReport(
        capability="quant_r",
        status=status,
        resolved_path=r_path,
        source=src,
        version=version,
        available={"packages": pkg_map},
        missing=missing,
        warnings=warnings,
        summary=summary,
    )


def detect_ocr(
    config: EnvConfig | None = None,
    *,
    required_langs: Sequence[str] = OCR_REQUIRED_LANGS,
    which: WhichFn = shutil.which,
    runner: RunnerFn | None = None,
    sys_platform: str | None = None,
) -> CapabilityReport:
    """Diagnostica ``tesseract`` y los idiomas instalados mediante ``--list-langs``."""
    cfg = config or EnvConfig()
    if cfg.ocr.mode == "disabled":
        return CapabilityReport(
            capability="ocr",
            status="disabled",
            source="disabled",
            summary="OCR deshabilitado en la configuración.",
        )

    tess_path, src = _resolve_tesseract_with_source(cfg, which=which, sys_platform=sys_platform)
    if not tess_path:
        return CapabilityReport(
            capability="ocr",
            status="missing",
            source="none",
            available={"languages": []},
            missing=list(required_langs),
            summary="No se encontró 'tesseract' en el sistema.",
        )

    run = runner or _resolve_default_runner()
    version: str | None = None
    rc_ver, out_ver, err_ver = run([tess_path, "--version"], 5.0)
    if rc_ver == 0:
        version = _first_nonempty_line(out_ver or err_ver)

    rc_lang, out_lang, err_lang = run([tess_path, "--list-langs"], 5.0)
    warnings: list[str] = []
    if rc_lang != 0:
        warnings.append(
            f"No se pudo listar idiomas de Tesseract: {_first_nonempty_line(err_lang) or f'exit={rc_lang}'}"
        )
        return CapabilityReport(
            capability="ocr",
            status="partial",
            resolved_path=tess_path,
            source=src,
            version=version,
            available={"languages": []},
            missing=list(required_langs),
            warnings=warnings,
            summary="Tesseract encontrado, pero no se pudieron consultar los idiomas.",
        )

    langs = _parse_tesseract_langs(out_lang + "\n" + err_lang)
    missing = [lang for lang in required_langs if lang not in langs]
    if not missing:
        status = "ready"
        summary = f"OCR listo (idiomas requeridos: {', '.join(required_langs)})."
    else:
        status = "partial"
        summary = f"Tesseract disponible; faltan idiomas: {', '.join(missing)}."

    return CapabilityReport(
        capability="ocr",
        status=status,
        resolved_path=tess_path,
        source=src,
        version=version,
        available={"languages": langs},
        missing=missing,
        warnings=warnings,
        summary=summary,
    )


def detect_environment(
    config: EnvConfig | None = None,
    *,
    requirements_path: Path | str | None = None,
    which: WhichFn = shutil.which,
    runner: RunnerFn | None = None,
    data_dir: Path | str | None = None,
    sys_platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
    current_python: str | None = None,
) -> EnvironmentReport:
    """Ejecuta un diagnóstico completo de todas las capacidades opcionales de ArfeX."""
    cfg = config or EnvConfig()
    plat = detect_platform_key(sys_platform)
    latex_rep = detect_latex(
        cfg,
        which=which,
        runner=runner,
        sys_platform=plat,
        home=home,
        env=env,
    )
    py_rep = detect_quant_python(
        cfg,
        requirements_path=requirements_path,
        which=which,
        runner=runner,
        data_dir=data_dir,
        sys_platform=plat,
        current_python=current_python,
    )
    r_rep = detect_quant_r(
        cfg,
        which=which,
        runner=runner,
        sys_platform=plat,
    )
    ocr_rep = detect_ocr(
        cfg,
        which=which,
        runner=runner,
        sys_platform=plat,
    )
    tools = {
        "uv": which("uv"),
        "curl": which("curl"),
        "wget": which("wget"),
        "perl": which("perl"),
    }
    return EnvironmentReport(
        platform_key=plat,
        os_name=_platform.system(),
        arch=_platform.machine(),
        latex=latex_rep,
        quant_python=py_rep,
        quant_r=r_rep,
        ocr=ocr_rep,
        tools=tools,
    )


def diagnose_capability(
    capability: str,
    config: EnvConfig | None = None,
    **kwargs: Any,
) -> str:
    """Devuelve un mensaje corto en español listo para mostrar en diálogos o tooltips."""
    cfg = config or EnvConfig()
    if capability == "latex":
        rep = detect_latex(cfg, **{k: v for k, v in kwargs.items() if k in {"which", "runner", "sys_platform", "home", "env"}})
    elif capability == "quant_python":
        rep = detect_quant_python(
            cfg,
            **{k: v for k, v in kwargs.items() if k in {"requirements_path", "which", "runner", "data_dir", "sys_platform", "current_python"}},
        )
    elif capability == "quant_r":
        rep = detect_quant_r(cfg, **{k: v for k, v in kwargs.items() if k in {"packages", "which", "runner", "sys_platform"}})
    elif capability == "ocr":
        rep = detect_ocr(cfg, **{k: v for k, v in kwargs.items() if k in {"required_langs", "which", "runner", "sys_platform"}})
    else:
        raise ValueError(f"Capacidad desconocida: {capability!r}")

    if rep.warnings:
        return f"{rep.summary} {' '.join(rep.warnings)}"
    return rep.summary
