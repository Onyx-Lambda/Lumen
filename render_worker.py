"""Render de páginas en un proceso aparte (sin PySide6).

PyMuPDF no admite multihilo, así que el proceso hijo abre su propia copia
del documento. Solo hay una petición en vuelo: la prioridad la decide el visor
en cada repintado y así las páginas que quedaron atrás nunca se renderizan.
"""
from __future__ import annotations

import multiprocessing


def _serve(conn):
    import pymupdf  # noqa: PLC0415

    pymupdf.TOOLS.mupdf_display_errors(False)
    doc, token = None, None
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        if msg is None:  # cerrar documento (libera el archivo)
            if doc is not None:
                doc.close()
            doc, token = None, None
            continue
        key, (tok, path, password, reflow), page, scale = msg
        try:
            if tok != token:
                if doc is not None:
                    doc.close()
                doc, token = None, None
                doc = pymupdf.open(path)
                try:
                    if doc.needs_pass and not doc.authenticate(password):
                        raise ValueError("contraseña incorrecta")
                    if reflow:
                        width, height, fontsize = reflow
                        doc.layout(width=width, height=height, fontsize=fontsize)
                except Exception:
                    doc.close()
                    doc = None
                    raise
                token = tok
            pix = doc.load_page(page).get_pixmap(
                matrix=pymupdf.Matrix(scale, scale), alpha=False)
            reply = (key, (pix.samples, pix.width, pix.height, pix.stride))
        except Exception:
            reply = (key, None)
        try:
            conn.send(reply)
        except (BrokenPipeError, OSError):
            break


class Renderer:
    """Lado de la interfaz. Ninguna llamada espera a que termine un render."""

    MAX_FAILURES = 3

    def __init__(self):
        self._proc = None
        self._conn = None
        self.pending = None   # clave de la petición en vuelo
        self.failures = 0

    @property
    def available(self) -> bool:
        return self.failures < self.MAX_FAILURES

    def _start(self):
        ctx = multiprocessing.get_context("spawn")
        self._conn, child = ctx.Pipe()
        self._proc = ctx.Process(target=_serve, args=(child,), daemon=True)
        self._proc.start()
        child.close()

    def request(self, key, source, page: int, scale: float) -> bool:
        if self.pending is not None or not self.available:
            return False
        try:
            if self._proc is None:
                self._start()
            self._conn.send((key, source, page, scale))
        except Exception:
            self._fail()
            return False
        self.pending = key
        return True

    def poll(self):
        """Devuelve (clave, datos | None) si hay respuesta; si no, None."""
        if self.pending is None:
            return None
        try:
            if not self._conn.poll():
                if self._proc.is_alive():
                    return None
                raise EOFError
            reply = self._conn.recv()
        except Exception:
            key = self.pending
            self._fail()
            return key, False   # False: murió el proceso, se puede reintentar
        self.pending = None
        if isinstance(reply, tuple) and len(reply) == 2 and reply[1] is not None:
            self.failures = 0
        return reply

    def close_document(self):
        if self._conn is not None:
            try:
                self._conn.send(None)
            except Exception:
                self._fail()

    def _fail(self):
        self.failures += 1
        self.stop()

    def stop(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
        if self._proc is not None and self._proc.pid is not None:
            self._proc.join(timeout=0.1)
            if self._proc.is_alive():
                self._proc.terminate()
                self._proc.join(timeout=0.5)
        self._proc = self._conn = None
        self.pending = None
