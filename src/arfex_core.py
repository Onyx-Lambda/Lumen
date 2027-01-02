"""
Lógica pura de ArfeX: no depende de Qt ni de PyMuPDF, así que se puede probar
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

USER_AGENT = "ArfeX/1.0 (lector académico personal)"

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
    m = re.search(r"\d{4}", str(year or ""))
    y = m.group(0) if m else "nd"
    title_s = str(title or "")
    words = [w for w in re.findall(r"\w+", title_s) if len(w) > 3]
    first_word = ""
    for w in words + title_s.split():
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
        str(value or ""),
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
    title = str(title or "").strip()
    author = str(author or "").strip()
    year = str(year or "").strip()
    ident = str(identifier or "").strip()
    kind = identifier_kind(ident)
    doi = normalize_doi(ident) if kind == "doi" else ""
    isbn = normalize_isbn(ident) if kind == "isbn" else ""
    venue = str(venue or "").strip()

    if kind == "doi":
        entry_type = "article" if venue else "misc"
    elif kind == "isbn":
        entry_type = "book"
    else:
        entry_type = "misc"
    key = re.sub(r"[^a-zA-Z0-9:_-]", "", str(bibkey or "").strip()) or make_bibkey(author, year, title)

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


def render_bibtex(books) -> str:
    """Genera un archivo .bib completo reutilizando format_bibtex y deduplicando claves."""
    entries: list[str] = []
    used_keys: set[str] = set()
    for book in books:
        if hasattr(book, "get"):
            get = book.get
        else:
            keys = set(book.keys())
            get = lambda k, d=None, _b=book, _ks=keys: _b[k] if k in _ks else d  # noqa: E731
        title = str(get("title") or "").strip()
        author = str(get("author") or "").strip()
        year = str(get("year") or "").strip()
        identifier = str(get("identifier") or "").strip()
        venue = str(get("venue") or "").strip()
        raw_key = re.sub(r"[^a-zA-Z0-9:_-]", "", str(get("bibkey") or "").strip())
        base_key = raw_key or make_bibkey(author, year, title)
        key = base_key
        suffix = 2
        while key in used_keys:
            key = f"{base_key}_{suffix}"
            suffix += 1
        used_keys.add(key)
        entries.append(
            format_bibtex(
                title=title,
                author=author,
                year=year,
                identifier=identifier,
                bibkey=key,
                venue=venue,
            )
        )
    return "\n\n".join(entries) + ("\n" if entries else "")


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


def due_status(due_ts: float, today: date | None = None) -> str:
    """Clasifica una fecha límite: 'overdue', 'today', 'upcoming' o ''."""
    d = days_until(due_ts, today=today)
    if d is None:
        return ""
    if d < 0:
        return "overdue"
    if d == 0:
        return "today"
    return "upcoming"


def due_label(due_ts: float, today: date | None = None, *, compact: bool = False) -> str:
    """Etiqueta relativa legible en español para una fecha límite."""
    d = days_until(due_ts, today=today)
    if d is None:
        return ""
    if d < 0:
        n = -d
        if n == 1:
            return "Venció ayer"
        return f"Venció {n}d" if compact else f"Venció hace {n} días"
    if d == 0:
        return "Vence hoy"
    if d == 1:
        return "Mañana" if compact else "Vence mañana"
    return f"En {d}d" if compact else f"Vence en {d} días"


def pending_sort_key(due_ts: float, title: str = "", today: date | None = None) -> tuple[int, int, str]:
    """Ordena pendientes por urgencia: vencidas, hoy, próximas y al final sin fecha."""
    d = days_until(due_ts, today=today)
    key_title = (title or "").lower()
    if d is None:
        return (3, 0, key_title)
    if d < 0:
        return (0, d, key_title)
    if d == 0:
        return (1, 0, key_title)
    return (2, d, key_title)


def summarize_pending(rows, today: date | None = None) -> dict[str, int]:
    """Cuenta tareas pendientes por urgencia (solo filas con task_desc y no task_done)."""
    counts = {"total": 0, "overdue": 0, "due_today": 0, "upcoming": 0, "no_date": 0}
    ref = today or date.today()
    for r in rows:
        if not r["task_desc"] or r["task_done"]:
            continue
        counts["total"] += 1
        st = due_status(r["due_date"], today=ref)
        if st == "overdue":
            counts["overdue"] += 1
        elif st == "today":
            counts["due_today"] += 1
        elif st == "upcoming":
            counts["upcoming"] += 1
        else:
            counts["no_date"] += 1
    return counts
# ─────────────────────── Utilidades LaTeX y parser .bib ────────────────────
_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_ESC_RE = re.compile(r"[\\&%$#_{}~^]")


def escape_latex(text: str) -> str:
    """Escapa caracteres especiales de LaTeX en una sola pasada."""
    return _LATEX_ESC_RE.sub(lambda m: _LATEX_ESCAPES[m.group(0)], text or "")


def _render_text_preserving_math(text: str) -> str:
    """Escapa texto normal y deja intactas las fórmulas $...$ y $$...$$."""
    out: list[str] = []
    for kind, content in split_math(text or ""):
        if kind == "text":
            out.append(escape_latex(content.replace("\\$", "$")))
        elif kind == "block":
            out.append(f"\n\\[\n{content.strip()}\n\\]\n")
        else:
            out.append(f"${content}$")
    return "".join(out)


def format_annotation_latex(
    text: str,
    note: str = "",
    page: int | None = None,
    bibkey: str = "",
) -> str:
    """Fragmento LaTeX de una anotación, listo para copiar o insertar en el editor."""
    key = (bibkey or "").strip()
    if key and page is not None:
        cite = f" \\cite[p.~{page}]{{{key}}}"
    elif key:
        cite = f" \\cite{{{key}}}"
    elif page is not None:
        cite = f" (p.~{page})"
    else:
        cite = ""

    parts: list[str] = []
    quote = (text or "").strip()
    if quote:
        parts.append("\\begin{quote}")
        parts.append(f"{escape_latex(quote)}{cite}")
        parts.append("\\end{quote}")
    elif cite:
        parts.append(cite.strip())

    note_clean = (note or "").strip()
    if note_clean:
        parts.append(f"\\textbf{{Nota:}} {_render_text_preserving_math(note_clean)}")
    return "\n".join(parts) + "\n"


def build_annotations_latex(
    title: str,
    author: str,
    year: str,
    bibkey: str,
    items: list[dict],
) -> str:
    """Genera un documento .tex compilable con las anotaciones de un libro.

    Compatible con pdflatex, xelatex y lualatex sin requerir paquetes de idioma extra.
    """
    kind_names = {"highlight": "Resaltado", "underline": "Subrayado", "strike": "Tachado"}
    lines = [
        r"\documentclass[11pt,a4paper]{article}",
        r"\usepackage{iftex}",
        r"\ifPDFTeX",
        r"  \usepackage[T1]{fontenc}",
        r"  \usepackage[utf8]{inputenc}",
        r"\else",
        r"  \usepackage{fontspec}",
        r"\fi",
        r"\usepackage{amsmath,amssymb,xcolor}",
        r"\usepackage[margin=2.2cm]{geometry}",
        r"\usepackage[hidelinks]{hyperref}",
        "",
        f"\\title{{{escape_latex(title or 'Anotaciones')}}}",
        f"\\author{{{escape_latex(author or '')}}}",
        f"\\date{{{escape_latex(year or '')}}}",
        "",
        r"\begin{document}",
        r"\maketitle",
        "",
    ]
    if bibkey:
        lines.append(f"\\noindent\\textbf{{Clave BibTeX:}} \\texttt{{{escape_latex(bibkey)}}}")
        lines.append("")
    lines.append(r"\section*{Anotaciones}")
    lines.append("")

    for item in items:
        pg = item.get("page")
        k_lbl = kind_names.get(item.get("kind", ""), item.get("kind", "Anotación"))
        meta = f"p.~{pg} --- {escape_latex(k_lbl)}" if pg is not None else escape_latex(k_lbl)
        lines.append(f"\\subsection*{{{meta}}}")
        snippet = format_annotation_latex(
            item.get("text", ""),
            item.get("note", ""),
            page=pg,
            bibkey=bibkey,
        ).rstrip("\n")
        if snippet:
            lines.append(snippet)
        lines.append("")

    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


def _parse_bib_fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    i, n = 0, len(body)
    while i < n:
        while i < n and body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        k_start = i
        while i < n and (body[i].isalnum() or body[i] in "_-:+"):
            i += 1
        key = body[k_start:i].strip().lower()
        while i < n and body[i] in " \t\r\n":
            i += 1
        if not key or i >= n or body[i] != "=":
            while i < n and body[i] != ",":
                i += 1
            continue
        i += 1
        while i < n and body[i] in " \t\r\n":
            i += 1
        if i >= n:
            break

        if body[i] == "{":
            depth = 1
            i += 1
            v_start = i
            while i < n and depth > 0:
                if body[i] == "{":
                    depth += 1
                elif body[i] == "}":
                    depth -= 1
                i += 1
            val = body[v_start:i - 1]
        elif body[i] == '"':
            i += 1
            v_start = i
            while i < n:
                if body[i] == '"' and body[i - 1] != "\\":
                    break
                i += 1
            val = body[v_start:i]
            if i < n:
                i += 1
        else:
            v_start = i
            while i < n and body[i] not in ",\r\n":
                i += 1
            val = body[v_start:i]

        clean = re.sub(r"\s+", " ", val).strip()
        if clean:
            fields[key] = clean
    return fields


def parse_bibtex_entries(text: str) -> list[dict]:
    """Extrae entradas BibTeX (@article, @book, etc.) desde el contenido de un .bib."""
    entries: list[dict] = []
    i, n = 0, len(text or "")
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        j = at + 1
        while j < n and text[j].isalpha():
            j += 1
        entry_type = text[at + 1:j].strip().lower()
        while j < n and text[j] in " \t\r\n":
            j += 1
        if not entry_type or j >= n or text[j] not in "{(":
            i = j
            continue
        open_ch = text[j]
        close_ch = "}" if open_ch == "{" else ")"
        depth = 1
        k = j + 1
        while k < n and depth > 0:
            if text[k] == open_ch:
                depth += 1
            elif text[k] == close_ch:
                depth -= 1
            k += 1
        inner = text[j + 1:k - 1] if depth == 0 else text[j + 1:]
        i = k

        if entry_type in ("comment", "preamble", "string"):
            continue
        comma = inner.find(",")
        if comma == -1:
            continue
        bibkey = inner[:comma].strip()
        fields = _parse_bib_fields(inner[comma + 1:])
        raw_ident = fields.get("doi") or fields.get("isbn") or ""
        ident = normalize_doi(raw_ident) or normalize_isbn(raw_ident) or raw_ident.strip()
        venue = fields.get("journal") or fields.get("publisher") or fields.get("booktitle") or ""
        year = extract_year(fields.get("year", "")) or fields.get("year", "")
        entries.append({
            "entry_type": entry_type,
            "bibkey": bibkey,
            "title": fields.get("title", "").replace("{", "").replace("}", "").strip(),
            "author": fields.get("author", "").strip(),
            "year": year,
            "venue": venue.strip(),
            "identifier": ident,
        })
    return entries
