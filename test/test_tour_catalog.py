"""Pruebas unitarias (sin PySide6) del catálogo de tours de Lumen."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ui.tour import (
    TourSession,
    filter_steps,
    load_tour_state,
    mark_tour_outcome,
    reset_tour_state,
    save_tour_state,
    should_auto_show,
)
from ui.tour_catalog import (
    SCOPE_EDITOR,
    SCOPE_MAIN,
    SCOPE_QUANT_IDE,
    SCOPE_THESIS_STUDIO,
    register_all_scopes,
)


class TourCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.scopes = register_all_scopes()
        cls.by_id = {s.scope_id: s for s in cls.scopes}

    def test_all_four_scopes_registered_with_expected_auto_flags(self) -> None:
        self.assertEqual(
            set(self.by_id),
            {SCOPE_MAIN, SCOPE_EDITOR, SCOPE_QUANT_IDE, SCOPE_THESIS_STUDIO},
        )
        self.assertFalse(self.by_id[SCOPE_MAIN].auto_first_time)
        self.assertTrue(self.by_id[SCOPE_EDITOR].auto_first_time)
        self.assertTrue(self.by_id[SCOPE_QUANT_IDE].auto_first_time)
        self.assertTrue(self.by_id[SCOPE_THESIS_STUDIO].auto_first_time)

    def test_step_ids_are_globally_unique_and_nonempty(self) -> None:
        seen: set[str] = set()
        for scope in self.scopes:
            self.assertGreater(len(scope.steps), 0)
            for step in scope.steps:
                self.assertEqual(step.scope, scope.scope_id)
                self.assertTrue(step.title.strip())
                self.assertTrue(step.description.strip())
                self.assertNotIn(step.step_id, seen)
                seen.add(step.step_id)

    def test_sessions_complete_every_scope(self) -> None:
        for scope in self.scopes:
            sess = TourSession(scope)
            self.assertTrue(sess.is_first)
            for _ in range(len(scope.steps) - 1):
                _, done = sess.next_step()
                self.assertFalse(done)
            self.assertTrue(sess.is_last)
            _, done = sess.next_step()
            self.assertTrue(done)
            self.assertEqual(sess.outcome, "completed")

    def test_search_covers_key_features_and_shortcuts(self) -> None:
        all_steps = [st for sc in self.scopes for st in sc.steps]
        for query in (
            "OCR", "F5", "F1", "SymPy", "referencias.bib", "Auto-compilar",
            "Ctrl+Shift+F", "Ctrl+Shift+B", "Ctrl+Alt+E", "Ctrl+Shift+D",
            "Ctrl+Shift+K", "Macros TikZ", "Respaldo", "Definir", "booktabs",
            "Retomar", "Favoritos", "Por leer", "Crear una colección",
        ):
            hits = filter_steps(all_steps, query)
            self.assertGreater(len(hits), 0, f"Sin resultados para {query!r}")

    def test_first_time_state_skip_vs_never_again_vs_reset(self) -> None:
        editor_scope = self.by_id[SCOPE_EDITOR]
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "tour_state.json"
            st = load_tour_state(state_file)
            self.assertTrue(should_auto_show(editor_scope, st))

            self.assertFalse(mark_tour_outcome(st, SCOPE_EDITOR, "skipped"))
            self.assertTrue(should_auto_show(editor_scope, st))

            self.assertTrue(mark_tour_outcome(st, SCOPE_EDITOR, "never_again"))
            save_tour_state(state_file, st)
            reloaded = load_tour_state(state_file)
            self.assertFalse(should_auto_show(editor_scope, reloaded))

            reset_tour_state(reloaded, SCOPE_EDITOR)
            save_tour_state(state_file, reloaded)
            self.assertTrue(should_auto_show(editor_scope, load_tour_state(state_file)))


if __name__ == "__main__":
    unittest.main()
