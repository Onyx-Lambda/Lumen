"""Constantes, excepciones y dataclasses para paquetes .arfexpkg."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


APP_NAME = "ArfeX"

PACKAGE_FORMAT = "arfex-package"

PACKAGE_SCHEMA_VERSION = "1.0.0"

SUPPORTED_MAJOR_VERSION = 1

PACKAGE_EXT = ".arfexpkg"

PACKAGE_TYPES = ("collection", "selection", "bibliography", "library")

VIRTUAL_REF_PREFIX = "arfex-ref://"

BOOK_COLUMNS = (
    "path", "title", "author", "progress", "fontsize", "last_opened", "added",
    "subject", "semester", "tags", "task_desc", "task_done", "due_date",
    "custom_cover", "identifier", "indexed_at", "bibkey", "year", "venue",
    "content_hash",
)

CSV_COLUMNS = (
    "path", "title", "author", "year", "venue", "identifier", "bibkey", "format",
    "subject", "semester", "tags", "collections", "progress", "task_desc",
    "task_done", "due_date", "last_opened", "added", "content_hash",
)

_MERGEABLE_TEXT_FIELDS = (
    "title", "author", "subject", "semester", "identifier",
    "bibkey", "year", "venue", "content_hash",
)

_ISBN_CLEAN_RE = re.compile(r"[^0-9X]+")

_WIN_DRIVE_RE = re.compile(r"^[a-zA-Z]:")

_READ_CHUNK_BYTES = 1024 * 1024

class PackageError(ValueError):
    """Error de validación, seguridad o formato de un paquete ``.arfexpkg``."""

@dataclass(slots=True)
class PackageExportOptions:
    """Opciones de exportación para un paquete ``.arfexpkg``."""

    package_type: str = "selection"
    title: str = ""
    description: str = ""
    author: str = ""
    # Alcance
    collection_id: int | None = None
    include_subcollections: bool = True
    book_paths: tuple[str, ...] | None = None
    include_collections: bool = True
    # Contenido
    include_files: bool = False
    include_covers: bool | None = None        # None -> True si include_files else False
    include_annotations: bool | None = None   # None -> False si bibliography else True
    include_bookmarks: bool | None = None     # None -> False si bibliography else True
    # Privacidad (limpio por defecto para compartir)
    include_personal_state: bool = False      # progress, fontsize, last_opened, added
    include_tasks: bool = False               # task_desc, task_done, due_date
    include_local_paths: bool = False         # ruta absoluta en disco del remitente
    # Integridad y vistas interoperables
    hash_existing_files: bool = True
    verify_sha256: bool = True
    extra_formats: tuple[str, ...] = ("bibtex", "csv", "markdown")

@dataclass(slots=True)
class PackageExportReport:
    """Resumen auditable del paquete generado."""

    output_path: Path
    package_id: str
    package_type: str
    mode: str
    books_count: int = 0
    collections_count: int = 0
    bookmarks_count: int = 0
    annotations_count: int = 0
    files_included: int = 0
    covers_included: int = 0
    missing_files: list[str] = field(default_factory=list)
    missing_covers: list[str] = field(default_factory=list)
    hash_mismatches: list[str] = field(default_factory=list)

@dataclass(slots=True)
class PackageInspection:
    """Vista previa de solo lectura antes de importar un ``.arfexpkg``."""

    package_path: Path
    format: str
    format_version: str
    package_type: str
    package_id: str
    title: str
    description: str
    author: str
    created_at: str
    mode: str
    privacy: dict[str, Any] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    collections: list[dict[str, Any]] = field(default_factory=list)
    books: list[dict[str, Any]] = field(default_factory=list)
    new_books_count: int = 0
    matched_books_count: int = 0
    upgrade_virtual_count: int = 0
    needs_local_file_count: int = 0
    new_bookmarks_count: int = 0
    duplicate_bookmarks_count: int = 0
    new_annotations_count: int = 0
    duplicate_annotations_count: int = 0
    warnings: list[str] = field(default_factory=list)

@dataclass(slots=True)
class PackageImportOptions:
    """Opciones para importar y fusionar un ``.arfexpkg`` en la biblioteca local."""

    files_dir: str | Path | None = None
    covers_dir: str | Path | None = None
    backup_dir: str | Path | None = None
    create_backup: bool = True
    extract_files: bool = True
    extract_covers: bool = True
    import_collections: bool = True
    target_parent_collection_id: int | None = None
    import_annotations: bool = True
    import_bookmarks: bool = True
    import_personal_state: bool = False       # solo aplica a libros nuevos
    import_tasks: bool = False                # solo aplica a libros nuevos
    merge_metadata: bool = True               # solo rellena campos vacíos + une tags
    verify_sha256: bool = True
    max_member_bytes: int = 512 * 1024 * 1024
    max_total_bytes: int = 2 * 1024 * 1024 * 1024
    max_json_bytes: int = 64 * 1024 * 1024

@dataclass(slots=True)
class PackageImportReport:
    """Resumen auditable tras fusionar un ``.arfexpkg``."""

    package_path: Path
    package_id: str
    db_path: Path
    backup_path: Path | None = None
    books_added: int = 0
    books_matched: int = 0
    books_upgraded_from_virtual: int = 0
    books_needing_local_file: int = 0
    collections_created: int = 0
    collections_reused: int = 0
    collection_links_added: int = 0
    bookmarks_added: int = 0
    bookmarks_skipped: int = 0
    annotations_added: int = 0
    annotations_skipped: int = 0
    files_extracted: int = 0
    files_reused: int = 0
    covers_extracted: int = 0
    hash_mismatches: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    virtual_paths: list[str] = field(default_factory=list)
