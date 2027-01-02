"""Motor puro de filtrado y ranking para la paleta rápida de acciones (Ctrl+K).

Solo usa biblioteca estándar para poder probarse de forma aislada desde
unittest y reutilizarse desde ``ui/command_palette.py`` y ``ui/main_window.py``.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

_WORD_SPLIT_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class PaletteAction:
    action_id: str
    title: str
    category: str = "Acción"
    subtitle: str = ""
    shortcut: str = ""
    keywords: str = ""
    priority: int = 0
    payload: Any = None


def fold_text(text: str | None) -> str:
    """Convierte a minúsculas sin acentos ni espacios redundantes."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKD", str(text))
    no_marks = "".join(ch for ch in norm if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_marks.casefold()).strip()


def _words(folded: str) -> list[str]:
    return [w for w in _WORD_SPLIT_RE.split(folded) if w]


def _compact_subsequence_span(token: str, target: str) -> int | None:
    """Devuelve el ancho del match si ``token`` es subsecuencia compacta de ``target``."""
    if len(token) < 3 or not target:
        return None
    pos = -1
    first = -1
    for ch in token:
        pos = target.find(ch, pos + 1)
        if pos < 0:
            return None
        if first < 0:
            first = pos
    span = pos - first + 1
    if span > len(token) * 3:
        return None
    return span


def score_action(action: PaletteAction, query: str) -> int | None:
    """Calcula la relevancia de ``action`` frente a ``query`` (o ``None`` si no coincide)."""
    fq = fold_text(query)
    if not fq:
        return 1000 + action.priority

    title_f = fold_text(action.title)
    cat_f = fold_text(action.category)
    sub_f = fold_text(action.subtitle)
    kw_f = fold_text(action.keywords)
    sc_f = fold_text(action.shortcut)

    title_words = _words(title_f)
    meta_words = _words(" ".join(p for p in (kw_f, cat_f) if p))
    secondary_blob = " ".join(p for p in (kw_f, cat_f, sub_f, sc_f) if p)

    score = 0
    if fq == title_f:
        score += 500
    elif title_f.startswith(fq):
        score += 350
    elif fq in title_f:
        score += 220

    tokens = fq.split()
    for tok in tokens:
        if any(w.startswith(tok) for w in title_words):
            score += 80
            if title_words and title_words[0].startswith(tok):
                score += 20
        elif tok in title_f:
            score += 55
        elif any(w.startswith(tok) for w in meta_words):
            score += 35
        elif tok in secondary_blob:
            score += 20
        else:
            span = _compact_subsequence_span(tok, title_f)
            if span is None:
                return None
            score += max(8, 28 - (span - len(tok)) * 2)

    score += action.priority
    score -= min(len(title_f), 80) // 4
    return score


def dedupe_actions(actions: Iterable[PaletteAction]) -> list[PaletteAction]:
    """Elimina acciones duplicadas por ``action_id`` conservando la primera."""
    seen: set[str] = set()
    out: list[PaletteAction] = []
    for act in actions:
        if act.action_id in seen:
            continue
        seen.add(act.action_id)
        out.append(act)
    return out


def filter_palette_actions(
    actions: Sequence[PaletteAction],
    query: str,
    *,
    limit: int = 40,
) -> list[PaletteAction]:
    """Filtra y ordena acciones por relevancia (o por prioridad si la consulta está vacía)."""
    if limit <= 0:
        return []
    fq = fold_text(query)
    if not fq:
        ordered = sorted(
            enumerate(actions),
            key=lambda item: (-item[1].priority, item[0]),
        )
        return [act for _, act in ordered[:limit]]

    scored: list[tuple[int, int, int, PaletteAction]] = []
    for idx, act in enumerate(actions):
        sc = score_action(act, fq)
        if sc is not None:
            scored.append((sc, act.priority, -idx, act))
    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return [item[3] for item in scored[:limit]]


def _row_get(row: Any, key: str, default: Any = "") -> Any:
    try:
        keys = row.keys()
    except AttributeError:
        return default
    if key not in keys:
        return default
    val = row[key]
    return default if val is None else val


def build_book_actions(
    rows: Iterable[Any],
    *,
    recent_limit: int = 12,
    max_books: int = 300,
    payload_factory: Callable[[str], Any] | None = None,
) -> list[PaletteAction]:
    """Convierte filas de ``books`` en acciones buscables para abrir documentos."""
    materialized = list(rows)
    materialized.sort(
        key=lambda r: float(_row_get(r, "last_opened", 0.0) or 0.0),
        reverse=True,
    )

    out: list[PaletteAction] = []
    for idx, row in enumerate(materialized[:max_books]):
        path = str(_row_get(row, "path", "") or "").strip()
        if not path:
            continue
        p_obj = Path(path)
        title = str(_row_get(row, "title", "") or p_obj.stem or p_obj.name).strip()
        author = str(_row_get(row, "author", "") or "").strip()
        year = str(_row_get(row, "year", "") or "").strip()
        subject = str(_row_get(row, "subject", "") or "").strip()
        bibkey = str(_row_get(row, "bibkey", "") or "").strip()
        tags = str(_row_get(row, "tags", "") or "").strip()
        last_opened = float(_row_get(row, "last_opened", 0.0) or 0.0)

        is_recent = last_opened > 0 and idx < recent_limit
        category = "Reciente" if is_recent else "Biblioteca"
        sub_parts = [part for part in (author, year, subject, p_obj.name) if part]
        keywords = " ".join(part for part in (author, year, subject, bibkey, tags, p_obj.name, p_obj.stem) if part)
        priority = (25 - idx) if is_recent else -10

        payload = payload_factory(path) if payload_factory is not None else path
        out.append(
            PaletteAction(
                action_id=f"book:{path}",
                title=title,
                category=category,
                subtitle=" · ".join(sub_parts[:3]),
                keywords=keywords,
                priority=priority,
                payload=payload,
            )
        )
    return out
