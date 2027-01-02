"""Sistema de tutorial guiado y guía buscable de botones para ArfeX.

- Módulo importable sin PySide6: toda la lógica de pasos, filtrado,
  estado persistente y geometría de posicionamiento es Python puro y
  está cubierta por unittest.
- Los widgets Qt (TourOverlay, ButtonGuideDialog) se cargan de forma
  diferida para mantener compatibilidad con entornos sin GUI.
- Modos soportados:
    * auto_first_time=False: tutorial bajo demanda (p. ej. MainWindow).
    * auto_first_time=True: mini-tour que aparece solo la primera vez
      con botones "Saltar" (cierra esta sesión) y "No volver a mostrar"
      (persiste la preferencia).
"""
from __future__ import annotations

try:
    from theme import is_dark_theme as _is_dark_theme
except Exception:
    def _is_dark_theme(theme: str) -> bool:
        return theme in ("night", "catppuccin_mocha", "catppuccin_macchiato", "catppuccin_frappe")

from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import Any, Callable, Iterable, Sequence
import weakref

_LOG = logging.getLogger("arfex.tour")
_STATE_VERSION = 1

__all__ = (
    "TourStep",
    "TourScope",
    "TourState",
    "TourSession",
    "load_tour_state",
    "save_tour_state",
    "should_auto_show",
    "mark_tour_outcome",
    "reset_tour_state",
    "filter_steps",
    "compute_card_position",
    "register_scope",
    "get_scope",
    "list_scopes",
    "start_tour",
    "maybe_start_first_time_tour",
    "show_button_guide",
)


@dataclass(frozen=True)
class TourStep:
    """Describe un paso individual dentro de un recorrido o en la guía."""

    step_id: str
    scope: str
    title: str
    description: str
    section: str = "General"
    shortcut: str = ""
    target_getter: Callable[[Any], Any] | None = None
    prepare: Callable[[Any], None] | None = None
    preferred_side: str = "auto"  # "auto" | "bottom" | "top" | "right" | "left"

    def search_text(self) -> str:
        return " ".join(
            part for part in (self.title, self.description, self.section, self.shortcut) if part
        ).casefold()


@dataclass(frozen=True)
class TourScope:
    """Metadatos y pasos de un ámbito de tutorial (principal o mini-tour)."""

    scope_id: str
    label: str
    steps: tuple[TourStep, ...]
    auto_first_time: bool = False
    summary: str = ""


@dataclass
class TourState:
    """Preferencias persistentes por ámbito."""

    completed: set[str] = field(default_factory=set)
    dismissed: set[str] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": _STATE_VERSION,
            "completed": sorted(self.completed),
            "dismissed": sorted(self.dismissed),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "TourState":
        if not isinstance(data, dict):
            return cls()
        completed_raw = data.get("completed")
        dismissed_raw = data.get("dismissed")
        completed = {str(x) for x in completed_raw if isinstance(x, str)} if isinstance(completed_raw, list) else set()
        dismissed = {str(x) for x in dismissed_raw if isinstance(x, str)} if isinstance(dismissed_raw, list) else set()
        return cls(completed=completed, dismissed=dismissed)


class TourSession:
    """Máquina de estados pura para navegar un recorrido."""

    def __init__(self, scope: TourScope) -> None:
        if not scope.steps:
            raise ValueError(f"El recorrido {scope.scope_id!r} no tiene pasos.")
        self.scope = scope
        self.index = 0
        self.outcome: str | None = None  # "completed" | "never_again" | "skipped"

    @property
    def total(self) -> int:
        return len(self.scope.steps)

    @property
    def current(self) -> TourStep:
        return self.scope.steps[self.index]

    @property
    def is_first(self) -> bool:
        return self.index == 0

    @property
    def is_last(self) -> bool:
        return self.index >= self.total - 1

    def prev_step(self) -> TourStep:
        if self.index > 0:
            self.index -= 1
        return self.current

    def next_step(self) -> tuple[TourStep, bool]:
        """Avanza un paso. Retorna (paso_actual, finalizado)."""
        if self.is_last:
            self.outcome = "completed"
            return self.current, True
        self.index += 1
        return self.current, False

    def skip(self) -> None:
        """Cierra la sesión actual sin silenciar el mini-tour permanentemente."""
        self.outcome = "skipped"

    def never_show_again(self) -> None:
        """Marca el ámbito para no volver a abrirse automáticamente."""
        self.outcome = "never_again"


_SCOPES: dict[str, TourScope] = {}
_ACTIVE_OVERLAYS: dict[int, weakref.ReferenceType[Any]] = {}


def register_scope(scope: TourScope) -> None:
    _SCOPES[scope.scope_id] = scope


def get_scope(scope_id: str) -> TourScope | None:
    return _SCOPES.get(scope_id)


def list_scopes() -> tuple[TourScope, ...]:
    return tuple(_SCOPES.values())


def load_tour_state(path: Path | str) -> TourState:
    p = Path(path)
    if not p.exists():
        return TourState()
    try:
        raw = p.read_text(encoding="utf-8")
        data = json.loads(raw)
        return TourState.from_dict(data)
    except Exception:
        _LOG.warning("No se pudo leer el estado de tours en %s; usando defaults.", p, exc_info=True)
        return TourState()


def save_tour_state(path: Path | str, state: TourState) -> None:
    """Escritura atómica para evitar corrupción si el proceso se cierra."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".arfex_tour_", suffix=".json", dir=str(p.parent))
    tmp_p = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_p, p)
    except Exception:
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def should_auto_show(scope: TourScope, state: TourState) -> bool:
    """True solo para mini-tours de primera vez aún no completados ni silenciados."""
    if not scope.auto_first_time or not scope.steps:
        return False
    return (scope.scope_id not in state.completed) and (scope.scope_id not in state.dismissed)


def mark_tour_outcome(state: TourState, scope_id: str, outcome: str) -> bool:
    """Aplica el resultado al estado. Retorna True si hubo cambio persistible."""
    if outcome == "completed":
        if scope_id in state.completed:
            return False
        state.completed.add(scope_id)
        return True
    if outcome == "never_again":
        if scope_id in state.dismissed:
            return False
        state.dismissed.add(scope_id)
        return True
    return False


def reset_tour_state(state: TourState, scope_id: str | None = None) -> None:
    """Restablece un ámbito concreto o todos los mini-tours."""
    if scope_id is None:
        state.completed.clear()
        state.dismissed.clear()
    else:
        state.completed.discard(scope_id)
        state.dismissed.discard(scope_id)


def filter_steps(
    steps: Iterable[TourStep],
    query: str = "",
    section: str | None = None,
) -> list[TourStep]:
    """Filtra pasos por texto libre (todas las palabras) y/o sección."""
    terms = [t for t in query.casefold().split() if t]
    sec_norm = section.casefold() if (section and section.casefold() != "todas") else None
    out: list[TourStep] = []
    for step in steps:
        if sec_norm is not None and step.section.casefold() != sec_norm:
            continue
        if terms:
            haystack = step.search_text()
            if not all(t in haystack for t in terms):
                continue
        out.append(step)
    return out


def compute_card_position(
    target_rect: tuple[int, int, int, int] | None,
    card_size: tuple[int, int],
    bounds_size: tuple[int, int],
    preferred_side: str = "auto",
    margin: int = 16,
    gap: int = 14,
) -> tuple[int, int]:
    """Calcula (x, y) para la tarjeta dentro de bounds_size evitando solapar target_rect."""
    bw, bh = max(1, int(bounds_size[0])), max(1, int(bounds_size[1]))
    cw, ch = max(1, int(card_size[0])), max(1, int(card_size[1]))

    def _clamp(val: int, lo: int, hi: int) -> int:
        if hi < lo:
            return max(0, (bw - cw) // 2 if lo == margin else (bh - ch) // 2)
        return max(lo, min(hi, val))

    def _center() -> tuple[int, int]:
        return (
            max(0, (bw - cw) // 2),
            max(0, (bh - ch) // 2),
        )

    if target_rect is None:
        return _center()

    tx, ty, tw, th = target_rect
    if tw <= 0 or th <= 0:
        return _center()

    cx_center = tx + tw // 2 - cw // 2
    cy_center = ty + th // 2 - ch // 2

    candidates: dict[str, tuple[int, int, bool]] = {
        "bottom": (
            _clamp(cx_center, margin, bw - cw - margin),
            ty + th + gap,
            (ty + th + gap + ch + margin) <= bh,
        ),
        "top": (
            _clamp(cx_center, margin, bw - cw - margin),
            ty - gap - ch,
            (ty - gap - ch) >= margin,
        ),
        "right": (
            tx + tw + gap,
            _clamp(cy_center, margin, bh - ch - margin),
            (tx + tw + gap + cw + margin) <= bw,
        ),
        "left": (
            tx - gap - cw,
            _clamp(cy_center, margin, bh - ch - margin),
            (tx - gap - cw) >= margin,
        ),
    }

    order = ["bottom", "top", "right", "left"]
    if preferred_side in candidates:
        order.remove(preferred_side)
        order.insert(0, preferred_side)

    for side in order:
        x, y, fits = candidates[side]
        if fits:
            return (
                max(margin, min(x, max(margin, bw - cw - margin))),
                max(margin, min(y, max(margin, bh - ch - margin))),
            )

    return _center()


def _resolve_target_widget(host: Any, step: TourStep) -> Any:
    if step.target_getter is None:
        return None
    try:
        return step.target_getter(host)
    except Exception:
        _LOG.debug("Error resolviendo target del paso %s", step.step_id, exc_info=True)
        return None


def _resolve_tour_palette(host: Any) -> tuple[str, dict[str, str]]:
    """Reutiliza la paleta centralizada de theme.py con respaldo 60-30-10."""
    fallback = {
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
    }
    raw_theme = getattr(host, "app_theme", None) or getattr(host, "_theme", "night")
    raw_lower = str(raw_theme).strip().lower()
    try:
        from theme import THEMES, get_theme_palette  # noqa: PLC0415
        theme_name = raw_lower if raw_lower in THEMES else "night"
        pal = dict(fallback)
        pal.update(get_theme_palette(theme_name))
        return theme_name, pal
    except Exception:
        return "night", fallback


def _build_qt_overlay(
    host: Any,
    scope: TourScope,
    state_path: Path | str | None = None,
    on_finished: Callable[[str], None] | None = None,
) -> Any:
    from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import (
        QFrame,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    theme_name, pal = _resolve_tour_palette(host)
    scrim_alpha = 185 if _is_dark_theme(theme_name) else 145
    ring_color = QColor(pal["accent_fg"])
    ring_color.setAlpha(235)

    class _TourOverlay(QWidget):
        def __init__(self) -> None:
            super().__init__(host)
            self._host = host
            self._host_key = id(host)
            self._session = TourSession(scope)
            self._state_path = Path(state_path) if state_path is not None else None
            self._on_finished = on_finished
            self._closed = False
            self._target_rect: QRect | None = None
            self._target_missing = False

            self.setObjectName("ArfeXTourOverlay")
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setGeometry(host.rect())

            self._card = QFrame(self)
            self._card.setObjectName("ArfeXTourCard")
            self._card.setFixedWidth(360)
            self._card.setStyleSheet(
                f"#ArfeXTourCard {{"
                f"  background-color: {pal['surface']};"
                f"  color: {pal['text']};"
                f"  border: 1px solid {pal['border']};"
                f"  border-radius: 12px;"
                f"  font-family: 'Plus Jakarta Sans', sans-serif;"
                f"}}"
                f"#ArfeXTourCard QLabel {{ color: {pal['text']}; background: transparent; }}"
                f"#ArfeXTourCard QLabel#TourMeta {{ color: {pal['accent_fg']}; font-size: 11px; font-weight: 600; }}"
                f"#ArfeXTourCard QLabel#TourTitle {{"
                f"  color: {pal['text']}; font-family: 'Space Grotesk', 'Plus Jakarta Sans', sans-serif;"
                f"  font-size: 15px; font-weight: 700;"
                f"}}"
                f"#ArfeXTourCard QLabel#TourShortcut {{ color: {pal['text_muted']}; font-size: 11px; }}"
                f"#ArfeXTourCard QLabel#TourMissing {{ color: {pal['accent_fg']}; font-size: 11px; font-style: italic; }}"
                f"#ArfeXTourCard QPushButton {{"
                f"  background-color: {pal['bg']}; color: {pal['text']};"
                f"  border: 1px solid {pal['border']}; border-radius: 6px;"
                f"  padding: 5px 10px; font-size: 12px;"
                f"  font-family: 'Plus Jakarta Sans', sans-serif;"
                f"}}"
                f"#ArfeXTourCard QPushButton:hover {{ background-color: {pal['surface_hover']}; }}"
                f"#ArfeXTourCard QPushButton:disabled {{ color: {pal['text_muted']}; border-color: {pal['border']}; }}"
                f"#ArfeXTourCard QPushButton#TourPrimary {{"
                f"  background-color: {pal['accent']}; color: {pal['on_accent']};"
                f"  border-color: {pal['accent']}; font-weight: 600;"
                f"}}"
                f"#ArfeXTourCard QPushButton#TourPrimary:hover {{"
                f"  background-color: {pal['accent_hover']}; border-color: {pal['accent_hover']};"
                f"}}"
                f"#ArfeXTourCard QPushButton#TourPrimary:pressed {{"
                f"  background-color: {pal['accent_pressed']}; border-color: {pal['accent_pressed']};"
                f"}}"
                f"#ArfeXTourCard QPushButton#TourLink {{"
                f"  background: transparent; border: none; color: {pal['text_muted']}; padding: 4px 6px;"
                f"}}"
                f"#ArfeXTourCard QPushButton#TourLink:hover {{ color: {pal['text']}; }}"
            )

            root = QVBoxLayout(self._card)
            root.setContentsMargins(16, 14, 16, 14)
            root.setSpacing(8)

            self._meta_lbl = QLabel()
            self._meta_lbl.setObjectName("TourMeta")
            root.addWidget(self._meta_lbl)

            self._title_lbl = QLabel()
            self._title_lbl.setObjectName("TourTitle")
            self._title_lbl.setWordWrap(True)
            root.addWidget(self._title_lbl)

            self._desc_lbl = QLabel()
            self._desc_lbl.setWordWrap(True)
            root.addWidget(self._desc_lbl)

            self._shortcut_lbl = QLabel()
            self._shortcut_lbl.setObjectName("TourShortcut")
            root.addWidget(self._shortcut_lbl)

            self._missing_lbl = QLabel("Este control está oculto o pertenece a otra pestaña en este momento.")
            self._missing_lbl.setObjectName("TourMissing")
            self._missing_lbl.setWordWrap(True)
            root.addWidget(self._missing_lbl)

            btn_row = QHBoxLayout()
            btn_row.setSpacing(6)

            self._btn_skip = QPushButton("Saltar")
            self._btn_skip.setObjectName("TourLink")
            self._btn_skip.clicked.connect(self._on_skip)
            btn_row.addWidget(self._btn_skip)

            self._btn_never = QPushButton("No volver a mostrar")
            self._btn_never.setObjectName("TourLink")
            self._btn_never.clicked.connect(self._on_never_again)
            self._btn_never.setVisible(scope.auto_first_time)
            btn_row.addWidget(self._btn_never)

            btn_row.addStretch(1)

            self._btn_prev = QPushButton("Anterior")
            self._btn_prev.clicked.connect(self._on_prev)
            btn_row.addWidget(self._btn_prev)

            self._btn_next = QPushButton("Siguiente")
            self._btn_next.setObjectName("TourPrimary")
            self._btn_next.clicked.connect(self._on_next)
            btn_row.addWidget(self._btn_next)

            root.addLayout(btn_row)

            host.installEventFilter(self)
            self._render_step(run_prepare=True)
            self.show()
            self.raise_()
            self.setFocus()

        def eventFilter(self, obj: Any, event: Any) -> bool:
            if not self._closed and obj is self._host and event is not None:
                if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.LayoutRequest):
                    self.setGeometry(self._host.rect())
                    self._reposition()
            return super().eventFilter(obj, event)

        def keyPressEvent(self, event: Any) -> None:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self._on_skip()
                return
            if key in (Qt.Key.Key_Right, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._on_next()
                return
            if key == Qt.Key.Key_Left:
                self._on_prev()
                return
            super().keyPressEvent(event)

        def mousePressEvent(self, event: Any) -> None:
            event.accept()

        def _measure_target(self, step: TourStep) -> QRect | None:
            widget = _resolve_target_widget(self._host, step)
            if widget is None:
                return None
            try:
                if not hasattr(widget, "isVisible") or not widget.isVisible():
                    return None
                r = widget.rect()
                if r.isEmpty():
                    return None
                top_left = self.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0)))
                return QRect(top_left, r.size())
            except Exception:
                _LOG.debug("No se pudo medir widget para %s", step.step_id, exc_info=True)
                return None

        def _render_step(self, run_prepare: bool = False) -> None:
            step = self._session.current
            if run_prepare and step.prepare is not None:
                try:
                    step.prepare(self._host)
                except Exception:
                    _LOG.debug("prepare() falló en paso %s", step.step_id, exc_info=True)

            self._meta_lbl.setText(
                f"{self._session.scope.label} · {step.section} · Paso {self._session.index + 1} de {self._session.total}"
            )
            self._title_lbl.setText(step.title)
            self._desc_lbl.setText(step.description)
            if step.shortcut:
                self._shortcut_lbl.setText(f"Atajo: {step.shortcut}")
                self._shortcut_lbl.setVisible(True)
            else:
                self._shortcut_lbl.setVisible(False)

            self._btn_prev.setEnabled(not self._session.is_first)
            self._btn_next.setText("Finalizar" if self._session.is_last else "Siguiente")
            self._reposition()

        def _reposition(self) -> None:
            step = self._session.current
            rect = self._measure_target(step)
            self._target_rect = rect.adjusted(-6, -6, 6, 6) if rect is not None else None
            self._target_missing = (step.target_getter is not None and rect is None)
            self._missing_lbl.setVisible(self._target_missing)
            self._card.adjustSize()

            t_tuple = (
                (self._target_rect.x(), self._target_rect.y(), self._target_rect.width(), self._target_rect.height())
                if self._target_rect is not None else None
            )
            x, y = compute_card_position(
                t_tuple,
                (self._card.width(), self._card.height()),
                (self.width(), self.height()),
                preferred_side=step.preferred_side,
            )
            self._card.move(x, y)
            self.update()

        def paintEvent(self, _event: Any) -> None:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            backdrop = QPainterPath()
            backdrop.addRect(QRectF(self.rect()))
            if self._target_rect is not None:
                backdrop.setFillRule(Qt.FillRule.OddEvenFill)
                backdrop.addRoundedRect(QRectF(self._target_rect), 10.0, 10.0)
            painter.fillPath(backdrop, QColor(17, 18, 20, scrim_alpha))
            if self._target_rect is not None:
                pen = QPen(ring_color, 2.0)
                painter.setPen(pen)
                painter.drawRoundedRect(QRectF(self._target_rect), 10.0, 10.0)

        def _on_prev(self) -> None:
            self._session.prev_step()
            self._render_step(run_prepare=True)

        def _on_next(self) -> None:
            _, done = self._session.next_step()
            if done:
                self._finish("completed")
            else:
                self._render_step(run_prepare=True)

        def _on_skip(self) -> None:
            self._session.skip()
            self._finish("skipped")

        def _on_never_again(self) -> None:
            self._session.never_show_again()
            self._finish("never_again")

        def _finish(self, outcome: str) -> None:
            if self._closed:
                return
            self._closed = True
            if self._state_path is not None and outcome in ("completed", "never_again"):
                state = load_tour_state(self._state_path)
                if mark_tour_outcome(state, self._session.scope.scope_id, outcome):
                    try:
                        save_tour_state(self._state_path, state)
                    except Exception:
                        _LOG.warning("No se pudo guardar estado del tour.", exc_info=True)
            self._cleanup()
            if self._on_finished is not None:
                try:
                    self._on_finished(outcome)
                except Exception:
                    _LOG.exception("Error en callback on_finished del tour.")

        def close_silently(self) -> None:
            if self._closed:
                return
            self._closed = True
            self._cleanup()

        def _cleanup(self) -> None:
            ref = _ACTIVE_OVERLAYS.get(self._host_key)
            if ref is not None and ref() is self:
                _ACTIVE_OVERLAYS.pop(self._host_key, None)
            try:
                self._host.removeEventFilter(self)
            except RuntimeError:
                pass
            self.hide()
            self.deleteLater()

    return _TourOverlay()


def start_tour(
    host: Any,
    scope_or_id: TourScope | str,
    state_path: Path | str | None = None,
    on_finished: Callable[[str], None] | None = None,
) -> Any:
    """Inicia un tutorial guiado sobre host, cerrando cualquiera previo en esa ventana."""
    scope = get_scope(scope_or_id) if isinstance(scope_or_id, str) else scope_or_id
    if scope is None or not scope.steps:
        return None
    key = id(host)
    prev_ref = _ACTIVE_OVERLAYS.pop(key, None)
    prev = prev_ref() if prev_ref is not None else None
    if prev is not None:
        try:
            prev.close_silently()
        except Exception:
            pass
    overlay = _build_qt_overlay(host, scope, state_path=state_path, on_finished=on_finished)
    _ACTIVE_OVERLAYS[key] = weakref.ref(overlay)
    return overlay


def maybe_start_first_time_tour(
    host: Any,
    scope_or_id: TourScope | str,
    state_path: Path | str,
) -> Any:
    """Lanza el mini-tour solo si auto_first_time=True y aún no fue completado ni silenciado."""
    scope = get_scope(scope_or_id) if isinstance(scope_or_id, str) else scope_or_id
    if scope is None:
        return None
    state = load_tour_state(state_path)
    if not should_auto_show(scope, state):
        return None
    return start_tour(host, scope, state_path=state_path)


def show_button_guide(
    parent: Any,
    scopes: Sequence[TourScope] | None = None,
    state_path: Path | str | None = None,
    on_start_scope: Callable[[TourScope], None] | None = None,
) -> None:
    """Abre el diálogo buscable de referencia rápida de botones."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QComboBox,
        QDialog,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QTreeWidget,
        QTreeWidgetItem,
        QVBoxLayout,
    )

    available = tuple(scopes) if scopes is not None else list_scopes()
    all_steps = [s for sc in available for s in sc.steps]
    sections = ["Todas"] + sorted({s.section for s in all_steps})

    dlg = QDialog(parent)
    dlg.setWindowTitle("Guía de botones — ArfeX")
    dlg.resize(740, 480)

    layout = QVBoxLayout(dlg)
    top_row = QHBoxLayout()
    search_edit = QLineEdit()
    search_edit.setPlaceholderText("Buscar botón, función o atajo…")
    section_combo = QComboBox()
    section_combo.addItems(sections)
    top_row.addWidget(search_edit, 1)
    top_row.addWidget(section_combo)
    layout.addLayout(top_row)

    tree = QTreeWidget()
    tree.setHeaderLabels(["Botón / Control", "Sección", "Atajo", "Para qué sirve"])
    tree.setRootIsDecorated(False)
    tree.setAlternatingRowColors(True)
    tree.setColumnWidth(0, 175)
    tree.setColumnWidth(1, 120)
    tree.setColumnWidth(2, 95)
    layout.addWidget(tree, 1)

    status_lbl = QLabel()
    layout.addWidget(status_lbl)

    def _populate() -> None:
        tree.clear()
        matches = filter_steps(all_steps, search_edit.text(), section_combo.currentText())
        for st in matches:
            item = QTreeWidgetItem([st.title, st.section, st.shortcut or "—", st.description])
            item.setData(0, Qt.ItemDataRole.UserRole, st.scope)
            tree.addTopLevelItem(item)
        status_lbl.setText(f"{len(matches)} de {len(all_steps)} controles")

    search_edit.textChanged.connect(_populate)
    section_combo.currentTextChanged.connect(_populate)
    _populate()

    bottom = QHBoxLayout()
    if state_path is not None:
        btn_reset = QPushButton("Restablecer mini-tours")

        def _on_reset() -> None:
            st = load_tour_state(state_path)
            reset_tour_state(st)
            try:
                save_tour_state(state_path, st)
                status_lbl.setText("Mini-tours restablecidos: volverán a mostrarse la próxima vez.")
            except Exception:
                _LOG.warning("No se pudo restablecer tour_state.", exc_info=True)
                status_lbl.setText("No se pudieron restablecer las preferencias de mini-tours.")

        btn_reset.clicked.connect(_on_reset)
        bottom.addWidget(btn_reset)

    bottom.addStretch(1)

    if on_start_scope is not None and available:
        btn_launch = QPushButton("Iniciar tutorial guiado")

        def _launch() -> None:
            item = tree.currentItem()
            target_scope = get_scope(item.data(0, Qt.ItemDataRole.UserRole)) if item is not None else available[0]
            if target_scope is None:
                target_scope = available[0]
            dlg.accept()
            on_start_scope(target_scope)

        btn_launch.clicked.connect(_launch)
        bottom.addWidget(btn_launch)

    btn_close = QPushButton("Cerrar")
    btn_close.clicked.connect(dlg.accept)
    bottom.addWidget(btn_close)
    layout.addLayout(bottom)

    dlg.exec()
