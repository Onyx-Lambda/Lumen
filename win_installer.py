"""Ejecutor opcional de instalación guiada para Windows (solo tras acción explícita del usuario)."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import env_manager as em

LogFn = Callable[[str], None]

WINGET_UV_ID = "astral-sh.uv"
WINGET_R_ID = "RProject.R"
WINGET_TESSERACT_ID = "tesseract-ocr.tesseract"
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_LANG_RE = re.compile(r"^[a-z]{2,3}(?:_[a-zA-Z0-9]+)?$")
_REF_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_MUTABLE_REFS = frozenset({"main", "master", "head", "latest"})
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024  # 100 MiB

TESSDATA_FAST_BASE_URL = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast"
# Fijar únicamente a un tag/commit inmutable (o definir ARFEX_TESSDATA_REF).
# Nunca usar ramas mutables como "main".
TESSDATA_FAST_REF = ""

# Registro fail-closed de hashes SHA-256 oficiales (64 hex).
# Claves soportadas:
#   - "tinytex_win_bat"
#   - "uv_win_ps1"
#   - "tessdata:<lang>" (p. ej. "tessdata:spa", "tessdata:eng")
# Mientras una entrada falte, run_windows_step rechaza descargar o ejecutar ese artefacto.
EXPECTED_DOWNLOAD_SHA256: dict[str, str] = {}


@dataclass
class WinInstallStep:
    """Paso individual ejecutable bajo demanda en Windows."""

    step_id: str
    capability: str
    title: str
    description: str
    kind: str  # "tinytex" | "tinytex_biber" | "uv_install" | "uv_venv" | "winget" | "tessdata"
    command: list[str] = field(default_factory=list)
    requires_network: bool = True
    requires_admin: bool = False
    bundle: str = "TinyTeX-1"
    target_dir: str | None = None
    packages: list[str] = field(default_factory=list)
    requirements_path: str | None = None
    langs: list[str] = field(default_factory=list)
    display_command: str = ""
    expected_sha256: dict[str, str] = field(default_factory=dict)


@dataclass
class StepResult:
    step_id: str
    ok: bool
    message: str
    returncode: int | None = None


def _creation_flags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _winget_args(package_id: str) -> list[str]:
    return [
        "winget",
        "install",
        "--id",
        package_id,
        "--exact",
        "--accept-source-agreements",
        "--accept-package-agreements",
        "--disable-interactivity",
    ]


def detect_winget(*, which: Callable[[str], str | None] = shutil.which) -> str | None:
    return which("winget") or which("winget.exe")


def find_windows_uv(
    *,
    which: Callable[[str], str | None] = shutil.which,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    hit = which("uv") or which("uv.exe")
    if hit:
        return hit
    env = os.environ if environ is None else environ
    candidates = []
    if env.get("LOCALAPPDATA"):
        candidates.append(Path(env["LOCALAPPDATA"]) / "Microsoft" / "WinGet" / "Links" / "uv.exe")
    if env.get("USERPROFILE"):
        candidates.append(Path(env["USERPROFILE"]) / ".local" / "bin" / "uv.exe")
        candidates.append(Path(env["USERPROFILE"]) / ".cargo" / "bin" / "uv.exe")
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def find_windows_tesseract(
    *,
    which: Callable[[str], str | None] = shutil.which,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    hit = which("tesseract") or which("tesseract.exe")
    if hit:
        return hit
    env = os.environ if environ is None else environ
    for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = env.get(key)
        if not base:
            continue
        sub = Path(base) / ("Programs/Tesseract-OCR" if key == "LOCALAPPDATA" else "Tesseract-OCR")
        cand = sub / "tesseract.exe"
        if cand.is_file():
            return str(cand)
    return None


def find_windows_tlmgr(
    *,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    env = os.environ if environ is None else environ
    roots = list(em.candidate_tinytex_roots(sys_platform="win32"))
    for key in ("APPDATA", "ProgramData"):
        val = env.get(key)
        if val:
            roots.append(Path(val) / "TinyTeX")
    for root in roots:
        for rel in ("bin/windows/tlmgr.bat", "bin/win32/tlmgr.bat"):
            cand = Path(root) / rel
            if cand.is_file():
                return str(cand)
    return None


def build_windows_install_steps(
    profile: str,
    report: em.EnvironmentReport | None = None,
    *,
    data_dir: Path | str | None = None,
    requirements_path: Path | str | None = None,
    which: Callable[[str], str | None] = shutil.which,
    environ: Mapping[str, str] | None = None,
) -> list[WinInstallStep]:
    """Arma la lista ordenada de pasos pendientes en Windows según ``profile`` y ``report``."""
    cfg = em.default_config_for_profile(profile)
    if profile == "base":
        return []

    has_winget = bool(detect_winget(which=which))
    has_uv = bool(
        (report is not None and report.tools.get("uv"))
        or find_windows_uv(which=which, environ=environ)
    )
    steps: list[WinInstallStep] = []

    # 1) LaTeX (TinyTeX)
    if profile in ("escritura", "completo"):
        if report is None or report.latex.status != "ready":
            target = str(em.candidate_tinytex_roots(sys_platform="win32")[0])
            steps.append(
                WinInstallStep(
                    step_id="latex_tinytex",
                    capability="latex",
                    title="Instalar TinyTeX (LaTeX ligero)",
                    description=(
                        "Descarga el instalador oficial de TinyTeX y lo despliega en tu usuario "
                        "(%APPDATA%\\TinyTeX o %ProgramData%\\TinyTeX). Aprox. 74 MB."
                    ),
                    kind="tinytex",
                    bundle="TinyTeX-1",
                    target_dir=target,
                    requires_network=True,
                    requires_admin=False,
                    display_command=f"install-bin-windows.bat (TINYTEX_INSTALLER=TinyTeX-1) -> {em.TINYTEX_WIN_INSTALL_URL}",
                )
            )
            if cfg.latex.include_biber:
                steps.append(
                    WinInstallStep(
                        step_id="latex_biber",
                        capability="latex",
                        title="Instalar biber (bibliografía biblatex)",
                        description="Añade biber mediante tlmgr.bat (recomendado para proyectos de tesis).",
                        kind="tinytex_biber",
                        target_dir=target,
                        requires_network=True,
                        requires_admin=False,
                        display_command="tlmgr.bat install biber",
                    )
                )
    elif profile == "cuantitativo":
        if report is None or report.latex.status != "ready":
            target = str(em.candidate_tinytex_roots(sys_platform="win32")[0])
            steps.append(
                WinInstallStep(
                    step_id="latex_tinytex",
                    capability="latex",
                    title="Instalar TinyTeX (LaTeX básico)",
                    description="Necesario para compilar reportes y gráficas TikZ desde el perfil cuantitativo (~74 MB).",
                    kind="tinytex",
                    bundle="TinyTeX-1",
                    target_dir=target,
                    requires_network=True,
                    requires_admin=False,
                    display_command=f"install-bin-windows.bat (TINYTEX_INSTALLER=TinyTeX-1) -> {em.TINYTEX_WIN_INSTALL_URL}",
                )
            )

    # 2) Python cuantitativo (uv + venv gestionado sin tocar sys.executable)
    if profile in ("cuantitativo", "completo"):
        if report is None or report.quant_python.status != "ready":
            venv_dir = em.managed_quant_venv_dir(data_dir)
            if not has_uv:
                if has_winget:
                    cmd = _winget_args(WINGET_UV_ID)
                    desc = "Instala uv con winget para gestionar Python y paquetes sin afectar tu sistema."
                    disp = " ".join(cmd)
                else:
                    cmd = [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-Command",
                        "$ErrorActionPreference='Stop'; "
                        "$tmp=Join-Path $env:TEMP 'uv-install.ps1'; "
                        f"Invoke-WebRequest -UseBasicParsing -Uri '{em.UV_WIN_INSTALL_URL}' -OutFile $tmp; "
                        "$h=(Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower(); "
                        "if($h -ne '<SHA256_OFICIAL>'){Remove-Item $tmp -Force; throw 'SHA-256 inválido'}; "
                        "& $tmp; Remove-Item $tmp -Force",
                    ]
                    desc = (
                        "winget no está disponible; descarga el script oficial de Astral "
                        "y exige SHA-256 fijado ('uv_win_ps1') antes de ejecutarlo."
                    )
                    disp = (
                        f"Descargar y verificar SHA-256 de {em.UV_WIN_INSTALL_URL} "
                        "antes de ejecutar (sin irm|iex)"
                    )
                steps.append(
                    WinInstallStep(
                        step_id="quant_uv",
                        capability="quant_python",
                        title="Instalar uv (gestor de Python aislado)",
                        description=desc,
                        kind="uv_install",
                        command=cmd,
                        requires_network=True,
                        requires_admin=False,
                        display_command=disp,
                    )
                )

            use_req = (
                profile == "completo"
                and requirements_path is not None
                and Path(requirements_path).is_file()
            )
            if profile == "cuantitativo":
                pkgs = list(em.QUANT_MINIMAL_PACKAGES)
                req_str = None
                pkg_label = ", ".join(pkgs)
            elif use_req:
                req_path = Path(requirements_path)  # type: ignore[arg-type]
                pkgs = em.parse_requirements_file(req_path) or list(em.QUANT_DEFAULT_PACKAGES)
                req_str = str(req_path)
                pkg_label = f"-r {req_path.name}"
            else:
                pkgs = list(em.QUANT_DEFAULT_PACKAGES)
                req_str = None
                pkg_label = ", ".join(pkgs)

            steps.append(
                WinInstallStep(
                    step_id="quant_python_venv",
                    capability="quant_python",
                    title="Crear entorno Python cuantitativo",
                    description=f"Crea {venv_dir} con uv e instala: {pkg_label}.",
                    kind="uv_venv",
                    target_dir=str(venv_dir),
                    packages=pkgs,
                    requirements_path=req_str,
                    requires_network=True,
                    requires_admin=False,
                    display_command=f'uv venv "{venv_dir}" && uv pip install {pkg_label}',
                )
            )

        # 3) R cuantitativo (opcional, winget / UAC)
        if report is None or report.quant_r.status == "missing":
            cmd = _winget_args(WINGET_R_ID)
            steps.append(
                WinInstallStep(
                    step_id="quant_r_winget",
                    capability="quant_r",
                    title="Instalar R (motor cuantitativo opcional)",
                    description=(
                        "Ejecuta winget para instalar R desde CRAN. Puede solicitar confirmación "
                        "de administrador (UAC)."
                        if has_winget
                        else "Requiere winget (Microsoft App Installer) o instalar R manualmente desde CRAN."
                    ),
                    kind="winget",
                    command=cmd,
                    requires_network=True,
                    requires_admin=True,
                    display_command=" ".join(cmd),
                )
            )

    # 4) Tesseract OCR + idiomas spa/eng
    if profile in ("escritura", "completo"):
        if report is None or report.ocr.status != "ready":
            has_tess_bin = bool(find_windows_tesseract(which=which, environ=environ))
            if report is None or report.ocr.status == "missing" or not has_tess_bin:
                cmd = _winget_args(WINGET_TESSERACT_ID)
                steps.append(
                    WinInstallStep(
                        step_id="ocr_tesseract_winget",
                        capability="ocr",
                        title="Instalar Tesseract OCR",
                        description=(
                            f"Instala el paquete oficial {WINGET_TESSERACT_ID} mediante winget. "
                            "Puede mostrar confirmación de administrador (UAC)."
                            if has_winget
                            else "Requiere winget (Microsoft App Installer) o el instalador manual de Tesseract."
                        ),
                        kind="winget",
                        command=cmd,
                        requires_network=True,
                        requires_admin=True,
                        display_command=" ".join(cmd),
                    )
                )

            missing_langs = (
                list(report.ocr.missing)
                if report is not None and report.ocr.missing
                else list(em.OCR_REQUIRED_LANGS)
            )
            if missing_langs:
                steps.append(
                    WinInstallStep(
                        step_id="ocr_tessdata",
                        capability="ocr",
                        title=f"Descargar idiomas OCR ({', '.join(missing_langs)})",
                        description=(
                            "Descarga modelos rápidos (.traineddata) desde tesseract-ocr/tessdata_fast "
                            "usando una referencia inmutable y verificación SHA-256."
                        ),
                        kind="tessdata",
                        langs=missing_langs,
                        requires_network=True,
                        requires_admin=False,
                        display_command=f"{TESSDATA_FAST_BASE_URL}/<ref-inmutable>/{{{'|'.join(missing_langs)}}}.traineddata (SHA-256 requerido)",
                    )
                )

    return steps


def _run_subprocess(
    cmd: list[str],
    *,
    env: dict[str, str] | None = None,
    cwd: str | None = None,
    timeout: int = 900,
    on_log: LogFn | None = None,
) -> subprocess.CompletedProcess[str]:
    if on_log:
        on_log(f"$ {' '.join(cmd)}")
    proc = subprocess.run(
        cmd,
        env=env,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_creation_flags(),
    )
    if on_log and proc.stdout:
        for line in proc.stdout.splitlines():
            on_log(line)
    return proc


def _validate_sha256(digest: str | None) -> str | None:
    if not isinstance(digest, str):
        return None
    cleaned = digest.strip().lower()
    return cleaned if _SHA256_RE.fullmatch(cleaned) else None


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _resolve_expected_sha256(
    key: str,
    *,
    step: WinInstallStep | None = None,
    manifest: Mapping[str, str] | None = None,
) -> str | None:
    for source in (manifest, step.expected_sha256 if step is not None else None, EXPECTED_DOWNLOAD_SHA256):
        if source and key in source:
            valid = _validate_sha256(source[key])
            if valid:
                return valid
    return None


def _resolve_tessdata_ref(
    ref_override: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
) -> str:
    env = os.environ if environ is None else environ
    raw = (
        ref_override
        if ref_override is not None
        else (env.get("ARFEX_TESSDATA_REF") or TESSDATA_FAST_REF)
    ).strip()
    if not raw:
        raise ValueError(
            "Falta una referencia inmutable para tessdata_fast (define TESSDATA_FAST_REF "
            "o la variable de entorno ARFEX_TESSDATA_REF con un tag o commit SHA)."
        )
    if raw.lower() in _MUTABLE_REFS or not _REF_RE.fullmatch(raw):
        raise ValueError(
            f"Referencia de tessdata_fast no permitida ({raw!r}): usa un tag de release "
            "o commit SHA inmutable, nunca una rama mutable."
        )
    return raw


def validate_tessdata_lang(lang: str) -> str:
    if not isinstance(lang, str) or not _LANG_RE.fullmatch(lang):
        raise ValueError(f"Código de idioma OCR inválido: {lang!r}")
    return lang


def _download_file(
    url: str,
    dest: Path,
    *,
    timeout: int = 120,
    expected_sha256: str | None = None,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> str:
    """Descarga por HTTPS con escritura atómica, límite de tamaño y SHA-256 opcional."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError(f"Solo se permiten descargas HTTPS (recibido: {url!r}).")
    if dest.is_symlink():
        raise ValueError(f"Destino rechazado por ser enlace simbólico: {dest}")

    expected_norm: str | None = None
    if expected_sha256 is not None:
        expected_norm = _validate_sha256(expected_sha256)
        if not expected_norm:
            raise ValueError(f"Hash SHA-256 esperado inválido: {expected_sha256!r}")

    req = urllib.request.Request(url, headers={"User-Agent": "ArfeX-Windows-Setup"})
    tmp_path: Path | None = None
    hasher = hashlib.sha256()
    total = 0
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=dest.parent,
            prefix=f".{dest.name}.",
            suffix=".part",
            delete=False,
        ) as tmp_fh:
            tmp_path = Path(tmp_fh.name)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(
                            f"La descarga excedió el límite de {max_bytes} bytes: {url}"
                        )
                    hasher.update(chunk)
                    tmp_fh.write(chunk)
        digest = hasher.hexdigest()
        if expected_norm is not None and not hmac.compare_digest(digest, expected_norm):
            raise ValueError(
                f"Verificación SHA-256 fallida para {url} "
                f"(esperado {expected_norm[:12]}…, recibido {digest[:12]}…)."
            )
        if dest.is_symlink():
            raise ValueError(f"Destino rechazado por ser enlace simbólico: {dest}")
        os.replace(tmp_path, dest)
        tmp_path = None
        return digest
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass


def run_windows_step(
    step: WinInstallStep,
    *,
    on_log: LogFn | None = None,
    which: Callable[[str], str | None] = shutil.which,
    environ: Mapping[str, str] | None = None,
    sha256_manifest: Mapping[str, str] | None = None,
    tessdata_ref: str | None = None,
) -> StepResult:
    """Ejecuta un ``WinInstallStep`` concreto. Pensado para correr dentro de un QThread."""
    env = dict(os.environ if environ is None else environ)
    try:
        if step.kind == "tinytex":
            if step.bundle not in em.VALID_TINYTEX_BUNDLES:
                return StepResult(step.step_id, False, f"Bundle TinyTeX inválido: {step.bundle!r}.")
            expected = _resolve_expected_sha256("tinytex_win_bat", step=step, manifest=sha256_manifest)
            if not expected:
                return StepResult(
                    step.step_id,
                    False,
                    "Instalación bloqueada (fail-closed): falta el SHA-256 fijado para "
                    "'tinytex_win_bat' (install-bin-windows.bat).",
                )
            with tempfile.TemporaryDirectory(prefix="arfex_tinytex_") as tmp:
                bat_path = Path(tmp) / "install-bin-windows.bat"
                if on_log:
                    on_log(f"Descargando y verificando {em.TINYTEX_WIN_INSTALL_URL}...")
                _download_file(em.TINYTEX_WIN_INSTALL_URL, bat_path, expected_sha256=expected)
                env["TINYTEX_INSTALLER"] = step.bundle
                proc = _run_subprocess(
                    ["cmd.exe", "/c", str(bat_path)],
                    env=env,
                    cwd=tmp,
                    timeout=1200,
                    on_log=on_log,
                )
            ok = proc.returncode == 0
            return StepResult(
                step.step_id,
                ok,
                "TinyTeX instalado." if ok else f"TinyTeX falló (código {proc.returncode}).",
                proc.returncode,
            )

        if step.kind == "tinytex_biber":
            tlmgr = find_windows_tlmgr(environ=env)
            if not tlmgr:
                return StepResult(
                    step.step_id,
                    False,
                    "No se encontró tlmgr.bat tras instalar TinyTeX.",
                )
            proc = _run_subprocess(
                ["cmd.exe", "/c", tlmgr, "install", "biber"],
                env=env,
                timeout=600,
                on_log=on_log,
            )
            ok = proc.returncode == 0
            return StepResult(
                step.step_id,
                ok,
                "biber instalado." if ok else f"tlmgr install biber falló (código {proc.returncode}).",
                proc.returncode,
            )

        if step.kind == "winget" or (step.kind == "uv_install" and step.command and step.command[0] == "winget"):
            if not detect_winget(which=which):
                return StepResult(
                    step.step_id,
                    False,
                    "winget no está disponible en este equipo. Instala 'Instalador de aplicación' desde Microsoft Store o usa la guía manual.",
                )
            proc = _run_subprocess(step.command, env=env, timeout=900, on_log=on_log)
            ok = proc.returncode == 0
            return StepResult(
                step.step_id,
                ok,
                f"{step.title} completado." if ok else f"winget devolvió código {proc.returncode}.",
                proc.returncode,
            )

        if step.kind == "uv_install":
            expected = _resolve_expected_sha256("uv_win_ps1", step=step, manifest=sha256_manifest)
            if not expected:
                return StepResult(
                    step.step_id,
                    False,
                    "Instalación bloqueada (fail-closed): falta el SHA-256 fijado para "
                    "'uv_win_ps1' (uv/install.ps1). Instala uv mediante winget (astral-sh.uv) "
                    "o fija el hash oficial.",
                )
            with tempfile.TemporaryDirectory(prefix="arfex_uv_") as tmp:
                ps1_path = Path(tmp) / "install.ps1"
                if on_log:
                    on_log(f"Descargando y verificando {em.UV_WIN_INSTALL_URL}...")
                _download_file(em.UV_WIN_INSTALL_URL, ps1_path, expected_sha256=expected)
                proc = _run_subprocess(
                    [
                        "powershell",
                        "-NoProfile",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-File",
                        str(ps1_path),
                    ],
                    env=env,
                    cwd=tmp,
                    timeout=300,
                    on_log=on_log,
                )
            ok = proc.returncode == 0
            return StepResult(
                step.step_id,
                ok,
                "uv instalado." if ok else f"No se pudo instalar uv (código {proc.returncode}).",
                proc.returncode,
            )

        if step.kind == "uv_venv":
            uv_bin = find_windows_uv(which=which, environ=env)
            if not uv_bin:
                return StepResult(
                    step.step_id,
                    False,
                    "No se encontró uv.exe. Ejecuta primero el paso 'Instalar uv' o reinicia ArfeX.",
                )
            if not step.target_dir:
                return StepResult(step.step_id, False, "Falta el directorio destino del entorno virtual.")
            venv_dir = Path(step.target_dir)
            venv_py = em.venv_python_path(venv_dir, sys_platform="win32")
            p1 = _run_subprocess([uv_bin, "venv", str(venv_dir)], env=env, timeout=300, on_log=on_log)
            if p1.returncode != 0:
                return StepResult(step.step_id, False, f"uv venv falló (código {p1.returncode}).", p1.returncode)

            if step.requirements_path and Path(step.requirements_path).is_file():
                pip_cmd = [uv_bin, "pip", "install", "--python", str(venv_py), "-r", step.requirements_path]
            else:
                pip_cmd = [uv_bin, "pip", "install", "--python", str(venv_py), *step.packages]
            p2 = _run_subprocess(pip_cmd, env=env, timeout=900, on_log=on_log)
            ok = p2.returncode == 0
            return StepResult(
                step.step_id,
                ok,
                "Entorno cuantitativo listo." if ok else f"uv pip install falló (código {p2.returncode}).",
                p2.returncode,
            )

        if step.kind == "tessdata":
            tess = find_windows_tesseract(which=which, environ=env)
            if not tess:
                return StepResult(
                    step.step_id,
                    False,
                    "No se encontró tesseract.exe para ubicar la carpeta tessdata.",
                )
            tessdata_dir = Path(tess).resolve().parent / "tessdata"
            if not tessdata_dir.is_dir():
                return StepResult(
                    step.step_id,
                    False,
                    f"No existe la carpeta de idiomas: {tessdata_dir}",
                )
            resolved_dir = tessdata_dir.resolve()
            for raw_lang in step.langs:
                lang = validate_tessdata_lang(raw_lang)
                dest = tessdata_dir / f"{lang}.traineddata"
                if dest.is_symlink():
                    return StepResult(
                        step.step_id,
                        False,
                        f"Se rechazó enlace simbólico en la ruta de idioma OCR: {dest}",
                    )
                if dest.parent.resolve() != resolved_dir:
                    return StepResult(
                        step.step_id,
                        False,
                        f"Ruta de idioma OCR fuera de {tessdata_dir}: {dest}",
                    )
                expected = _resolve_expected_sha256(
                    f"tessdata:{lang}", step=step, manifest=sha256_manifest
                )
                if dest.is_file():
                    if expected and not hmac.compare_digest(_sha256_file(dest), expected):
                        return StepResult(
                            step.step_id,
                            False,
                            f"El modelo existente {dest} no coincide con el SHA-256 esperado.",
                        )
                    if on_log:
                        on_log(f"Idioma {lang} ya presente en {dest}.")
                    continue
                ref = _resolve_tessdata_ref(tessdata_ref, environ=env)
                if not expected:
                    return StepResult(
                        step.step_id,
                        False,
                        f"Descarga bloqueada (fail-closed): falta el SHA-256 fijado para "
                        f"'tessdata:{lang}'.",
                    )
                url = f"{TESSDATA_FAST_BASE_URL}/{ref}/{lang}.traineddata"
                if on_log:
                    on_log(f"Descargando y verificando {url} -> {dest}")
                try:
                    _download_file(url, dest, expected_sha256=expected)
                except PermissionError:
                    return StepResult(
                        step.step_id,
                        False,
                        f"Sin permiso para escribir en {tessdata_dir}. Descarga {lang}.traineddata manualmente "
                        f"o copia el archivo como administrador desde {url}.",
                    )
            return StepResult(step.step_id, True, f"Idiomas OCR verificados ({', '.join(step.langs)}).")

        return StepResult(step.step_id, False, f"Tipo de paso no soportado: {step.kind}")
    except (subprocess.TimeoutExpired, urllib.error.URLError, OSError, ValueError) as exc:
        return StepResult(step.step_id, False, f"Error en '{step.title}': {exc}")
