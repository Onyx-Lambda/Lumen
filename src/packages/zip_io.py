"""Validación de miembros, lectura JSON y extracción segura de ZIP."""
from __future__ import annotations

import hashlib
import json
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from .models import PACKAGE_FORMAT, PackageError, SUPPORTED_MAJOR_VERSION, _READ_CHUNK_BYTES, _WIN_DRIVE_RE
from .helpers import _sha256_file


def _is_symlink_info(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return stat.S_ISLNK(mode)


def _validate_zip_member_name(name: str, *, allowed_prefixes: tuple[str, ...] | None = None) -> PurePosixPath:
    if not name or "\x00" in name:
        raise PackageError(f"Entrada ZIP inválida: {name!r}")
    if "\\" in name or _WIN_DRIVE_RE.match(name) or name.startswith("/"):
        raise PackageError(f"Ruta insegura dentro del paquete: {name!r}")
    pure = PurePosixPath(name)
    if any(part in ("..", "") for part in pure.parts):
        raise PackageError(f"Ruta de escape ('..') detectada en el paquete: {name!r}")
    if allowed_prefixes is not None:
        if not any(name.startswith(pref) for pref in allowed_prefixes):
            raise PackageError(f"Entrada fuera de carpetas permitidas: {name!r}")
    return pure


def _read_zip_json_safe(zf: zipfile.ZipFile, member_name: str, max_bytes: int) -> dict[str, Any]:
    _validate_zip_member_name(member_name)
    try:
        info = zf.getinfo(member_name)
    except KeyError as exc:
        raise PackageError(f"Falta el archivo obligatorio '{member_name}' en el paquete.") from exc
    if _is_symlink_info(info):
        raise PackageError(f"No se permiten enlaces simbólicos en el paquete: {member_name!r}")
    if info.file_size > max_bytes:
        raise PackageError(f"'{member_name}' excede el límite permitido ({max_bytes} bytes).")

    chunks: list[bytes] = []
    total = 0
    with zf.open(info, "r") as src:
        while chunk := src.read(_READ_CHUNK_BYTES):
            total += len(chunk)
            if total > max_bytes:
                raise PackageError(f"'{member_name}' excede el límite al descomprimirse ({max_bytes} bytes).")
            chunks.append(chunk)
    try:
        data = json.loads(b"".join(chunks).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PackageError(f"'{member_name}' no es un JSON UTF-8 válido: {exc}") from exc
    if not isinstance(data, dict):
        raise PackageError(f"'{member_name}' debe contener un objeto JSON.")
    return data


def _validate_manifest_and_bundle(
    manifest: dict[str, Any],
    bundle: dict[str, Any],
) -> None:
    fmt = manifest.get("format")
    if fmt != PACKAGE_FORMAT:
        raise PackageError(f"Formato de paquete no reconocido: {fmt!r} (se esperaba {PACKAGE_FORMAT!r}).")
    version_raw = str(manifest.get("format_version") or "").strip()
    if not version_raw:
        raise PackageError("Falta 'format_version' en manifest.json.")
    major_str = version_raw.split(".", 1)[0]
    if not major_str.isdigit() or int(major_str) != SUPPORTED_MAJOR_VERSION:
        raise PackageError(
            f"Versión de formato incompatible: {version_raw!r} (major soportado: {SUPPORTED_MAJOR_VERSION})."
        )
    for key in ("collections", "books", "bookmarks", "annotations"):
        val = bundle.get(key, [])
        if not isinstance(val, list):
            raise PackageError(f"data/bundle.json['{key}'] debe ser una lista.")


def _extract_member_safely(
    zf: zipfile.ZipFile,
    member_name: str,
    target_dir: Path,
    *,
    allowed_prefixes: tuple[str, ...],
    expected_sha256: str = "",
    verify_sha256: bool = True,
    max_member_bytes: int,
    max_total_bytes: int,
    bytes_extracted_so_far: int,
) -> tuple[Path, str, bool, int]:
    """Extrae un miembro ZIP de forma segura con streaming y verificación SHA-256."""
    pure = _validate_zip_member_name(member_name, allowed_prefixes=allowed_prefixes)
    try:
        info = zf.getinfo(member_name)
    except KeyError as exc:
        raise PackageError(f"El paquete referencia un archivo inexistente: {member_name!r}") from exc
    if _is_symlink_info(info):
        raise PackageError(f"No se permiten enlaces simbólicos en el paquete: {member_name!r}")
    if info.is_dir():
        raise PackageError(f"Se esperaba un archivo y se encontró carpeta: {member_name!r}")
    if info.file_size > max_member_bytes:
        raise PackageError(f"'{member_name}' excede el límite por archivo ({max_member_bytes} bytes).")
    if bytes_extracted_so_far + info.file_size > max_total_bytes:
        raise PackageError(f"La extracción excedería el límite total ({max_total_bytes} bytes).")

    root_resolved = target_dir.resolve()
    root_resolved.mkdir(parents=True, exist_ok=True)
    safe_filename = Path(pure.name).name
    if not safe_filename or safe_filename in (".", ".."):
        raise PackageError(f"Nombre de archivo inseguro: {member_name!r}")
    candidate = (root_resolved / safe_filename).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise PackageError(f"La ruta destino escapa del directorio permitido: {member_name!r}")

    with tempfile.NamedTemporaryFile(
        dir=root_resolved,
        prefix=f".{candidate.stem}.",
        suffix=".tmp",
        delete=False,
    ) as tmp_fh:
        tmp_path = Path(tmp_fh.name)
        digest = hashlib.sha256()
        read_bytes = 0
        try:
            with zf.open(info, "r") as src:
                while chunk := src.read(_READ_CHUNK_BYTES):
                    read_bytes += len(chunk)
                    if read_bytes > max_member_bytes:
                        raise PackageError(f"'{member_name}' excedió el límite al descomprimirse.")
                    if bytes_extracted_so_far + read_bytes > max_total_bytes:
                        raise PackageError("El paquete excedió el límite total de extracción.")
                    digest.update(chunk)
                    tmp_fh.write(chunk)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    actual_sha = digest.hexdigest()
    expected = (expected_sha256 or "").strip().lower()
    if verify_sha256 and expected and actual_sha != expected:
        tmp_path.unlink(missing_ok=True)
        raise PackageError(f"SHA-256 inválido para '{member_name}' (posible corrupción o alteración).")

    if candidate.exists() and candidate.is_file():
        if _sha256_file(candidate) == actual_sha:
            tmp_path.unlink(missing_ok=True)
            return candidate, actual_sha, True, read_bytes
        idx = 2
        while True:
            alt = (root_resolved / f"{candidate.stem}_{idx}{candidate.suffix}").resolve()
            if not alt.is_relative_to(root_resolved):
                tmp_path.unlink(missing_ok=True)
                raise PackageError("No se pudo generar un nombre destino seguro.")
            if not alt.exists():
                candidate = alt
                break
            if alt.is_file() and _sha256_file(alt) == actual_sha:
                tmp_path.unlink(missing_ok=True)
                return alt, actual_sha, True, read_bytes
            idx += 1

    tmp_path.replace(candidate)
    return candidate, actual_sha, False, read_bytes


def _open_package_and_load(
    package_path: str | Path,
    *,
    max_json_bytes: int,
) -> tuple[Path, zipfile.ZipFile, dict[str, Any], dict[str, Any]]:
    pkg = Path(package_path).expanduser()
    if not pkg.is_file():
        raise FileNotFoundError(f"No existe el paquete: {pkg}")
    try:
        zf = zipfile.ZipFile(pkg, "r")
    except zipfile.BadZipFile as exc:
        raise PackageError(f"El archivo no es un ZIP/.arfexpkg válido: {exc}") from exc
    try:
        manifest = _read_zip_json_safe(zf, "manifest.json", max_json_bytes)
        bundle = _read_zip_json_safe(zf, "data/bundle.json", max_json_bytes)
        _validate_manifest_and_bundle(manifest, bundle)
    except Exception:
        zf.close()
        raise
    return pkg, zf, manifest, bundle
