"""Gestión pura de entorno, detección multiplataforma y planes de instalación de ArfeX.

Este módulo depende únicamente de la biblioteca estándar de Python (3.10+) para
poder ejecutarse en CI sin PySide6 ni PyMuPDF.

Principios de diseño:
- Solo lectura por defecto: nunca ejecuta descargas, instalaciones ni ``sudo``.
- Los planes de instalación (``InstallPlan``) son ``dry-run``: describen pasos y
  comandos para mostrarlos al usuario y requerir confirmación explícita en la UI.
- Compatibilidad hacia atrás: si no existe ``env_config.json``, resuelve binarios
  del sistema en ``PATH`` exactamente igual que antes.
"""
from __future__ import annotations

import json
import os
import platform as _platform
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

# ---------------------------------------------------------------------------
# Constantes de esquema, perfiles y fuentes oficiales verificadas
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 1
CONFIG_FILENAME = "env_config.json"

VALID_PROFILES: tuple[str, ...] = ("base", "escritura", "cuantitativo", "completo")
VALID_MODES: tuple[str, ...] = ("system", "managed", "disabled")
VALID_CAPABILITIES: tuple[str, ...] = ("latex", "quant_python", "quant_r", "ocr")
VALID_TINYTEX_BUNDLES: tuple[str, ...] = ("TinyTeX-0", "TinyTeX-1", "TinyTeX", "TinyTeX-2")

# URLs oficiales de TinyTeX (https://yihui.org/tinytex/ y rstudio/tinytex-releases)
TINYTEX_UNIX_INSTALL_URL = "https://tinytex.yihui.org/install-bin-unix.sh"
TINYTEX_WIN_INSTALL_URL = "https://yihui.org/tinytex/install-bin-windows.bat"
TINYTEX_RELEASES_URL = "https://github.com/rstudio/tinytex-releases"
TINYTEX_DEFAULT_CTAN_MIRROR = "https://tlnet.yihui.org"
TINYTEX_FALLBACK_CTAN_MIRROR = "https://mirror.ctan.org"

# URLs oficiales de uv (https://docs.astral.sh/uv/)
UV_UNIX_INSTALL_URL = "https://astral.sh/uv/install.sh"
UV_WIN_INSTALL_URL = "https://astral.sh/uv/install.ps1"

# Capacidades y paquetes conocidos de ArfeX
LATEX_BINARIES: tuple[str, ...] = (
    "pdflatex",
    "xelatex",
    "lualatex",
    "bibtex",
    "biber",
    "tlmgr",
)
LATEX_CORE_ENGINES: tuple[str, ...] = ("pdflatex", "xelatex", "lualatex")

QUANT_MINIMAL_PACKAGES: tuple[str, ...] = ("sympy", "numpy", "matplotlib")
QUANT_DEFAULT_PACKAGES: tuple[str, ...] = (
    "sympy",
    "numpy",
    "matplotlib",
    "scipy",
    "pandas",
    "statsmodels",
)
R_OPTIONAL_PACKAGES: tuple[str, ...] = ("ggplot2", "modelsummary", "fixest")
OCR_REQUIRED_LANGS: tuple[str, ...] = ("spa", "eng")

# Mapeo de nombres de paquete PyPI -> nombre de módulo importable en find_spec
PYPI_TO_IMPORT: dict[str, str] = {
    "pymupdf": "pymupdf",
    "pyside6": "PySide6",
    "scikit-learn": "sklearn",
    "scikit-image": "skimage",
    "pillow": "PIL",
    "python-dateutil": "dateutil",
    "beautifulsoup4": "bs4",
    "pyyaml": "yaml",
}

# Extensiones de TeX que corresponden a paquetes instalables vía tlmgr
_TEX_PACKAGE_EXTENSIONS: tuple[str, ...] = (
    "sty",
    "cls",
    "def",
    "cfg",
    "clo",
    "fd",
    "bst",
    "bbx",
    "cbx",
    "lbx",
    "map",
    "tfm",
    "enc",
)

# Patrones comunes en archivos .log de TeX/LaTeX
_RE_LATEX_FILE_NOT_FOUND = re.compile(
    r"!\s*LaTeX Error:\s*File\s+[`'\"]?([A-Za-z0-9_.+-]+\.(?:"
    + "|".join(_TEX_PACKAGE_EXTENSIONS)
    + r"))['\"`]?\s+not\s+found\.?",
    re.IGNORECASE,
)
_RE_TEX_CANT_FIND_FILE = re.compile(
    r"!\s*I can['’]t find file\s+[`'\"]?([A-Za-z0-9_.+-]+\.(?:"
    + "|".join(_TEX_PACKAGE_EXTENSIONS)
    + r"))['\"`]?",
    re.IGNORECASE,
)
_RE_FONT_DEF_MISSING = re.compile(
    r"File\s+[`'\"]?([A-Za-z0-9_.+-]+\.(?:sty|cls|def|fd|cfg|bbx|cbx|lbx))['\"`]?\s+not\s+found",
    re.IGNORECASE,
)
_RE_REQ_NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

# Tipos de inyección para pruebas unitarias (sin red ni subprocesos reales)
WhichFn = Callable[[str], str | None]
RunnerFn = Callable[[Sequence[str], float], tuple[int, str, str]]


# ---------------------------------------------------------------------------
# Modelos de datos
# ---------------------------------------------------------------------------

@dataclass
class CapabilityConfig:
    """Configuración persistida para una capacidad individual."""

    mode: str = "system"
    custom_path: str | None = None
    include_biber: bool = False
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode not in VALID_MODES:
            self.mode = "system"
        if self.custom_path is not None:
            cleaned = str(self.custom_path).strip()
            self.custom_path = cleaned or None
        self.include_biber = bool(self.include_biber)
        if not isinstance(self.extra, dict):
            self.extra = {}

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"mode": self.mode}
        if self.custom_path is not None:
            data["custom_path"] = self.custom_path
        if self.include_biber:
            data["include_biber"] = True
        if self.extra:
            data["extra"] = dict(self.extra)
        return data

    @classmethod
    def from_dict(cls, raw: Any, *, default_mode: str = "system") -> CapabilityConfig:
        if not isinstance(raw, Mapping):
            return cls(mode=default_mode)
        mode = raw.get("mode", default_mode)
        if not isinstance(mode, str) or mode not in VALID_MODES:
            mode = default_mode
        custom_raw = raw.get("custom_path")
        custom_path = custom_raw.strip() if isinstance(custom_raw, str) and custom_raw.strip() else None
        include_biber = bool(raw.get("include_biber", False))
        extra_raw = raw.get("extra")
        extra = dict(extra_raw) if isinstance(extra_raw, Mapping) else {}
        return cls(
            mode=mode,
            custom_path=custom_path,
            include_biber=include_biber,
            extra=extra,
        )


@dataclass
class EnvConfig:
    """Manifiesto ``env_config.json`` almacenado en la carpeta de datos de ArfeX."""

    schema_version: int = SCHEMA_VERSION
    profile: str = "base"
    latex: CapabilityConfig = field(default_factory=lambda: CapabilityConfig(mode="system"))
    quant_python: CapabilityConfig = field(default_factory=lambda: CapabilityConfig(mode="system"))
    quant_r: CapabilityConfig = field(default_factory=lambda: CapabilityConfig(mode="disabled"))
    ocr: CapabilityConfig = field(default_factory=lambda: CapabilityConfig(mode="system"))

    def __post_init__(self) -> None:
        if self.profile not in VALID_PROFILES:
            self.profile = "base"
        if not isinstance(self.schema_version, int) or self.schema_version < 1:
            self.schema_version = SCHEMA_VERSION

    def get_capability(self, capability: str) -> CapabilityConfig:
        if capability not in VALID_CAPABILITIES:
            raise ValueError(f"Capacidad desconocida: {capability!r}")
        return getattr(self, capability)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "profile": self.profile,
            "latex": self.latex.to_dict(),
            "quant_python": self.quant_python.to_dict(),
            "quant_r": self.quant_r.to_dict(),
            "ocr": self.ocr.to_dict(),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> EnvConfig:
        if not isinstance(raw, Mapping):
            return cls()
        schema_raw = raw.get("schema_version", SCHEMA_VERSION)
        schema_version = schema_raw if isinstance(schema_raw, int) and not isinstance(schema_raw, bool) else SCHEMA_VERSION
        profile_raw = raw.get("profile", "base")
        profile = profile_raw if isinstance(profile_raw, str) and profile_raw in VALID_PROFILES else "base"
        defaults = default_config_for_profile(profile)
        return cls(
            schema_version=schema_version,
            profile=profile,
            latex=CapabilityConfig.from_dict(raw.get("latex"), default_mode=defaults.latex.mode),
            quant_python=CapabilityConfig.from_dict(raw.get("quant_python"), default_mode=defaults.quant_python.mode),
            quant_r=CapabilityConfig.from_dict(raw.get("quant_r"), default_mode=defaults.quant_r.mode),
            ocr=CapabilityConfig.from_dict(raw.get("ocr"), default_mode=defaults.ocr.mode),
        )


@dataclass
class CapabilityReport:
    """Resultado del diagnóstico de una capacidad."""

    capability: str
    status: str  # "ready" | "partial" | "missing" | "disabled"
    resolved_path: str | None = None
    source: str = "none"  # "custom" | "managed" | "system" | "none" | "disabled"
    version: str | None = None
    available: dict[str, Any] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "status": self.status,
            "resolved_path": self.resolved_path,
            "source": self.source,
            "version": self.version,
            "available": dict(self.available),
            "missing": list(self.missing),
            "warnings": list(self.warnings),
            "summary": self.summary,
        }


@dataclass
class EnvironmentReport:
    """Diagnóstico consolidado del entorno detectado."""

    platform_key: str
    os_name: str
    arch: str
    latex: CapabilityReport
    quant_python: CapabilityReport
    quant_r: CapabilityReport
    ocr: CapabilityReport
    tools: dict[str, Any] = field(default_factory=dict)

    def get_capability(self, capability: str) -> CapabilityReport:
        if capability not in VALID_CAPABILITIES:
            raise ValueError(f"Capacidad desconocida: {capability!r}")
        return getattr(self, capability)

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform_key": self.platform_key,
            "os_name": self.os_name,
            "arch": self.arch,
            "latex": self.latex.to_dict(),
            "quant_python": self.quant_python.to_dict(),
            "quant_r": self.quant_r.to_dict(),
            "ocr": self.ocr.to_dict(),
            "tools": dict(self.tools),
        }


@dataclass
class MissingLatexPackage:
    """Archivo TeX/LaTeX faltante detectado en un archivo ``.log``."""

    filename: str
    kind: str  # extensión sin punto, p. ej. "sty", "cls"
    suggestion_search_cmd: str
    suggestion_install_cmd: str | None
    raw_line: str


@dataclass
class InstallStep:
    """Paso individual dentro de un plan de instalación ``dry-run``."""

    title: str
    command: str
    shell_hint: str
    description: str
    requires_network: bool = True
    requires_admin: bool = False


@dataclass
class InstallPlan:
    """Plan declarativo de instalación; nunca se ejecuta automáticamente."""

    capability: str
    title: str
    target_dir: str | None
    steps: list[InstallStep]
    requires_network: bool
    requires_admin: bool
    notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    approx_size_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability": self.capability,
            "title": self.title,
            "target_dir": self.target_dir,
            "requires_network": self.requires_network,
            "requires_admin": self.requires_admin,
            "approx_size_note": self.approx_size_note,
            "steps": [
                {
                    "title": s.title,
                    "command": s.command,
                    "shell_hint": s.shell_hint,
                    "description": s.description,
                    "requires_network": s.requires_network,
                    "requires_admin": s.requires_admin,
                }
                for s in self.steps
            ],
            "notes": list(self.notes),
            "warnings": list(self.warnings),
        }


# ---------------------------------------------------------------------------
# Helpers de plataforma y rutas
# ---------------------------------------------------------------------------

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
    base = Path(data_dir) if data_dir is not None else default_data_dir(create=False)
    return base / CONFIG_FILENAME


def managed_quant_venv_dir(data_dir: Path | str | None = None) -> Path:
    """Ruta del entorno virtual aislado para el IDE cuantitativo."""
    base = Path(data_dir) if data_dir is not None else default_data_dir(create=False)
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


# ---------------------------------------------------------------------------
# Perfiles y persistencia atómica de env_config.json
# ---------------------------------------------------------------------------

def default_config_for_profile(profile: str) -> EnvConfig:
    """Construye una configuración inicial según el perfil elegido por el usuario."""
    if profile not in VALID_PROFILES:
        raise ValueError(f"Perfil inválido: {profile!r}. Válidos: {', '.join(VALID_PROFILES)}")

    if profile == "base":
        return EnvConfig(
            profile="base",
            latex=CapabilityConfig(mode="system"),
            quant_python=CapabilityConfig(mode="system"),
            quant_r=CapabilityConfig(mode="disabled"),
            ocr=CapabilityConfig(mode="system"),
        )
    if profile == "escritura":
        return EnvConfig(
            profile="escritura",
            latex=CapabilityConfig(mode="system", include_biber=True),
            quant_python=CapabilityConfig(mode="disabled"),
            quant_r=CapabilityConfig(mode="disabled"),
            ocr=CapabilityConfig(mode="system"),
        )
    if profile == "cuantitativo":
        return EnvConfig(
            profile="cuantitativo",
            latex=CapabilityConfig(mode="system"),
            quant_python=CapabilityConfig(mode="system"),
            quant_r=CapabilityConfig(mode="system"),
            ocr=CapabilityConfig(mode="disabled"),
        )
    # "completo"
    return EnvConfig(
        profile="completo",
        latex=CapabilityConfig(mode="system", include_biber=True),
        quant_python=CapabilityConfig(mode="system"),
        quant_r=CapabilityConfig(mode="system"),
        ocr=CapabilityConfig(mode="system"),
    )


def config_exists(config_path: Path | str | None = None, *, data_dir: Path | str | None = None) -> bool:
    """Indica si ya existe ``env_config.json`` (útil para el asistente de primer arranque)."""
    target = Path(config_path) if config_path is not None else default_config_path(data_dir)
    return target.is_file()


def load_config_detailed(
    config_path: Path | str | None = None,
    *,
    data_dir: Path | str | None = None,
) -> tuple[EnvConfig, bool, str | None]:
    """Carga ``env_config.json`` sin lanzar excepciones por archivo ausente o corrupto.

    Retorna ``(config, existed, warning)``.
    """
    target = Path(config_path) if config_path is not None else default_config_path(data_dir)
    if not target.is_file():
        return EnvConfig(), False, None

    try:
        raw_text = target.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:  # [arfex-hardening-4a]
        return (
            EnvConfig(),
            True,
            f"No se pudo leer {target.name} ({exc}); se aplican valores seguros por defecto.",
        )

    if not isinstance(data, dict):
        return (
            EnvConfig(),
            True,
            f"{target.name} no contiene un objeto JSON válido; se aplican valores seguros por defecto.",
        )

    warning: str | None = None
    schema_ver = data.get("schema_version")
    if isinstance(schema_ver, int) and not isinstance(schema_ver, bool) and schema_ver > SCHEMA_VERSION:
        warning = (
            f"{target.name} usa schema_version={schema_ver} (esta versión soporta hasta {SCHEMA_VERSION})."
        )
    return EnvConfig.from_dict(data), True, warning


def load_config(
    config_path: Path | str | None = None,
    *,
    data_dir: Path | str | None = None,
) -> EnvConfig:
    """Carga ``env_config.json`` o devuelve defaults seguros si falta o está dañado."""
    cfg, _, _ = load_config_detailed(config_path, data_dir=data_dir)
    return cfg


def save_config(
    config: EnvConfig,
    config_path: Path | str | None = None,
    *,
    data_dir: Path | str | None = None,
) -> Path:
    """Guarda ``env_config.json`` de forma atómica (temporal + ``os.replace``)."""
    target = Path(config_path) if config_path is not None else default_config_path(data_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(config.to_dict(), indent=2, ensure_ascii=False) + "\n"

    fd, tmp_name = tempfile.mkstemp(
        prefix=".env_config_",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, target)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


# ---------------------------------------------------------------------------
# Lectura de requirements-quant.txt y mapeo de paquetes
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Ejecución segura de sondas (inyectable para tests)
# ---------------------------------------------------------------------------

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
    run = runner or _default_runner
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
    run = runner or _default_runner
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
    run = runner or _default_runner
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


# ---------------------------------------------------------------------------
# Resolución de ejecutables (prioridad: disabled -> custom -> managed -> system)
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Detectores por capacidad y diagnóstico global
# ---------------------------------------------------------------------------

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
        run = runner or _default_runner  # [arfex-env-phase2]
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

    run = runner or _default_runner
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


# ---------------------------------------------------------------------------
# Parser puro de .log de LaTeX para detectar archivos/paquetes faltantes
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Constructores de planes de instalación (dry-run, sin efectos secundarios)
# ---------------------------------------------------------------------------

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
