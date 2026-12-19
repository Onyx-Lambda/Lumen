"""
Lógica pura de Lumen: no depende de Qt ni de PyMuPDF, así que se puede probar
con pytest sin abrir ninguna ventana.

Contiene:
  · identificadores (DOI / ISBN con dígito de control) y su detección en texto
  · autores y entradas BibTeX
  · consulta de metadatos en línea (CrossRef, Google Books, OpenLibrary)
  · separación de texto y fórmulas ($...$ y $$...$$) en las notas
  · fechas límite de tareas
"""
from __future__ import annotations

import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

USER_AGENT = "Lumen/1.0 (lector académico personal)"

# ───────────────────────────── Identificadores ─────────────────────────────
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
# Permite () y <> dentro del candidato (p. ej. DOIs antiguos SICI/Wiley) y luego
# recorta etiquetas HTML de cierre y delimitadores finales desbalanceados.
DOI_FIND_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"'\]]+)", re.IGNORECASE)
ISBN_SHAPE_RE = re.compile(r"^(?:97[89])?\d{9}[\dX]$")
ISBN_FIND_RE = re.compile(
    r"(?:ISBN(?:-1[03])?[:\s]*)?((?:97[89][-\s]?)?\d{1,5}[-\s]?\d{1,7}[-\s]?\d{1,7}[-\s]?[\dXx])"
)
YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")


def _isbn_digits(raw: str) -> str:
    return re.sub(r"[-\s]", "", raw or "").upper()


def isbn_has_isbn_shape(raw: str) -> bool:
    """¿Tiene la forma de un ISBN (10 o 13 dígitos)? No comprueba el dígito de control."""
    return bool(ISBN_SHAPE_RE.match(_isbn_digits(raw)))


def isbn_is_valid(raw: str) -> bool:
    """Valida forma y dígito de control (ISBN-10: módulo 11; ISBN-13: módulo 10)."""
    d = _isbn_digits(raw)
    if re.fullmatch(r"\d{9}[\dX]", d):
        return sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(d)) % 11 == 0
    if re.fullmatch(r"97[89]\d{10}", d):
        return sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(d)) % 10 == 0
    return False


def normalize_isbn(raw: str) -> str:
    """ISBN sin guiones ni espacios si es válido; cadena vacía si no lo es."""
    d = _isbn_digits(raw)
    return d if isbn_is_valid(d) else ""


def normalize_doi(raw: str) -> str:
    """Acepta '10.xxxx/...', 'doi:10.xxxx/...' o una URL de doi.org y devuelve el DOI limpio."""
    s = (raw or "").strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.IGNORECASE)
    return s if DOI_RE.match(s) else ""


def identifier_kind(raw: str) -> str:
    """'doi', 'isbn' (válido) o '' si no es ninguno de los dos."""
    if normalize_doi(raw):
        return "doi"
    if normalize_isbn(raw):
        return "isbn"
    return ""


def _trim_doi_candidate(raw: str) -> str:
    doi = re.split(r"</", raw, maxsplit=1)[0].rstrip(".,;:")
    while doi:
        if doi.endswith(")") and doi.count(")") > doi.count("("):
            doi = doi[:-1].rstrip(".,;:")
        elif doi.endswith(">") and doi.count(">") > doi.count("<"):
            doi = doi[:-1].rstrip(".,;:")
        elif doi.endswith("}") and doi.count("}") > doi.count("{"):
            doi = doi[:-1].rstrip(".,;:")
        else:
            break
    return doi


def find_identifier_in_text(text: str) -> str:
    """Primer DOI, o si no hay, primer ISBN *con dígito de control válido* del texto.
    Así un teléfono, un folio o un año no se confunden con un ISBN."""
    for m in DOI_FIND_RE.finditer(text or ""):
        doi = _trim_doi_candidate(m.group(1))
        if DOI_RE.match(doi):
            return doi
    for m in ISBN_FIND_RE.finditer(text or ""):
        isbn = normalize_isbn(m.group(1))
        if isbn:
            return isbn
    return ""


# ───────────────────────────────── Autores ─────────────────────────────────
def _looks_like_given_family_list(text: str) -> bool:
    """'Paul Krugman, Maurice Obstfeld' → True (lista de 'Nombre Apellido').
    'Krugman, Paul' o 'John Smith, Jr.' → False (formato 'Apellido, Nombre')."""
    chunks = [c.strip() for c in text.split(",") if c.strip()]
    return len(chunks) >= 2 and all(len(c.split()) >= 2 for c in chunks)


def split_authors(text: str) -> list[str]:
    """Separa autores por ' and ', ';' o saltos de línea. Las bibliotecas creadas con
    versiones anteriores guardaban 'Nombre Apellido, Nombre Apellido': también se entiende."""
    t = (text or "").strip()
    if not t:
        return []
    parts = [p.strip() for p in re.split(r"\s+and\s+|\s*;\s*|\s*\n\s*", t) if p.strip()]
    if len(parts) == 1 and _looks_like_given_family_list(parts[0]):
        parts = [p.strip() for p in parts[0].split(",") if p.strip()]
    return parts


def authors_to_bibtex(text: str) -> str:
    """Autores en el formato que exige BibTeX: separados por ' and '."""
    return " and ".join(split_authors(text))


def first_author_surname(text: str) -> str:
    authors = split_authors(text)
    if not authors:
        return ""
    first = authors[0]
    if "," in first:                       # 'Apellido, Nombre'
        before, after = first.split(",", 1)
        left = before.strip().split()
        if left:
            return left[-1]
        right = after.strip().split()
        return right[-1] if right else ""
    parts = first.split()                  # 'Nombre Apellido'
    return parts[-1] if parts else ""


# ───────────────────────────────── BibTeX ──────────────────────────────────
def slug_ascii(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9]+", "", norm).lower()


def make_bibkey(author: str, year: str, title: str) -> str:
    """Clave BibTeX limpia tipo apellido2024palabra."""
    surname = slug_ascii(first_author_surname(author)) or "anon"
    m = re.search(r"\d{4}", year or "")
    y = m.group(0) if m else "nd"
    words = [w for w in re.findall(r"\w+", title or "") if len(w) > 3]
    first_word = ""
    for w in words + (title or "").split():
        slug = slug_ascii(w)
        if slug:
            first_word = slug
            break
    return f"{surname}{y}{first_word or 'doc'}"


def _braces_balanced(value: str) -> bool:
    depth = 0
    for ch in value:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def bibtex_escape(value: str) -> str:
    """Protege los caracteres que rompen BibTeX/LaTeX dentro de un campo (& % #) y
    elimina llaves desbalanceadas o invertidas. Respeta lo ya escapado (\\&), pero
    sí escapa un carácter precedido de una barra invertida literal (\\\\&)."""
    v = re.sub(
        r"(\\*)(?P<ch>[&%#])",
        lambda m: m.group(0) if len(m.group(1)) % 2 == 1 else f"{m.group(1)}\\{m.group('ch')}",
        value or "",
    )
    if not _braces_balanced(v):
        v = v.replace("{", "").replace("}", "")
    return v.strip()


def format_bibtex(title: str, author: str, year: str = "", identifier: str = "",
                  bibkey: str = "", venue: str = "") -> str:
    """Entrada BibTeX lista para pegar en un .bib / Overleaf.

    · DOI + revista  → @article con journal      · DOI sin revista → @misc con doi
    · ISBN           → @book (publisher si hay)  · otro caso        → @misc
    """
    ident = (identifier or "").strip()
    kind = identifier_kind(ident)
    doi = normalize_doi(ident) if kind == "doi" else ""
    isbn = normalize_isbn(ident) if kind == "isbn" else ""
    venue = (venue or "").strip()

    if kind == "doi":
        entry_type = "article" if venue else "misc"
    elif kind == "isbn":
        entry_type = "book"
    else:
        entry_type = "misc"
    key = (bibkey or "").strip() or make_bibkey(author, year, title)

    lines = [f"@{entry_type}{{{key},"]
    if title:
        lines.append(f"  title     = {{{bibtex_escape(title)}}},")
    if author:
        lines.append(f"  author    = {{{bibtex_escape(authors_to_bibtex(author))}}},")
    if year:
        lines.append(f"  year      = {{{bibtex_escape(year)}}},")
    if venue and entry_type == "article":
        lines.append(f"  journal   = {{{bibtex_escape(venue)}}},")
    elif venue and entry_type == "book":
        lines.append(f"  publisher = {{{bibtex_escape(venue)}}},")
    if doi:
        lines.append(f"  doi       = {{{doi}}},")
    if isbn:
        lines.append(f"  isbn      = {{{isbn}}},")
    lines.append("}")
    return "\n".join(lines)


# ─────────────────────────── Metadatos en línea ────────────────────────────
def http_json(url: str, timeout: float = 6.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def extract_year(raw: str) -> str:
    m = YEAR_RE.search(raw or "")
    return m.group(1) if m else ""


def _google_books_meta(info: dict) -> dict:
    links = info.get("imageLinks") or {}
    cover = (links.get("thumbnail") or links.get("smallThumbnail") or "").replace("http://", "https://")
    return {
        "title": info.get("title", ""),
        "author": " and ".join(info.get("authors", [])),
        "year": extract_year(info.get("publishedDate", "")),
        "cover_url": cover,
        "venue": info.get("publisher", "") or "",
    }


def _http_err_msg(service: str, code: int) -> str:
    if code == 429:
        return f"{service} limitó temporalmente las consultas (HTTP 429). Intenta más tarde."
    return f"{service} respondió con un error (HTTP {code})."


def fetch_metadata_online(identifier: str, get_json=http_json) -> dict:
    """Busca título, autor(es), año, editorial/revista y portada por ISBN, DOI o texto libre.

    Fuentes: CrossRef (DOI), Google Books (ISBN / texto libre) y OpenLibrary (respaldo ISBN).
    Los autores se devuelven separados por ' and ' (formato BibTeX).
    Lanza ValueError con un mensaje legible si no hay resultados o falla la red.
    `get_json` es inyectable para poder probarlo sin internet."""
    ident = (identifier or "").strip()
    if not ident:
        raise ValueError("No se dio ningún ISBN o DOI.")

    try:
        # 1. DOI -> CrossRef
        doi = normalize_doi(ident)
        if doi:
            try:
                data = get_json("https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/"))
            except urllib.error.HTTPError as ex:
                if ex.code == 404:
                    raise ValueError("CrossRef no conoce ese DOI.") from ex
                raise ValueError(_http_err_msg("CrossRef", ex.code)) from ex
            msg = data["message"]
            title = (msg.get("title") or [""])[0]
            if not title:
                raise ValueError("CrossRef no devolvió un título para ese DOI.")
            authors = [
                f"{a.get('given', '')} {a.get('family', '')}".strip()
                or (a.get("name") or "").strip()
                for a in (msg.get("author") or [])
            ]
            year = ""
            for key in ("published-print", "published-online", "issued", "created"):
                parts = (msg.get(key) or {}).get("date-parts") or []
                if parts and parts[0]:
                    year = str(parts[0][0])
                    break
            venue = (msg.get("container-title") or [""])[0] or msg.get("publisher", "") or ""
            return {"title": title, "author": " and ".join(a for a in authors if a),
                    "year": year, "cover_url": "", "venue": venue}

        # 2. ISBN -> Google Books, con respaldo en OpenLibrary (incluso ante errores HTTP/red)
        if isbn_has_isbn_shape(ident):
            if not isbn_is_valid(ident):
                raise ValueError("Ese ISBN no es válido (el dígito de control no coincide). "
                                 "Revisa si hay un error al escribirlo.")
            isbn = normalize_isbn(ident)
            gb_error: Exception | None = None
            try:
                data = get_json(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{isbn}")
                items = data.get("items") or []
                if items:
                    return _google_books_meta(items[0]["volumeInfo"])
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError,
                    KeyError, IndexError, json.JSONDecodeError) as ex:
                gb_error = ex

            ol_key = f"ISBN:{isbn}"
            try:
                ol = get_json(f"https://openlibrary.org/api/books?bibkeys={ol_key}&format=json&jscmd=data")
            except urllib.error.HTTPError as ex:
                raise ValueError(_http_err_msg("OpenLibrary", ex.code)) from ex
            if ol_key in ol:
                info = ol[ol_key]
                title = info.get("title", "")
                if title:
                    cover = (info.get("cover") or {}).get("large") or (info.get("cover") or {}).get("medium") or ""
                    return {
                        "title": title,
                        "author": " and ".join(a.get("name", "") for a in info.get("authors", [])),
                        "year": extract_year(info.get("publish_date", "")),
                        "cover_url": cover,
                        "venue": ", ".join(p.get("name", "") for p in info.get("publishers", [])),
                    }
            if isinstance(gb_error, urllib.error.HTTPError):
                raise ValueError(_http_err_msg("Google Books", gb_error.code)) from gb_error
            if isinstance(gb_error, (urllib.error.URLError, TimeoutError)):
                raise gb_error
            raise ValueError("Ni Google Books ni OpenLibrary encontraron ese ISBN.")

        # 3. Texto libre -> Google Books
        try:
            data = get_json("https://www.googleapis.com/books/v1/volumes?q=" + urllib.parse.quote(ident))
        except urllib.error.HTTPError as ex:
            raise ValueError(_http_err_msg("Google Books", ex.code)) from ex
        items = data.get("items") or []
        if not items:
            raise ValueError("No se encontraron resultados; prueba con el ISBN o DOI exactos.")
        return _google_books_meta(items[0]["volumeInfo"])
    except ValueError:
        raise
    except urllib.error.HTTPError as ex:
        raise ValueError(_http_err_msg("El servicio de metadatos", ex.code)) from ex
    except (urllib.error.URLError, TimeoutError) as ex:
        raise ValueError("No se pudo conectar a internet para buscar los metadatos.") from ex
    except (KeyError, IndexError, json.JSONDecodeError) as ex:
        raise ValueError("La respuesta del servicio no tuvo el formato esperado.") from ex


# ───────────────────────── Fórmulas dentro de las notas ────────────────────
LATEX_BLOCK_RE = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
# Regla tipo Pandoc: el $ de apertura no lleva espacio después, el de cierre no lleva
# espacio antes ni letra/dígito después. Así «cuesta $5 y el otro $10» NO es una fórmula,
# pero «$x_t$», «$E=mc^2$.» o «$\beta_1$,» sí.
LATEX_INLINE_RE = re.compile(r"(?<![\\$\w])\$(?=\S)([^$\n]+?)(?<=\S)\$(?![\w$])")


def _is_escaped(text: str, idx: int) -> bool:
    bs = 0
    j = idx - 1
    while j >= 0 and text[j] == "\\":
        bs += 1
        j -= 1
    return bs % 2 == 1


def _split_inline(chunk: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    for m in LATEX_INLINE_RE.finditer(chunk):
        if m.start() > pos:
            out.append(("text", chunk[pos:m.start()]))
        out.append(("inline", m.group(1)))
        pos = m.end()
    if pos < len(chunk):
        out.append(("text", chunk[pos:]))
    return out


def _iter_block_spans(text: str):
    pos, n = 0, len(text)
    while pos < n - 1:
        start = text.find("$$", pos)
        if start == -1:
            break
        if _is_escaped(text, start):
            pos = start + 2
            continue
        search_from = start + 2
        while True:
            end = text.find("$$", search_from)
            if end == -1:
                return
            if not _is_escaped(text, end) and end > start + 2:
                yield start, end + 2, text[start + 2:end]
                pos = end + 2
                break
            search_from = end + 2


def split_math(text: str) -> list[tuple[str, str]]:
    """Parte una nota en segmentos ('text' | 'inline' | 'block', contenido)."""
    text = text or ""
    out, pos = [], 0
    for s, e, inner in _iter_block_spans(text):
        out += _split_inline(text[pos:s])
        out.append(("block", inner))
        pos = e
    out += _split_inline(text[pos:])
    return out


# ──────────────────────────── Fechas límite de tareas ──────────────────────
def is_overdue(due_ts: float, today: date | None = None) -> bool:
    """Una tarea vence al terminar su día límite: con fecha de hoy NO está vencida."""
    if not due_ts:
        return False
    return date.fromtimestamp(due_ts) < (today or date.today())


def days_until(due_ts: float, today: date | None = None) -> int | None:
    if not due_ts:
        return None
    return (date.fromtimestamp(due_ts) - (today or date.today())).days
