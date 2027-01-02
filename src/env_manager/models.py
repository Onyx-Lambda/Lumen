"""Constantes, URLs oficiales, tipos y dataclasses de ``env_manager``."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence


SCHEMA_VERSION = 1

CONFIG_FILENAME = "env_config.json"

VALID_PROFILES: tuple[str, ...] = ("base", "escritura", "cuantitativo", "completo")

VALID_MODES: tuple[str, ...] = ("system", "managed", "disabled")

VALID_CAPABILITIES: tuple[str, ...] = ("latex", "quant_python", "quant_r", "ocr")

VALID_TINYTEX_BUNDLES: tuple[str, ...] = ("TinyTeX-0", "TinyTeX-1", "TinyTeX", "TinyTeX-2")

TINYTEX_UNIX_INSTALL_URL = "https://tinytex.yihui.org/install-bin-unix.sh"

TINYTEX_WIN_INSTALL_URL = "https://yihui.org/tinytex/install-bin-windows.bat"

TINYTEX_RELEASES_URL = "https://github.com/rstudio/tinytex-releases"

TINYTEX_DEFAULT_CTAN_MIRROR = "https://tlnet.yihui.org"

TINYTEX_FALLBACK_CTAN_MIRROR = "https://mirror.ctan.org"

UV_UNIX_INSTALL_URL = "https://astral.sh/uv/install.sh"

UV_WIN_INSTALL_URL = "https://astral.sh/uv/install.ps1"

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

WhichFn = Callable[[str], str | None]

RunnerFn = Callable[[Sequence[str], float], tuple[int, str, str]]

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
        from .config import default_config_for_profile  # noqa: PLC0415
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
