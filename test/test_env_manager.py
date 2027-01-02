"""Pruebas unitarias puras para env_manager (sin PySide6, PyMuPDF, red ni binarios reales)."""
from __future__ import annotations

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

# Asegurar importación de env_manager desde la raíz del repo
REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import env_manager as em  # noqa: E402


def _make_exec(path: Path, content: str = "#!/bin/sh\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class TestPlatformAndProfiles(unittest.TestCase):
    def test_detect_platform_key(self) -> None:
        self.assertEqual(em.detect_platform_key("linux"), "linux")
        self.assertEqual(em.detect_platform_key("linux2"), "linux")
        self.assertEqual(em.detect_platform_key("darwin"), "darwin")
        self.assertEqual(em.detect_platform_key("win32"), "win32")
        self.assertEqual(em.detect_platform_key("cygwin"), "linux")

    def test_default_config_for_profiles(self) -> None:
        base = em.default_config_for_profile("base")
        self.assertEqual(base.latex.mode, "system")
        self.assertEqual(base.quant_r.mode, "disabled")

        esc = em.default_config_for_profile("escritura")
        self.assertTrue(esc.latex.include_biber)
        self.assertEqual(esc.quant_python.mode, "disabled")

        quant = em.default_config_for_profile("cuantitativo")
        self.assertEqual(quant.quant_python.mode, "system")
        self.assertEqual(quant.quant_r.mode, "system")
        self.assertEqual(quant.ocr.mode, "disabled")

        comp = em.default_config_for_profile("completo")
        self.assertTrue(comp.latex.include_biber)
        self.assertEqual(comp.ocr.mode, "system")

        with self.assertRaises(ValueError):
            em.default_config_for_profile("invalido")

    def test_capability_and_env_config_sanitization(self) -> None:
        cap = em.CapabilityConfig.from_dict(
            {"mode": "unknown", "custom_path": "   ", "include_biber": 1, "extra": {"k": "v"}},
            default_mode="disabled",
        )
        self.assertEqual(cap.mode, "disabled")
        self.assertIsNone(cap.custom_path)
        self.assertTrue(cap.include_biber)
        self.assertEqual(cap.extra, {"k": "v"})

        cfg = em.EnvConfig.from_dict({"schema_version": True, "profile": "nope"})
        self.assertEqual(cfg.schema_version, em.SCHEMA_VERSION)
        self.assertEqual(cfg.profile, "base")

        with self.assertRaises(ValueError):
            cfg.get_capability("desconocida")


class TestConfigPersistence(unittest.TestCase):
    def test_missing_config(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self.assertFalse(em.config_exists(data_dir=td))
            cfg, existed, warn = em.load_config_detailed(data_dir=td)
            self.assertFalse(existed)
            self.assertIsNone(warn)
            self.assertEqual(cfg.profile, "base")

    def test_save_and_load_atomic_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = em.default_config_for_profile("completo")
            cfg.latex.mode = "managed"
            cfg.latex.custom_path = "/ruta/con espacios/bin"
            cfg.quant_python.mode = "managed"
            saved_path = em.save_config(cfg, data_dir=td)
            self.assertTrue(saved_path.is_file())
            self.assertTrue(em.config_exists(data_dir=td))
            tmp_files = list(Path(td).glob(".env_config_*.tmp"))
            self.assertEqual(tmp_files, [])

            loaded, existed, warn = em.load_config_detailed(data_dir=td)
            self.assertTrue(existed)
            self.assertIsNone(warn)
            self.assertEqual(loaded.to_dict(), cfg.to_dict())

    def test_corrupt_and_nondict_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / em.CONFIG_FILENAME
            p.write_text("{json invalido", encoding="utf-8")
            cfg, existed, warn = em.load_config_detailed(p)
            self.assertTrue(existed)
            self.assertIsNotNone(warn)
            self.assertEqual(cfg.profile, "base")

            p.write_text("[1, 2, 3]", encoding="utf-8")
            cfg2, existed2, warn2 = em.load_config_detailed(p)
            self.assertTrue(existed2)
            self.assertIsNotNone(warn2)
            self.assertEqual(cfg2.profile, "base")

    def test_schema_version_bool_and_future_int(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / em.CONFIG_FILENAME
            p.write_text(json.dumps({"schema_version": True, "profile": "base"}), encoding="utf-8")
            cfg, existed, warn = em.load_config_detailed(p)
            self.assertTrue(existed)
            self.assertIsNone(warn)
            self.assertEqual(cfg.schema_version, em.SCHEMA_VERSION)

            p.write_text(json.dumps({"schema_version": 99, "profile": "base"}), encoding="utf-8")
            _, existed2, warn2 = em.load_config_detailed(p)
            self.assertTrue(existed2)
            self.assertIn("schema_version=99", warn2 or "")


class TestRequirementsParsing(unittest.TestCase):
    def test_normalize_package_import_name(self) -> None:
        self.assertEqual(em.normalize_package_import_name("PyMuPDF"), "pymupdf")
        self.assertEqual(em.normalize_package_import_name("scikit-learn"), "sklearn")
        self.assertEqual(em.normalize_package_import_name("my-pkg"), "my_pkg")

    def test_parse_requirements_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            req = Path(td) / "requirements-quant.txt"
            req.write_text(
                "\n".join(
                    [
                        "# Comentario",
                        "-r base.txt",
                        "--extra-index-url https://example.invalid/simple",
                        "sympy>=1.12  # simbólico",
                        "numpy==2.0.0",
                        "SymPy>=1.12",
                        "matplotlib[pdf]>=3.8; python_version>='3.10'",
                        "",
                        "statsmodels",
                    ]
                ),
                encoding="utf-8",
            )
            self.assertEqual(
                em.parse_requirements_file(req),
                ["sympy", "numpy", "matplotlib", "statsmodels"],
            )
            self.assertEqual(em.parse_requirements_file(Path(td) / "no_existe.txt"), [])


class TestResolutionPriority(unittest.TestCase):
    def test_latex_resolution_disabled_custom_managed_system(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td) / "home"
            custom_dir = Path(td) / "custom_tex"
            tiny_bin = home / ".TinyTeX" / "bin" / "x86_64-linux"
            custom_pdf = _make_exec(custom_dir / "pdflatex")
            custom_biber = _make_exec(custom_dir / "biber")
            tiny_pdf = _make_exec(tiny_bin / "pdflatex")
            sys_pdf = "/usr/bin/pdflatex"

            which = lambda name: sys_pdf if name == "pdflatex" else None

            # Disabled
            cfg = em.EnvConfig(latex=em.CapabilityConfig(mode="disabled"))
            self.assertIsNone(em.resolve_latex_bin("pdflatex", cfg, which=which, sys_platform="linux", home=home))

            # Custom file also finds sibling biber
            cfg = em.EnvConfig(latex=em.CapabilityConfig(mode="system", custom_path=str(custom_pdf)))
            self.assertEqual(
                em.resolve_latex_bin("pdflatex", cfg, which=which, sys_platform="linux", home=home),
                str(custom_pdf),
            )
            self.assertEqual(
                em.resolve_latex_bin("biber", cfg, which=which, sys_platform="linux", home=home),
                str(custom_biber),
            )

            # Managed prefers TinyTeX over system
            cfg = em.EnvConfig(latex=em.CapabilityConfig(mode="managed"))
            self.assertEqual(
                em.resolve_latex_bin("pdflatex", cfg, which=which, sys_platform="linux", home=home),
                str(tiny_pdf),
            )

            # System prefers PATH over TinyTeX
            cfg = em.EnvConfig(latex=em.CapabilityConfig(mode="system"))
            self.assertEqual(
                em.resolve_latex_bin("pdflatex", cfg, which=which, sys_platform="linux", home=home),
                sys_pdf,
            )

            # System falls back to TinyTeX when PATH doesn't have it
            self.assertEqual(
                em.resolve_latex_bin("pdflatex", cfg, which=lambda _: None, sys_platform="linux", home=home),
                str(tiny_pdf),
            )

    def test_tinytex_roots_macos_and_windows(self) -> None:
        home = Path("/Users/ana")
        mac_roots = em.candidate_tinytex_roots(sys_platform="darwin", home=home)
        self.assertEqual(mac_roots, [home / "Library" / "TinyTeX"])

        win_roots = em.candidate_tinytex_roots(
            sys_platform="win32",
            home=Path(r"C:\Users\Ana"),
            env={"APPDATA": r"C:\Users\Ana\AppData\Roaming", "ProgramData": r"C:\ProgramData"},
        )
        root_strs = [str(r) for r in win_roots]
        self.assertTrue(any("AppData" in s and "TinyTeX" in s for s in root_strs))
        self.assertTrue(any("ProgramData" in s and "TinyTeX" in s for s in root_strs))

    def test_quant_python_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            managed_py = _make_exec(em.venv_python_path(em.managed_quant_venv_dir(data_dir), sys_platform="linux"))
            custom_venv = Path(td) / "myvenv"
            custom_py = _make_exec(em.venv_python_path(custom_venv, sys_platform="linux"))

            # Disabled
            cfg = em.EnvConfig(quant_python=em.CapabilityConfig(mode="disabled"))
            self.assertIsNone(
                em.resolve_quant_python(cfg, data_dir=data_dir, sys_platform="linux", current_python="/usr/bin/python3")
            )

            # Custom venv dir
            cfg = em.EnvConfig(quant_python=em.CapabilityConfig(mode="system", custom_path=str(custom_venv)))
            self.assertEqual(
                em.resolve_quant_python(cfg, data_dir=data_dir, sys_platform="linux", current_python="/usr/bin/python3"),
                str(custom_py),
            )

            # Managed over system
            cfg = em.EnvConfig(quant_python=em.CapabilityConfig(mode="managed"))
            self.assertEqual(
                em.resolve_quant_python(cfg, data_dir=data_dir, sys_platform="linux", current_python="/usr/bin/python3"),
                str(managed_py),
            )

            # System falls back to which("python3") if current_python isn't named python*
            cfg = em.EnvConfig(quant_python=em.CapabilityConfig(mode="system"))
            self.assertEqual(
                em.resolve_quant_python(
                    cfg,
                    data_dir=data_dir,
                    sys_platform="linux",
                    current_python="/opt/ArfeX/ArfeX",
                    which=lambda c: "/usr/bin/python3" if c == "python3" else None,
                ),
                "/usr/bin/python3",
            )

    def test_rscript_and_tesseract_resolution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            custom_r = _make_exec(Path(td) / "Rscript")
            custom_t = _make_exec(Path(td) / "tesseract")

            self.assertIsNone(
                em.resolve_rscript(em.EnvConfig(quant_r=em.CapabilityConfig(mode="disabled")), which=lambda _: "/usr/bin/Rscript")
            )
            self.assertEqual(
                em.resolve_rscript(em.EnvConfig(quant_r=em.CapabilityConfig(mode="system", custom_path=str(custom_r)))),
                str(custom_r),
            )
            self.assertEqual(
                em.resolve_tesseract(em.EnvConfig(ocr=em.CapabilityConfig(mode="system", custom_path=str(custom_t)))),
                str(custom_t),
            )
            self.assertEqual(
                em.resolve_tesseract(em.EnvConfig(), which=lambda c: "/usr/bin/tesseract" if c == "tesseract" else None),
                "/usr/bin/tesseract",
            )


class TestProbesAndDetection(unittest.TestCase):
    def test_check_perl_full(self) -> None:
        ok_win, warn_win = em.check_perl_full(which=lambda _: None, sys_platform="win32")
        self.assertTrue(ok_win)
        self.assertIsNone(warn_win)

        ok_missing, warn_missing = em.check_perl_full(which=lambda _: None, sys_platform="linux")
        self.assertFalse(ok_missing)
        self.assertIn("perl", warn_missing or "")

        ok_base, warn_base = em.check_perl_full(
            which=lambda _: "/usr/bin/perl",
            runner=lambda cmd, t: (2, "", "Can't locate File/Find.pm"),
            sys_platform="linux",
        )
        self.assertFalse(ok_base)
        self.assertIn("perl-base", warn_base or "")

        ok_full, warn_full = em.check_perl_full(
            which=lambda _: "/usr/bin/perl",
            runner=lambda cmd, t: (0, "", ""),
            sys_platform="linux",
        )
        self.assertTrue(ok_full)
        self.assertIsNone(warn_full)

    def test_detect_latex_states(self) -> None:
        # Missing
        rep_missing = em.detect_latex(em.EnvConfig(), which=lambda _: None, sys_platform="linux", home=Path("/nohome"))
        self.assertEqual(rep_missing.status, "missing")

        # Partial: include_biber=True sin biber
        cfg_biber = em.EnvConfig(latex=em.CapabilityConfig(mode="system", include_biber=True))
        bins = {"pdflatex": "/usr/bin/pdflatex", "bibtex": "/usr/bin/bibtex"}
        rep_part = em.detect_latex(
            cfg_biber,
            which=lambda n: bins.get(n),
            runner=lambda cmd, t: (0, "pdfTeX 3.141592653", ""),
            sys_platform="linux",
            home=Path("/nohome"),
        )
        self.assertEqual(rep_part.status, "partial")
        self.assertIn("biber", rep_part.missing)

        # Partial: tlmgr presente pero perl incompleto
        bins_tlmgr = {"pdflatex": "/usr/bin/pdflatex", "bibtex": "/usr/bin/bibtex", "tlmgr": "/usr/bin/tlmgr", "perl": "/usr/bin/perl"}
        def perl_fail_runner(cmd, t):
            if "-mFile::Find" in cmd:
                return (2, "", "Can't locate File/Find.pm")
            return (0, "pdfTeX 3.141592653", "")

        rep_perl = em.detect_latex(
            em.EnvConfig(),
            which=lambda n: bins_tlmgr.get(n),
            runner=perl_fail_runner,
            sys_platform="linux",
            home=Path("/nohome"),
        )
        self.assertEqual(rep_perl.status, "partial")
        self.assertFalse(rep_perl.available["perl_full"])
        self.assertTrue(rep_perl.warnings)

        # Ready completo
        bins_full = {
            "pdflatex": "/usr/bin/pdflatex",
            "lualatex": "/usr/bin/lualatex",
            "biber": "/usr/bin/biber",
            "tlmgr": "/usr/bin/tlmgr",
            "perl": "/usr/bin/perl",
        }
        rep_ok = em.detect_latex(
            cfg_biber,
            which=lambda n: bins_full.get(n),
            runner=lambda cmd, t: (0, "pdfTeX 3.14", ""),
            sys_platform="linux",
            home=Path("/nohome"),
        )
        self.assertEqual(rep_ok.status, "ready")
        self.assertEqual(rep_ok.version, "pdfTeX 3.14")

    def test_detect_quant_python_and_r_and_ocr(self) -> None:
        # Python ready
        py_out = json.dumps({
            "version": "3.12.3",
            "packages": {p: True for p in em.QUANT_DEFAULT_PACKAGES},
        })
        rep_py = em.detect_quant_python(
            em.EnvConfig(),
            current_python="/usr/bin/python3",
            which=lambda n: "/usr/bin/uv" if n == "uv" else None,
            runner=lambda cmd, t: (0, py_out, ""),
            sys_platform="linux",
        )
        self.assertEqual(rep_py.status, "ready")
        self.assertEqual(rep_py.version, "3.12.3")
        self.assertEqual(rep_py.available["uv"], "/usr/bin/uv")

        # Python missing core packages
        py_empty = json.dumps({
            "version": "3.12.3",
            "packages": {p: False for p in em.QUANT_DEFAULT_PACKAGES},
        })
        rep_py_miss = em.detect_quant_python(
            em.EnvConfig(),
            current_python="/usr/bin/python3",
            runner=lambda cmd, t: (0, py_empty, ""),
            sys_platform="linux",
        )
        self.assertEqual(rep_py_miss.status, "missing")

        # Python partial (solo sympy)
        py_part = json.dumps({
            "version": "3.12.3",
            "packages": {p: (p == "sympy") for p in em.QUANT_DEFAULT_PACKAGES},
        })
        rep_py_part = em.detect_quant_python(
            em.EnvConfig(),
            current_python="/usr/bin/python3",
            runner=lambda cmd, t: (0, py_part, ""),
            sys_platform="linux",
        )
        self.assertEqual(rep_py_part.status, "partial")

        # R partial
        cfg_r = em.EnvConfig(quant_r=em.CapabilityConfig(mode="system"))
        r_out = "VER: R version 4.6.1 (2026-06-20)\nPKG: ggplot2=TRUE\nPKG: modelsummary=TRUE\nPKG: fixest=FALSE\n"
        rep_r = em.detect_quant_r(
            cfg_r,
            which=lambda n: "/usr/bin/Rscript" if n == "Rscript" else None,
            runner=lambda cmd, t: (0, r_out, ""),
            sys_platform="linux",
        )
        self.assertEqual(rep_r.status, "partial")
        self.assertEqual(rep_r.missing, ["fixest"])

        # OCR ready / partial
        def ocr_runner(cmd, t):
            if "--version" in cmd:
                return (0, "tesseract 5.5.0\n", "")
            return (0, "List of available languages (2):\neng\nspa\n", "")

        rep_ocr = em.detect_ocr(
            em.EnvConfig(),
            which=lambda n: "/usr/bin/tesseract" if n == "tesseract" else None,
            runner=ocr_runner,
            sys_platform="linux",
        )
        self.assertEqual(rep_ocr.status, "ready")
        self.assertEqual(rep_ocr.available["languages"], ["eng", "spa"])

        rep_ocr_part = em.detect_ocr(
            em.EnvConfig(),
            which=lambda n: "/usr/bin/tesseract" if n == "tesseract" else None,
            runner=lambda cmd, t: (0, "tesseract 5.5.0", "") if "--version" in cmd else (0, "eng\nosd\n", ""),
            sys_platform="linux",
        )
        self.assertEqual(rep_ocr_part.status, "partial")
        self.assertEqual(rep_ocr_part.missing, ["spa"])

        # detect_environment + diagnose_capability consolidado
        env_rep = em.detect_environment(
            cfg_r,
            current_python="/usr/bin/python3",
            which=lambda n: {"Rscript": "/usr/bin/Rscript", "tesseract": "/usr/bin/tesseract"}.get(n),
            runner=lambda cmd, t: (
                (0, py_out, "") if "-c" in cmd
                else (0, r_out, "") if "--vanilla" in cmd
                else (0, "tesseract 5.5.0", "") if "--version" in cmd
                else (0, "eng\nspa\n", "")
            ),
            sys_platform="linux",
            home=Path("/nohome"),
        )
        self.assertEqual(env_rep.get_capability("ocr").status, "ready")
        self.assertIn("latex", env_rep.to_dict())
        msg = em.diagnose_capability("ocr", em.EnvConfig(), which=lambda _: None, sys_platform="linux")
        self.assertIn("tesseract", msg)


class TestLatexLogParser(unittest.TestCase):
    def test_standard_wrapped_and_quoted_tlmgr(self) -> None:
        log = "\n".join(
            [
                "! LaTeX Error: File `booktabs.sty' not found.",
                "! LaTeX Error: File `BOOKTABS.STY' not found.",
                "! LaTeX Error: File 'mi_clase_muy_larga.cls'",
                "not found.",
                "! LaTeX Error: File `wrap_split_",
                "pkg.sty' not found.",
                "! I can't find file `times.sty'.",
                "Package fontenc Error: File `t1lmr.fd' not found.",
            ]
        )
        # Sin tlmgr
        miss_none = em.parse_missing_latex_packages(log, tlmgr_path=None)
        filenames = [m.filename for m in miss_none]
        self.assertEqual(
            filenames,
            ["booktabs.sty", "mi_clase_muy_larga.cls", "wrap_split_pkg.sty", "times.sty", "t1lmr.fd"],
        )
        self.assertTrue(all(m.suggestion_install_cmd is None for m in miss_none))
        self.assertIn('"/booktabs.sty"', miss_none[0].suggestion_search_cmd)

        # Con tlmgr en ruta con espacios (típico en Windows)
        tlmgr_win = r"C:\Users\Juan Perez\AppData\Roaming\TinyTeX\bin\windows\tlmgr.bat"
        miss_win = em.parse_missing_latex_packages(log, tlmgr_path=tlmgr_win)
        self.assertTrue(miss_win[0].suggestion_search_cmd.startswith(f'"{tlmgr_win}" search'))
        self.assertEqual(miss_win[0].suggestion_install_cmd, f'"{tlmgr_win}" install booktabs')

        # Con tlmgr en ruta Linux sin espacios no agrega comillas innecesarias
        miss_lin = em.parse_missing_latex_packages(log, tlmgr_path="/usr/bin/tlmgr")
        self.assertEqual(miss_lin[0].suggestion_install_cmd, "/usr/bin/tlmgr install booktabs")

        # Log vacío
        self.assertEqual(em.parse_missing_latex_packages(""), [])


class TestInstallPlans(unittest.TestCase):
    def test_tinytex_plan_linux_macos_windows(self) -> None:
        # Linux sin perl y con --no-path + biber
        p_linux = em.build_tinytex_plan(
            sys_platform="linux",
            include_biber=True,
            bundle="TinyTeX",
            has_perl=False,
            no_path=True,
        )
        self.assertFalse(p_linux.requires_admin)
        self.assertTrue(p_linux.warnings)
        self.assertIn("TINYTEX_INSTALLER=TinyTeX", p_linux.steps[0].command)
        self.assertIn("sh -s -- --no-path", p_linux.steps[0].command)
        self.assertIn("install biber", p_linux.steps[1].command)

        # Windows con espacios en target_dir debe entrecomillar tlmgr.bat
        p_win = em.build_tinytex_plan(
            sys_platform="win32",
            include_biber=True,
            bundle="TinyTeX-1",
            target_dir=r"C:\Users\Juan Perez\AppData\Roaming\TinyTeX",
        )
        self.assertIn("install-bin-windows.bat", p_win.steps[0].command)
        self.assertIn(
            '"C:\\Users\\Juan Perez\\AppData\\Roaming\\TinyTeX\\bin\\windows\\tlmgr.bat" install biber',
            p_win.steps[1].command,
        )

        with self.assertRaises(ValueError):
            em.build_tinytex_plan(bundle="NoExiste")

    def test_quant_python_plan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            req = Path(td) / "requirements-quant.txt"
            req.write_text("sympy\nmatplotlib\n", encoding="utf-8")

            p_no_uv = em.build_quant_python_plan(
                sys_platform="linux",
                data_dir=td,
                requirements_path=req,
                has_uv=False,
                system_python="/usr/bin/python3",
            )
            self.assertEqual(len(p_no_uv.steps), 3)
            self.assertIn("astral.sh/uv/install.sh", p_no_uv.steps[0].command)
            self.assertIn(f'-r "{req}"', p_no_uv.steps[2].command)
            self.assertTrue(any("Alternativa sin uv" in n for n in p_no_uv.notes))

            p_uv_win = em.build_quant_python_plan(
                sys_platform="win32",
                data_dir=td,
                minimal=True,
                has_uv=True,
            )
            self.assertEqual(len(p_uv_win.steps), 2)
            self.assertIn("sympy numpy matplotlib", p_uv_win.steps[1].command)

    def test_r_and_ocr_plans(self) -> None:
        r_lin = em.build_quant_r_plan(sys_platform="linux")
        self.assertTrue(any("r-base-dev" in s.description for s in r_lin.steps))
        self.assertTrue(any("pacman -S r" in s.command for s in r_lin.steps))
        self.assertTrue(any("dnf install R" in s.command for s in r_lin.steps))

        r_mac = em.build_quant_r_plan(sys_platform="darwin")
        self.assertIn("brew install r", r_mac.steps[0].command)

        r_win = em.build_quant_r_plan(sys_platform="win32")
        self.assertIn("RProject.R", r_win.steps[0].command)

        ocr_lin = em.build_ocr_plan(sys_platform="linux", missing_langs=("spa",))
        self.assertTrue(any("tesseract-ocr-spa" in s.command for s in ocr_lin.steps))
        self.assertTrue(any("tesseract-data-spa" in s.command for s in ocr_lin.steps))
        self.assertTrue(any("tesseract-langpack-spa" in s.command for s in ocr_lin.steps))

        ocr_win = em.build_ocr_plan(sys_platform="win32", missing_langs=("spa", "eng"))
        self.assertIn("winget install -e --id tesseract-ocr.tesseract", ocr_win.steps[0].command)
        self.assertIn("Tesseract-OCR", ocr_win.steps[0].description)
        self.assertIn("eng y osd", ocr_win.steps[0].description)

        ocr_mac = em.build_ocr_plan(sys_platform="darwin")
        self.assertIn("brew install tesseract tesseract-lang", ocr_mac.steps[0].command)

    def test_build_all_plans_for_profile(self) -> None:
        self.assertEqual(em.build_all_plans_for_profile("base"), [])
        plans_full = em.build_all_plans_for_profile("completo", sys_platform="linux")
        caps = [p.capability for p in plans_full]
        self.assertEqual(caps, ["latex", "quant_python", "quant_r", "ocr"])

        ready_rep = em.EnvironmentReport(
            platform_key="linux",
            os_name="Linux",
            arch="x86_64",
            latex=em.CapabilityReport(capability="latex", status="ready"),
            quant_python=em.CapabilityReport(capability="quant_python", status="ready"),
            quant_r=em.CapabilityReport(capability="quant_r", status="ready"),
            ocr=em.CapabilityReport(capability="ocr", status="ready"),
        )
        self.assertEqual(em.build_all_plans_for_profile("completo", ready_rep), [])

    def test_no_gui_or_pdf_imports_and_no_real_subprocess(self) -> None:
        import subprocess
        from pathlib import Path

        repo_root = str(Path(__file__).resolve().parent.parent / "src")
        probe = (
            "import sys; "
            "sys.path.insert(0, sys.argv[1]); "
            "import env_manager as em; "
            "em.build_all_plans_for_profile('completo', sys_platform='linux'); "
            "em.parse_missing_latex_packages(\"! LaTeX Error: File `foo.sty' not found.\"); "
            "em.default_config_for_profile('completo'); "
            "bad = [m for m in ('PySide6', 'fitz', 'pymupdf') if m in sys.modules]; "
            "assert not bad, f'Módulos prohibidos importados: {bad}'"
        )
        res = subprocess.run(
            [sys.executable, "-c", probe, repo_root],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)

        with mock.patch("subprocess.run", side_effect=AssertionError("No debe invocar subprocess.run")):
            em.build_all_plans_for_profile("completo", sys_platform="linux")
            em.parse_missing_latex_packages("! LaTeX Error: File `foo.sty' not found.")
            em.default_config_for_profile("completo")


if __name__ == "__main__":
    unittest.main()
