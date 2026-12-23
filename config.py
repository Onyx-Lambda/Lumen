"""Constantes globales de la aplicación Lumen."""
from __future__ import annotations


APP = "Lumen"
VERSION = "0.1.1-beta"

PDF_EXTS = {".pdf"}
BOOK_EXTS = {".epub", ".mobi", ".fb2"}
TEXT_EXTS = {".tex"}
EXTS = PDF_EXTS | BOOK_EXTS | {".xps", ".cbz", ".txt"} | TEXT_EXTS
