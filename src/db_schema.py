"""Esquema SQLite canónico de la biblioteca (compartido por store.py y packages.py)."""
from __future__ import annotations

import sqlite3

CORE_TABLES_DDL = """
CREATE TABLE IF NOT EXISTS books(
    path TEXT PRIMARY KEY, title TEXT, author TEXT,
    progress REAL DEFAULT 0, fontsize REAL DEFAULT 12,
    last_opened REAL DEFAULT 0, added REAL
);
CREATE TABLE IF NOT EXISTS bookmarks(
    id INTEGER PRIMARY KEY, path TEXT, frac REAL,
    label TEXT, created REAL
);
CREATE TABLE IF NOT EXISTS annotations(
    id INTEGER PRIMARY KEY, path TEXT, kind TEXT, color TEXT,
    text TEXT, note TEXT, frac REAL, fontsize REAL,
    rects TEXT, created REAL
);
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
CREATE TABLE IF NOT EXISTS watched_folders(
    path TEXT PRIMARY KEY,
    added REAL DEFAULT 0,
    last_checked REAL DEFAULT 0
);
"""

BOOK_EXTRA_COLUMNS: dict[str, str] = {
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
    "favorite": "INTEGER DEFAULT 0",      # marcado con estrella en la barra lateral
    "file_size": "INTEGER DEFAULT -1",    # tamaño en bytes al último escaneo/indexación
    "file_mtime": "REAL DEFAULT 0",       # st_mtime al último escaneo/indexación
    "health_status": "TEXT DEFAULT ''",   # estado local: "", "minor" o "severe"
    "health_detail": "TEXT DEFAULT ''",   # detalle técnico local de MuPDF/lectura
    "text_status": "TEXT DEFAULT ''",     # capa de texto: "", "text", "image_only" o "empty"
}


def ensure_core_schema(conn: sqlite3.Connection, *, commit: bool = False) -> None:
    """Crea tablas base, agrega columnas faltantes en `books` y asegura índices."""
    conn.executescript(CORE_TABLES_DDL)
    present = {row[1] for row in conn.execute('PRAGMA table_info("books")').fetchall()}
    for col, decl in BOOK_EXTRA_COLUMNS.items():
        if col not in present:
            conn.execute(f'ALTER TABLE books ADD COLUMN "{col}" {decl}')
    conn.execute("CREATE INDEX IF NOT EXISTS idx_books_hash ON books(content_hash)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_books_text_status ON books(text_status)")
    if commit:
        conn.commit()
