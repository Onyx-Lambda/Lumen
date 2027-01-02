"""Pruebas unitarias puras para win_installer.py (sin Qt ni red)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import env_manager as em  # noqa: E402
import win_installer as wi  # noqa: E402


def _make_report(latex="missing", qpy="missing", qr="missing", ocr="missing", missing_langs=("spa", "eng"), has_uv=False):
    return em.EnvironmentReport(
        platform_key="win32",
        os_name="Windows",
        arch="AMD64",
        latex=em.CapabilityReport(capability="latex", status=latex),
        quant_python=em.CapabilityReport(capability="quant_python", status=qpy),
        quant_r=em.CapabilityReport(capability="quant_r", status=qr),
        ocr=em.CapabilityReport(capability="ocr", status=ocr, missing=list(missing_langs)),
        tools={"uv": "C:/uv.exe"} if has_uv else {},
    )


class TestWindowsInstallSteps(unittest.TestCase):
    def test_base_profile_returns_no_steps(self) -> None:
        self.assertEqual(wi.build_windows_install_steps("base", _make_report()), [])

    def test_escritura_includes_tinytex_biber_and_ocr(self) -> None:
        steps = wi.build_windows_install_steps(
            "escritura",
            _make_report(),
            which=lambda cmd: "C:/Windows/winget.exe" if "winget" in cmd else None,
            environ={},
        )
        ids = [s.step_id for s in steps]
        self.assertEqual(ids, ["latex_tinytex", "latex_biber", "ocr_tesseract_winget", "ocr_tessdata"])

    def test_cuantitativo_skips_biber_and_ocr(self) -> None:
        steps = wi.build_windows_install_steps(
            "cuantitativo",
            _make_report(),
            which=lambda cmd: "C:/Windows/winget.exe" if "winget" in cmd else None,
            environ={},
        )
        ids = [s.step_id for s in steps]
        self.assertEqual(ids, ["latex_tinytex", "quant_uv", "quant_python_venv", "quant_r_winget"])

    def test_completo_skips_ready_components_and_existing_uv(self) -> None:
        rep = _make_report(latex="ready", qpy="missing", qr="ready", ocr="partial", missing_langs=("spa",), has_uv=True)
        steps = wi.build_windows_install_steps(
            "completo",
            rep,
            which=lambda cmd: "C:/Windows/tesseract.exe" if "tesseract" in cmd else None,
            environ={},
        )
        ids = [s.step_id for s in steps]
        self.assertEqual(ids, ["quant_python_venv", "ocr_tessdata"])
        self.assertEqual(steps[1].langs, ["spa"])

    def test_uv_falls_back_to_powershell_without_winget(self) -> None:
        steps = wi.build_windows_install_steps(
            "cuantitativo",
            _make_report(latex="ready", qr="ready"),
            which=lambda _cmd: None,
            environ={},
        )
        self.assertEqual(steps[0].step_id, "quant_uv")
        self.assertEqual(steps[0].command[0], "powershell")
        self.assertFalse(steps[0].requires_admin)

    def test_dialog_avoids_pure_black_and_white(self) -> None:
        for rel in ("ui/win_setup_dialog.py", "ui/env_dialog.py"):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8").upper()
            self.assertNotIn("#FFFFFF", src)
            self.assertNotIn("#000000", src)


if __name__ == "__main__":
    unittest.main()
