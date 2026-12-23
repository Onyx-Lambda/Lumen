import json
from pathlib import Path
import tempfile
import unittest

import ui.tour as tour


def _sample_scopes():
    main_steps = (
        tour.TourStep("open", "main", "Abrir PDF", "Abre un archivo PDF en la biblioteca.", "Biblioteca", "Ctrl+O"),
        tour.TourStep("ocr", "main", "Aplicar OCR", "Convierte páginas escaneadas en texto buscable.", "Herramientas"),
    )
    quant_steps = (
        tour.TourStep("run", "quant_ide", "Ejecutar script", "Corre código Python y captura gráficas.", "Quant IDE", "F5"),
        tour.TourStep("stop", "quant_ide", "Detener", "Cancela el script en ejecución.", "Quant IDE"),
    )
    return (
        tour.TourScope("main", "Ventana principal", main_steps, auto_first_time=False),
        tour.TourScope("quant_ide", "Quant IDE", quant_steps, auto_first_time=True),
    )


class TestTourLogic(unittest.TestCase):
    def test_auto_show_policy_on_demand_vs_first_time(self):
        main_scope, quant_scope = _sample_scopes()
        state = tour.TourState()

        self.assertIs(tour.should_auto_show(main_scope, state), False)
        self.assertIs(tour.should_auto_show(quant_scope, state), True)

        self.assertIs(tour.mark_tour_outcome(state, "quant_ide", "skipped"), False)
        self.assertIs(tour.should_auto_show(quant_scope, state), True)

        self.assertIs(tour.mark_tour_outcome(state, "quant_ide", "never_again"), True)
        self.assertIs(tour.should_auto_show(quant_scope, state), False)

        tour.reset_tour_state(state, "quant_ide")
        self.assertIs(tour.should_auto_show(quant_scope, state), True)

        self.assertIs(tour.mark_tour_outcome(state, "quant_ide", "completed"), True)
        self.assertIs(tour.should_auto_show(quant_scope, state), False)
        self.assertIs(tour.mark_tour_outcome(state, "quant_ide", "completed"), False)

    def test_session_navigation_and_outcomes(self):
        _, quant_scope = _sample_scopes()
        sess = tour.TourSession(quant_scope)
        self.assertTrue(sess.is_first)
        self.assertFalse(sess.is_last)
        self.assertEqual(sess.prev_step().step_id, "run")

        step, done = sess.next_step()
        self.assertEqual(step.step_id, "stop")
        self.assertFalse(done)
        self.assertTrue(sess.is_last)

        _, done = sess.next_step()
        self.assertTrue(done)
        self.assertEqual(sess.outcome, "completed")

        sess2 = tour.TourSession(quant_scope)
        sess2.skip()
        self.assertEqual(sess2.outcome, "skipped")
        sess2.never_show_again()
        self.assertEqual(sess2.outcome, "never_again")

        with self.assertRaises(ValueError):
            tour.TourSession(tour.TourScope("empty", "Vacío", (), auto_first_time=True))

    def test_atomic_state_persistence_and_corrupt_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sub" / "tour_state.json"
            state = tour.load_tour_state(p)
            self.assertEqual(state.completed, set())
            self.assertEqual(state.dismissed, set())

            tour.mark_tour_outcome(state, "quant_ide", "never_again")
            tour.mark_tour_outcome(state, "editor", "completed")
            tour.save_tour_state(p, state)

            reloaded = tour.load_tour_state(p)
            self.assertEqual(reloaded.dismissed, {"quant_ide"})
            self.assertEqual(reloaded.completed, {"editor"})
            self.assertEqual(list(p.parent.glob(".lumen_tour_*")), [])

            p.write_text("{corrupt", encoding="utf-8")
            with self.assertLogs("lumen.tour", level="WARNING"):
                fallback = tour.load_tour_state(p)
            self.assertEqual(fallback.completed, set())
            self.assertEqual(fallback.dismissed, set())

            p.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
            fallback2 = tour.load_tour_state(p)
            self.assertEqual(fallback2.completed, set())

    def test_filter_steps_by_query_and_section(self):
        main_scope, quant_scope = _sample_scopes()
        all_steps = main_scope.steps + quant_scope.steps

        self.assertEqual(len(tour.filter_steps(all_steps)), 4)
        self.assertEqual([s.step_id for s in tour.filter_steps(all_steps, "escaneadas")], ["ocr"])
        self.assertEqual([s.step_id for s in tour.filter_steps(all_steps, "f5")], ["run"])
        self.assertEqual([s.step_id for s in tour.filter_steps(all_steps, "ctrl+o pdf")], ["open"])
        self.assertEqual([s.step_id for s in tour.filter_steps(all_steps, section="Quant IDE")], ["run", "stop"])
        self.assertEqual(tour.filter_steps(all_steps, "inexistente"), [])

    def test_compute_card_position_bounds(self):
        self.assertEqual(tour.compute_card_position(None, (300, 150), (1000, 700)), (350, 275))
        x, y = tour.compute_card_position((10, 10, 80, 32), (360, 160), (1000, 700))
        self.assertGreaterEqual(x, 16)
        self.assertGreaterEqual(y, 10 + 32 + 14)
        x2, y2 = tour.compute_card_position((900, 650, 80, 32), (360, 160), (1000, 700))
        self.assertLessEqual(x2 + 360, 1000 - 16)
        self.assertLessEqual(y2 + 160, 650)
        x3, y3 = tour.compute_card_position((0, 0, 500, 400), (360, 160), (400, 250))
        self.assertGreaterEqual(x3, 0)
        self.assertGreaterEqual(y3, 0)


if __name__ == "__main__":
    unittest.main()
