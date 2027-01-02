"""Paquetes portables ``.arfexpkg``: exportación selectiva e importación con fusión.

Módulo puro (solo librería estándar, sin Qt ni PyMuPDF) compatible con el esquema
SQLite de ``store.py``. No modifica ``library_exporter.export_library()``.
"""
from __future__ import annotations

from arfex_core import render_bibtex as _render_bibtex  # noqa: F401

from .db import (
    _ensure_store_schema as _ensure_store_schema,
    compute_ref_id as compute_ref_id,
    is_virtual_path as is_virtual_path,
    virtual_path_for_ref as virtual_path_for_ref,
)
from .exporter import export_package as export_package
from .importer import (
    import_package as import_package,
    inspect_package as inspect_package,
)
from .models import (
    APP_NAME as APP_NAME,
    BOOK_COLUMNS as BOOK_COLUMNS,
    CSV_COLUMNS as CSV_COLUMNS,
    PACKAGE_EXT as PACKAGE_EXT,
    PACKAGE_FORMAT as PACKAGE_FORMAT,
    PACKAGE_SCHEMA_VERSION as PACKAGE_SCHEMA_VERSION,
    PACKAGE_TYPES as PACKAGE_TYPES,
    SUPPORTED_MAJOR_VERSION as SUPPORTED_MAJOR_VERSION,
    VIRTUAL_REF_PREFIX as VIRTUAL_REF_PREFIX,
    PackageError as PackageError,
    PackageExportOptions as PackageExportOptions,
    PackageExportReport as PackageExportReport,
    PackageImportOptions as PackageImportOptions,
    PackageImportReport as PackageImportReport,
    PackageInspection as PackageInspection,
)
from .zip_io import _validate_zip_member_name as _validate_zip_member_name

__all__ = [
    "APP_NAME",
    "BOOK_COLUMNS",
    "CSV_COLUMNS",
    "PACKAGE_EXT",
    "PACKAGE_FORMAT",
    "PACKAGE_SCHEMA_VERSION",
    "PACKAGE_TYPES",
    "SUPPORTED_MAJOR_VERSION",
    "VIRTUAL_REF_PREFIX",
    "PackageError",
    "PackageExportOptions",
    "PackageExportReport",
    "PackageImportOptions",
    "PackageImportReport",
    "PackageInspection",
    "compute_ref_id",
    "export_package",
    "import_package",
    "inspect_package",
    "is_virtual_path",
    "virtual_path_for_ref",
]
