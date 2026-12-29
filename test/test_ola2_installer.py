"""Pruebas de integridad fail-closed para env_manager.py y win_installer.py."""
from __future__ import annotations

import hashlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import env_manager as em
import win_installer as wi


class TestOla2InstallerIntegrity(unittest.TestCase):
    def test_env_manager_plans_avoid_raw_pipe_to_shell(self) -> None:
        for plat in ("linux", "darwin", "win32"):
            tt = em.build_tinytex_plan(sys_platform=plat, bundle="TinyTeX")
            uv = em.build_quant_python_plan(sys_platform=plat, has_uv=False)
            for plan in (tt, uv):
                cmd = plan.steps[0].command
                self.assertNotIn("| iex", cmd.lower())
                self.assertNotRegex(cmd, r"curl\s+[^|]+\|\s*(?:\w+=\S+\s+)*sh\b")
                self.assertIn("SHA256", cmd.upper())

    def test_win_installer_steps_avoid_mutable_main_and_irm_iex(self) -> None:
        rep = em.EnvironmentReport(
            platform_key="win32",
            os_name="Windows",
            arch="AMD64",
            latex=em.CapabilityReport(capability="latex", status="ready"),
            quant_python=em.CapabilityReport(capability="quant_python", status="missing"),
            quant_r=em.CapabilityReport(capability="quant_r", status="ready"),
            ocr=em.CapabilityReport(capability="ocr", status="missing", missing=["spa"]),
        )
        steps = wi.build_windows_install_steps("completo", rep, which=lambda _c: None, environ={})
        by_id = {s.step_id: s for s in steps}
        self.assertNotIn("irm ", " ".join(by_id["quant_uv"].command).lower())
        self.assertNotIn("/main/", by_id["ocr_tessdata"].display_command)
        self.assertNotIn("/main", wi.TESSDATA_FAST_BASE_URL)

    def test_validate_tessdata_lang(self) -> None:
        self.assertEqual(wi.validate_tessdata_lang("spa"), "spa")
        self.assertEqual(wi.validate_tessdata_lang("chi_sim"), "chi_sim")
        for bad in ("", "../evil", "spa/../../x", "spa?x=1", "SPA", "spa eng"):
            with self.assertRaises(ValueError):
                wi.validate_tessdata_lang(bad)

    def test_download_file_https_sha256_and_size_limit(self) -> None:
        payload = b"datos verificables"
        good_hash = hashlib.sha256(payload).hexdigest()
        bad_hash = "0" * 64

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "spa.traineddata"
            with self.assertRaises(ValueError):
                wi._download_file("http://example.com/a", dest, expected_sha256=good_hash)

            with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaises(ValueError):
                    wi._download_file("https://example.com/a", dest, expected_sha256=bad_hash)
                self.assertFalse(dest.exists())
                self.assertEqual(list(Path(td).glob("*.part")), [])

            with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaises(ValueError):
                    wi._download_file(
                        "https://example.com/a", dest, expected_sha256=good_hash, max_bytes=4
                    )
                self.assertFalse(dest.exists())

            with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(payload)):
                got = wi._download_file("https://example.com/a", dest, expected_sha256=good_hash)
                self.assertEqual(got, good_hash)
                self.assertEqual(dest.read_bytes(), payload)

    def test_run_windows_step_fails_closed_without_hash_or_immutable_ref(self) -> None:
        tt = wi.WinInstallStep("latex_tinytex", "latex", "TinyTeX", "", "tinytex", bundle="TinyTeX-1")
        uv = wi.WinInstallStep("quant_uv", "quant_python", "uv", "", "uv_install", command=["powershell"])
        td_step = wi.WinInstallStep("ocr_tessdata", "ocr", "OCR", "", "tessdata", langs=["spa"])

        with (
            mock.patch.object(wi, "_download_file") as mock_dl,
            mock.patch.object(wi, "_run_subprocess") as mock_run,
        ):
            r_tt = wi.run_windows_step(tt, environ={}, sha256_manifest={})
            r_uv = wi.run_windows_step(uv, environ={}, sha256_manifest={})
            self.assertFalse(r_tt.ok)
            self.assertFalse(r_uv.ok)
            mock_dl.assert_not_called()
            mock_run.assert_not_called()

        with tempfile.TemporaryDirectory() as tmp:
            tess_dir = Path(tmp) / "tessdata"
            tess_dir.mkdir()
            fake_exe = str(Path(tmp) / "tesseract.exe")
            with (
                mock.patch.object(wi, "find_windows_tesseract", return_value=fake_exe),
                mock.patch.object(wi, "_download_file") as mock_dl,
            ):
                r_mut = wi.run_windows_step(
                    td_step,
                    environ={},
                    sha256_manifest={"tessdata:spa": "a" * 64},
                    tessdata_ref="main",
                )
                r_nohash = wi.run_windows_step(
                    td_step,
                    environ={},
                    sha256_manifest={},
                    tessdata_ref="4.1.0",
                )
                self.assertFalse(r_mut.ok)
                self.assertFalse(r_nohash.ok)
                mock_dl.assert_not_called()

    def test_run_windows_step_executes_only_after_sha256_verification(self) -> None:
        payload = b"echo ok"
        digest = hashlib.sha256(payload).hexdigest()
        ok_proc = subprocess.CompletedProcess([], 0, "", "")

        # TinyTeX verificado
        tt = wi.WinInstallStep("latex_tinytex", "latex", "TinyTeX", "", "tinytex", bundle="TinyTeX-1")
        with (
            mock.patch("urllib.request.urlopen", return_value=io.BytesIO(payload)),
            mock.patch.object(wi, "_run_subprocess", return_value=ok_proc) as mock_run,
        ):
            res = wi.run_windows_step(tt, sha256_manifest={"tinytex_win_bat": digest})
            self.assertTrue(res.ok)
            self.assertEqual(mock_run.call_args.args[0][0], "cmd.exe")

        # uv_install ejecuta -File <tmp.ps1> verificado
        uv = wi.WinInstallStep("quant_uv", "quant_python", "uv", "", "uv_install", command=["powershell"])
        with (
            mock.patch("urllib.request.urlopen", return_value=io.BytesIO(payload)),
            mock.patch.object(wi, "_run_subprocess", return_value=ok_proc) as mock_run,
        ):
            res = wi.run_windows_step(uv, sha256_manifest={"uv_win_ps1": digest})
            self.assertTrue(res.ok)
            cmd = mock_run.call_args.args[0]
            self.assertEqual(cmd[0], "powershell")
            self.assertIn("-File", cmd)

        # tessdata verificado + detección de archivo existente corrupto
        td_step = wi.WinInstallStep("ocr_tessdata", "ocr", "OCR", "", "tessdata", langs=["spa"])
        with tempfile.TemporaryDirectory() as tmp:
            tess_dir = Path(tmp) / "tessdata"
            tess_dir.mkdir()
            fake_exe = str(Path(tmp) / "tesseract.exe")
            with (
                mock.patch.object(wi, "find_windows_tesseract", return_value=fake_exe),
                mock.patch("urllib.request.urlopen", return_value=io.BytesIO(payload)),
            ):
                res_ok = wi.run_windows_step(
                    td_step,
                    sha256_manifest={"tessdata:spa": digest},
                    tessdata_ref="4.1.0",
                )
                self.assertTrue(res_ok.ok)
                self.assertEqual((tess_dir / "spa.traineddata").read_bytes(), payload)

                res_bad = wi.run_windows_step(
                    td_step,
                    sha256_manifest={"tessdata:spa": "f" * 64},
                    tessdata_ref="4.1.0",
                )
                self.assertFalse(res_bad.ok)


if __name__ == "__main__":
    unittest.main()
