"""Perfiles por defecto, carga y guardado de ``env_config.json``."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .models import CapabilityConfig, EnvConfig, SCHEMA_VERSION, VALID_PROFILES
from .platform_paths import default_config_path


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
