"""Detección de paquetes LaTeX faltantes y planes dry-run de instalación."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Sequence

from .models import (
    EnvironmentReport,
    InstallPlan,
    InstallStep,
    MissingLatexPackage,
    OCR_REQUIRED_LANGS,
    QUANT_DEFAULT_PACKAGES,
    QUANT_MINIMAL_PACKAGES,
    R_OPTIONAL_PACKAGES,
    TINYTEX_DEFAULT_CTAN_MIRROR,
    TINYTEX_FALLBACK_CTAN_MIRROR,
    TINYTEX_RELEASES_URL,
    TINYTEX_UNIX_INSTALL_URL,
    TINYTEX_WIN_INSTALL_URL,
    UV_UNIX_INSTALL_URL,
    UV_WIN_INSTALL_URL,
    VALID_TINYTEX_BUNDLES,
    _RE_FONT_DEF_MISSING,
    _RE_LATEX_FILE_NOT_FOUND,
    _RE_TEX_CANT_FIND_FILE,
)
from .platform_paths import candidate_tinytex_roots, detect_platform_key, managed_quant_venv_dir, venv_python_path
from .config import default_config_for_profile
from .probes import parse_requirements_file


def parse_missing_latex_packages(
    log_text: str,
    *,
    tlmgr_path: str | None = None,
) -> list[MissingLatexPackage]:
    """Analiza un ``.log`` de LaTeX y sugiere búsquedas/comandos ``tlmgr``.

    No ejecuta ningún comando ni afirma que el nombre del archivo coincida
    siempre con el nombre del paquete en CTAN (por ejemplo, ``times.sty``
    pertenece al paquete ``psnfss``).
    """
    if not log_text:
        return []

    results: list[MissingLatexPackage] = []
    seen: set[str] = set()
    if tlmgr_path:
        needs_quotes = any(ch.isspace() for ch in tlmgr_path) and not (
            tlmgr_path.startswith('"') and tlmgr_path.endswith('"')
        )
        tlmgr_cmd = f'"{tlmgr_path}"' if needs_quotes else tlmgr_path
    else:
        tlmgr_cmd = "tlmgr"

    # Unir saltos suaves típicos de líneas cortadas a 79 columnas en logs de TeX
    normalized_lines = log_text.splitlines()
    scan_candidates: list[str] = []
    for idx, line in enumerate(normalized_lines):
        scan_candidates.append(line)
        if idx + 1 < len(normalized_lines):
            nxt = normalized_lines[idx + 1].lstrip()
            scan_candidates.append(line.rstrip() + " " + nxt)
            scan_candidates.append(line.rstrip() + nxt)

    patterns = (
        _RE_LATEX_FILE_NOT_FOUND,
        _RE_TEX_CANT_FIND_FILE,
        _RE_FONT_DEF_MISSING,
    )
    for line in scan_candidates:
        for pat in patterns:
            for match in pat.finditer(line):
                filename = match.group(1)
                key = filename.lower()
                if key in seen:
                    continue
                seen.add(key)
                stem, ext = os.path.splitext(filename)
                kind = ext.lstrip(".").lower()
                # Barra inicial para coincidencia exacta en tlmgr search
                search_cmd = f'{tlmgr_cmd} search --global --file "/{filename}"'
                install_cmd = f"{tlmgr_cmd} install {stem}" if tlmgr_path else None
                results.append(
                    MissingLatexPackage(
                        filename=filename,
                        kind=kind,
                        suggestion_search_cmd=search_cmd,
                        suggestion_install_cmd=install_cmd,
                        raw_line=line.strip(),
                    )
                )
    return results


def build_tinytex_plan(
    *,
    sys_platform: str | None = None,
    include_biber: bool = False,
    bundle: str = "TinyTeX-1",
    has_perl: bool = True,
    target_dir: str | None = None,
    no_path: bool = False,
) -> InstallPlan:
    """Construye un plan ``dry-run`` para instalar TinyTeX en el espacio de usuario."""
    if bundle not in VALID_TINYTEX_BUNDLES:
        raise ValueError(f"Bundle inválido: {bundle!r}. Válidos: {', '.join(VALID_TINYTEX_BUNDLES)}")

    plat = detect_platform_key(sys_platform)
    default_target = target_dir or str(candidate_tinytex_roots(sys_platform=plat)[0])
    steps: list[InstallStep] = []
    warnings: list[str] = []
    notes: list[str] = [
        f"Fuente oficial: {TINYTEX_RELEASES_URL} (espejo CTAN por defecto: {TINYTEX_DEFAULT_CTAN_MIRROR}, respaldo: {TINYTEX_FALLBACK_CTAN_MIRROR}).",
        "No requiere permisos de administrador; puedes desinstalar TinyTeX borrando su carpeta.",
        "Cada año (alrededor de marzo-abril) TeX Live congela el repositorio anterior y puede ser necesario reinstalar/actualizar TinyTeX.",
    ]

    if plat == "win32":
        shell_hint = "powershell"
        env_ps = f"$env:TINYTEX_INSTALLER='{bundle}'; " if bundle != "TinyTeX-1" else ""
        cmd = (
            'powershell -NoProfile -Command "$ErrorActionPreference=\'Stop\'; '
            "$tmp=Join-Path $env:TEMP 'install-bin-windows.bat'; "
            f"Invoke-WebRequest -UseBasicParsing -Uri '{TINYTEX_WIN_INSTALL_URL}' -OutFile $tmp; "
            "$h=(Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower(); "
            "if($h -ne '<SHA256_OFICIAL>'){Remove-Item $tmp -Force; throw 'SHA-256 inválido'}; "
            f"{env_ps}cmd.exe /c $tmp; Remove-Item $tmp -Force\""
        )
        notes.append(
            "Reemplaza <SHA256_OFICIAL> con el hash SHA-256 verificado antes de ejecutar el script."
        )
        steps.append(
            InstallStep(
                title=f"Descargar e instalar {bundle} (Windows)",
                command=cmd,
                shell_hint=shell_hint,
                description="Descarga el wrapper oficial install-bin-windows.bat (requiere PowerShell) y despliega TinyTeX en %APPDATA%\\TinyTeX o %ProgramData%\\TinyTeX.",
                requires_network=True,
                requires_admin=False,
            )
        )
        notes.append(
            "Si %APPDATA% contiene espacios o caracteres no ASCII, TinyTeX se instala en %ProgramData%\\TinyTeX."
        )
    else:
        shell_hint = "sh"
        env_prefix = f"TINYTEX_INSTALLER={bundle} " if bundle != "TinyTeX-1" else ""
        sha_check = "shasum -a 256 -c -" if plat == "darwin" else "sha256sum -c -"
        sh_tail = "sh -s -- --no-path" if no_path else "sh"
        cmd = (
            f'(tmp="$(mktemp)" && trap \'rm -f "$tmp"\' EXIT && '
            f'curl -fsSL "{TINYTEX_UNIX_INSTALL_URL}" -o "$tmp" && '
            f'echo "<SHA256_OFICIAL>  $tmp" | {sha_check} && '
            f'{env_prefix}{sh_tail} < "$tmp")'
        )
        notes.append(
            "Reemplaza <SHA256_OFICIAL> con el hash SHA-256 verificado antes de ejecutar el script."
        )
        steps.append(
            InstallStep(
                title=f"Descargar e instalar {bundle} ({'macOS' if plat == 'darwin' else 'Linux'})",
                command=cmd,
                shell_hint=shell_hint,
                description=f"Ejecuta el instalador oficial de TinyTeX en {default_target}.",
                requires_network=True,
                requires_admin=False,
            )
        )
        if plat == "linux" and not has_perl:
            warnings.append(
                "No se detectó 'perl' completo (en Linux, 'perl-base' no incluye File::Find). "
                "Instala el paquete completo 'perl' con el gestor de tu distribución antes de instalar TinyTeX o usar tlmgr."
            )

    if include_biber:
        if plat == "win32":
            tlmgr_raw = f"{default_target}\\bin\\windows\\tlmgr.bat"
            tlmgr_hint = f'"{tlmgr_raw}"' if any(ch.isspace() for ch in tlmgr_raw) else tlmgr_raw
        else:
            tlmgr_hint = "tlmgr"
        steps.append(
            InstallStep(
                title="Instalar biber (para proyectos biblatex)",
                command=f"{tlmgr_hint} install biber",
                shell_hint="cmd" if plat == "win32" else "sh",
                description="Añade biber, que no suele incluirse en el paquete mínimo TinyTeX-1.",
                requires_network=True,
                requires_admin=False,
            )
        )
        notes.append("biber incrementa notablemente el tamaño respecto a TinyTeX-1 básico.")

    size_notes = {
        "TinyTeX-0": "Mínimo absoluto (infraonly, sin paquetes LaTeX; se descargan después con tlmgr).",
        "TinyTeX-1": "Aprox. 54 MB en Linux, 67 MB en macOS y 74 MB en Windows (suficiente para documentos básicos).",
        "TinyTeX": "Aprox. 153 MB en Linux, 173 MB en Windows y 210 MB en macOS (colección ampliada).",
        "TinyTeX-2": "TeX Live completo (alrededor de 1.8–2.0 GB o más); no recomendado como instalación mínima.",
    }
    return InstallPlan(
        capability="latex",
        title=f"Instalar TinyTeX ({bundle})",
        target_dir=default_target,
        steps=steps,
        requires_network=True,
        requires_admin=False,
        notes=notes,
        warnings=warnings,
        approx_size_note=size_notes[bundle],
    )


def build_quant_python_plan(
    *,
    sys_platform: str | None = None,
    data_dir: Path | str | None = None,
    venv_dir: Path | str | None = None,
    requirements_path: Path | str | None = None,
    minimal: bool = False,
    has_uv: bool = False,
    system_python: str | None = None,
) -> InstallPlan:
    """Construye un plan ``dry-run`` para crear el entorno cuantitativo aislado."""
    plat = detect_platform_key(sys_platform)
    target_venv = Path(venv_dir) if venv_dir is not None else managed_quant_venv_dir(data_dir)
    target_py = venv_python_path(target_venv, sys_platform=plat)
    shell_hint = "powershell" if plat == "win32" else "sh"

    if minimal:
        pkgs = list(QUANT_MINIMAL_PACKAGES)
        install_spec = " ".join(pkgs)
        desc_pkgs = ", ".join(pkgs)
    elif requirements_path is not None and Path(requirements_path).is_file():
        install_spec = f'-r "{requirements_path}"'
        parsed = parse_requirements_file(requirements_path)
        desc_pkgs = ", ".join(parsed) if parsed else str(requirements_path)
    else:
        pkgs = list(QUANT_DEFAULT_PACKAGES)
        install_spec = " ".join(pkgs)
        desc_pkgs = ", ".join(pkgs)

    steps: list[InstallStep] = []
    warnings: list[str] = []
    notes: list[str] = [
        f"El entorno queda aislado en {target_venv} sin modificar el Python del sistema.",
        "Puedes eliminarlo en cualquier momento borrando esa carpeta.",
    ]

    if not has_uv:
        if plat == "win32":
            uv_cmd = (
                'powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference=\'Stop\'; '
                "$tmp=Join-Path $env:TEMP 'uv-install.ps1'; "
                f"Invoke-WebRequest -UseBasicParsing -Uri '{UV_WIN_INSTALL_URL}' -OutFile $tmp; "
                "$h=(Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower(); "
                "if($h -ne '<SHA256_OFICIAL>'){Remove-Item $tmp -Force; throw 'SHA-256 inválido'}; "
                '& $tmp; Remove-Item $tmp -Force"'
            )
            notes.append(
                "En Windows se prefiere winget (astral-sh.uv); si usas el script, sustituye <SHA256_OFICIAL>."
            )
        else:
            sha_check = "shasum -a 256 -c -" if plat == "darwin" else "sha256sum -c -"
            uv_cmd = (
                f'(tmp="$(mktemp)" && trap \'rm -f "$tmp"\' EXIT && '
                f'curl -fsSL "{UV_UNIX_INSTALL_URL}" -o "$tmp" && '
                f'echo "<SHA256_OFICIAL>  $tmp" | {sha_check} && '
                f'sh "$tmp")'
            )
            notes.append(
                "Reemplaza <SHA256_OFICIAL> con el hash SHA-256 verificado de Astral antes de ejecutar el script."
            )
        steps.append(
            InstallStep(
                title="Instalar uv (gestor portable de Python y paquetes)",
                command=uv_cmd,
                shell_hint=shell_hint,
                description="Instala uv en tu usuario sin privilegios de administrador. uv puede descargar Python automáticamente si falta.",
                requires_network=True,
                requires_admin=False,
            )
        )

    steps.append(
        InstallStep(
            title="Crear entorno virtual aislado",
            command=f'uv venv "{target_venv}"',
            shell_hint=shell_hint,
            description="Crea un entorno virtual limpio exclusivo para el IDE cuantitativo de ArfeX.",
            requires_network=not bool(system_python),
            requires_admin=False,
        )
    )
    steps.append(
        InstallStep(
            title="Instalar paquetes cuantitativos",
            command=f'uv pip install --python "{target_py}" {install_spec}',
            shell_hint=shell_hint,
            description=f"Instala: {desc_pkgs}.",
            requires_network=True,
            requires_admin=False,
        )
    )

    if not has_uv and system_python:
        notes.append(
            f"Alternativa sin uv usando tu Python actual: \"{system_python}\" -m venv \"{target_venv}\" "
            f"&& \"{target_py}\" -m pip install {install_spec}"
        )
    elif not has_uv and not system_python:
        warnings.append("No se detectó Python en el sistema; se recomienda instalar uv para obtener uno aislado.")

    size_note = (
        "Perfil mínimo (sympy, numpy, matplotlib): tamaño moderado."
        if minimal
        else "Perfil completo (sympy, numpy, matplotlib, scipy, pandas, statsmodels): descarga mayor que el perfil mínimo."
    )
    return InstallPlan(
        capability="quant_python",
        title="Crear entorno cuantitativo aislado (Python)",
        target_dir=str(target_venv),
        steps=steps,
        requires_network=True,
        requires_admin=False,
        notes=notes,
        warnings=warnings,
        approx_size_note=size_note,
    )


def build_quant_r_plan(
    *,
    sys_platform: str | None = None,
    packages: Sequence[str] = R_OPTIONAL_PACKAGES,
) -> InstallPlan:
    """Construye una guía orientativa (sin automatizar gestores de administrador) para R."""
    plat = detect_platform_key(sys_platform)
    pkg_vec = ", ".join(f"'{p}'" for p in packages)
    steps: list[InstallStep] = []

    if plat == "darwin":
        steps.append(
            InstallStep(
                title="Instalar R (macOS con Homebrew)",
                command="brew install r",
                shell_hint="sh",
                description="Guía manual para instalar R base en macOS.",
                requires_network=True,
                requires_admin=False,
            )
        )
    elif plat == "win32":
        steps.append(
            InstallStep(
                title="Instalar R (Windows)",
                command="winget install --id RProject.R --exact",
                shell_hint="powershell",
                description="Guía manual orientativa (o descarga el instalador oficial desde CRAN). ArfeX no la ejecuta automáticamente.",
                requires_network=True,
                requires_admin=True,
            )
        )
    else:
        steps.extend(
            [
                InstallStep(
                    title="Debian / Ubuntu",
                    command="sudo apt install r-base",
                    shell_hint="sh",
                    description="Comando orientativo (requiere administrador; ArfeX nunca ejecuta sudo). Añade r-base-dev si vas a compilar paquetes de CRAN desde código fuente.",
                    requires_network=True,
                    requires_admin=True,
                ),
                InstallStep(
                    title="Arch Linux / Manjaro",
                    command="sudo pacman -S r",
                    shell_hint="sh",
                    description="Comando orientativo (requiere administrador; ArfeX nunca ejecuta sudo).",
                    requires_network=True,
                    requires_admin=True,
                ),
                InstallStep(
                    title="Fedora",
                    command="sudo dnf install R",
                    shell_hint="sh",
                    description="Comando orientativo (requiere administrador; ArfeX nunca ejecuta sudo).",
                    requires_network=True,
                    requires_admin=True,
                ),
            ]
        )

    steps.append(
        InstallStep(
            title="Instalar paquetes opcionales en el usuario",
            command=f'Rscript -e "install.packages(c({pkg_vec}), repos=\'https://cloud.r-project.org\')"',
            shell_hint="powershell" if plat == "win32" else "sh",
            description="Instala paquetes recomendados para gráficas y tablas de regresión en LaTeX.",
            requires_network=True,
            requires_admin=False,
        )
    )

    return InstallPlan(
        capability="quant_r",
        title="Instalar R (motor cuantitativo opcional)",
        target_dir=None,
        steps=steps,
        requires_network=True,
        requires_admin=(plat != "darwin"),
        notes=[
            "El cálculo simbólico (SymPy) permanece en el motor Python; R complementa econometría y tablas.",
            "ArfeX no ejecuta gestores de paquetes que requieran privilegios de administrador.",
        ],
    )


def build_ocr_plan(
    *,
    sys_platform: str | None = None,
    missing_langs: Sequence[str] = OCR_REQUIRED_LANGS,
) -> InstallPlan:
    """Construye una guía orientativa por SO para instalar Tesseract OCR y sus idiomas."""
    plat = detect_platform_key(sys_platform)
    langs = list(missing_langs) if missing_langs else list(OCR_REQUIRED_LANGS)
    lang_str = ", ".join(langs)
    steps: list[InstallStep] = []

    if plat == "darwin":
        steps.append(
            InstallStep(
                title="Instalar Tesseract e idiomas (macOS con Homebrew)",
                command="brew install tesseract tesseract-lang",
                shell_hint="sh",
                description=f"Instala Tesseract con soporte adicional de idiomas ({lang_str}).",
                requires_network=True,
                requires_admin=False,
            )
        )
    elif plat == "win32":
        steps.append(
            InstallStep(
                title="Instalar Tesseract (Windows)",
                command="winget install -e --id tesseract-ocr.tesseract",
                shell_hint="powershell",
                description=(
                    f"Guía manual orientativa (requiere confirmación/administrador; ArfeX no la ejecuta). "
                    f"Añade C:\\Program Files\\Tesseract-OCR al PATH. El instalador base incluye eng y osd; "
                    f"para idiomas adicionales ({lang_str}) selecciónalos o añade su archivo .traineddata."
                ),
                requires_network=True,
                requires_admin=True,
            )
        )
    else:
        deb_langs = " ".join(f"tesseract-ocr-{l}" for l in langs)
        arch_langs = " ".join(f"tesseract-data-{l}" for l in langs)
        fed_langs = " ".join(f"tesseract-langpack-{l}" for l in langs)
        steps.extend(
            [
                InstallStep(
                    title="Debian / Ubuntu",
                    command=f"sudo apt install tesseract-ocr {deb_langs}".strip(),
                    shell_hint="sh",
                    description="Comando orientativo (requiere administrador; ArfeX nunca ejecuta sudo).",
                    requires_network=True,
                    requires_admin=True,
                ),
                InstallStep(
                    title="Arch Linux / Manjaro",
                    command=f"sudo pacman -S tesseract {arch_langs}".strip(),
                    shell_hint="sh",
                    description="Comando orientativo (requiere administrador; ArfeX nunca ejecuta sudo).",
                    requires_network=True,
                    requires_admin=True,
                ),
                InstallStep(
                    title="Fedora",
                    command=f"sudo dnf install tesseract {fed_langs}".strip(),
                    shell_hint="sh",
                    description="Comando orientativo (requiere administrador; ArfeX nunca ejecuta sudo).",
                    requires_network=True,
                    requires_admin=True,
                ),
            ]
        )

    return InstallPlan(
        capability="ocr",
        title="Instalar Tesseract OCR",
        target_dir=None,
        steps=steps,
        requires_network=True,
        requires_admin=(plat != "darwin"),
        notes=[
            f"Idiomas recomendados para ArfeX: {lang_str}.",
            "ArfeX no ejecuta comandos con sudo ni instaladores de sistema automáticamente.",
        ],
    )


def build_all_plans_for_profile(
    profile: str,
    report: EnvironmentReport | None = None,
    *,
    sys_platform: str | None = None,
    data_dir: Path | str | None = None,
    requirements_path: Path | str | None = None,
) -> list[InstallPlan]:
    """Devuelve solo los planes necesarios según el perfil y lo que falta en ``report``."""
    cfg = default_config_for_profile(profile)
    plat = report.platform_key if report is not None else detect_platform_key(sys_platform)
    has_uv = bool(report.tools.get("uv")) if report is not None else False
    has_perl = bool(report.latex.available.get("perl_full", True)) if report is not None else True

    plans: list[InstallPlan] = []
    if profile in ("escritura", "completo"):
        if report is None or report.latex.status != "ready":
            plans.append(
                build_tinytex_plan(
                    sys_platform=plat,
                    include_biber=cfg.latex.include_biber,
                    bundle="TinyTeX-1",
                    has_perl=has_perl,
                )
            )
    if profile in ("cuantitativo", "completo"):
        if report is None or report.quant_python.status != "ready":
            plans.append(
                build_quant_python_plan(
                    sys_platform=plat,
                    data_dir=data_dir,
                    requirements_path=requirements_path,
                    minimal=(profile == "cuantitativo" and requirements_path is None),
                    has_uv=has_uv,
                )
            )
        if report is None or report.quant_r.status == "missing":
            plans.append(build_quant_r_plan(sys_platform=plat))
    if profile in ("escritura", "completo"):
        if report is None or report.ocr.status != "ready":
            missing_langs = (
                report.ocr.missing if report is not None and report.ocr.missing else OCR_REQUIRED_LANGS
            )
            plans.append(build_ocr_plan(sys_platform=plat, missing_langs=missing_langs))
    return plans
