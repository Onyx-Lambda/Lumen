"""Rutas multiplataforma de datos, caché y recursos de ArfeX."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _resolve_base_dir() -> Path:
    """Devuelve la raíz de recursos tanto en ejecución normal como empaquetado con PyInstaller."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    here = Path(__file__).resolve().parent
    return here if (here / "assets").is_dir() else here.parent


BASE_DIR = _resolve_base_dir()
ICONS_DIR = BASE_DIR / "assets"  # SVG de marca (arfex_task.svg, arfex_desktop.svg, arfex_launcher.svg); los SVG de UI viven en assets/icons/ y se cargan vía icon_loader.py
FONTS_DIR = BASE_DIR / "fonts"


def _app_data_dir(name: str = "arfex") -> Path:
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
