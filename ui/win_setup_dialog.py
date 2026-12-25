"""Diálogo de instalación guiada en Windows para cada perfil de Lumen."""
from __future__ import annotations

import env_manager as em
import win_installer as wi
from ui.env_dialog import PROFILE_META, get_theme_palette


def open_windows_setup_dialog(
    parent,
    profile: str,
    report: em.EnvironmentReport | None = None,
) -> bool:
    """Abre el instalador guiado para ``profile`` en Windows. Devuelve True si se completó algún paso."""
    from PySide6.QtCore import QThread, Signal  # noqa: PLC0415
    from PySide6.QtWidgets import (  # noqa: PLC0415
        QCheckBox,
        QDialog,
        QFrame,
        QHBoxLayout,
        QLabel,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QPushButton,
        QVBoxLayout,
    )

    class _WinInstallWorker(QThread):
        log_line = Signal(str)
        step_started = Signal(int, str)
        step_finished = Signal(int, object)
        all_done = Signal(bool)

        def __init__(self, steps: list[wi.WinInstallStep], parent=None):
            super().__init__(parent)
            self._steps = steps
            self._cancel = False

        def request_cancel(self) -> None:
            self._cancel = True

        def run(self) -> None:
            any_ok = False
            for idx, step in enumerate(self._steps):
                if self._cancel:
                    self.log_line.emit("Instalación cancelada antes de iniciar el siguiente paso.")
                    break
                self.step_started.emit(idx, step.title)
                res = wi.run_windows_step(step, on_log=self.log_line.emit)
                self.step_finished.emit(idx, res)
                if res.ok:
                    any_ok = True
                else:
                    self.log_line.emit(f"AVISO: {res.message}")
            self.all_done.emit(any_ok)

    class _WindowsSetupDialog(QDialog):
        def __init__(self):
            super().__init__(parent)
            self._theme = getattr(parent, "_theme", None) or getattr(parent, "app_theme", "night")
            self._steps = wi.build_windows_install_steps(profile, report)
            self._worker: _WinInstallWorker | None = None
            self.any_installed = False

            prof_label = PROFILE_META.get(profile, {}).get("label", profile)
            self.setWindowTitle(f"Instalación rápida en Windows — {prof_label}")
            self.setMinimumWidth(600)
            self._build_ui(prof_label)

        def _build_ui(self, prof_label: str) -> None:
            pal = get_theme_palette(self._theme)
            root = QVBoxLayout(self)
            root.setContentsMargins(18, 18, 18, 18)
            root.setSpacing(10)

            header = QLabel(f"<b>Componentes para el perfil {prof_label}</b>")
            header.setStyleSheet(f"color: {pal['text']};")
            root.addWidget(header)

            if not wi.detect_winget():
                warn = QLabel(
                    "No se detectó winget en este equipo. TinyTeX y uv pueden instalarse igualmente, "
                    "pero R y Tesseract requerirán instalar 'Instalador de aplicación' desde Microsoft Store "
                    "o usar la guía manual."
                )
                warn.setWordWrap(True)
                warn.setStyleSheet(f"color: {pal['text_muted']};")
                root.addWidget(warn)

            self._checks: list[QCheckBox] = []
            if not self._steps:
                empty = QLabel("Todas las herramientas de este perfil ya están listas o no se requieren descargas.")
                empty.setWordWrap(True)
                empty.setStyleSheet(f"color: {pal['text_muted']};")
                root.addWidget(empty)
            else:
                for step in self._steps:
                    card = QFrame()
                    card.setStyleSheet(
                        f"QFrame {{ background-color: {pal['surface']}; "
                        f"border: 1px solid {pal['border']}; border-radius: 7px; }}"
                    )
                    cl = QVBoxLayout(card)
                    cl.setContentsMargins(10, 8, 10, 8)
                    cl.setSpacing(2)
                    badges = []
                    if step.requires_admin:
                        badges.append("puede pedir UAC")
                    if step.requires_network:
                        badges.append("internet")
                    suffix = f" ({', '.join(badges)})" if badges else ""
                    cb = QCheckBox(f"{step.title}{suffix}")
                    cb.setChecked(True)
                    cb.setStyleSheet(f"border: none; color: {pal['text']}; font-weight: 600;")
                    desc = QLabel(step.description)
                    desc.setWordWrap(True)
                    desc.setStyleSheet(f"border: none; color: {pal['text_muted']}; padding-left: 22px;")
                    cl.addWidget(cb)
                    cl.addWidget(desc)
                    self._checks.append(cb)
                    root.addWidget(card)

            self._status_lbl = QLabel("Marca los componentes que deseas instalar y pulsa «Instalar seleccionados».")
            self._status_lbl.setWordWrap(True)
            self._status_lbl.setStyleSheet(f"color: {pal['text_muted']};")
            root.addWidget(self._status_lbl)

            self._progress = QProgressBar()
            self._progress.setMinimum(0)
            self._progress.setMaximum(max(1, len(self._steps)))
            self._progress.setValue(0)
            self._progress.setVisible(False)
            root.addWidget(self._progress)

            self._log = QPlainTextEdit()
            self._log.setReadOnly(True)
            self._log.setMaximumHeight(160)
            self._log.setVisible(False)
            self._log.setStyleSheet(
                f"QPlainTextEdit {{ background-color: {pal['surface']}; "
                f"color: {pal['text']}; border: 1px solid {pal['border']}; }}"
            )
            root.addWidget(self._log)

            row = QHBoxLayout()
            self._close_btn = QPushButton("Cerrar")
            self._close_btn.clicked.connect(self._handle_close)
            self._install_btn = QPushButton("Instalar seleccionados")
            self._install_btn.setDefault(True)
            self._install_btn.setEnabled(bool(self._steps))
            self._install_btn.clicked.connect(self._start_install)
            row.addStretch(1)
            row.addWidget(self._close_btn)
            row.addWidget(self._install_btn)
            root.addLayout(row)

        def _start_install(self) -> None:
            selected = [s for s, cb in zip(self._steps, self._checks) if cb.isChecked()]
            if not selected:
                QMessageBox.information(self, "Sin selección", "Marca al menos un componente para instalar.")
                return
            for cb in self._checks:
                cb.setEnabled(False)
            self._install_btn.setEnabled(False)
            self._close_btn.setText("Detener al terminar paso")
            self._progress.setMaximum(len(selected))
            self._progress.setValue(0)
            self._progress.setVisible(True)
            self._log.setVisible(True)
            self._log.clear()

            worker = _WinInstallWorker(selected, parent=self)
            worker.log_line.connect(self._log.appendPlainText)
            worker.step_started.connect(lambda _i, t: self._status_lbl.setText(f"Ejecutando: {t}…"))
            worker.step_finished.connect(self._on_step_finished)
            worker.all_done.connect(self._on_all_done)
            self._worker = worker
            worker.start()

        def _on_step_finished(self, idx: int, res: wi.StepResult) -> None:
            self._progress.setValue(idx + 1)
            tag = "OK" if res.ok else "ERROR"
            self._log.appendPlainText(f"[{tag}] {res.message}")

        def _on_all_done(self, any_ok: bool) -> None:
            self.any_installed = any_ok
            self._worker = None
            self._close_btn.setText("Cerrar")
            self._status_lbl.setText(
                "Proceso finalizado. Revisa el registro arriba y pulsa Cerrar para volver a detectar herramientas."
            )

        def _handle_close(self) -> None:
            if self._worker is not None and self._worker.isRunning():
                self._worker.request_cancel()
                self._status_lbl.setText("Esperando a que finalice el paso actual para cerrar…")
                return
            if self.any_installed:
                self.accept()
            else:
                self.reject()

        def closeEvent(self, event) -> None:
            if self._worker is not None and self._worker.isRunning():
                self._worker.request_cancel()
                event.ignore()
                self._status_lbl.setText("Espera a que termine el paso actual antes de cerrar.")
                return
            super().closeEvent(event)

    dlg = _WindowsSetupDialog()
    dlg.exec()
    return dlg.any_installed
