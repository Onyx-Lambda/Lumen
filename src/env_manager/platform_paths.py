"""Detección de plataforma, rutas de datos/venv y raíces de TinyTeX."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Mapping, Sequence

from .models import CONFIG_FILENAME


def detect_platform_key(sys_platform: str | None = None) -> str:
    """Normaliza ``sys.platform`` a ``'linux'``, ``'darwin'`` o ``'win32'``."""
    plat = (sys_platform if sys_platform is not None else sys.platform).lower()
    if plat.startswith("win"):
        return "win32"
    if plat.startswith("darwin"):
        return "darwin"
    return "linux"


def default_data_dir(name: str = "arfex", *, create: bool = True) -> Path:
    """Obtiene la carpeta de datos de ArfeX reutilizando ``paths.DATA`` si existe."""
    try:
        from paths import DATA as arfex_data  # noqa: PLC0415

        return Path(arfex_data)
    except Exception:
        plat = detect_platform_key()
        if plat == "win32":
            base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        elif plat == "darwin":
            base = Path.home() / "Library" / "Application Support"
        else:
            base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        d = base / name
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d


def default_config_path(data_dir: Path | str | None = None) -> Path:
    """Ruta de ``env_config.json`` dentro de la carpeta de datos."""
    base = Path(data_dir) if data_dir is not None else _resolve_default_data_dir()(create=False)
    return base / CONFIG_FILENAME


def managed_quant_venv_dir(data_dir: Path | str | None = None) -> Path:
    """Ruta del entorno virtual aislado para el IDE cuantitativo."""
    base = Path(data_dir) if data_dir is not None else _resolve_default_data_dir()(create=False)
    return base / "envs" / "quant"


def venv_python_path(venv_dir: Path | str, *, sys_platform: str | None = None) -> Path:
    """Ruta esperada del intérprete Python dentro de un entorno virtual."""
    plat = detect_platform_key(sys_platform)
    root = Path(venv_dir)
    if plat == "win32":
        return root / "Scripts" / "python.exe"
    return root / "bin" / "python"


def _executable_names(name: str, plat: str) -> list[str]:
    if plat == "win32":
        if name.lower().endswith((".exe", ".bat", ".cmd")):
            return [name]
        return [f"{name}.exe", f"{name}.bat", f"{name}.cmd", name]
    return [name]


def _is_executable_file(path: Path) -> bool:
    try:
        return path.is_file() and os.access(path, os.X_OK)
    except OSError:
        return False


def _is_existing_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def _probe_binary_in_dirs(
    name: str,
    dirs: Sequence[Path],
    *,
    plat: str,
) -> str | None:
    for d in dirs:
        if not d.is_dir():
            continue
        for candidate_name in _executable_names(name, plat):
            cand = d / candidate_name
            if plat == "win32":
                if _is_existing_file(cand):
                    return str(cand)
            elif _is_executable_file(cand):
                return str(cand)
    return None


def candidate_tinytex_roots(
    *,
    sys_platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[Path]:
    """Devuelve las ubicaciones estándar donde TinyTeX puede estar instalado."""
    plat = detect_platform_key(sys_platform)
    home_dir = home if home is not None else Path.home()
    env_map = env if env is not None else os.environ
    roots: list[Path] = []
    if plat == "win32":
        appdata = env_map.get("APPDATA")
        if appdata:
            roots.append(Path(appdata) / "TinyTeX")
        roots.append(home_dir / "AppData" / "Roaming" / "TinyTeX")
        program_data = env_map.get("ProgramData")
        if program_data:
            roots.append(Path(program_data) / "TinyTeX")
        roots.append(Path(r"C:\ProgramData\TinyTeX"))
    elif plat == "darwin":
        roots.append(home_dir / "Library" / "TinyTeX")
    else:
        roots.append(home_dir / ".TinyTeX")

    # Eliminar duplicados preservando el orden
    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        key = os.path.normcase(str(root))
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def candidate_tinytex_bin_dirs(
    *,
    sys_platform: str | None = None,
    home: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> list[Path]:
    """Lista carpetas de binarios asociadas a una instalación gestionada de TinyTeX."""
    plat = detect_platform_key(sys_platform)
    home_dir = home if home is not None else Path.home()
    bin_dirs: list[Path] = []

    for root in candidate_tinytex_roots(sys_platform=plat, home=home_dir, env=env):
        bin_parent = root / "bin"
        if bin_parent.is_dir():
            if plat == "win32":
                win_dir = bin_parent / "windows"
                if win_dir.is_dir():
                    bin_dirs.append(win_dir)
                win32_dir = bin_parent / "win32"
                if win32_dir.is_dir():
                    bin_dirs.append(win32_dir)
            try:
                for child in sorted(bin_parent.iterdir()):
                    if child.is_dir() and child not in bin_dirs:
                        bin_dirs.append(child)
            except OSError:
                pass
            if bin_parent not in bin_dirs:
                bin_dirs.append(bin_parent)

    # En Linux/macOS, el script oficial crea enlaces simbólicos en ~/.local/bin o ~/bin
    if plat != "win32":
        for extra_bin in (home_dir / ".local" / "bin", home_dir / "bin"):
            if extra_bin.is_dir() and extra_bin not in bin_dirs:
                bin_dirs.append(extra_bin)

    return bin_dirs


def _is_tinytex_root(root: Path) -> bool:
    if not root.is_dir():
        return False
    if "tinytex" in root.name.lower():
        return True
    fmtutil = root / "texmf-dist" / "web2c" / "fmtutil.cnf"
    try:
        if fmtutil.is_file():
            first_line = fmtutil.read_text(encoding="utf-8", errors="ignore").splitlines()[0]
            return "tinytex" in first_line.lower()
    except (OSError, IndexError):
        pass
    return False


def _resolve_default_data_dir():
    """Permite parchear ``env_manager.default_data_dir`` en pruebas."""
    pkg = sys.modules.get(__package__ or "")
    fn = getattr(pkg, "default_data_dir", None) if pkg is not None else None
    return fn if callable(fn) else default_data_dir
