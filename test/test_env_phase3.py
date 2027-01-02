"""Pruebas unitarias puras para Fase 3 (helpers de ui/env_dialog.py y ganchos de UI)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import env_manager as em  # noqa: E402
from ui import env_dialog as ed  # noqa: E402


class TestEnvDialogMetadataAndColors(unittest.TestCase):
    def test_metadata_covers_all_valid_keys(self) -> None:
        self.assertEqual(set(ed.PROFILE_META.keys()), set(em.VALID_PROFILES))
        self.assertEqual(set(ed.CAPABILITY_META.keys()), set(em.VALID_CAPABILITIES))
        self.assertEqual(set(ed.MODE_LABELS.keys()), set(em.VALID_MODES))
        for st in ("ready", "partial", "missing", "disabled"):
            self.assertIn(st, ed.STATUS_LABELS)

    def test_colors_avoid_pure_black_and_white(self) -> None:
        for theme in ("night", "day"):
            for st in ("ready", "partial", "missing", "disabled"):
                col = ed.status_palette_color(st, theme)
                self.assertTrue(col.startswith("#"))
                self.assertNotIn(col.upper(), ("#FFFFFF", "#000000"))

        src = (REPO_ROOT / "ui" / "env_dialog.py").read_text(encoding="utf-8")
        self.assertNotIn("#FFFFFF", src.upper())
        self.assertNotIn("#000000", src.upper())


class TestEnvDialogHelpers(unittest.TestCase):
    def test_format_latex_info_line(self) -> None:
        rep_dis = em.CapabilityReport(capability="latex", status="disabled", summary="Off")
        self.assertIn("deshabilitado", ed.format_latex_info_line(rep_dis))

        rep_ok = em.CapabilityReport(
            capability="latex",
            status="ready",
            source="managed",
            version="pdfTeX 3.14",
            available={"binaries": {"xelatex": "/x", "pdflatex": "/p"}},
            summary="ok",
        )
        line = ed.format_latex_info_line(rep_ok)
        self.assertIn("TinyTeX", line)
        self.assertIn("xelatex", line)
        self.assertIn("pdfTeX 3.14", line)

    def test_plan_for_capability_and_formatting(self) -> None:
        rep = em.EnvironmentReport(
            platform_key="linux",
            os_name="Linux",
            arch="x86_64",
            latex=em.CapabilityReport(capability="latex", status="missing", available={"perl_full": False}),
            quant_python=em.CapabilityReport(capability="quant_python", status="missing"),
            quant_r=em.CapabilityReport(capability="quant_r", status="missing"),
            ocr=em.CapabilityReport(capability="ocr", status="partial", missing=["spa"]),
            tools={"uv": "/usr/bin/uv"},
        )
        cfg = em.default_config_for_profile("completo")
        for cap in em.VALID_CAPABILITIES:
            plan = ed.plan_for_capability(cap, rep, cfg)
            txt = ed.format_plan_text(plan)
            self.assertIn(plan.title, txt)
            self.assertIn("Pasos sugeridos", txt)

        self.assertIn("No hay pasos", ed.format_plans_text([]))
        with self.assertRaises(ValueError):
            ed.plan_for_capability("desconocida", rep, cfg)

    def test_build_config_from_form(self) -> None:
        cfg = ed.build_config_from_form(
            "escritura",
            {
                "latex": {"mode": "managed", "custom_path": "  ", "include_biber": True},
                "quant_python": {"mode": "disabled", "custom_path": ""},
                "quant_r": {"mode": "disabled", "custom_path": ""},
                "ocr": {"mode": "system", "custom_path": " /usr/bin/tesseract "},
            },
        )
        self.assertEqual(cfg.profile, "escritura")
        self.assertIsNone(cfg.latex.custom_path)
        self.assertTrue(cfg.latex.include_biber)
        self.assertEqual(cfg.ocr.custom_path, "/usr/bin/tesseract")

        with self.assertRaises(ValueError):
            ed.build_config_from_form("escritura", {"latex": {"mode": "invalido"}})

    def test_should_show_first_run_wizard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "env_config.json"
            self.assertTrue(ed.should_show_first_run_wizard(cfg_path, environ={}))
            self.assertFalse(ed.should_show_first_run_wizard(cfg_path, opened_cli_file=True, environ={}))
            self.assertFalse(ed.should_show_first_run_wizard(cfg_path, environ={"ARFEX_SKIP_SETUP": "1"}))
            em.save_config(em.default_config_for_profile("base"), cfg_path)
            self.assertFalse(ed.should_show_first_run_wizard(cfg_path, environ={}))


class TestPhase3PatchesPresent(unittest.TestCase):
    def test_hooks_present_in_main_window_and_entry(self) -> None:
        mw = (REPO_ROOT / "ui" / "main_window.py").read_text(encoding="utf-8")
        self.assertIn("Entorno y motores…", mw)
        self.assertIn("Asistente inicial…", mw)
        self.assertIn("reset_latex_engine_cache", mw)

        entry = (REPO_ROOT / "ArfeX.py").read_text(encoding="utf-8")
        self.assertIn("should_show_first_run_wizard", entry)
        self.assertIn("FirstRunSetupDialog", entry)


if __name__ == "__main__":
    unittest.main()
