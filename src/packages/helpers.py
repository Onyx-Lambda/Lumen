"""Utilidades puras de normalización, serialización, CSV y Markdown."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from arfex_core import make_bibkey

from .models import CSV_COLUMNS, PackageError, _ISBN_CLEAN_RE, _READ_CHUNK_BYTES


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _fmt_timestamp(value: Any) -> str:
    if not value:
        return ""
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return str(value)
    if ts <= 0:
        return ""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _sha256_file(path: Path, chunk_size: int = _READ_CHUNK_BYTES) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def _slugify(value: str, fallback: str = "documento") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (value or "").strip()).strip("_").lower()
    return cleaned[:64] or fallback


def _norm_token(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _to_float(value: Any, default: float = 0.0, *, field_name: str = "") -> float:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise PackageError(f"Valor numérico inválido en '{field_name or 'campo'}': {value!r}")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise PackageError(
            f"Valor numérico inválido en '{field_name or 'campo'}': {value!r}"
        ) from exc
    if not math.isfinite(parsed):
        raise PackageError(f"Valor no finito en '{field_name or 'campo'}': {value!r}")
    return parsed


def _split_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def _merge_tags(existing_raw: Any, incoming_raw: Any) -> str:
    """Une etiquetas evitando duplicados sin importar mayúsculas/espacios."""
    out: list[str] = []
    seen: set[str] = set()
    for tag in _split_tags(existing_raw) + _split_tags(incoming_raw):
        norm = _norm_token(tag)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(tag)
    return ", ".join(out)


def _parse_identifier(raw: Any) -> tuple[str | None, str | None]:
    text = str(raw or "").strip()
    if not text:
        return None, None
    if text.lower().startswith("doi:"):
        return text[4:].strip(), None
    if re.search(r"10\.\d{4,9}/[-._;()/:a-zA-Z0-9]+", text):
        return re.sub(r"^https?://(?:dx\.)?doi\.org/", "", text, flags=re.I).strip(), None
    return None, text


def _normalize_doi(doi: str | None) -> str:
    if not doi:
        return ""
    cleaned = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", doi.strip(), flags=re.I)
    cleaned = re.sub(r"^doi:\s*", "", cleaned, flags=re.I)
    return cleaned.strip().rstrip(".,;)").lower()


def _normalize_isbn(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = re.sub(r"^isbn(?:[-\s]*(?:10|13))?[:\s]*", "", raw.strip(), flags=re.I)
    digits = _ISBN_CLEAN_RE.sub("", cleaned.upper())
    return digits if len(digits) in (10, 13) else ""


def _parse_rects(raw: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _serialize_rects(raw: Any) -> str:
    if raw is None or raw == "":
        return "{}"
    if isinstance(raw, str):
        return raw
    return json.dumps(raw, ensure_ascii=False)


def _csv_safe(value: Any) -> Any:
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _bib_key(book: dict[str, Any]) -> str:
    raw = re.sub(r"[^a-zA-Z0-9:_-]", "", str(book.get("bibkey") or "").strip())
    if raw:
        return raw
    return make_bibkey(
        str(book.get("author") or ""),
        str(book.get("year") or ""),
        str(book.get("title") or ""),
    )


def _render_csv(books: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for book in books:
        row = {col: _csv_safe(book.get(col, "")) for col in CSV_COLUMNS}
        row["format"] = _csv_safe(book.get("file_format", ""))
        row["tags"] = _csv_safe(", ".join(book.get("tags", [])))
        row["collections"] = _csv_safe(" | ".join(book.get("collections", [])))
        row["task_done"] = "1" if book.get("task_done") else "0"
        row["due_date"] = _fmt_timestamp(book.get("due_date"))
        row["last_opened"] = _fmt_timestamp(book.get("last_opened"))
        row["added"] = _fmt_timestamp(book.get("added"))
        writer.writerow(row)
    return buf.getvalue()


def _render_markdown(
    book: dict[str, Any],
    bookmarks: list[dict[str, Any]],
    annotations: list[dict[str, Any]],
) -> str:
    title = book.get("title") or "Sin título"
    tags = ", ".join(f"`{t}`" for t in book.get("tags", [])) or "—"
    cols = ", ".join(book.get("collections", [])) or "—"
    doi, isbn = _parse_identifier(book.get("identifier"))
    ident_str = f"DOI: `{_normalize_doi(doi)}`" if doi else (f"ISBN: `{isbn}`" if isbn else "—")
    lines = [
        f"# {title}",
        "",
        f"- **Autor:** {book.get('author') or '—'}",
        f"- **Año:** {book.get('year') or '—'}",
        f"- **Revista / Editorial:** {book.get('venue') or '—'}",
        f"- **Identificador:** {ident_str}",
        f"- **Colecciones:** {cols}",
        f"- **Etiquetas:** {tags}",
    ]
    if book.get("path"):
        lines.append(f"- **Ruta original:** `{book['path']}`")
    if book.get("last_opened"):
        lines.append(f"- **Última apertura:** {_fmt_timestamp(book['last_opened'])}")
    if book.get("progress"):
        try:
            prog = _to_float(book["progress"], 0.0, field_name="progress")
        except PackageError:
            prog = 0.0
        if prog:
            pct = prog * (100.0 if 0 < prog <= 1.0 else 1.0)
            lines.append(f"- **Progreso:** {pct:.1f} %")
    lines.append("")
    if book.get("task_desc"):
        mark = "x" if book.get("task_done") else " "
        lines += ["## Tarea", "", f"- [{mark}] {book['task_desc']}", ""]
    if bookmarks:
        lines += ["## Marcadores", ""]
        for bm in bookmarks:
            pct = float(bm.get("frac") or 0) * 100.0
            lines.append(f"- **{bm.get('label') or 'Marcador'}** ({pct:.1f} %)")
        lines.append("")
    if annotations:
        lines += ["## Subrayados y notas", ""]
        for ann in annotations:
            kind = ann.get("kind") or "nota"
            pct = float(ann.get("frac") or 0) * 100.0
            lines.append(f"### {kind} ({pct:.1f} %)")
            if ann.get("text"):
                lines.append(f"> {ann['text']}")
            if ann.get("note"):
                lines.append("")
                lines.append(str(ann["note"]))
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"
