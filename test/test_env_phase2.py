"""Pruebas unitarias puras para la integración de Fase 2 (ocr, latex, quant_ide, env_manager)."""
from __future__ import annotations

import importlib
import os
import stat
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import env_manager as em  # noqa: E402


def _make_exec(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _fake_pymupdf():
    mod = types.ModuleType("pymupdf")
    mod.get_tessdata = lambda: ""
    return mod


def _fake_theme():
    mod = types.ModuleType("theme")
    mod.THEMES = {"night": {"text": "#F4F1EA"}}
    return mod


def _fake_arfex_core():
    mod = types.ModuleType("arfex_core")
    mod.split_math = lambda text: [("text", text)]
    return mod


def _load_isolated(mod_name: str, extra_modules: dict[str, types.ModuleType]):
    saved_target = sys.modules.pop(mod_name, None)
    with mock.patch.dict(sys.modules, extra_modules, clear=False):
        mod = importlib.import_module(mod_name)
    # Quitar del caché para no contaminar otros tests
    sys.modules.pop(mod_name, None)
    if saved_target is not None:
        sys.modules[mod_name] = saved_target
    return mod


class TestEnvManagerDetectLatexDefaultRunner(unittest.TestCase):
    def test_detect_latex_populates_version_without_explicit_runner(self) -> None:
        def fake_default(cmd, timeout):
            if cmd[-1] == "--version":
                return (0, "pdfTeX 3.141592653-2.6-1.40.26 (TeX Live 2026)\n", "")
            return (0, "", "")

        with mock.patch.object(em, "_default_runner", side_effect=fake_default):
            rep = em.detect_latex(
                em.EnvConfig(),
                which=lambda n: "/usr/bin/pdflatex" if n == "pdflatex" else ("/usr/bin/bibtex" if n == "bibtex" else None),
                sys_platform="linux",
                home=Path("/nohome"),
            )
        self.assertEqual(rep.status, "ready")
        self.assertEqual(rep.version, "pdfTeX 3.141592653-2.6-1.40.26 (TeX Live 2026)")


class TestOcrIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.ocr = _load_isolated("ocr", {"pymupdf": _fake_pymupdf()})

    def test_has_tesseract_respects_disabled_and_custom(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            custom_t = _make_exec(Path(td) / "bin" / "tesseract")

            with mock.patch.object(em, "load_config", return_value=em.EnvConfig(ocr=em.CapabilityConfig(mode="disabled"))):
                self.assertFalse(self.ocr.has_tesseract())
                with self.assertRaises(RuntimeError) as ctx:
                    self.ocr.ocr_pdf_to_file("in.pdf", "out.pdf")
                self.assertIn("deshabilitado", str(ctx.exception))

            with mock.patch.object(
                em,
                "load_config",
                return_value=em.EnvConfig(ocr=em.CapabilityConfig(mode="system", custom_path=str(custom_t))),
            ):
                self.assertTrue(self.ocr.has_tesseract())

    def test_missing_tesseract_message_uses_platform_plan(self) -> None:
        with mock.patch.object(em, "load_config", return_value=em.EnvConfig()):
            with mock.patch.object(em, "resolve_tesseract", return_value=None):
                with mock.patch.object(self.ocr.sys, "platform", "linux"):
                    msg = self.ocr._missing_tesseract_message()
                    self.assertIn("pacman", msg)
                    self.assertIn("dnf", msg)
                    self.assertIn("apt", msg)
                with mock.patch.object(self.ocr.sys, "platform", "win32"):
                    self.assertIn("winget", self.ocr._missing_tesseract_message())

    def test_find_tessdata_checks_custom_share_tessdata(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            prefix = Path(td) / "opt_tess"
            custom_t = _make_exec(prefix / "bin" / "tesseract")
            share_td = prefix / "share" / "tessdata"
            share_td.mkdir(parents=True)
            (share_td / "spa.traineddata").write_bytes(b"")
            (share_td / "eng.traineddata").write_bytes(b"")
            (share_td / "osd.traineddata").write_bytes(b"")

            cfg = em.EnvConfig(ocr=em.CapabilityConfig(mode="system", custom_path=str(custom_t)))
            with mock.patch.object(em, "load_config", return_value=cfg):
                with mock.patch.dict(self.ocr.os.environ, {"TESSDATA_PREFIX": ""}, clear=False):
                    # Redirigir rutas absolutas de prueba solo validando que encuentre nuestra carpeta
                    found_dir, langs = self.ocr.find_tessdata()
                    self.assertEqual(Path(found_dir).resolve(), share_td.resolve())
                    self.assertEqual(langs, ["eng", "spa"])


class TestLatexIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.latex = _load_isolated(
            "latex",
            {
                "pymupdf": _fake_pymupdf(),
                "theme": _fake_theme(),
                "arfex_core": _fake_arfex_core(),
            },
        )
        self.latex.reset_latex_engine_cache()

    def test_resolve_tex_engine_modes_and_explicit_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            custom_xe = _make_exec(Path(td) / "xelatex")
            explicit = _make_exec(Path(td) / "my_tex_bin")

            cfg_dis = em.EnvConfig(latex=em.CapabilityConfig(mode="disabled"))
            with mock.patch.object(em, "load_config", return_value=cfg_dis):
                self.assertIsNone(self.latex.resolve_tex_engine("auto"))
                self.assertIsNone(self.latex._find_latex_engine())

            cfg_cust = em.EnvConfig(latex=em.CapabilityConfig(mode="system", custom_path=str(custom_xe)))
            with mock.patch.object(em, "load_config", return_value=cfg_cust):
                self.assertEqual(self.latex.resolve_tex_engine("auto"), str(custom_xe))
                self.assertEqual(self.latex._find_latex_engine(), str(custom_xe))
                self.assertEqual(self.latex.resolve_tex_engine(str(explicit)), str(explicit))

    def test_env_prepends_engine_dir_and_keeps_security_flags(self) -> None:
        env_c = self.latex._compile_env("/home/user/.TinyTeX/bin/x86_64-linux/pdflatex")
        self.assertEqual(env_c["openout_any"], "p")
        self.assertEqual(env_c["PATH"].split(os.pathsep)[0], str(Path("/home/user/.TinyTeX/bin/x86_64-linux")))

        env_l = self.latex._latex_env("/home/user/.TinyTeX/bin/x86_64-linux/xelatex")
        self.assertEqual(env_l["openin_any"], "p")
        self.assertEqual(env_l["openout_any"], "p")
        self.assertEqual(env_l["PATH"].split(os.pathsep)[0], str(Path("/home/user/.TinyTeX/bin/x86_64-linux")))

    def test_compile_tex_file_missing_pkg_hint_and_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tex = Path(td) / "paper.tex"
            tex.write_text(r"\documentclass{article}\begin{document}Hi\end{document}", encoding="utf-8")
            log_file = Path(td) / "paper.log"
            log_file.write_text("! LaTeX Error: File `booktabs.sty' not found.\n", encoding="utf-8")

            cfg = em.EnvConfig(latex=em.CapabilityConfig(mode="managed"))
            bins = {
                "pdflatex": "/tinytex/bin/pdflatex",
                "tlmgr": "/tinytex/bin/tlmgr",
            }
            with mock.patch.object(em, "load_config", return_value=cfg):
                with mock.patch.object(em, "resolve_latex_bin", side_effect=lambda name, c: bins.get(name)):
                    with mock.patch.object(self.latex, "_run_tex_cmd", return_value=(1, "err", False)) as m_run:
                        res = self.latex.compile_tex_file(tex, preferred_engine="auto")

            self.assertFalse(res["ok"])
            self.assertEqual(res["engine"], "pdflatex")
            self.assertEqual(len(res["missing_packages"]), 1)
            self.assertEqual(res["missing_packages"][0]["filename"], "booktabs.sty")
            self.assertIn("/tinytex/bin/tlmgr search", res["log"])
            # Confirmar que se pasó env con el directorio del motor al frente de PATH
            self.assertEqual(m_run.call_args.kwargs["env"]["PATH"].split(os.pathsep)[0], str(Path("/tinytex/bin")))

            # Modo disabled
            with mock.patch.object(em, "load_config", return_value=em.EnvConfig(latex=em.CapabilityConfig(mode="disabled"))):
                res_dis = self.latex.compile_tex_file(tex)
            self.assertFalse(res_dis["ok"])
            self.assertIn("deshabilitado", res_dis["log"])
            self.assertEqual(res_dis["missing_packages"], [])

    def test_compile_tex_file_uses_env_manager_for_biber_and_bibtex(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tex = Path(td) / "bib.tex"
            tex.write_text("x", encoding="utf-8")
            aux = Path(td) / "bib.aux"
            aux.write_text(r"\abx@aux@cite{foo}", encoding="utf-8")
            bcf = Path(td) / "bib.bcf"
            bcf.write_text("<bcf/>", encoding="utf-8")
            pdf = Path(td) / "bib.pdf"
            pdf.write_bytes(b"%PDF-1.4")

            calls = []
            def fake_run(cmd, cwd, timeout, cancel_cb=None, env=None):
                calls.append(cmd[0])
                return (0, "ok", False)

            bins = {
                "xelatex": "/custom/xelatex",
                "biber": "/custom/biber",
            }
            with mock.patch.object(em, "load_config", return_value=em.EnvConfig()):
                with mock.patch.object(em, "resolve_latex_bin", side_effect=lambda name, c: bins.get(name)):
                    with mock.patch.object(self.latex, "_run_tex_cmd", side_effect=fake_run):
                        res = self.latex.compile_tex_file(tex)

            self.assertTrue(res["ok"])
            self.assertEqual(res["missing_packages"], [])
            self.assertEqual(calls, ["/custom/xelatex", "/custom/biber", "/custom/xelatex"])


class TestQuantIdeScriptWorkerIntegration(unittest.TestCase):
    def _load_worker_namespace(self):
        # Extraer _resolve_script_python y ScriptWorker sin importar PySide6 ni dependencias GUI
        import ast
        import os
        import re
        import subprocess
        import time

        src = (SRC_DIR / "ui" / "quant_ide.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        wanted = []
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_resolve_script_python":
                wanted.append(node)
            elif isinstance(node, ast.ClassDef) and node.name == "ScriptWorker":
                wanted.append(node)
        self.assertEqual(len(wanted), 2, "Faltan _resolve_script_python o ScriptWorker en ui/quant_ide.py")

        class _FakeSignal:
            def __init__(self, *_a):
                self._cbs = []
            def emit(self, payload):
                for cb in self._cbs:
                    cb(payload)
            def connect(self, cb):
                self._cbs.append(cb)

        class _FakeQThread:
            def __init__(self, parent=None):
                self.parent = parent
                self.finished_run = _FakeSignal()

        ns = {
            "Path": Path,
            "os": os,
            "re": re,
            "subprocess": subprocess,
            "sys": sys,
            "time": time,
            "QThread": _FakeQThread,
            "Signal": _FakeSignal,
            "_RUNNER_PREAMBLE": "",
            "_ARFEX_PDF_COMPANION_HOOK": "",
            "_PLOT_TAG_RE": re.compile(r"^__PLOT__(.*)$"),
            "_LATEX_TAG_RE": re.compile(r"^__LATEX__(.*)$"),
        }
        mod_ast = ast.Module(body=wanted, type_ignores=[])
        exec(compile(mod_ast, "ui/quant_ide.py", "exec"), ns)
        return ns

    def test_script_worker_disabled_and_custom_python(self) -> None:
        ns = self._load_worker_namespace()
        ScriptWorker = ns["ScriptWorker"]
        _resolve_script_python = ns["_resolve_script_python"]

        with tempfile.TemporaryDirectory() as td:
            # 1. Deshabilitado -> emite ok=False sin escribir _arfex_run.py ni llamar Popen
            events = []
            w_dis = ScriptWorker("print(1)", td)
            w_dis.finished_run.connect(events.append)
            cfg_dis = em.EnvConfig(quant_python=em.CapabilityConfig(mode="disabled"))
            with mock.patch.object(em, "load_config", return_value=cfg_dis):
                with mock.patch("subprocess.Popen", side_effect=AssertionError("No debe lanzar Popen")):
                    w_dis.run()
            self.assertEqual(len(events), 1)
            self.assertFalse(events[0]["ok"])
            self.assertIn("deshabilitado", events[0]["stderr"].lower())
            self.assertFalse((Path(td) / "_arfex_run.py").exists())

            # 2. Override explícito python_exe -> se usa ese intérprete exacto
            events2 = []
            w_ok = ScriptWorker("print('hola')", td, python_exe="/custom/venv/bin/python")
            w_ok.finished_run.connect(events2.append)
            fake_proc = mock.MagicMock()
            fake_proc.communicate.return_value = ("hola\n", "")
            fake_proc.returncode = 0
            fake_proc.poll.return_value = 0
            with mock.patch("subprocess.Popen", return_value=fake_proc) as m_popen:
                w_ok.run()
            self.assertEqual(m_popen.call_args.args[0][0], "/custom/venv/bin/python")
            self.assertTrue(events2[0]["ok"])
            self.assertEqual(events2[0]["stdout"], "hola")

            # 3. _resolve_script_python devuelve ruta de env_manager cuando mode="managed"
            managed_py = _make_exec(em.venv_python_path(em.managed_quant_venv_dir(td)))
            cfg_man = em.EnvConfig(quant_python=em.CapabilityConfig(mode="managed"))
            with mock.patch.object(em, "load_config", return_value=cfg_man):
                with mock.patch.object(em, "default_data_dir", return_value=Path(td)):
                    py_path, py_err = _resolve_script_python()
            self.assertIsNone(py_err)
            self.assertIsNotNone(py_path)
            self.assertEqual(Path(py_path).resolve(), managed_py.resolve())


if __name__ == "__main__":
    unittest.main()
