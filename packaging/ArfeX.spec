# -*- mode: python ; coding: utf-8 -*-
"""Especificación única de PyInstaller para ArfeX (Linux y Windows)."""
from pathlib import Path
import sys

ROOT = Path(SPECPATH).resolve().parent
ICO_PATH = ROOT / "packaging" / "arfex.ico"
EXE_ICON = str(ICO_PATH) if sys.platform == "win32" and ICO_PATH.is_file() else None

HIDDEN_IMPORTS = [
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "ui.quant_ide",
    "ui.tikz_panel",
    "econ_tikz_macros",
    "ui.r_macros_panel",
    "quant_r",
    "quant_python",
    "packages",
    "packages.models",
    "packages.helpers",
    "packages.db",
    "packages.zip_io",
    "packages.exporter",
    "packages.importer",
    "env_manager",
    "env_manager.models",
    "env_manager.platform_paths",
    "env_manager.config",
    "env_manager.probes",
    "env_manager.resolvers",
    "env_manager.detect",
    "env_manager.plans",
    "ui.thesis_studio",
    "ui.sources_panel",
    "ui.export_dialogs",
    "export_proyecto",
    "citas",
    "proyectos",
    "reportes",
    "render_worker",
    "index_worker",
    "pdf_engine",
    "pdf_health",
    "text_to_tex",
    "ui.text_to_tex_dialog",
]

EXCLUDES = [
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
    "sympy",
    "statsmodels",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtNetwork",
]

a = Analysis(
    [str(ROOT / "ArfeX.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(ROOT / "assets"), "assets"),
        (str(ROOT / "fonts"), "fonts"),
    ],
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ArfeX",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=EXE_ICON,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ArfeX",
)
