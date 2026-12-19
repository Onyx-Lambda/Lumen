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

APP = "Lumen"
# Tamaño base de la interfaz en el tema nocturno (px). Se puede cambiar sin tocar el
# código:  LUMEN_FONT_PX=15 python3 Lumen_a0_001_0a.py
UI_FONT_PX = int(os.environ.get("LUMEN_FONT_PX", "13"))
EXTS = {".pdf", ".epub", ".mobi", ".fb2", ".xps", ".cbz", ".txt"}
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

# Paleta centralizada (regla 60-30-10; sin #FFFFFF ni #000000)
THEMES = {
    "night": {
        "bg": "#111214",
        "surface": "#181A1D",
        "surface_hover": "#22252A",
        "border": "#2A2D32",
        "text": "#F4F1EA",
        "text_muted": "#A8A39B",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_pressed": "#570F1B",
        "on_accent": "#F4F1EA",
    },
    "day": {
        "bg": "#F4F1EA",
        "surface": "#EAE5DA",
        "surface_hover": "#E0D9CB",
        "border": "#D3CBB9",
        "text": "#111214",
        "text_muted": "#57534E",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_pressed": "#570F1B",
        "on_accent": "#F4F1EA",
    },
}

# Color del fondo alrededor de las páginas según el tema
# (sepia se conserva para reactivarlo después, pero queda desactivado en THEME_ORDER)
BACKGROUNDS = {"day": THEMES["day"]["bg"], "sepia": "#85755a", "night": THEMES["night"]["bg"]}
THEME_NAMES = {"night": "Noche", "day": "Día", "sepia": "Sepia"}
THEME_ORDER = ["night", "day"]  # "sepia" desactivado temporalmente

BASE_DIR = Path(__file__).resolve().parent


def load_icon(name: str, theme: str = "day") -> QIcon:
    """Carga un SVG desde night/ (tema Noche) o day/ (Día/Sepia) junto al script."""
    folder = "night" if theme == "night" else "day"
    candidate = BASE_DIR / folder / name
    if candidate.exists():
        return QIcon(str(candidate))
    return QIcon()

def compute_file_hash(path: str, chunk_size: int = 1024 * 1024) -> str:
    """Calcula el SHA-256 de un archivo por bloques ("" si no se puede leer)."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            while chunk := fh.read(chunk_size):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()
# ───────────────────────────── Almacenamiento ──────────────────────────────
class Store:
    """Biblioteca, progreso de lectura y marcadores en SQLite."""

    def __init__(self):
        self.db = sqlite3.connect(DATA / "library.db")
        self.db.execute("PRAGMA journal_mode=WAL;")
        self.db.execute("PRAGMA busy_timeout=5000;")
        self.db.execute("PRAGMA foreign_keys=ON;")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS books(
                path TEXT PRIMARY KEY, title TEXT, author TEXT,
                progress REAL DEFAULT 0, fontsize REAL DEFAULT 12,
                last_opened REAL DEFAULT 0, added REAL);
            CREATE TABLE IF NOT EXISTS bookmarks(
                id INTEGER PRIMARY KEY, path TEXT, frac REAL,
                label TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS annotations(
                id INTEGER PRIMARY KEY, path TEXT, kind TEXT, color TEXT,
                text TEXT, note TEXT, frac REAL, fontsize REAL,
                rects TEXT, created REAL);
            CREATE TABLE IF NOT EXISTS collections(
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                parent_id INTEGER,
                FOREIGN KEY(parent_id) REFERENCES collections(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS book_collections(
                path TEXT NOT NULL,
                collection_id INTEGER NOT NULL,
                PRIMARY KEY(path, collection_id)
            );
            """
        )
        self.db.commit()
        self._migrate()
        self.fts = self._init_fts()

    _NEW_COLUMNS = {
        "subject": "TEXT DEFAULT ''",
        "semester": "TEXT DEFAULT ''",
        "tags": "TEXT DEFAULT ''",
        "task_desc": "TEXT DEFAULT ''",
        "task_done": "INTEGER DEFAULT 0",
        "due_date": "REAL DEFAULT 0",
        "custom_cover": "TEXT DEFAULT ''",
        "identifier": "TEXT DEFAULT ''",      # ISBN o DOI, para metadatos y citas
        "indexed_at": "REAL DEFAULT 0",       # última vez que se indexó su texto
        "bibkey": "TEXT DEFAULT ''",          # clave de cita BibTeX
        "year": "TEXT DEFAULT ''",            # año de publicación
        "venue": "TEXT DEFAULT ''",           # revista (artículos) o editorial (libros)
        "content_hash": "TEXT DEFAULT ''",    # SHA-256 del archivo para duplicados/reubicación
    }

    def _migrate(self):
        for col, decl in self._NEW_COLUMNS.items():
            try:
                self.db.execute(f"ALTER TABLE books ADD COLUMN {col} {decl}")
            except sqlite3.OperationalError:
                pass  # la columna ya existe
        self.db.execute("CREATE INDEX IF NOT EXISTS idx_books_hash ON books(content_hash)")
        self.db.commit()

    def _init_fts(self) -> bool:
        """Crea la tabla de búsqueda de texto completo. Si FTS5 no está disponible
        en este SQLite, la búsqueda global cae a un LIKE simple (más lenta)."""
        try:
            self.db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS fts_pages USING "
                "fts5(path UNINDEXED, page UNINDEXED, body)"
            )
            self.db.commit()
            return True
        except sqlite3.OperationalError:
            self.db.executescript(
                "CREATE TABLE IF NOT EXISTS plain_pages("
                "path TEXT, page INTEGER, body TEXT);"
                "CREATE INDEX IF NOT EXISTS idx_plain_pages_path ON plain_pages(path);"
            )
            self.db.commit()
            return False

    @staticmethod
    def _sanitize_fts_query(query: str) -> str:
        words = [w.replace('"', '""') for w in query.split() if w.strip()]
        return " ".join(f'"{w}"' for w in words)

    # --- indexación y búsqueda de texto completo ---
    def needs_reindex(self, path: str) -> bool:
        row = self.get(path)
        if not row:
            return False
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            return False
        return mtime > (row["indexed_at"] or 0)

    def index_book(self, path: str, progress_cb=None) -> int:
        """(Re)indexa el texto de un documento, página por página. Devuelve
        cuántas páginas quedaron indexadas. progress_cb(i, n), si se da, se
        llama tras cada página para refrescar la interfaz."""
        table = "fts_pages" if self.fts else "plain_pages"
        self.db.execute(f"DELETE FROM {table} WHERE path=?", (path,))
        try:
            doc = fitz.open(path)
        except Exception:
            return 0
        n = doc.page_count
        try:
            for i in range(n):
                try:
                    body = doc.load_page(i).get_text("text")
                except Exception:
                    body = ""
                if body.strip():
                    self.db.execute(
                        f"INSERT INTO {table}(path,page,body) VALUES(?,?,?)",
                        (path, i, body),
                    )
                if progress_cb:
                    progress_cb(i + 1, n)
        finally:
            doc.close()
        self.db.execute("UPDATE books SET indexed_at=? WHERE path=?", (time.time(), path))
        self.db.commit()
        return n

    def search_library(self, query: str, limit: int = 300):
        """Busca `query` en el texto indexado de toda la biblioteca.
        Devuelve filas (path, title, page, snippet)."""
        query = query.strip()
        if not query:
            return []
        if self.fts:
            fts_q = self._sanitize_fts_query(query) or query
            rows = self.db.execute(
                "SELECT fts_pages.path AS path, books.title AS title, "
                "fts_pages.page AS page, "
                "snippet(fts_pages, 2, '〈', '〉', '…', 10) AS snippet "
                "FROM fts_pages JOIN books ON books.path = fts_pages.path "
                "WHERE fts_pages.body MATCH ? LIMIT ?",
                (fts_q, limit),
            ).fetchall()
        else:
            like = f"%{query}%"
            rows = self.db.execute(
                "SELECT plain_pages.path AS path, books.title AS title, "
                "plain_pages.page AS page, plain_pages.body AS snippet "
                "FROM plain_pages JOIN books ON books.path = plain_pages.path "
                "WHERE plain_pages.body LIKE ? LIMIT ?",
                (like, limit),
            ).fetchall()
        return rows

    def upsert(self, path, title, author, content_hash: str = ""):
        self.db.execute(
            "INSERT OR IGNORE INTO books(path,title,author,added,content_hash) VALUES(?,?,?,?,?)",
            (path, title, author, time.time(), content_hash),
        )
        if content_hash:
            self.db.execute(
                "UPDATE books SET content_hash=? WHERE path=? AND (content_hash IS NULL OR content_hash='')",
                (content_hash, path),
            )
        self.db.commit()

    def set_content_hash(self, path: str, digest: str):
        self.db.execute("UPDATE books SET content_hash=? WHERE path=?", (digest, path))
        self.db.commit()

    def find_by_hash(self, digest: str, exclude_path: str | None = None):
        if not digest:
            return []
        if exclude_path is not None:
            return self.db.execute(
                "SELECT * FROM books WHERE content_hash=? AND path!=?",
                (digest, exclude_path),
            ).fetchall()
        return self.db.execute(
            "SELECT * FROM books WHERE content_hash=?", (digest,)
        ).fetchall()

    def relocate_book(self, old_path: str, new_path: str, new_hash: str = ""):
        """Mueve un libro a una nueva ruta conservando progreso, marcadores, notas y categorías."""
        if old_path == new_path:
            if new_hash:
                self.set_content_hash(old_path, new_hash)
            return
        row = self.get(old_path)
        if not row:
            raise ValueError("El libro original no existe en la base de datos.")
        if self.get(new_path):
            raise ValueError("Ya existe otro libro registrado con esa misma ruta.")

        old_hash = row["content_hash"] or ""
        same_content = (not old_hash) or (not new_hash) or (old_hash == new_hash)
        final_hash = new_hash or old_hash
        table = "fts_pages" if self.fts else "plain_pages"

        with self.db:
            if same_content:
                self.db.execute(
                    "UPDATE books SET path=?, content_hash=? WHERE path=?",
                    (new_path, final_hash, old_path),
                )
                self.db.execute(f"UPDATE {table} SET path=? WHERE path=?", (new_path, old_path))
            else:
                self.db.execute(
                    "UPDATE books SET path=?, content_hash=?, indexed_at=0 WHERE path=?",
                    (new_path, final_hash, old_path),
                )
                self.db.execute(f"DELETE FROM {table} WHERE path=?", (old_path,))
            self.db.execute("UPDATE bookmarks SET path=? WHERE path=?", (new_path, old_path))
            self.db.execute("UPDATE annotations SET path=? WHERE path=?", (new_path, old_path))
            self.db.execute(
                "UPDATE OR IGNORE book_collections SET path=? WHERE path=?",
                (new_path, old_path),
            )
            self.db.execute("DELETE FROM book_collections WHERE path=?", (old_path,))

    def all(self):
        return self.db.execute("SELECT * FROM books").fetchall()

    def get(self, path):
        return self.db.execute("SELECT * FROM books WHERE path=?", (path,)).fetchone()

    def update_meta(self, path, **kw):
        """Actualiza cualquier combinación de metadatos de catalogación/productividad."""
        allowed = {"title", "author", "subject", "semester", "tags",
                   "task_desc", "task_done", "due_date", "custom_cover",
                   "identifier", "bibkey", "year", "venue"}
        keys = [k for k in kw if k in allowed]
        if not keys:
            return
        self.db.execute(
            f"UPDATE books SET {','.join(k + '=?' for k in keys)} WHERE path=?",
            [kw[k] for k in keys] + [path],
        )
        self.db.commit()

    def distinct_values(self, column: str) -> list[str]:
        """Valores distintos no vacíos de una columna simple (subject, semester)."""
        rows = self.db.execute(f"SELECT DISTINCT {column} FROM books WHERE {column}!=''").fetchall()
        return sorted({r[0] for r in rows}, key=str.lower)

    def distinct_tags(self) -> list[str]:
        """Etiquetas distintas: la columna tags guarda una lista separada por comas."""
        out = set()
        for r in self.db.execute("SELECT tags FROM books WHERE tags!=''"):
            out.update(t.strip() for t in (r[0] or "").split(",") if t.strip())
        return sorted(out, key=str.lower)

    def set_progress(self, path, frac):
        self.db.execute("UPDATE books SET progress=? WHERE path=?", (frac, path))
        self.db.commit()

    def set_font(self, path, size):
        self.db.execute("UPDATE books SET fontsize=? WHERE path=?", (size, path))
        self.db.commit()

    def touch(self, path):
        self.db.execute("UPDATE books SET last_opened=? WHERE path=?", (time.time(), path))
        self.db.commit()

    def remove(self, path):
        table = "fts_pages" if self.fts else "plain_pages"
        self.db.execute("DELETE FROM books WHERE path=?", (path,))
        self.db.execute("DELETE FROM bookmarks WHERE path=?", (path,))
        self.db.execute("DELETE FROM book_collections WHERE path=?", (path,))
        self.db.execute(f"DELETE FROM {table} WHERE path=?", (path,))
        # Descomenta la siguiente línea si también quieres borrar sus anotaciones:
        self.db.execute("DELETE FROM annotations WHERE path=?", (path,))
        self.db.commit()

    def add_bookmark(self, path, frac, label):
        self.db.execute(
            "INSERT INTO bookmarks(path,frac,label,created) VALUES(?,?,?,?)",
            (path, frac, label, time.time()),
        )
        self.db.commit()

    def bookmarks(self, path):
        return self.db.execute(
            "SELECT * FROM bookmarks WHERE path=? ORDER BY frac", (path,)
        ).fetchall()

    def del_bookmark(self, bid):
        self.db.execute("DELETE FROM bookmarks WHERE id=?", (bid,))
        self.db.commit()

    # --- anotaciones (resaltados, subrayados, notas) ---
    def add_ann(self, path, kind, color, text, note, frac, fontsize, spans):
        cur = self.db.execute(
            "INSERT INTO annotations(path,kind,color,text,note,frac,fontsize,rects,created)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (path, kind, color, text, note, frac, fontsize, spans_to_json(spans), time.time()),
        )
        self.db.commit()
        return cur.lastrowid

    def anns(self, path):
        return self.db.execute(
            "SELECT * FROM annotations WHERE path=? ORDER BY frac, id", (path,)
        ).fetchall()

    def update_ann(self, aid, **kw):
        keys = [k for k in kw if k in {"kind", "color", "note", "fontsize", "rects", "frac"}]
        if not keys:
            return
        self.db.execute(
            f"UPDATE annotations SET {','.join(k + '=?' for k in keys)} WHERE id=?",
            [kw[k] for k in keys] + [aid],
        )
        self.db.commit()

    def get_ann(self, aid: int) -> dict | None:
        r = self.db.execute("SELECT * FROM annotations WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def restore_ann(self, data: dict):
        self.db.execute(
            "INSERT OR REPLACE INTO annotations"
            "(id, path, kind, color, text, note, frac, fontsize, rects, created)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                data["id"], data["path"], data["kind"], data["color"],
                data["text"], data["note"], data["frac"], data["fontsize"],
                data["rects"], data["created"],
            ),
        )
        self.db.commit()

    def del_ann(self, aid):
        self.db.execute("DELETE FROM annotations WHERE id=?", (aid,))
        self.db.commit()

    def all_anns_with_books(self):
        return self.db.execute(
            """
            SELECT a.*, b.title AS book_title, b.author AS book_author,
                   b.subject AS subject, b.semester AS semester, b.tags AS tags
            FROM annotations a
            JOIN books b ON b.path = a.path
            ORDER BY b.title COLLATE NOCASE, a.frac, a.id
            """
        ).fetchall()

    # --- categorías y subcarpetas (colecciones en árbol) ---
    def collections(self):
        return self.db.execute(
            "SELECT * FROM collections ORDER BY name COLLATE NOCASE"
        ).fetchall()

    def add_collection(self, name: str, parent_id: int | None = None) -> int:
        name = name.strip()
        if not name:
            return 0
        cur = self.db.execute(
            "INSERT INTO collections(name, parent_id) VALUES(?, ?)",
            (name, parent_id),
        )
        self.db.commit()
        return cur.lastrowid

    def rename_collection(self, cid: int, name: str):
        name = name.strip()
        if not name:
            return
        self.db.execute("UPDATE collections SET name=? WHERE id=?", (name, cid))
        self.db.commit()

    def delete_collection(self, cid: int):
        """Elimina la carpeta, sus subcarpetas y sus enlaces a libros (no borra los archivos)."""
        ids = self.collection_subtree_ids(cid)
        qmarks = ",".join("?" for _ in ids)
        self.db.execute(f"DELETE FROM book_collections WHERE collection_id IN ({qmarks})", ids)
        self.db.execute(f"DELETE FROM collections WHERE id IN ({qmarks})", ids)
        self.db.commit()

    def collection_subtree_ids(self, root_id: int) -> list[int]:
        """Devuelve [root_id] más los id de todas sus subcarpetas descendientes."""
        rows = self.db.execute("SELECT id, parent_id FROM collections").fetchall()
        children: dict[int | None, list[int]] = {}
        for r in rows:
            children.setdefault(r["parent_id"], []).append(r["id"])
        out, stack = [], [root_id]
        while stack:
            cur = stack.pop()
            out.append(cur)
            stack.extend(children.get(cur, []))
        return out

    def book_collection_ids(self, path: str) -> set[int]:
        rows = self.db.execute(
            "SELECT collection_id FROM book_collections WHERE path=?", (path,)
        ).fetchall()
        return {r[0] for r in rows}

    def set_book_collection(self, path: str, cid: int, enabled: bool):
        if enabled:
            self.db.execute(
                "INSERT OR IGNORE INTO book_collections(path, collection_id) VALUES(?, ?)",
                (path, cid),
            )
        else:
            self.db.execute(
                "DELETE FROM book_collections WHERE path=? AND collection_id=?",
                (path, cid),
            )
        self.db.commit()

    def books_in_collection_tree(self, cid: int) -> set[str]:
        """Rutas de todos los libros dentro de la carpeta o cualquiera de sus subcarpetas."""
        ids = self.collection_subtree_ids(cid)
        if not ids:
            return set()
        qmarks = ",".join("?" for _ in ids)
        rows = self.db.execute(
            f"SELECT DISTINCT path FROM book_collections WHERE collection_id IN ({qmarks})",
            ids,
        ).fetchall()
        return {r[0] for r in rows}


# ───────────────────────────────── Portadas ────────────────────────────────
def make_cover(path: str, title: str, custom_cover: str = "") -> QPixmap:
    if custom_cover and Path(custom_cover).exists():
        pm = QPixmap(custom_cover)
        if not pm.isNull():
            return pm
    f = COVERS / (hashlib.md5(path.encode()).hexdigest() + ".png")
    if not f.exists():
        try:
            doc = fitz.open(path)
            page = doc.load_page(0)
            s = 320 / max(page.rect.width, 1)
            page.get_pixmap(matrix=fitz.Matrix(s, s), alpha=False).save(str(f))
            doc.close()
        except Exception:
            pass
    if f.exists():
        pm = QPixmap(str(f))
        if not pm.isNull():
            return pm
    pm = QPixmap(300, 420)
    hue = int(hashlib.md5(path.encode()).hexdigest()[:2], 16) * 360 // 255
    pm.fill(QColor.fromHsl(hue, 90, 70))
    p = QPainter(pm)
    p.setPen(QColor("white"))
    p.setFont(QFont("sans", 22, QFont.Bold))
    p.drawText(pm.rect().adjusted(20, 20, -20, -20),
               Qt.AlignCenter | Qt.TextWordWrap, title)
    p.end()
    return pm


def detect_identifier_in_doc(path: str, max_pages: int = 4) -> str:
    """Busca el primer DOI, o ISBN con dígito de control válido, en las primeras páginas."""
    try:
        doc = fitz.open(path)
    except Exception:
        return ""
    try:
        text = ""
        for i in range(min(max_pages, doc.page_count)):
            try:
                text += "\n" + doc.load_page(i).get_text("text")
            except Exception:
                continue
    finally:
        doc.close()
    return find_identifier_in_text(text)


MAX_COVER_BYTES = 5_000_000


def download_cover_online(book_path: str, url: str, timeout: float = 8.0) -> str:
    """Descarga una portada desde una URL (máx. 5 MB) y la guarda en COVERS."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_COVER_BYTES + 1)
    if len(data) > MAX_COVER_BYTES:
        return ""
    img = QImage()
    if not img.loadFromData(data) or img.isNull():
        return ""
    dest = COVERS / (hashlib.md5((book_path + "custom").encode()).hexdigest() + ".png")
    img.save(str(dest), "PNG")
    return str(dest)


def store_custom_cover(book_path: str, image_path: str) -> str:
    """Copia la imagen elegida por el usuario a la carpeta de portadas y devuelve su ruta."""
    ext = Path(image_path).suffix.lower() or ".png"
    dest = COVERS / (hashlib.md5((book_path + "custom").encode()).hexdigest() + ext)
    pm = QPixmap(image_path)
    if pm.isNull():
        raise ValueError("No se pudo leer la imagen seleccionada.")
    pm.save(str(dest))
    return str(dest)


# ─────────────────────────────────── OCR ───────────────────────────────────
def has_tesseract() -> bool:
    return shutil.which("tesseract") is not None

def ocr_pdf_to_file(src_path: str, dst_path: str, lang: str = "spa+eng",
                    dpi: int = 200, progress_cb=None) -> int:
    """
    Aplica OCR a un PDF escaneado usando Tesseract a través de PyMuPDF y guarda
    un nuevo PDF con capa de texto buscable y seleccionable en `dst_path`.
    Devuelve el número de páginas procesadas.
    """
    if not has_tesseract():
        raise RuntimeError(
            "No se encontró 'tesseract' en el sistema.\n"
            "Instálalo en Linux con:\n"
            "  sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng"
        )
    src = fitz.open(src_path)
    out = fitz.open()
    n = src.page_count
    try:
        for i in range(n):
            page = src.load_page(i)
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            pdf_bytes = pix.pdfocr_tobytes(language=lang)
            part = fitz.open("pdf", pdf_bytes)
            out.insert_pdf(part)
            part.close()
            if progress_cb:
                progress_cb(i + 1, n)
        out.save(dst_path, garbage=3, deflate=True)
    finally:
        out.close()
        src.close()
    return n

def find_tessdata() -> tuple[str | None, list[str]]:
    candidates = []
    try:
        td = fitz.get_tessdata()
        if td:
            candidates.append(td)
    except Exception:
        pass
    if os.environ.get("TESSDATA_PREFIX"):
        candidates.append(os.environ["TESSDATA_PREFIX"])
    candidates += [
        "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tessdata",
        "/usr/local/share/tessdata",
        "/opt/homebrew/share/tessdata",
        r"C:\Program Files\Tesseract-OCR\tessdata",
        r"C:\Program Files (x86)\Tesseract-OCR\tessdata",
    ]
    exe = shutil.which("tesseract")
    if exe:
        candidates.append(str(Path(exe).resolve().parent / "tessdata"))
    for base in candidates:
        for p in (Path(base), Path(base) / "tessdata"):
            if p.is_dir():
                langs = sorted(
                    f.stem for f in p.glob("*.traineddata") if f.stem != "osd"
                )
                if langs:
                    return str(p), langs
    return None, []


# ─────────────────────── Tareas en segundo plano ───────────────────────────
class TaskWorker(QThread):
    """Ejecuta una función pesada fuera del hilo de la interfaz (UI)."""
    progress = Signal(int, int, str)   # actual, total, mensaje
    finished_ok = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self):
        try:
            result = self.fn(self.progress.emit, self.is_cancelled)
            if not self._cancelled:
                self.finished_ok.emit(result)
        except Exception as ex:
            if not self._cancelled:
                self.failed.emit(str(ex))


def index_books_bg(db_path: str, use_fts: bool, paths: list[str],
                   emit_cb=None, cancel_cb=None) -> int:
    """Indexa una lista de libros usando su propia conexión SQLite (seguro para hilos)."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    table = "fts_pages" if use_fts else "plain_pages"
    done_books = 0
    try:
        total_books = len(paths)
        for bi, path in enumerate(paths, 1):
            if cancel_cb and cancel_cb():
                break
            conn.execute(f"DELETE FROM {table} WHERE path=?", (path,))
            try:
                doc = fitz.open(path)
            except Exception:
                continue
            name = Path(path).name
            try:
                n = doc.page_count
                for i in range(n):
                    if cancel_cb and cancel_cb():
                        break
                    try:
                        body = doc.load_page(i).get_text("text")
                    except Exception:
                        body = ""
                    if body.strip():
                        conn.execute(
                            f"INSERT INTO {table}(path,page,body) VALUES(?,?,?)",
                            (path, i, body),
                        )
                    if emit_cb and (i % 5 == 0 or i + 1 == n):
                        emit_cb(i + 1, n, f"Indexando ({bi}/{total_books}): {name} — pág. {i + 1}/{n}")
            finally:
                doc.close()
            if cancel_cb and cancel_cb():
                conn.rollback()
                break
            row_h = conn.execute("SELECT content_hash FROM books WHERE path=?", (path,)).fetchone()
            if row_h and not (row_h[0] or ""):
                digest = compute_file_hash(path)
                conn.execute(
                    "UPDATE books SET indexed_at=?, content_hash=? WHERE path=?",
                    (time.time(), digest, path),
                )
            else:
                conn.execute("UPDATE books SET indexed_at=? WHERE path=?", (time.time(), path))
            conn.commit()
            done_books += 1
    finally:
        conn.close()
    return done_books


# ─────────────────────────────── Anotaciones ───────────────────────────────
COLORS = {
    "yellow": (255, 235, 59), "green": (129, 230, 129), "blue": (128, 200, 255),
    "pink": (255, 150, 200), "orange": (255, 184, 108),
}
COLOR_NAMES = {"yellow": "Amarillo", "green": "Verde", "blue": "Azul",
               "pink": "Rosa", "orange": "Naranja"}


def union_rect(a, b):
    return fitz.Rect(min(a.x0, b.x0), min(a.y0, b.y0), max(a.x1, b.x1), max(a.y1, b.y1))


def join_words(words):
    out = ""
    for w in words:
        if out.endswith("-") and len(out) > 1 and w[:1].islower():
            out = out[:-1] + w
        else:
            out = f"{out} {w}" if out else w
    return out


def spans_to_json(spans):
    return json.dumps({str(p): [[r.x0, r.y0, r.x1, r.y1] for r in rs] for p, rs in spans.items()})


def spans_from_json(text):
    try:
        return {int(p): [fitz.Rect(*t) for t in rs] for p, rs in json.loads(text or "{}").items()}
    except Exception:
        return {}
_LATEX_CACHE_MAX = 256
_LATEX_CACHE: OrderedDict[str, str] = OrderedDict()
_LATEX_LOCK = threading.Lock()
_LATEX_ENGINE_CHECKED = False
_LATEX_ENGINE: str | None = None


def _normalize_hex_color(color: str | None, default: str = "111111") -> str:
    c = (color or "").strip().lstrip("#")
    if len(c) == 6 and all(ch in "0123456789abcdefABCDEF" for ch in c):
        return c.upper()
    return default


def _latex_env() -> dict:
    env = dict(os.environ)
    env.update(openin_any="p", openout_any="p")
    return env


def _find_latex_engine() -> str | None:
    global _LATEX_ENGINE_CHECKED, _LATEX_ENGINE
    with _LATEX_LOCK:
        if _LATEX_ENGINE_CHECKED:
            return _LATEX_ENGINE
        for engine in ("xelatex", "pdflatex"):
            found = shutil.which(engine)
            if found:
                _LATEX_ENGINE = found
                break
        _LATEX_ENGINE_CHECKED = True
        return _LATEX_ENGINE


def _render_latex_via_engine(expr: str, display: bool, engine: str, fg_color: str = "#111111") -> str | None:
    hex_fg = _normalize_hex_color(fg_color)
    if expr.lstrip().startswith("\\begin{"):
        body = expr
    else:
        body = f"\\[{expr}\\]" if display else f"${expr}$"
    tex_src = (
        "\\documentclass[preview,border=2pt]{standalone}\n"
        "\\usepackage{amsmath,amssymb,amsfonts,xcolor}\n"
        "\\begin{document}\n"
        f"\\color[HTML]{{{hex_fg}}}\n"
        f"{body}\n"
        "\\end{document}\n"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="lumen_tex_") as tmp:
            workdir = Path(tmp)
            texfile = workdir / "formula.tex"
            texfile.write_text(tex_src, encoding="utf-8")
            extra_kw = (
                {"creationflags": subprocess.CREATE_NO_WINDOW}
                if sys.platform == "win32" else {}
            )
            res = subprocess.run(
                [engine, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape",
                 texfile.name],
                cwd=workdir,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                env=_latex_env(),
                **extra_kw,
            )
            pdf_path = workdir / "formula.pdf"
            if res.returncode != 0 or not pdf_path.exists():
                return None
            doc = fitz.open(str(pdf_path))
            try:
                pix = doc.load_page(0).get_pixmap(matrix=fitz.Matrix(3, 3), alpha=True)
                png_bytes = pix.tobytes("png")
            finally:
                doc.close()
    except (subprocess.TimeoutExpired, OSError, RuntimeError):
        return None
    return f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}"


def _render_latex_mathtext(expr: str, display: bool, fg_color: str = "#111111") -> str | None:
    """API orientada a objetos (segura fuera del hilo principal de Qt)."""
    try:
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg

        hex_fg = f"#{_normalize_hex_color(fg_color)}"
        fig = Figure(figsize=(0.01, 0.01))
        FigureCanvasAgg(fig)
        fig.patch.set_alpha(0.0)
        fontsize = 14 if display else 11
        fig.text(0, 0, f"${expr}$", fontsize=fontsize, color=hex_fg)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", pad_inches=0.04, transparent=True)
        return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    except Exception:
        return None


def _latex_to_data_uri(expr: str, display: bool = False, fg_color: str = "#111111") -> str | None:
    expr = expr.strip()
    if not expr:
        return None
    hex_fg = _normalize_hex_color(fg_color)
    key = f"{int(display)}:{hex_fg}:{expr}"
    with _LATEX_LOCK:
        cached = _LATEX_CACHE.get(key)
        if cached:
            _LATEX_CACHE.move_to_end(key)
            return cached

    engine = _find_latex_engine()
    uri = _render_latex_via_engine(expr, display, engine, f"#{hex_fg}") if engine else None
    if not uri:
        uri = _render_latex_mathtext(expr, display, f"#{hex_fg}")
    if uri:
        with _LATEX_LOCK:
            _LATEX_CACHE[key] = uri
            _LATEX_CACHE.move_to_end(key)
            while len(_LATEX_CACHE) > _LATEX_CACHE_MAX:
                _LATEX_CACHE.popitem(last=False)
    return uri


def render_note_html(text: str, theme: str | None = None,
                     fg_color: str | None = None, muted_bg: str | None = None) -> str:
    if not text:
        return ""
    pal = THEMES.get(theme, THEMES["night"]) if theme else THEMES["day"]
    fg = fg_color or pal["text"]
    code_bg = muted_bg or pal["surface_hover"]
    out = []
    for kind, content in split_math(text):
        if kind == "text":
            out.append(html.escape(content.replace("\\$", "$")).replace("\n", "<br>"))
        elif kind == "block":
            uri = _latex_to_data_uri(content, display=True, fg_color=fg)
            if uri:
                out.append(f"<div style='margin:6px 0; text-align:center;'><img src='{uri}'/></div>")
            else:
                out.append(
                    f"<code style='background:{code_bg};color:{fg};"
                    f"padding:1px 3px;border-radius:3px;'>"
                    f"{html.escape('$' + content + '$')}</code>"
                )
        else:
            uri = _latex_to_data_uri(content, display=False, fg_color=fg)
            if uri:
                out.append(f"<img src='{uri}' style='vertical-align:middle;'/>")
            else:
                out.append(f"<code>{html.escape('$' + content + '$')}</code>")
    return "".join(out)


class _NoteRenderSignals(QObject):
    done = Signal(int, str)  # generation, html


class _NoteRenderTask(QRunnable):
    def __init__(self, gen: int, fn):
        super().__init__()
        self.gen = gen
        self.fn = fn
        self.signals = _NoteRenderSignals()

    def run(self):
        try:
            html_out = self.fn()
        except Exception:
            html_out = ""
        try:
            self.signals.done.emit(self.gen, html_out)
        except RuntimeError:
            pass

@dataclass
class Ann:
    id: int
    kind: str          # highlight | underline | strike
    color: str
    text: str
    note: str
    frac: float        # posición relativa en el documento (0–1)
    fontsize: float    # tamaño de letra con el que se creó (EPUB/MOBI/…)
    spans: dict        # página -> [Rect] en la maquetación actual


class NoteDialog(QDialog):
    def __init__(self, parent, quote: str, note: str = ""):
        super().__init__(parent)
        self._theme = getattr(parent, "app_theme", "night")
        self._render_gen = 0
        self._alive = True
        self.finished.connect(self._cancel_renders)

        self.setWindowTitle("Nota (admite fórmulas LaTeX con $...$)")
        self.resize(500, 380)
        lay = QVBoxLayout(self)
        q = QLabel("“" + (quote[:240] + "…" if len(quote) > 240 else quote) + "”")
        q.setWordWrap(True)
        q.setObjectName("noteQuote")
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Escribe tu nota… Puedes usar $E=mc^2$ o $$\\int_a^b f(x)\\,dx$$")
        self.edit.setPlainText(note)

        self.preview_lbl = QLabel("Vista previa (LaTeX):")
        self.preview_lbl.setObjectName("mutedSmall")
        self.preview = QTextBrowser()
        self.preview.setMaximumHeight(110)
        self.preview.setObjectName("latexPreview")
        # La vista previa compila LaTeX (puede tardar): se espera a que termines de teclear
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(600)
        self._preview_timer.timeout.connect(self._render_preview)
        self.edit.textChanged.connect(lambda: self._update_preview())
        self._update_preview(immediate=True)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(q)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.preview_lbl)
        lay.addWidget(self.preview)
        lay.addWidget(bb)
        self.edit.setFocus()

    def _cancel_renders(self):
        self._alive = False
        self._render_gen += 1
        self._preview_timer.stop()

    def _update_preview(self, immediate: bool = False):
        has_math = any(k != "text" for k, _ in split_math(self.edit.toPlainText()))
        self.preview_lbl.setVisible(has_math)
        self.preview.setVisible(has_math)
        if not has_math:
            self._preview_timer.stop()
            self._render_gen += 1
            self.preview.clear()
        elif immediate:
            self._render_preview()
        else:
            self._preview_timer.start()

    def _render_preview(self):
        text = self.edit.toPlainText()
        theme = self._theme
        pal = THEMES.get(theme, THEMES["night"])
        self._render_gen += 1
        gen = self._render_gen
        self.preview.setHtml(f"<p style='color:{pal['text_muted']};'><i>Renderizando fórmulas…</i></p>")
        task = _NoteRenderTask(gen, lambda: render_note_html(text, theme=theme))
        task.signals.done.connect(self._on_preview_rendered, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    def _on_preview_rendered(self, gen: int, html_out: str):
        if self._alive and gen == self._render_gen:
            self.preview.setHtml(html_out)

    def text(self) -> str:
        return self.edit.toPlainText().strip()


class AnnotBar(QFrame):
    colorPicked = Signal(str)
    kindPicked = Signal(str)
    noteClicked = Signal()
    copyClicked = Signal()
    deleteClicked = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("annotbar")
        self.setAutoFillBackground(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 5, 7, 5)
        lay.setSpacing(5)
        self._swatch_btns: list[tuple[QToolButton, str]] = []
        for name, (r, g, b) in COLORS.items():
            btn = QToolButton()
            btn.setFixedSize(22, 22)
            btn.setToolTip(f"Color {COLOR_NAMES[name].lower()}")
            btn.setProperty("swatch", True)
            btn.setStyleSheet(f"background: rgb({r},{g},{b});")
            btn.clicked.connect(lambda _=False, n=name: self.colorPicked.emit(n))
            self._swatch_btns.append((btn, name))
            lay.addWidget(btn)
        self._icon_btns: list[tuple[QToolButton, str, str]] = []
        self.hl_btn = QToolButton()
        self.hl_btn.setToolTip("Marcatextos (resaltar fondo)")
        self.hl_btn.setAutoRaise(True)
        self.hl_btn.setCheckable(True)
        self.hl_btn.clicked.connect(lambda: self.kindPicked.emit("highlight"))
        self._icon_btns.append((self.hl_btn, "highlight.svg", "M"))
        lay.addWidget(self.hl_btn)

        self.ul_btn = QToolButton()
        self.ul_btn.setToolTip("Subrayar (línea debajo del texto)")
        self.ul_btn.setAutoRaise(True)
        self.ul_btn.setCheckable(True)
        self.ul_btn.clicked.connect(lambda: self.kindPicked.emit("underline"))
        self._icon_btns.append((self.ul_btn, "underline.svg", "S̲"))
        lay.addWidget(self.ul_btn)

        self.st_btn = QToolButton()
        self.st_btn.setToolTip("Tachar")
        self.st_btn.setAutoRaise(True)
        self.st_btn.setCheckable(True)
        self.st_btn.clicked.connect(lambda: self.kindPicked.emit("strike"))
        self._icon_btns.append((self.st_btn, "strike.svg", "S̶"))
        lay.addWidget(self.st_btn)

        for tip, svg, fallback, sig in [
            ("Añadir o editar nota", "note_latex.svg", "✎", self.noteClicked.emit),
            ("Copiar texto", "copy.svg", "⧉", self.copyClicked.emit),
        ]:
            b = QToolButton()
            b.setToolTip(tip)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _=False, f=sig: f())
            self._icon_btns.append((b, svg, fallback))
            lay.addWidget(b)
        self.del_btn = QToolButton()
        self.del_btn.setToolTip("Eliminar anotación")
        self.del_btn.setAutoRaise(True)
        self.del_btn.clicked.connect(lambda: self.deleteClicked.emit())
        self._icon_btns.append((self.del_btn, "delete.svg", "✕"))
        lay.addWidget(self.del_btn)
        self.hide()

    def set_theme(self, theme: str):
        for btn, svg, fallback in self._icon_btns:
            ic = load_icon(svg, theme)
            btn.setIcon(ic)
            btn.setText("" if not ic.isNull() else fallback)

    def show_at(self, pos: QPoint, existing: bool, active_kind: str = "highlight"):
        self.del_btn.setVisible(existing)
        self.hl_btn.setChecked(active_kind == "highlight")
        self.ul_btn.setChecked(active_kind == "underline")
        self.st_btn.setChecked(active_kind == "strike")
        self.adjustSize()
        par = self.parentWidget()
        x = min(max(4, pos.x() - self.width() // 2), max(4, par.width() - self.width() - 4))
        y = pos.y() - self.height() - 14
        if y < 4:
            y = pos.y() + 20
        self.move(x, y)
        self.show()
        self.raise_()


# ───────────────────────────── Visor de páginas ────────────────────────────
class PageView(QAbstractScrollArea):
    """Desplazamiento continuo con renderizado perezoso, caché y vista doble."""

    pageChanged = Signal(int)
    selectionFinished = Signal(object)   # QPoint (coords. del viewport)
    annotationClicked = Signal(object, object)  # Ann, QPoint
    barHide = Signal()
    linkActivated = Signal(dict)
    undoRequested = Signal()
    redoRequested = Signal()
    GAP = 14
    SPREAD_GAP = 16
    REFLOW_W, REFLOW_H = 540, 780  # tamaño de página para EPUB/MOBI/FB2/TXT

    def __init__(self):
        super().__init__()
        self.doc = None
        self.n = 0
        self.base: list[tuple[float, float]] = []
        self.offsets: list[float] = []
        self.row_offsets: list[float] = []
        self.total = 0
        self.maxw = 0.0
        self.zoom = 1.0
        self.fit_mode = "width"   # "width" | "page" | "none"
        self.double_page = False
        self.cover_offset = True  # en vista doble, la portada (pág. 1) va sola
        self.theme = "night"
        self.fontsize = 12.0
        self.cache: OrderedDict = OrderedDict()
        self.hits: dict[int, list] = {}
        self.current_hit: tuple[int, int] | None = None
        self.layout_id = 0
        self._last_page = -1
        self._quiet = False
        self._words: dict[int, list] = {}
        self._links: dict[int, list[dict]] = {}
        self.ann_by_page: dict[int, list] = {}
        self.sel_spans: dict = {}
        self.sel_text = ""
        self._sel_a = self._sel_b = None
        self._press = None
        self._press_word = None
        self._dragging = False
        self._hover_ann = None
        self._hover_link = None
        self.viewport().setMouseTracking(True)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.verticalScrollBar().setSingleStep(70)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(lambda _: self.viewport().update())

    # --- documento ---
    def set_document(self, doc):
        self.doc = doc
        self.relayout()

    def clear(self):
        self.doc = None
        self.n = 0
        self.base, self.offsets, self.row_offsets = [], [], []
        self.cache.clear()
        self.hits.clear()
        self._words.clear()
        self.ann_by_page = {}
        self.clear_selection(update=False)
        self.viewport().update()

    def refresh(self):
        """Recalcula el layout (p. ej. al cambiar entre vista única y vista doble)."""
        if self.doc:
            self._apply_zoom(page=self.current_page())
        else:
            self.viewport().update()

    def relayout(self):
        """Recalcula tamaños de página (también tras cambiar la fuente)."""
        d = self.doc
        self._quiet = True
        self.offsets = []
        self.row_offsets = []
        if d.is_reflowable:
            d.layout(width=self.REFLOW_W, height=self.REFLOW_H, fontsize=self.fontsize)
            self.n = d.page_count
            self.base = [(float(self.REFLOW_W), float(self.REFLOW_H))] * self.n
        else:
            self.n = d.page_count
            self.base = []
            for i in range(self.n):
                r = d.load_page(i).rect
                self.base.append((r.width, r.height))
        self.layout_id += 1
        self.cache.clear()
        self.hits.clear()
        self.current_hit = None
        self._words.clear()
        self.ann_by_page = {}
        self.clear_selection(update=False)
        self._apply_zoom(page=0)
        self._quiet = False
        self._last_page = -1

    def _row_count(self) -> int:
        if not self.n:
            return 0
        if not self.double_page:
            return self.n
        if self.cover_offset:
            return 1 + self.n // 2
        return (self.n + 1) // 2

    def _row_pages(self, row: int) -> list[int]:
        if not self.double_page:
            return [row]
        if self.cover_offset:
            if row == 0:
                return [0]
            p0 = 1 + (row - 1) * 2
            return [p0, p0 + 1] if p0 + 1 < self.n else [p0]
        p0 = row * 2
        return [p0, p0 + 1] if p0 + 1 < self.n else [p0]

    def _row_for_page(self, page: int) -> int:
        if not self.double_page:
            return page
        if self.cover_offset:
            return 0 if page == 0 else 1 + (page - 1) // 2
        return page // 2

    def _apply_zoom(self, page=None):
        if not self.base:
            return
        vp = self.viewport()
        if vp.width() < 60:
            return
        if page is None:
            page = self.current_page()
        if self.fit_mode in ("width", "page"):
            widths = sorted(w for w, _ in self.base)
            heights = sorted(h for _, h in self.base)
            med_w = widths[len(widths) // 2]
            med_h = heights[len(heights) // 2]
            any_spread = self.double_page and (
                self.n > 2 or (self.n == 2 and not self.cover_offset)
            )
            if any_spread:
                avail_w = max(80.0, vp.width() - 2 * self.GAP - self.SPREAD_GAP)
                zw = avail_w / (2.0 * med_w)
            else:
                zw = max(80.0, vp.width() - 2 * self.GAP) / med_w
            if self.fit_mode == "page":
                zh = max(80.0, vp.height() - 2 * self.GAP) / med_h
                self.zoom = max(0.2, min(zw, zh))
            else:
                self.zoom = max(0.2, zw)

        y = float(self.GAP)
        self.offsets = [0.0] * self.n
        self.row_offsets = []
        max_row_w = 0.0
        for row in range(self._row_count()):
            ps = self._row_pages(row)
            self.row_offsets.append(y)
            row_h = max(self.base[p][1] for p in ps) * self.zoom
            row_w = sum(self.base[p][0] for p in ps) * self.zoom + (self.SPREAD_GAP if len(ps) == 2 else 0)
            max_row_w = max(max_row_w, row_w)
            for p in ps:
                self.offsets[p] = y
            y += row_h + self.GAP

        self.total = int(y)
        self.maxw = max_row_w
        vb, hb = self.verticalScrollBar(), self.horizontalScrollBar()
        vb.setRange(0, max(0, self.total - vp.height()))
        vb.setPageStep(vp.height())
        hb.setRange(0, max(0, int(self.maxw) + 2 * self.GAP - vp.width()))
        hb.setPageStep(vp.width())
        self.go_to(page)
        self.viewport().update()

    def _page_left(self, i: int, vw: float, sx: float) -> float:
        """Coordenada X izquierda de la página `i` en el viewport."""
        z = self.zoom
        canvas_w = max(vw, self.maxw + 2 * self.GAP)
        if not self.double_page:
            pw = self.base[i][0] * z
            return (canvas_w - pw) / 2 - sx
        row = self._row_for_page(i)
        ps = self._row_pages(row)
        if len(ps) == 1:
            pw = self.base[i][0] * z
            return (canvas_w - pw) / 2 - sx
        p_left, p_right = ps
        wl = self.base[p_left][0] * z
        wr = self.base[p_right][0] * z
        spread_w = wl + self.SPREAD_GAP + wr
        x0 = (canvas_w - spread_w) / 2 - sx
        return x0 if i == p_left else x0 + wl + self.SPREAD_GAP

    # --- navegación ---
    def current_page(self) -> int:
        if not self.row_offsets:
            return 0
        y = self.verticalScrollBar().value() + self.viewport().height() // 3
        row = min(len(self.row_offsets) - 1, max(0, bisect_right(self.row_offsets, y) - 1))
        return self._row_pages(row)[0]

    def go_to(self, page: int):
        if not self.offsets:
            return
        page = max(0, min(self.n - 1, page))
        self.verticalScrollBar().setValue(int(self.offsets[page]) - self.GAP)

    def go_to_rect(self, page: int, rect):
        if not self.offsets:
            return
        page = max(0, min(self.n - 1, page))
        y = int(self.offsets[page] + rect.y0 * self.zoom) - self.viewport().height() // 3
        self.verticalScrollBar().setValue(max(0, y))
        self.viewport().update()

    def _on_scroll(self, _):
        self.viewport().update()
        if self._quiet:
            return
        p = self.current_page()
        if p != self._last_page:
            self._last_page = p
            self.pageChanged.emit(p)

    def set_zoom(self, z: float):
        self.fit_mode = "none"
        self.zoom = min(6.0, max(0.2, z))
        self._apply_zoom()

    def fit_width(self):
        self.fit_mode = "width"
        self._apply_zoom()

    def fit_page(self):
        self.fit_mode = "page"
        self._apply_zoom()

    def set_theme(self, theme: str):
        self.theme = theme
        self.cache.clear()
        self.viewport().update()

    # --- eventos ---
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.doc:
            self._apply_zoom()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1))
            e.accept()
        else:
            super().wheelEvent(e)

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Undo):
            self.undoRequested.emit()
            return
        if e.matches(QKeySequence.Redo):
            self.redoRequested.emit()
            return
        if e.matches(QKeySequence.Copy) and self.sel_text:
            QApplication.clipboard().setText(self.sel_text)
            return
        vb = self.verticalScrollBar()
        k, shift = e.key(), bool(e.modifiers() & Qt.ShiftModifier)
        if k == Qt.Key_Space:
            vb.setValue(vb.value() + (-1 if shift else 1) * int(vb.pageStep() * 0.9))
        elif k in (Qt.Key_Right, Qt.Key_N) and self.horizontalScrollBar().maximum() == 0:
            if self._row_count():
                target_row = min(self._row_count() - 1, self._row_for_page(self.current_page()) + 1)
                self.go_to(self._row_pages(target_row)[0])
        elif k in (Qt.Key_Left, Qt.Key_P) and self.horizontalScrollBar().maximum() == 0:
            if self._row_count():
                target_row = max(0, self._row_for_page(self.current_page()) - 1)
                self.go_to(self._row_pages(target_row)[0])
        else:
            super().keyPressEvent(e)

    # --- texto, selección y anotaciones ---
    def words(self, i: int):
        w = self._words.get(i)
        if w is None:
            raw = self.doc.load_page(i).get_text("words")
            w = [(fitz.Rect(t[:4]), t[4], t[5], t[6]) for t in raw]
            self._words[i] = w
        return w

    def nearest_word(self, i: int, pt):
        best, bd = None, 1e18
        for k, (r, _t, _b, _l) in enumerate(self.words(i)):
            dx = max(r.x0 - pt.x, 0, pt.x - r.x1)
            dy = max(r.y0 - pt.y, 0, pt.y - r.y1)
            d = dx * dx + 4 * dy * dy
            if d < bd:
                best, bd = k, d
        return best, bd ** 0.5

    def locate(self, pos):
        if not self.row_offsets:
            return 0, fitz.Point(0, 0)
        sy = self.verticalScrollBar().value()
        sx = self.horizontalScrollBar().value()
        vw = self.viewport().width()
        y = pos.y() + sy
        row = min(len(self.row_offsets) - 1, max(0, bisect_right(self.row_offsets, y) - 1))
        ps = self._row_pages(row)
        i = ps[0]
        if len(ps) == 2:
            left0 = self._page_left(ps[0], vw, sx)
            left1 = self._page_left(ps[1], vw, sx)
            pw0 = self.base[ps[0]][0] * self.zoom
            mid = (left0 + pw0 + left1) / 2
            if pos.x() >= mid:
                i = ps[1]
        left = self._page_left(i, vw, sx)
        return i, fitz.Point((pos.x() - left) / self.zoom, (y - self.offsets[i]) / self.zoom)

    def range_spans(self, a, b):
        if b < a:
            a, b = b, a
        spans, parts = {}, []
        for p in range(a[0], b[0] + 1):
            ws = self.words(p)
            if not ws:
                continue
            lo = a[1] if p == a[0] else 0
            hi = b[1] if p == b[0] else len(ws) - 1
            lines: OrderedDict = OrderedDict()
            for k in range(lo, hi + 1):
                r, t, blk, ln = ws[k]
                key = (blk, ln)
                lines[key] = union_rect(lines[key], r) if key in lines else fitz.Rect(r)
                parts.append(t)
            if lines:
                spans[p] = list(lines.values())
        return spans, join_words(parts)

    def has_selection(self) -> bool:
        return bool(self.sel_text.strip())

    def clear_selection(self, update=True):
        self.sel_spans, self.sel_text = {}, ""
        self._sel_a = self._sel_b = None
        if update:
            self.viewport().update()

    def set_annotations(self, anns):
        self.ann_by_page = {}
        for a in anns:
            for p in a.spans:
                self.ann_by_page.setdefault(p, []).append(a)
        self.viewport().update()

    def ann_at(self, pos):
        p, pt = self.locate(pos)
        for a in self.ann_by_page.get(p, []):
            for r in a.spans.get(p, []):
                if r.x0 - 1 <= pt.x <= r.x1 + 1 and r.y0 - 1 <= pt.y <= r.y1 + 1:
                    return a
        return None
    
    def links(self, i: int) -> list[dict]:
        cached = self._links.get(i)
        if cached is not None:
            return cached
        items: list[dict] = []
        try:
            for lk in self.doc.load_page(i).get_links() or []:
                rect_raw = lk.get("from")
                if not rect_raw:
                    continue
                entry = dict(lk)
                entry["rect"] = fitz.Rect(rect_raw)
                items.append(entry)
        except Exception:
            items = []
        self._links[i] = items
        return items

    def link_at(self, pos) -> dict | None:
        if not self.doc or not self.offsets:
            return None
        p, pt = self.locate(pos)
        for lk in self.links(p):
            if lk["rect"].contains(pt):
                return lk
        return None

    def _find(self, snippet, pages, last):
        for size in (30, 16):
            sn = snippet[-size:] if last else snippet[:size]
            if len(sn) < 3:
                continue
            for p in pages:
                rects = self.doc.load_page(p).search_for(sn)
                if rects:
                    r = rects[-1] if last else rects[0]
                    pt = fitz.Point(r.x1 - 1 if last else r.x0 + 1, (r.y0 + r.y1) / 2)
                    k, _ = self.nearest_word(p, pt)
                    if k is not None:
                        return (p, k)
        return None

    def reanchor(self, ann):
        if self.n == 0 or not ann.text:
            return None
        exp = round(ann.frac * (self.n - 1))
        win = max(4, int(self.n * 0.03))
        pages = sorted(range(max(0, exp - win), min(self.n, exp + win + 1)),
                       key=lambda p: abs(p - exp))
        s0 = self._find(ann.text, pages, False)
        if not s0:
            return None
        e0 = self._find(ann.text, range(s0[0], min(self.n, s0[0] + 40)), True)
        if not e0 or e0 < s0:
            e0 = s0
        spans, _ = self.range_spans(s0, e0)
        return spans or None

    # --- ratón ---
    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.doc or not self.offsets:
            return super().mousePressEvent(e)
        self.barHide.emit()
        self._press = e.position().toPoint()
        p, pt = self.locate(self._press)
        k, _ = self.nearest_word(p, pt)
        self._press_word = (p, k) if k is not None else None
        self._dragging = False
        self.clear_selection()
        self.setFocus()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if (e.buttons() & Qt.LeftButton) and self._press is not None:
            if not self._dragging and (pos - self._press).manhattanLength() < 5:
                return
            self._dragging = True
            vb, vh = self.verticalScrollBar(), self.viewport().height()
            if pos.y() < 16:
                vb.setValue(vb.value() - 35)
            elif pos.y() > vh - 16:
                vb.setValue(vb.value() + 35)
            p, pt = self.locate(pos)
            k, _ = self.nearest_word(p, pt)
            if k is not None and self._press_word and (p, k) != self._sel_b:
                self._sel_a, self._sel_b = self._press_word, (p, k)
                self.sel_spans, self.sel_text = self.range_spans(self._sel_a, self._sel_b)
                self.viewport().update()
            return
        if not self.doc or not self.offsets:
            return
        ann = self.ann_at(pos)
        lnk = None if ann is not None else self.link_at(pos)
        if ann is not self._hover_ann or lnk is not self._hover_link:
            self._hover_ann = ann
            self._hover_link = lnk
            if ann is not None and ann.note:
                QToolTip.showText(
                    e.globalPosition().toPoint(),
                    "<qt><div style='white-space:pre-wrap'>" + html.escape(ann.note) + "</div></qt>",
                    self.viewport(),
                )
            elif lnk is not None:
                tip = ""
                kind = lnk.get("kind")
                if kind in (fitz.LINK_GOTO, fitz.LINK_NAMED) and isinstance(lnk.get("page"), int):
                    tip = f"Ir a página {lnk['page'] + 1}"
                elif kind == fitz.LINK_URI and lnk.get("uri"):
                    tip = str(lnk["uri"])
                if tip:
                    QToolTip.showText(e.globalPosition().toPoint(), tip, self.viewport())
                else:
                    QToolTip.hideText()
            else:
                QToolTip.hideText()
        if ann is not None or lnk is not None:
            self.viewport().setCursor(Qt.PointingHandCursor)
        else:
            p, pt = self.locate(pos)
            k, d = self.nearest_word(p, pt)
            self.viewport().setCursor(Qt.IBeamCursor if k is not None and d < 5 else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self._press is None:
            return super().mouseReleaseEvent(e)
        pos = e.position().toPoint()
        self._press = None
        if self._dragging:
            self._dragging = False
            if self.has_selection():
                self.selectionFinished.emit(pos)
            return
        ann = self.ann_at(pos)
        if ann is not None:
            self.annotationClicked.emit(ann, pos)
            return
        lnk = self.link_at(pos)
        if lnk is not None:
            self.linkActivated.emit(lnk)

    def mouseDoubleClickEvent(self, e):
        if e.button() != Qt.LeftButton or not self.doc or not self.offsets:
            return super().mouseDoubleClickEvent(e)
        pos = e.position().toPoint()
        p, pt = self.locate(pos)
        k, d = self.nearest_word(p, pt)
        if k is None or d > 8:
            return
        self._sel_a = self._sel_b = (p, k)
        self.sel_spans, self.sel_text = self.range_spans(self._sel_a, self._sel_b)
        self.viewport().update()
        if self.has_selection():
            self.selectionFinished.emit(pos)

    def _draw_annotations(self, p, i, left, top):
        z = self.zoom
        night = self.theme == "night"
        for a in self.ann_by_page.get(i, []):
            r, g, b = COLORS.get(a.color, COLORS["yellow"])
            rects = a.spans.get(i, [])
            for rc in rects:
                rf = QRectF(left + rc.x0 * z, top + rc.y0 * z, rc.width * z, rc.height * z)
                if a.kind == "highlight":
                    if night:
                        p.fillRect(rf, QColor(r, g, b, 110))
                    else:
                        p.setCompositionMode(QPainter.CompositionMode_Multiply)
                        p.fillRect(rf, QColor(r, g, b))
                        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                else:
                    if night:
                        col = QColor(r, g, b)
                    elif a.color == "yellow":
                        col = QColor(185, 138, 0)
                    else:
                        col = QColor(int(r * 0.72), int(g * 0.68), int(b * 0.68))
                    y = rf.bottom() - 0.5 if a.kind == "underline" else rf.center().y()
                    pen = QPen(col, max(1.8, z * 1.5))
                    pen.setCapStyle(Qt.RoundCap)
                    p.setPen(pen)
                    p.drawLine(QPointF(rf.left(), y), QPointF(rf.right(), y))
            if a.note and rects and i == max(a.spans):
                lr = rects[-1]
                ic = QRectF(left + lr.x1 * z + 3, top + lr.y0 * z - 2, 15, 15)
                p.setPen(QPen(QColor(110, 80, 0), 1))
                p.setBrush(QColor(r, g, b))
                p.drawRoundedRect(ic, 3, 3)
                p.setBrush(Qt.NoBrush)
                for dy in (4, 7.5, 11):
                    p.drawLine(int(ic.left() + 3), int(ic.top() + dy), int(ic.right() - 3), int(ic.top() + dy))

    # --- dibujo ---
    def _pixmap(self, i: int) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (i, round(self.zoom, 3), self.theme, self.layout_id, dpr)
        pm = self.cache.get(key)
        if pm is not None:
            self.cache.move_to_end(key)
            return pm
        s = self.zoom * dpr
        pix = self.doc.load_page(i).get_pixmap(matrix=fitz.Matrix(s, s), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride,
                     QImage.Format_RGB888).convertToFormat(QImage.Format_RGB32)
        if self.theme == "night":
            img.invertPixels()
        elif self.theme == "sepia":
            q = QPainter(img)
            q.setCompositionMode(QPainter.CompositionMode_Multiply)
            q.fillRect(img.rect(), QColor(246, 230, 196))
            q.end()
        pm = QPixmap.fromImage(img)
        self.cache[key] = pm
        while len(self.cache) > 36:
            self.cache.popitem(last=False)
        return pm

    def paintEvent(self, _):
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.viewport().rect(), QColor(BACKGROUNDS[self.theme]))
        if not self.doc or not self.row_offsets:
            return
        sy = self.verticalScrollBar().value()
        sx = self.horizontalScrollBar().value()
        vw, vh = self.viewport().width(), self.viewport().height()
        z = self.zoom
        row = max(0, bisect_right(self.row_offsets, sy) - 1)
        rc = len(self.row_offsets)
        while row < rc:
            top = self.row_offsets[row] - sy
            if top > vh:
                break
            ps = self._row_pages(row)
            row_h = max(self.base[i][1] for i in ps) * z
            if top + row_h >= 0:
                for i in ps:
                    w, h = self.base[i]
                    pw, ph = w * z, h * z
                    left = self._page_left(i, vw, sx)
                    pm = self._pixmap(i)
                    p.drawPixmap(QRectF(left, top, pw, ph), pm, QRectF(pm.rect()))
                    self._draw_annotations(p, i, left, top)
                    for k, r in enumerate(self.hits.get(i, [])):
                        cur = self.current_hit == (i, k)
                        p.fillRect(
                            QRectF(left + r.x0 * z, top + r.y0 * z, r.width * z, r.height * z),
                            QColor(255, 140, 0, 140) if cur else QColor(255, 225, 0, 110),
                        )
                    for r in self.sel_spans.get(i, []):
                        p.fillRect(
                            QRectF(left + r.x0 * z, top + r.y0 * z, r.width * z, r.height * z),
                            QColor(70, 130, 255, 95),
                        )
            row += 1


# ─────────────────────────────── Biblioteca ────────────────────────────────
class Library(QWidget):
    openRequested = Signal(str)      # abrir el lector directamente
    detailRequested = Signal(str)    # entrar al submenú de detalle/edición
    addFilesRequested = Signal()
    addFolderRequested = Signal()
    globalSearchRequested = Signal()
    reindexRequested = Signal()
    exportBibRequested = Signal()
    studyReviewRequested = Signal()
    themeRequested = Signal()

    FILTER_ALL = ("all", None)
    FILTER_PENDING = ("pending", None)

    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self._scaled_covers: dict[tuple, QPixmap] = {}
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self.refresh)
        self.current_filter = self.FILTER_ALL

        # --- panel de filtros (categorías, materias, semestres, etiquetas, pendientes) ---
        self.filters = QTreeWidget()
        self.filters.setHeaderHidden(True)
        self.filters.setMinimumWidth(160)
        self.filters.setMaximumWidth(190)
        self.filters.itemClicked.connect(self._select_filter)
        self.filters.setContextMenuPolicy(Qt.CustomContextMenu)
        self.filters.customContextMenuRequested.connect(self._filters_menu)

        # --- barra superior ---
        self.search = QLineEdit(placeholderText="Buscar en la biblioteca…")
        self.search.setClearButtonEnabled(True)
        self.sort = QComboBox()
        self.sort.addItems(["Recientes", "Título", "Autor", "Añadidos"])
        b1, b2 = QPushButton("Agregar archivos"), QPushButton("Agregar carpeta")
        b3 = QPushButton("Buscar en biblioteca…")
        b4 = QPushButton("Reindexar")
        b4.setToolTip("Reindexa el texto de los libros nuevos o modificados para la búsqueda global")
        b_bib = QPushButton("Exportar .bib")
        b_bib.setToolTip("Exporta los libros visibles (según el filtro actual) a un archivo BibTeX")
        b_study = QPushButton("Repasar notas")
        b_study.setToolTip("Abrir modo de estudio con todas tus anotaciones por materia o semestre")
        self.theme_btn = QPushButton("Tema: Noche")
        self.theme_btn.setToolTip("Cambiar tema: Noche / Día (T)")
        self._theme = "night"
        self._icon_btns = [
            (b1, "add_files.svg"),
            (b2, "add_folder.svg"),
            (b3, "search_library.svg"),
            (b4, "reindex.svg"),
            (b_bib, "export_bib.svg"),
            (b_study, "study_review.svg"),
        ]

        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.sort)
        top.addWidget(b3)
        top.addWidget(b4)
        top.addWidget(b1)
        top.addWidget(b2)
        top.addWidget(b_bib)
        top.addWidget(b_study)
        top.addWidget(self.theme_btn)

        self.filter_lbl = QLabel("Todos los libros")
        self.filter_lbl.setStyleSheet("font-weight: bold;")

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setIconSize(QSize(150, 210))
        self.list.setGridSize(QSize(178, 300))
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setWordWrap(True)
        self.list.setUniformItemSizes(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)

        self.empty = QLabel("Tu biblioteca está vacía.\n\n"
                            "Arrastra libros aquí o usa «Agregar archivos».")
        self.empty.setAlignment(Qt.AlignCenter)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.addLayout(top)
        rlay.addWidget(self.filter_lbl)
        rlay.addWidget(self.list, 1)
        rlay.addWidget(self.empty, 1)

        split = QSplitter()
        split.addWidget(self.filters)
        split.addWidget(right)
        split.setStretchFactor(1, 1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)

        b1.clicked.connect(self.addFilesRequested)
        b2.clicked.connect(self.addFolderRequested)
        b3.clicked.connect(self.globalSearchRequested)
        b4.clicked.connect(self.reindexRequested)
        b_bib.clicked.connect(self.exportBibRequested)
        b_study.clicked.connect(self.studyReviewRequested)
        self.theme_btn.clicked.connect(self.themeRequested)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.sort.currentIndexChanged.connect(self.refresh)
        self.list.itemActivated.connect(lambda it: self.detailRequested.emit(it.data(Qt.UserRole)))
        self.list.customContextMenuRequested.connect(self._menu)
        self.rebuild_filters()
        self.refresh()

        self.split = split
        self.split.setObjectName("librarySplitter")

    def _relocate_book(self, old_path: str):
        pattern = " ".join(f"*{ext}" for ext in sorted(EXTS))
        start_dir = str(Path(old_path).parent) if Path(old_path).parent.exists() else str(Path.home())
        new_file, _ = QFileDialog.getOpenFileName(
            self, "Reubicar archivo del libro", start_dir, f"Documentos ({pattern})"
        )
        if not new_file:
            return
        resolved = str(Path(new_file).resolve())
        if resolved != old_path and self.store.get(resolved):
            QMessageBox.warning(self, APP, "Ese archivo ya está registrado como otro libro en la biblioteca.")
            return
        row = self.store.get(old_path)
        old_hash = (row["content_hash"] or "") if row else ""
        new_hash = compute_file_hash(resolved)
        if old_hash and new_hash and old_hash != new_hash:
            resp = QMessageBox.question(
                self, APP,
                "El contenido del archivo seleccionado (SHA-256) no coincide con el libro registrado.\n\n"
                "¿Reubicarlo de todos modos? Se conservarán progreso, marcadores y anotaciones.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if resp != QMessageBox.Yes:
                return
        try:
            self.store.relocate_book(old_path, resolved, new_hash)
        except ValueError as ex:
            QMessageBox.warning(self, APP, str(ex))
            return
        # Si aplicaste el paso 5 usa self._scaled_covers; en la base sin paso 5 usa self._covers:
        self._scaled_covers = {k: v for k, v in self._scaled_covers.items() if k[0] != old_path}
        self.rebuild_filters()
        self.refresh()
        win = self.window()
        if hasattr(win, "statusBar"):
            win.statusBar().showMessage(f"Libro reubicado: {Path(resolved).name}", 4500)



    def set_theme(self, theme: str):
        self._theme = theme
        for btn, svg in self._icon_btns:
            btn.setIcon(load_icon(svg, theme))
        theme_svg = {"day": "theme_day.svg", "sepia": "theme_sepia.svg", "night": "theme_night.svg"}[theme]
        self.theme_btn.setIcon(load_icon(theme_svg, theme))
        self.theme_btn.setText(f"Tema: {THEME_NAMES[theme]}")
        self.rebuild_filters()

    # --- filtros ---
    def rebuild_filters(self):
        self.filters.clear()
        it_all = QTreeWidgetItem(["Todos los libros"])
        it_all.setData(0, Qt.UserRole, self.FILTER_ALL)
        self.filters.addTopLevelItem(it_all)

        it_pending = QTreeWidgetItem(["Pendientes de tarea"])
        it_pending.setData(0, Qt.UserRole, self.FILTER_PENDING)
        it_pending.setIcon(0, load_icon("pending_task.svg", self._theme))
        self.filters.addTopLevelItem(it_pending)

        # --- Categorías / subcarpetas personalizadas ---
        root_col = QTreeWidgetItem(["Categorías"])
        root_col.setData(0, Qt.UserRole, ("col_root", None))
        root_col.setIcon(0, load_icon("category_folder.svg", self._theme))
        all_cols = self.store.collections()
        by_parent: dict[int | None, list] = {}
        for c in all_cols:
            by_parent.setdefault(c["parent_id"], []).append(c)

        selected_item = it_all

        def add_nodes(parent_item: QTreeWidgetItem, parent_id: int | None):
            nonlocal selected_item
            for c in by_parent.get(parent_id, []):
                n = len(self.store.books_in_collection_tree(c["id"]))
                node = QTreeWidgetItem([f"{c['name']} ({n})" if n else c["name"]])
                node.setData(0, Qt.UserRole, ("collection", c["id"]))
                parent_item.addChild(node)
                if self.current_filter == ("collection", c["id"]):
                    selected_item = node
                add_nodes(node, c["id"])

        add_nodes(root_col, None)
        self.filters.addTopLevelItem(root_col)
        root_col.setExpanded(True)

        def group(label, kind, values):
            nonlocal selected_item
            parent = QTreeWidgetItem([label])
            parent.setData(0, Qt.UserRole, None)
            for v in values:
                child = QTreeWidgetItem([v])
                child.setData(0, Qt.UserRole, (kind, v))
                parent.addChild(child)
                if self.current_filter == (kind, v):
                    selected_item = child
            self.filters.addTopLevelItem(parent)
            parent.setExpanded(True)

        group("Materias", "subject", self.store.distinct_values("subject"))
        group("Semestres", "semester", self.store.distinct_values("semester"))
        group("Etiquetas", "tag", self.store.distinct_tags())
        self.filters.setCurrentItem(selected_item)

    def _filters_menu(self, pos):
        it = self.filters.itemAt(pos)
        if not it:
            return
        data = it.data(0, Qt.UserRole)
        kind = data[0] if data else None
        val = data[1] if data else None

        m = QMenu(self)
        a_new_root = a_new_sub = a_ren = a_del = None

        # --- Categorías / subcarpetas personalizadas ---
        if kind == "col_root":
            a_new_root = m.addAction("Añadir elemento (categoría)…")
        elif kind == "collection":
            label = re.sub(r"\s*\(\d+\)$", "", it.text(0))
            a_new_sub = m.addAction(f"Añadir subcarpeta en «{label}»…")
            a_ren = m.addAction("Renombrar…")
            a_del = m.addAction("Eliminar carpeta")
        else:
            # Los grupos "Materias" / "Semestres" / "Etiquetas" no tienen menú
            # propio: esos valores solo se crean asignándolos a un libro desde
            # «Editar / detalles…», así que aquí no hay nada útil que ofrecer.
            return

        if m.isEmpty():
            return
        chosen = m.exec(self.filters.viewport().mapToGlobal(pos))
        if not chosen:
            return

        if chosen is a_new_root:
            name, ok = QInputDialog.getText(self, "Añadir elemento", "Nombre (ej. Novelas):")
            if ok and name.strip():
                self.store.add_collection(name, None)
                self.rebuild_filters()
                self.refresh()
        elif a_new_sub and chosen is a_new_sub:
            name, ok = QInputDialog.getText(self, "Añadir subcarpeta", "Nombre (ej. Clásicos, Ligeras):")
            if ok and name.strip():
                self.store.add_collection(name, val)
                self.rebuild_filters()
                self.refresh()
        elif a_ren and chosen is a_ren:
            name, ok = QInputDialog.getText(self, "Renombrar", "Nuevo nombre:")
            if ok and name.strip():
                self.store.rename_collection(val, name)
                if self.current_filter == ("collection", val):
                    self.filter_lbl.setText(f"Categoría: {name.strip()}")
                self.rebuild_filters()
                self.refresh()
        elif a_del and chosen is a_del:
            if QMessageBox.question(
                self, "Eliminar carpeta",
                "¿Eliminar esta carpeta y sus subcarpetas? Los libros no se borrarán.",
            ) == QMessageBox.Yes:
                subtree = set(self.store.collection_subtree_ids(val))
                self.store.delete_collection(val)
                if self.current_filter[0] == "collection" and self.current_filter[1] in subtree:
                    self.current_filter = self.FILTER_ALL
                    self.filter_lbl.setText("Todos los libros")
                self.rebuild_filters()
                self.refresh()

    def _select_filter(self, it, _col=0):
        data = it.data(0, Qt.UserRole)
        if data is None or data[0] == "col_root":
            return
        self.current_filter = data
        names = {"all": "Todos los libros", "pending": "Pendientes de tarea",
                 "subject": "Materia", "semester": "Semestre", "tag": "Etiqueta",
                 "collection": "Categoría"}
        kind, value = data
        if kind in ("all", "pending"):
            self.filter_lbl.setText(it.text(0))
        elif kind == "collection":
            label = re.sub(r"\s*\(\d+\)$", "", it.text(0))
            self.filter_lbl.setText(f"Categoría: {label}")
        else:
            self.filter_lbl.setText(f"{names[kind]}: {value}")
        self.refresh()

    def _matches_filter(self, r) -> bool:
        kind, value = self.current_filter
        if kind == "all":
            return True
        if kind == "pending":
            return bool(r["task_desc"]) and not r["task_done"]
        if kind == "subject":
            return r["subject"] == value
        if kind == "semester":
            return r["semester"] == value
        if kind == "tag":
            return value in [t.strip() for t in (r["tags"] or "").split(",") if t.strip()]
        if kind == "collection" and value is not None:
            return r["path"] in self._collection_paths_cache
        return True

    def visible_rows(self, all_rows=None):
        if all_rows is None:
            all_rows = self.store.all()
        kind, value = self.current_filter
        if kind == "collection" and value is not None:
            self._collection_paths_cache = self.store.books_in_collection_tree(value)
        else:
            self._collection_paths_cache = set()
        rows = [r for r in all_rows if self._matches_filter(r)]
        q = self.search.text().lower().strip()
        if q:
            rows = [r for r in rows if q in f"{r['title']} {r['author']} {r['subject']} "
                                            f"{r['semester']} {r['tags']}".lower()]
        return rows

    def refresh(self, *_):
        all_rows = self.store.all()
        rows = self.visible_rows(all_rows)
        keys = {
            0: lambda r: (-r["last_opened"], -r["added"]),
            1: lambda r: r["title"].lower(),
            2: lambda r: (r["author"] or "~").lower(),
            3: lambda r: -r["added"],
        }
        rows.sort(key=keys[self.sort.currentIndex()])
        self.list.clear()
        for r in rows:
            path = r["path"]
            custom = r["custom_cover"] or ""
            try:
                cover_mtime = Path(custom).stat().st_mtime_ns if custom else 0
            except OSError:
                cover_mtime = 0
            cache_key = (path, custom, cover_mtime, r["title"])
            if cache_key not in self._scaled_covers:
                raw = make_cover(path, r["title"], custom)
                scaled = raw.scaled(150, 210, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                bp = QPainter(scaled)
                bp.setPen(QColor(128, 128, 128))
                bp.drawRect(0, 0, scaled.width() - 1, scaled.height() - 1)
                bp.end()
                self._scaled_covers[cache_key] = scaled
            pm = self._scaled_covers[cache_key]
            if r["task_desc"] and not r["task_done"]:
                pm = pm.copy()
                bp = QPainter(pm)
                overdue = is_overdue(r["due_date"])
                bp.setBrush(QColor(220, 60, 60) if overdue else QColor(255, 170, 40))
                bp.setPen(Qt.NoPen)
                bp.drawEllipse(pm.width() - 20, 6, 14, 14)
                bp.end()
            pct = int(round(r["progress"] * 100))
            meta_bits = [b for b in (r["subject"], r["semester"]) if b]
            second = f"{pct} % leído" if pct else "Sin empezar"
            if meta_bits:
                second += "\n" + " · ".join(meta_bits)
            text = r["title"] + "\n" + second
            it = QListWidgetItem(QIcon(pm), text)
            it.setData(Qt.UserRole, path)
            it.setToolTip(path)
            if not Path(path).exists():
                it.setText(r["title"] + "\n(archivo no encontrado)")
                it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                it.setForeground(QColor("#888888"))
                it.setToolTip(f"{path}\nNo encontrado — clic derecho: Reubicar archivo…")
            self.list.addItem(it)
        has = bool(all_rows)
        empty_here = not rows
        self.empty.setText(
            "Tu biblioteca está vacía.\n\nArrastra libros aquí o usa «Agregar archivos»."
            if not has else "Ningún libro coincide con este filtro o búsqueda."
        )
        self.empty.setVisible(empty_here)
        self.list.setVisible(not empty_here)

    def _refresh_after_collection_toggle(self):
        self.rebuild_filters()
        self.refresh()

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        path = it.data(Qt.UserRole)
        m = QMenu(self)
        exists = Path(path).exists()
        a_open = a_relocate = None
        if not exists:
            a_relocate = m.addAction("Reubicar archivo…")
            m.addSeparator()
        else:
            a_open = m.addAction("Leer")
        a_detail = m.addAction("Editar / detalles…")
        a_bib = m.addAction("Copiar cita BibTeX")

        cols = self.store.collections()
        if cols:
            sub = m.addMenu("Categorías")
            assigned = self.store.book_collection_ids(path)
            by_parent: dict[int | None, list] = {}
            for c in cols:
                by_parent.setdefault(c["parent_id"], []).append(c)

            def add_checks(menu: QMenu, parent_id: int | None, indent: str = ""):
                for c in by_parent.get(parent_id, []):
                    act_c = menu.addAction(f"{indent}{c['name']}")
                    act_c.setCheckable(True)
                    act_c.setChecked(c["id"] in assigned)
                    act_c.toggled.connect(
                        lambda on, cid=c["id"], p=path: (
                            self.store.set_book_collection(p, cid, on),
                            # Diferido: el QMenu todavía está en exec() aquí;
                            # tocar la biblioteca hasta que vuelva al event loop.
                            QTimer.singleShot(0, self._refresh_after_collection_toggle),
                        )
                    )
                    add_checks(menu, c["id"], indent + "  ")

            add_checks(sub, None)
        if exists:
            a_relocate = m.addAction("Reubicar archivo…")
            a_dir = m.addAction("Mostrar carpeta")
        else:
            a_dir = None

        a_rm = m.addAction("Quitar de la biblioteca")
        act = m.exec(self.list.mapToGlobal(pos))
        if act is None:
            return
        if act == a_relocate:
            self._relocate_book(path)
        elif act == a_open:
            self.openRequested.emit(path)
        elif act == a_detail:
            self.detailRequested.emit(path)
        elif act == a_bib:
            r = self.store.get(path)
            bib = format_bibtex(
                r["title"], r["author"] or "", r["year"] or "",
                r["identifier"] or "", r["bibkey"] or "", venue=r["venue"] or "",
            )
            QApplication.clipboard().setText(bib)
            win = self.window()
            if hasattr(win, "statusBar"):
                win.statusBar().showMessage("Cita BibTeX copiada al portapapeles", 3500)
        elif act == a_dir:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
        elif act == a_rm:
            self.store.remove(path)
            self._scaled_covers = {k: v for k, v in self._scaled_covers.items() if k[0] != path}
            self.rebuild_filters()
            self.refresh()


# ──────────────────────────── Detalle de un libro ──────────────────────────
class _FetchMetaSignals(QObject):
    done = Signal(dict, str, str)  # meta, new_cover, error


class _FetchMetaTask(QRunnable):
    def __init__(self, book_path: str, ident: str):
        super().__init__()
        self.book_path = book_path
        self.ident = ident
        self.signals = _FetchMetaSignals()

    def run(self):
        try:
            meta = fetch_metadata_online(self.ident)
            cover_url = meta.get("cover_url") or ""
            new_cover = ""
            if cover_url:
                try:
                    new_cover = download_cover_online(self.book_path, cover_url)
                except Exception:
                    new_cover = ""
            err = ""
        except ValueError as ex:
            meta, new_cover, err = {}, "", str(ex)
        except Exception as ex:
            meta, new_cover, err = {}, "", f"Error al buscar metadatos: {ex}"
        try:
            self.signals.done.emit(meta, new_cover, err)
        except RuntimeError:
            pass


# ──────────────────────────── Detalle de un libro ──────────────────────────
class BookDetailDialog(QDialog):
    readRequested = Signal(str)

    def __init__(self, parent, store: Store, path: str):
        super().__init__(parent)
        self.store = store
        self.path = path
        self.row = store.get(path)
        self._cover_path = self.row["custom_cover"] or ""
        self.setWindowTitle(self.row["title"])
        self.resize(680, 560)

        self.cover_lbl = QLabel()
        self.cover_lbl.setFixedSize(150, 210)
        self.cover_lbl.setAlignment(Qt.AlignCenter)
        self.cover_lbl.setObjectName("coverFrame")
        self._refresh_cover()
        b_cover = QPushButton("Cambiar portada…")
        b_cover.setFixedWidth(150)
        b_cover.clicked.connect(self._pick_cover)
        cover_col = QVBoxLayout()
        cover_col.addWidget(self.cover_lbl, 0, Qt.AlignHCenter)
        cover_col.addWidget(b_cover, 0, Qt.AlignHCenter)
        cover_col.addStretch(1)

        self.title_e = QLineEdit(self.row["title"])
        self.author_e = QLineEdit(self.row["author"] or "")
        self.year_e = QLineEdit(self.row["year"] or "")
        self.year_e.setPlaceholderText("ej. 2024")
        self.year_e.setMaxLength(4)
        self.bibkey_e = QLineEdit(self.row["bibkey"] or "")
        self.bibkey_e.setPlaceholderText("auto si se deja vacío")
        b_gen_bib = QPushButton("Generar")
        b_gen_bib.setToolTip("Genera una clave BibTeX a partir de autor, año y título")
        b_gen_bib.clicked.connect(self._generate_bibkey)
        b_copy_bib = QPushButton("Copiar BibTeX")
        b_copy_bib.setToolTip("Copia la entrada @article/@book/@misc lista para Overleaf")
        b_copy_bib.clicked.connect(self._copy_bibtex)
        bib_row = QHBoxLayout()
        bib_row.addWidget(self.bibkey_e, 1)
        bib_row.addWidget(b_gen_bib)
        bib_row.addWidget(b_copy_bib)

        self.venue_e = QLineEdit(self.row["venue"] or "")
        self.venue_e.setPlaceholderText("revista (artículos) o editorial (libros)")
        self.identifier_e = QLineEdit(self.row["identifier"] or "")
        self.identifier_e.setPlaceholderText("ISBN o DOI (opcional)")
        b_detect = QPushButton("Detectar")
        b_detect.setToolTip("Busca un ISBN o DOI en las primeras páginas del archivo")
        b_detect.clicked.connect(self._detect_identifier)
        self.b_fetch = QPushButton("Buscar en línea")
        self.b_fetch.setToolTip("Rellena título, autor, año y portada (CrossRef / Google Books / OpenLibrary)")
        self.b_fetch.clicked.connect(self._fetch_online)
        id_row = QHBoxLayout()
        id_row.addWidget(self.identifier_e, 1)
        id_row.addWidget(b_detect)
        id_row.addWidget(self.b_fetch)
        self.subject_e = QComboBox()
        self.subject_e.setEditable(True)
        self.subject_e.addItems(store.distinct_values("subject"))
        self.subject_e.setCurrentText(self.row["subject"] or "")
        self.semester_e = QComboBox()
        self.semester_e.setEditable(True)
        self.semester_e.addItems(store.distinct_values("semester"))
        self.semester_e.setCurrentText(self.row["semester"] or "")
        self.tags_e = QLineEdit(self.row["tags"] or "")
        self.tags_e.setPlaceholderText("etiquetas separadas por comas, p. ej.: examen, lectura base")

        self.task_chk = QCheckBox("Tiene tarea / pendiente asociado")
        self.task_chk.setChecked(bool(self.row["task_desc"]))
        self.task_e = QLineEdit(self.row["task_desc"] or "")
        self.task_e.setPlaceholderText("Descripción de la tarea o pendiente")
        self.done_chk = QCheckBox("Completada")
        self.done_chk.setChecked(bool(self.row["task_done"]))
        self.due_e = QDateEdit(calendarPopup=True)
        self.due_e.setDisplayFormat("yyyy-MM-dd")
        if self.row["due_date"]:
            self.due_e.setDate(QDate.fromString(
                time.strftime("%Y-%m-%d", time.localtime(self.row["due_date"])), "yyyy-MM-dd"))
        else:
            self.due_e.setDate(QDate.currentDate())
        self._toggle_task_fields(self.task_chk.isChecked())
        self.task_chk.toggled.connect(self._toggle_task_fields)

        form = QFormLayout()
        form.addRow("Título:", self.title_e)
        form.addRow("Autor:", self.author_e)
        form.addRow("Año:", self.year_e)
        form.addRow("ISBN/DOI:", id_row)
        form.addRow("Revista / editorial:", self.venue_e)
        form.addRow("BibTeX:", bib_row)
        form.addRow("Materia:", self.subject_e)
        form.addRow("Semestre:", self.semester_e)
        form.addRow("Etiquetas:", self.tags_e)
        form.addRow(self.task_chk)
        form.addRow("Pendiente:", self.task_e)
        form.addRow("Fecha límite:", self.due_e)
        form.addRow(self.done_chk)

        pct = int(round((self.row["progress"] or 0) * 100))
        info = QLabel(f"Progreso de lectura: {pct} %")
        info.setObjectName("mutedInfo")

        top = QHBoxLayout()
        top.addLayout(cover_col)
        col2 = QVBoxLayout()
        col2.addLayout(form)
        col2.addWidget(info)
        top.addLayout(col2, 1)

        self.b_read = QPushButton("Leer")
        self.b_read.setDefault(True)
        b_save = QPushButton("Guardar")
        b_close = QPushButton("Cerrar")
        btns = QHBoxLayout()
        btns.addWidget(b_save)
        btns.addStretch(1)
        btns.addWidget(b_close)
        btns.addWidget(self.b_read)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addLayout(btns)

        b_save.clicked.connect(self._save)
        b_close.clicked.connect(self.reject)
        self.b_read.clicked.connect(self._read)

        self._alive = True
        self.finished.connect(lambda _res: setattr(self, "_alive", False))

    def _generate_bibkey(self):
        key = make_bibkey(self.author_e.text(), self.year_e.text(), self.title_e.text())
        self.bibkey_e.setText(key)

    def _copy_bibtex(self):
        if not self.bibkey_e.text().strip():
            self._generate_bibkey()
        bib = format_bibtex(
            title=self.title_e.text().strip(),
            author=self.author_e.text().strip(),
            year=self.year_e.text().strip(),
            identifier=self.identifier_e.text().strip(),
            bibkey=self.bibkey_e.text().strip(),
            venue=self.venue_e.text().strip(),
        )
        QApplication.clipboard().setText(bib)
        QMessageBox.information(self, APP, f"Cita BibTeX copiada:\n\n{bib}")

    def _detect_identifier(self):
        found = detect_identifier_in_doc(self.path)
        if not found:
            QMessageBox.information(self, APP, "No se detectó ningún ISBN o DOI en las primeras páginas.")
            return
        self.identifier_e.setText(found)

    def _fetch_online(self):
        ident = self.identifier_e.text().strip()
        if not ident:
            QMessageBox.information(self, APP, "Escribe primero un ISBN/DOI, o usa «Detectar».")
            return
        self.b_fetch.setEnabled(False)
        self.b_fetch.setText("Buscando…")
        task = _FetchMetaTask(self.path, ident)
        task.signals.done.connect(
            lambda meta, cover, err, raw=ident: self._on_meta_fetched(raw, meta, cover, err),
            Qt.QueuedConnection,
        )
        QThreadPool.globalInstance().start(task)

    def _on_meta_fetched(self, ident: str, meta: dict, new_cover: str, err: str):
        if not self._alive:
            return
        self.b_fetch.setEnabled(True)
        self.b_fetch.setText("Buscar en línea")
        if err:
            QMessageBox.warning(self, APP, err)
            return
        if not identifier_kind(ident):
            resp = QMessageBox.question(
                self, APP,
                f"Resultado encontrado:\n\n«{meta.get('title', '')}»\n{meta.get('author', '')}"
                f"\n\n¿Reemplazar los datos actuales con estos?")
            if resp != QMessageBox.Yes:
                return
        else:
            self.identifier_e.setText(self._canonical_identifier(ident))
        if meta.get("title"):
            self.title_e.setText(meta["title"])
        if meta.get("author"):
            self.author_e.setText(meta["author"])
        if meta.get("year"):
            self.year_e.setText(meta["year"])
        if meta.get("venue"):
            self.venue_e.setText(meta["venue"])
        if not self.bibkey_e.text().strip():
            self._generate_bibkey()
        if new_cover:
            self._cover_path = new_cover
            self._refresh_cover()

    @staticmethod
    def _canonical_identifier(text: str) -> str:
        """DOI sin prefijo de URL, ISBN sin guiones; otro texto se deja tal cual."""
        t = (text or "").strip()
        return normalize_doi(t) or normalize_isbn(t) or t

    def _toggle_task_fields(self, on: bool):
        self.task_e.setEnabled(on)
        self.due_e.setEnabled(on)
        self.done_chk.setEnabled(on)

    def _refresh_cover(self):
        pm = make_cover(self.path, self.title_e.text() if hasattr(self, "title_e") else self.row["title"],self._cover_path)
        self.cover_lbl.setPixmap(pm.scaled(146, 206, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _pick_cover(self):
        f, _ = QFileDialog.getOpenFileName(
            self, "Elegir imagen de portada", str(Path.home()),
            "Imágenes (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not f:
            return
        try:
            self._cover_path = store_custom_cover(self.path, f)
        except ValueError as ex:
            QMessageBox.warning(self, APP, str(ex))
            return
        self._refresh_cover()

    def _save(self):
        due = 0.0
        if self.task_chk.isChecked():
            qd = self.due_e.date()
            due = time.mktime((qd.year(), qd.month(), qd.day(), 0, 0, 0, 0, 0, -1))
        self.store.update_meta(
            self.path,
            title=self.title_e.text().strip() or self.row["title"],
            author=self.author_e.text().strip(),
            subject=self.subject_e.currentText().strip(),
            semester=self.semester_e.currentText().strip(),
            tags=", ".join(t.strip() for t in self.tags_e.text().split(",") if t.strip()),
            task_desc=self.task_e.text().strip() if self.task_chk.isChecked() else "",
            task_done=int(self.done_chk.isChecked()),
            due_date=due,
            custom_cover=self._cover_path,
            identifier=self._canonical_identifier(self.identifier_e.text()),
            bibkey=self.bibkey_e.text().strip(),
            year=self.year_e.text().strip(),
            venue=self.venue_e.text().strip(),
        )
        self.row = self.store.get(self.path)
        self.setWindowTitle(self.row["title"])
        self.accept()

    def _read(self):
        self._save()
        self.readRequested.emit(self.path)


# ──────────────────────────── Búsqueda global ──────────────────────────────
class GlobalSearchDialog(QDialog):
    navigate = Signal(str, int)  # path, página (0-indexada)

    def __init__(self, parent, store: Store):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Buscar en toda la biblioteca")
        self.resize(640, 480)

        self.q = QLineEdit(placeholderText="Escribe una palabra o frase…")
        self.q.returnPressed.connect(self.do_search)
        b = QPushButton("Buscar")
        b.clicked.connect(self.do_search)
        top = QHBoxLayout()
        top.addWidget(self.q, 1)
        top.addWidget(b)

        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self._go)
        self.status = QLabel()

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.results, 1)
        lay.addWidget(self.status)
        self.q.setFocus()

    def do_search(self):
        text = self.q.text().strip()
        self.results.clear()
        if len(text) < 2:
            self.status.setText("Escribe al menos 2 caracteres.")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            rows = self.store.search_library(text)
        finally:
            QApplication.restoreOverrideCursor()
        for r in rows:
            snippet = " ".join((r["snippet"] or "").split())
            it = QListWidgetItem(f"{r['title']}  ·  p. {r['page'] + 1}\n{snippet}")
            it.setData(Qt.UserRole, (r["path"], r["page"]))
            self.results.addItem(it)
        n = len(rows)
        self.status.setText(f"{n} resultado(s)" if n else "Sin resultados en los libros indexados.")

    def _go(self, it):
        path, page = it.data(Qt.UserRole)
        self.navigate.emit(path, page)
        self.accept()


# ────────────────────── Modo de estudio / repaso de notas ──────────────────
class StudyReviewDialog(QDialog):
    """Reúne todas las anotaciones por materia o semestre y permite saltar al libro."""
    navigate = Signal(str, float)  # path, frac

    def __init__(self, parent, store: Store):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("Repaso de anotaciones por materia / semestre")
        self.resize(860, 560)

        self.subj_cb = QComboBox()
        self.subj_cb.addItem("Todas las materias", "")
        for s in store.distinct_values("subject"):
            self.subj_cb.addItem(s, s)

        self.sem_cb = QComboBox()
        self.sem_cb.addItem("Todos los semestres", "")
        for s in store.distinct_values("semester"):
            self.sem_cb.addItem(s, s)

        self.search_e = QLineEdit(placeholderText="Filtrar por texto en cita o nota…")
        self.search_e.setClearButtonEnabled(True)

        top = QHBoxLayout()
        top.addWidget(QLabel("Materia:"))
        top.addWidget(self.subj_cb)
        top.addWidget(QLabel("Semestre:"))
        top.addWidget(self.sem_cb)
        top.addWidget(self.search_e, 1)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Cita / libro", "Tipo"])
        self.tree.setColumnWidth(0, 520)
        self.tree.itemActivated.connect(self._go)
        self.tree.currentItemChanged.connect(self._show_detail)

        self.detail = QTextBrowser()
        self.detail.setStyleSheet("padding: 8px;")
        self.detail.setPlaceholderText("Selecciona una anotación para ver el detalle y sus fórmulas LaTeX.")

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 1)

        self.status_lbl = QLabel()
        b_exp = QPushButton("Exportar .md")
        b_exp.clicked.connect(self.export_filtered_md)
        b_open = QPushButton("Ir a esta página")
        b_open.clicked.connect(lambda: self._go(self.tree.currentItem()))
        b_close = QPushButton("Cerrar")
        b_close.clicked.connect(self.accept)

        bot = QHBoxLayout()
        bot.addWidget(self.status_lbl, 1)
        bot.addWidget(b_exp)
        bot.addWidget(b_open)
        bot.addWidget(b_close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(split, 1)
        lay.addLayout(bot)

        self.subj_cb.currentIndexChanged.connect(self.refresh)
        self.sem_cb.currentIndexChanged.connect(self.refresh)
        self.search_e.textChanged.connect(self.refresh)
        self._theme = getattr(parent, "app_theme", "night")
        self._detail_gen = 0
        self._alive = True
        self.finished.connect(self._cancel_renders)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        subj = self.subj_cb.currentData()
        sem = self.sem_cb.currentData()
        q = self.search_e.text().lower().strip()

        by_book: dict[str, list] = {}
        count = 0
        for r in self.store.all_anns_with_books():
            if subj and (r["subject"] or "") != subj:
                continue
            if sem and (r["semester"] or "") != sem:
                continue
            hay = f"{r['book_title']} {r['text'] or ''} {r['note'] or ''}".lower()
            if q and q not in hay:
                continue
            by_book.setdefault(r["path"], []).append(r)
            count += 1

        kind_lbl = {"highlight": "Resaltado", "underline": "Subrayado", "strike": "Tachado"}
        for path, rows in by_book.items():
            title = rows[0]["book_title"]
            meta = " · ".join(x for x in (rows[0]["subject"], rows[0]["semester"]) if x)
            parent = QTreeWidgetItem([f"{title}" + (f" ({meta})" if meta else ""), f"{len(rows)}"])
            parent.setFirstColumnSpanned(False)
            for r in rows:
                txt = " ".join((r["text"] or "").split())
                short = txt if len(txt) <= 95 else txt[:92] + "…"
                if r["note"]:
                    short += "  ✎"
                child = QTreeWidgetItem([short, kind_lbl.get(r["kind"], r["kind"])])
                child.setData(0, Qt.UserRole, dict(r))
                parent.addChild(child)
            self.tree.addTopLevelItem(parent)
            parent.setExpanded(True)

        self.status_lbl.setText(f"{count} anotación(es) en {len(by_book)} libro(s)")

    def _cancel_renders(self):
        self._alive = False
        self._detail_gen += 1

    def _show_detail(self, it, _prev=None):
        self._detail_gen += 1
        gen = self._detail_gen
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            self.detail.clear()
            return
        pal = THEMES.get(self._theme, THEMES["night"])
        title = html.escape(data.get("book_title") or "")
        quote = html.escape(data.get("text") or "")
        note = data.get("note") or ""
        header = (
            f"<p><b>{title}</b></p>"
            f"<blockquote style='border-left:3px solid {pal['border']};"
            f"padding-left:8px;color:{pal['text_muted']};'>{quote}</blockquote>"
        )
        if not note:
            self.detail.setHtml(header)
            return
        if not any(k != "text" for k, _ in split_math(note)):
            self.detail.setHtml(header + f"<p><b>Nota:</b><br>{render_note_html(note, theme=self._theme)}</p>")
            return
        self.detail.setHtml(header + f"<p style='color:{pal['text_muted']};'><i>Renderizando fórmulas…</i></p>")
        theme = self._theme
        task = _NoteRenderTask(
            gen,
            lambda: header + f"<p><b>Nota:</b><br>{render_note_html(note, theme=theme)}</p>",
        )
        task.signals.done.connect(self._on_detail_rendered, Qt.QueuedConnection)
        QThreadPool.globalInstance().start(task)

    def _on_detail_rendered(self, gen: int, html_out: str):
        if self._alive and gen == self._detail_gen:
            self.detail.setHtml(html_out)

    def _go(self, it):
        data = it.data(0, Qt.UserRole) if it else None
        if not data:
            return
        self.navigate.emit(data["path"], float(data.get("frac") or 0.0))
        self.accept()

    def export_filtered_md(self):
        subj = self.subj_cb.currentData()
        sem = self.sem_cb.currentData()
        q = self.search_e.text().lower().strip()

        by_book: dict[str, list] = {}
        for r in self.store.all_anns_with_books():
            if subj and (r["subject"] or "") != subj:
                continue
            if sem and (r["semester"] or "") != sem:
                continue
            hay = f"{r['book_title']} {r['text'] or ''} {r['note'] or ''}".lower()
            if q and q not in hay:
                continue
            by_book.setdefault(r["path"], []).append(r)

        if not by_book:
            QMessageBox.information(self, APP, "No hay anotaciones visibles para exportar.")
            return

        dest, _ = QFileDialog.getSaveFileName(
            self, "Exportar repaso a Markdown",
            str(Path.home() / "repaso_anotaciones.md"), "Markdown (*.md)"
        )
        if not dest:
            return

        title_bits = [b for b in (subj, sem) if b]
        header = "# Repaso de anotaciones" + (f" — {' · '.join(title_bits)}" if title_bits else "")
        lines = [header, ""]
        for rows in by_book.values():
            lines.append(f"## {rows[0]['book_title']}")
            if rows[0]["book_author"]:
                lines.append(f"*{rows[0]['book_author']}*")
            lines.append("")
            for r in rows:
                if r["text"]:
                    lines.append(f"> {r['text']}")
                if r["note"]:
                    lines.append(f"\n**Nota:** {r['note']}")
                lines.append("")

        Path(dest).write_text("\n".join(lines), encoding="utf-8")
        QMessageBox.information(self, APP, f"Anotaciones exportadas en:\n{dest}")


LUMEN_QSS_TEMPLATE = """
/* Base (60% fondo, 30% texto) */
QMainWindow, QDialog, QWidget {{
    background-color: {bg};
    color: {text};
    font-family: "Plus Jakarta Sans", "Space Grotesk", "JetBrains Mono", sans-serif;
    font-size: {font_px}px;
}}

/* Barra superior de lectura */
QToolBar {{
    background-color: {surface};
    border: none;
    border-bottom: 1px solid {border};
    spacing: 6px;
    padding: 5px 10px;
}}
QToolBar QToolButton {{
    background: transparent;
    color: {text};
    border: none;
    border-radius: 6px;
    padding: 5px 9px;
}}
QToolBar QToolButton:hover {{
    background-color: {surface_hover};
}}
QToolBar QToolButton:checked {{
    background-color: {accent};
    color: {on_accent};
}}
QToolBar QToolButton:checked:hover {{
    background-color: {accent_hover};
}}
QToolBar QToolButton:pressed {{
    background-color: {accent_pressed};
    color: {on_accent};
}}

/* Menús desplegables y tooltips */
QMenu {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    padding: 4px;
}}
QMenu::item {{
    padding: 5px 18px;
    border-radius: 5px;
}}
QMenu::item:selected {{
    background-color: {surface_hover};
    color: {text};
}}
QMenu::separator {{
    height: 1px;
    background: {border};
    margin: 4px 8px;
}}
QToolTip {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    padding: 4px 6px;
}}

/* Panel lateral (Dock) */
QDockWidget {{
    color: {text};
    font-weight: 600;
}}
QDockWidget::title {{
    background-color: {surface};
    padding: 6px 10px;
    border-bottom: 1px solid {border};
}}

/* Pestañas del panel (acento 10% en pestaña seleccionada) */
QTabWidget::pane {{
    border: none;
    border-right: 1px solid {border};
    background-color: {surface};
}}
QTabBar::tab {{
    background-color: transparent;
    color: {text_muted};
    padding: 7px 10px;
    border: none;
    border-bottom: 2px solid transparent;
    font-size: 12px;
}}
QTabBar::tab:selected {{
    color: {text};
    border-bottom: 2px solid {accent};
    font-weight: 600;
}}
QTabBar::tab:hover:!selected {{
    color: {text};
}}

/* Listas, árbol de contenido y filtros */
QTreeWidget, QListWidget {{
    background-color: {surface};
    color: {text};
    border: none;
    outline: none;
    padding: 4px;
}}
QTreeWidget::item, QListWidget::item {{
    padding: 5px 6px;
    border-radius: 6px;
}}
QTreeWidget::item:hover, QListWidget::item:hover {{
    background-color: {surface_hover};
}}
QTreeWidget::item:selected, QListWidget::item:selected {{
    background-color: {accent};
    color: {on_accent};
}}

/* Campos de texto, selectores y spinbox */
QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QDateEdit {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 5px 8px;
    selection-background-color: {accent};
    selection-color: {on_accent};
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus {{
    border: 1px solid {accent};
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDateEdit:disabled {{
    color: {text_muted};
}}
QComboBox QAbstractItemView {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {accent};
    selection-color: {on_accent};
}}

/* Botones (acento reservado al botón principal :default) */
QPushButton {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 6px 12px;
    font-weight: 500;
}}
QPushButton:hover {{
    background-color: {surface_hover};
}}
QPushButton:pressed {{
    background-color: {border};
}}
QPushButton:disabled {{
    color: {text_muted};
}}
QPushButton:default {{
    background-color: {accent};
    border: 1px solid {accent};
    color: {on_accent};
}}
QPushButton:default:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton:default:pressed {{
    background-color: {accent_pressed};
    border-color: {accent_pressed};
}}

/* Etiquetas auxiliares y marcos centralizados */
#noteQuote {{
    color: {text_muted};
    font-style: italic;
}}
#mutedSmall {{
    color: {text_muted};
    font-size: 11px;
}}
#mutedInfo {{
    color: {text_muted};
}}
#latexPreview {{
    background-color: {surface};
    border: 1px solid {border};
    padding: 4px;
}}
#coverFrame {{
    border: 1px solid {border};
}}

/* Barra flotante de anotaciones */
#annotbar {{
    background-color: {surface};
    border: 1px solid {border};
    border-radius: 10px;
}}
#annotbar QToolButton[swatch="true"] {{
    border: 1px solid {border};
    border-radius: 11px;
}}

/* Barra de estado */
QStatusBar {{
    background-color: {surface};
    color: {text_muted};
    border-top: 1px solid {border};
    font-size: 12px;
}}

/* Splitters y scrollbars minimalistas */
QSplitter::handle {{
    background-color: {border};
    width: 1px;
    height: 1px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {border};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {accent};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
}}
QScrollBar::handle:horizontal {{
    background: {border};
    border-radius: 4px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {accent};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}
"""


# ───────────────────────────── Ventana principal ───────────────────────────
def build_qss(theme: str) -> str:
    pal = THEMES.get(theme, THEMES["night"])
    return LUMEN_QSS_TEMPLATE.format(font_px=UI_FONT_PX, **pal)


def apply_palette(app: QApplication, theme: str):
    pal = THEMES.get(theme, THEMES["night"])
    qpal = QPalette()
    qpal.setColor(QPalette.Window, QColor(pal["bg"]))
    qpal.setColor(QPalette.WindowText, QColor(pal["text"]))
    qpal.setColor(QPalette.Base, QColor(pal["surface"]))
    qpal.setColor(QPalette.AlternateBase, QColor(pal["surface_hover"]))
    qpal.setColor(QPalette.Text, QColor(pal["text"]))
    qpal.setColor(QPalette.Button, QColor(pal["surface"]))
    qpal.setColor(QPalette.ButtonText, QColor(pal["text"]))
    qpal.setColor(QPalette.Highlight, QColor(pal["accent"]))
    qpal.setColor(QPalette.HighlightedText, QColor(pal["on_accent"]))
    qpal.setColor(QPalette.Link, QColor(pal["accent"]))
    qpal.setColor(QPalette.PlaceholderText, QColor(pal["text_muted"]))
    app.setPalette(qpal)
    app.setStyleSheet(build_qss(theme))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP)
        self.resize(1180, 800)
        self.setAcceptDrops(True)
        self.store = Store()
        self.settings = QSettings("lumen", "lumen")
        self.doc = None
        self.path: str | None = None
        self.hit_list: list = []
        self.anns: list[Ann] = []
        self._ann_undo: list[dict] = []
        self._ann_redo: list[dict] = []
        self._bar_ann: Ann | None = None
        self.app_theme = "night"
        self.doc_theme = "night"
        self._pw = ""
        self._pending_page: int | None = None
        self._pending_frac: float | None = None

        self._nav_back: list[int] = []
        self._nav_fwd: list[int] = []
        self._nav_jumping = False
        self._hit_idx = -1

        self._active_worker = None
        self._bg_queue: list[tuple] = []

        self.view = PageView()
        self.library = Library(self.store)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.library)
        self.stack.addWidget(self.view)
        self.setCentralWidget(self.stack)

        self._themed_icons: list[tuple[object, str]] = []

        self._build_toolbar()
        self._build_dock()
        self._build_annot_ui()
        self.status = QLabel()
        self.statusBar().addPermanentWidget(self.status)

        self.save_timer = QTimer(singleShot=True, interval=800)
        self.save_timer.timeout.connect(self._save_progress)

        self.library.openRequested.connect(self.open_book)
        self.library.detailRequested.connect(self.show_detail)
        self.library.addFilesRequested.connect(self.add_files_dialog)
        self.library.addFolderRequested.connect(self.add_folder_dialog)
        self.library.globalSearchRequested.connect(self.show_global_search)
        self.library.reindexRequested.connect(self.reindex_library)
        self.library.exportBibRequested.connect(self.export_library_bib)
        self.library.studyReviewRequested.connect(self.show_study_review)
        self.library.themeRequested.connect(self.cycle_app_theme)
        self.view.pageChanged.connect(self._on_page)
        self.view.linkActivated.connect(self._on_link_activated)

        self._act("Buscar en toda la biblioteca", self.show_global_search, "Ctrl+Shift+F",
                  "Buscar texto en todos los libros indexados")

        app_theme = self.settings.value("theme", "night")
        doc_theme = self.settings.value("doc_theme", app_theme)
        self.doc_theme = doc_theme if doc_theme in THEME_ORDER else "night"
        self.set_app_theme(app_theme if app_theme in THEME_ORDER else "night")
        self.set_doc_theme(self.doc_theme, notify=False)

        self._dock_pref = self.settings.value("reader/dock_visible", True, type=bool)
        double_on = self.settings.value("reader/double_page", False, type=bool)
        cover_off = self.settings.value("reader/cover_offset", True, type=bool)
        fit_mode = self.settings.value("reader/fit_mode", "width")
        self.view.fit_mode = fit_mode if fit_mode in ("width", "page", "none") else "width"
        self.view.cover_offset = cover_off
        self.act_double.blockSignals(True)
        self.act_double.setChecked(double_on)
        self.act_double.blockSignals(False)
        self.view.double_page = double_on
        self.act_cover_offset.blockSignals(True)
        self.act_cover_offset.setChecked(cover_off)
        self.act_cover_offset.setEnabled(double_on)
        self.act_cover_offset.blockSignals(False)

        geom = self.settings.value("window/geometry")
        if geom is not None:
            self.restoreGeometry(geom)
        state = self.settings.value("window/state")
        if state is not None:
            self.restoreState(state)
        lib_split = self.settings.value("library/splitter")
        if lib_split is not None:
            self.library.split.restoreState(lib_split)

        self.show_library()

    def _bind_icon(self, target, filename: str):
        self._themed_icons.append((target, filename))
        return target

    def _refresh_icons(self, theme: str):
        for target, filename in self._themed_icons:
            target.setIcon(load_icon(filename, theme))
        doc_svg = {"day": "theme_day.svg", "sepia": "theme_sepia.svg", "night": "theme_night.svg"}[self.doc_theme]
        self.theme_act.setIcon(load_icon(doc_svg, theme))
        self.library.set_theme(theme)
        self.bar.set_theme(theme)
        for idx, svg in enumerate(("toc_index.svg", "bookmark.svg", "search_library.svg", "annotations.svg")):
            self.tabs.setTabIcon(idx, load_icon(svg, theme))

    def show_study_review(self):
        dlg = StudyReviewDialog(self, self.store)
        dlg.navigate.connect(self._open_book_at_frac)
        dlg.exec()

    def open_book_at(self, path: str, page: int):
        self._pending_frac = None
        self._pending_page = page
        self.open_book(path)

    def _open_book_at_frac(self, path: str, frac: float):
        self._pending_page = None
        self._pending_frac = frac
        self.open_book(path)

    def fit_page_action(self):
        self.view.fit_page()
        self.settings.setValue("reader/fit_mode", "page")
        self.statusBar().showMessage("Ajustado a página completa", 2500)

    def toggle_double_page(self, enabled: bool):
        self.view.double_page = enabled
        self.act_cover_offset.setEnabled(enabled)
        self.settings.setValue("reader/double_page", enabled)
        self.view.refresh()
        self.statusBar().showMessage(
            "Vista doble activada" if enabled else "Vista de página única", 3000
        )

    def toggle_cover_offset(self, enabled: bool):
        self.view.cover_offset = enabled
        self.settings.setValue("reader/cover_offset", enabled)
        if self.view.double_page:
            self.view.refresh()
        self.statusBar().showMessage(
            "Portada sola activada" if enabled else "Portada emparejada con la página 2", 3000
        )

    def _on_link_activated(self, lnk: dict):
        if not self.doc:
            return
        kind = lnk.get("kind")
        if kind in (fitz.LINK_GOTO, fitz.LINK_NAMED):
            target = lnk.get("page")
            if isinstance(target, int) and 0 <= target < self.view.n:
                self._record_jump(self.view.current_page(), target)
                to = lnk.get("to")
                if to is not None and getattr(to, "y", 0) > 5:
                    max_y = self.view.base[target][1] if target < len(self.view.base) else float(to.y)
                    ty = max(0.0, min(float(to.y), max_y))
                    self.view.go_to_rect(target, fitz.Rect(0, ty, 1, ty + 1))
                else:
                    self.view.go_to(target)
                self.statusBar().showMessage(f"Enlace → página {target + 1} (Alt+Z para volver)", 3000)
        elif kind == fitz.LINK_URI and lnk.get("uri"):
            uri = str(lnk["uri"]).strip()
            url = QUrl(uri)
            if url.scheme().lower() in ("http", "https", "mailto"):
                QDesktopServices.openUrl(url)
                self.statusBar().showMessage(f"Abriendo enlace: {uri}", 3500)
            else:
                self.statusBar().showMessage(
                    f"Enlace bloqueado (esquema no permitido): {uri}", 5000
                )

    def run_ocr_current(self):
        if not self.doc or not self.path:
            return
        if not self.doc.is_pdf:
            QMessageBox.information(self, APP, "El OCR solo está disponible para archivos PDF.")
            return
        tessdata, avail = find_tessdata()
        if not tessdata:
            QMessageBox.warning(
                self, APP,
                "No se encontró la carpeta tessdata de Tesseract ni archivos .traineddata.\n\n"
                "Instala los paquetes de idioma según tu distribución:\n"
                "• Arch / Manjaro: sudo pacman -S tesseract tesseract-data-spa tesseract-data-eng\n"
                "• Ubuntu / Debian: sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng",
            )
            return

        langs = []
        if "spa" in avail and "eng" in avail:
            langs.append("spa+eng")
        for code in ("spa", "eng", "fra", "deu", "por"):
            if code in avail:
                langs.append(code)
        for code in avail:
            if code not in langs:
                langs.append(code)

        lang, ok = QInputDialog.getItem(
            self, "OCR con Tesseract", "Idioma del texto escaneado:", langs, 0, False
        )
        if not ok:
            return
        dpi, ok = QInputDialog.getInt(
            self, "OCR con Tesseract", "Resolución (DPI — 200 recomendado):", 200, 100, 400, 50
        )
        if not ok:
            return

        suggested = str(Path(self.path).with_name(Path(self.path).stem + "_ocr.pdf"))
        dest, _ = QFileDialog.getSaveFileName(
            self, "Guardar PDF con OCR", suggested, "PDF (*.pdf)"
        )
        if not dest:
            return
        if Path(dest).resolve() == Path(self.path).resolve():
            QMessageBox.warning(self, APP, "Elige un nombre distinto para no sobrescribir el original.")
            return

        src_path = self.path

        def task(emit_cb, cancel_cb):
            src = fitz.open(src_path)
            out = fitz.open()
            n = src.page_count
            try:
                for i in range(n):
                    if cancel_cb():
                        break
                    page = src.load_page(i)
                    pix = page.get_pixmap(dpi=dpi, alpha=False)
                    pdf_bytes = pix.pdfocr_tobytes(language=lang, tessdata=tessdata)
                    part = fitz.open("pdf", pdf_bytes)
                    out.insert_pdf(part)
                    part.close()
                    emit_cb(i + 1, n, f"Aplicando OCR: página {i + 1} de {n}…")
                if cancel_cb():
                    return 0
                out.save(dest, garbage=3, deflate=True)
            finally:
                out.close()
                src.close()
            return n

        def done(n):
            if n <= 0:
                self.statusBar().showMessage("OCR cancelado", 4000)
                return
            self.add_paths([dest])
            self.statusBar().showMessage(f"OCR completado ({n} páginas): {dest}", 6000)
            self.open_path(dest)

        self._run_bg("OCR con Tesseract", task, done)

    # --- construcción de la interfaz ---
    def _act(self, text, slot, shortcut=None, tip=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(f"{tip} ({shortcut})" if shortcut else tip)
        self.addAction(a)
        return a

    def _build_toolbar(self):
        tb = self.tb = QToolBar("Lectura")
        tb.setObjectName("readerToolbar")
        tb.setMovable(False)
        self.addToolBar(tb)

        def add_tb(text, slot, shortcut=None, tip=None, icon_svg=None):
            a = self._act(text, slot, shortcut, tip)
            if icon_svg:
                self._bind_icon(a, icon_svg)
            tb.addAction(a)
            return a

        add_tb("Biblioteca", self.show_library, "Alt+Left", "Volver a la biblioteca", "back_library.svg")
        add_tb("Panel", self.toggle_dock, "F9", "Índice, marcadores y búsqueda", "sidebar_panel.svg")
        tb.addSeparator()

        self.spin = QSpinBox()
        self.spin.setKeyboardTracking(False)
        self.spin.setMinimum(1)
        self.spin.valueChanged.connect(lambda v: self.view.go_to(v - 1))
        self.total_lbl = QLabel(" / 0 ")
        tb.addWidget(self.spin)
        tb.addWidget(self.total_lbl)

        add_tb("Ir a…", self.goto_dialog, "Ctrl+G", "Ir a página o porcentaje", "goto_page.svg")
        add_tb("Atrás", self.nav_back, "Alt+Z", "Volver a la página anterior", "nav_back.svg")
        add_tb("Adelante", self.nav_forward, "Alt+X", "Ir a la página siguiente del historial", "nav_forward.svg")
        self._act("Siguiente coincidencia", self.next_hit, "F3")
        self._act("Coincidencia anterior", self.prev_hit, "Shift+F3")

        tb.addSeparator()
        add_tb("Alejar", lambda: self.view.set_zoom(self.view.zoom / 1.15), "Ctrl+-", "Alejar", "zoom_out.svg")
        add_tb("Acercar", lambda: self.view.set_zoom(self.view.zoom * 1.15), "Ctrl+=", "Acercar", "zoom_in.svg")
        add_tb("Ajustar", self.view.fit_width, "Ctrl+0", "Ajustar al ancho", "fit_width.svg")
        add_tb("Ajustar pág.", self.fit_page_action, "Ctrl+9",
               "Ajustar a página completa", "fit_page.svg")

        tb.addSeparator()
        add_tb("Reducir texto", lambda: self.change_font(-1), "Ctrl+[", "Texto más pequeño (EPUB/MOBI/FB2/TXT)", "font_dec.svg")
        add_tb("Aumentar texto", lambda: self.change_font(+1), "Ctrl+]", "Texto más grande (EPUB/MOBI/FB2/TXT)", "font_inc.svg")

        tb.addSeparator()
        self.theme_act = self._act("PDF: Noche", self.cycle_doc_theme, "T",
                                   "Cambiar tema solo del documento (sin cambiar la app)")
        tb.addAction(self.theme_act)
        add_tb("Subrayar", self.quick_underline, "Ctrl+U",
               "Subrayar selección (línea debajo del texto)", "underline.svg")
        add_tb("Marcador", self.add_bookmark, "Ctrl+D", "Añadir marcador", "bookmark.svg")
        add_tb("Anotaciones", self.show_annots, "Ctrl+Shift+A", "Ver todas las anotaciones", "annotations.svg")
        add_tb("Metadatos", self.edit_current_metadata, "Ctrl+E",
               "Editar materia, semestre, etiquetas y tareas de este libro", "metadata.svg")
        add_tb("OCR", self.run_ocr_current, "Ctrl+Shift+O",
               "Aplicar OCR con Tesseract a un PDF escaneado", "ocr.svg")

        self.act_double = QAction("Vista doble", self, checkable=True)
        self.act_double.setToolTip("Mostrar dos páginas lado a lado (libro abierto)")
        self.act_double.toggled.connect(self.toggle_double_page)
        self._bind_icon(self.act_double, "double_page.svg")
        tb.addAction(self.act_double)
        self.act_cover_offset = QAction("Portada sola", self, checkable=True)
        self.act_cover_offset.setToolTip("En vista doble, mostrar la portada en una fila individual")
        self.act_cover_offset.toggled.connect(self.toggle_cover_offset)
        tb.addAction(self.act_cover_offset)

        self._act("Resaltar selección", self.quick_highlight, "Ctrl+H")
        self._act("Nota en la selección", self.quick_note, "Ctrl+Shift+N")
        self._act("Buscar", self.focus_search, "Ctrl+F")
        self._act("Pantalla completa", self.toggle_fullscreen, "F11")
        self._act("Salir", self.on_escape, "Esc")
        self._act("Abrir archivo", self.open_file_dialog, "Ctrl+O")

    def _build_dock(self):
        self.dock = QDockWidget("Panel", self)
        self.dock.setObjectName("sidebarDock")
        self.dock.setFeatures(QDockWidget.DockWidgetClosable)
        tabs = QTabWidget()

        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.toc.itemActivated.connect(lambda it, _: self._go_toc(it))
        self.toc.itemClicked.connect(lambda it, _: self._go_toc(it))
        tabs.addTab(self.toc, "Contenido")

        self.bm = QListWidget()
        self.bm.itemActivated.connect(self._go_bookmark)
        self.bm.setContextMenuPolicy(Qt.CustomContextMenu)
        self.bm.customContextMenuRequested.connect(self._bookmark_menu)
        tabs.addTab(self.bm, "Marcadores")

        sw = QWidget()
        sl = QVBoxLayout(sw)
        self.q = QLineEdit(placeholderText="Buscar en el documento…")
        self.q.setClearButtonEnabled(True)
        self.q.returnPressed.connect(self.do_search)
        nav_s = QHBoxLayout()
        b_prev = QPushButton("Anterior")
        b_next = QPushButton("Siguiente")
        b_prev.clicked.connect(self.prev_hit)
        b_next.clicked.connect(self.next_hit)
        nav_s.addWidget(b_prev)
        nav_s.addWidget(b_next)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self._go_hit)
        self.results.itemClicked.connect(self._go_hit)
        sl.addWidget(self.q)
        sl.addLayout(nav_s)
        sl.addWidget(self.results)
        tabs.addTab(sw, "Buscar")

        aw = QWidget()
        al = QVBoxLayout(aw)
        self.ann_list = QListWidget()
        self.ann_list.setWordWrap(True)
        self.ann_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ann_list.itemActivated.connect(self._go_ann)
        self.ann_list.itemClicked.connect(self._go_ann)
        self.ann_list.customContextMenuRequested.connect(self._ann_menu)
        b_md = self._bind_icon(QPushButton("Exportar a Markdown"), "export_file.svg")
        b_json = self._bind_icon(QPushButton("Exportar a JSON"), "export_file.svg")
        b_csv = self._bind_icon(QPushButton("Exportar a CSV"), "export_file.svg")
        b_imp_json = self._bind_icon(QPushButton("Importar JSON"), "import_file.svg")
        b_pdf = self._bind_icon(QPushButton("Guardar PDF con anotaciones"), "export_file.svg")
        b_md.clicked.connect(lambda: self.export_markdown())
        b_json.clicked.connect(lambda: self.export_json())
        b_csv.clicked.connect(lambda: self.export_csv())
        b_imp_json.clicked.connect(self.import_json)
        b_pdf.clicked.connect(lambda: self.export_pdf())

        exp_row = QHBoxLayout()
        exp_row.addWidget(b_json)
        exp_row.addWidget(b_csv)
        exp_row.addWidget(b_imp_json)

        self.ann_filter_color = QComboBox()
        self.ann_filter_color.addItem("Todos los colores", "")
        for name, label in COLOR_NAMES.items():
            self.ann_filter_color.addItem(self._swatch(name), label, name)

        self.ann_filter_kind = QComboBox()
        self.ann_filter_kind.addItem("Todos los tipos", "")
        self.ann_filter_kind.addItem("Resaltados", "highlight")
        self.ann_filter_kind.addItem("Subrayados", "underline")
        self.ann_filter_kind.addItem("Tachados", "strike")
        self.ann_filter_kind.addItem("Solo con nota", "with_note")

        f_row = QHBoxLayout()
        f_row.addWidget(self.ann_filter_color, 1)
        f_row.addWidget(self.ann_filter_kind, 1)
        self.ann_filter_color.currentIndexChanged.connect(self._refresh_ann_list)
        self.ann_filter_kind.currentIndexChanged.connect(self._refresh_ann_list)

        al.addLayout(f_row)
        al.addWidget(self.ann_list, 1)
        al.addWidget(b_md)
        al.addLayout(exp_row)
        al.addWidget(b_pdf)
        tabs.addTab(aw, "Anotaciones")

        self.tabs = tabs
        self.dock.setWidget(tabs)
        self.dock.setMinimumWidth(240)
        self.dock.setMaximumWidth(320)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock)

    # --- modos ---
    def show_library(self):
        self.close_book()
        self.library.refresh()
        self.stack.setCurrentWidget(self.library)
        self.tb.hide()
        self.dock.hide()
        self.status.setText("")
        self.setWindowTitle(APP)

    def toggle_dock(self):
        if self.doc:
            new_vis = not self.dock.isVisible()
            self.dock.setVisible(new_vis)
            self._dock_pref = new_vis

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            if self.doc:
                self.tb.show()
        else:
            self.showFullScreen()
            self.tb.hide()
            self.dock.hide()

    def on_escape(self):
        if self.bar.isVisible() or self.view.has_selection():
            self.bar.hide()
            self.view.clear_selection()
            return
        if self.isFullScreen():
            self.toggle_fullscreen()
        elif self.doc:
            self.show_library()

    # --- agregar libros ---
    def add_paths(self, paths):
        files = []
        for p in map(Path, paths):
            if p.is_dir():
                files += [f for f in p.rglob("*") if f.suffix.lower() in EXTS]
            elif p.suffix.lower() in EXTS:
                files.append(p)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        added = 0
        skipped_dup = 0
        new_paths: list[str] = []
        relink_candidates: list[tuple[str, str, str, str, str]] = []  # old, new, digest, title, author
        try:
            for f in files:
                try:
                    resolved = str(f.resolve())
                    digest = compute_file_hash(resolved)
                    existing_same_path = self.store.get(resolved)
                    if existing_same_path:
                        if digest and not (existing_same_path["content_hash"] or ""):
                            self.store.set_content_hash(resolved, digest)
                        continue
                    d = fitz.open(str(f))
                    meta = d.metadata or {}
                    title = (meta.get("title") or "").strip() or f.stem
                    author = (meta.get("author") or "").strip()
                    d.close()
                    matches = self.store.find_by_hash(digest, exclude_path=resolved) if digest else []
                    alive_dup = [m for m in matches if Path(m["path"]).exists()]
                    missing_dup = [m for m in matches if not Path(m["path"]).exists()]
                    if alive_dup:
                        skipped_dup += 1
                        continue
                    if missing_dup:
                        relink_candidates.append((missing_dup[0]["path"], resolved, digest, title, author))
                        continue
                    self.store.upsert(resolved, title, author, content_hash=digest)
                    new_paths.append(resolved)
                    added += 1
                except Exception:
                    continue
        finally:
            QApplication.restoreOverrideCursor()

        relocated = 0
        if relink_candidates:
            n_cand = len(relink_candidates)
            resp = QMessageBox.question(
                self, APP,
                f"Se encontró {n_cand} archivo(s) con el mismo hash SHA-256 que entrada(s) "
                f"marcadas como no encontradas.\n\n¿Reubicarlas conservando progreso, marcadores "
                f"y anotaciones?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            for old_p, new_p, digest, title, author in relink_candidates:
                if resp == QMessageBox.Yes:
                    try:
                        self.store.relocate_book(old_p, new_p, digest)
                        relocated += 1
                    except ValueError:
                        self.store.upsert(new_p, title, author, content_hash=digest)
                        new_paths.append(new_p)
                        added += 1
                else:
                    self.store.upsert(new_p, title, author, content_hash=digest)
                    new_paths.append(new_p)
                    added += 1

        self.library.rebuild_filters()
        self.library.refresh()
        parts = [f"{added} libro(s) agregado(s)"]
        if relocated:
            parts.append(f"{relocated} reubicado(s)")
        if skipped_dup:
            parts.append(f"{skipped_dup} duplicado(s) omitido(s)")
        self.statusBar().showMessage(" · ".join(parts), 5000)
        if new_paths:
            self._index_paths_in_background(new_paths)
        return added
    
    def _index_paths_in_background(self, paths: list[str]):
        db_path = str(DATA / "library.db")
        use_fts = self.store.fts

        def task(emit_cb, cancel_cb):
            return index_books_bg(db_path, use_fts, paths, emit_cb, cancel_cb)

        def done(count):
            self.statusBar().showMessage(f"Indexado para búsqueda: {count} libro(s)", 5000)
            self.library.refresh()

        self._run_bg("Indexando libros nuevos", task, done)

    def add_files_dialog(self):
        flt = "Documentos (" + " ".join("*" + e for e in sorted(EXTS)) + ")"
        files, _ = QFileDialog.getOpenFileNames(self, "Agregar archivos", str(Path.home()), flt)
        if files:
            self.add_paths(files)

    def add_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Agregar carpeta", str(Path.home()))
        if d:
            self.add_paths([d])

    def open_file_dialog(self):
        flt = "Documentos (" + " ".join("*" + e for e in sorted(EXTS)) + ")"
        f, _ = QFileDialog.getOpenFileName(self, "Abrir", str(Path.home()), flt)
        if f:
            self.open_path(f)

    def open_path(self, path):
        path = str(Path(path).resolve())
        if not self.store.get(path):
            self.add_paths([path])
        self.open_book(path)

    def show_global_search(self):
        dlg = GlobalSearchDialog(self, self.store)
        dlg.navigate.connect(self.open_book_at)
        dlg.exec()

    def _run_bg(self, title: str, fn, on_ok, indeterminate: bool = False):
        """Encola una tarea pesada. Si ya hay una corriendo, espera su turno en
        vez de sobreescribir self._active_worker (eso perdía la referencia al
        worker en curso y podía dejar dos diálogos de progreso compitiendo)."""
        was_busy = self._active_worker is not None
        self._bg_queue.append((title, fn, on_ok, indeterminate))
        if was_busy:
            self.statusBar().showMessage(
                f"«{title}» se encoló; empezará al terminar la tarea actual", 4000)
        self._pump_bg_queue()

    def _pump_bg_queue(self):
        if self._active_worker is not None or not self._bg_queue:
            return
        title, fn, on_ok, indeterminate = self._bg_queue.pop(0)

        dlg = QProgressDialog("Preparando…", "Cancelar", 0, 0 if indeterminate else 100, self)
        dlg.setWindowTitle(title)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)

        worker = TaskWorker(fn, self)
        self._active_worker = worker

        def _on_progress(cur, tot, msg):
            if tot > 0:
                dlg.setMaximum(tot)
                dlg.setValue(cur)
            dlg.setLabelText(msg)

        def _cleanup():
            dlg.close()
            dlg.deleteLater()
            worker.deleteLater()
            self._active_worker = None
            # Diferido: deja que termine el handler actual antes de arrancar
            # la siguiente tarea encolada (evita reentradas raras).
            QTimer.singleShot(0, self._pump_bg_queue)

        dlg.canceled.connect(lambda: (worker.cancel(), dlg.setLabelText("Cancelando…")))
        worker.progress.connect(_on_progress)
        worker.finished_ok.connect(lambda res: (_cleanup(), on_ok(res)))
        worker.failed.connect(lambda err: (_cleanup(), QMessageBox.warning(self, APP, err)))
        worker.start()

    def reindex_library(self):
        paths = [r["path"] for r in self.store.all() if self.store.needs_reindex(r["path"])]
        if not paths:
            self.statusBar().showMessage("Todo el texto ya está indexado", 4000)
            return
        db_path = str(DATA / "library.db")
        use_fts = self.store.fts

        def task(emit_cb, cancel_cb):
            return index_books_bg(db_path, use_fts, paths, emit_cb, cancel_cb)

        def done(count):
            self.statusBar().showMessage(f"{count} libro(s) indexado(s)", 5000)

        self._run_bg("Indexando biblioteca", task, done)

    def export_library_bib(self):
        rows = self.library.visible_rows()
        if not rows:
            self.statusBar().showMessage("No hay libros en la vista actual para exportar", 4000)
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Exportar referencias BibTeX", str(Path.home() / "referencias.bib"), "BibTeX (*.bib)"
        )
        if not dest:
            return
        entries = [
            format_bibtex(
                r["title"], r["author"] or "", r["year"] or "",
                r["identifier"] or "", r["bibkey"] or "", venue=r["venue"] or "",
            )
            for r in rows
        ]
        Path(dest).write_text("\n\n".join(entries) + "\n", encoding="utf-8")
        self.statusBar().showMessage(f"{len(entries)} referencia(s) exportada(s) a {dest}", 6000)

    def show_detail(self, path: str):
        dlg = BookDetailDialog(self, self.store, path)
        dlg.readRequested.connect(self.open_book)
        dlg.exec()
        self.library.rebuild_filters()
        self.library.refresh()

    def edit_current_metadata(self):
        if not self.path:
            return
        dlg = BookDetailDialog(self, self.store, self.path)
        dlg.b_read.setText("Seguir leyendo")
        dlg.readRequested.connect(lambda _p: None)
        dlg.exec()
        row = self.store.get(self.path)
        self.setWindowTitle(f"{row['title']} — {APP}")
        self.library.rebuild_filters()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    # --- abrir y cerrar ---
    def open_book(self, path: str):
        pw = ""
        try:
            doc = fitz.open(path)
            if doc.needs_pass:
                pw, ok = QInputDialog.getText(self, "Documento protegido", "Contraseña:",
                                              QLineEdit.Password)
                if not ok or not doc.authenticate(pw):
                    raise ValueError("Contraseña incorrecta.")
            if doc.page_count == 0:
                raise ValueError("El documento no tiene páginas.")
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo abrir el archivo:\n{ex}")
            return
        self.close_book()
        row = self.store.get(path)
        self.doc, self.path = doc, path
        self._pw = pw
        self.store.touch(path)
        self.view.fontsize = row["fontsize"]
        self.setWindowTitle(f"{row['title']} — {APP}")
        self.stack.setCurrentWidget(self.view)
        if not self.isFullScreen():
            self.tb.show()
            self.dock.setVisible(self._dock_pref)
        self.results.clear()
        self.hit_list = []
        QTimer.singleShot(0, lambda: self._finish_open(row["progress"]))
        self.view.setFocus()

    def _finish_open(self, progress: float):
        if not self.doc:
            return
        self.view.set_document(self.doc)
        n = self.view.n
        self.spin.setMaximum(n)
        self.total_lbl.setText(f" / {n} ")
        if self._pending_page is not None:
            self.view.go_to(self._pending_page)
            self._pending_page = None
        elif self._pending_frac is not None:
            self.view.go_to(round(self._pending_frac * max(0, n - 1)))
            self._pending_frac = None
        else:
            self.view.go_to(round(progress * (n - 1)))
        self._rebuild_toc()
        self._reload_bookmarks()
        self._reload_annots()
        self._on_page(self.view.current_page())

    def close_book(self):
        if self.doc is not None:
            self._save_progress()
            self.doc.close()
        self.doc, self.path = None, None
        self._ann_undo.clear()
        self._ann_redo.clear()
        self.view.clear()

    def closeEvent(self, e):
        if self.doc and not self.isFullScreen():
            self._dock_pref = self.dock.isVisible()
        if not self.isFullScreen():
            self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/state", self.saveState())
        self.settings.setValue("library/splitter", self.library.split.saveState())
        self.settings.setValue("reader/dock_visible", self._dock_pref)
        self.settings.setValue("reader/double_page", self.view.double_page)
        self.settings.setValue("reader/cover_offset", self.view.cover_offset)
        self.settings.setValue("reader/fit_mode", self.view.fit_mode)
        self.settings.sync()
        self.close_book()
        super().closeEvent(e)

    # --- progreso ---
    def _frac(self) -> float:
        n = self.view.n
        return self.view.current_page() / (n - 1) if n > 1 else 0.0

    def _on_page(self, p: int):
        n = self.view.n
        self.spin.blockSignals(True)
        self.spin.setValue(p + 1)
        self.spin.blockSignals(False)
        self.status.setText(f"Página {p + 1} de {n}  ·  {int(self._frac() * 100)} %   ")
        self.save_timer.start()

    def _save_progress(self):
        if self.path and self.doc and self.view.n:
            self.store.set_progress(self.path, self._frac())

    # --- índice ---
    def _rebuild_toc(self):
        self.toc.clear()
        try:
            entries = self.doc.get_toc()
        except Exception:
            entries = []
        stack: list[tuple[int, QTreeWidgetItem]] = []
        for lvl, title, page in entries:
            it = QTreeWidgetItem([title.strip() or "(sin título)"])
            it.setData(0, Qt.UserRole, page - 1)
            while stack and stack[-1][0] >= lvl:
                stack.pop()
            (stack[-1][1].addChild(it) if stack else self.toc.addTopLevelItem(it))
            stack.append((lvl, it))
        self.toc.expandToDepth(0)
        self.tabs.setTabText(0, "Contenido" if entries else "Contenido (vacío)")

    def _go_toc(self, it):
        page = it.data(0, Qt.UserRole)
        if page is not None and page >= 0:
            self._record_jump(self.view.current_page(), page)
            self.view.go_to(page)
            self.view.setFocus()

    def _go_bookmark(self, it):
        _, frac = it.data(Qt.UserRole)
        target = round(frac * (self.view.n - 1))
        self._record_jump(self.view.current_page(), target)
        self.view.go_to(target)
        self.view.setFocus()

    def add_bookmark(self):
        if not self.doc:
            return
        p = self.view.current_page()
        try:
            snippet = " ".join(self.doc.load_page(p).get_text("text").split())[:60]
        except Exception:
            snippet = ""
        label = f"{int(self._frac() * 100)} %  ·  pág. {p + 1}" + (f"  —  {snippet}" if snippet else "")
        self.store.add_bookmark(self.path, self._frac(), label)
        self._reload_bookmarks()
        self.tabs.setCurrentIndex(1)
        self.dock.show()
        self.statusBar().showMessage("Marcador añadido", 3000)

    def _reload_bookmarks(self):
        self.bm.clear()
        for r in self.store.bookmarks(self.path):
            it = QListWidgetItem(r["label"])
            it.setData(Qt.UserRole, (r["id"], r["frac"]))
            self.bm.addItem(it)

    def _bookmark_menu(self, pos):
        it = self.bm.itemAt(pos)
        if not it:
            return
        bid, _ = it.data(Qt.UserRole)
        m = QMenu(self)
        if m.addAction("Eliminar marcador") == m.exec(self.bm.mapToGlobal(pos)):
            self.store.del_bookmark(bid)
            self._reload_bookmarks()

    # --- búsqueda ---
    def focus_search(self):
        if not self.doc:
            return
        self.dock.show()
        self.tabs.setCurrentIndex(2)
        self.q.setFocus()
        self.q.selectAll()

    def do_search(self):
        text = self.q.text().strip()
        self.results.clear()
        self.view.hits.clear()
        self.view.current_hit = None
        self.hit_list = []
        if not self.doc or len(text) < 2:
            self.view.viewport().update()
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for i in range(self.view.n):
                rects = self.doc.load_page(i).search_for(text)
                if rects:
                    self.view.hits[i] = rects
                    page = self.doc.load_page(i)
                    for k, r in enumerate(rects):
                        try:
                            ctx = page.get_textbox(fitz.Rect(r.x0 - 90, r.y0 - 2, r.x1 + 90, r.y1 + 2))
                            ctx = " ".join(ctx.split())
                        except Exception:
                            ctx = text
                        it = QListWidgetItem(f"p. {i + 1} — {ctx}")
                        it.setData(Qt.UserRole, (i, k))
                        self.results.addItem(it)
                        self.hit_list.append((i, k))
                if i % 25 == 0:
                    QApplication.processEvents()
                if len(self.hit_list) >= 800:
                    break
        finally:
            QApplication.restoreOverrideCursor()
        n = len(self.hit_list)
        self.statusBar().showMessage(f"{n} resultado(s)" if n else "Sin resultados", 4000)
        self.view.viewport().update()
        if n:
            self.results.setCurrentRow(0)
            self._go_hit(self.results.item(0))

    def _go_hit(self, it):
        if not it:
            return
        i, k = it.data(Qt.UserRole)
        self._hit_idx = self.results.row(it)
        self._record_jump(self.view.current_page(), i)
        self.view.current_hit = (i, k)
        self.view.go_to_rect(i, self.view.hits[i][k])

    def _record_jump(self, from_page: int, to_page: int):
        if self._nav_jumping or from_page == to_page:
            return
        if not self._nav_back or self._nav_back[-1] != from_page:
            self._nav_back.append(from_page)
            if len(self._nav_back) > 50:
                self._nav_back.pop(0)
        self._nav_fwd.clear()

    def nav_back(self):
        if not self.doc or not self._nav_back:
            return
        self._nav_jumping = True
        try:
            self._nav_fwd.append(self.view.current_page())
            self.view.go_to(self._nav_back.pop())
        finally:
            self._nav_jumping = False

    def nav_forward(self):
        if not self.doc or not self._nav_fwd:
            return
        self._nav_jumping = True
        try:
            self._nav_back.append(self.view.current_page())
            self.view.go_to(self._nav_fwd.pop())
        finally:
            self._nav_jumping = False

    def next_hit(self):
        if not self.hit_list:
            return
        self._hit_idx = (self._hit_idx + 1) % len(self.hit_list)
        self.results.setCurrentRow(self._hit_idx)
        self._go_hit(self.results.item(self._hit_idx))

    def prev_hit(self):
        if not self.hit_list:
            return
        self._hit_idx = (self._hit_idx - 1) % len(self.hit_list)
        self.results.setCurrentRow(self._hit_idx)
        self._go_hit(self.results.item(self._hit_idx))

    # --- anotaciones ---
    def _build_annot_ui(self):
        self.bar = AnnotBar(self.view.viewport())
        self.view.selectionFinished.connect(lambda pos: self._show_bar(None, pos))
        self.view.annotationClicked.connect(self._show_bar)
        self.view.barHide.connect(self.bar.hide)
        self.view.undoRequested.connect(self.undo_annotation)
        self.view.redoRequested.connect(self.redo_annotation)
        self.view.verticalScrollBar().valueChanged.connect(lambda _: self.bar.hide())
        self.bar.colorPicked.connect(self._bar_color)
        self.bar.kindPicked.connect(self._bar_kind)
        self.bar.noteClicked.connect(self._bar_note)
        self.bar.copyClicked.connect(self._bar_copy)
        self.bar.deleteClicked.connect(self._bar_delete)

        # Ctrl+Z / Ctrl+Shift+Z también desde el panel de anotaciones sin interferir con campos de texto
        a_undo = QAction("Deshacer anotación", self.ann_list)
        a_undo.setShortcut(QKeySequence.Undo)
        a_undo.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a_undo.triggered.connect(self.undo_annotation)
        self.ann_list.addAction(a_undo)

        a_redo = QAction("Rehacer anotación", self.ann_list)
        a_redo.setShortcut(QKeySequence.Redo)
        a_redo.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        a_redo.triggered.connect(self.redo_annotation)
        self.ann_list.addAction(a_redo)

    def _default_color(self) -> str:
        c = self.settings.value("ann_color", "yellow")
        return c if c in COLORS else "yellow"

    def _default_ann_kind(self) -> str:
        k = self.settings.value("ann_kind", "highlight")
        return k if k in ("highlight", "underline") else "highlight"

    def _swatch(self, color: str) -> QIcon:
        pm = QPixmap(14, 14)
        pm.fill(QColor(*COLORS.get(color, COLORS["yellow"])))
        return QIcon(pm)

    def _show_bar(self, ann, pos):
        self._bar_ann = ann
        kind = ann.kind if ann is not None else self._default_ann_kind()
        self.bar.show_at(pos, ann is not None, active_kind=kind)

    def _reload_annots(self):
        self.anns = []
        self.ann_list.clear()
        if not (self.doc and self.path):
            self.view.set_annotations([])
            return
        reflow = self.doc.is_reflowable
        for r in self.store.anns(self.path):
            a = Ann(r["id"], r["kind"], r["color"], r["text"] or "", r["note"] or "",
                    r["frac"] or 0.0, r["fontsize"] or 0.0, spans_from_json(r["rects"]))
            if reflow and abs(a.fontsize - self.view.fontsize) > 0.01:
                new = self.view.reanchor(a)
                a.spans = new or {}
                if new:
                    a.fontsize = self.view.fontsize
                    self.store.update_ann(a.id, rects=spans_to_json(new), fontsize=a.fontsize)
            self.anns.append(a)
        self.view.set_annotations(self.anns)
        self._refresh_ann_list()

    def _refresh_ann_list(self):
        self.ann_list.clear()
        col_f = self.ann_filter_color.currentData() if hasattr(self, "ann_filter_color") else ""
        kind_f = self.ann_filter_kind.currentData() if hasattr(self, "ann_filter_kind") else ""

        shown = 0
        for a in self.anns:
            if col_f and a.color != col_f:
                continue
            if kind_f == "with_note" and not a.note:
                continue
            if kind_f and kind_f != "with_note" and a.kind != kind_f:
                continue

            head = f"p. {min(a.spans) + 1}" if a.spans else "(no localizada)"
            txt = a.text if len(a.text) <= 110 else a.text[:107] + "…"
            label = f"{head} · {txt}" + (f"\n✎ {a.note}" if a.note else "")
            it = QListWidgetItem(self._swatch(a.color), label)
            it.setData(Qt.UserRole, a.id)
            self.ann_list.addItem(it)
            shown += 1

        total = len(self.anns)
        tab_lbl = f"Anotaciones ({shown}/{total})" if (col_f or kind_f) else (
            f"Anotaciones ({total})" if total else "Anotaciones"
        )
        self.tabs.setTabText(3, tab_lbl)

    def _push_undo(self, entry: dict):
        self._ann_undo.append(entry)
        if len(self._ann_undo) > 100:
            self._ann_undo.pop(0)
        self._ann_redo.clear()

    def undo_annotation(self):
        if not self.doc or not self._ann_undo:
            return
        entry = self._ann_undo.pop()
        op = entry["op"]
        if op == "create":
            self.store.del_ann(entry["ann"]["id"])
            msg = "Deshacer: anotación revertida"
        elif op == "delete":
            self.store.restore_ann(entry["ann"])
            msg = "Deshacer: anotación restaurada"
        elif op == "update":
            self.store.restore_ann(entry["before"])
            msg = "Deshacer: cambio revertido"
        else:
            return
        self._ann_redo.append(entry)
        self.bar.hide()
        self._reload_annots()
        self.statusBar().showMessage(msg, 3000)

    def redo_annotation(self):
        if not self.doc or not self._ann_redo:
            return
        entry = self._ann_redo.pop()
        op = entry["op"]
        if op == "create":
            self.store.restore_ann(entry["ann"])
            msg = "Rehacer: anotación aplicada"
        elif op == "delete":
            self.store.del_ann(entry["ann"]["id"])
            msg = "Rehacer: anotación eliminada"
        elif op == "update":
            self.store.restore_ann(entry["after"])
            msg = "Rehacer: cambio aplicado"
        else:
            return
        self._ann_undo.append(entry)
        self.bar.hide()
        self._reload_annots()
        self.statusBar().showMessage(msg, 3000)

    def _create_ann(self, kind: str, color: str, note: str = ""):
        v = self.view
        if not v.sel_spans:
            return
        frac = min(v.sel_spans) / (v.n - 1) if v.n > 1 else 0.0
        aid = self.store.add_ann(self.path, kind, color, v.sel_text, note, frac, v.fontsize, v.sel_spans)
        snap = self.store.get_ann(aid)
        if snap:
            self._push_undo({"op": "create", "ann": snap})
        v.clear_selection()
        self.bar.hide()
        self._reload_annots()
        self.view.setFocus()

    def _update_ann(self, a: Ann, **kw):
        before = self.store.get_ann(a.id)
        self.store.update_ann(a.id, **kw)
        after = self.store.get_ann(a.id)
        if before and after and before != after:
            self._push_undo({"op": "update", "before": before, "after": after})
        self.bar.hide()
        self._reload_annots()
        self.view.setFocus()

    def _delete_ann(self, a: Ann):
        before = self.store.get_ann(a.id)
        self.store.del_ann(a.id)
        if before:
            self._push_undo({"op": "delete", "ann": before})
        self.bar.hide()
        self._reload_annots()
        self.view.setFocus()

    def _bar_color(self, color: str):
        self.settings.setValue("ann_color", color)
        if self._bar_ann:
            self._update_ann(self._bar_ann, color=color)
        else:
            self._create_ann(self._default_ann_kind(), color)

    def _bar_kind(self, kind: str):
        if kind in ("highlight", "underline"):
            self.settings.setValue("ann_kind", kind)
        if self._bar_ann:
            self._update_ann(self._bar_ann, kind=kind)
        else:
            self._create_ann(kind, self._default_color())

    def _bar_note(self):
        a = self._bar_ann
        quote = a.text if a else self.view.sel_text
        dlg = NoteDialog(self, quote, a.note if a else "")
        self.bar.hide()
        if dlg.exec() != QDialog.Accepted:
            return
        note = dlg.text()
        if a:
            self._update_ann(a, note=note)
        elif note:
            self._create_ann(self._default_ann_kind(), self._default_color(), note)

    def _bar_copy(self):
        text = self._bar_ann.text if self._bar_ann else self.view.sel_text
        QApplication.clipboard().setText(text)
        self.bar.hide()
        self.statusBar().showMessage("Texto copiado", 2500)

    def _bar_delete(self):
        if self._bar_ann:
            self._delete_ann(self._bar_ann)

    def quick_highlight(self):
        if self.doc and self.view.has_selection():
            self._bar_ann = None
            self.settings.setValue("ann_kind", "highlight")
            self._create_ann("highlight", self._default_color())

    def quick_underline(self):
        if self.doc and self.view.has_selection():
            self._bar_ann = None
            self.settings.setValue("ann_kind", "underline")
            self._create_ann("underline", self._default_color())

    def quick_note(self):
        if self.doc and self.view.has_selection():
            self._bar_ann = None
            self._bar_note()

    def show_annots(self):
        if self.doc:
            self.dock.show()
            self.tabs.setCurrentIndex(3)

    def _ann_by_id(self, aid):
        return next((a for a in self.anns if a.id == aid), None)

    def _go_ann(self, it):
        a = self._ann_by_id(it.data(Qt.UserRole))
        if a and a.spans:
            p = min(a.spans)
            self.view.go_to_rect(p, a.spans[p][0])

    def _ann_menu(self, pos):
        it = self.ann_list.itemAt(pos)
        a = self._ann_by_id(it.data(Qt.UserRole)) if it else None
        if not a:
            return
        m = QMenu(self)
        a_note = m.addAction("Editar nota…")
        a_del = m.addAction("Eliminar anotación")
        act = m.exec(self.ann_list.mapToGlobal(pos))
        if act == a_note:
            dlg = NoteDialog(self, a.text, a.note)
            if dlg.exec() == QDialog.Accepted:
                self._update_ann(a, note=dlg.text())
        elif act == a_del:
            self._delete_ann(a)

    def export_markdown(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.md"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones", suggested,
                                                  "Markdown (*.md)")
            if not dest:
                return
        names = {"highlight": "resaltado", "underline": "subrayado", "strike": "tachado"}
        lines = [f"# {row['title']} — anotaciones", ""]
        if row["author"]:
            lines += [f"*{row['author']}*", ""]
        for a in self.anns:
            pg = f"p. {min(a.spans) + 1}" if a.spans else "sin ubicar"
            lines.append(f"> {a.text}")
            lines.append(f"> — {pg} · {names.get(a.kind, a.kind)}"
                         + (f" ({COLOR_NAMES.get(a.color, a.color).lower()})" if a.kind == "highlight" else ""))
            if a.note:
                lines += ["", f"**Nota:** {a.note}"]
            lines.append("")
        Path(dest).write_text("\n".join(lines), encoding="utf-8")
        self.statusBar().showMessage(f"Anotaciones exportadas: {dest}", 6000)

    def export_json(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.json"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones a JSON", suggested,
                                                  "JSON (*.json)")
            if not dest:
                return
        db_rows = {r["id"]: r for r in self.store.anns(self.path)}
        payload = {
            "book": {
                "path": self.path,
                "title": row["title"],
                "author": row["author"] or "",
                "year": row["year"] or "",
                "bibkey": row["bibkey"] or "",
                "identifier": row["identifier"] or "",
                "subject": row["subject"] or "",
                "semester": row["semester"] or "",
                "tags": [t.strip() for t in (row["tags"] or "").split(",") if t.strip()],
            },
            "exported_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "annotations": [
                {
                    "id": a.id,
                    "kind": a.kind,
                    "color": a.color,
                    "page": min(a.spans) + 1 if a.spans else None,
                    "frac": a.frac,
                    "fontsize": a.fontsize,
                    "text": a.text,
                    "note": a.note,
                    "rects": json.loads(spans_to_json(a.spans)),
                    "created": db_rows[a.id]["created"] if a.id in db_rows else None,
                }
                for a in self.anns
            ],
        }
        Path(dest).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.statusBar().showMessage(f"Anotaciones exportadas a JSON: {dest}", 6000)

    def import_json(self):
        if not self.doc or not self.path:
            return
        src, _ = QFileDialog.getOpenFileName(
            self, "Importar anotaciones desde JSON", str(Path(self.path).parent), "JSON (*.json)"
        )
        if not src:
            return
        try:
            data = json.loads(Path(src).read_text(encoding="utf-8"))
            items = data.get("annotations", [])
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo leer el archivo JSON:\n{ex}")
            return

        existing = {
            (a.kind, round(a.frac, 4), a.text.strip()) for a in self.anns
        }
        imported = 0
        for item in items:
            kind = item.get("kind", "highlight")
            color = item.get("color", "yellow")
            text = (item.get("text") or "").strip()
            note = item.get("note") or ""
            frac = float(item.get("frac") or 0.0)
            fontsize = float(item.get("fontsize") or self.view.fontsize)
            if (kind, round(frac, 4), text) in existing:
                continue
            raw_rects = item.get("rects") or {}
            spans = {int(p): [fitz.Rect(*r) for r in rs] for p, rs in raw_rects.items()}
            self.store.add_ann(self.path, kind, color, text, note, frac, fontsize, spans)
            imported += 1

        self._reload_annots()
        self.statusBar().showMessage(f"{imported} anotación(es) importada(s)", 5000)

    def export_csv(self, dest=None):
        if not self.doc or not self.anns:
            self.statusBar().showMessage("No hay anotaciones para exportar", 4000)
            return
        row = self.store.get(self.path)
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotaciones.csv"))
            dest, _ = QFileDialog.getSaveFileName(self, "Exportar anotaciones a CSV", suggested,
                                                  "CSV (*.csv)")
            if not dest:
                return
        with open(dest, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "book_title", "author", "year", "bibkey",
                "page", "kind", "color", "text", "note", "frac",
            ])
            for a in self.anns:
                pg = min(a.spans) + 1 if a.spans else ""
                writer.writerow([
                    row["title"], row["author"] or "", row["year"] or "", row["bibkey"] or "",
                    pg, a.kind, a.color, a.text, a.note, f"{a.frac:.6f}",
                ])
        self.statusBar().showMessage(f"Anotaciones exportadas a CSV: {dest}", 6000)

    def export_pdf(self, dest=None):
        if not self.doc:
            return
        if not self.doc.is_pdf:
            QMessageBox.information(self, APP, "Esta opción solo está disponible para archivos PDF.")
            return
        if not self.anns:
            self.statusBar().showMessage("No hay anotaciones para guardar", 4000)
            return
        if not dest:
            suggested = str(Path(self.path).with_name(Path(self.path).stem + "_anotado.pdf"))
            dest, _ = QFileDialog.getSaveFileName(self, "Guardar PDF con anotaciones", suggested,
                                                  "PDF (*.pdf)")
            if not dest:
                return
        if Path(dest).resolve() == Path(self.path).resolve():
            QMessageBox.warning(self, APP, "Elige un nombre distinto para no sobrescribir el original.")
            return
        try:
            d = fitz.open(self.path)
            if d.needs_pass:
                d.authenticate(self._pw)
            for a in self.anns:
                rgb = tuple(c / 255 for c in COLORS.get(a.color, COLORS["yellow"]))
                add = {"highlight": "add_highlight_annot", "underline": "add_underline_annot",
                       "strike": "add_strikeout_annot"}[a.kind]
                last = max(a.spans) if a.spans else None
                for p, rects in a.spans.items():
                    page = d[p]
                    an = getattr(page, add)(quads=rects)
                    an.set_colors(stroke=rgb)
                    if a.note and p == last:
                        an.set_info(content=a.note)
                    an.update()
            d.save(dest, garbage=3, deflate=True)
            d.close()
        except Exception as ex:
            QMessageBox.warning(self, APP, f"No se pudo guardar el PDF:\n{ex}")
            return
        self.statusBar().showMessage(f"PDF guardado: {dest}", 6000)

    # --- ajustes de lectura ---
    def goto_dialog(self):
        if not self.doc:
            return
        txt, ok = QInputDialog.getText(
            self, "Ir a…", f"Página (1–{self.view.n}) o porcentaje (ej. 40%):")
        if not ok or not txt.strip():
            return
        txt = txt.strip()
        try:
            if txt.endswith("%"):
                self.view.go_to(round(float(txt[:-1]) / 100 * (self.view.n - 1)))
            else:
                self.view.go_to(int(txt) - 1)
        except ValueError:
            pass

    def change_font(self, delta: int):
        if not self.doc:
            return
        if not self.doc.is_reflowable:
            self.statusBar().showMessage(
                "El tamaño de texto solo se ajusta en EPUB/MOBI/FB2/TXT. En PDF usa el zoom.", 5000)
            return
        size = min(32.0, max(7.0, self.view.fontsize + delta))
        if size == self.view.fontsize:
            return
        frac = self._frac()
        self.view.fontsize = size
        self.view.relayout()
        n = self.view.n
        self.view.go_to(round(frac * (n - 1)))
        self.spin.setMaximum(n)
        self.total_lbl.setText(f" / {n} ")
        self._rebuild_toc()
        self.store.set_font(self.path, size)
        self._reload_annots()
        self._on_page(self.view.current_page())
        self.statusBar().showMessage(f"Tamaño de texto: {size:g}", 2500)

    def set_app_theme(self, theme: str):
        if theme not in THEME_ORDER:
            theme = "night"
        self.app_theme = theme
        apply_palette(QApplication.instance(), theme)
        self.settings.setValue("theme", theme)
        self._refresh_icons(theme)



    def cycle_app_theme(self):
        cur = self.app_theme if self.app_theme in THEME_ORDER else "night"
        nxt = THEME_ORDER[(THEME_ORDER.index(cur) + 1) % len(THEME_ORDER)]
        self.set_app_theme(nxt)

    def set_doc_theme(self, theme: str, notify: bool = True):
        if theme not in THEME_ORDER:
            theme = "night"
        self.doc_theme = theme
        self.view.set_theme(theme)
        self.theme_act.setText(f"PDF: {THEME_NAMES[theme]}")
        doc_svg = {"day": "theme_day.svg", "sepia": "theme_sepia.svg", "night": "theme_night.svg"}[theme]
        self.theme_act.setIcon(load_icon(doc_svg, self.app_theme))
        self.settings.setValue("doc_theme", theme)
        if notify and self.doc is not None:
            self.statusBar().showMessage(f"Tema del documento: {THEME_NAMES[theme]}", 2500)

    def cycle_doc_theme(self):
        if self.doc is None:
            self.cycle_app_theme()
            return
        cur = self.doc_theme if self.doc_theme in THEME_ORDER else "night"
        nxt = THEME_ORDER[(THEME_ORDER.index(cur) + 1) % len(THEME_ORDER)]
        self.set_doc_theme(nxt)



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
