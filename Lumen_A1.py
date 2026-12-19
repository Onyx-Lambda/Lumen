#!/usr/bin/env python3
"""
Lumen — lector de libros y documentos para Linux
PDF · EPUB · MOBI · FB2 · XPS · CBZ · TXT

Dependencias:  pip install pymupdf PySide6
Opcionales:    matplotlib (fórmulas sin LaTeX), TeX Live (xelatex/pdflatex, fórmulas con
               macros y entornos) y tesseract-ocr (OCR de PDFs escaneados)
Uso:           python3 Lumen_a0_001_0a.py [archivo ...]
Pruebas:       python3 -m pytest tests          (la lógica pura vive en lumen_core.py)
"""
from __future__ import annotations
import base64
import io
import shutil
import subprocess
import tempfile
import csv
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from bisect import bisect_right
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz
from lumen_core import (USER_AGENT, find_identifier_in_text, format_bibtex,  # noqa: F401
                        fetch_metadata_online, identifier_kind, is_overdue,
                        make_bibkey, normalize_doi, normalize_isbn, split_math)
import threading
from PySide6.QtCore import (QDate, QObject, QPoint, QPointF, QRectF, QRunnable,
                            QSettings, QSize, Qt, QThread, QThreadPool, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QFont, QIcon,
                           QImage, QKeySequence, QPainter, QPalette, QPen,
                           QPixmap)
from PySide6.QtWidgets import (QAbstractScrollArea, QApplication, QCheckBox,
                               QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QDockWidget, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow,
                               QMenu, QMessageBox, QPlainTextEdit, QProgressDialog,
                               QPushButton, QSpinBox, QSplitter, QStackedWidget,
                               QTabWidget, QTextBrowser, QToolBar, QToolButton,
                               QToolTip, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)
from PySide6.QtGui import QFontDatabase

from config import APP, EXTS
# Tamaño base de la interfaz en el tema nocturno (px). Se puede cambiar sin tocar el
# código:  LUMEN_FONT_PX=15 python3 Lumen_a0_001_0a.py
from theme import (
    UI_FONT_PX, THEMES, BACKGROUNDS, THEME_NAMES, THEME_ORDER, load_icon, LUMEN_QSS_TEMPLATE, build_qss, apply_palette,
)

from paths import BASE_DIR, COVERS, DATA, ICONS_DIR

# Paleta centralizada (regla 60-30-10; sin #FFFFFF ni #000000)

# Color del fondo alrededor de las páginas según el tema
# (sepia se conserva para reactivarlo después, pero queda desactivado en THEME_ORDER)



from store import compute_file_hash, Store
# ───────────────────────────── Almacenamiento ──────────────────────────────


# ───────────────────────────────── Portadas ────────────────────────────────
from covers import (
    MAX_COVER_BYTES, make_cover, detect_identifier_in_doc, download_cover_online, store_custom_cover,
)










# ─────────────────────────────────── OCR ───────────────────────────────────
from ocr import has_tesseract, ocr_pdf_to_file, find_tessdata




# ─────────────────────── Tareas en segundo plano ───────────────────────────
from workers import (
    TaskWorker, index_books_bg, _NoteRenderSignals, _NoteRenderTask, _FetchMetaSignals, _FetchMetaTask,
)




# ─────────────────────────────── Anotaciones ───────────────────────────────
from annotations import (
    COLORS, COLOR_NAMES, union_rect, join_words, spans_to_json, spans_from_json,
)








from latex import (
    _LATEX_CACHE_MAX, _LATEX_CACHE, _LATEX_LOCK, _LATEX_ENGINE_CHECKED, _LATEX_ENGINE, _normalize_hex_color, _latex_env, _find_latex_engine, _render_latex_via_engine, _render_latex_mathtext, _latex_to_data_uri, render_note_html,
)



















from annotations import Ann


from ui.dialogs import (
    NoteDialog, BookDetailDialog, GlobalSearchDialog, StudyReviewDialog,
)


from ui.page_view import AnnotBar, PageView


# ───────────────────────────── Visor de páginas ────────────────────────────


# ─────────────────────────────── Biblioteca ────────────────────────────────
from ui.library import Library


# ──────────────────────────── Detalle de un libro ──────────────────────────




# ──────────────────────────── Detalle de un libro ──────────────────────────


# ──────────────────────────── Búsqueda global ──────────────────────────────


# ────────────────────── Modo de estudio / repaso de notas ──────────────────




# ───────────────────────────── Ventana principal ───────────────────────────




from ui.main_window import MainWindow



def load_bundled_fonts():
    """Registra las fuentes de ./fonts. Debe llamarse DESPUÉS de crear la QApplication:
    usar QFontDatabase antes provoca un cierre brusco (segfault) en Qt 6 recientes."""
    for ttf in (BASE_DIR / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(ttf))


def main():
    app = QApplication(sys.argv)
    load_bundled_fonts()
    app.setApplicationName(APP)
    app.setDesktopFileName("lumen")
    icon_path = BASE_DIR / "lumen_task.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    app.setStyle("Fusion")
    win = MainWindow()
    win.show()
    for arg in sys.argv[1:]:
        if Path(arg).is_file():
            win.open_path(arg)
            break
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
