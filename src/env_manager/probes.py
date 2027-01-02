"""Parseo de requisitos y sondas de ejecutables, paquetes e idiomas OCR."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from .models import PYPI_TO_IMPORT, QUANT_DEFAULT_PACKAGES, R_OPTIONAL_PACKAGES, RunnerFn, WhichFn, _RE_REQ_NAME
from .platform_paths import detect_platform_key


def normalize_package_import_name(pkg_name: str) -> str:
    """Convierte un nombre de paquete PyPI a su nombre probable de import."""
    cleaned = pkg_name.strip()
    lower = cleaned.lower()
    if lower in PYPI_TO_IMPORT:
        return PYPI_TO_IMPORT[lower]
    return lower.replace("-", "_")


def parse_requirements_file(path: Path | str) -> list[str]:
    """Extrae nombres de paquetes desde un archivo ``requirements*.txt``."""
    p = Path(path)
    if not p.is_file():
        return []
    packages: list[str] = []
    seen: set[str] = set()
    try:
        content = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        # Ignorar marcadores de entorno/extras/versiones quedándonos con el nombre base
        m = _RE_REQ_NAME.match(line)
        if not m:
            continue
        name = m.group(1)
        key = name.lower()
        if key not in seen:
            seen.add(key)
            packages.append(name)
    return packages


def _default_runner(cmd: Sequence[str], timeout: float) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            list(cmd),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"Tiempo de espera agotado ({timeout:.1f}s)."
    except (OSError, UnicodeError) as exc:
        return 127, "", str(exc)


def _first_nonempty_line(text: str) -> str | None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return None


def check_perl_full(
    *,
    which: WhichFn = shutil.which,
    runner: RunnerFn | None = None,
    sys_platform: str | None = None,
) -> tuple[bool, str | None]:
    """Comprueba si existe ``perl`` completo con el módulo ``File::Find``.

    En distribuciones Linux como Debian/Ubuntu, ``perl-base`` no incluye
    ``File::Find``, indispensable para ejecutar ``tlmgr`` y el instalador de TinyTeX.
    """
    plat = detect_platform_key(sys_platform)
    if plat == "win32":
        # TinyTeX en Windows empaqueta su propio entorno mínimo para tlmgr
        return True, None
    perl_path = which("perl")
    if not perl_path:
        return False, "No se encontró 'perl' en el sistema (requerido por tlmgr/TinyTeX)."
    run = runner or _resolve_default_runner()
    rc, _, err = run([perl_path, "-mFile::Find", "-e", "1"], 5.0)
    if rc == 0:
        return True, None
    detail = _first_nonempty_line(err) or "falta el módulo File::Find"
    return (
        False,
        f"Se encontró 'perl', pero parece incompleto ({detail}). En Linux, 'perl-base' no es suficiente para tlmgr.",
    )


def probe_python_packages(
    python_exe: str,
    packages: Sequence[str] = QUANT_DEFAULT_PACKAGES,
    *,
    runner: RunnerFn | None = None,
    timeout: float = 8.0,
) -> tuple[str | None, dict[str, bool], str | None]:
    """Verifica paquetes en ``python_exe`` usando ``importlib.util.find_spec``.

    No importa las librerías pesadas en el proceso principal ni dentro del subproceso.
    Retorna ``(python_version, availability_map, error_msg)``.
    """
    run = runner or _resolve_default_runner()
    import_map = {pkg: normalize_package_import_name(pkg) for pkg in packages}
    script = (
        "import importlib.util, json, sys\n"
        f"mods = {json.dumps(import_map)}\n"
        "res = {k: (importlib.util.find_spec(v) is not None) for k, v in mods.items()}\n"
        "ver = f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}'\n"
        "print(json.dumps({'version': ver, 'packages': res}))\n"
    )
    rc, out, err = run([python_exe, "-c", script], timeout)
    if rc != 0:
        return None, {pkg: False for pkg in packages}, _first_nonempty_line(err) or f"exit={rc}"
    try:
        parsed = json.loads(out.strip())
        version = parsed.get("version")
        raw_pkgs = parsed.get("packages", {})
        availability = {pkg: bool(raw_pkgs.get(pkg, False)) for pkg in packages}
        return (str(version) if version else None), availability, None
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None, {pkg: False for pkg in packages}, "Salida inválida al consultar paquetes de Python."


def probe_r_packages(
    rscript_exe: str,
    packages: Sequence[str] = R_OPTIONAL_PACKAGES,
    *,
    runner: RunnerFn | None = None,
    timeout: float = 10.0,
) -> tuple[str | None, dict[str, bool], str | None]:
    """Consulta la versión de ``Rscript`` y si los paquetes opcionales están instalados."""
    run = runner or _resolve_default_runner()
    pkg_vec = ",".join(f"'{p}'" for p in packages if re.fullmatch(r"[A-Za-z0-9.]+", p))
    expr = (
        "inst <- rownames(installed.packages()); "
        f"req <- c({pkg_vec}); "
        "cat('VER:', R.version.string, '\\n', sep=''); "
        "for (p in req) cat('PKG:', p, '=', (p %in% inst), '\\n', sep='')"
    )
    rc, out, err = run([rscript_exe, "--vanilla", "-e", expr], timeout)
    if rc != 0:
        return None, {pkg: False for pkg in packages}, _first_nonempty_line(err) or f"exit={rc}"
    version: str | None = None
    found: dict[str, bool] = {pkg: False for pkg in packages}
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("VER:"):
            version = s[4:].strip() or None
        elif s.startswith("PKG:") and "=" in s:
            key, val = s[4:].split("=", 1)
            key = key.strip()
            if key in found:
                found[key] = val.strip().upper() == "TRUE"
    return version, found, None


def _parse_tesseract_langs(output: str) -> list[str]:
    langs: list[str] = []
    seen: set[str] = set()
    for line in output.splitlines():
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith("list of available languages") or low.startswith("error"):
            continue
        if re.fullmatch(r"[A-Za-z0-9_+-]+", s) and s not in seen:
            seen.add(s)
            langs.append(s)
    return langs


def _resolve_default_runner():
    """Permite parchear ``env_manager._default_runner`` en pruebas."""
    pkg = sys.modules.get(__package__ or "")
    fn = getattr(pkg, "_default_runner", None) if pkg is not None else None
    return fn if callable(fn) else _default_runner
