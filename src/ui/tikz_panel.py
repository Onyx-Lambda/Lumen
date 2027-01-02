"""Panel visual interactivo de macros TikZ/pgfplots para economía (2D/3D)."""
from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import econ_tikz_macros as etm

try:
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    _HAS_MPL = True
except Exception:
    FigureCanvasQTAgg = None  # type: ignore[assignment]
    Figure = None  # type: ignore[assignment]
    _HAS_MPL = False

try:
    import pymupdf
    from PySide6.QtGui import QImage, QPixmap
    _HAS_FITZ = True
except Exception:
    pymupdf = None  # type: ignore[assignment]
    _HAS_FITZ = False

try:
    from PySide6.QtSvgWidgets import QSvgWidget
    _HAS_SVG = True
except Exception:
    QSvgWidget = None  # type: ignore[assignment]
    _HAS_SVG = False


class _TexCompileWorker(QThread):
    finished_ok = Signal(str, str)
    finished_err = Signal(str)

    def __init__(self, source: str, engine: str, cache_dir: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._source = source
        self._engine = engine
        self._cache_dir = cache_dir

    def run(self) -> None:
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            tools = etm.detect_tex_tools()
            use_svg = self._engine == "xelatex" and bool(tools.get("dvisvgm")) and _HAS_SVG and not _HAS_FITZ
            fmt = "svg" if use_svg else "pdf"
            key = etm.compute_cache_key(self._source, self._engine, fmt)
            cached = self._cache_dir / f"{key}.{fmt}"
            if cached.exists() and cached.stat().st_size > 0:
                self.finished_ok.emit(str(cached), fmt)
                return

            doc = etm.wrap_standalone(self._source, engine=self._engine)
            with tempfile.TemporaryDirectory(prefix="arfex_tikz_") as tmp:
                tex_path = Path(tmp) / "preview.tex"
                tex_path.write_text(doc, encoding="utf-8")
                cmd = etm.build_tex_command(self._engine, str(tex_path), tmp, to_xdv=use_svg)
                proc = subprocess.run(
                    cmd, cwd=tmp, capture_output=True, text=True, timeout=etm.DEFAULT_TIMEOUT_SECONDS
                )
                log_path = Path(tmp) / "preview.log"
                log_text = (
                    log_path.read_text(encoding="utf-8", errors="replace")
                    if log_path.exists()
                    else (proc.stdout + "\n" + proc.stderr)
                )
                if proc.returncode != 0:
                    self.finished_err.emit(etm.extract_tex_error(log_text))
                    return

                if use_svg:
                    xdv_path = Path(tmp) / "preview.xdv"
                    svg_tmp = Path(tmp) / "preview.svg"
                    sproc = subprocess.run(
                        etm.build_dvisvgm_command(str(xdv_path), str(svg_tmp)),
                        cwd=tmp, capture_output=True, text=True, timeout=etm.DEFAULT_TIMEOUT_SECONDS
                    )
                    if sproc.returncode != 0 or not svg_tmp.exists():
                        self.finished_err.emit(sproc.stderr.strip() or "dvisvgm no pudo generar SVG.")
                        return
                    cached.write_bytes(svg_tmp.read_bytes())
                else:
                    pdf_tmp = Path(tmp) / "preview.pdf"
                    if not pdf_tmp.exists():
                        self.finished_err.emit("El compilador terminó sin generar preview.pdf.")
                        return
                    cached.write_bytes(pdf_tmp.read_bytes())
                self.finished_ok.emit(str(cached), fmt)
        except subprocess.TimeoutExpired:
            self.finished_err.emit(f"Tiempo de espera agotado ({etm.DEFAULT_TIMEOUT_SECONDS}s) compilando LaTeX.")
        except Exception as exc:
            self.finished_err.emit(str(exc))


class _ExtraVarRow(QWidget):
    changed = Signal()
    removed = Signal(QWidget)

    def __init__(self, name: str = "Z", value: float = 2.0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.name_edit = QLineEdit(name)
        self.name_edit.setPlaceholderText("Z")
        self.name_edit.setFixedWidth(70)
        self.name_edit.textChanged.connect(self.changed.emit)

        self.val_spin = QDoubleSpinBox()
        self.val_spin.setRange(-10000.0, 10000.0)
        self.val_spin.setDecimals(3)
        self.val_spin.setSingleStep(0.5)
        self.val_spin.setValue(value)
        self.val_spin.valueChanged.connect(self.changed.emit)

        rm_btn = QPushButton("×")
        rm_btn.setFixedWidth(26)
        rm_btn.setToolTip("Eliminar variable")
        rm_btn.clicked.connect(lambda: self.removed.emit(self))

        row.addWidget(self.name_edit)
        row.addWidget(QLabel("="))
        row.addWidget(self.val_spin, 1)
        row.addWidget(rm_btn)

    def get_pair(self) -> tuple[str, float]:
        return self.name_edit.text().strip(), float(self.val_spin.value())


_EDGEWORTH_FPP_IDS = frozenset({
    "edgeworth_produccion_2d",
    "fpp_2d",
    "edgeworth_fpp_2d",
})

_NEW_ECON_MACRO_IDS = frozenset({
    "cournot_stackelberg_2d",
    "phillips_2d",
    "slutsky_hicks_2d",
})

_ARFEX_THEME_LABELS: tuple[tuple[str, str], ...] = (
    ("claro", "Claro (papel blanco)"),
    ("sepia", "Sepia (papel cálido)"),
    ("noche", "Noche (fondo oscuro)"),
)

_ARFEX_TOKEN_LABELS: tuple[tuple[str, str], ...] = (
    ("sector_x", "Sector X"),
    ("sector_y", "Sector Y"),
    ("contract", "Curva contrato"),
    ("lens", "Lente paretiana"),
    ("accent", "Punto A / radial"),
    ("efficient", "Punto E / TMT"),
    ("bg", "Fondo"),
    ("surface", "Superficie"),
    ("border", "Borde / ejes"),
    ("text", "Texto"),
    ("muted", "Cuadrícula / ref"),
)


def _clip_segment(
    x0: float,
    y0: float,
    slope: float,
    xmin: float,
    xmax: float,
    ymin: float,
    ymax: float,
    half_span: float,
) -> tuple[list[float], list[float]]:
    t_lo = max(-half_span, xmin - x0)
    t_hi = min(half_span, xmax - x0)
    if abs(slope) > 1e-12:
        ty1 = (ymin - y0) / slope
        ty2 = (ymax - y0) / slope
        t_lo = max(t_lo, min(ty1, ty2))
        t_hi = min(t_hi, max(ty1, ty2))
    if t_hi < t_lo:
        return [x0, x0], [y0, y0]
    return [x0 + t_lo, x0 + t_hi], [y0 + slope * t_lo, y0 + slope * t_hi]


def _contrast_fg(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "#111214"
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    return "#111214" if luma >= 145 else "#F4F1EA"


def _detect_arfex_theme_from_app() -> str:
    app = QApplication.instance()
    if app is None:
        return "claro"
    raw = app.property("arfex_theme")
    if isinstance(raw, str):
        key = raw.strip().lower()
        if key in ("night", "noche"):
            return "noche"
        if key == "sepia":
            return "sepia"
        if key in ("day", "claro"):
            return "claro"
    c = app.palette().color(QPalette.ColorRole.Window)
    luma = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    if luma < 90:
        return "noche"
    if luma < 175 or (c.red() - c.blue()) >= 20:
        return "sepia"
    return "claro"


def _tikz_badge_style(is_dark: bool, positive: bool) -> str:
    base = "padding: 3px 9px; border-radius: 10px; font-size: 11px; font-weight: 600;"
    if positive:
        if is_dark:
            return base + "background-color: rgba(208, 96, 115, 0.20); color: #D06073;"
        return base + "background-color: rgba(110, 20, 35, 0.12); color: #6E1423;"
    if is_dark:
        return base + "background-color: rgba(224, 159, 62, 0.20); color: #E09F3E;"
    return base + "background-color: rgba(217, 119, 6, 0.16); color: #B45309;"


class TikzEconomyPanel(QWidget):
    insert_requested = Signal(str)
    code_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, cache_dir: Path | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("ArfeX — Macros TikZ de Economía")
        self._cache_dir = cache_dir or (Path(tempfile.gettempdir()) / "arfex_tikz_cache")
        self._param_widgets: dict[str, QWidget] = {}
        self._param_labels: dict[str, QLabel] = {}
        self._extra_var_rows: list[_ExtraVarRow] = []
        self._worker: _TexCompileWorker | None = None
        self._last_info: dict[str, Any] | None = None
        self._last_code: str = ""
        self._loading_preset = False
        self._ask_suppression = False
        self._arfex_color_overrides: dict[str, str] = {}
        self._arfex_swatch_btns: dict[str, QPushButton] = {}
        self._arfex_theme_combo: QComboBox | None = None
        self._arfex_box: QGroupBox | None = None
        self._extra_box: QGroupBox | None = None

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(120)
        self._refresh_timer.timeout.connect(self._regenerate)

        self._build_ui()
        self._rebuild_macro_form()
        self._regenerate()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        banner = QFrame()
        banner.setObjectName("formulaBanner")
        banner.setStyleSheet(
            "#formulaBanner {"
            "  background-color: rgba(15, 118, 110, 0.08);"
            "  border: 1px solid rgba(15, 118, 110, 0.32);"
            "  border-radius: 8px;"
            "}"
        )
        b_layout = QVBoxLayout(banner)
        b_layout.setContentsMargins(12, 8, 12, 8)
        b_layout.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setSpacing(10)

        self._formula_lbl = QLabel("U(x, y) = A·x<sup>α</sup>·y<sup>β</sup>")
        self._formula_lbl.setTextFormat(Qt.TextFormat.RichText)
        self._formula_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        f_font = QFont()
        f_font.setPointSize(14)
        f_font.setBold(True)
        self._formula_lbl.setFont(f_font)
        self._formula_lbl.setWordWrap(True)

        self._homog_badge = QLabel("Homogénea")
        self._homog_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)

        copy_fn_btn = QPushButton("Copiar LaTeX")
        copy_fn_btn.setToolTip("Copiar la ecuación LaTeX de la función (y derivadas si están activadas).")
        copy_fn_btn.clicked.connect(self._copy_formula_latex)

        top_row.addWidget(self._formula_lbl, 1)
        top_row.addWidget(self._homog_badge)
        top_row.addWidget(copy_fn_btn)
        b_layout.addLayout(top_row)

        sub_row = QHBoxLayout()
        sub_row.setSpacing(12)
        self._deriv_preview_lbl = QLabel("")
        self._deriv_preview_lbl.setTextFormat(Qt.TextFormat.RichText)
        self._deriv_preview_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._deriv_preview_lbl.setWordWrap(True)
        self._deriv_preview_lbl.setStyleSheet("font-size: 12px;")

        self._quick_deriv_btn = QPushButton("+ Añadir las 2 derivadas")
        self._quick_deriv_btn.setVisible(False)
        self._quick_deriv_btn.clicked.connect(lambda: self._chk_include_derivs.setChecked(True))

        sub_row.addWidget(self._deriv_preview_lbl, 1)
        sub_row.addWidget(self._quick_deriv_btn)
        b_layout.addLayout(sub_row)

        self._error_lbl = QLabel("")
        self._error_lbl.setWordWrap(True)
        self._error_lbl.setVisible(False)
        self._error_lbl.setStyleSheet("color: #b45309; font-size: 11px; font-weight: 600;")
        b_layout.addWidget(self._error_lbl)

        root.addWidget(banner)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(0, 0, 6, 0)
        left_layout.setSpacing(8)

        macro_row = QHBoxLayout()
        macro_row.addWidget(QLabel("<b>Macro:</b>"))
        self._macro_combo = QComboBox()
        for m in etm.MACROS:
            self._macro_combo.addItem(f"[{m.dimension}] {m.title}", m.macro_id)
        self._macro_combo.setMaxVisibleItems(min(len(etm.MACROS), 20))
        self._macro_combo.currentIndexChanged.connect(self._on_macro_changed)
        macro_row.addWidget(self._macro_combo, 1)
        left_layout.addLayout(macro_row)

        not_box = QGroupBox("Notación y variables")
        not_grid = QGridLayout(not_box)
        not_grid.setContentsMargins(8, 8, 8, 8)
        not_grid.setHorizontalSpacing(6)
        not_grid.setVerticalSpacing(5)

        self._preset_combo = QComboBox()
        self._preset_combo.addItem("Consumidor: U(x, y)", "consumidor")
        self._preset_combo.addItem("Producción: Y(K, L)", "produccion")
        self._preset_combo.addItem("Beneficio: π(q₁, q₂)", "beneficio")
        self._preset_combo.addItem("Personalizado", "custom")
        self._preset_combo.currentIndexChanged.connect(self._on_notation_preset)

        not_grid.addWidget(QLabel("Esquema:"), 0, 0)
        not_grid.addWidget(self._preset_combo, 0, 1, 1, 3)

        self._fn_edit = self._make_sym_edit("U")
        self._vx_edit = self._make_sym_edit("x")
        self._vy_edit = self._make_sym_edit("y")
        self._scale_edit = self._make_sym_edit("A")
        self._expx_edit = self._make_sym_edit(r"\alpha")
        self._expy_edit = self._make_sym_edit(r"\beta")
        self._px_edit = self._make_sym_edit("p_x")
        self._py_edit = self._make_sym_edit("p_y")
        self._budget_edit = self._make_sym_edit("M")

        not_grid.addWidget(QLabel("Función:"), 1, 0)
        not_grid.addWidget(self._fn_edit, 1, 1)
        not_grid.addWidget(QLabel("Escala:"), 1, 2)
        not_grid.addWidget(self._scale_edit, 1, 3)
        not_grid.addWidget(QLabel("Var 1:"), 2, 0)
        not_grid.addWidget(self._vx_edit, 2, 1)
        not_grid.addWidget(QLabel("Var 2:"), 2, 2)
        not_grid.addWidget(self._vy_edit, 2, 3)
        not_grid.addWidget(QLabel("Exp. v₁:"), 3, 0)
        not_grid.addWidget(self._expx_edit, 3, 1)
        not_grid.addWidget(QLabel("Exp. v₂:"), 3, 2)
        not_grid.addWidget(self._expy_edit, 3, 3)
        not_grid.addWidget(QLabel("Coef/p₁:"), 4, 0)
        not_grid.addWidget(self._px_edit, 4, 1)
        not_grid.addWidget(QLabel("Coef/p₂:"), 4, 2)
        not_grid.addWidget(self._py_edit, 4, 3)
        not_grid.addWidget(QLabel("Presup.:"), 5, 0)
        not_grid.addWidget(self._budget_edit, 5, 1)

        left_layout.addWidget(not_box)

        self._params_box = QGroupBox("Parámetros")
        self._params_form = QFormLayout(self._params_box)
        self._params_form.setContentsMargins(8, 8, 8, 8)
        self._params_form.setSpacing(6)
        left_layout.addWidget(self._params_box)

        self._arfex_box = QGroupBox("Paleta ArfeX (editable)")
        l_vbox = QVBoxLayout(self._arfex_box)
        l_vbox.setContentsMargins(8, 8, 8, 8)
        l_vbox.setSpacing(6)

        l_grid = QGridLayout()
        l_grid.setSpacing(4)
        for idx, (tok, tok_label) in enumerate(_ARFEX_TOKEN_LABELS):
            btn = QPushButton(tok_label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Cambiar color «{tok_label}» ({tok})")
            btn.clicked.connect(lambda _checked=False, t=tok: self._pick_arfex_color(t))
            self._arfex_swatch_btns[tok] = btn
            l_grid.addWidget(btn, idx // 2, idx % 2)
        l_vbox.addLayout(l_grid)

        l_actions = QHBoxLayout()
        l_actions.setSpacing(4)
        btn_sync = QPushButton("Usar tema de ArfeX")
        btn_sync.setToolTip("Sincroniza con el tema claro/sepia/noche actual de la app.")
        btn_sync.clicked.connect(self._sync_arfex_theme_from_app)
        btn_reset = QPushButton("Restablecer")
        btn_reset.setToolTip("Vuelve a los colores por defecto del tema elegido.")
        btn_reset.clicked.connect(self._reset_arfex_colors)
        l_actions.addWidget(btn_sync, 1)
        l_actions.addWidget(btn_reset)
        l_vbox.addLayout(l_actions)
        self._arfex_box.setVisible(False)
        left_layout.addWidget(self._arfex_box)

        self._extra_box = QGroupBox("+ Término extra (no homogéneo) y variables adicionales")
        ex_layout = QVBoxLayout(self._extra_box)
        ex_layout.setContentsMargins(8, 8, 8, 8)
        ex_layout.setSpacing(6)

        self._extra_term_edit = QLineEdit()
        self._extra_term_edit.setPlaceholderText("ej. 0.5*K + g*Z + 2  (vacío = sin término extra)")
        self._extra_term_edit.textChanged.connect(self._schedule_refresh)
        ex_layout.addWidget(self._extra_term_edit)

        quick_row = QHBoxLayout()
        quick_row.setSpacing(4)
        self._qbtn_const = QPushButton("+ 2")
        self._qbtn_const.clicked.connect(lambda: self._append_extra_term("2"))
        self._qbtn_x = QPushButton("+ 0.5·x")
        self._qbtn_x.clicked.connect(self._append_extra_var1)
        self._qbtn_y = QPushButton("+ 0.5·y")
        self._qbtn_y.clicked.connect(self._append_extra_var2)
        self._qbtn_z = QPushButton("+ g·Z")
        self._qbtn_z.clicked.connect(self._append_extra_exo)
        qbtn_clr = QPushButton("Limpiar")
        qbtn_clr.clicked.connect(self._clear_extra)
        for b in (self._qbtn_const, self._qbtn_x, self._qbtn_y, self._qbtn_z, qbtn_clr):
            quick_row.addWidget(b)
        ex_layout.addLayout(quick_row)

        self._extra_vars_layout = QVBoxLayout()
        self._extra_vars_layout.setSpacing(4)
        ex_layout.addLayout(self._extra_vars_layout)

        add_var_btn = QPushButton("+ Añadir variable extra (ceteris paribus)")
        add_var_btn.clicked.connect(lambda: self._add_extra_var_row("Z", 2.0))
        ex_layout.addWidget(add_var_btn)
        left_layout.addWidget(self._extra_box)

        deriv_box = QGroupBox("Derivadas parciales")
        d_layout = QVBoxLayout(deriv_box)
        d_layout.setContentsMargins(8, 8, 8, 8)
        d_layout.setSpacing(4)

        self._chk_include_derivs = QCheckBox("Incluir las dos derivadas (∂F/∂v₁ y ∂F/∂v₂)")
        self._chk_include_derivs.setToolTip("Añade un bloque align* debajo de \\end{tikzpicture}.")
        self._chk_include_derivs.toggled.connect(self._schedule_refresh)

        self._chk_derivs_in_plot = QCheckBox("Mostrar también dentro de la gráfica TikZ")
        self._chk_derivs_in_plot.toggled.connect(self._schedule_refresh)

        self._chk_ask_derivs = QCheckBox("Preguntar al insertar si faltan las 2 derivadas")
        self._chk_ask_derivs.setChecked(True)

        d_layout.addWidget(self._chk_include_derivs)
        d_layout.addWidget(self._chk_derivs_in_plot)
        d_layout.addWidget(self._chk_ask_derivs)
        left_layout.addWidget(deriv_box)

        left_layout.addStretch(1)
        left_scroll.setWidget(left_container)
        splitter.addWidget(left_scroll)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(6, 0, 0, 0)
        right_layout.setSpacing(6)

        self._tabs = QTabWidget()
        right_layout.addWidget(self._tabs, 1)

        self._code_edit = QPlainTextEdit()
        self._code_edit.setReadOnly(True)
        mono = QFont("Monospace")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(10)
        self._code_edit.setFont(mono)
        self._tabs.addTab(self._code_edit, "Código TikZ / LaTeX")

        mpl_tab = QWidget()
        mpl_layout = QVBoxLayout(mpl_tab)
        if _HAS_MPL:
            self._mpl_fig = Figure(figsize=(5.5, 4.4), dpi=100)
            self._mpl_canvas = FigureCanvasQTAgg(self._mpl_fig)
            mpl_layout.addWidget(self._mpl_canvas, 1)
        else:
            self._mpl_fig = None
            self._mpl_canvas = None
            lbl = QLabel("Instala matplotlib para ver la vista previa instantánea aquí.")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            mpl_layout.addWidget(lbl, 1)
        self._tabs.addTab(mpl_tab, "Vista previa rápida")

        tex_tab = QWidget()
        tex_layout = QVBoxLayout(tex_tab)
        ctrl_row = QHBoxLayout()
        tools = etm.detect_tex_tools()
        self._engine_combo = QComboBox()
        for eng in etm.SUPPORTED_ENGINES:
            if tools.get(eng):
                self._engine_combo.addItem(eng, eng)
        if self._engine_combo.count() == 0:
            self._engine_combo.addItem("(sin compilador TeX)", "")
        self._compile_btn = QPushButton("Compilar vista previa TeX")
        self._compile_btn.setEnabled(bool(etm.pick_default_engine(tools)))
        self._compile_btn.clicked.connect(self._compile_tex_preview)
        ctrl_row.addWidget(QLabel("Motor:"))
        ctrl_row.addWidget(self._engine_combo)
        ctrl_row.addWidget(self._compile_btn)
        ctrl_row.addStretch(1)
        tex_layout.addLayout(ctrl_row)

        self._tex_status = QLabel("Pulsa «Compilar vista previa TeX» para renderizar el TikZ real.")
        self._tex_status.setWordWrap(True)
        tex_layout.addWidget(self._tex_status)

        self._tex_img_lbl = QLabel("")
        self._tex_img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._tex_img_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        tex_layout.addWidget(self._tex_img_lbl, 1)

        self._svg_widget = QSvgWidget() if _HAS_SVG else None
        if self._svg_widget is not None:
            self._svg_widget.setVisible(False)
            tex_layout.addWidget(self._svg_widget, 1)
        self._tabs.addTab(tex_tab, "TeX compilado")

        actions = QHBoxLayout()
        copy_btn = QPushButton("Copiar código")
        copy_btn.clicked.connect(self._copy_code)
        insert_btn = QPushButton("Insertar en editor")
        insert_btn.setStyleSheet(
            "QPushButton { background-color: #6E1423; color: #F4F1EA; border: 1px solid #84192B; "
            "font-weight: 600; padding: 5px 14px; border-radius: 6px; }"
            "QPushButton:hover { background-color: #84192B; }"
            "QPushButton:pressed { background-color: #570F1B; }"
        )
        insert_btn.clicked.connect(self._on_insert_clicked)
        actions.addStretch(1)
        actions.addWidget(copy_btn)
        actions.addWidget(insert_btn)
        right_layout.addLayout(actions)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([380, 700])

    def _make_sym_edit(self, default: str) -> QLineEdit:
        ed = QLineEdit(default)
        ed.setMaximumWidth(86)
        ed.textChanged.connect(self._on_notation_edited)
        return ed

    def _on_notation_preset(self) -> None:
        key = self._preset_combo.currentData()
        if key not in etm.NOTATION_PRESETS:
            return
        preset = etm.NOTATION_PRESETS[key]
        self._loading_preset = True
        try:
            self._fn_edit.setText(preset.fn_name)
            self._vx_edit.setText(preset.var_x)
            self._vy_edit.setText(preset.var_y)
            self._scale_edit.setText(preset.scale_sym)
            self._expx_edit.setText(preset.exp_x_sym)
            self._expy_edit.setText(preset.exp_y_sym)
            self._px_edit.setText(preset.price_x_sym)
            self._py_edit.setText(preset.price_y_sym)
            self._budget_edit.setText(preset.budget_sym)
        finally:
            self._loading_preset = False
        self._update_dynamic_labels()
        self._schedule_refresh()

    def _on_notation_edited(self) -> None:
        if self._loading_preset:
            return
        if self._preset_combo.currentData() != "custom":
            self._preset_combo.blockSignals(True)
            idx = self._preset_combo.findData("custom")
            if idx >= 0:
                self._preset_combo.setCurrentIndex(idx)
            self._preset_combo.blockSignals(False)
        self._update_dynamic_labels()
        self._schedule_refresh()

    def _current_notation(self) -> etm.Notation:
        def safe(val: str, fb: str) -> str:
            return val.strip() or fb

        return etm.Notation(
            fn_name=safe(self._fn_edit.text(), "U"),
            var_x=safe(self._vx_edit.text(), "x"),
            var_y=safe(self._vy_edit.text(), "y"),
            scale_sym=safe(self._scale_edit.text(), "A"),
            exp_x_sym=safe(self._expx_edit.text(), r"\alpha"),
            exp_y_sym=safe(self._expy_edit.text(), r"\beta"),
            rho_sym=r"\rho",
            price_x_sym=safe(self._px_edit.text(), "p_x"),
            price_y_sym=safe(self._py_edit.text(), "p_y"),
            budget_sym=safe(self._budget_edit.text(), "M"),
        )

    def _on_macro_changed(self) -> None:
        self._rebuild_macro_form()
        self._schedule_refresh()

    def _is_edgeworth_macro(self, macro_id: str | None) -> bool:
        return bool(macro_id in _EDGEWORTH_FPP_IDS)

    def _is_new_econ_macro(self, macro_id: str | None) -> bool:
        return bool(macro_id in _NEW_ECON_MACRO_IDS)

    def _uses_arfex_palette(self, macro_id: str | None) -> bool:
        return self._is_edgeworth_macro(macro_id) or self._is_new_econ_macro(macro_id)

    def _current_arfex_theme(self) -> str:
        if self._arfex_theme_combo is not None:
            val = self._arfex_theme_combo.currentData()
            if isinstance(val, str) and val in etm.ARFEX_THEMES:
                return val
        return "claro"

    def _on_arfex_theme_changed(self) -> None:
        self._refresh_arfex_swatches()
        self._schedule_refresh()

    def _sync_arfex_theme_from_app(self) -> None:
        target = _detect_arfex_theme_from_app()
        self._arfex_color_overrides.clear()
        if self._arfex_theme_combo is not None:
            idx = self._arfex_theme_combo.findData(target)
            if idx >= 0:
                if self._arfex_theme_combo.currentIndex() == idx:
                    self._refresh_arfex_swatches()
                    self._schedule_refresh()
                else:
                    self._arfex_theme_combo.setCurrentIndex(idx)
                return
        self._refresh_arfex_swatches()
        self._schedule_refresh()

    def _pick_arfex_color(self, token: str) -> None:
        pal = etm.get_arfex_palette(self._current_arfex_theme(), self._arfex_color_overrides)
        initial = QColor(pal.get(token, "#6E1423"))
        chosen = QColorDialog.getColor(initial, self, f"Color ArfeX: {token}")
        if not chosen.isValid():
            return
        self._arfex_color_overrides[token] = chosen.name().upper()
        self._refresh_arfex_swatches()
        self._schedule_refresh()

    def _reset_arfex_colors(self) -> None:
        self._arfex_color_overrides.clear()
        self._refresh_arfex_swatches()
        self._schedule_refresh()

    def _refresh_arfex_swatches(self) -> None:
        if not self._arfex_swatch_btns:
            return
        pal = etm.get_arfex_palette(self._current_arfex_theme(), self._arfex_color_overrides)
        for tok, tok_label in _ARFEX_TOKEN_LABELS:
            btn = self._arfex_swatch_btns.get(tok)
            if btn is None:
                continue
            hex_c = pal.get(tok, "#888888")
            fg = _contrast_fg(hex_c)
            mark = " *" if tok in self._arfex_color_overrides else ""
            btn.setText(f"{tok_label}{mark}")
            btn.setToolTip(f"{tok_label} ({tok}): {hex_c}")
            btn.setStyleSheet(
                f"background-color: {hex_c}; color: {fg}; "
                "border: 1px solid rgba(128, 128, 128, 0.55); "
                "border-radius: 5px; padding: 4px 6px; font-size: 11px; font-weight: 600;"
            )

    def _rebuild_macro_form(self) -> None:
        prev_theme = self._current_arfex_theme() if self._arfex_theme_combo is not None else None

        while self._params_form.rowCount() > 0:
            self._params_form.removeRow(0)
        self._param_widgets.clear()
        self._param_labels.clear()
        self._arfex_theme_combo = None

        macro = etm.MACROS_BY_ID[self._macro_combo.currentData()]
        is_ef = self._uses_arfex_palette(macro.macro_id)
        notation = self._current_notation()

        for pr in macro.params:
            lbl = QLabel(etm.format_param_label(pr.label, notation) + ":")
            if is_ef and pr.key == "theme":
                combo = QComboBox()
                for t_key, t_label in _ARFEX_THEME_LABELS:
                    if t_key in etm.ARFEX_THEMES:
                        combo.addItem(t_label, t_key)
                wanted = prev_theme or _detect_arfex_theme_from_app() or str(pr.default)
                idx = combo.findData(wanted)
                combo.setCurrentIndex(idx if idx >= 0 else 0)
                combo.currentIndexChanged.connect(self._on_arfex_theme_changed)
                self._arfex_theme_combo = combo
                w: QWidget = combo
            elif pr.kind == "float":
                w = QDoubleSpinBox()
                w.setRange(pr.min_value if pr.min_value is not None else -1e6, pr.max_value if pr.max_value is not None else 1e6)
                w.setDecimals(2)
                w.setSingleStep(0.1)
                w.setValue(float(pr.default))
                w.valueChanged.connect(self._schedule_refresh)
            elif pr.kind == "int":
                w = QSpinBox()
                w.setRange(int(pr.min_value or 2), int(pr.max_value or 200))
                w.setValue(int(pr.default))
                w.valueChanged.connect(self._schedule_refresh)
            elif pr.kind == "bool":
                w = QCheckBox()
                w.setChecked(bool(pr.default))
                w.toggled.connect(self._schedule_refresh)
            else:
                w = QLineEdit(str(pr.default))
                w.setPlaceholderText("ej. A * K^alpha * L^beta + 0.3*K")
                w.textChanged.connect(self._schedule_refresh)
            self._param_widgets[pr.key] = w
            self._param_labels[pr.key] = lbl
            self._params_form.addRow(lbl, w)

        if self._arfex_box is not None:
            self._arfex_box.setVisible(is_ef)
        if self._extra_box is not None:
            self._extra_box.setVisible(not is_ef)
        self._chk_derivs_in_plot.setVisible(not is_ef)
        if is_ef:
            self._refresh_arfex_swatches()

        self._update_dynamic_labels()

    def _update_dynamic_labels(self) -> None:
        try:
            n = self._current_notation()
        except Exception:
            return
        macro = etm.MACROS_BY_ID[self._macro_combo.currentData()]
        for pr in macro.params:
            lbl = self._param_labels.get(pr.key)
            if lbl is not None:
                try:
                    lbl.setText(etm.format_param_label(pr.label, n) + ":")
                except Exception:
                    pass
        vx_p, vy_p, fn_p = etm._sym_to_plain(n.var_x), etm._sym_to_plain(n.var_y), etm._sym_to_plain(n.fn_name)
        self._qbtn_x.setText(f"+ 0.5·{vx_p}")
        self._qbtn_y.setText(f"+ 0.5·{vy_p}")
        if self._is_edgeworth_macro(macro.macro_id):
            self._chk_include_derivs.setText("Incluir resumen numérico (TMST, TMT y eficiencia radial)")
        elif macro.macro_id == "cournot_stackelberg_2d":
            self._chk_include_derivs.setText("Incluir resumen numérico (Nash, Stackelberg y beneficios)")
        elif macro.macro_id == "phillips_2d":
            self._chk_include_derivs.setText("Incluir resumen numérico (puntos A/B/C y razón de sacrificio)")
        elif macro.macro_id == "slutsky_hicks_2d":
            self._chk_include_derivs.setText("Incluir resumen numérico (cestas A/B/C, ES y ER)")
        else:
            self._chk_include_derivs.setText(f"Incluir las dos derivadas (∂{fn_p}/∂{vx_p} y ∂{fn_p}/∂{vy_p})")

    def _add_extra_var_row(self, name: str = "Z", value: float = 2.0) -> None:
        if any(r.get_pair()[0] == name for r in self._extra_var_rows):
            return
        row = _ExtraVarRow(name, value, self)
        row.changed.connect(self._schedule_refresh)
        row.removed.connect(self._remove_extra_var_row)
        self._extra_var_rows.append(row)
        self._extra_vars_layout.addWidget(row)
        self._schedule_refresh()

    def _remove_extra_var_row(self, widget: QWidget) -> None:
        if widget in self._extra_var_rows:
            self._extra_var_rows.remove(widget)  # type: ignore[arg-type]
        self._extra_vars_layout.removeWidget(widget)
        widget.deleteLater()
        self._schedule_refresh()

    def _append_extra_term(self, fragment: str) -> None:
        cur = self._extra_term_edit.text().strip()
        self._extra_term_edit.setText(fragment if not cur else f"{cur} + {fragment}")

    def _append_extra_var1(self) -> None:
        self._append_extra_term(f"0.5*{etm._sym_to_ident(self._current_notation().var_x, 'x')}")

    def _append_extra_var2(self) -> None:
        self._append_extra_term(f"0.5*{etm._sym_to_ident(self._current_notation().var_y, 'y')}")

    def _append_extra_exo(self) -> None:
        self._add_extra_var_row("g", 0.5)
        self._add_extra_var_row("Z", 2.0)
        self._append_extra_term("g*Z")

    def _clear_extra(self) -> None:
        self._extra_term_edit.clear()
        for row in list(self._extra_var_rows):
            self._remove_extra_var_row(row)

    def _collect_params(self) -> dict[str, Any]:
        is_ef = self._uses_arfex_palette(self._macro_combo.currentData())
        params: dict[str, Any] = {
            "notation": self._current_notation(),
            "extra_term": "" if is_ef else self._extra_term_edit.text().strip(),
            "extra_vars": {} if is_ef else {name: val for row in self._extra_var_rows for name, val in [row.get_pair()] if name},
            "include_derivatives": self._chk_include_derivs.isChecked(),
            "include_derivs_in_plot": False if is_ef else self._chk_derivs_in_plot.isChecked(),
        }
        for key, w in self._param_widgets.items():
            if isinstance(w, QDoubleSpinBox):
                params[key] = float(w.value())
            elif isinstance(w, QSpinBox):
                params[key] = int(w.value())
            elif isinstance(w, QCheckBox):
                params[key] = bool(w.isChecked())
            elif isinstance(w, QComboBox):
                params[key] = str(w.currentData())
            elif isinstance(w, QLineEdit):
                params[key] = w.text().strip()
        if is_ef and self._arfex_color_overrides:
            params["arfex_colors"] = dict(self._arfex_color_overrides)
        return params

    def _schedule_refresh(self) -> None:
        self._refresh_timer.start()

    def _regenerate(self) -> None:
        self._refresh_timer.stop()
        macro_id = self._macro_combo.currentData()
        try:
            params = self._collect_params()
            info = etm.describe_macro(macro_id, params)
            code = etm.generate_macro(macro_id, params)
        except Exception as exc:
            self._error_lbl.setText(f"⚠ {exc}")
            self._error_lbl.setVisible(True)
            return

        self._error_lbl.setVisible(False)
        self._last_info = info
        self._last_code = code

        mpl_data: dict[str, Any] | None = None
        is_ef = self._is_edgeworth_macro(macro_id)
        if is_ef:
            try:
                mpl_data = etm.sample_for_matplotlib(macro_id, params, grid_n=28, quiver_n=8)
            except Exception:
                mpl_data = None
            ed = mpl_data.get("edgeworth") if isinstance(mpl_data, dict) else None
            n_cur = info["notation"]
            fn_p = etm._sym_to_plain(n_cur.fn_name)
            if isinstance(ed, dict):
                self._formula_lbl.setText(
                    f"A({ed['k0']:.2f}, {ed['l0']:.2f}) &rarr; (X={ed['x0']:.2f}, {fn_p}={ed['y0']:.2f})"
                )
                eff_pct = 100.0 * ed["efficiency"]
                _win = self.window()
                _is_dark = bool(_win._dark) if (_win is not None and hasattr(_win, "_dark")) else (_detect_arfex_theme_from_app() == "noche")
                if ed["is_efficient"]:
                    self._homog_badge.setText(f"Pareto-eficiente · {eff_pct:.1f}%")
                    self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, True))
                else:
                    self._homog_badge.setText(f"Ineficiente · Ef. radial {eff_pct:.1f}%")
                    self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, False))
                self._homog_badge.setToolTip(info.get("homogeneity_label", ""))
                self._deriv_preview_lbl.setText(
                    f"<b>TMST<sup>X</sup></b> = {ed['tmst_x']:.3f} &nbsp;|&nbsp; "
                    f"<b>TMST<sup>Y</sup></b> = {ed['tmst_y']:.3f} &nbsp;|&nbsp; "
                    f"<b>TMT(E)</b> = {ed['tmt_xy']:.3f} &nbsp;|&nbsp; "
                    f"E({ed['x_eff']:.2f}, {ed['y_eff']:.2f})"
                )
            else:
                self._formula_lbl.setText(info.get("formula_num_html") or info.get("homogeneity_label", ""))
                self._homog_badge.setText(info.get("homogeneity_label", ""))
                self._deriv_preview_lbl.setText("")

            if self._chk_include_derivs.isChecked():
                self._quick_deriv_btn.setVisible(False)
            else:
                self._quick_deriv_btn.setText("+ Añadir bloque TMST / TMT")
                self._quick_deriv_btn.setVisible(True)
        elif self._is_new_econ_macro(macro_id):
            try:
                mpl_data = etm.sample_for_matplotlib(macro_id, params, grid_n=28, quiver_n=8)
            except Exception:
                mpl_data = None
            _win = self.window()
            _is_dark = bool(_win._dark) if (_win is not None and hasattr(_win, "_dark")) else (_detect_arfex_theme_from_app() == "noche")
            self._homog_badge.setToolTip(info.get("homogeneity_label", ""))
            if macro_id == "cournot_stackelberg_2d" and isinstance(mpl_data, dict) and isinstance(mpl_data.get("cournot"), dict):
                cd = mpl_data["cournot"]
                self._formula_lbl.setText(
                    f"P(Q) = {cd['a']:.1f} &minus; {cd['b']:.2f}(q<sub>1</sub> + q<sub>2</sub>) &nbsp;|&nbsp; "
                    f"c<sub>1</sub>={cd['c1']:.1f}, c<sub>2</sub>={cd['c2']:.1f}"
                )
                self._homog_badge.setText(f"Nash: {cd['nash_regime']} · Stack.: {cd['stack_regime']}")
                self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, True))
                self._deriv_preview_lbl.setText(
                    f"<b>N</b>({cd['q1_n']:.2f}, {cd['q2_n']:.2f}) P={cd['P_n']:.2f} "
                    f"(π<sub>1</sub>={cd['pi1_n']:.1f}, π<sub>2</sub>={cd['pi2_n']:.1f}) &nbsp;|&nbsp; "
                    f"<b>S</b>({cd['q1_s']:.2f}, {cd['q2_s']:.2f}) P={cd['P_s']:.2f} "
                    f"(π<sub>1</sub>={cd['pi1_s']:.1f}, π<sub>2</sub>={cd['pi2_s']:.1f})"
                )
                quick_txt = "+ Añadir resumen Nash / Stackelberg"
            elif macro_id == "phillips_2d" and isinstance(mpl_data, dict) and isinstance(mpl_data.get("phillips"), dict):
                pd = mpl_data["phillips"]
                self._formula_lbl.setText(
                    f"&pi;<sub>t</sub> = {pd['pi_e']:.1f} &minus; {pd['alpha']:.2f}(u<sub>t</sub> &minus; {pd['u_n']:.1f}) "
                    f"+ ({pd['shock']:+.1f})"
                )
                self._homog_badge.setText(f"uₙ = {pd['u_n']:.1f}% · Sacrificio = {pd['sacrifice_ratio']:.2f}")
                self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, True))
                self._deriv_preview_lbl.setText(
                    f"<b>A</b>({pd['pt_a'][0]:.2f}, {pd['pt_a'][1]:.2f}%) &nbsp;|&nbsp; "
                    f"<b>B</b>({pd['pt_b'][0]:.2f}, {pd['pt_b'][1]:.2f}%) &nbsp;|&nbsp; "
                    f"<b>C</b>({pd['pt_c'][0]:.2f}, {pd['pt_c'][1]:.2f}%)"
                )
                quick_txt = "+ Añadir resumen CP / LP"
            elif macro_id == "slutsky_hicks_2d" and isinstance(mpl_data, dict) and isinstance(mpl_data.get("slutsky"), dict):
                sd = mpl_data["slutsky"]
                self._formula_lbl.setText(
                    f"U(x,y) = x<sup>{sd['alpha']:.2f}</sup> y<sup>{sd['beta']:.2f}</sup> &nbsp;|&nbsp; "
                    f"p<sub>x</sub>: {sd['px0']:.2f} &rarr; {sd['px1']:.2f}, M={sd['income']:.1f}"
                )
                self._homog_badge.setText(f"ET = {sd['et_x']:+.3f} · {sd['method']}")
                self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, True))
                self._deriv_preview_lbl.setText(
                    f"<b>Hicks:</b> ES={sd['es_h']:+.3f}, ER={sd['er_h']:+.3f} (M<sub>H</sub>={sd['m_h']:.2f}) &nbsp;|&nbsp; "
                    f"<b>Slutsky:</b> ES={sd['es_s']:+.3f}, ER={sd['er_s']:+.3f} (M<sub>S</sub>={sd['m_s']:.2f})"
                )
                quick_txt = "+ Añadir resumen Slutsky / Hicks"
            else:
                self._formula_lbl.setText(info.get("formula_num_html", ""))
                self._homog_badge.setText(info.get("homogeneity_label", ""))
                self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, bool(info.get("is_homogeneous"))))
                self._deriv_preview_lbl.setText("")
                quick_txt = "+ Añadir resumen numérico"
            if self._chk_include_derivs.isChecked():
                self._quick_deriv_btn.setVisible(False)
            else:
                self._quick_deriv_btn.setText(quick_txt)
                self._quick_deriv_btn.setVisible(True)
        else:
            self._formula_lbl.setText(info["formula_num_html"])
            self._homog_badge.setText(info["homogeneity_label"])
            self._homog_badge.setToolTip("")
            _win = self.window()
            _is_dark = bool(_win._dark) if (_win is not None and hasattr(_win, "_dark")) else (_detect_arfex_theme_from_app() == "noche")
            self._homog_badge.setStyleSheet(_tikz_badge_style(_is_dark, bool(info["is_homogeneous"])))

            if self._chk_include_derivs.isChecked():
                self._deriv_preview_lbl.setText(
                    f"<b>Derivadas:</b> &nbsp; {info['dx_html']} &nbsp;&nbsp;|&nbsp;&nbsp; {info['dy_html']}"
                )
                self._quick_deriv_btn.setVisible(False)
            else:
                self._deriv_preview_lbl.setText(f"<i>Forma general:</i> {info['formula_html']}")
                n_cur = info["notation"]
                fn_p = etm._sym_to_plain(n_cur.fn_name)
                vx_p = etm._sym_to_plain(n_cur.var_x)
                vy_p = etm._sym_to_plain(n_cur.var_y)
                self._quick_deriv_btn.setText(f"+ Añadir ∂{fn_p}/∂{vx_p} y ∂{fn_p}/∂{vy_p}")
                self._quick_deriv_btn.setVisible(True)

        self._code_edit.setPlainText(code)
        self.code_changed.emit(code)
        self._update_matplotlib_preview(macro_id, params, precomputed_data=mpl_data)

    def _draw_edgeworth_ax(self, ax: Any, d: dict[str, Any], data: dict[str, Any], params: dict[str, Any]) -> None:
        pal = d["palette"]
        k_bar, l_bar = d["k_bar"], d["l_bar"]
        k0, l0 = d["k0"], d["l0"]
        ke, le = d["k_eff"], d["l_eff"]
        vx_p, vy_p, fn_p = data["xlabel"], data["ylabel"], data["zlabel"]

        ax.set_facecolor(pal["bg"])
        for sp in ax.spines.values():
            sp.set_color(pal["border"])
            sp.set_linewidth(1.0)
        ax.tick_params(colors=pal["text"], labelsize=7)
        ax.grid(True, color=pal["muted"], alpha=0.25, linewidth=0.6)

        if bool(params.get("show_lens", True)) and len(d["pareto_lens"]) >= 4:
            ax.fill(
                [pt[0] for pt in d["pareto_lens"]],
                [pt[1] for pt in d["pareto_lens"]],
                facecolor=pal["lens"],
                alpha=0.35,
                edgecolor="none",
                label="Lente paretiana",
            )
        ax.plot(
            [pt[0] for pt in d["contract_curve"]],
            [pt[1] for pt in d["contract_curve"]],
            color=pal["contract"],
            linewidth=2.0,
            label="Curva de contrato",
        )
        if len(d["isoquant_x"]) >= 2:
            ax.plot(
                [pt[0] for pt in d["isoquant_x"]],
                [pt[1] for pt in d["isoquant_x"]],
                color=pal["sector_x"],
                linewidth=1.6,
                label=f"X={d['x0']:.2f}",
            )
        if len(d["isoquant_y"]) >= 2:
            ax.plot(
                [pt[0] for pt in d["isoquant_y"]],
                [pt[1] for pt in d["isoquant_y"]],
                color=pal["sector_y"],
                linewidth=1.6,
                label=f"{fn_p}={d['y0']:.2f}",
            )
        if bool(params.get("show_tangents", True)):
            tx, ty = _clip_segment(k0, l0, -d["tmst_x"], 0.0, k_bar, 0.0, l_bar, 0.24 * k_bar)
            ax.plot(tx, ty, color=pal["sector_x"], linestyle="--", linewidth=1.0)
            tx2, ty2 = _clip_segment(k0, l0, -d["tmst_y"], 0.0, k_bar, 0.0, l_bar, 0.24 * k_bar)
            ax.plot(tx2, ty2, color=pal["sector_y"], linestyle="--", linewidth=1.0)

        ax.scatter([k0], [l0], color=pal["accent"], s=42, zorder=5)
        ax.annotate(
            f"A({k0:.2f}, {l0:.2f})",
            (k0, l0),
            xytext=(5, 5),
            textcoords="offset points",
            fontsize=7,
            color=pal["accent"],
            fontweight="bold",
        )
        ax.scatter([ke], [le], color=pal["efficient"], marker="D", s=36, zorder=5)
        ax.text(
            0.98 * k_bar,
            0.97 * l_bar,
            f"O_Y({k_bar:.1f}, {l_bar:.1f})",
            ha="right",
            va="top",
            fontsize=7,
            color=pal["text"],
        )
        ax.set_xlim(0.0, k_bar)
        ax.set_ylim(0.0, l_bar)
        ax.set_xlabel(f"{vx_p}_X (origen O_X)", fontsize=8, color=pal["text"])
        ax.set_ylabel(f"{vy_p}_X", fontsize=8, color=pal["text"])
        ax.set_title("Caja de Edgeworth de Producción", fontsize=9, fontweight="bold", color=pal["text"])
        ax.legend(
            loc="upper left",
            fontsize=6.5,
            facecolor=pal["surface"],
            edgecolor=pal["border"],
            labelcolor=pal["text"],
            framealpha=0.92,
        )

    def _draw_fpp_ax(self, ax: Any, d: dict[str, Any], data: dict[str, Any], params: dict[str, Any]) -> None:
        pal = d["palette"]
        x_max = d["x_max"] * 1.06
        y_max = d["y_max"] * 1.06
        x0, y0 = d["x0"], d["y0"]
        xe, ye = d["x_eff"], d["y_eff"]
        fn_p = data["zlabel"]

        ax.set_facecolor(pal["bg"])
        for sp in ax.spines.values():
            sp.set_color(pal["border"])
            sp.set_linewidth(1.0)
        ax.tick_params(colors=pal["text"], labelsize=7)
        ax.grid(True, color=pal["muted"], alpha=0.25, linewidth=0.6)

        if len(d["ref_ppf_curve"]) >= 2:
            ax.plot(
                [pt[0] for pt in d["ref_ppf_curve"]],
                [pt[1] for pt in d["ref_ppf_curve"]],
                color=pal["muted"],
                linestyle="--",
                linewidth=1.4,
                label="FPP ref.",
            )
        ax.plot(
            [pt[0] for pt in d["ppf_curve"]],
            [pt[1] for pt in d["ppf_curve"]],
            color=pal["contract"],
            linewidth=2.0,
            label="FPP actual",
        )
        if bool(params.get("show_radial", True)):
            ax.plot([0.0, xe], [0.0, ye], color=pal["accent"], linestyle="--", linewidth=1.1)
        if bool(params.get("show_tangents", True)):
            tx, ty = _clip_segment(xe, ye, -d["tmt_xy"], 0.0, x_max, 0.0, y_max, 0.25 * x_max)
            ax.plot(tx, ty, color=pal["efficient"], linestyle=":", linewidth=1.6, label=f"TMT={d['tmt_xy']:.2f}")

        ax.scatter([x0], [y0], color=pal["accent"], s=42, zorder=5)
        ax.annotate(
            f"A({x0:.2f}, {y0:.2f})",
            (x0, y0),
            xytext=(-5, -10),
            textcoords="offset points",
            ha="right",
            fontsize=7,
            color=pal["accent"],
            fontweight="bold",
        )
        ax.scatter([xe], [ye], color=pal["efficient"], marker="D", s=36, zorder=5)
        ax.annotate(
            f"E({xe:.2f}, {ye:.2f})",
            (xe, ye),
            xytext=(5, 5),
            textcoords="offset points",
            fontsize=7,
            color=pal["efficient"],
            fontweight="bold",
        )
        ax.text(
            0.03,
            0.04,
            f"Ef. radial: {100.0 * d['efficiency']:.1f}%",
            transform=ax.transAxes,
            fontsize=7,
            color=pal["text"],
            bbox=dict(boxstyle="round,pad=0.25", facecolor=pal["surface"], edgecolor=pal["border"], alpha=0.92),
        )
        ax.set_xlim(0.0, x_max)
        ax.set_ylim(0.0, y_max)
        ax.set_xlabel("X", fontsize=8, color=pal["text"])
        ax.set_ylabel(fn_p, fontsize=8, color=pal["text"])
        ax.set_title("Frontera de Posibilidades (FPP)", fontsize=9, fontweight="bold", color=pal["text"])
        ax.legend(
            loc="upper right",
            fontsize=6.5,
            facecolor=pal["surface"],
            edgecolor=pal["border"],
            labelcolor=pal["text"],
            framealpha=0.92,
        )

    def _draw_cournot_ax(self, ax: Any, d: dict[str, Any], data: dict[str, Any], params: dict[str, Any]) -> None:
        pal = d["palette"]
        muted = pal.get("muted", pal["border"])
        qmax = d["q_max"]
        ax.set_facecolor(pal["bg"])
        for sp in ax.spines.values():
            sp.set_color(pal["border"])
            sp.set_linewidth(1.0)
        ax.tick_params(colors=pal["text"], labelsize=7)
        ax.grid(True, color=muted, alpha=0.25, linewidth=0.6)

        ax.plot([pt[0] for pt in d["r1_line"]], [pt[1] for pt in d["r1_line"]], color=pal["sector_x"], lw=2.0, label="R₁(q₂)")
        ax.plot([pt[0] for pt in d["r2_line"]], [pt[1] for pt in d["r2_line"]], color=pal["sector_y"], lw=2.0, label="R₂(q₁)")
        if d["show_isoprofit"] and d["iso_nash"]:
            ax.plot([pt[0] for pt in d["iso_nash"]], [pt[1] for pt in d["iso_nash"]], color=pal["contract"], ls="--", lw=1.4, label="π̄₁ᴺ")
        if d["show_isoprofit"] and d["show_stackelberg"] and d["iso_stack"]:
            ax.plot([pt[0] for pt in d["iso_stack"]], [pt[1] for pt in d["iso_stack"]], color=pal["efficient"], lw=1.6, label="π̄₁ˢ")

        ax.scatter([d["q1_n"]], [d["q2_n"]], color=pal["accent"], s=44, zorder=5, label=f"Nash N({d['q1_n']:.1f}, {d['q2_n']:.1f})")
        ax.annotate("N", (d["q1_n"], d["q2_n"]), xytext=(5, 5), textcoords="offset points", fontsize=7.5, color=pal["accent"], fontweight="bold")
        if d["show_stackelberg"]:
            ax.scatter([d["q1_s"]], [d["q2_s"]], color=pal["efficient"], marker="s", s=40, zorder=5, label=f"Stack. S({d['q1_s']:.1f}, {d['q2_s']:.1f})")
            ax.annotate("S", (d["q1_s"], d["q2_s"]), xytext=(-10, -10), textcoords="offset points", fontsize=7.5, color=pal["efficient"], fontweight="bold")
        if d["show_cartel"] and d["cartel"] is not None:
            c = d["cartel"]
            ax.scatter([c["q1"]], [c["q2"]], color=pal["lens"], marker="D", s=40, zorder=5, label=f"Cártel M({c['q1']:.1f}, {c['q2']:.1f})")
            ax.annotate("M", (c["q1"], c["q2"]), xytext=(-10, -10), textcoords="offset points", fontsize=7.5, color=pal["lens"], fontweight="bold")

        ax.set_xlim(0.0, qmax)
        ax.set_ylim(0.0, qmax)
        ax.set_xlabel("q₁ (Firma 1 / Líder)", fontsize=8, color=pal["text"])
        ax.set_ylabel("q₂ (Firma 2 / Seguidora)", fontsize=8, color=pal["text"])
        ax.set_title("Cournot-Nash vs. Stackelberg", fontsize=9.5, fontweight="bold", color=pal["text"])
        ax.legend(loc="upper right", fontsize=6.5, facecolor=pal["surface"], edgecolor=pal["border"], labelcolor=pal["text"], framealpha=0.92)

    def _draw_phillips_ax(self, ax: Any, d: dict[str, Any], data: dict[str, Any], params: dict[str, Any]) -> None:
        pal = d["palette"]
        muted = pal.get("muted", pal["border"])
        ax.set_facecolor(pal["bg"])
        for sp in ax.spines.values():
            sp.set_color(pal["border"])
            sp.set_linewidth(1.0)
        ax.tick_params(colors=pal["text"], labelsize=7)
        ax.grid(True, color=muted, alpha=0.25, linewidth=0.6)

        if d["show_lrpc"]:
            ax.plot([d["u_n"], d["u_n"]], [d["pi_min"], d["pi_max"]], color=pal["text"], ls=(0, (4, 2)), lw=1.8, label=f"LP (uₙ={d['u_n']:.1f}%)")
        if d["srpc0_pts"]:
            ax.plot([pt[0] for pt in d["srpc0_pts"]], [pt[1] for pt in d["srpc0_pts"]], color=pal["sector_x"], lw=2.0, label=f"CP₀ (πᵉ={d['pi_e']:.1f}%)")
        if d["show_shift"] and d["srpc1_pts"]:
            ax.plot([pt[0] for pt in d["srpc1_pts"]], [pt[1] for pt in d["srpc1_pts"]], color=pal["sector_y"], ls="--", lw=2.0, label=f"CP₁ (πᵉ={d['pi_e'] + d['delta_pi_e']:.1f}%)")

        xa, ya = d["pt_a"]
        xb, yb = d["pt_b"]
        xc, yc = d["pt_c"]
        ax.scatter([xa], [ya], color=pal["accent"], s=44, zorder=5)
        ax.annotate("A", (xa, ya), xytext=(5, -9), textcoords="offset points", fontsize=7.5, color=pal["accent"], fontweight="bold")
        if abs(xb - xa) > 1e-4:
            ax.scatter([xb], [yb], color=pal["efficient"], marker="s", s=40, zorder=5)
            ax.annotate("B", (xb, yb), xytext=(-9, 5), textcoords="offset points", fontsize=7.5, color=pal["efficient"], fontweight="bold")
            ax.annotate("", xy=(xb, yb), xytext=(xa, ya), arrowprops={"arrowstyle": "->", "color": pal["efficient"], "lw": 1.4})
        if d["show_shift"]:
            ax.scatter([xc], [yc], color=pal["sector_y"], marker="D", s=40, zorder=5)
            ax.annotate("C", (xc, yc), xytext=(5, 4), textcoords="offset points", fontsize=7.5, color=pal["sector_y"], fontweight="bold")
            ax.annotate("", xy=(xc, yc), xytext=(xa, ya), arrowprops={"arrowstyle": "->", "color": pal["sector_y"], "lw": 1.3, "ls": ":"})

        ax.set_xlim(d["u_min"], d["u_max"])
        ax.set_ylim(d["pi_min"], d["pi_max"])
        ax.set_xlabel("Tasa de desempleo u (%)", fontsize=8, color=pal["text"])
        ax.set_ylabel("Inflación π (%)", fontsize=8, color=pal["text"])
        ax.set_title("Curva de Phillips (Corto y Largo Plazo)", fontsize=9.5, fontweight="bold", color=pal["text"])
        ax.legend(loc="upper right", fontsize=6.5, facecolor=pal["surface"], edgecolor=pal["border"], labelcolor=pal["text"], framealpha=0.92)

    def _draw_slutsky_ax(self, ax: Any, d: dict[str, Any], data: dict[str, Any], params: dict[str, Any]) -> None:
        pal = d["palette"]
        muted = pal.get("muted", pal["border"])
        method = d["method"]
        ax.set_facecolor(pal["bg"])
        for sp in ax.spines.values():
            sp.set_color(pal["border"])
            sp.set_linewidth(1.0)
        ax.tick_params(colors=pal["text"], labelsize=7)
        ax.grid(True, color=muted, alpha=0.25, linewidth=0.6)

        ax.plot([0.0, d["income"] / d["px0"]], [d["income"] / d["py"], 0.0], color=pal["text"], lw=1.5, label="Restr. inicial")
        ax.plot([0.0, d["income"] / d["px1"]], [d["income"] / d["py"], 0.0], color=pal["sector_x"], lw=2.0, label="Restr. final")
        if method in ("hicks", "both"):
            ax.plot([0.0, d["m_h"] / d["px1"]], [d["m_h"] / d["py"], 0.0], color=pal["efficient"], ls="--", lw=1.6, label="Comp. Hicks")
        if method in ("slutsky", "both"):
            ax.plot([0.0, d["m_s"] / d["px1"]], [d["m_s"] / d["py"], 0.0], color=pal["sector_y"], ls=":", lw=1.8, label="Comp. Slutsky")

        if d["show_indifference"]:
            if d["ic_a"]:
                ax.plot([pt[0] for pt in d["ic_a"]], [pt[1] for pt in d["ic_a"]], color=pal["contract"], lw=1.5, label="U_A")
            if d["ic_c"]:
                ax.plot([pt[0] for pt in d["ic_c"]], [pt[1] for pt in d["ic_c"]], color=pal["lens"], lw=1.5, label="U_C")
            if method in ("slutsky", "both") and d["ic_bs"] and abs(d["px1"] - d["px0"]) > 1e-6:
                ax.plot([pt[0] for pt in d["ic_bs"]], [pt[1] for pt in d["ic_bs"]], color=pal["sector_y"], ls="--", lw=1.0, alpha=0.7)

        points = [("A", d["A"], pal["text"], "o", (-10, 5))]
        if method in ("hicks", "both"):
            points.append(("B_H", d["B_H"], pal["efficient"], "s", (-16, -11)))
        if method in ("slutsky", "both"):
            points.append(("B_S", d["B_S"], pal["sector_y"], "^", (4, 5)))
        points.append(("C", d["C"], pal["sector_x"], "D", (5, 5)))

        for lbl, (xv, yv), col, mk, offset in points:
            ax.plot([xv, xv], [0.0, yv], color=col, ls=":", lw=0.9, alpha=0.75)
            ax.scatter([xv], [yv], color=col, marker=mk, s=40, zorder=5)
            ax.annotate(lbl, (xv, yv), xytext=offset, textcoords="offset points", fontsize=7.0, color=col, fontweight="bold")

        ax.set_xlim(0.0, d["xmax"])
        ax.set_ylim(0.0, d["ymax"])
        ax.set_xlabel("Bien x", fontsize=8, color=pal["text"])
        ax.set_ylabel("Bien y", fontsize=8, color=pal["text"])
        ax.set_title("Descomposición de Slutsky / Hicks", fontsize=9.5, fontweight="bold", color=pal["text"])
        ax.legend(loc="upper right", fontsize=6.5, facecolor=pal["surface"], edgecolor=pal["border"], labelcolor=pal["text"], framealpha=0.92)

    def _update_matplotlib_preview(
        self,
        macro_id: str,
        params: dict[str, Any],
        precomputed_data: dict[str, Any] | None = None,
    ) -> None:
        if not _HAS_MPL or self._mpl_fig is None or self._mpl_canvas is None:
            return
        data = precomputed_data
        if data is None:
            try:
                data = etm.sample_for_matplotlib(macro_id, params, grid_n=28, quiver_n=8)
            except Exception:
                return

        self._mpl_fig.clear()
        ed = data.get("edgeworth") if isinstance(data, dict) else None
        if self._is_edgeworth_macro(macro_id) and isinstance(ed, dict):
            self._mpl_fig.set_facecolor(ed["palette"]["bg"])
            if macro_id == "edgeworth_produccion_2d":
                ax = self._mpl_fig.add_subplot(111)
                self._draw_edgeworth_ax(ax, ed, data, params)
            elif macro_id == "fpp_2d":
                ax = self._mpl_fig.add_subplot(111)
                self._draw_fpp_ax(ax, ed, data, params)
            else:
                ax1 = self._mpl_fig.add_subplot(121)
                ax2 = self._mpl_fig.add_subplot(122)
                self._draw_edgeworth_ax(ax1, ed, data, params)
                self._draw_fpp_ax(ax2, ed, data, params)
            self._mpl_fig.tight_layout(pad=1.2)
            self._mpl_canvas.draw_idle()
            return

        if self._is_new_econ_macro(macro_id) and isinstance(data, dict):
            sub_key = {
                "cournot_stackelberg_2d": "cournot",
                "phillips_2d": "phillips",
                "slutsky_hicks_2d": "slutsky",
            }[macro_id]
            sub = data.get(sub_key)
            if isinstance(sub, dict):
                self._mpl_fig.set_facecolor(sub["palette"]["bg"])
                ax = self._mpl_fig.add_subplot(111)
                if macro_id == "cournot_stackelberg_2d":
                    self._draw_cournot_ax(ax, sub, data, params)
                elif macro_id == "phillips_2d":
                    self._draw_phillips_ax(ax, sub, data, params)
                else:
                    self._draw_slutsky_ax(ax, sub, data, params)
                self._mpl_fig.tight_layout(pad=1.2)
                self._mpl_canvas.draw_idle()
                return

        _win = self.window()
        _tname = (
            ("noche" if _win._dark else "claro")
            if (_win is not None and hasattr(_win, "_dark"))
            else _detect_arfex_theme_from_app()
        )
        _pal = etm.get_arfex_palette(_tname)
        _is_dark = _tname == "noche"
        from matplotlib.colors import LinearSegmentedColormap
        self._mpl_fig.set_facecolor(_pal["bg"])
        if data["dimension"] == "3D":
            ax = self._mpl_fig.add_subplot(111, projection="3d")
            import numpy as np
            X, Y = np.meshgrid(data["xs"], data["ys"])
            _surf_cmap = LinearSegmentedColormap.from_list(
                "arfex_surface",
                ["#181A1D", "#6E1423", "#D06073", "#F4F1EA"]
                if _is_dark
                else ["#2E3238", "#6E1423", "#A65E46", "#D9A441"],
            )
            ax.set_facecolor(_pal["bg"])
            ax.plot_surface(X, Y, np.array(data["Z"], dtype=float), cmap=_surf_cmap, alpha=0.86, edgecolor="none")
            for _axis in (ax.xaxis, ax.yaxis, ax.zaxis):
                _axis.set_pane_color((0.09, 0.10, 0.11, 1.0) if _is_dark else (0.92, 0.90, 0.85, 1.0))
                _axis.label.set_color(_pal["text"])
            ax.tick_params(colors=_pal["muted"])
            ax.set_xlabel(data["xlabel"])
            ax.set_ylabel(data["ylabel"])
            ax.set_zlabel(data["zlabel"])
        else:
            ax = self._mpl_fig.add_subplot(111)
            ax.set_facecolor(_pal["surface"])
            _cont_cmap = LinearSegmentedColormap.from_list(
                "arfex_contour",
                [_pal["sector_x"], _pal["contract"], _pal["lens"]],
            )
            cs = ax.contour(data["xs"], data["ys"], data["Z"], levels=8, cmap=_cont_cmap)
            ax.clabel(cs, inline=True, fontsize=7, fmt="%.1f", colors=_pal["text"])
            ax.quiver(data["qxs"], data["qys"], data["U"], data["V"], color=_pal["contract"], alpha=0.85)
            if params.get("show_budget") and params.get("px", 0) > 0 and params.get("py", 0) > 0 and params.get("income", 0) > 0:
                px, py, inc = params["px"], params["py"], params["income"]
                ax.plot([0, inc / px], [inc / py, 0], linestyle="--", color=_pal["sector_x"], linewidth=1.6, label=f"{px:g}{data['xlabel']}+{py:g}{data['ylabel']}={inc:g}")
                _leg = ax.legend(fontsize=8, loc="upper right", facecolor=_pal["bg"], edgecolor=_pal["border"])
                for _t in _leg.get_texts():
                    _t.set_color(_pal["text"])
            for _sp in ax.spines.values():
                _sp.set_color(_pal["border"])
            ax.tick_params(colors=_pal["muted"])
            ax.xaxis.label.set_color(_pal["text"])
            ax.yaxis.label.set_color(_pal["text"])
            ax.set_xlabel(data["xlabel"])
            ax.set_ylabel(data["ylabel"])
            ax.grid(True, color=_pal["border"], alpha=0.45)
        ax.set_title(data["title"], fontsize=11, color=_pal["text"])
        self._mpl_fig.tight_layout()
        self._mpl_canvas.draw_idle()

    def get_code(self) -> str:
        return self._last_code

    def _copy_formula_latex(self) -> None:
        if not self._last_info:
            return
        f_num = self._last_info.get("formula_num_latex", "")
        text = (
            self._last_info["deriv_block_latex"]
            if (self._chk_include_derivs.isChecked() or not f_num)
            else f"${f_num}$"
        )
        QApplication.clipboard().setText(text)

    def _copy_code(self) -> None:
        if self._refresh_timer.isActive():
            self._regenerate()
        if self._last_code:
            QApplication.clipboard().setText(self._last_code)

    def _on_insert_clicked(self) -> None:
        if self._refresh_timer.isActive():
            self._regenerate()
        if not self._last_code:
            return
        if (
            self._chk_ask_derivs.isChecked()
            and not self._ask_suppression
            and not self._chk_include_derivs.isChecked()
            and self._last_info is not None
        ):
            n = self._last_info["notation"]
            fn_p = etm._sym_to_plain(n.fn_name)
            vx_p = etm._sym_to_plain(n.var_x)
            vy_p = etm._sym_to_plain(n.var_y)
            box = QMessageBox(self)
            cur_mid = self._macro_combo.currentData()
            is_ef = self._is_edgeworth_macro(cur_mid)
            is_new = self._is_new_econ_macro(cur_mid)
            box.setWindowTitle("Resumen analítico" if (is_ef or is_new) else "Derivadas parciales")
            box.setIcon(QMessageBox.Icon.Question)
            if is_ef:
                box.setText(
                    "¿Quieres añadir también el bloque align* con TMST^X, TMST^Y, "
                    "TMT y eficiencia radial junto con el código TikZ?"
                )
            elif is_new:
                box.setText(
                    "¿Quieres añadir también el bloque align* con el resumen analítico "
                    "numérico junto con el código TikZ?"
                )
            else:
                box.setText(
                    f"¿Quieres añadir también las dos derivadas parciales "
                    f"(∂{fn_p}/∂{vx_p} y ∂{fn_p}/∂{vy_p}) junto con el código TikZ?"
                )
            box.setInformativeText(f"Estado actual: {self._last_info['homogeneity_label']}")
            btn_yes = box.addButton("Sí, añadir ambas", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Solo TikZ", QMessageBox.ButtonRole.RejectRole)
            btn_cancel = box.addButton("Cancelar", QMessageBox.ButtonRole.DestructiveRole)
            dont_ask = QCheckBox("No volver a preguntar en esta sesión")
            box.setCheckBox(dont_ask)
            box.exec()
            if dont_ask.isChecked():
                self._ask_suppression = True
            clicked = box.clickedButton()
            if clicked is btn_cancel:
                return
            if clicked is btn_yes:
                self._chk_include_derivs.setChecked(True)
                self._regenerate()
        QApplication.clipboard().setText(self._last_code)
        self.insert_requested.emit(self._last_code)

    def _compile_tex_preview(self) -> None:
        if self._refresh_timer.isActive():
            self._regenerate()
        engine = self._engine_combo.currentData()
        if not engine or not self._last_code:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        self._compile_btn.setEnabled(False)
        self._tex_status.setText(f"Compilando con {engine} (-no-shell-escape)...")
        self._worker = _TexCompileWorker(self._last_code, engine, self._cache_dir, self)
        self._worker.finished_ok.connect(self._on_compile_ok)
        self._worker.finished_err.connect(self._on_compile_err)
        self._worker.start()

    def _on_compile_ok(self, path: str, kind: str) -> None:
        self._compile_btn.setEnabled(True)
        self._tex_status.setText(f"Compilado correctamente ({kind.upper()}).")
        if kind == "svg" and self._svg_widget is not None:
            self._tex_img_lbl.setVisible(False)
            self._svg_widget.setVisible(True)
            self._svg_widget.load(path)
        elif kind == "pdf" and _HAS_FITZ:
            if self._svg_widget is not None:
                self._svg_widget.setVisible(False)
            self._tex_img_lbl.setVisible(True)
            doc = pymupdf.open(path)
            try:
                pix = doc[0].get_pixmap(dpi=150)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                self._tex_img_lbl.setPixmap(
                    QPixmap.fromImage(img).scaled(
                        max(300, self._tex_img_lbl.width() - 12),
                        max(260, self._tex_img_lbl.height() - 12),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            finally:
                doc.close()
        else:
            self._tex_status.setText(f"PDF compilado en: {path} (instala PyMuPDF o dvisvgm para verlo embebido).")

    def _on_compile_err(self, msg: str) -> None:
        self._compile_btn.setEnabled(True)
        self._tex_status.setText(f"Error de compilación:\n{msg}")

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(1500)
        super().closeEvent(event)
