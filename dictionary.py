"""Motor local de diccionarios offline para Lumen (SQLite + FTS5 opcional).

Módulo sin dependencias externas ni acceso a red: permite importar glosarios o
diccionarios propios del usuario (JSON, CSV o TSV), buscar términos normalizando
tildes/mayúsculas/puntuación y llevar un historial de consultas o palabras guardadas.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

_EDGE_PUNCT_RE = re.compile(
    r"""^[\s"'«»“”‘’`()\[\]{}<>,.;:!?¡¿…—–\-_/\\|*•·]+|[\s"'«»“”‘’`()\[\]{}<>,.;:!?¡¿…—–\-_/\\|*•·]+$"""
)
_HYPHEN_BREAK_RE = re.compile(r"([A-Za-zÀ-ÿ])-\s*\r?\n\s*([A-Za-zÀ-ÿ])")
_WHITESPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"[A-Za-z0-9À-ÿ]+")

_TERM_HEADERS = ("term", "word", "palabra", "lema", "headword", "termino", "término", "entrada", "key")
_DEF_HEADERS = ("definition", "definicion", "definición", "meaning", "gloss", "significado", "desc", "description", "value")
_POS_HEADERS = ("pos", "part_of_speech", "categoria", "categoría", "gramatica", "gramática", "type", "tipo")
_LANG_HEADERS = ("lang", "language", "idioma")
_EX_HEADERS = ("examples", "example", "ejemplos", "ejemplo")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_selected_term(raw: str) -> str:
    """Limpia una selección de texto proveniente de un PDF o libro."""
    if not raw:
        return ""
    text = _HYPHEN_BREAK_RE.sub(r"\1\2", raw)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    text = _EDGE_PUNCT_RE.sub("", text)
    return text.strip()


def normalize_term(raw: str) -> str:
    """Normaliza un término para búsquedas: minúsculas, sin tildes ni bordes."""
    cleaned = clean_selected_term(raw)
    if not cleaned:
        return ""
    nfd = unicodedata.normalize("NFD", cleaned.lower())
    without_marks = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return _WHITESPACE_RE.sub(" ", without_marks).strip()


def _candidate_lemmas(norm: str) -> list[str]:
    """Heurística conservadora de desinencias ES/EN para fallback si no hay exacta."""
    if not norm or " " in norm or len(norm) < 4:
        return []
    cands: list[str] = []

    def _add(v: str):
        if v and v != norm and len(v) >= 3 and v not in cands:
            cands.append(v)

    if norm.endswith("ces") and len(norm) > 4:
        _add(norm[:-3] + "z")
    if norm.endswith("ies") and len(norm) > 4:
        _add(norm[:-3] + "y")
    if norm.endswith("es") and len(norm) > 4:
        _add(norm[:-2])
    if norm.endswith("s") and not norm.endswith("ss") and len(norm) > 3:
        _add(norm[:-1])
    if norm.endswith("ing") and len(norm) > 5:
        base = norm[:-3]
        _add(base)
        _add(base + "e")
        if len(base) >= 2 and base[-1] == base[-2]:
            _add(base[:-1])
    if norm.endswith("ed") and len(norm) > 4:
        base = norm[:-2]
        _add(base)
        _add(norm[:-1])
        if len(base) >= 2 and base[-1] == base[-2]:
            _add(base[:-1])
    if norm.endswith("a") and len(norm) > 4:
        _add(norm[:-1] + "o")
    return cands


@dataclass(frozen=True)
class DictionaryInfo:
    id: int
    name: str
    lang: str
    source_path: str
    entries_count: int
    imported_at: str


@dataclass(frozen=True)
class DictionaryEntry:
    id: int
    dictionary_id: int
    dictionary_name: str
    term: str
    definition: str
    pos: str = ""
    lang: str = ""
    examples: str = ""
    match_type: str = "exact"


@dataclass(frozen=True)
class LookupRecord:
    normalized: str
    term: str
    lang: str
    book_path: str
    count: int
    last_looked_up: str
    saved: bool


def _pick_field(row: dict[str, str], keys: tuple[str, ...]) -> str:
    lowered = {(k or "").strip().lower(): ("" if v is None else str(v).strip()) for k, v in row.items()}
    for k in keys:
        val = lowered.get(k, "")
        if val:
            return val
    return ""


def _parse_json_entries(path: Path, default_lang: str) -> list[tuple[str, str, str, str, str]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    out: list[tuple[str, str, str, str, str]] = []

    def _examples_to_str(val) -> str:
        if val is None:
            return ""
        if isinstance(val, list):
            return "\n".join(str(x).strip() for x in val if str(x).strip())
        return str(val).strip()

    if isinstance(data, list):
        for item in data:
            if not isinstance(item, dict):
                continue
            term = _pick_field(item, _TERM_HEADERS)
            defn = _pick_field(item, _DEF_HEADERS)
            if not term or not defn:
                continue
            pos = _pick_field(item, _POS_HEADERS)
            lang = _pick_field(item, _LANG_HEADERS) or default_lang
            ex_raw = next((v for k, v in item.items() if (k or "").strip().lower() in _EX_HEADERS), None)
            out.append((term, defn, pos, lang, _examples_to_str(ex_raw)))
    elif isinstance(data, dict):
        for raw_term, val in data.items():
            term = str(raw_term).strip()
            if not term:
                continue
            if isinstance(val, str):
                defn = val.strip()
                if defn:
                    out.append((term, defn, "", default_lang, ""))
            elif isinstance(val, dict):
                defn = _pick_field(val, _DEF_HEADERS)
                if not defn:
                    continue
                pos = _pick_field(val, _POS_HEADERS)
                lang = _pick_field(val, _LANG_HEADERS) or default_lang
                ex_raw = next((v for k, v in val.items() if (k or "").strip().lower() in _EX_HEADERS), None)
                out.append((term, defn, pos, lang, _examples_to_str(ex_raw)))
    else:
        raise ValueError("Formato JSON no soportado (se esperaba lista de objetos o mapa término->definición).")
    return out


def _parse_delimited_entries(
    path: Path, default_lang: str, force_tsv: bool = False
) -> list[tuple[str, str, str, str, str]]:
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip():
        return []
    delim = "\t" if force_tsv else ","
    if not force_tsv:
        sample = "\n".join(text.splitlines()[:5])
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
            delim = dialect.delimiter
        except csv.Error:
            delim = ","

    lines = text.splitlines()
    rows = [r for r in csv.reader(lines, delimiter=delim) if any(cell.strip() for cell in r)]
    if not rows:
        return []

    first_low = [c.strip().lower() for c in rows[0]]
    has_header = any(c in _TERM_HEADERS for c in first_low) and any(c in _DEF_HEADERS for c in first_low)

    out: list[tuple[str, str, str, str, str]] = []
    if has_header:
        for row in csv.DictReader(lines, delimiter=delim):
            term = _pick_field(row, _TERM_HEADERS)
            defn = _pick_field(row, _DEF_HEADERS)
            if not term or not defn:
                continue
            pos = _pick_field(row, _POS_HEADERS)
            lang = _pick_field(row, _LANG_HEADERS) or default_lang
            ex = _pick_field(row, _EX_HEADERS)
            out.append((term, defn, pos, lang, ex))
    else:
        for row in rows:
            if len(row) < 2:
                continue
            term, defn = row[0].strip(), row[1].strip()
            if not term or not defn:
                continue
            pos = row[2].strip() if len(row) >= 3 else ""
            ex = row[3].strip() if len(row) >= 4 else ""
            out.append((term, defn, pos, default_lang, ex))
    return out


class DictionaryStore:
    """Almacén SQLite independiente para diccionarios offline e historial de consultas."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._fts_enabled = False
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS dictionaries (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    name          TEXT NOT NULL,
                    lang          TEXT NOT NULL DEFAULT '',
                    source_path   TEXT NOT NULL DEFAULT '',
                    entries_count INTEGER NOT NULL DEFAULT 0,
                    imported_at   TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS entries (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    dictionary_id INTEGER NOT NULL,
                    term          TEXT NOT NULL,
                    normalized    TEXT NOT NULL,
                    definition    TEXT NOT NULL,
                    pos           TEXT NOT NULL DEFAULT '',
                    lang          TEXT NOT NULL DEFAULT '',
                    examples      TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (dictionary_id) REFERENCES dictionaries(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_entries_norm ON entries(normalized);
                CREATE INDEX IF NOT EXISTS idx_entries_norm_lang ON entries(normalized, lang);
                CREATE INDEX IF NOT EXISTS idx_entries_dict ON entries(dictionary_id);

                CREATE TABLE IF NOT EXISTS lookups (
                    normalized     TEXT PRIMARY KEY,
                    term           TEXT NOT NULL,
                    lang           TEXT NOT NULL DEFAULT '',
                    book_path      TEXT NOT NULL DEFAULT '',
                    count          INTEGER NOT NULL DEFAULT 1,
                    last_looked_up TEXT NOT NULL,
                    saved          INTEGER NOT NULL DEFAULT 0
                );
                """
            )
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts
                    USING fts5(term, normalized, definition, content='entries', content_rowid='id', tokenize='unicode61 remove_diacritics 2')
                    """
                )
                conn.executescript(
                    """
                    CREATE TRIGGER IF NOT EXISTS entries_ai AFTER INSERT ON entries BEGIN
                        INSERT INTO entries_fts(rowid, term, normalized, definition)
                        VALUES (new.id, new.term, new.normalized, new.definition);
                    END;
                    CREATE TRIGGER IF NOT EXISTS entries_ad AFTER DELETE ON entries BEGIN
                        INSERT INTO entries_fts(entries_fts, rowid, term, normalized, definition)
                        VALUES ('delete', old.id, old.term, old.normalized, old.definition);
                    END;
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                self._fts_enabled = False

    def import_file(self, path: str | Path, *, name: str | None = None, lang: str = "") -> DictionaryInfo:
        src = Path(path)
        if not src.is_file():
            raise FileNotFoundError(f"No se encontró el archivo de diccionario: {src}")

        suffix = src.suffix.lower()
        norm_lang = lang.strip().lower()
        if suffix == ".json":
            raw_entries = _parse_json_entries(src, norm_lang)
        elif suffix in {".tsv", ".tab", ".txt"}:
            raw_entries = _parse_delimited_entries(src, norm_lang, force_tsv=True)
        elif suffix == ".csv":
            raw_entries = _parse_delimited_entries(src, norm_lang, force_tsv=False)
        else:
            raise ValueError(f"Extensión no soportada ({suffix}). Usa .json, .csv o .tsv.")

        rows_to_insert: list[tuple[str, str, str, str, str, str]] = []
        for term, defn, pos, entry_lang, ex in raw_entries:
            norm = normalize_term(term)
            if not norm or not defn.strip():
                continue
            rows_to_insert.append(
                (term.strip(), norm, defn.strip(), pos.strip(), (entry_lang or norm_lang).strip().lower(), ex.strip())
            )

        if not rows_to_insert:
            raise ValueError(f"No se encontraron entradas válidas en {src.name}.")

        dict_name = (name or src.stem).strip() or src.stem
        now = _utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO dictionaries (name, lang, source_path, entries_count, imported_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (dict_name, norm_lang, str(src.resolve()), len(rows_to_insert), now),
            )
            dict_id = int(cur.lastrowid)
            conn.executemany(
                """
                INSERT INTO entries (dictionary_id, term, normalized, definition, pos, lang, examples)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [(dict_id, *r) for r in rows_to_insert],
            )
        return DictionaryInfo(
            id=dict_id, name=dict_name, lang=norm_lang,
            source_path=str(src.resolve()), entries_count=len(rows_to_insert), imported_at=now,
        )

    def list_dictionaries(self) -> list[DictionaryInfo]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, lang, source_path, entries_count, imported_at FROM dictionaries ORDER BY id"
            ).fetchall()
        return [DictionaryInfo(**dict(r)) for r in rows]

    def delete_dictionary(self, dictionary_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM dictionaries WHERE id = ?", (dictionary_id,))
            return cur.rowcount > 0

    def total_entries(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM entries").fetchone()
            return int(row[0]) if row else 0

    def lookup(
        self, query: str, *, lang: str | None = None, limit: int = 10,
        record_history: bool = False, book_path: str = "",
    ) -> list[DictionaryEntry]:
        cleaned = clean_selected_term(query)
        norm = normalize_term(cleaned)
        if not norm:
            return []
        norm_lang = (lang or "").strip().lower()
        lim = max(1, int(limit))

        results: list[DictionaryEntry] = []
        seen_ids: set[int] = set()

        def _row_to_entry(row: sqlite3.Row, match_type: str) -> DictionaryEntry:
            return DictionaryEntry(
                id=int(row["id"]), dictionary_id=int(row["dictionary_id"]),
                dictionary_name=str(row["dictionary_name"]), term=str(row["term"]),
                definition=str(row["definition"]), pos=str(row["pos"]),
                lang=str(row["lang"]), examples=str(row["examples"]), match_type=match_type,
            )

        base_sql = (
            "SELECT e.id, e.dictionary_id, d.name AS dictionary_name, "
            "e.term, e.definition, e.pos, e.lang, e.examples "
            "FROM entries e JOIN dictionaries d ON d.id = e.dictionary_id "
        )
        lang_clause = " AND e.lang = ?" if norm_lang else ""
        lang_params: tuple = (norm_lang,) if norm_lang else ()

        with self._connect() as conn:
            rows = conn.execute(
                base_sql + f"WHERE e.normalized = ?{lang_clause} ORDER BY e.id LIMIT ?",
                (norm, *lang_params, lim),
            ).fetchall()
            for r in rows:
                eid = int(r["id"])
                if eid not in seen_ids:
                    seen_ids.add(eid)
                    results.append(_row_to_entry(r, "exact"))

            if not results:
                for cand in _candidate_lemmas(norm):
                    rows = conn.execute(
                        base_sql + f"WHERE e.normalized = ?{lang_clause} ORDER BY e.id LIMIT ?",
                        (cand, *lang_params, lim - len(results)),
                    ).fetchall()
                    for r in rows:
                        eid = int(r["id"])
                        if eid not in seen_ids:
                            seen_ids.add(eid)
                            results.append(_row_to_entry(r, "lemma"))
                    if len(results) >= lim:
                        break

            if len(results) < lim and len(norm) >= 2:
                esc = norm.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                rows = conn.execute(
                    base_sql + f"WHERE e.normalized LIKE ? ESCAPE '\\'{lang_clause} ORDER BY LENGTH(e.normalized), e.id LIMIT ?",
                    (esc, *lang_params, lim),
                ).fetchall()
                for r in rows:
                    eid = int(r["id"])
                    if eid not in seen_ids:
                        seen_ids.add(eid)
                        results.append(_row_to_entry(r, "prefix"))
                        if len(results) >= lim:
                            break

            if not results and self._fts_enabled:
                tokens = _TOKEN_RE.findall(norm)
                if tokens:
                    fts_q = " ".join(f'"{t}"*' for t in tokens[:5])
                    try:
                        rows = conn.execute(
                            base_sql
                            + "JOIN entries_fts ON entries_fts.rowid = e.id "
                            + f"WHERE entries_fts MATCH ?{lang_clause} ORDER BY bm25(entries_fts) LIMIT ?",
                            (fts_q, *lang_params, lim),
                        ).fetchall()
                        for r in rows:
                            eid = int(r["id"])
                            if eid not in seen_ids:
                                seen_ids.add(eid)
                                results.append(_row_to_entry(r, "fts"))
                    except sqlite3.OperationalError:
                        pass

            if record_history:
                now = _utc_now_iso()
                conn.execute(
                    """
                    INSERT INTO lookups (normalized, term, lang, book_path, count, last_looked_up, saved)
                    VALUES (?, ?, ?, ?, 1, ?, 0)
                    ON CONFLICT(normalized) DO UPDATE SET
                        term = excluded.term,
                        lang = CASE WHEN excluded.lang != '' THEN excluded.lang ELSE lookups.lang END,
                        book_path = CASE WHEN excluded.book_path != '' THEN excluded.book_path ELSE lookups.book_path END,
                        count = lookups.count + 1,
                        last_looked_up = excluded.last_looked_up
                    """,
                    (norm, cleaned, norm_lang, book_path, now),
                )

        return results

    def set_saved(self, term: str, saved: bool = True, *, lang: str = "", book_path: str = "") -> bool:
        cleaned = clean_selected_term(term)
        norm = normalize_term(cleaned)
        if not norm:
            return False
        now = _utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO lookups (normalized, term, lang, book_path, count, last_looked_up, saved)
                VALUES (?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(normalized) DO UPDATE SET
                    saved = excluded.saved,
                    term = excluded.term,
                    last_looked_up = excluded.last_looked_up
                """,
                (norm, cleaned, lang.strip().lower(), book_path, now, 1 if saved else 0),
            )
        return True

    def list_history(self, *, saved_only: bool = False, limit: int = 50) -> list[LookupRecord]:
        sql = (
            "SELECT normalized, term, lang, book_path, count, last_looked_up, saved "
            "FROM lookups "
            + ("WHERE saved = 1 " if saved_only else "")
            + "ORDER BY last_looked_up DESC LIMIT ?"
        )
        with self._connect() as conn:
            rows = conn.execute(sql, (max(1, int(limit)),)).fetchall()
        return [
            LookupRecord(
                normalized=str(r["normalized"]), term=str(r["term"]),
                lang=str(r["lang"]), book_path=str(r["book_path"]),
                count=int(r["count"]), last_looked_up=str(r["last_looked_up"]),
                saved=bool(r["saved"]),
            )
            for r in rows
        ]
