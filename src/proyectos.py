"""Gestión pura de proyectos de escritura (tesis y artículos) para ArfeX.

No depende de Qt ni de PyMuPDF, por lo que se puede probar directamente con pytest.
"""
from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
import re
import tempfile
from typing import Any, Iterable, Mapping
import unicodedata

from arfex_core import format_bibtex

PROJECT_FILE = "arfex_project.json"
SCHEMA_VERSION = 1

SECTIONS_START_MARKER = "% >>> ARFEX_SECTIONS_START"
SECTIONS_END_MARKER = "% <<< ARFEX_SECTIONS_END"

TEMPLATES: dict[str, str] = {
    "tesis": "Tesis modular",
    "articulo": "Artículo académico (IMRyD)",
}

CITATION_STYLES: dict[str, str] = {
    "apa": "APA (autor-año)",
    "ieee": "IEEE (numérico)",
    "chicago": "Chicago (autor-año)",
}

ENGINES: tuple[str, ...] = ("xelatex", "pdflatex")
BIB_BACKENDS: tuple[str, ...] = ("bibtex", "biber")

PROJECT_SUBDIRS: tuple[str, ...] = (
    "secciones",
    "figuras",
    "tablas",
    "presentacion",
    "build",
)

_LATEX_ESCAPES: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "$": r"\$",
    "&": r"\&",
    "%": r"\%",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
_LATEX_ESCAPE_RE = re.compile("|".join(re.escape(k) for k in _LATEX_ESCAPES))
_BIB_HEADER_RE = re.compile(r"^(\s*@\w+\s*\{\s*)([^,\s]+)(\s*,)", re.MULTILINE)


def escape_latex(text: str) -> str:
    """Escapa caracteres especiales de LaTeX en una sola pasada."""
    if not text:
        return ""
    return _LATEX_ESCAPE_RE.sub(lambda m: _LATEX_ESCAPES[m.group(0)], str(text))


def slugify(text: str, fallback: str = "proyecto") -> str:
    """Convierte un título en un nombre seguro para carpetas o archivos."""
    norm = unicodedata.normalize("NFKD", text or "")
    ascii_text = norm.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "_", ascii_text).strip("_")
    return slug or fallback


def _field(row: Any, key: str, default: Any = "") -> Any:
    """Lee un campo tanto de dict/Mapping como de sqlite3.Row."""
    if isinstance(row, Mapping):
        val = row.get(key, default)
    else:
        try:
            val = row[key]
        except (KeyError, IndexError, TypeError):
            val = default
    return default if val is None else val


def _atomic_write_text(path: Path, content: str) -> None:
    """Escribe texto UTF-8 de forma atómica en el mismo directorio."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    tmp_path.replace(path)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def default_sections(template: str) -> list[dict[str, str]]:
    """Devuelve las secciones iniciales para la plantilla seleccionada."""
    if template == "tesis":
        return [
            {"file": "secciones/01_introduccion.tex", "title": "Introducción"},
            {"file": "secciones/02_marco_teorico.tex", "title": "Marco teórico"},
            {"file": "secciones/03_metodologia.tex", "title": "Metodología"},
            {"file": "secciones/04_resultados.tex", "title": "Resultados"},
            {"file": "secciones/05_conclusiones.tex", "title": "Conclusiones"},
            {"file": "secciones/06_anexos.tex", "title": "Anexos"},
        ]
    if template == "articulo":
        return [
            {"file": "secciones/01_introduccion.tex", "title": "Introducción"},
            {"file": "secciones/02_revision_literatura.tex", "title": "Revisión de literatura"},
            {"file": "secciones/03_metodologia.tex", "title": "Metodología"},
            {"file": "secciones/04_resultados.tex", "title": "Resultados"},
            {"file": "secciones/05_discusion.tex", "title": "Discusión"},
            {"file": "secciones/06_conclusiones.tex", "title": "Conclusiones"},
        ]
    raise ValueError(f"Plantilla desconocida: {template!r}. Opciones: {sorted(TEMPLATES)}")


def _render_section_stub(title: str, template: str) -> str:
    cmd = r"\chapter" if template == "tesis" else r"\section"
    safe_title = escape_latex(title)
    return (
        f"{cmd}{{{safe_title}}}\n"
        f"\\label{{sec:{slugify(title, 'seccion')}}}\n\n"
        f"% TODO: Redactar {title.lower()}.\n"
    )


def _render_sections_block(sections: Iterable[Mapping[str, str]], template: str) -> str:
    lines = [SECTIONS_START_MARKER]
    for sec in sections:
        rel_path = sec["file"].replace("\\", "/")
        if template == "tesis":
            lines.append(r"\clearpage")
        lines.append(f"\\input{{{rel_path}}}")
    lines.append(SECTIONS_END_MARKER)
    return "\n".join(lines)


def _bib_preamble_and_tail(citation_style: str, bib_backend: str) -> tuple[str, str]:
    if bib_backend == "biber":
        style_map = {"apa": "apa", "ieee": "ieee", "chicago": "authoryear"}
        bib_style = style_map[citation_style]
        pre = (
            f"\\usepackage[backend=biber,style={bib_style}]{{biblatex}}\n"
            r"\addbibresource{referencias.bib}"
        )
        tail = r"\printbibliography"
        return pre, tail

    # bibtex clásico (compatible con instalaciones básicas de TeX Live)
    if citation_style == "ieee":
        pre = r"\usepackage[numbers,sort&compress]{natbib}"
        tail = "\\bibliographystyle{ieeetr}\n\\bibliography{referencias}"
    elif citation_style == "chicago":
        pre = r"\usepackage[round,authoryear]{natbib}"
        tail = "\\bibliographystyle{plainnat}\n\\bibliography{referencias}"
    else:  # apa
        pre = r"\usepackage[round,authoryear]{natbib}"
        tail = "\\bibliographystyle{apalike}\n\\bibliography{referencias}"
    return pre, tail


def build_main_tex(project: Mapping[str, Any]) -> str:
    """Genera el contenido inicial de main.tex para un proyecto ArfeX."""
    template = str(project["template"])
    engine = str(project.get("engine", "pdflatex"))
    citation_style = str(project.get("citation_style", "apa"))
    bib_backend = str(project.get("bib_backend", "bibtex"))

    doc_class = (
        r"\documentclass[12pt,letterpaper]{report}"
        if template == "tesis"
        else r"\documentclass[11pt,letterpaper]{article}"
    )
    if engine == "xelatex":
        encoding_block = (
            "\\usepackage{fontspec}\n"
            "\\usepackage[spanish,es-tabla]{babel}"
        )
    else:
        encoding_block = (
            "\\usepackage[utf8]{inputenc}\n"
            "\\usepackage[T1]{fontenc}\n"
            "\\usepackage[spanish,es-tabla]{babel}"
        )

    bib_pre, bib_tail = _bib_preamble_and_tail(citation_style, bib_backend)
    title_tex = escape_latex(project.get("title", "Sin título"))
    author_tex = escape_latex(project.get("author", ""))
    inst_tex = escape_latex(project.get("institution", ""))
    date_tex = escape_latex(project.get("date_label") or date.today().isoformat())

    author_line = f"{author_tex} \\\\ {inst_tex}" if inst_tex else author_tex
    sections_block = _render_sections_block(project.get("sections", []), template)

    toc_block = (
        "\\tableofcontents\n\\listoffigures\n\\listoftables\n\n"
        if template == "tesis"
        else ""
    )

    return f"""{doc_class}
{encoding_block}
\\usepackage{{amsmath,amssymb,amsthm}}
\\usepackage{{graphicx}}
\\usepackage{{booktabs}}
\\usepackage{{geometry}}
\\geometry{{margin=2.5cm}}
\\usepackage{{hyperref}}
{bib_pre}

\\graphicspath{{{{figuras/}}}}

\\title{{{title_tex}}}
\\author{{{author_line}}}
\\date{{{date_tex}}}

\\begin{{document}}
\\maketitle

\\begin{{abstract}}
% TODO: Escribir resumen y palabras clave.
\\end{{abstract}}

{toc_block}{sections_block}

\\clearpage
{bib_tail}

\\end{{document}}
"""


def _validate_options(
    template: str,
    engine: str,
    citation_style: str,
    bib_backend: str,
) -> None:
    if template not in TEMPLATES:
        raise ValueError(f"Plantilla desconocida: {template!r}. Opciones: {sorted(TEMPLATES)}")
    if engine not in ENGINES:
        raise ValueError(f"Motor LaTeX desconocido: {engine!r}. Opciones: {ENGINES}")
    if citation_style not in CITATION_STYLES:
        raise ValueError(
            f"Estilo de cita desconocido: {citation_style!r}. Opciones: {sorted(CITATION_STYLES)}"
        )
    if bib_backend not in BIB_BACKENDS:
        raise ValueError(
            f"Backend bibliográfico desconocido: {bib_backend!r}. Opciones: {BIB_BACKENDS}"
        )


def create_project(
    target_dir: str | Path,
    title: str,
    template: str = "tesis",
    *,
    author: str = "",
    institution: str = "",
    engine: str = "pdflatex",
    citation_style: str = "apa",
    bib_backend: str = "bibtex",
    source_filter: Mapping[str, Any] | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Crea la estructura de carpetas y archivos base de un proyecto de escritura."""
    title_clean = (title or "").strip()
    if not title_clean:
        raise ValueError("El título del proyecto no puede estar vacío.")
    _validate_options(template, engine, citation_style, bib_backend)

    root = Path(target_dir).expanduser().resolve()
    manifest_path = root / PROJECT_FILE
    if manifest_path.exists() and not overwrite:
        raise FileExistsError(f"Ya existe un proyecto ArfeX en {manifest_path}")

    root.mkdir(parents=True, exist_ok=True)
    for sub in PROJECT_SUBDIRS:
        (root / sub).mkdir(exist_ok=True)

    sections = default_sections(template)
    now = _now_iso()
    project: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "title": title_clean,
        "slug": slugify(title_clean),
        "author": (author or "").strip(),
        "institution": (institution or "").strip(),
        "template": template,
        "engine": engine,
        "citation_style": citation_style,
        "bib_backend": bib_backend,
        "created": now,
        "updated": now,
        "source_filter": dict(source_filter) if source_filter else {"kind": "all", "value": None},
        "bibkeys": {},
        "sections": sections,
    }

    for sec in sections:
        sec_path = root / sec["file"]
        if overwrite or not sec_path.exists():
            _atomic_write_text(sec_path, _render_section_stub(sec["title"], template))

    bib_path = root / "referencias.bib"
    if overwrite or not bib_path.exists():
        _atomic_write_text(
            bib_path,
            "% Bibliografía gestionada por ArfeX.\n"
            "% Sincroniza desde la biblioteca para mantener claves estables.\n",
        )

    main_path = root / "main.tex"
    if overwrite or not main_path.exists():
        _atomic_write_text(main_path, build_main_tex(project))

    _atomic_write_text(manifest_path, json.dumps(project, ensure_ascii=False, indent=2) + "\n")
    return project


def load_project(project_dir: str | Path) -> dict[str, Any]:
    """Carga y valida mínimamente arfex_project.json desde la carpeta del proyecto."""
    manifest_path = Path(project_dir).expanduser().resolve() / PROJECT_FILE
    if not manifest_path.is_file():
        raise FileNotFoundError(f"No se encontró {PROJECT_FILE} en {manifest_path.parent}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "title" not in data or "template" not in data:
        raise ValueError(f"Manifiesto inválido en {manifest_path}")
    data.setdefault("schema_version", SCHEMA_VERSION)
    data.setdefault("engine", "pdflatex")
    data.setdefault("citation_style", "apa")
    data.setdefault("bib_backend", "bibtex")
    data.setdefault("source_filter", {"kind": "all", "value": None})
    data.setdefault("bibkeys", {})
    data.setdefault("sections", [])
    return data


def save_project(project_dir: str | Path, project: Mapping[str, Any]) -> Path:
    """Actualiza la marca de tiempo y guarda arfex_project.json de forma atómica."""
    root = Path(project_dir).expanduser().resolve()
    payload = dict(project)
    payload["updated"] = _now_iso()
    manifest_path = root / PROJECT_FILE
    _atomic_write_text(manifest_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return manifest_path


def _update_main_tex_sections(
    main_path: Path,
    sections: Iterable[Mapping[str, str]],
    template: str,
) -> bool:
    """Actualiza solo el bloque delimitado por marcadores en main.tex."""
    if not main_path.is_file():
        return False
    text = main_path.read_text(encoding="utf-8")
    i_start = text.find(SECTIONS_START_MARKER)
    i_end = text.find(SECTIONS_END_MARKER)
    if i_start == -1 or i_end == -1 or i_end < i_start:
        return False
    i_end += len(SECTIONS_END_MARKER)
    new_block = _render_sections_block(sections, template)
    updated = text[:i_start] + new_block + text[i_end:]
    _atomic_write_text(main_path, updated)
    return True


def add_section(
    project_dir: str | Path,
    title: str,
    *,
    slug: str | None = None,
    update_main: bool = True,
) -> dict[str, str]:
    r"""Agrega una sección numerada al proyecto y actualiza el bloque de \input en main.tex."""
    title_clean = (title or "").strip()
    if not title_clean:
        raise ValueError("El título de la sección no puede estar vacío.")

    root = Path(project_dir).expanduser().resolve()
    project = load_project(root)
    sections = list(project.get("sections", []))

    used_files = {s["file"] for s in sections}
    next_num = len(sections) + 1
    sec_slug = slugify(slug or title_clean, f"seccion_{next_num}")
    rel_file = f"secciones/{next_num:02d}_{sec_slug}.tex"
    while rel_file in used_files or (root / rel_file).exists():
        next_num += 1
        rel_file = f"secciones/{next_num:02d}_{sec_slug}.tex"

    entry = {"file": rel_file, "title": title_clean}
    _atomic_write_text(root / rel_file, _render_section_stub(title_clean, str(project["template"])))
    sections.append(entry)
    project["sections"] = sections
    save_project(root, project)

    if update_main:
        _update_main_tex_sections(root / "main.tex", sections, str(project["template"]))
    return entry


def _extract_bibkey(entry: str) -> str:
    m = _BIB_HEADER_RE.search(entry)
    return m.group(2).strip() if m else ""


def _replace_bibkey(entry: str, new_key: str) -> str:
    return _BIB_HEADER_RE.sub(lambda m: f"{m.group(1)}{new_key}{m.group(3)}", entry, count=1)


def _unique_key(base: str, used: set[str]) -> str:
    if base not in used:
        return base
    suffix_idx = 0
    while True:
        n = suffix_idx + 1
        letters = ""
        while n > 0:
            n, rem = divmod(n - 1, 26)
            letters = chr(ord("a") + rem) + letters
        candidate = f"{base}{letters}"
        if candidate not in used:
            return candidate
        suffix_idx += 1


def sync_bibliography(
    project_dir: str | Path,
    rows: Iterable[Mapping[str, Any] | Any],
) -> dict[str, Any]:
    r"""Genera referencias.bib reutilizando arfex_core.format_bibtex con claves estables.

    El mapeo ``ruta -> bibkey`` se guarda en arfex_project.json para que editar un título
    o año en la biblioteca no rompa las citas ``\cite{...}`` existentes.
    """
    root = Path(project_dir).expanduser().resolve()
    project = load_project(root)
    bibkeys: dict[str, str] = {str(k): str(v) for k, v in project.get("bibkeys", {}).items()}

    rows_list = list(rows)
    # Reservamos las claves históricas para que un documento nuevo que aparezca
    # antes en la lista (o tras cambiar el filtro) no secuestre una clave ya usada.
    used_keys: set[str] = {k for k in bibkeys.values() if k}
    claimed_keys: set[str] = set()
    seen_paths: set[str] = set()
    entries: list[str] = []
    preserved = 0
    created = 0

    for row in rows_list:
        doc_path = str(_field(row, "path", "")).strip()
        if doc_path and doc_path in seen_paths:
            continue
        if doc_path:
            seen_paths.add(doc_path)

        title = str(_field(row, "title", "")).strip()
        if not title:
            continue
        author = str(_field(row, "author", "")).strip()
        year = str(_field(row, "year", "")).strip()
        identifier = str(_field(row, "identifier", "")).strip()
        venue = str(_field(row, "venue", "")).strip()
        row_bibkey = str(_field(row, "bibkey", "")).strip()

        existing_key = bibkeys.get(doc_path, "") if doc_path else ""
        requested_key = existing_key or row_bibkey

        raw_entry = format_bibtex(
            title,
            author,
            year,
            identifier,
            requested_key,
            venue=venue,
        ).strip()
        emitted_key = _extract_bibkey(raw_entry) or slugify(f"{author}_{year}_{title}", "ref")

        if existing_key and emitted_key == existing_key and existing_key not in claimed_keys:
            final_key = existing_key
        else:
            final_key = _unique_key(emitted_key, used_keys | claimed_keys)
            if final_key != emitted_key:
                raw_entry = _replace_bibkey(raw_entry, final_key)

        claimed_keys.add(final_key)
        used_keys.add(final_key)
        entries.append(raw_entry)

        if doc_path:
            if doc_path in bibkeys and bibkeys[doc_path] == final_key:
                preserved += 1
            else:
                bibkeys[doc_path] = final_key
                created += 1

    header = (
        "% Bibliografía sincronizada automáticamente por ArfeX.\n"
        f"% Entradas: {len(entries)}\n\n"
    )
    body = "\n\n".join(entries) + ("\n" if entries else "")
    bib_path = root / "referencias.bib"
    _atomic_write_text(bib_path, header + body)

    project["bibkeys"] = bibkeys
    save_project(root, project)

    return {
        "written": len(entries),
        "preserved": preserved,
        "new": created,
        "bib_path": str(bib_path),
    }


def list_project_files(project_dir: str | Path) -> dict[str, list[Path]]:
    """Lista los archivos del proyecto agrupados por subcarpeta estándar."""
    root = Path(project_dir).expanduser().resolve()
    result: dict[str, list[Path]] = {}
    for sub in ("secciones", "figuras", "tablas", "presentacion"):
        folder = root / sub
        if folder.is_dir():
            result[sub] = sorted(p for p in folder.iterdir() if p.is_file())
        else:
            result[sub] = []
    return result


def discover_projects(root_dir: str | Path) -> list[Path]:
    """Encuentra carpetas de proyecto ArfeX dentro de un directorio base."""
    base = Path(root_dir).expanduser().resolve()
    if not base.is_dir():
        return []
    found: list[Path] = []
    if (base / PROJECT_FILE).is_file():
        found.append(base)
    for child in sorted(base.iterdir()):
        if child.is_dir() and (child / PROJECT_FILE).is_file():
            found.append(child)
    return found
