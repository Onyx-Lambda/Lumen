#!/usr/bin/env python3
"""
ArfeX — lector de libros y documentos para Linux
PDF · EPUB · MOBI · FB2 · XPS · CBZ · TXT
Dependencias:  pip install pymupdf PySide6
Opcionales:    matplotlib (fórmulas sin LaTeX), TeX Live (xelatex/pdflatex, fórmulas con
               macros y entornos) y tesseract-ocr (OCR de PDFs escaneados)
Uso:           python3 ArfeX.py [archivo ...]
               ARFEX_FONT_PX=15 python3 ArfeX.py   (cambia tamaño base de fuente)
Pruebas:       python3 -m pytest test          (la lógica pura vive en src/arfex_core.py)
"""
from __future__ import annotations

import sys
from pathlib import Path

_SRC_DIR = Path(__file__).resolve().parent / "src"
if _SRC_DIR.is_dir() and str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

def load_bundled_fonts():
    """Registra las fuentes de ./fonts. Debe llamarse DESPUÉS de crear la QApplication:
    usar QFontDatabase antes provoca un cierre brusco (segfault) en Qt 6 recientes."""
    from PySide6.QtGui import QFontDatabase  # noqa: PLC0415
    from paths import BASE_DIR  # noqa: PLC0415

    for ttf in (BASE_DIR / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(ttf))


def main():
    try:  # [arfex-hardening-4a]
        from crash_log import install_crash_logging  # noqa: PLC0415
        install_crash_logging()
    except Exception:
        pass
    from PySide6.QtGui import QIcon  # noqa: PLC0415
    from PySide6.QtWidgets import QApplication  # noqa: PLC0415

    from config import APP  # noqa: PLC0415
    from paths import ICONS_DIR  # noqa: PLC0415
    from ui.main_window import MainWindow  # noqa: PLC0415

    app = QApplication(sys.argv)
    load_bundled_fonts()
    app.setApplicationName(APP)
    app.setDesktopFileName("arfex")
    icon_path = None
    for candidate in ("arfex_task.svg", "arfex_launcher.svg", "arfex_task.png"):
        p_cand = ICONS_DIR / candidate
        if p_cand.exists():
            icon_path = p_cand
            break
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))
    win = MainWindow()
    win.show()
    opened_cli = False  # [arfex-env-phase3]
    for arg in sys.argv[1:]:
        if Path(arg).is_file():
            win.open_path(arg)
            opened_cli = True
            break
    try:
        from ui.env_dialog import FirstRunSetupDialog, should_show_first_run_wizard  # noqa: PLC0415
        if should_show_first_run_wizard(opened_cli_file=opened_cli):
            FirstRunSetupDialog(win).exec()
    except Exception:
        import logging  # noqa: PLC0415
        logging.getLogger("arfex").exception("Error al abrir el asistente inicial")
    sys.exit(app.exec())


if __name__ == "__main__":
    from pdf_engine import silence_mupdf_console
    silence_mupdf_console()
    import multiprocessing
    multiprocessing.freeze_support()
    main()    
