"""Registro rotativo de fallos y trazas nativas (faulthandler) para Lumen."""
from __future__ import annotations

import faulthandler
import logging
from logging.handlers import RotatingFileHandler
import sys
import threading
from pathlib import Path
from typing import TextIO

_INSTALLED = False
_FAULT_FILE: TextIO | None = None
_LOG_PATH: Path | None = None


def _default_log_path() -> Path:
    try:
        from paths import DATA  # noqa: PLC0415
        return Path(DATA) / "logs" / "lumen.log"
    except Exception:
        return Path.home() / ".local" / "share" / "lumen" / "logs" / "lumen.log"


def get_log_path() -> Path | None:
    """Devuelve la ruta del archivo de registro activo, si se pudo abrir."""
    return _LOG_PATH


def install_crash_logging(
    log_path: Path | str | None = None,
    *,
    enable_faulthandler: bool = True,
) -> Path | None:
    """Configura logging rotativo, faulthandler y excepthook sin romper el arranque."""
    global _INSTALLED, _FAULT_FILE, _LOG_PATH
    if _INSTALLED:
        return _LOG_PATH

    target = Path(log_path) if log_path is not None else _default_log_path()
    logger = logging.getLogger("lumen")
    logger.setLevel(logging.INFO)

    opened_path: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            target,
            maxBytes=1_048_576,
            backupCount=3,
            encoding="utf-8",
            delay=True,
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s (%(threadName)s): %(message)s")
        )
        if not any(
            isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == target
            for h in logger.handlers
        ):
            logger.addHandler(handler)
        opened_path = target
    except OSError:
        opened_path = None

    if enable_faulthandler and opened_path is not None:
        try:
            fault_path = opened_path.with_name("lumen_fault.log")
            _FAULT_FILE = open(fault_path, "a", encoding="utf-8", buffering=1)
            faulthandler.enable(file=_FAULT_FILE, all_threads=True)
        except (OSError, RuntimeError, ValueError):
            if _FAULT_FILE is not None:
                try:
                    _FAULT_FILE.close()
                except OSError:
                    pass
                _FAULT_FILE = None

    prev_excepthook = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            prev_excepthook(exc_type, exc_value, exc_tb)
            return
        logger.critical("Excepción no capturada", exc_info=(exc_type, exc_value, exc_tb))
        prev_excepthook(exc_type, exc_value, exc_tb)

    sys.excepthook = _sys_hook

    if hasattr(threading, "excepthook"):
        prev_thread_hook = threading.excepthook

        def _thread_hook(args):
            if issubclass(args.exc_type, SystemExit):
                return
            logger.critical(
                "Excepción no capturada en hilo %s",
                getattr(args.thread, "name", "?"),
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
            )
            prev_thread_hook(args)

        threading.excepthook = _thread_hook

    _LOG_PATH = opened_path
    _INSTALLED = True
    return _LOG_PATH
