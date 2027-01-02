"""Pruebas de paletas de sintaxis y resaltado LaTeX/Markdown por tema."""
from __future__ import annotations

import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTextCharFormat, QTextDocument
from PySide6.QtWidgets import QApplication

import theme
import ui.editor as ed
from ui.dialogs import _TexSourceHighlighter

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_PRIMARY_KEYS = ("heading", "keyword", "command", "bold", "italic", "code", "math", "link")
_SECONDARY_KEYS = ("comment", "brace", "strike")


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _effective_fmt(doc: QTextDocument, line_idx: int, col_idx: int) -> QTextCharFormat:
    block = doc.findBlockByNumber(line_idx)
    text = block.text()
    u_pos, _ = ed.utf16_span(text, col_idx, col_idx + 1)
    fmt = QTextCharFormat()
    for rng in block.layout().formats():
        if rng.start <= u_pos < rng.start + rng.length:
            fmt.merge(rng.format)
    return fmt


def _fg(doc: QTextDocument, line_idx: int, col_idx: int) -> str:
    return _effective_fmt(doc, line_idx, col_idx).foreground().color().name().lower()


def test_syntax_palettes_valid_contrast_and_distinct_roles():
    all_themes = list(theme.THEME_ORDER) + [theme.NEVERMORE_THEME]
    for name in all_themes:
        pal = theme.get_theme_palette(name)
        syn = theme.get_syntax_palette(name, pal)
        for key in theme.SYNTAX_TOKEN_KEYS:
            assert key in syn, f"Falta {key} en {name}"
            assert _HEX_RE.match(syn[key]), f"Hex inválido {name}.{key}={syn[key]}"
        for key in _PRIMARY_KEYS:
            cr = theme._contrast_ratio(syn[key], pal["bg"])
            assert cr >= 4.5, f"Contraste bajo {name}.{key}: {cr:.2f}"
        for key in _SECONDARY_KEYS:
            cr = theme._contrast_ratio(syn[key], pal["bg"])
            assert cr >= 3.6, f"Contraste secundario bajo {name}.{key}: {cr:.2f}"
        distinct = {syn[k].lower() for k in ("heading", "keyword", "command", "link", "code", "math")}
        assert len(distinct) >= 5, f"Roles demasiado planos en {name}: {syn}"


def test_catppuccin_accents_update_editor_theme_and_highlighter():
    _app()
    set_acc = getattr(theme, "set_catppuccin_accent", None)
    if not callable(set_acc):
        return
    orig = theme.get_catppuccin_accent()
    seen_headings: set[str] = set()
    try:
        for acc in theme.CATPPUCCIN_ACCENT_ORDER:
            set_acc(acc)
            for cat in theme.CATPPUCCIN_THEME_ORDER:
                pal = theme.get_theme_palette(cat)
                syn = theme.get_syntax_palette(cat, pal)
                assert syn["heading"].lower() == pal["accent_fg"].lower()
                for key in _PRIMARY_KEYS:
                    assert theme._contrast_ratio(syn[key], pal["bg"]) >= 4.5
                distinct = {syn[k].lower() for k in ("heading", "keyword", "command", "link", "code", "math")}
                assert len(distinct) >= 5, f"Roles planos en {cat}/{acc}: {syn}"
            _, _, ed_pal = ed._resolve_editor_theme("catppuccin_mocha")
            seen_headings.add(ed_pal["heading"].lower())
    finally:
        set_acc(orig)
    assert len(seen_headings) == len(theme.CATPPUCCIN_ACCENT_ORDER)


def test_latex_highlighting_rules_and_edge_cases():
    _app()
    doc = QTextDocument()
    hl = ed.LightHighlighter(doc, lang="latex", theme="sepia")
    sample = "\n".join([
        r"\section{Resultados}",
        r"\begin{align*}",
        r"y_i &= \alpha + \beta x_i \\[6pt]",
        r"\cite{Smith2020} \verb|$$%no| % real",
        r"Cuesta \$5 y \\% comentario tras salto",
        r"\[",
        r"a + b = c % nota math",
        r"\]",
        r"\begin{verbatim}",
        r"\section{no} $x$ % no",
        r"\end{verbatim}",
        r"🚀 \alpha + $z$",
    ])
    doc.setPlainText(sample)
    hl.rehighlight()
    syn = theme.get_syntax_palette("sepia")

    f_sec = _effective_fmt(doc, 0, 2)
    assert f_sec.foreground().color().name().lower() == syn["heading"].lower()
    assert f_sec.fontWeight() >= 600
    f_beg = _effective_fmt(doc, 1, 2)
    assert f_beg.foreground().color().name().lower() == syn["keyword"].lower()
    assert _fg(doc, 2, 8) == syn["command"].lower()
    assert _fg(doc, 3, 2) == syn["link"].lower()
    assert _fg(doc, 3, 24) == syn["code"].lower()
    assert _fg(doc, 3, 33) == syn["comment"].lower()
    assert _fg(doc, 4, 8) != syn["math"].lower()
    assert _effective_fmt(doc, 4, 18).fontItalic()
    assert _fg(doc, 4, 18) == syn["comment"].lower()
    assert _fg(doc, 6, 2) == syn["math"].lower()
    assert _fg(doc, 6, 13) == syn["comment"].lower()
    assert _fg(doc, 9, 2) == syn["code"].lower()
    assert _fg(doc, 9, 14) == syn["code"].lower()
    assert _fg(doc, 9, 19) == syn["code"].lower()
    assert _fg(doc, 11, 3) == syn["command"].lower()
    assert _fg(doc, 11, 13) == syn["math"].lower()


def test_markdown_highlighting_rules_and_edge_cases():
    _app()
    doc = QTextDocument()
    hl = ed.LightHighlighter(doc, lang="markdown", theme="catppuccin_mocha")
    sample = "\n".join([
        "# Encabezado",
        "**negrita** *cursiva* _otra_ foo_bar_baz ~~tachado~~",
        "Ver [ArfeX](https://example.com) y `codigo` $a_1 * b_2$ precio $5 y $10",
        "- [x] listo",
        "- [ ] pendiente",
        "~~~md",
        "```no cierra~~~",
        "~~~",
        "<!-- comentario -->",
    ])
    doc.setPlainText(sample)
    hl.rehighlight()
    syn = theme.get_syntax_palette("catppuccin_mocha")

    assert _fg(doc, 0, 3) == syn["heading"].lower()
    assert _fg(doc, 1, 4) == syn["bold"].lower()
    assert _effective_fmt(doc, 1, 14).fontItalic()
    assert _effective_fmt(doc, 1, 24).fontItalic()
    assert not _effective_fmt(doc, 1, 33).fontItalic()
    assert _effective_fmt(doc, 1, 44).fontStrikeOut()
    assert _fg(doc, 2, 6) == syn["link"].lower()
    assert _fg(doc, 2, 37) == syn["code"].lower()
    assert _fg(doc, 2, 46) == syn["math"].lower()
    assert not _effective_fmt(doc, 2, 48).fontItalic()
    assert _fg(doc, 2, 64) != syn["math"].lower()
    assert _fg(doc, 3, 3) == syn["code"].lower()
    assert _fg(doc, 6, 3) == syn["code"].lower()
    assert _fg(doc, 8, 6) == syn["comment"].lower()


def test_dialogs_tex_source_highlighter_uses_theme_palette():
    _app()
    doc = QTextDocument(r"\section{Intro} $\alpha$ % nota")
    hl = _TexSourceHighlighter(doc, theme="nevermore")
    hl.rehighlight()
    syn = theme.get_syntax_palette("nevermore")
    assert _fg(doc, 0, 2) == syn["heading"].lower()
    assert _fg(doc, 0, 18) == syn["math"].lower()
    assert _fg(doc, 0, 28) == syn["comment"].lower()
    doc2 = QTextDocument(r"\alpha % nota")
    hl2 = _TexSourceHighlighter(doc2, day_mode=True)
    hl2.rehighlight()
    syn_day = theme.get_syntax_palette("day")
    assert _fg(doc2, 0, 2) == syn_day["command"].lower()
    assert _fg(doc2, 0, 9) == syn_day["comment"].lower()
