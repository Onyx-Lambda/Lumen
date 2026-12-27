"""Pruebas puras de clasificación, etiquetas y ordenamiento de tareas pendientes."""
from __future__ import annotations

import unittest
from datetime import date, datetime, timedelta

from lumen_core import (
    days_until,
    due_label,
    due_status,
    is_overdue,
    pending_sort_key,
    summarize_pending,
)


def _ts(d: date) -> float:
    return datetime(d.year, d.month, d.day, 12, 0).timestamp()


class TestPendingTasks(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 27)

    def test_status_and_overdue_boundary(self):
        self.assertEqual(due_status(0, today=self.today), "")
        self.assertEqual(due_status(None, today=self.today), "")
        self.assertEqual(due_status(_ts(self.today - timedelta(days=1)), today=self.today), "overdue")
        self.assertEqual(due_status(_ts(self.today), today=self.today), "today")
        self.assertFalse(is_overdue(_ts(self.today), today=self.today))
        self.assertEqual(due_status(_ts(self.today + timedelta(days=3)), today=self.today), "upcoming")
        self.assertEqual(days_until(_ts(self.today + timedelta(days=3)), today=self.today), 3)

    def test_labels_full_and_compact(self):
        self.assertEqual(due_label(0, today=self.today), "")
        self.assertEqual(due_label(_ts(self.today - timedelta(days=1)), today=self.today), "Venció ayer")
        self.assertEqual(due_label(_ts(self.today - timedelta(days=4)), today=self.today), "Venció hace 4 días")
        self.assertEqual(due_label(_ts(self.today - timedelta(days=4)), today=self.today, compact=True), "Venció 4d")
        self.assertEqual(due_label(_ts(self.today), today=self.today), "Vence hoy")
        self.assertEqual(due_label(_ts(self.today + timedelta(days=1)), today=self.today), "Vence mañana")
        self.assertEqual(due_label(_ts(self.today + timedelta(days=1)), today=self.today, compact=True), "Mañana")
        self.assertEqual(due_label(_ts(self.today + timedelta(days=5)), today=self.today), "Vence en 5 días")
        self.assertEqual(due_label(_ts(self.today + timedelta(days=5)), today=self.today, compact=True), "En 5d")

    def test_pending_sort_key_orders_by_urgency(self):
        items = [
            ("Sin fecha B", 0),
            ("Pronto 5d", _ts(self.today + timedelta(days=5))),
            ("Hoy", _ts(self.today)),
            ("Vencida 1d", _ts(self.today - timedelta(days=1))),
            ("Vencida 6d", _ts(self.today - timedelta(days=6))),
            ("Pronto 2d", _ts(self.today + timedelta(days=2))),
            ("Sin fecha A", 0),
        ]
        ordered = [title for title, _ in sorted(items, key=lambda x: pending_sort_key(x[1], x[0], today=self.today))]
        self.assertEqual(
            ordered,
            ["Vencida 6d", "Vencida 1d", "Hoy", "Pronto 2d", "Pronto 5d", "Sin fecha A", "Sin fecha B"],
        )

    def test_summarize_pending_counts_only_open_tasks(self):
        rows = [
            {"task_desc": "Leer cap. 1", "task_done": 0, "due_date": _ts(self.today - timedelta(days=2))},
            {"task_desc": "Resumen", "task_done": 0, "due_date": _ts(self.today)},
            {"task_desc": "Ejercicios", "task_done": 0, "due_date": _ts(self.today + timedelta(days=4))},
            {"task_desc": "Opcional", "task_done": 0, "due_date": 0},
            {"task_desc": "Hecha", "task_done": 1, "due_date": _ts(self.today - timedelta(days=10))},
            {"task_desc": "", "task_done": 0, "due_date": _ts(self.today - timedelta(days=5))},
        ]
        self.assertEqual(
            summarize_pending(rows, today=self.today),
            {"total": 4, "overdue": 1, "due_today": 1, "upcoming": 1, "no_date": 1},
        )


if __name__ == "__main__":
    unittest.main()
