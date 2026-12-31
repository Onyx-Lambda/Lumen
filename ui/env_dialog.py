"""Asistente inicial, gestor de entornos y visor de guías de instalación (dry-run)."""
from __future__ import annotations

try:
    from theme import is_dark_theme as _is_dark_theme
except Exception:
    def _is_dark_theme(theme: str) -> bool:
        return theme in ("night", "catppuccin_mocha", "catppuccin_macchiato", "catppuccin_frappe")

import json
import os
import sys
from pathlib import Path
from typing import Any, Mapping

import env_manager

_FALLBACK_THEMES: dict[str, dict[str, str]] = {
    "night": {
        "bg": "#111214",
        "surface": "#181A1D",
        "surface_hover": "#22252A",
        "border": "#2E3238",
        "text": "#F4F1EA",
        "text_muted": "#A8A39B",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_pressed": "#570F1B",
        "accent_fg": "#D06073",
        "on_accent": "#F4F1EA",
        "highlight_bg": "rgba(110, 20, 35, 31)",
    },
    "day": {
        "bg": "#F4F1EA",
        "surface": "#EAE5DA",
        "surface_hover": "#E0D9CB",
        "border": "#CEC5B3",
        "text": "#111214",
        "text_muted": "#57534E",
        "accent": "#6E1423",
        "accent_hover": "#84192B",
        "accent_pressed": "#570F1B",
        "accent_fg": "#6E1423",
        "on_accent": "#F4F1EA",
        "highlight_bg": "rgba(110, 20, 35, 31)",
    },
}

PROFILE_META: dict[str, dict[str, str]] = {
    "base": {
        "label": "Base (lectura y notas)",
        "description": "Lector ligero sin exigir instalaciones adicionales; usa el sistema si ya está disponible.",
    },
    "escritura": {
        "label": "Escritura académica (LaTeX + OCR)",
        "description": "Activa LaTeX con biber y OCR con Tesseract para compilar documentos y digitalizar PDFs.",
    },
    "cuantitativo": {
        "label": "Cuantitativo (Python + R opcional)",
        "description": "Habilita el entorno científico Python para SymPy/gráficas y permite usar R como motor alternativo.",
    },
    "completo": {
        "label": "Completo (todos los módulos)",
        "description": "Configura LaTeX con biber, Python cuantitativo, R opcional y OCR con Tesseract.",
    },
}

CAPABILITY_META: dict[str, dict[str, str]] = {
    "latex": {
        "label": "LaTeX",
        "description": "Compilación de documentos .tex, citas bibliográficas (bibtex/biber) y fórmulas.",
    },
    "quant_python": {
        "label": "Python cuantitativo",
        "description": "Intérprete y librerías científicas para scripts, SymPy, NumPy, Matplotlib y análisis.",
    },
    "quant_r": {
        "label": "R (opcional)",
        "description": "Motor estadístico alternativo para flujos cuantitativos.",
    },
    "ocr": {
        "label": "OCR (Tesseract)",
        "description": "Reconocimiento óptico de caracteres para PDFs escaneados.",
    },
}

MODE_LABELS: dict[str, str] = {
    "system": "Sistema / automático",
    "managed": "Gestionado por Lumen",
    "disabled": "Deshabilitado",
}

STATUS_LABELS: dict[str, str] = {
    "ready": "Listo",
    "partial": "Parcial",
    "missing": "Faltante",
    "disabled": "Deshabilitado",
}


def get_theme_palette(theme: str = "night") -> dict[str, str]:
    """Delega en theme.get_theme_palette con respaldo local si no está cargado."""
    key = str(theme or "night").strip().lower()
    theme_mod = sys.modules.get("theme")
    if theme_mod is not None:
        fn = getattr(theme_mod, "get_theme_palette", None)
        if callable(fn):
            return fn(key)
        themes = getattr(theme_mod, "THEMES", None)
        if isinstance(themes, Mapping) and "night" in themes:
            return dict(themes.get(key, themes["night"]))
    return dict(_FALLBACK_THEMES.get(key, _FALLBACK_THEMES["night"]))


def status_palette_color(status: str, theme: str = "night") -> str:
    """Devuelve un color legible para el estado en los temas 'night', 'day' y 'sepia'."""
    pal = get_theme_palette(theme)
    is_light = not _is_dark_theme(theme)
    if status == "ready":
        return "#276749" if is_light else "#6AB587"
    if status == "partial":
        return "#8A5A00" if is_light else "#D9A441"
    if status == "missing":
        return pal["accent_fg"]
    return pal["text_muted"]


def format_latex_info_line(report: env_manager.CapabilityReport) -> str:
    """Resume el estado detectado de LaTeX para mostrar en Ajustes."""
    if report.status == "disabled":
        return "LaTeX deshabilitado en env_config.json."
    bins = report.available.get("binaries") or {}
    engines = [e for e in ("xelatex", "pdflatex", "lualatex") if e in bins]
    if not engines:
        return report.summary or "Sin motor LaTeX detectado."
    source_map = {"managed": "TinyTeX", "custom": "ruta personalizada", "system": "sistema"}
    src_lbl = source_map.get(report.source, report.source)
    parts = [f"Detectados ({src_lbl}): {', '.join(engines)}"]
    if report.version:
        parts.append(report.version)
    return " · ".join(parts)


def format_plan_text(plan: env_manager.InstallPlan) -> str:
    """Convierte un InstallPlan (dry-run) en texto plano claro y copiable."""
    lines: list[str] = [plan.title]
    if plan.target_dir:
        lines.append(f"Destino sugerido: {plan.target_dir}")
    if plan.approx_size_note:
        lines.append(f"Tamaño estimado: {plan.approx_size_note}")
    lines.append(
        "Permisos: requiere administrador (sudo/UAC)."
        if plan.requires_admin
        else "Permisos: espacio de usuario (sin sudo/admin)."
    )
    if plan.steps:
        lines.append("")
        lines.append("Pasos sugeridos:")
        for idx, step in enumerate(plan.steps, 1):
            hint = f" [{step.shell_hint}]" if step.shell_hint else ""
            lines.append(f"  {idx}. {step.title}{hint}")
            if step.command:
                lines.append(f"     {step.command}")
            if step.description:
                lines.append(f"     {step.description}")
    if plan.warnings:
        lines.append("")
        lines.append("Avisos:")
        for warn in plan.warnings:
            lines.append(f"  - {warn}")
    if plan.notes:
        lines.append("")
        lines.append("Notas:")
        for note in plan.notes:
            lines.append(f"  - {note}")
    return "\n".join(lines)


def format_plans_text(plans: list[env_manager.InstallPlan]) -> str:
    if not plans:
        return "No hay pasos de instalación pendientes para el perfil seleccionado."
    return "\n\n---\n\n".join(format_plan_text(p) for p in plans)


def plan_for_capability(
    capability: str,
    report: env_manager.EnvironmentReport | None = None,
    config: env_manager.EnvConfig | None = None,
    *,
    sys_platform: str | None = None,
    requirements_path: Path | str | None = None,
) -> env_manager.InstallPlan:
    """Construye la guía orientativa para una capacidad específica."""
    plat = report.platform_key if report is not None else env_manager.detect_platform_key(sys_platform)
    cfg = config if config is not None else env_manager.EnvConfig()

    if capability == "latex":
        has_perl = bool(report.latex.available.get("perl_full", True)) if report is not None else True
        return env_manager.build_tinytex_plan(
            sys_platform=plat,
            include_biber=cfg.latex.include_biber,
            bundle="TinyTeX-1",
            has_perl=has_perl,
        )
    if capability == "quant_python":
        has_uv = bool(report.tools.get("uv")) if report is not None else False
        req_path = Path(requirements_path) if requirements_path is not None else (
            Path(__file__).resolve().parent.parent / "requirements-quant.txt"
        )
        return env_manager.build_quant_python_plan(
            sys_platform=plat,
            requirements_path=req_path if req_path.is_file() else None,
            has_uv=has_uv,
        )
    if capability == "quant_r":
        return env_manager.build_quant_r_plan(sys_platform=plat)
    if capability == "ocr":
        missing_langs = (
            report.ocr.missing
            if (report is not None and report.ocr.missing)
            else env_manager.OCR_REQUIRED_LANGS
        )
        return env_manager.build_ocr_plan(sys_platform=plat, missing_langs=missing_langs)
    raise ValueError(f"Capacidad desconocida: {capability!r}")


def build_config_from_form(profile: str, entries: Mapping[str, Mapping[str, Any]]) -> env_manager.EnvConfig:
    """Construye un EnvConfig sanitizado a partir de los valores del formulario."""
    if profile not in env_manager.VALID_PROFILES:
        raise ValueError(f"Perfil inválido: {profile!r}")
    caps: dict[str, env_manager.CapabilityConfig] = {}
    for cap in env_manager.VALID_CAPABILITIES:
        raw = entries.get(cap, {})
        mode = str(raw.get("mode", "system") or "system").strip()
        if mode not in env_manager.VALID_MODES:
            raise ValueError(f"Modo inválido para {cap!r}: {mode!r}")
        custom_raw = str(raw.get("custom_path", "") or "").strip()
        custom_path = custom_raw or None
        include_biber = bool(raw.get("include_biber", False)) if cap == "latex" else False
        caps[cap] = env_manager.CapabilityConfig(
            mode=mode,
            custom_path=custom_path,
            include_biber=include_biber,
        )
    return env_manager.EnvConfig(
        profile=profile,
        latex=caps["latex"],
        quant_python=caps["quant_python"],
        quant_r=caps["quant_r"],
        ocr=caps["ocr"],
    )


def should_show_first_run_wizard(
    config_path: Path | str | None = None,
    *,
    data_dir: Path | str | None = None,
    opened_cli_file: bool = False,
    environ: Mapping[str, str] | None = None,
) -> bool:
    """Indica si debe abrirse el asistente inicial en el arranque."""
    if opened_cli_file:
        return False
    env_map = environ if environ is not None else os.environ
    if env_map.get("LUMEN_SKIP_SETUP") == "1":
        return False
    return not env_manager.config_exists(config_path, data_dir=data_dir)


def _reset_latex_cache() -> None:
    try:
        import latex as _latex  # noqa: PLC0415
        _latex.reset_latex_engine_cache()
    except Exception:
        import logging as _logging
        _logging.getLogger("lumen.env_dialog").debug("No se pudo limpiar caché LaTeX", exc_info=True)


def _clone_config(cfg: env_manager.EnvConfig) -> env_manager.EnvConfig:
    return env_manager.EnvConfig.from_dict(cfg.to_dict())


_ACTIVE_PROBE_WORKERS: set = set()  # [lumen-hardening-4c]
_PROBE_QUIT_HOOK_INSTALLED = False


def _ensure_probe_quit_hook() -> None:
    global _PROBE_QUIT_HOOK_INSTALLED
    if _PROBE_QUIT_HOOK_INSTALLED:
        return
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            def _wait_all_probe() -> None:
                for _w in list(_ACTIVE_PROBE_WORKERS):
                    try:
                        if _w.isRunning():
                            _w.wait(3000)
                    except RuntimeError:
                        pass
            app.aboutToQuit.connect(_wait_all_probe)
            _PROBE_QUIT_HOOK_INSTALLED = True
    except Exception:
        pass


def _retire_probe_worker(worker) -> None:
    _ensure_probe_quit_hook()
    if worker in _ACTIVE_PROBE_WORKERS:
        return
    _ACTIVE_PROBE_WORKERS.add(worker)

    def _cleanup() -> None:
        _ACTIVE_PROBE_WORKERS.discard(worker)
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    try:
        worker.finished.connect(_cleanup)
        if worker.isFinished() and not worker.isRunning():
            _cleanup()
    except RuntimeError:
        _cleanup()


_QT_EXPORTS = ("InstallPlanDialog", "EnvManagerDialog", "FirstRunSetupDialog")
_QT_CACHE: dict[str, Any] = {}


def _load_qt_classes() -> dict[str, Any]:
    try:
        import theme as _theme  # noqa: F401, PLC0415
    except Exception:
        pass
    from PySide6.QtCore import QThread, Qt, Signal
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import (
        QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
        QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
        QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
        QPushButton, QRadioButton, QScrollArea, QTabWidget,
        QVBoxLayout, QWidget,
    )

    def _copy_to_clipboard(text: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)

    class _EnvProbeWorker(QThread):
        finished_probe = Signal(object)
        failed_probe = Signal(str)

        def __init__(self, config: env_manager.EnvConfig, parent=None):
            super().__init__(parent)
            self.setObjectName("EnvProbeWorker")
            self._config = _clone_config(config)

        def run(self) -> None:
            try:
                rep = env_manager.detect_environment(self._config)
                self.finished_probe.emit(rep)
            except Exception as exc:
                self.failed_probe.emit(str(exc))

    class InstallPlanDialog(QDialog):
        """Muestra uno o varios planes de instalación en modo dry-run (solo copia)."""

        def __init__(
            self,
            parent: QWidget | None,
            plans: list[env_manager.InstallPlan],
            *,
            title: str = "Guía de instalación",
        ):
            super().__init__(parent)
            self._theme = getattr(parent, "app_theme", None) or getattr(parent, "_theme", "night")
            self._plans = list(plans)
            self.setWindowTitle(title)
            self.resize(680, 520)

            pal = get_theme_palette(self._theme)
            mono = QFontDatabase.systemFont(QFontDatabase.FixedFont)

            root = QVBoxLayout(self)
            root.setContentsMargins(16, 16, 16, 16)
            root.setSpacing(10)

            notice = QLabel(
                "Lumen no ejecuta comandos con sudo ni instaladores de sistema automáticamente. "
                "Revisa y copia los comandos que necesites en tu terminal."
            )
            notice.setWordWrap(True)
            notice.setStyleSheet(
                f"background-color: {pal['surface']}; border: 1px solid {pal['border']}; "
                f"border-radius: 6px; padding: 8px 10px; color: {pal['text_muted']};"
            )
            root.addWidget(notice)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            container = QWidget()
            body = QVBoxLayout(container)
            body.setContentsMargins(0, 0, 4, 0)
            body.setSpacing(12)

            if not self._plans:
                empty = QLabel("No hay pasos de instalación pendientes para esta configuración.")
                empty.setWordWrap(True)
                empty.setObjectName("mutedSmall")
                body.addWidget(empty)
            else:
                for plan in self._plans:
                    card = QFrame()
                    card.setStyleSheet(
                        f"QFrame {{ background-color: {pal['surface']}; "
                        f"border: 1px solid {pal['border']}; border-radius: 8px; }}"
                    )
                    cl = QVBoxLayout(card)
                    cl.setContentsMargins(12, 10, 12, 10)
                    cl.setSpacing(6)

                    head = QLabel(f"<b>{plan.title}</b>")
                    head.setStyleSheet(f"border: none; color: {pal['text']};")
                    head.setWordWrap(True)
                    cl.addWidget(head)

                    meta_parts = []
                    if plan.target_dir:
                        meta_parts.append(f"Destino: {plan.target_dir}")
                    if plan.approx_size_note:
                        meta_parts.append(plan.approx_size_note)
                    meta_parts.append("Requiere sudo/admin" if plan.requires_admin else "Espacio de usuario")
                    meta = QLabel(" · ".join(meta_parts))
                    meta.setWordWrap(True)
                    meta.setStyleSheet(f"border: none; color: {pal['text_muted']};")
                    cl.addWidget(meta)

                    for idx, step in enumerate(plan.steps, 1):
                        st_title = QLabel(
                            f"<b>{idx}. {step.title}</b>"
                            + (f" <span style='color:{pal['text_muted']};'>[{step.shell_hint}]</span>" if step.shell_hint else "")
                        )
                        st_title.setStyleSheet(f"border: none; color: {pal['text']};")
                        st_title.setWordWrap(True)
                        cl.addWidget(st_title)

                        if step.command:
                            row = QHBoxLayout()
                            cmd_box = QLineEdit(step.command)
                            cmd_box.setReadOnly(True)
                            cmd_box.setFont(mono)
                            copy_btn = QPushButton("Copiar")
                            copy_btn.clicked.connect(lambda _=False, t=step.command: _copy_to_clipboard(t))
                            row.addWidget(cmd_box, 1)
                            row.addWidget(copy_btn)
                            cl.addLayout(row)

                        if step.description:
                            desc = QLabel(step.description)
                            desc.setWordWrap(True)
                            desc.setStyleSheet(f"border: none; color: {pal['text_muted']};")
                            cl.addWidget(desc)

                    for warn in plan.warnings:
                        wl = QLabel(f"Aviso: {warn}")
                        wl.setWordWrap(True)
                        wl.setStyleSheet(f"border: none; color: {status_palette_color('partial', self._theme)};")
                        cl.addWidget(wl)

                    for note in plan.notes:
                        nl = QLabel(f"• {note}")
                        nl.setWordWrap(True)
                        nl.setStyleSheet(f"border: none; color: {pal['text_muted']};")
                        cl.addWidget(nl)

                    body.addWidget(card)

            body.addStretch(1)
            scroll.setWidget(container)
            root.addWidget(scroll, 1)

            bottom = QHBoxLayout()
            copy_all_btn = QPushButton("Copiar guía completa")
            copy_all_btn.setEnabled(bool(self._plans))
            copy_all_btn.clicked.connect(lambda: _copy_to_clipboard(format_plans_text(self._plans)))
            bottom.addWidget(copy_all_btn)
            bottom.addStretch(1)
            close_btn = QPushButton("Cerrar")
            close_btn.setDefault(True)
            close_btn.clicked.connect(self.accept)
            bottom.addWidget(close_btn)
            root.addLayout(bottom)

    class EnvManagerDialog(QDialog):
        """Diálogo de gestión y diagnóstico de entornos (LaTeX, Python, R y OCR)."""

        def __init__(self, parent: QWidget | None = None, *, config: env_manager.EnvConfig | None = None):
            super().__init__(parent)
            self._theme = getattr(parent, "app_theme", None) or getattr(parent, "_theme", "night")
            self._config = _clone_config(config if config is not None else env_manager.load_config())
            self._report: env_manager.EnvironmentReport | None = None
            self._worker: _EnvProbeWorker | None = None
            self.saved_config: env_manager.EnvConfig | None = None

            self.setWindowTitle("Entorno y motores — Lumen")
            self.resize(720, 560)
            self._build_ui()
            self._load_config_into_widgets(self._config)
            self._start_probe()

        def _build_ui(self) -> None:
            pal = get_theme_palette(self._theme)
            root = QVBoxLayout(self)
            root.setContentsMargins(16, 16, 16, 16)
            root.setSpacing(10)

            self._tabs = QTabWidget()
            root.addWidget(self._tabs, 1)

            # Pestaña 1: Estado y perfiles
            tab_status = QWidget()
            ts_lay = QVBoxLayout(tab_status)
            ts_lay.setContentsMargins(12, 12, 12, 12)
            ts_lay.setSpacing(10)

            prof_row = QHBoxLayout()
            prof_row.addWidget(QLabel("Perfil:"))
            self._profile_combo = QComboBox()
            for prof_key in env_manager.VALID_PROFILES:
                self._profile_combo.addItem(PROFILE_META[prof_key]["label"], prof_key)
            self._profile_combo.currentIndexChanged.connect(self._update_profile_desc)
            apply_prof_btn = QPushButton("Aplicar perfil a modos")
            apply_prof_btn.clicked.connect(self._apply_selected_profile)
            prof_row.addWidget(self._profile_combo, 1)
            prof_row.addWidget(apply_prof_btn)
            ts_lay.addLayout(prof_row)

            self._profile_desc = QLabel()
            self._profile_desc.setObjectName("mutedSmall")
            self._profile_desc.setWordWrap(True)
            ts_lay.addWidget(self._profile_desc)

            self._cards: dict[str, dict[str, Any]] = {}
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            cards_host = QWidget()
            cards_lay = QVBoxLayout(cards_host)
            cards_lay.setContentsMargins(0, 0, 4, 0)
            cards_lay.setSpacing(8)

            for cap in env_manager.VALID_CAPABILITIES:
                card = QFrame()
                card.setStyleSheet(
                    f"QFrame {{ background-color: {pal['surface']}; "
                    f"border: 1px solid {pal['border']}; border-radius: 8px; }}"
                )
                cl = QVBoxLayout(card)
                cl.setContentsMargins(12, 9, 12, 9)
                cl.setSpacing(4)

                top_row = QHBoxLayout()
                title_lbl = QLabel(f"<b>{CAPABILITY_META[cap]['label']}</b>")
                title_lbl.setStyleSheet(f"border: none; color: {pal['text']};")
                badge_lbl = QLabel("Detectando…")
                badge_lbl.setStyleSheet(f"border: none; font-weight: 600; color: {pal['text_muted']};")
                guide_btn = QPushButton("Guía de instalación…")
                guide_btn.clicked.connect(lambda _=False, c=cap: self._open_capability_guide(c))
                top_row.addWidget(title_lbl)
                top_row.addSpacing(8)
                top_row.addWidget(badge_lbl)
                top_row.addStretch(1)
                top_row.addWidget(guide_btn)
                cl.addLayout(top_row)

                detail_lbl = QLabel(CAPABILITY_META[cap]["description"])
                detail_lbl.setWordWrap(True)
                detail_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
                detail_lbl.setStyleSheet(f"border: none; color: {pal['text_muted']};")
                cl.addWidget(detail_lbl)

                self._cards[cap] = {
                    "badge": badge_lbl,
                    "detail": detail_lbl,
                    "guide_btn": guide_btn,
                }
                cards_lay.addWidget(card)

            cards_lay.addStretch(1)
            scroll.setWidget(cards_host)
            ts_lay.addWidget(scroll, 1)

            tools_row = QHBoxLayout()
            self._probe_btn = QPushButton("Volver a detectar")
            self._probe_btn.clicked.connect(self._start_probe)
            self._export_btn = QPushButton("Copiar diagnóstico JSON")
            self._export_btn.setEnabled(False)
            self._export_btn.clicked.connect(self._copy_diagnostic_json)
            self._probe_status = QLabel("Analizando entorno…")
            self._probe_status.setObjectName("mutedSmall")
            tools_row.addWidget(self._probe_btn)
            tools_row.addWidget(self._export_btn)
            tools_row.addSpacing(8)
            tools_row.addWidget(self._probe_status, 1)
            ts_lay.addLayout(tools_row)

            self._tabs.addTab(tab_status, "Estado y perfiles")

            # Pestaña 2: Configuración avanzada
            tab_adv = QWidget()
            ta_lay = QVBoxLayout(tab_adv)
            ta_lay.setContentsMargins(12, 12, 12, 12)
            ta_lay.setSpacing(10)

            self._mode_combos: dict[str, QComboBox] = {}
            self._path_edits: dict[str, QLineEdit] = {}
            self._biber_check = QCheckBox("Requerir biber en el diagnóstico de LaTeX (BibLaTeX)")

            form = QFormLayout()
            form.setSpacing(8)
            for cap in env_manager.VALID_CAPABILITIES:
                mode_cb = QComboBox()
                for m in env_manager.VALID_MODES:
                    mode_cb.addItem(MODE_LABELS[m], m)
                self._mode_combos[cap] = mode_cb

                path_row = QHBoxLayout()
                path_edit = QLineEdit()
                path_edit.setPlaceholderText("Vacío = autodetección")
                browse = QPushButton("Examinar…")
                browse.clicked.connect(lambda _=False, c=cap: self._browse_path(c))
                path_row.addWidget(path_edit, 1)
                path_row.addWidget(browse)
                self._path_edits[cap] = path_edit

                cap_label = CAPABILITY_META[cap]["label"]
                form.addRow(f"{cap_label} — modo:", mode_cb)
                form.addRow(f"{cap_label} — ruta:", path_row)
                if cap == "latex":
                    form.addRow("", self._biber_check)

            ta_lay.addLayout(form)
            ta_lay.addStretch(1)

            cfg_hint = QLabel(f"Archivo de configuración: {env_manager.default_config_path()}")
            cfg_hint.setObjectName("mutedSmall")
            cfg_hint.setWordWrap(True)
            cfg_hint.setTextInteractionFlags(Qt.TextSelectableByMouse)
            ta_lay.addWidget(cfg_hint)

            self._tabs.addTab(tab_adv, "Configuración avanzada")

            btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
            save_btn = btns.button(QDialogButtonBox.Save)
            if save_btn is not None:
                save_btn.setText("Guardar")
                save_btn.setDefault(True)
            cancel_btn = btns.button(QDialogButtonBox.Cancel)
            if cancel_btn is not None:
                cancel_btn.setText("Cancelar")
            btns.accepted.connect(self._on_save)
            btns.rejected.connect(self.reject)
            root.addWidget(btns)

        def _load_config_into_widgets(self, cfg: env_manager.EnvConfig) -> None:
            p_idx = self._profile_combo.findData(cfg.profile)
            if p_idx >= 0:
                self._profile_combo.setCurrentIndex(p_idx)
            self._update_profile_desc()
            for cap in env_manager.VALID_CAPABILITIES:
                cc = cfg.get_capability(cap)
                cb = self._mode_combos[cap]
                m_idx = cb.findData(cc.mode)
                if m_idx >= 0:
                    cb.setCurrentIndex(m_idx)
                self._path_edits[cap].setText(cc.custom_path or "")
            self._biber_check.setChecked(bool(cfg.latex.include_biber))

        def _current_form_config(self) -> env_manager.EnvConfig:
            profile = str(self._profile_combo.currentData() or "base")
            entries = {
                cap: {
                    "mode": self._mode_combos[cap].currentData() or "system",
                    "custom_path": self._path_edits[cap].text(),
                    "include_biber": self._biber_check.isChecked() if cap == "latex" else False,
                }
                for cap in env_manager.VALID_CAPABILITIES
            }
            return build_config_from_form(profile, entries)

        def _update_profile_desc(self) -> None:
            prof = str(self._profile_combo.currentData() or "base")
            meta = PROFILE_META.get(prof, PROFILE_META["base"])
            self._profile_desc.setText(meta["description"])

        def _apply_selected_profile(self) -> None:
            prof = str(self._profile_combo.currentData() or "base")
            cfg = env_manager.default_config_for_profile(prof)
            self._load_config_into_widgets(cfg)
            self._start_probe()

        def _browse_path(self, capability: str) -> None:
            start = str(Path.home())
            title = f"Seleccionar ejecutable o ruta para {CAPABILITY_META[capability]['label']}"
            chosen, _ = QFileDialog.getOpenFileName(self, title, start, "Todos (*)")
            if chosen:
                self._path_edits[capability].setText(chosen)

        def _stop_worker(self) -> None:
            w = self._worker
            self._worker = None
            if w is None:
                return
            for _sig, _slot in (
                ("finished_probe", self._on_probe_done),
                ("failed_probe", self._on_probe_failed),
            ):
                try:
                    getattr(w, _sig).disconnect(_slot)
                except (RuntimeError, TypeError):
                    pass
            try:
                w.setParent(None)
                if w.isRunning() and not w.wait(400):
                    _retire_probe_worker(w)
            except RuntimeError:
                pass

        def _start_probe(self) -> None:
            self._stop_worker()
            try:
                cfg = self._current_form_config()
            except ValueError as exc:
                self._probe_status.setText(str(exc))
                return
            self._probe_btn.setEnabled(False)
            self._export_btn.setEnabled(False)
            self._probe_status.setText("Analizando entorno…")
            for cap in env_manager.VALID_CAPABILITIES:
                self._cards[cap]["badge"].setText("Detectando…")

            worker = _EnvProbeWorker(cfg, parent=None)
            worker.finished_probe.connect(self._on_probe_done)
            worker.failed_probe.connect(self._on_probe_failed)
            self._worker = worker
            worker.start()
            _retire_probe_worker(worker)

        def _on_probe_done(self, report: env_manager.EnvironmentReport) -> None:
            sender = self.sender()
            if sender is not None and sender is not self._worker:
                return
            self._report = report
            self._probe_btn.setEnabled(True)
            self._export_btn.setEnabled(True)
            self._probe_status.setText(f"Diagnóstico actualizado ({report.os_name} {report.arch}).")
            pal = get_theme_palette(self._theme)

            for cap in env_manager.VALID_CAPABILITIES:
                rep = report.get_capability(cap)
                badge = self._cards[cap]["badge"]
                detail = self._cards[cap]["detail"]
                badge.setText(STATUS_LABELS.get(rep.status, rep.status))
                badge.setStyleSheet(
                    f"border: none; font-weight: 600; color: {status_palette_color(rep.status, self._theme)};"
                )
                lines = [rep.summary]
                if rep.resolved_path:
                    lines.append(f"Ruta: {rep.resolved_path}")
                if rep.version:
                    lines.append(f"Versión: {rep.version}")
                if rep.missing:
                    lines.append(f"Faltante: {', '.join(rep.missing)}")
                if rep.warnings:
                    lines.extend(f"Aviso: {w}" for w in rep.warnings)
                detail.setText("\n".join(lines))
                detail.setStyleSheet(f"border: none; color: {pal['text_muted']};")

            self._worker = None

        def _on_probe_failed(self, msg: str) -> None:
            sender = self.sender()
            if sender is not None and sender is not self._worker:
                return
            self._probe_btn.setEnabled(True)
            self._probe_status.setText(f"Error al diagnosticar: {msg}")
            self._worker = None

        def _open_capability_guide(self, capability: str) -> None:
            try:
                cfg = self._current_form_config()
            except ValueError:
                cfg = self._config
            plan = plan_for_capability(capability, self._report, cfg)
            dlg = InstallPlanDialog(
                self,
                [plan],
                title=f"Guía de instalación — {CAPABILITY_META[capability]['label']}",
            )
            dlg.exec()

        def _copy_diagnostic_json(self) -> None:
            if self._report is None:
                return
            payload = json.dumps(self._report.to_dict(), indent=2, ensure_ascii=False)
            _copy_to_clipboard(payload)
            self._probe_status.setText("Diagnóstico JSON copiado al portapapeles.")

        def _on_save(self) -> None:
            try:
                cfg = self._current_form_config()
                env_manager.save_config(cfg)
            except Exception as exc:
                QMessageBox.warning(self, "Error al guardar", f"No se pudo guardar env_config.json:\n{exc}")
                return
            _reset_latex_cache()
            self.saved_config = cfg
            self._stop_worker()
            self.accept()

        def reject(self) -> None:
            self._stop_worker()
            super().reject()

        def closeEvent(self, event) -> None:
            self._stop_worker()
            super().closeEvent(event)

    class FirstRunSetupDialog(QDialog):
        """Asistente ligero de primer arranque para elegir perfil de entorno."""

        def __init__(self, parent: QWidget | None = None):
            super().__init__(parent)
            self._theme = getattr(parent, "app_theme", None) or getattr(parent, "_theme", "night")
            self._report: env_manager.EnvironmentReport | None = None
            self._worker: _EnvProbeWorker | None = None
            self.saved_config: env_manager.EnvConfig | None = None

            self.setWindowTitle("Configuración inicial — Lumen")
            self.setMinimumWidth(520)
            self._build_ui()
            self._start_probe()

        def _build_ui(self) -> None:
            pal = get_theme_palette(self._theme)
            root = QVBoxLayout(self)
            root.setContentsMargins(18, 18, 18, 18)
            root.setSpacing(12)

            title = QLabel("<b>Elige cómo usarás Lumen</b>")
            title.setStyleSheet(f"color: {pal['text']};")
            root.addWidget(title)

            intro = QLabel(
                "Puedes empezar en modo Base sin instalar nada adicional y cambiar "
                "estas opciones en cualquier momento desde Ajustes (⚙)."
            )
            intro.setWordWrap(True)
            intro.setObjectName("mutedSmall")
            root.addWidget(intro)

            self._btn_group = QButtonGroup(self)
            self._radios: dict[str, QRadioButton] = {}
            for prof in env_manager.VALID_PROFILES:
                meta = PROFILE_META[prof]
                box = QFrame()
                box.setStyleSheet(
                    f"QFrame {{ background-color: {pal['surface']}; "
                    f"border: 1px solid {pal['border']}; border-radius: 7px; }}"
                )
                bl = QVBoxLayout(box)
                bl.setContentsMargins(10, 8, 10, 8)
                bl.setSpacing(2)
                rb = QRadioButton(meta["label"])
                rb.setStyleSheet(f"border: none; color: {pal['text']}; font-weight: 600;")
                desc = QLabel(meta["description"])
                desc.setWordWrap(True)
                desc.setStyleSheet(f"border: none; color: {pal['text_muted']}; padding-left: 22px;")
                bl.addWidget(rb)
                bl.addWidget(desc)
                self._btn_group.addButton(rb)
                self._radios[prof] = rb
                root.addWidget(box)

            self._radios["base"].setChecked(True)

            self._detect_lbl = QLabel("Comprobando herramientas instaladas en este equipo…")
            self._detect_lbl.setWordWrap(True)
            self._detect_lbl.setObjectName("mutedSmall")
            root.addWidget(self._detect_lbl)

            row = QHBoxLayout()
            guide_btn = QPushButton("Ver qué falta instalar…")
            guide_btn.clicked.connect(self._open_profile_guide)
            skip_btn = QPushButton("Omitir por ahora")
            skip_btn.clicked.connect(self._skip_with_base)
            save_btn = QPushButton("Guardar perfil")
            save_btn.setDefault(True)
            save_btn.clicked.connect(self._save_selected)
            row.addWidget(guide_btn)
            self._win_install_btn = None
            if sys.platform == "win32":
                self._win_install_btn = QPushButton("Instalar perfil en Windows…")
                self._win_install_btn.clicked.connect(self._open_win_installer)
                row.addWidget(self._win_install_btn)
                for _rb in self._radios.values():
                    _rb.toggled.connect(self._sync_win_install_btn)
                self._sync_win_install_btn()
            row.addStretch(1)
            row.addWidget(skip_btn)
            row.addWidget(save_btn)
            root.addLayout(row)

        def _selected_profile(self) -> str:
            for prof, rb in self._radios.items():
                if rb.isChecked():
                    return prof
            return "base"

        def _stop_worker(self) -> None:
            w = self._worker
            self._worker = None
            if w is None:
                return
            for _sig, _slot in (
                ("finished_probe", self._on_probe_done),
                ("failed_probe", self._on_probe_failed),
            ):
                try:
                    getattr(w, _sig).disconnect(_slot)
                except (RuntimeError, TypeError):
                    pass
            try:
                w.setParent(None)
                if w.isRunning() and not w.wait(400):
                    _retire_probe_worker(w)
            except RuntimeError:
                pass

        def _start_probe(self) -> None:
            self._stop_worker()
            worker = _EnvProbeWorker(env_manager.default_config_for_profile("completo"), parent=None)
            worker.finished_probe.connect(self._on_probe_done)
            worker.failed_probe.connect(self._on_probe_failed)
            self._worker = worker
            worker.start()
            _retire_probe_worker(worker)

        def _on_probe_done(self, report: env_manager.EnvironmentReport) -> None:
            sender = self.sender()
            if sender is not None and sender is not self._worker:
                return
            self._report = report
            parts = [
                f"{CAPABILITY_META[c]['label']}: {STATUS_LABELS.get(report.get_capability(c).status, '?')}"
                for c in env_manager.VALID_CAPABILITIES
            ]
            self._detect_lbl.setText("Detectado ahora — " + " · ".join(parts))
            self._worker = None

        def _on_probe_failed(self, msg: str) -> None:
            sender = self.sender()
            if sender is not None and sender is not self._worker:
                return
            self._detect_lbl.setText(f"No se pudo completar la detección: {msg}")
            self._worker = None

        def _sync_win_install_btn(self) -> None:
            if self._win_install_btn is None:
                return
            prof = self._selected_profile()
            is_base = prof == "base"
            self._win_install_btn.setEnabled(not is_base)
            self._win_install_btn.setToolTip(
                "El perfil Base funciona sin descargas adicionales."
                if is_base
                else "Abre el asistente para instalar automáticamente lo que falte en Windows."
            )

        def _open_win_installer(self) -> None:
            from ui.win_setup_dialog import open_windows_setup_dialog  # noqa: PLC0415

            prof = self._selected_profile()
            if open_windows_setup_dialog(self, prof, self._report):
                self._start_probe()

        def _open_profile_guide(self) -> None:
            prof = self._selected_profile()
            plans = env_manager.build_all_plans_for_profile(prof, self._report)
            dlg = InstallPlanDialog(
                self,
                plans,
                title=f"Guía para el perfil {PROFILE_META[prof]['label']}",
            )
            dlg.exec()

        def _persist_and_close(self, profile: str) -> None:
            try:
                cfg = env_manager.default_config_for_profile(profile)
                env_manager.save_config(cfg)
            except Exception as exc:
                QMessageBox.warning(self, "Error al guardar", f"No se pudo guardar env_config.json:\n{exc}")
                return
            _reset_latex_cache()
            self.saved_config = cfg
            self._stop_worker()
            self.accept()

        def _skip_with_base(self) -> None:
            self._persist_and_close("base")

        def _save_selected(self) -> None:
            self._persist_and_close(self._selected_profile())

        def reject(self) -> None:
            self._stop_worker()
            super().reject()

        def closeEvent(self, event) -> None:
            self._stop_worker()
            super().closeEvent(event)

    return {
        "InstallPlanDialog": InstallPlanDialog,
        "EnvManagerDialog": EnvManagerDialog,
        "FirstRunSetupDialog": FirstRunSetupDialog,
    }


def __getattr__(name: str) -> Any:
    if name in _QT_EXPORTS:
        if not _QT_CACHE:
            _QT_CACHE.update(_load_qt_classes())
        return _QT_CACHE[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
