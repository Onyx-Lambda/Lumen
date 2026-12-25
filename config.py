"""Constantes globales de la aplicación Lumen."""
from __future__ import annotations


APP = "Lumen"
VERSION = "0.2.0-beta.2"

PDF_EXTS = {".pdf"}
BOOK_EXTS = {".epub", ".mobi", ".fb2"}
TEXT_EXTS = {".tex"}
EXTS = PDF_EXTS | BOOK_EXTS | {".xps", ".cbz", ".txt"} | TEXT_EXTS
