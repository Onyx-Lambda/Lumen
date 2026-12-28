"""Constantes globales de la aplicación Lumen."""
from __future__ import annotations


APP = "Lumen"
VERSION = "0.2.8.0-beta.1"

PDF_EXTS = {".pdf"}
BOOK_EXTS = {".epub", ".mobi", ".fb2"}
TEXT_EXTS = {".tex"}
EXTS = PDF_EXTS | BOOK_EXTS | {".xps", ".cbz", ".txt"} | TEXT_EXTS

# Donaciones opcionales (déjalas vacías "" si no deseas activarlas)
DONATION_BTC_ADDRESS = "bc1qs2sgn76khvegkxaew9889pxakxqq9qp4shayh3"  # Red Bitcoin (BTC) — solo dirección pública de recepción
DONATION_SOL_ADDRESS = "6PmpwNJ8bRXovEWXnJb7PmSDjXpWqJRzr3f5hgNVGEhS"  # Red Solana (SOL) — solo dirección pública de recepción
