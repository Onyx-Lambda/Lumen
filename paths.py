"""Rutas multiplataforma de datos, caché y recursos de Lumen."""
from __future__ import annotations

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ICONS_DIR = BASE_DIR / "lumen_icons_svg"


def _app_data_dir(name: str = "lumen") -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    d = base / name
    d.mkdir(parents=True, exist_ok=True)
    return d


DATA = _app_data_dir()
COVERS = DATA / "covers"
COVERS.mkdir(parents=True, exist_ok=True)
