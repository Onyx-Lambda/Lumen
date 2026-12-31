"""Extracción estructurada y reconstrucción editorial de PDF hacia LaTeX (.tex)."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
import math
import re
from pathlib import Path
from typing import Any

import text_to_tex as t2t

# Normalización previa (conserva \u00ad para que el reflow elimine guiones blandos).
_PDF_NORMALIZE_TABLE = str.maketrans({
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
    "\u00a0": " ",
    "\u2000": " ",
    "\u2001": " ",
    "\u2002": " ",
    "\u2003": " ",
    "\u2004": " ",
    "\u2005": " ",
    "\u2006": " ",
    "\u2007": " ",
    "\u2008": " ",
    "\u2009": " ",
    "\u200a": " ",
    "\u202f": " ",
    "\u205f": " ",
    "\u3000": " ",
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "–",
    "\u2015": "—",
    "\u200b": "",
    "\u200c": "",
    "\u200d": "",
    "\u2060": "",
    "\ufeff": "",
})

_CID_RE = re.compile(r"\(cid:\d+\)")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_NUM_TOKEN = "\x00NUM\x00"

_PAGE_NUM_RE = re.compile(
    r"^(?:[-–—•·|/\s]*)"
    r"(?:(?:p[áa]g(?:ina)?\.?|page|p\.?)\s*)?"
    r"(?:\d{1,5}|[ivxlcdm]{1,7})"
    r"(?:\s*(?:de|of|/)\s*\d{1,5})?"
    r"(?:[-–—•·|/\s]*)$",
    re.IGNORECASE,
)
_BULLET_RE = re.compile(r"^(?:[•◦▪▫▸▹●○■□‣⁃]|\*|-(?=\s+\S))\s+")
_ENUM_RE = re.compile(r"^(?:\(?(\d{1,2})[.)]|[a-zA-Z]\))\s+(?=\S)")
_HEADING_NUM_RE = re.compile(
    r"^\d{1,2}(?:\.\d{1,2}){0,3}\.?\s+(?=[A-Za-zÁÉÍÓÚÜÑáéíóúüñ¿¡\"«])"
)
_CAPTION_RE = re.compile(
    r"^(?:Figura|Fig\.|Figure|Tabla|Table|Cuadro|Gr[áa]fic[oa])\s+\d+",
    re.IGNORECASE,
)
_FOOTNOTE_START_RE = re.compile(r"^(?:\d{1,3}[\s.)]|[*†‡])")
_NUMBER_CELL_RE = re.compile(r"^[-+$€£%]?\d[\d.,\s]*%?$")

_BOLD_FONT_RE = re.compile(
    r"bold|black|heavy|demib|semib|extrab|ultrab|medi-?bold|[-_](?:bd|bx|b)$",
    re.IGNORECASE,
)
_ITALIC_FONT_RE = re.compile(
    r"italic|oblique|slanted|cursiv|[-_](?:it|ob|sl)$",
    re.IGNORECASE,
)
_MONO_FONT_RE = re.compile(
    r"mono|courier|consolas|menlo|inconsolata|fira[-_ ]?code|source[-_ ]?code|lmtt|cmtt|txtt",
    re.IGNORECASE,
)
_MATH_FONT_RE = re.compile(
    r"cmmi|cmsy|cmex|msam|msbm|eufr|eusm|eufm|latinmodernmath|"
    r"stix.*math|cambria[-_ ]?math|dejavu.*math|asana[-_ ]?math|"
    r"xits[-_ ]?math|texgyre.*math|libertinusmath|euclid(?:math|sym|extra)|"
    r"mt[-_ ]?extra|symbol|math(?:pi|ext|sym|it|cal|bb|rm)?",
    re.IGNORECASE,
)
_MATH_UNICODE_CHARS = frozenset(
    "∫∑∏√∞≤≥≠≈≡∈∉⊂⊆⊃⊇∪∩∀∃∂∇→←↔⇒⇔±×÷¬∧∨⊕⊗⊥∥∠△"
    "αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΥΦΨΩ"
)

# Símbolos seguros fuera de modo monoespaciado (compatibles con pdflatex y xelatex).
_UNICODE_TO_TEX: dict[str, str] = {
    "\u2026": r"\ldots{}",
    "\u2022": r"\textbullet{}",
    "\u00b0": r"\textdegree{}",
    "\u00d7": r"$\times$",
    "\u00f7": r"$\div$",
    "\u00b1": r"$\pm$",
    "\u2212": "$-$",
    "\u2264": r"$\leq$",
    "\u2265": r"$\geq$",
    "\u2260": r"$\neq$",
    "\u2248": r"$\approx$",
    "\u2192": r"$\rightarrow$",
    "\u2190": r"$\leftarrow$",
    "\u21d2": r"$\Rightarrow$",
    "\u2194": r"$\leftrightarrow$",
    "\u221e": r"$\infty$",
    "\u2013": "--",
    "\u2014": "---",
}
_UNICODE_TEX_RE = re.compile(
    "[" + "".join(re.escape(k) for k in _UNICODE_TO_TEX) + "]"
)


@dataclass(frozen=True)
class SpanStyle:
    bold: bool = False
    italic: bool = False
    mono: bool = False
    sup: bool = False


@dataclass
class TextSpan:
    text: str
    font: str = ""
    size: float = 10.0
    flags: int = 0
    is_math_font: bool = False

    @property
    def style(self) -> SpanStyle:
        if self.is_math_font:
            return SpanStyle()
        return classify_span_style(self.font, self.flags)


@dataclass
class TextLine:
    bbox: tuple[float, float, float, float]
    spans: list[TextSpan] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(s.text for s in self.spans)

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def dominant_size(self) -> float:
        weights: dict[float, int] = {}
        for sp in self.spans:
            n = len(sp.text.strip())
            if n:
                sz = round(sp.size * 2) / 2
                weights[sz] = weights.get(sz, 0) + n
        if not weights:
            return 0.0
        return max(weights.items(), key=lambda kv: (kv[1], kv[0]))[0]


@dataclass
class TextBlock:
    bbox: tuple[float, float, float, float]
    lines: list[TextLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(ln.text for ln in self.lines if ln.text.strip())

    @property
    def area(self) -> float:
        return max(0.0, self.bbox[2] - self.bbox[0]) * max(0.0, self.bbox[3] - self.bbox[1])


@dataclass
class TableBlock:
    bbox: tuple[float, float, float, float]
    rows: list[list[str]] = field(default_factory=list)


@dataclass
class ImageBlock:
    bbox: tuple[float, float, float, float]

    @property
    def width(self) -> float:
        return max(0.0, self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> float:
        return max(0.0, self.bbox[3] - self.bbox[1])

    @property
    def area(self) -> float:
        return self.width * self.height


@dataclass
class PageData:
    page_num: int
    width: float
    height: float
    text_blocks: list[TextBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)
    images: list[ImageBlock] = field(default_factory=list)


@dataclass(frozen=True)
class StyledRun:
    text: str
    style: SpanStyle = field(default_factory=SpanStyle)


@dataclass
class DocElement:
    kind: str  # heading | paragraph | bullet | enum | table | figure | math | footnote
    page_num: int
    runs: list[StyledRun] = field(default_factory=list)
    level: int = 0
    numbered: bool = True
    rows: list[list[str]] = field(default_factory=list)
    meta: str = ""
    raw_text: str = ""

    @property
    def plain_text(self) -> str:
        if self.runs:
            return "".join(r.text for r in self.runs)
        return self.raw_text


def normalize_pdf_text(text: str) -> str:
    """Normaliza ligaduras, guiones Unicode y espacios invisibles de PDFs."""
    if not text:
        return ""
    out = text.replace("\r\n", "\n").replace("\r", "\n")
    out = out.translate(_PDF_NORMALIZE_TABLE)
    out = _CTRL_RE.sub("", out)
    return out


def is_math_font(font_name: str) -> bool:
    return bool(font_name and _MATH_FONT_RE.search(font_name))


def classify_span_style(font_name: str, flags: int) -> SpanStyle:
    fl = font_name or ""
    bold = bool(flags & 16) or bool(_BOLD_FONT_RE.search(fl))
    italic = bool(flags & 2) or bool(_ITALIC_FONT_RE.search(fl))
    mono = bool(flags & 8) or bool(_MONO_FONT_RE.search(fl))
    sup = bool(flags & 1)
    return SpanStyle(bold=bold, italic=italic, mono=mono, sup=sup)


def escape_latex_pdf(text: str, *, in_mono: bool = False) -> str:
    """Escapa caracteres reservados de LaTeX y símbolos Unicode comunes."""
    if not text:
        return ""
    escaped = t2t.escapar_latex(text)
    if in_mono:
        return escaped.replace("\u2212", "-")
    return _UNICODE_TEX_RE.sub(lambda m: _UNICODE_TO_TEX[m.group(0)], escaped)


def _rect_overlap_area(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def _clean_table_rows(raw_rows: Sequence[Sequence[Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw in raw_rows:
        cleaned = [
            re.sub(r"\s+", " ", normalize_pdf_text(str(cell or "")).replace("\u00ad", "")).strip()
            for cell in raw
        ]
        if any(cleaned):
            rows.append(cleaned)
    if not rows:
        return []
    max_cols = max(len(r) for r in rows)
    padded = [r + [""] * (max_cols - len(r)) for r in rows]
    keep_cols = [c for c in range(max_cols) if any(r[c] for r in padded)]
    if len(keep_cols) < 2 or len(padded) < 2:
        return []
    compact = [[r[c] for c in keep_cols] for r in padded]
    total_cells = len(compact) * len(keep_cols)
    filled = sum(1 for r in compact for v in r if v)
    if total_cells == 0 or (filled / total_cells) < 0.25:
        return []
    return compact


def extract_pdf_structured(
    path: Path,
    *,
    password: str | None = None,
    page_from: int = 1,
    page_to: int = 0,
    detect_tables: bool = True,
    emit_cb: Callable[[int, int, str], Any] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> list[PageData] | None:
    """Extrae bloques tipográficos, tablas e imágenes con PyMuPDF."""
    import pymupdf  # noqa: PLC0415

    doc = pymupdf.open(str(path))
    try:
        if doc.needs_pass and (not password or not doc.authenticate(password)):
            raise ValueError("El PDF está protegido con contraseña.")
        total_doc = len(doc)
        if total_doc == 0:
            return []
        start_idx = max(0, (page_from or 1) - 1)
        end_idx = total_doc if not page_to or page_to <= 0 else min(total_doc, page_to)
        if start_idx >= total_doc or start_idx >= end_idx:
            raise ValueError(
                f"Rango de páginas inválido ({page_from}-{page_to or total_doc}) "
                f"para un documento de {total_doc} página(s)."
            )
        total = end_idx - start_idx
        pages: list[PageData] = []

        for offset, idx in enumerate(range(start_idx, end_idx), start=1):
            if cancel_cb and cancel_cb():
                return None
            page = doc.load_page(idx)
            rect = page.rect
            tables: list[TableBlock] = []
            if detect_tables and hasattr(page, "find_tables"):
                try:
                    finder = page.find_tables()
                    for tbl in getattr(finder, "tables", ()) or ():
                        raw_rows = tbl.extract()
                        cleaned = _clean_table_rows(raw_rows or ())
                        if cleaned and getattr(tbl, "bbox", None):
                            tb = tuple(float(v) for v in tbl.bbox[:4])
                            tables.append(TableBlock(bbox=tb, rows=cleaned))
                except Exception:
                    tables = []

            raw_dict = page.get_text("dict")
            text_blocks: list[TextBlock] = []
            images: list[ImageBlock] = []
            for blk in raw_dict.get("blocks", ()):
                btype = blk.get("type", 0)
                bbox_raw = blk.get("bbox", (0.0, 0.0, 0.0, 0.0))
                bbox = (float(bbox_raw[0]), float(bbox_raw[1]), float(bbox_raw[2]), float(bbox_raw[3]))
                if btype == 1:
                    img = ImageBlock(bbox=bbox)
                    if img.width >= 40.0 and img.height >= 32.0:
                        images.append(img)
                    continue
                if btype != 0:
                    continue
                lines: list[TextLine] = []
                for ln in blk.get("lines", ()):
                    lb = ln.get("bbox", bbox)
                    lbbox = (float(lb[0]), float(lb[1]), float(lb[2]), float(lb[3]))
                    spans: list[TextSpan] = []
                    for sp in ln.get("spans", ()):
                        txt = normalize_pdf_text(str(sp.get("text", "")))
                        if not txt:
                            continue
                        font = str(sp.get("font", ""))
                        spans.append(
                            TextSpan(
                                text=txt,
                                font=font,
                                size=float(sp.get("size", 10.0) or 10.0),
                                flags=int(sp.get("flags", 0) or 0),
                                is_math_font=is_math_font(font),
                            )
                        )
                    if spans and "".join(s.text for s in spans).strip():
                        lines.append(TextLine(bbox=lbbox, spans=spans))
                if lines:
                    text_blocks.append(TextBlock(bbox=bbox, lines=lines))

            pages.append(
                PageData(
                    page_num=idx + 1,
                    width=float(rect.width),
                    height=float(rect.height),
                    text_blocks=text_blocks,
                    tables=tables,
                    images=images,
                )
            )
            if emit_cb and (offset == 1 or offset == total or offset % 3 == 0):
                emit_cb(offset, total, f"Analizando página {offset}/{total}…")
        return pages
    finally:
        doc.close()


def analyze_pdf_quality(pages: Sequence[PageData]) -> dict[str, Any]:
    """Audita páginas escaneadas, híbridas y señales de codificación dañada."""
    scanned_pages: list[int] = []
    hybrid_pages: list[int] = []
    replacement_chars = 0
    cid_tokens = 0
    pua_chars = 0
    total_chars = 0
    figure_count = 0

    for page in pages:
        page_area = max(page.width * page.height, 1.0)
        page_text = "\n".join(b.text for b in page.text_blocks)
        non_ws = re.sub(r"\s+", "", page_text)
        n_chars = len(non_ws)
        total_chars += n_chars
        replacement_chars += page_text.count("\ufffd")
        cid_tokens += len(_CID_RE.findall(page_text))
        pua_chars += sum(1 for ch in non_ws if 0xE000 <= ord(ch) <= 0xF8FF)

        has_full_img = any((img.area / page_area) >= 0.55 for img in page.images)
        if has_full_img and n_chars < 40:
            scanned_pages.append(page.page_num)
        elif has_full_img and n_chars >= 40:
            hybrid_pages.append(page.page_num)
        figure_count += sum(1 for img in page.images if (img.area / page_area) < 0.70)

    bad_total = replacement_chars + cid_tokens + pua_chars
    bad_ratio = (bad_total / total_chars) if total_chars > 0 else 0.0
    encoding_warning = bad_total >= 5 and bad_ratio >= 0.01

    warnings: list[str] = []
    if scanned_pages:
        if len(scanned_pages) == len(pages):
            warnings.append(
                "No se encontró texto extraíble en las páginas seleccionadas. "
                "Si el PDF es escaneado, aplica OCR primero (Ctrl+Shift+O)."
            )
        else:
            sample = ", ".join(str(p) for p in scanned_pages[:8])
            extra = "…" if len(scanned_pages) > 8 else ""
            warnings.append(
                f"Se detectaron {len(scanned_pages)} página(s) posiblemente escaneadas "
                f"(págs. {sample}{extra}). Considera aplicar OCR (Ctrl+Shift+O)."
            )
    if encoding_warning:
        warnings.append(
            f"Posible codificación dañada en el PDF ({replacement_chars} '\ufffd', "
            f"{cid_tokens} '(cid:…)', {pua_chars} caracteres privados)."
        )

    return {
        "total_chars": total_chars,
        "scanned_pages": scanned_pages,
        "hybrid_pages": hybrid_pages,
        "replacement_chars": replacement_chars,
        "cid_tokens": cid_tokens,
        "pua_chars": pua_chars,
        "encoding_warning": encoding_warning,
        "figures_detected": figure_count,
        "warnings": warnings,
    }


def infer_body_font_size(pages: Sequence[PageData]) -> float:
    """Infiere el tamaño de cuerpo dominante ponderado por número de caracteres."""
    counts: Counter[float] = Counter()
    for page in pages:
        h = max(page.height, 1.0)
        for blk in page.text_blocks:
            if blk.bbox[3] <= h * 0.09 or blk.bbox[1] >= h * 0.91:
                continue
            for ln in blk.lines:
                for sp in ln.spans:
                    if sp.is_math_font:
                        continue
                    n = len(sp.text.strip())
                    if n >= 2 and 5.0 <= sp.size <= 36.0:
                        counts[round(sp.size * 2) / 2] += n
    if not counts:
        for page in pages:
            for blk in page.text_blocks:
                for ln in blk.lines:
                    for sp in ln.spans:
                        n = len(sp.text.strip())
                        if n and sp.size > 0:
                            counts[round(sp.size * 2) / 2] += n
    if not counts:
        return 10.0
    return counts.most_common(1)[0][0]


def _normalize_edge_sig(text: str) -> str:
    collapsed = re.sub(r"\s+", " ", text.strip()).lower()
    if not collapsed:
        return ""
    return re.sub(r"\d+", _NUM_TOKEN, collapsed)


def strip_geometric_edge_blocks(
    pages: Sequence[PageData],
    *,
    body_size: float,
    top_ratio: float = 0.115,
    bottom_ratio: float = 0.885,
    max_len: int = 160,
) -> tuple[list[PageData], list[tuple[int, str]]]:
    """Elimina números de página y encabezados/pies repetidos (incluyendo pares/impares)."""
    total = len(pages)
    even_total = sum(1 for p in pages if p.page_num % 2 == 0)
    odd_total = total - even_total

    all_counts: Counter[tuple[str, str]] = Counter()
    even_counts: Counter[tuple[str, str]] = Counter()
    odd_counts: Counter[tuple[str, str]] = Counter()

    def _edge_zone(page: PageData, blk: TextBlock) -> str | None:
        if len(blk.lines) > 2:
            return None
        txt = re.sub(r"\s+", " ", blk.text).strip()
        if not txt or len(txt) > max_len:
            return None
        max_sz = max((ln.dominant_size for ln in blk.lines), default=body_size)
        if page.height <= 0:
            return None
        if blk.bbox[3] <= page.height * top_ratio:
            if max_sz > body_size * 1.18:
                return None
            return "top"
        if blk.bbox[1] >= page.height * bottom_ratio:
            return "bottom"
        return None

    for page in pages:
        seen: set[tuple[str, str]] = set()
        for blk in page.text_blocks:
            zone = _edge_zone(page, blk)
            if not zone:
                continue
            sig = _normalize_edge_sig(blk.text)
            if sig:
                seen.add((zone, sig))
        for key in seen:
            all_counts[key] += 1
            if page.page_num % 2 == 0:
                even_counts[key] += 1
            else:
                odd_counts[key] += 1

    repeated: set[tuple[str, str]] = set()
    if total >= 4:
        need_all = max(3, math.ceil(total * 0.45))
        repeated.update(k for k, v in all_counts.items() if v >= need_all)
    if even_total >= 3:
        need_even = max(2, math.ceil(even_total * 0.6))
        repeated.update(k for k, v in even_counts.items() if v >= need_even)
    if odd_total >= 3:
        need_odd = max(2, math.ceil(odd_total * 0.6))
        repeated.update(k for k, v in odd_counts.items() if v >= need_odd)

    cleaned_pages: list[PageData] = []
    removed: list[tuple[int, str]] = []
    for page in pages:
        kept: list[TextBlock] = []
        for blk in page.text_blocks:
            zone = _edge_zone(page, blk)
            if zone:
                flat = re.sub(r"\s+", " ", blk.text).strip()
                sig = _normalize_edge_sig(flat)
                if _PAGE_NUM_RE.fullmatch(flat) or (zone, sig) in repeated:
                    removed.append((page.page_num, flat))
                    continue
            kept.append(blk)
        cleaned_pages.append(
            PageData(
                page_num=page.page_num,
                width=page.width,
                height=page.height,
                text_blocks=kept,
                tables=list(page.tables),
                images=list(page.images),
            )
        )
    return cleaned_pages, removed


def filter_blocks_overlapping_tables(
    blocks: Sequence[TextBlock],
    tables: Sequence[TableBlock],
    *,
    overlap_threshold: float = 0.45,
) -> list[TextBlock]:
    """Descarta bloques de texto ya capturados por una tabla."""
    if not tables:
        return list(blocks)
    kept: list[TextBlock] = []
    for blk in blocks:
        area = blk.area
        if area <= 0:
            continue
        inside_table = any(
            (_rect_overlap_area(blk.bbox, tbl.bbox) / area) >= overlap_threshold
            for tbl in tables
        )
        if not inside_table:
            kept.append(blk)
    return kept


def _interval_overlap_y(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    return max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def detect_two_column_gutter(
    items: Sequence[tuple[str, tuple[float, float, float, float], Any]],
    page_width: float,
    page_height: float,
) -> float | None:
    """Detecta un canal vertical de 2 columnas con solapamiento real izquierda/derecha."""
    if page_width <= 0 or len(items) < 4:
        return None
    tol = page_width * 0.015
    candidates: set[float] = {page_width * 0.5}
    text_boxes = [bbox for kind, bbox, _ in items if kind == "text"]
    if len(text_boxes) < 2:
        return None
    for step in range(40, 61, 2):
        candidates.add(page_width * (step / 100.0))
    for i in range(len(text_boxes)):
        for j in range(i + 1, len(text_boxes)):
            a, b = text_boxes[i], text_boxes[j]
            if a[2] < b[0]:
                mid = (a[2] + b[0]) * 0.5
                if page_width * 0.38 <= mid <= page_width * 0.62:
                    candidates.add(mid)
            elif b[2] < a[0]:
                mid = (b[2] + a[0]) * 0.5
                if page_width * 0.38 <= mid <= page_width * 0.62:
                    candidates.add(mid)

    best_gx: float | None = None
    best_score = -1.0
    min_overlap = max(48.0, page_height * 0.10)

    for gx in candidates:
        left: list[tuple[tuple[float, float, float, float], int]] = []
        right: list[tuple[tuple[float, float, float, float], int]] = []
        span_text = 0
        for kind, bbox, payload in items:
            if kind != "text":
                continue
            w = bbox[2] - bbox[0]
            chars = len(payload.text.strip())
            if w <= page_width * 0.52 and bbox[2] <= gx + tol:
                left.append((bbox, chars))
            elif w <= page_width * 0.52 and bbox[0] >= gx - tol:
                right.append((bbox, chars))
            else:
                span_text += 1

        if not left or not right or (len(left) + len(right)) < 4:
            continue
        left_chars = sum(c for _, c in left)
        right_chars = sum(c for _, c in right)
        if left_chars < 60 or right_chars < 60:
            continue
        overlap_y = sum(
            _interval_overlap_y(lb, rb) for lb, _ in left for rb, _ in right
        )
        if overlap_y < min_overlap:
            continue
        score = overlap_y - (span_text * 60.0)
        if score > best_score:
            best_score = score
            best_gx = gx
    return best_gx


def order_page_items(
    page: PageData,
    *,
    two_column: bool = True,
) -> tuple[list[tuple[str, tuple[float, float, float, float], Any]], bool]:
    """Devuelve bloques de texto, tablas y figuras en orden de lectura."""
    filtered_text = filter_blocks_overlapping_tables(page.text_blocks, page.tables)
    items: list[tuple[str, tuple[float, float, float, float], Any]] = []
    for tb in filtered_text:
        items.append(("text", tb.bbox, tb))
    for tbl in page.tables:
        items.append(("table", tbl.bbox, tbl))
    page_area = max(page.width * page.height, 1.0)
    for img in page.images:
        if (img.area / page_area) < 0.70:
            items.append(("figure", img.bbox, img))

    gx = detect_two_column_gutter(items, page.width, page.height) if two_column else None
    if gx is None:
        items.sort(key=lambda it: (round(it[1][1] / 4.0), it[1][0]))
        return items, False

    tol = page.width * 0.015
    left_items: list[tuple[str, tuple[float, float, float, float], Any]] = []
    right_items: list[tuple[str, tuple[float, float, float, float], Any]] = []
    span_items: list[tuple[str, tuple[float, float, float, float], Any]] = []
    for it in items:
        bbox = it[1]
        w = bbox[2] - bbox[0]
        if w <= page.width * 0.52 and bbox[2] <= gx + tol:
            left_items.append(it)
        elif w <= page.width * 0.52 and bbox[0] >= gx - tol:
            right_items.append(it)
        else:
            span_items.append(it)

    span_items.sort(key=lambda it: (it[1][1], it[1][0]))
    ordered: list[tuple[str, tuple[float, float, float, float], Any]] = []
    bands: list[list[tuple[str, tuple[float, float, float, float], Any]]] = [
        [] for _ in range(len(span_items) + 1)
    ]

    def _band_index(bbox: tuple[float, float, float, float]) -> int:
        yc = (bbox[1] + bbox[3]) * 0.5
        for idx, sp in enumerate(span_items):
            if yc < sp[1][1]:
                return idx
        return len(span_items)

    for it in left_items + right_items:
        bands[_band_index(it[1])].append(it)

    for idx, band in enumerate(bands):
        b_left = [it for it in band if it[1][2] <= gx + tol]
        b_right = [it for it in band if it[1][2] > gx + tol]
        b_left.sort(key=lambda it: (it[1][1], it[1][0]))
        b_right.sort(key=lambda it: (it[1][1], it[1][0]))
        ordered.extend(b_left)
        ordered.extend(b_right)
        if idx < len(span_items):
            ordered.append(span_items[idx])

    return ordered, True


def _line_math_stats(line: TextLine) -> tuple[int, int]:
    math_chars = 0
    total_chars = 0
    for sp in line.spans:
        for ch in sp.text:
            if ch.isspace():
                continue
            total_chars += 1
            if sp.is_math_font or ch in _MATH_UNICODE_CHARS:
                math_chars += 1
    return math_chars, total_chars


def _is_line_mostly_bold(line: TextLine) -> bool:
    alpha = 0
    bold = 0
    for sp in line.spans:
        st = sp.style
        for ch in sp.text:
            if ch.isalpha():
                alpha += 1
                if st.bold:
                    bold += 1
    return alpha >= 2 and (bold / alpha) >= 0.75


def _heading_level_for_line(
    line: TextLine,
    body_size: float,
) -> tuple[int, bool] | None:
    """Devuelve (nivel, numerado) si la línea parece título; None si es cuerpo."""
    txt = line.text.strip()
    if not txt or len(txt) > 160:
        return None
    if _BULLET_RE.match(txt) or _CAPTION_RE.match(txt):
        return None
    sz = line.dominant_size
    if sz <= 0:
        return None
    if sz >= body_size * 1.55:
        return (1, True)
    if sz >= body_size * 1.25:
        return (2, True)
    is_bold = _is_line_mostly_bold(line)
    if sz >= body_size * 1.08 and is_bold and len(txt) <= 130:
        return (3, True)
    if (
        body_size * 0.96 <= sz < body_size * 1.08
        and is_bold
        and len(txt) <= 85
        and len(txt.split()) <= 12
        and not txt.endswith((".", ",", ";", ":"))
        and not _ENUM_RE.match(txt)
    ):
        return (3, False)
    return None


def _runs_from_line(
    line: TextLine,
    *,
    strip_prefix_rx: re.Pattern[str] | None = None,
) -> list[StyledRun]:
    runs: list[StyledRun] = []
    if strip_prefix_rx is not None:
        full = line.text.lstrip()
        m = strip_prefix_rx.match(full)
        if m:
            lead_spaces = len(line.text) - len(full)
            strip_left = lead_spaces + len(m.group(0))
            for sp in line.spans:
                t = sp.text
                if strip_left > 0:
                    if len(t) <= strip_left:
                        strip_left -= len(t)
                        continue
                    t = t[strip_left:]
                    strip_left = 0
                if t:
                    runs.append(StyledRun(t, sp.style))
            return _merge_adjacent_runs(runs)
    for sp in line.spans:
        if sp.text:
            runs.append(StyledRun(sp.text, sp.style))
    return _merge_adjacent_runs(runs)


def _merge_adjacent_runs(runs: Sequence[StyledRun]) -> list[StyledRun]:
    merged: list[StyledRun] = []
    for r in runs:
        if not r.text:
            continue
        if merged and merged[-1].style == r.style:
            merged[-1] = StyledRun(merged[-1].text + r.text, r.style)
        else:
            merged.append(r)
    return merged


def _trim_runs(runs: Sequence[StyledRun]) -> list[StyledRun]:
    out = [StyledRun(r.text, r.style) for r in runs if r.text]
    while out and not out[0].text.lstrip():
        out.pop(0)
    if out:
        out[0] = StyledRun(out[0].text.lstrip(), out[0].style)
    while out and not out[-1].text.rstrip():
        out.pop()
    if out:
        out[-1] = StyledRun(out[-1].text.rstrip(), out[-1].style)
    return _merge_adjacent_runs(out)


def _join_run_lists(
    first: Sequence[StyledRun],
    second: Sequence[StyledRun],
    *,
    reflow: bool,
    preserve_hyphens: bool,
) -> list[StyledRun]:
    a = _trim_runs(first)
    b = _trim_runs(second)
    if not a:
        return b
    if not b:
        return a
    if not reflow:
        return _merge_adjacent_runs([*a, StyledRun("\n", SpanStyle()), *b])

    tail = a[-1].text
    head = b[0].text
    if tail.endswith("\u00ad"):
        a[-1] = StyledRun(tail[:-1], a[-1].style)
        return _merge_adjacent_runs([*a, *b])
    if (
        tail.endswith("-")
        and len(tail) > 1
        and tail[-2].isalpha()
        and not preserve_hyphens
        and head[:1].islower()
    ):
        a[-1] = StyledRun(tail[:-1], a[-1].style)
        return _merge_adjacent_runs([*a, *b])
    if tail.endswith("-") and len(tail) > 1 and tail[-2].isalpha():
        return _merge_adjacent_runs([*a, *b])
    return _merge_adjacent_runs([*a, StyledRun(" ", SpanStyle()), *b])


def _clean_soft_hyphens(runs: Sequence[StyledRun]) -> list[StyledRun]:
    return _merge_adjacent_runs([StyledRun(r.text.replace("\u00ad", ""), r.style) for r in runs])


def _segment_text_block(
    block: TextBlock,
    *,
    page_num: int,
    page_height: float,
    body_size: float,
    patron_header: re.Pattern[str] | None,
    detect_headings: bool,
    flag_math: bool,
    reflow: bool,
    preserve_hyphens: bool,
) -> tuple[list[DocElement], int]:
    """Segmenta un bloque de texto en títulos, listas, párrafos, notas al pie o math."""
    lines = sorted(block.lines, key=lambda ln: (ln.y0, ln.x0))
    header_hits = 0
    if patron_header is not None:
        kept_lines: list[TextLine] = []
        for ln in lines:
            if patron_header.search(ln.text.strip()):
                header_hits += 1
            else:
                kept_lines.append(ln)
        lines = kept_lines
    if not lines:
        return [], header_hits

    if flag_math:
        m_chars = 0
        t_chars = 0
        for ln in lines:
            mc, tc = _line_math_stats(ln)
            m_chars += mc
            t_chars += tc
        if t_chars >= 4 and (m_chars / t_chars) >= 0.35:
            raw = "\n".join(ln.text.rstrip() for ln in lines)
            return [DocElement(kind="math", page_num=page_num, raw_text=raw)], header_hits

    median_sz = sorted(ln.dominant_size for ln in lines)[len(lines) // 2]
    first_txt = lines[0].text.strip()
    starts_with_sup = bool(lines[0].spans and (lines[0].spans[0].flags & 1))
    is_footnote_zone = (
        page_height > 0
        and block.bbox[1] >= page_height * 0.72
        and median_sz <= body_size * 0.88
        and (bool(_FOOTNOTE_START_RE.match(first_txt)) or starts_with_sup)
    )
    if is_footnote_zone:
        acc_runs: list[StyledRun] = []
        for ln in lines:
            acc_runs = _join_run_lists(
                acc_runs, _runs_from_line(ln), reflow=reflow, preserve_hyphens=preserve_hyphens
            )
        return (
            [DocElement(kind="footnote", page_num=page_num, runs=_clean_soft_hyphens(acc_runs))],
            header_hits,
        )

    elements: list[DocElement] = []
    cur_kind: str | None = None
    cur_level = 0
    cur_numbered = True
    cur_runs: list[StyledRun] = []
    prev_y1: float | None = None
    gap_threshold = max(4.0, body_size * 0.65)

    def _flush() -> None:
        nonlocal cur_kind, cur_level, cur_numbered, cur_runs
        if cur_kind and cur_runs:
            elements.append(
                DocElement(
                    kind=cur_kind,
                    page_num=page_num,
                    runs=_clean_soft_hyphens(_trim_runs(cur_runs)),
                    level=cur_level,
                    numbered=cur_numbered,
                )
            )
        cur_kind = None
        cur_level = 0
        cur_numbered = True
        cur_runs = []

    for ln in lines:
        txt = ln.text.strip()
        if not txt:
            continue
        big_gap = prev_y1 is not None and (ln.y0 - prev_y1) > gap_threshold
        prev_y1 = ln.y1

        if detect_headings:
            h_info = _heading_level_for_line(ln, body_size)
            if h_info is not None:
                h_level, h_num = h_info
                ln_runs = _runs_from_line(ln)
                if cur_kind == "heading" and cur_level == h_level and not big_gap:
                    cur_runs = _join_run_lists(
                        cur_runs, ln_runs, reflow=True, preserve_hyphens=preserve_hyphens
                    )
                else:
                    _flush()
                    cur_kind = "heading"
                    cur_level = h_level
                    cur_numbered = h_num
                    cur_runs = ln_runs
                continue

        if _BULLET_RE.match(txt):
            _flush()
            cur_kind = "bullet"
            cur_runs = _runs_from_line(ln, strip_prefix_rx=_BULLET_RE)
            continue

        if _ENUM_RE.match(txt) and detect_headings:
            _flush()
            cur_kind = "enum"
            cur_runs = _runs_from_line(ln, strip_prefix_rx=_ENUM_RE)
            continue

        ln_runs = _runs_from_line(ln)
        if cur_kind == "heading":
            _flush()
        if cur_kind in ("bullet", "enum") and not big_gap:
            cur_runs = _join_run_lists(
                cur_runs, ln_runs, reflow=reflow, preserve_hyphens=preserve_hyphens
            )
            continue
        if cur_kind == "paragraph" and not big_gap and not _CAPTION_RE.match(txt):
            cur_runs = _join_run_lists(
                cur_runs, ln_runs, reflow=reflow, preserve_hyphens=preserve_hyphens
            )
        else:
            _flush()
            cur_kind = "paragraph"
            cur_runs = ln_runs

    _flush()
    return elements, header_hits


def _should_merge_paragraphs(prev: DocElement, cur: DocElement) -> bool:
    if prev.kind != "paragraph" or cur.kind != "paragraph":
        return False
    p_txt = prev.plain_text.rstrip()
    c_txt = cur.plain_text.lstrip()
    if not p_txt or not c_txt:
        return False
    if _CAPTION_RE.match(c_txt):
        return False
    if p_txt.endswith(("-", "\u00ad")):
        return True
    if p_txt[-1] not in t2t._SENTENCE_END_CHARS and (c_txt[0].islower() or p_txt[-1] in ",;"):
        return True
    return False


def _wrap_style(rendered: str, style: SpanStyle, *, preserve_styles: bool) -> str:
    if not preserve_styles or not rendered:
        return rendered
    stripped_l = rendered.lstrip(" \t")
    lead = rendered[: len(rendered) - len(stripped_l)]
    core = stripped_l.rstrip(" \t")
    trail = stripped_l[len(core) :]
    if not core:
        return rendered
    if style.mono:
        core = rf"\texttt{{{core}}}"
    elif style.sup:
        core = rf"\textsuperscript{{{core}}}"
    else:
        if style.bold:
            core = rf"\textbf{{{core}}}"
        if style.italic:
            core = rf"\textit{{{core}}}"
    return f"{lead}{core}{trail}"


def render_styled_runs(
    runs: Sequence[StyledRun],
    *,
    quote_style: str = "comillas",
    preserve_styles: bool = True,
    allow_bold: bool = True,
    line_offset: int = 1,
) -> tuple[str, list[tuple[int, str]], list[tuple[int, str, str]]]:
    """Convierte comillas en el texto completo y escapa/estiliza manteniendo llaves balanceadas."""
    if quote_style not in t2t._QUOTE_DELIMS:
        opciones = ", ".join(t2t.QUOTE_STYLES)
        raise ValueError(f"Estilo de comillas inválido: {quote_style!r}. Usa: {opciones}.")
    abre_tok, cierra_tok, fallback_cierra, brace_based = t2t._QUOTE_DELIMS[quote_style]

    full_text = "".join(r.text for r in runs)
    if not full_text:
        return "", [], []

    quote_actions: dict[int, str] = {}
    eventos: list[tuple[int, str]] = []
    anomalias: list[tuple[int, str, str]] = []
    depth = 0
    linea = line_offset
    for i, ch in enumerate(full_text):
        if ch == "\n":
            linea += 1
            continue
        if ch != '"':
            continue
        kind = t2t.clasificar_comilla(full_text, i)
        ctx = full_text[max(0, i - 25): i + 25].replace("\n", "\\n")
        if kind == "abre":
            if depth > 0:
                anomalias.append((linea, "doble apertura", ctx))
            depth += 1
            quote_actions[i] = abre_tok
        else:
            if depth == 0:
                anomalias.append((linea, "cierre sin apertura", ctx))
                quote_actions[i] = fallback_cierra
            else:
                depth -= 1
                quote_actions[i] = cierra_tok
        eventos.append((i, kind))

    out: list[str] = []
    pos = 0
    for run in runs:
        st = (
            SpanStyle(bold=False, italic=run.style.italic, mono=run.style.mono, sup=run.style.sup)
            if not allow_bold
            else run.style
        )
        txt = run.text
        seg_start = 0
        for idx in range(len(txt)):
            abs_i = pos + idx
            if abs_i not in quote_actions:
                continue
            if idx > seg_start:
                seg = txt[seg_start:idx]
                esc = escape_latex_pdf(seg, in_mono=st.mono)
                out.append(_wrap_style(esc, st, preserve_styles=preserve_styles))
            out.append(quote_actions[abs_i])
            seg_start = idx + 1
        if seg_start < len(txt):
            seg = txt[seg_start:]
            esc = escape_latex_pdf(seg, in_mono=st.mono)
            out.append(_wrap_style(esc, st, preserve_styles=preserve_styles))
        pos += len(txt)

    if depth > 0:
        anomalias.append(
            (linea, "apertura sin cierre", f"{depth} apertura(s) sin cerrar al final del párrafo")
        )
        if brace_based:
            out.append("}" * depth)

    return "".join(out), eventos, anomalias


def render_table_latex(rows: Sequence[Sequence[str]]) -> str:
    """Genera un entorno table/tabular limpio con booktabs."""
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    norm_rows = [list(r) + [""] * (ncols - len(r)) for r in rows]
    aligns: list[str] = []
    data_rows = norm_rows[1:] if len(norm_rows) > 1 else norm_rows
    for c in range(ncols):
        vals = [r[c].strip() for r in data_rows if r[c].strip()]
        if vals and sum(1 for v in vals if _NUMBER_CELL_RE.match(v)) / len(vals) >= 0.70:
            aligns.append("r")
        else:
            aligns.append("l")
    spec = "".join(aligns)
    lines = [
        r"\begin{table}[htbp]",
        r"\centering",
        rf"\begin{{tabular}}{{{spec}}}",
        r"\toprule",
        " & ".join(escape_latex_pdf(cell) for cell in norm_rows[0]) + r" \\",
    ]
    if len(norm_rows) > 1:
        lines.append(r"\midrule")
        for row in norm_rows[1:]:
            lines.append(" & ".join(escape_latex_pdf(cell) for cell in row) + r" \\")
    lines.extend([
        r"\bottomrule",
        r"\end{tabular}",
        r"\end{table}",
    ])
    return "\n".join(lines)


def wrap_pdf_document_latex(
    cuerpo: str,
    *,
    title: str = "",
    author: str = "",
    quote_style: str = "comillas",
    lang: str = "spanish",
    uses_booktabs: bool = False,
    uses_amsmath: bool = False,
) -> str:
    """Envuelve el cuerpo reconstruido con solo los paquetes necesarios."""
    if quote_style not in t2t._QUOTE_DELIMS:
        opciones = ", ".join(t2t.QUOTE_STYLES)
        raise ValueError(f"Estilo de comillas inválido: {quote_style!r}. Usa: {opciones}.")
    lines = [
        r"\documentclass[11pt]{article}",
        r"\usepackage{iftex}",
        r"\ifPDFTeX",
        r"  \usepackage[utf8]{inputenc}",
        r"  \usepackage[T1]{fontenc}",
        r"\fi",
    ]
    if lang:
        safe_lang = re.sub(r"[^a-zA-Z0-9-]", "", lang) or "spanish"
        lines.append(rf"\usepackage[{safe_lang}]{{babel}}")
    if uses_amsmath:
        lines.append(r"\usepackage{amsmath,amssymb}")
    if uses_booktabs:
        lines.append(r"\usepackage{booktabs}")
    if quote_style == "comillas":
        lines.append(r"\newcommand{\comillas}[1]{«#1»}")
    elif quote_style == "enquote":
        lines.append(r"\usepackage{csquotes}")
    if title:
        lines.append(rf"\title{{{t2t.escapar_latex(title)}}}")
    if author:
        lines.append(rf"\author{{{t2t.escapar_latex(author)}}}")
    if title or author:
        lines.append(r"\date{}")
    lines.append(r"\begin{document}")
    if title or author:
        lines.append(r"\maketitle")
    body = cuerpo.strip()
    if body:
        lines.append(body)
    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


def convert_pages_to_tex(
    pages: Sequence[PageData],
    *,
    patron_header: str | re.Pattern[str] | None = None,
    strip_repeated_edges: bool = True,
    two_column: bool = True,
    detect_headings: bool = True,
    preserve_styles: bool = True,
    flag_math: bool = True,
    reflow: bool = True,
    preserve_hyphens: bool = False,
    quote_style: str = "comillas",
    wrap_document: bool = True,
    title: str = "",
    author: str = "",
    lang: str = "spanish",
) -> tuple[str, dict[str, Any]]:
    """Convierte PageData estructurados en borrador LaTeX y reporte detallado."""
    patron = t2t.compilar_patron_header(patron_header)
    quality = analyze_pdf_quality(pages)
    body_size = infer_body_font_size(pages)

    if strip_repeated_edges:
        cleaned_pages, borde_eliminados = strip_geometric_edge_blocks(pages, body_size=body_size)
    else:
        cleaned_pages, borde_eliminados = list(pages), []

    raw_elements: list[DocElement] = []
    headers_eliminados = 0
    multicolumn_pages: list[int] = []
    tables_count = 0
    figures_count = 0

    for page in cleaned_pages:
        ordered, is_multi = order_page_items(page, two_column=two_column)
        if is_multi:
            multicolumn_pages.append(page.page_num)
        for kind, bbox, payload in ordered:
            if kind == "table":
                tables_count += 1
                raw_elements.append(
                    DocElement(kind="table", page_num=page.page_num, rows=payload.rows)
                )
            elif kind == "figure":
                figures_count += 1
                w_pt = round(bbox[2] - bbox[0])
                h_pt = round(bbox[3] - bbox[1])
                raw_elements.append(
                    DocElement(
                        kind="figure",
                        page_num=page.page_num,
                        meta=f"{w_pt}x{h_pt} pt",
                    )
                )
            else:
                segs, hits = _segment_text_block(
                    payload,
                    page_num=page.page_num,
                    page_height=page.height,
                    body_size=body_size,
                    patron_header=patron,
                    detect_headings=detect_headings,
                    flag_math=flag_math,
                    reflow=reflow,
                    preserve_hyphens=preserve_hyphens,
                )
                headers_eliminados += hits
                raw_elements.extend(segs)

    elements: list[DocElement] = []
    for el in raw_elements:
        if reflow and elements and _should_merge_paragraphs(elements[-1], el):
            prev = elements[-1]
            merged_runs = _clean_soft_hyphens(
                _join_run_lists(
                    prev.runs,
                    el.runs,
                    reflow=True,
                    preserve_hyphens=preserve_hyphens,
                )
            )
            elements[-1] = DocElement(kind="paragraph", page_num=prev.page_num, runs=merged_runs)
        else:
            elements.append(el)

    blocks_out: list[str] = []
    headings_count = 0
    lists_count = 0
    math_blocks_count = 0
    footnotes_count = 0
    total_abren = 0
    total_cierran = 0
    anomalias: list[tuple[int, str, str]] = []
    line_cursor = 1

    i = 0
    while i < len(elements):
        el = elements[i]
        if el.kind in ("bullet", "enum"):
            env = "itemize" if el.kind == "bullet" else "enumerate"
            lists_count += 1
            item_lines = [rf"\begin{{{env}}}"]
            while i < len(elements) and elements[i].kind == el.kind:
                rendered, evs, anoms = render_styled_runs(
                    elements[i].runs,
                    quote_style=quote_style,
                    preserve_styles=preserve_styles,
                    line_offset=line_cursor,
                )
                ab = sum(1 for _, k in evs if k == "abre")
                total_abren += ab
                total_cierran += len(evs) - ab
                anomalias.extend(anoms)
                item_lines.append(rf"  \item {rendered}")
                line_cursor += max(1, rendered.count("\n") + 1)
                i += 1
            item_lines.append(rf"\end{{{env}}}")
            blocks_out.append("\n".join(item_lines))
            line_cursor += 2
            continue

        if el.kind == "heading":
            headings_count += 1
            runs = el.runs
            if el.numbered and runs:
                full = "".join(r.text for r in runs)
                m = _HEADING_NUM_RE.match(full.lstrip())
                if m:
                    strip_left = (len(full) - len(full.lstrip())) + len(m.group(0))
                    trimmed: list[StyledRun] = []
                    for r in runs:
                        if strip_left >= len(r.text):
                            strip_left -= len(r.text)
                            continue
                        trimmed.append(StyledRun(r.text[strip_left:], r.style))
                        strip_left = 0
                    if trimmed:
                        runs = trimmed
            rendered, evs, anoms = render_styled_runs(
                runs,
                quote_style=quote_style,
                preserve_styles=preserve_styles,
                allow_bold=False,
                line_offset=line_cursor,
            )
            ab = sum(1 for _, k in evs if k == "abre")
            total_abren += ab
            total_cierran += len(evs) - ab
            anomalias.extend(anoms)
            cmd = {1: "section", 2: "subsection", 3: "subsubsection"}.get(el.level, "subsubsection")
            star = "" if el.numbered else "*"
            blocks_out.append(rf"\{cmd}{star}{{{rendered}}}")
            line_cursor += 2
        elif el.kind == "table":
            tbl_tex = render_table_latex(el.rows)
            if tbl_tex:
                blocks_out.append(tbl_tex)
                line_cursor += tbl_tex.count("\n") + 2
        elif el.kind == "figure":
            blocks_out.append(f"% [Figura detectada en página {el.page_num} ({el.meta})]")
            line_cursor += 2
        elif el.kind == "math":
            math_blocks_count += 1
            raw_oneline = re.sub(r"\s+", " ", el.raw_text).strip()
            escaped_raw = escape_latex_pdf(raw_oneline)
            blocks_out.append(
                f"% [Posible fórmula/símbolo matemático en pág. {el.page_num} — revisar]\n"
                f"% {raw_oneline}\n"
                f"{escaped_raw}"
            )
            line_cursor += 4
        elif el.kind == "footnote":
            footnotes_count += 1
            rendered, evs, anoms = render_styled_runs(
                el.runs,
                quote_style=quote_style,
                preserve_styles=preserve_styles,
                line_offset=line_cursor,
            )
            ab = sum(1 for _, k in evs if k == "abre")
            total_abren += ab
            total_cierran += len(evs) - ab
            anomalias.extend(anoms)
            blocks_out.append(f"% [Nota al pie — pág. {el.page_num}]\n{rendered}")
            line_cursor += 3
        else:
            rendered, evs, anoms = render_styled_runs(
                el.runs,
                quote_style=quote_style,
                preserve_styles=preserve_styles,
                line_offset=line_cursor,
            )
            if rendered.strip():
                ab = sum(1 for _, k in evs if k == "abre")
                total_abren += ab
                total_cierran += len(evs) - ab
                anomalias.extend(anoms)
                blocks_out.append(rendered)
                line_cursor += rendered.count("\n") + 2
        i += 1

    cuerpo = "\n\n".join(blocks_out)
    if cuerpo:
        cuerpo += "\n"
    if wrap_document:
        salida = wrap_pdf_document_latex(
            cuerpo,
            title=title,
            author=author,
            quote_style=quote_style,
            lang=lang,
            uses_booktabs=tables_count > 0,
            uses_amsmath=math_blocks_count > 0,
        )
    else:
        salida = cuerpo

    reporte: dict[str, Any] = {
        "modo_pdf": "structured",
        "headers_eliminados": headers_eliminados,
        "headers_borde_paginas": borde_eliminados,
        "total_comillas": total_abren + total_cierran,
        "comillas_abren": total_abren,
        "comillas_cierran": total_cierran,
        "balance_comillas": total_abren - total_cierran,
        "saltos_agregados": 0,
        "anomalias": anomalias,
        "estilo_comillas": quote_style,
        "envuelto": wrap_document,
        "body_font_size": body_size,
        "multicolumn_pages": multicolumn_pages,
        "headings_detected": headings_count,
        "lists_detected": lists_count,
        "tables_detected": tables_count,
        "figures_detected": figures_count,
        "math_blocks_flagged": math_blocks_count,
        "footnotes_separated": footnotes_count,
        "quality": quality,
    }
    return salida, reporte


def format_pdf_report(reporte: dict[str, Any]) -> str:
    """Formatea el reporte base más las métricas estructurales y de calidad del PDF."""
    base = t2t.format_report(reporte)
    lines = [
        base,
        "",
        "── Análisis estructural PDF ──",
        f"Tamaño de cuerpo inferido: {reporte.get('body_font_size', 0):.1f} pt",
        f"Títulos detectados: {reporte.get('headings_detected', 0)}",
        f"Listas detectadas: {reporte.get('lists_detected', 0)}",
        f"Tablas (booktabs): {reporte.get('tables_detected', 0)}",
        f"Figuras marcadas: {reporte.get('figures_detected', 0)}",
        f"Notas al pie separadas: {reporte.get('footnotes_separated', 0)}",
        f"Bloques matemáticos por revisar: {reporte.get('math_blocks_flagged', 0)}",
    ]
    mc_pages = reporte.get("multicolumn_pages") or []
    if mc_pages:
        sample = ", ".join(str(p) for p in mc_pages[:12])
        extra = "…" if len(mc_pages) > 12 else ""
        lines.append(f"Páginas reordenadas (2 columnas): {len(mc_pages)} ({sample}{extra})")
    quality = reporte.get("quality") or {}
    hybrid = quality.get("hybrid_pages") or []
    if hybrid:
        sample = ", ".join(str(p) for p in hybrid[:10])
        extra = "…" if len(hybrid) > 10 else ""
        lines.append(f"Páginas híbridas (imagen grande + texto): {len(hybrid)} ({sample}{extra})")
    if quality.get("encoding_warning"):
        lines.append(
            f"Calidad de codificación: {quality.get('replacement_chars', 0)} '\ufffd', "
            f"{quality.get('cid_tokens', 0)} '(cid:…)', {quality.get('pua_chars', 0)} PUA"
        )
    return "\n".join(lines)
