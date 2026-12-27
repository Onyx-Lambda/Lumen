"""Pruebas puras del motor de búsqueda y ranking de la paleta Ctrl+K."""
from __future__ import annotations

import unittest

from command_palette import (
    PaletteAction,
    build_book_actions,
    dedupe_actions,
    filter_palette_actions,
    fold_text,
)


class TestCommandPalette(unittest.TestCase):
    def setUp(self) -> None:
        self.actions = [
            PaletteAction(
                action_id="nav:editor",
                title="Editor LaTeX",
                category="Navegación",
                shortcut="Ctrl+Shift+E",
                keywords="tex documento escribir compilar",
                priority=50,
            ),
            PaletteAction(
                action_id="export:bib",
                title="Exportar bibliografía (.bib)",
                category="Bibliografía",
                keywords="bibtex citas overleaf",
                priority=35,
            ),
            PaletteAction(
                action_id="filter:pending",
                title="Ver pendientes y tareas",
                category="Filtros",
                keywords="tareas vencidas lectura",
                priority=40,
            ),
            PaletteAction(
                action_id="nav:ide",
                title="IDE cuantitativo",
                category="Navegación",
                shortcut="Ctrl+Shift+I",
                keywords="python r stata julia script",
                priority=45,
            ),
            PaletteAction(
                action_id="sync:folders",
                title="Sincronizar carpetas vigiladas",
                category="Biblioteca",
                keywords="actualizar buscar nuevos pdf",
                priority=30,
            ),
        ]

    def test_fold_text_strips_accents_and_extra_spaces(self) -> None:
        self.assertEqual(fold_text("  Bibliografía   Rápida Ñ  "), "bibliografia rapida n")

    def test_empty_query_respects_priority_order_and_limit(self) -> None:
        top = filter_palette_actions(self.actions, "", limit=3)
        self.assertEqual(
            [a.action_id for a in top],
            ["nav:editor", "nav:ide", "filter:pending"],
        )

    def test_accent_insensitive_and_multi_token_matching(self) -> None:
        res = filter_palette_actions(self.actions, "exportar bibliografia")
        self.assertEqual(res[0].action_id, "export:bib")

        res2 = filter_palette_actions(self.actions, "tex compilar")
        self.assertEqual(res2[0].action_id, "nav:editor")

    def test_exact_or_prefix_title_beats_keyword_match(self) -> None:
        res = filter_palette_actions(self.actions, "editor")
        self.assertEqual(res[0].action_id, "nav:editor")

        by_sc = filter_palette_actions(self.actions, "ctrl+shift+i")
        self.assertEqual(by_sc[0].action_id, "nav:ide")

    def test_compact_subsequence_matches_title_without_noise(self) -> None:
        res = filter_palette_actions(self.actions, "edt")
        self.assertIn("nav:editor", [a.action_id for a in res])
        self.assertEqual(filter_palette_actions(self.actions, "zzzzzz"), [])

    def test_dedupe_keeps_first_action_id(self) -> None:
        dup = PaletteAction(action_id="nav:editor", title="Duplicado", priority=99)
        merged = dedupe_actions(self.actions + [dup])
        self.assertEqual(len(merged), len(self.actions))
        self.assertEqual(merged[0].title, "Editor LaTeX")

    def test_build_book_actions_prioritizes_recent_and_indexes_bibkey(self) -> None:
        rows = [
            {
                "path": "/lib/antiguo.pdf",
                "title": "Microeconomía",
                "author": "Mas-Colell",
                "year": "1995",
                "subject": "Teoría",
                "bibkey": "mascolell1995",
                "tags": "base",
                "last_opened": 0.0,
            },
            {
                "path": "/lib/tesis.tex",
                "title": "Borrador de Tesis",
                "author": "Onyx",
                "year": "2026",
                "subject": "Macro",
                "bibkey": "onyx2026",
                "tags": "borrador",
                "last_opened": 500.0,
            },
        ]
        book_acts = build_book_actions(rows, recent_limit=5, payload_factory=lambda p: ("open", p))
        self.assertEqual(book_acts[0].category, "Reciente")
        self.assertEqual(book_acts[0].payload, ("open", "/lib/tesis.tex"))
        self.assertEqual(book_acts[1].category, "Biblioteca")

        found = filter_palette_actions(book_acts, "mascolell1995")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].title, "Microeconomía")


if __name__ == "__main__":
    unittest.main()
