"""Paneles interactivos de Opciones R y Macros R para ArfeX Quant IDE."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

_DATA_FILE_FILTER = (
    "Datos compatibles (*.csv *.tsv *.tab *.txt *.xlsx *.xls *.dta *.sav *.rds *.RData *.rda *.json *.parquet);;"
    "CSV / TSV (*.csv *.tsv *.tab *.txt);;"
    "Excel (*.xlsx *.xls);;"
    "Stata / SPSS (*.dta *.sav);;"
    "JSON (*.json);;"
    "R Data (*.rds *.RData *.rda);;"
    "Todos (*)"
)

_TRACKED_R_PKGS: tuple[str, ...] = (
    "ggplot2",
    "readxl",
    "haven",
    "jsonlite",
    "dplyr",
    "tidyr",
    "data.table",
    "MASS",
    "lmtest",
    "broom",
    "tseries",
    "urca",
    "forecast",
    "zoo",
    "xts",
    "fixest",
    "modelsummary",
    "sandwich",
    "tikzDevice",
)

_R_PKG_CACHE: dict[str, bool] | None = None


def _resolve_r_exe() -> str | None:
    try:
        import quant_r as _qr  # noqa: PLC0415

        exe, _ = _qr.resolve_rscript_executable()
        if exe:
            return exe
    except Exception:
        pass
    return shutil.which("Rscript")


def detect_installed_r_pkgs(*, refresh: bool = False) -> dict[str, bool]:
    """Consulta una sola vez qué paquetes R opcionales están instalados."""
    global _R_PKG_CACHE
    if _R_PKG_CACHE is not None and not refresh:
        return dict(_R_PKG_CACHE)

    status = {p: False for p in _TRACKED_R_PKGS}
    r_exe = _resolve_r_exe()
    if not r_exe:
        _R_PKG_CACHE = status
        return dict(status)

    vec = ",".join(f'"{p}"' for p in _TRACKED_R_PKGS)
    expr = (
        f"pkgs <- c({vec}); "
        "ok <- vapply(pkgs, requireNamespace, logical(1), quietly = TRUE); "
        'cat(paste0(pkgs, "=", ifelse(ok, "1", "0")), sep = "\\n")'
    )
    try:
        proc = subprocess.run(
            [r_exe, "--vanilla", "-e", expr],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if proc.returncode == 0:
            for ln in proc.stdout.splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    k = k.strip()
                    if k in status:
                        status[k] = v.strip() == "1"
    except Exception:
        pass

    _R_PKG_CACHE = status
    return dict(status)


def _missing_pkgs(reqs: tuple[str, ...], installed: dict[str, bool]) -> list[str]:
    return [p for p in reqs if not installed.get(p, False)]


def _pkg_badge(reqs: tuple[str, ...], installed: dict[str, bool]) -> str:
    if not reqs:
        return "✓"
    miss = _missing_pkgs(reqs, installed)
    return "✓" if not miss else f"[falta: {', '.join(miss)}]"


def _install_hint(miss: list[str]) -> str:
    if not miss:
        return ""
    if len(miss) == 1:
        return f"install.packages('{miss[0]}')"
    return f"install.packages(c({', '.join(repr(x) for x in miss)}))"


def _mono_font(size: int = 10) -> QFont:
    font = QFont("JetBrains Mono")
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setPointSize(size)
    return font


def _r_path(val: str) -> str:
    return (val or "").strip().replace("\\", "/").replace('"', '\\"')


def _r_str(val: str) -> str:
    return (val or "").strip().replace("\\", "\\\\").replace('"', '\\"')


def _safe_ident(val: str, default: str) -> str:
    s = (val or "").strip()
    return s if s else default


def _safe_int(val: str, default: int) -> int:
    try:
        n = int(str(val).strip())
        return n if n >= 1 else default
    except Exception:
        return default


def _split_cols(val: str) -> list[str]:
    return [c.strip() for c in re.split(r"[,+]", val or "") if c.strip()]


def _set_form_row_visible(form: QFormLayout, widget: QWidget, visible: bool) -> None:
    if hasattr(form, "setRowVisible"):
        form.setRowVisible(widget, visible)
    else:
        widget.setVisible(visible)
        lbl = form.labelForField(widget)
        if lbl is not None:
            lbl.setVisible(visible)


def _pick_data_file(parent: QWidget, current: str) -> str | None:
    start = str(Path(current).parent) if current and Path(current).parent.exists() else str(Path.home())
    chosen, _ = QFileDialog.getOpenFileName(parent, "Seleccionar archivo de datos", start, _DATA_FILE_FILTER)
    return chosen or None


def _req_guard(reqs: tuple[str, ...]) -> list[str]:
    if not reqs:
        return []
    cond = " || ".join(f'!requireNamespace("{p}", quietly = TRUE)' for p in reqs)
    hint = _install_hint(list(reqs))
    return [
        f"if ({cond}) {{",
        f'  stop("Faltan paquetes R. Ejecuta: {hint}", call. = FALSE)',
        "}",
    ]


class ROptionsPanel(QWidget):
    """Generador guiado de operaciones estadísticas, series y cálculo en R."""

    insert_requested = Signal(str)
    replace_requested = Signal(str)
    run_requested = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        highlighter_factory: Callable[[object], object] | None = None,
    ):
        super().__init__(parent)
        self._hl = None
        self._highlighter_factory = highlighter_factory
        self._installed = detect_installed_r_pkgs()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)

        self._form = QFormLayout()
        op_row_w = QWidget()
        op_lay = QHBoxLayout(op_row_w)
        op_lay.setContentsMargins(0, 0, 0, 0)
        self.op_combo = QComboBox()
        self.btn_refresh = QPushButton("Recargar")
        self.btn_refresh.setToolTip("Volver a comprobar qué paquetes R están instalados")
        self.btn_refresh.clicked.connect(self._refresh_packages)
        op_lay.addWidget(self.op_combo, 1)
        op_lay.addWidget(self.btn_refresh)
        self._form.addRow("Operación R:", op_row_w)

        self._file_row_w = QWidget()
        f_lay = QHBoxLayout(self._file_row_w)
        f_lay.setContentsMargins(0, 0, 0, 0)
        self.file_edit = QLineEdit("datos.csv")
        self.btn_browse = QPushButton("Examinar…")
        self.btn_browse.clicked.connect(self._browse_file)
        f_lay.addWidget(self.file_edit, 1)
        f_lay.addWidget(self.btn_browse)
        self._form.addRow("Archivo:", self._file_row_w)

        self.df_edit = QLineEdit("datos")
        self._df_lbl = QLabel("Data frame:")
        self._form.addRow(self._df_lbl, self.df_edit)

        self.y_edit = QLineEdit("log_w")
        self._y_lbl = QLabel("Variable y:")
        self._form.addRow(self._y_lbl, self.y_edit)

        self.x_edit = QLineEdit("educ + exper")
        self._x_lbl = QLabel("Regresores / x:")
        self._form.addRow(self._x_lbl, self.x_edit)

        self.extra_edit = QLineEdit("id + anio")
        self._extra_lbl = QLabel("Extra:")
        self._form.addRow(self._extra_lbl, self.extra_edit)

        self.variant_combo = QComboBox()
        self._variant_lbl = QLabel("Variante:")
        self._form.addRow(self._variant_lbl, self.variant_combo)

        self.chk_latex = QCheckBox("Exportar a LaTeX (arfex_latex)")
        self.chk_latex.setChecked(True)
        self.chk_plot = QCheckBox("Generar gráfica (arfex_plot)")
        self.chk_plot.setChecked(True)
        chk_lay = QHBoxLayout()
        chk_lay.addWidget(self.chk_latex)
        chk_lay.addWidget(self.chk_plot)
        chk_lay.addStretch(1)

        btns = QHBoxLayout()
        self.btn_insert = QPushButton("Insertar en cursor")
        self.btn_replace = QPushButton("Cargar en editor")
        self.btn_run = QPushButton("Ejecutar vista previa")
        self.btn_copy = QPushButton("Copiar R")
        btns.addWidget(self.btn_insert)
        btns.addWidget(self.btn_replace)
        btns.addWidget(self.btn_run)
        btns.addWidget(self.btn_copy)

        self.note_lbl = QLabel("")
        self.note_lbl.setWordWrap(True)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(_mono_font(10))
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        if self._highlighter_factory is not None:
            self._hl = self._highlighter_factory(self.preview.document())

        lay.addLayout(self._form)
        lay.addLayout(chk_lay)
        lay.addWidget(self.note_lbl)
        lay.addLayout(btns)
        lay.addWidget(self.preview, 1)

        self._populate_ops()
        self.op_combo.currentIndexChanged.connect(self._on_op_changed)
        self.variant_combo.currentIndexChanged.connect(self._rebuild_preview)
        for edit in (self.file_edit, self.df_edit, self.y_edit, self.x_edit, self.extra_edit):
            edit.textChanged.connect(self._rebuild_preview)
        self.chk_latex.toggled.connect(self._rebuild_preview)
        self.chk_plot.toggled.connect(self._rebuild_preview)

        self.btn_insert.clicked.connect(lambda: self.insert_requested.emit(self.preview.toPlainText()))
        self.btn_replace.clicked.connect(lambda: self.replace_requested.emit(self.preview.toPlainText()))
        self.btn_run.clicked.connect(lambda: self.run_requested.emit(self.preview.toPlainText()))
        self.btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.preview.toPlainText()))

        self._on_op_changed()

    def _op_defs(self) -> list[tuple[str, str, tuple[str, ...]]]:
        return [
            ("ols", "Regresión OLS (lm)", ()),
            ("glm", "Logit / Probit / Poisson (glm)", ()),
            ("mass", "Robusta / Conteo (MASS)", ("MASS",)),
            ("ts_diag", "Series: ADF + KPSS + ARIMA", ("tseries", "forecast")),
            ("calc", "Cálculo / Optimización (R base)", ()),
            ("desc", "Estadísticas descriptivas", ()),
            ("corr", "Matriz de correlaciones", ()),
            ("test", "Pruebas t / ANOVA / Normalidad", ()),
            ("import", "Importar dataset (arfex_read_data)", ()),
            ("plot", "Gráfica rápida (base / ggplot2)", ()),
            ("feols", "Efectos fijos (fixest::feols)", ("fixest",)),
        ]

    def _populate_ops(self) -> None:
        cur = self.op_combo.currentData() or "ols"
        self.op_combo.blockSignals(True)
        self.op_combo.clear()
        for key, label, reqs in self._op_defs():
            badge = _pkg_badge(reqs, self._installed)
            self.op_combo.addItem(f"{label} {badge}", key)
        idx = self.op_combo.findData(cur)
        self.op_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.op_combo.blockSignals(False)

    def _refresh_packages(self) -> None:
        self._installed = detect_installed_r_pkgs(refresh=True)
        self._populate_ops()
        self._on_op_changed()

    def set_theme(self, theme: str) -> None:
        if self._hl is not None and hasattr(self._hl, "set_theme"):
            self._hl.set_theme(theme)

    def _browse_file(self) -> None:
        chosen = _pick_data_file(self, self.file_edit.text())
        if chosen:
            self.file_edit.setText(chosen)

    def _on_op_changed(self) -> None:
        op = self.op_combo.currentData() or "ols"
        self.variant_combo.blockSignals(True)
        self.variant_combo.clear()
        if op == "glm":
            self.variant_combo.addItem("Logit (binomial)", "logit")
            self.variant_combo.addItem("Probit (binomial)", "probit")
            self.variant_combo.addItem("Poisson (conteo)", "poisson")
            self._variant_lbl.setText("Familia:")
        elif op == "mass":
            self.variant_combo.addItem("Regresión robusta (MASS::rlm)", "rlm")
            self.variant_combo.addItem("Binomial negativa (MASS::glm.nb)", "nb")
            self._variant_lbl.setText("Modelo:")
        elif op == "calc":
            self.variant_combo.addItem("Derivada analítica (D)", "deriv")
            self.variant_combo.addItem("Integral definida (integrate)", "integrate")
            self.variant_combo.addItem("Raíz / Equilibrio (uniroot)", "uniroot")
            self.variant_combo.addItem("Optimización 2D (optim BFGS)", "optim")
            self._variant_lbl.setText("Cálculo:")
        elif op == "test":
            self.variant_combo.addItem("Prueba t (y ~ grupo)", "ttest")
            self.variant_combo.addItem("ANOVA (y ~ factor)", "anova")
            self.variant_combo.addItem("Jarque-Bera + Shapiro (normalidad)", "normality")
            self._variant_lbl.setText("Prueba:")
        elif op == "plot":
            gg_badge = _pkg_badge(("ggplot2",), self._installed)
            self.variant_combo.addItem("Dispersión + ajuste OLS (base)", "scatter_ols")
            self.variant_combo.addItem("Barras (base)", "bar")
            self.variant_combo.addItem("Histograma + densidad (base)", "hist")
            self.variant_combo.addItem("Serie / línea (base)", "line")
            self.variant_combo.addItem(f"Dispersión + OLS (ggplot2) {gg_badge}", "ggplot_ols")
            self.variant_combo.addItem(f"Barras ordenadas (ggplot2) {gg_badge}", "ggplot_bar")
            self._variant_lbl.setText("Tipo:")
        self.variant_combo.blockSignals(False)

        _set_form_row_visible(self._form, self._file_row_w, op == "import")
        _set_form_row_visible(self._form, self.df_edit, op != "calc")
        _set_form_row_visible(self._form, self.y_edit, op in ("ols", "glm", "mass", "ts_diag", "calc", "test", "plot", "feols"))
        _set_form_row_visible(self._form, self.x_edit, op in ("ols", "glm", "mass", "calc", "desc", "corr", "test", "plot", "feols"))
        _set_form_row_visible(self._form, self.extra_edit, op in ("feols", "ts_diag", "calc"))
        _set_form_row_visible(self._form, self.variant_combo, op in ("glm", "mass", "calc", "test", "plot"))

        if op == "calc":
            self._y_lbl.setText("Variable:")
            self._x_lbl.setText("Expresión R:")
            self._extra_lbl.setText("Punto / rango:")
            if self.y_edit.text() == "log_w":
                self.y_edit.setText("x")
            if self.x_edit.text() == "educ + exper":
                self.x_edit.setText("x^3 - 4*x^2 + 2*x + 1")
            if self.extra_edit.text() == "id + anio":
                self.extra_edit.setText("2")
            self.x_edit.setPlaceholderText("ej. x^3 - 4*x^2 + 2*x + 1")
            self.extra_edit.setPlaceholderText("deriv: 2 | int/raíz: 0, 3 | optim: 0, 0")
        elif op == "ts_diag":
            self._y_lbl.setText("Serie (y):")
            self._extra_lbl.setText("Frecuencia:")
            self.extra_edit.setPlaceholderText("4 (trimestral), 12 (mensual), 1 (anual)")
        elif op == "feols":
            self._y_lbl.setText("Variable y:")
            self._x_lbl.setText("Regresores / x:")
            self._extra_lbl.setText("Efectos fijos:")
            self.extra_edit.setPlaceholderText("id + anio")
        elif op in ("desc", "corr"):
            self._x_lbl.setText("Columnas:")
            self.x_edit.setPlaceholderText("vacío = todas las numéricas, o col1, col2")
        elif op == "test":
            self._y_lbl.setText("Variable y:")
            self._x_lbl.setText("Grupo / x:")
            self.x_edit.setPlaceholderText("grupo (o regresores para normalidad)")
        elif op == "plot":
            self._y_lbl.setText("Variable y:")
            self._x_lbl.setText("Eje x:")
            self.x_edit.setPlaceholderText("eje x (omitir en histograma)")
        else:
            self._y_lbl.setText("Variable y:")
            self._x_lbl.setText("Regresores / x:")
            self.x_edit.setPlaceholderText("educ + exper")

        notes = {
            "ols": "Usa R base (lm). Si marcas Gráfica genera diagnóstico 2×2 (PNG + PDF vectorial).",
            "glm": "Usa R base (glm). Exporta coeficientes con estadístico z y AIC.",
            "mass": "Usa el paquete MASS (rlm para outliers o glm.nb para sobredispersión).",
            "ts_diag": "Usa tseries (ADF/KPSS) y forecast (auto.arima + pronóstico h = 8).",
            "calc": "R base: derivada simbólica D(), integral numérica, raíz y BFGS (antepón '-' para maximizar).",
            "desc": "Usa R base. Deja 'Columnas' vacío para resumir todas las numéricas.",
            "corr": "Usa R base (cor). Incluye pairs() si marcas Gráfica.",
            "test": "R base (t.test, aov, shapiro.test) y tseries (jarque.bera.test).",
            "import": "CSV/TSV/RDS nativo; xlsx→readxl, dta/sav→haven, json→jsonlite, parquet→arrow.",
            "plot": "Genera PNG + PDF vectorial listo para 'Enviar al proyecto…'.",
            "feols": (
                "fixest instalado y listo."
                if self._installed.get("fixest")
                else "Paquete opcional ausente: install.packages('fixest')"
            ),
        }
        self.note_lbl.setText(notes.get(op, ""))
        self.chk_plot.setVisible(op in ("ols", "glm", "ts_diag", "calc", "corr", "import"))
        self.chk_latex.setVisible(op in ("ols", "glm", "mass", "calc", "desc", "corr", "import", "feols"))
        self._rebuild_preview()

    def _rebuild_preview(self) -> None:
        op = self.op_combo.currentData() or "ols"
        df = _safe_ident(self.df_edit.text(), "datos")
        y = _safe_ident(self.y_edit.text(), "y")
        x = _safe_ident(self.x_edit.text(), "x")
        extra = _safe_ident(self.extra_edit.text(), "id + anio")
        fpath = _r_path(self.file_edit.text() or "datos.csv")
        var = self.variant_combo.currentData() or ""
        want_tex = self.chk_latex.isChecked()
        want_plot = self.chk_plot.isChecked()

        lines: list[str] = []
        if op == "ols":
            lines = [
                f"# Estimación OLS sobre {df}",
                f"mod_ols <- lm({y} ~ {x}, data = {df})",
                "print(summary(mod_ols))",
            ]
            if want_tex:
                lines.append(
                    f'arfex_latex(mod_ols, caption = "Estimación OLS: {_r_str(y)}", label = "tab:ols")'
                )
            if want_plot:
                lines += [
                    "arfex_plot(function() {",
                    "  op <- par(mfrow = c(2, 2), mar = c(4.2, 4.2, 2.6, 1.2))",
                    "  on.exit(par(op), add = TRUE)",
                    "  plot(mod_ols, col = rgb(0.43, 0.08, 0.14, 0.65), pch = 19)",
                    "}, width = 8.0, height = 6.2)",
                ]
        elif op == "glm":
            fam_map = {
                "logit": 'binomial(link = "logit")',
                "probit": 'binomial(link = "probit")',
                "poisson": 'poisson(link = "log")',
            }
            fam = fam_map.get(var, fam_map["logit"])
            lines = [
                f"# Modelo GLM ({var or 'logit'}) sobre {df}",
                f"mod_glm <- glm({y} ~ {x}, data = {df}, family = {fam})",
                "print(summary(mod_glm))",
            ]
            if want_tex:
                lines.append(
                    f'arfex_latex(mod_glm, caption = "Modelo {var or "logit"}: {_r_str(y)}", label = "tab:glm")'
                )
            if want_plot:
                lines += [
                    "arfex_plot(function() {",
                    "  p_hat <- fitted(mod_glm)",
                    '  plot(p_hat, residuals(mod_glm, type = "deviance"), pch = 19,',
                    "       col = rgb(0.43, 0.08, 0.14, 0.6),",
                    '       xlab = "Media/prob. ajustada", ylab = "Residuos de devianza",',
                    '       main = "Residuos vs. ajustados (GLM)")',
                    '  abline(h = 0, lty = 2, col = "gray40")',
                    '  grid(col = "gray86")',
                    "})",
                ]
        elif op == "mass":
            lines = _req_guard(("MASS",))
            if var == "nb":
                lines += [
                    f"mod_nb <- MASS::glm.nb({y} ~ {x}, data = {df})",
                    "print(summary(mod_nb))",
                ]
                if want_tex:
                    lines.append(
                        f'arfex_latex(mod_nb, caption = "Binomial negativa: {_r_str(y)}", label = "tab:glm_nb")'
                    )
            else:
                lines += [
                    f"mod_rlm <- MASS::rlm({y} ~ {x}, data = {df})",
                    "print(summary(mod_rlm))",
                ]
                if want_tex:
                    lines += [
                        "s_rlm <- as.data.frame(summary(mod_rlm)$coefficients)",
                        f'arfex_latex(s_rlm, caption = "Regresión robusta (MASS::rlm): {_r_str(y)}", label = "tab:rlm", include_rownames = TRUE)',
                    ]
        elif op == "ts_diag":
            freq = _safe_int(self.extra_edit.text(), 4)
            lines = _req_guard(("tseries", "forecast")) + [
                f"# Diagnóstico de estacionariedad y pronóstico ARIMA ({df}${y})",
                f"serie <- stats::na.omit({df}${y})",
                f"serie_ts <- stats::ts(serie, frequency = {freq})",
                "print(tseries::adf.test(serie))",
                "print(tseries::kpss.test(serie))",
                "fit_ar <- forecast::auto.arima(serie_ts)",
                "print(summary(fit_ar))",
                "fc <- forecast::forecast(fit_ar, h = 8)",
                "print(fc)",
            ]
            if want_plot:
                lines += [
                    "arfex_plot(function() {",
                    f'  plot(fc, main = "Pronóstico ARIMA ({_r_str(y)})", ylab = "{_r_str(y)}")',
                    '  grid(col = "gray86")',
                    "})",
                ]
        elif op == "calc":
            expr_raw = (self.x_edit.text() or "x^3 - 4*x^2 + 2*x + 1").strip()
            var_name = _safe_ident(self.y_edit.text(), "x")
            parts = _split_cols(self.extra_edit.text())
            if var == "integrate":
                lo = parts[0] if len(parts) >= 1 else "0"
                hi = parts[1] if len(parts) >= 2 else "3"
                lines = [
                    "# Integral definida numérica (R base)",
                    f"f_int <- function({var_name}) {expr_raw}",
                    f"res_int <- stats::integrate(f_int, lower = {lo}, upper = {hi})",
                    "print(res_int)",
                ]
                if want_tex:
                    lines.append(
                        f'arfex_latex(sprintf("\\\\int_{{{_r_str(lo)}}}^{{{_r_str(hi)}}} ({_r_str(expr_raw)})\\\\,d{_r_str(var_name)} \\\\approx %.6f", res_int$value))'
                    )
                if want_plot:
                    lines += [
                        "arfex_plot(function() {",
                        f"  xs <- seq({lo}, {hi}, length.out = 200)",
                        "  ys <- f_int(xs)",
                        f'  plot(xs, ys, type = "l", lwd = 2.2, col = "#6E1423", xlab = "{_r_str(var_name)}", ylab = "f({_r_str(var_name)})", main = "Área bajo la curva")',
                        "  polygon(c(xs, rev(xs)), c(ys, rep(0, length(xs))), col = rgb(0.43, 0.08, 0.14, 0.18), border = NA)",
                        '  grid(col = "gray86")',
                        "})",
                    ]
            elif var == "uniroot":
                lo = parts[0] if len(parts) >= 1 else "0"
                hi = parts[1] if len(parts) >= 2 else "10"
                lines = [
                    "# Búsqueda de raíz / equilibrio (R base)",
                    f"f_eq <- function({var_name}) {expr_raw}",
                    f"res_rt <- stats::uniroot(f_eq, interval = c({lo}, {hi}))",
                    "print(res_rt)",
                ]
                if want_tex:
                    lines.append(f'arfex_latex(sprintf("{_r_str(var_name)}^* \\\\approx %.6f", res_rt$root))')
            elif var == "optim":
                p1 = parts[0] if len(parts) >= 1 else "0"
                p2 = parts[1] if len(parts) >= 2 else "0"
                lines = [
                    "# Optimización numérica bivariada BFGS (antepón '-' a la expresión para maximizar)",
                    "f_obj <- function(p) {",
                    "  x <- p[1]; y <- p[2]",
                    f"  {expr_raw}",
                    "}",
                    f'res_opt <- stats::optim(par = c({p1}, {p2}), fn = f_obj, method = "BFGS")',
                    "print(res_opt)",
                ]
                if want_tex:
                    lines.append(
                        'arfex_latex(sprintf("x^* \\\\approx %.4f, \\\\quad y^* \\\\approx %.4f, \\\\quad f^* \\\\approx %.4f", res_opt$par[1], res_opt$par[2], res_opt$value))'
                    )
            else:
                val = parts[0] if len(parts) >= 1 else "2"
                lines = [
                    f"# Derivación simbólica nativa en R base respecto a {var_name}",
                    f"expr <- expression({expr_raw})",
                    f'd1 <- D(expr, "{_r_str(var_name)}")',
                    f'd2 <- D(d1, "{_r_str(var_name)}")',
                    'd1_txt <- paste(deparse(d1), collapse = " ")',
                    'd2_txt <- paste(deparse(d2), collapse = " ")',
                    f'cat("f\'({var_name})  =", d1_txt, "\\n")',
                    f'cat("f\'\'({var_name}) =", d2_txt, "\\n")',
                    f"{var_name} <- {val}",
                    f'cat("En {var_name} =", {var_name}, "-> f\' =", eval(d1), "| f\'\' =", eval(d2), "\\n")',
                ]
                if want_tex:
                    lines.append(f'arfex_latex(paste0("f\'({_r_str(var_name)}) = ", d1_txt))')
        elif op == "feols":
            lines = _req_guard(("fixest",)) + [
                f"mod_fe <- fixest::feols({y} ~ {x} | {extra}, data = {df})",
                "print(summary(mod_fe))",
            ]
            if want_tex:
                lines += [
                    'tab_fe <- paste(utils::capture.output(fixest::etable(mod_fe, tex = TRUE)), collapse = "\\n")',
                    "arfex_latex(tab_fe)",
                ]
        elif op == "desc":
            cols = _split_cols(self.x_edit.text())
            if cols:
                c_vec = ", ".join(f'"{_r_str(c)}"' for c in cols)
                sel = f"nums <- {df}[, c({c_vec}), drop = FALSE]"
            else:
                sel = f"nums <- {df}[, sapply({df}, is.numeric), drop = FALSE]"
            lines = [
                f"# Estadísticas descriptivas de {df}",
                sel,
                "resumen <- data.frame(",
                "  Variable = colnames(nums),",
                "  N        = sapply(nums, function(z) sum(!is.na(z))),",
                "  Media    = sapply(nums, mean, na.rm = TRUE),",
                "  DE       = sapply(nums, sd, na.rm = TRUE),",
                "  Min      = sapply(nums, min, na.rm = TRUE),",
                "  Max      = sapply(nums, max, na.rm = TRUE),",
                "  row.names = NULL",
                ")",
                "print(resumen)",
            ]
            if want_tex:
                lines.append(
                    'arfex_latex(resumen, caption = "Estadísticas descriptivas", label = "tab:desc", digits = 3)'
                )
        elif op == "corr":
            cols = _split_cols(self.x_edit.text())
            if cols:
                c_vec = ", ".join(f'"{_r_str(c)}"' for c in cols)
                sel = f"nums <- {df}[, c({c_vec}), drop = FALSE]"
            else:
                sel = f"nums <- {df}[, sapply({df}, is.numeric), drop = FALSE]"
            lines = [
                f"# Matriz de correlaciones de {df}",
                sel,
                'mat_cor <- stats::cor(nums, use = "pairwise.complete.obs")',
                "print(round(mat_cor, 3))",
            ]
            if want_tex:
                lines.append(
                    'arfex_latex(mat_cor, caption = "Matriz de correlaciones", label = "tab:corr", digits = 3, include_rownames = TRUE)'
                )
            if want_plot:
                lines += [
                    "arfex_plot(function() {",
                    '  graphics::pairs(nums, pch = 19, col = rgb(0.43, 0.08, 0.14, 0.55), main = "Matriz de dispersión")',
                    "})",
                ]
        elif op == "test":
            if var == "anova":
                lines = [
                    f"# ANOVA de un factor sobre {df}",
                    f"res_aov <- stats::aov({y} ~ factor({x}), data = {df})",
                    "print(summary(res_aov))",
                ]
            elif var == "normality":
                lines = _req_guard(("tseries",)) + [
                    f"# Pruebas de normalidad en residuos de {y} ~ {x}",
                    f"mod_n <- lm({y} ~ {x}, data = {df})",
                    "r_res <- stats::residuals(mod_n)",
                    "print(tseries::jarque.bera.test(r_res))",
                    "if (length(r_res) >= 3 && length(r_res) <= 5000) {",
                    "  print(stats::shapiro.test(r_res))",
                    "}",
                ]
            else:
                lines = [
                    f"# Prueba t de dos muestras sobre {df}",
                    f"print(stats::t.test({y} ~ {x}, data = {df}))",
                ]
        elif op == "import":
            lines = [
                "# Importar datos con detección automática de formato",
                f'{df} <- arfex_read_data("{fpath}")',
                f'cat("Dimensiones:", nrow({df}), "filas x", ncol({df}), "columnas\\n\\n")',
                f"print(utils::head({df}, 10))",
            ]
            if want_tex:
                lines += [
                    f"nums <- {df}[, sapply({df}, is.numeric), drop = FALSE]",
                    "if (ncol(nums) > 0) {",
                    "  res <- data.frame(",
                    "    Variable = colnames(nums),",
                    "    Media = sapply(nums, mean, na.rm = TRUE),",
                    "    DE = sapply(nums, sd, na.rm = TRUE),",
                    "    row.names = NULL",
                    "  )",
                    '  arfex_latex(res, caption = "Resumen inicial de datos", label = "tab:import_desc", digits = 2)',
                    "}",
                ]
            if want_plot:
                lines += [
                    f"nums <- {df}[, sapply({df}, is.numeric), drop = FALSE]",
                    "if (ncol(nums) > 0) {",
                    "  arfex_plot(function() {",
                    '    graphics::hist(nums[[1]], col = "#6E1423", border = "white",',
                    '                   xlab = colnames(nums)[1], main = paste("Distribución de", colnames(nums)[1]))',
                    "  })",
                    "}",
                ]
        elif op == "plot":
            if var == "bar":
                lines = [
                    "arfex_plot(function() {",
                    f'  barplot({df}${y}, names.arg = {df}${x}, col = "#6E1423", border = NA,',
                    f'          ylab = "{_r_str(y)}", main = "{_r_str(y)} por {_r_str(x)}")',
                    '  grid(nx = NA, ny = NULL, col = "gray85")',
                    "})",
                ]
            elif var == "hist":
                lines = [
                    "arfex_plot(function() {",
                    f"  v <- stats::na.omit({df}${y})",
                    '  hist(v, probability = TRUE, col = rgb(0.43, 0.08, 0.14, 0.35), border = "white",',
                    f'       xlab = "{_r_str(y)}", main = "Histograma y densidad de {_r_str(y)}")',
                    '  lines(stats::density(v), col = "#6E1423", lwd = 2.2)',
                    '  grid(col = "gray86")',
                    "})",
                ]
            elif var == "line":
                lines = [
                    "arfex_plot(function() {",
                    f'  plot({df}${x}, {df}${y}, type = "l", col = "#6E1423", lwd = 2.2,',
                    f'       xlab = "{_r_str(x)}", ylab = "{_r_str(y)}", main = "Evolución de {_r_str(y)}")',
                    '  grid(col = "gray86")',
                    "})",
                ]
            elif var == "ggplot_ols":
                lines = _req_guard(("ggplot2",)) + [
                    "library(ggplot2)",
                    f"p <- ggplot({df}, aes(x = {x}, y = {y})) +",
                    '  geom_point(color = "#6E1423", alpha = 0.65, size = 2) +',
                    '  geom_smooth(method = "lm", color = "#1F4E79", fill = "#1F4E79", alpha = 0.16) +',
                    f'  labs(x = "{_r_str(x)}", y = "{_r_str(y)}", title = "{_r_str(y)} vs. {_r_str(x)}") +',
                    "  theme_minimal(base_size = 12)",
                    "arfex_plot(p)",
                ]
            elif var == "ggplot_bar":
                lines = _req_guard(("ggplot2",)) + [
                    "library(ggplot2)",
                    f"p <- ggplot({df}, aes(x = reorder({x}, {y}), y = {y})) +",
                    '  geom_col(fill = "#6E1423", width = 0.72) +',
                    "  coord_flip() +",
                    f'  labs(x = "{_r_str(x)}", y = "{_r_str(y)}", title = "{_r_str(y)} por {_r_str(x)}") +',
                    "  theme_minimal(base_size = 12)",
                    "arfex_plot(p)",
                ]
            else:
                lines = [
                    "arfex_plot(function() {",
                    f"  ord <- order({df}${x})",
                    f"  fit <- lm({y} ~ {x}, data = {df})",
                    f"  nd <- data.frame({x} = {df}${x}[ord])",
                    '  pr <- predict(fit, newdata = nd, interval = "confidence")',
                    f"  plot({df}${x}, {df}${y}, pch = 19, col = rgb(0.43, 0.08, 0.14, 0.55),",
                    f'       xlab = "{_r_str(x)}", ylab = "{_r_str(y)}", main = "{_r_str(y)} vs. {_r_str(x)} (OLS)")',
                    '  grid(col = "gray86")',
                    f'  polygon(c(nd${x}, rev(nd${x})), c(pr[, "lwr"], rev(pr[, "upr"])),',
                    "          col = rgb(0.43, 0.08, 0.14, 0.16), border = NA)",
                    f'  lines(nd${x}, pr[, "fit"], col = "#6E1423", lwd = 2.4)',
                    "})",
                ]

        self.preview.setPlainText("\n".join(lines))


def _johansen_code(p: dict[str, str]) -> str:
    cols = _split_cols(p["extra"]) or ["y1", "y2"]
    c_vec = ", ".join(f'"{_r_str(c)}"' for c in cols)
    return (
        "\n".join(_req_guard(("urca",)))
        + "\n"
        + f"mat_jo <- stats::na.omit({p['df']}[, c({c_vec}), drop = FALSE])\n"
        + 'res_jo <- urca::ca.jo(mat_jo, type = "trace", ecdet = "const", K = 2)\n'
        + "print(summary(res_jo))"
    )


def _auto_arima_code(p: dict[str, str]) -> str:
    freq = _safe_int(p["extra"], 4)
    return (
        "\n".join(_req_guard(("forecast",)))
        + "\n"
        + f"serie_ts <- stats::ts(stats::na.omit({p['df']}${p['y']}), frequency = {freq})\n"
        + "fit_ar <- forecast::auto.arima(serie_ts)\n"
        + "print(summary(fit_ar))\n"
        + "fc <- forecast::forecast(fit_ar, h = 8)\n"
        + "print(fc)\n"
        + "arfex_plot(function() {\n"
        + f'  plot(fc, main = "{p["title"]}", ylab = "{p["y"]}")\n'
        + '  grid(col = "gray86")\n'
        + "})"
    )


def _ts_decomp_code(p: dict[str, str]) -> str:
    freq = _safe_int(p["extra"], 4)
    return (
        f"serie_ts <- stats::ts(stats::na.omit({p['df']}${p['y']}), frequency = {freq})\n"
        + 'dec <- stats::decompose(serie_ts, type = "additive")\n'
        + "arfex_plot(function() {\n"
        + '  plot(dec, col = "#6E1423")\n'
        + "}, width = 8.0, height = 6.2)"
    )


_R_MACROS: list[dict[str, object]] = [
    # --- Datos ---
    {
        "id": "read_csv",
        "cat": "Datos",
        "reqs": (),
        "name": "Importar CSV / TSV / RDS (arfex_read_data)",
        "desc": "Detecta coma, punto y coma, tabulador o RDS (R base).",
        "fields": ("file", "df"),
        "fn": lambda p: f'{p["df"]} <- arfex_read_data("{p["file"]}")\nstr({p["df"]})\nhead({p["df"]}, 6)',
    },
    {
        "id": "read_xlsx",
        "cat": "Datos",
        "reqs": ("readxl",),
        "name": "Importar Excel (.xlsx / .xls)",
        "desc": "Usa readxl vía arfex_read_data().",
        "fields": ("file", "df"),
        "fn": lambda p: "\n".join(_req_guard(("readxl",))) + f'\n{p["df"]} <- arfex_read_data("{p["file"]}")\nstr({p["df"]})',
    },
    {
        "id": "read_dta",
        "cat": "Datos",
        "reqs": ("haven",),
        "name": "Importar Stata (.dta) / SPSS (.sav)",
        "desc": "Usa haven vía arfex_read_data().",
        "fields": ("file", "df"),
        "fn": lambda p: "\n".join(_req_guard(("haven",))) + f'\n{p["df"]} <- arfex_read_data("{p["file"]}")\nstr({p["df"]})',
    },
    {
        "id": "read_json",
        "cat": "Datos",
        "reqs": ("jsonlite",),
        "name": "Importar JSON",
        "desc": "Usa jsonlite vía arfex_read_data().",
        "fields": ("file", "df"),
        "fn": lambda p: "\n".join(_req_guard(("jsonlite",))) + f'\n{p["df"]} <- arfex_read_data("{p["file"]}")\nstr({p["df"]})',
    },
    {
        "id": "dplyr_summary",
        "cat": "Datos",
        "reqs": ("dplyr",),
        "name": "Agrupar y resumir por categoría (dplyr)",
        "desc": "Extra = columna de grupo; y = variable numérica a resumir.",
        "fields": ("df", "y", "extra", "caption", "label"),
        "fn": lambda p: (
            "\n".join(_req_guard(("dplyr",)))
            + f'\nres_grp <- {p["df"]} |>\n'
            + f'  dplyr::group_by({p["extra"]}) |>\n'
            + "  dplyr::summarise(\n"
            + "    N = dplyr::n(),\n"
            + f'    Media = mean({p["y"]}, na.rm = TRUE),\n'
            + f'    DE = stats::sd({p["y"]}, na.rm = TRUE),\n'
            + '    .groups = "drop"\n'
            + "  )\n"
            + "print(res_grp)\n"
            + f'arfex_latex(as.data.frame(res_grp), caption = "{p["caption"]}", label = "{p["label"]}", digits = 3)'
        ),
    },
    {
        "id": "clean_na",
        "cat": "Datos",
        "reqs": (),
        "name": "Limpiar NAs y revisar faltantes",
        "desc": "Cuenta valores perdidos por columna y crea copia completa (R base).",
        "fields": ("df",),
        "fn": lambda p: (
            f'print(colSums(is.na({p["df"]})))\n'
            f'{p["df"]}_limpio <- stats::na.omit({p["df"]})\n'
            f'cat("Filas antes:", nrow({p["df"]}), "| después:", nrow({p["df"]}_limpio), "\\n")'
        ),
    },
    # --- Econometría ---
    {
        "id": "ols_tex",
        "cat": "Econometría",
        "reqs": (),
        "name": "Regresión OLS (lm) + tabla LaTeX",
        "desc": "Estima por MCO y envía tabla booktabs a la pestaña LaTeX (R base).",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            f'mod_ols <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            "print(summary(mod_ols))\n"
            f'arfex_latex(mod_ols, caption = "{p["caption"]}", label = "{p["label"]}")'
        ),
    },
    {
        "id": "ols_broom",
        "cat": "Econometría",
        "reqs": ("broom",),
        "name": "OLS ordenado con IC 95% (broom::tidy)",
        "desc": "Devuelve tabla limpia de estimadores, EE e intervalos de confianza.",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            "\n".join(_req_guard(("broom",)))
            + f'\nmod_lm <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "tb <- as.data.frame(broom::tidy(mod_lm, conf.int = TRUE))\n"
            + "print(tb)\n"
            + f'arfex_latex(tb, caption = "{p["caption"]}", label = "{p["label"]}", digits = 3)'
        ),
    },
    {
        "id": "logit",
        "cat": "Econometría",
        "reqs": (),
        "name": "Modelo Logit (glm binomial)",
        "desc": "Estimación binaria con tabla LaTeX (R base).",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            f'mod_logit <- glm({p["y"]} ~ {p["x"]}, data = {p["df"]}, family = binomial(link = "logit"))\n'
            "print(summary(mod_logit))\n"
            f'arfex_latex(mod_logit, caption = "{p["caption"]}", label = "{p["label"]}")'
        ),
    },
    {
        "id": "probit",
        "cat": "Econometría",
        "reqs": (),
        "name": "Modelo Probit (glm binomial)",
        "desc": "Estimación binaria con enlace probit y tabla LaTeX (R base).",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            f'mod_probit <- glm({p["y"]} ~ {p["x"]}, data = {p["df"]}, family = binomial(link = "probit"))\n'
            "print(summary(mod_probit))\n"
            f'arfex_latex(mod_probit, caption = "{p["caption"]}", label = "{p["label"]}")'
        ),
    },
    {
        "id": "rlm_mass",
        "cat": "Econometría",
        "reqs": ("MASS",),
        "name": "Regresión robusta a outliers (MASS::rlm)",
        "desc": "M-estimación de Huber con tabla LaTeX.",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            "\n".join(_req_guard(("MASS",)))
            + f'\nmod_rlm <- MASS::rlm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "print(summary(mod_rlm))\n"
            + "s_rlm <- as.data.frame(summary(mod_rlm)$coefficients)\n"
            + f'arfex_latex(s_rlm, caption = "{p["caption"]}", label = "{p["label"]}", include_rownames = TRUE)'
        ),
    },
    {
        "id": "negbin_mass",
        "cat": "Econometría",
        "reqs": ("MASS",),
        "name": "Binomial negativa para conteo (MASS::glm.nb)",
        "desc": "Alternativa a Poisson cuando hay sobredispersión.",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            "\n".join(_req_guard(("MASS",)))
            + f'\nmod_nb <- MASS::glm.nb({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "print(summary(mod_nb))\n"
            + f'arfex_latex(mod_nb, caption = "{p["caption"]}", label = "{p["label"]}")'
        ),
    },
    {
        "id": "robust_se",
        "cat": "Econometría",
        "reqs": ("sandwich", "lmtest"),
        "name": "Errores estándar robustos HC1 (sandwich)",
        "desc": "Opcional: útil ante heterocedasticidad (requiere sandwich + lmtest).",
        "fields": ("df", "y", "x"),
        "fn": lambda p: (
            "\n".join(_req_guard(("sandwich", "lmtest")))
            + f'\nmod_ols <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + 'vc_hc1 <- sandwich::vcovHC(mod_ols, type = "HC1")\n'
            + "print(lmtest::coeftest(mod_ols, vcov. = vc_hc1))"
        ),
    },
    {
        "id": "feols",
        "cat": "Econometría",
        "reqs": ("fixest",),
        "name": "Efectos fijos (fixest::feols)",
        "desc": "Opcional: Extra = efectos fijos (p. ej. id + anio).",
        "fields": ("df", "y", "x", "extra"),
        "fn": lambda p: (
            "\n".join(_req_guard(("fixest",)))
            + f'\nmod_fe <- fixest::feols({p["y"]} ~ {p["x"]} | {p["extra"]}, data = {p["df"]})\n'
            + "print(summary(mod_fe))\n"
            + 'arfex_latex(paste(utils::capture.output(fixest::etable(mod_fe, tex = TRUE)), collapse = "\\n"))'
        ),
    },
    {
        "id": "feols_iv",
        "cat": "Econometría",
        "reqs": ("fixest",),
        "name": "Variables instrumentales 2SLS (fixest)",
        "desc": "Opcional: Extra = endógena ~ instrumento.",
        "fields": ("df", "y", "x", "extra"),
        "fn": lambda p: (
            "\n".join(_req_guard(("fixest",)))
            + f'\nmod_iv <- fixest::feols({p["y"]} ~ {p["x"]} | {p["extra"]}, data = {p["df"]})\n'
            + "print(summary(mod_iv))"
        ),
    },
    # --- Series de tiempo ---
    {
        "id": "adf_kpss",
        "cat": "Series de tiempo",
        "reqs": ("tseries",),
        "name": "Raíz unitaria: ADF + KPSS (tseries)",
        "desc": "Evalúa estacionariedad de la serie y desde ambas hipótesis nulas.",
        "fields": ("df", "y"),
        "fn": lambda p: (
            "\n".join(_req_guard(("tseries",)))
            + f"\nserie <- stats::na.omit({p['df']}${p['y']})\n"
            + "print(tseries::adf.test(serie))\n"
            + "print(tseries::kpss.test(serie))"
        ),
    },
    {
        "id": "ur_df",
        "cat": "Series de tiempo",
        "reqs": ("urca",),
        "name": "Dickey-Fuller Aumentado (urca::ur.df)",
        "desc": "Selección automática de rezagos por AIC con intercepto (drift).",
        "fields": ("df", "y"),
        "fn": lambda p: (
            "\n".join(_req_guard(("urca",)))
            + f"\nserie <- stats::na.omit({p['df']}${p['y']})\n"
            + 'res_ur <- urca::ur.df(serie, type = "drift", selectlags = "AIC")\n'
            + "print(summary(res_ur))"
        ),
    },
    {
        "id": "johansen",
        "cat": "Series de tiempo",
        "reqs": ("urca",),
        "name": "Cointegración de Johansen (urca::ca.jo)",
        "desc": "Extra = columnas separadas por coma (p. ej. pib, consumo).",
        "fields": ("df", "extra"),
        "fn": _johansen_code,
    },
    {
        "id": "auto_arima",
        "cat": "Series de tiempo",
        "reqs": ("forecast",),
        "name": "Modelo ARIMA automático + pronóstico (forecast)",
        "desc": "Extra = frecuencia de la serie (4 trimestral, 12 mensual, 1 anual).",
        "fields": ("df", "y", "extra", "title"),
        "fn": _auto_arima_code,
    },
    {
        "id": "ts_decomp",
        "cat": "Series de tiempo",
        "reqs": (),
        "name": "Descomposición estacional (R base)",
        "desc": "Extra = frecuencia (ej. 4 o 12; requiere al menos 2 ciclos completos).",
        "fields": ("df", "y", "extra"),
        "fn": _ts_decomp_code,
    },
    # --- Diagnóstico ---
    {
        "id": "diag_2x2",
        "cat": "Diagnóstico",
        "reqs": (),
        "name": "Panel de diagnóstico 2×2 de residuos",
        "desc": "Residuos vs ajustados, Q-Q, Scale-Location y Leverage (R base).",
        "fields": ("df", "y", "x"),
        "fn": lambda p: (
            f'mod_diag <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            "arfex_plot(function() {\n"
            "  op <- par(mfrow = c(2, 2), mar = c(4.2, 4.2, 2.6, 1.2))\n"
            "  on.exit(par(op), add = TRUE)\n"
            "  plot(mod_diag, col = rgb(0.43, 0.08, 0.14, 0.65), pch = 19)\n"
            "}, width = 8.0, height = 6.2)"
        ),
    },
    {
        "id": "bp_test",
        "cat": "Diagnóstico",
        "reqs": ("lmtest",),
        "name": "Heterocedasticidad: Breusch-Pagan (lmtest)",
        "desc": "Prueba H0 de homocedasticidad.",
        "fields": ("df", "y", "x"),
        "fn": lambda p: (
            "\n".join(_req_guard(("lmtest",)))
            + f'\nmod_bp <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "print(lmtest::bptest(mod_bp))"
        ),
    },
    {
        "id": "dw_bg_test",
        "cat": "Diagnóstico",
        "reqs": ("lmtest",),
        "name": "Autocorrelación: Durbin-Watson + Breusch-Godfrey",
        "desc": "Evalúa correlación serial en residuos con lmtest.",
        "fields": ("df", "y", "x"),
        "fn": lambda p: (
            "\n".join(_req_guard(("lmtest",)))
            + f'\nmod_ac <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "print(lmtest::dwtest(mod_ac))\n"
            + "print(lmtest::bgtest(mod_ac, order = 1))"
        ),
    },
    {
        "id": "reset_test",
        "cat": "Diagnóstico",
        "reqs": ("lmtest",),
        "name": "Especificación: Ramsey RESET (lmtest)",
        "desc": "Contrasta omisión de no linealidades.",
        "fields": ("df", "y", "x"),
        "fn": lambda p: (
            "\n".join(_req_guard(("lmtest",)))
            + f'\nmod_rs <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + 'print(lmtest::resettest(mod_rs, power = 2:3, type = "fitted"))'
        ),
    },
    {
        "id": "jb_sw_test",
        "cat": "Diagnóstico",
        "reqs": ("tseries",),
        "name": "Normalidad: Jarque-Bera + Shapiro-Wilk",
        "desc": "Evalúa normalidad de residuos (Shapiro se corre si 3 <= N <= 5000).",
        "fields": ("df", "y", "x"),
        "fn": lambda p: (
            "\n".join(_req_guard(("tseries",)))
            + f'\nmod_n <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "r_res <- stats::residuals(mod_n)\n"
            + "print(tseries::jarque.bera.test(r_res))\n"
            + "if (length(r_res) >= 3 && length(r_res) <= 5000) {\n"
            + "  print(stats::shapiro.test(r_res))\n"
            + "}"
        ),
    },
    # --- Gráficas ---
    {
        "id": "gg_scatter",
        "cat": "Gráficas",
        "reqs": ("ggplot2",),
        "name": "ggplot2 dispersión + OLS + IC 95%",
        "desc": "Exporta PNG y PDF vectorial estilo ArfeX.",
        "fields": ("df", "y", "x", "title"),
        "fn": lambda p: (
            "\n".join(_req_guard(("ggplot2",)))
            + "\nlibrary(ggplot2)\n"
            + f'p <- ggplot({p["df"]}, aes(x = {p["x"]}, y = {p["y"]})) +\n'
            + '  geom_point(color = "#6E1423", alpha = 0.65, size = 2.1) +\n'
            + '  geom_smooth(method = "lm", color = "#1F4E79", fill = "#1F4E79", alpha = 0.16) +\n'
            + f'  labs(title = "{p["title"]}", x = "{p["x"]}", y = "{p["y"]}") +\n'
            + "  theme_minimal(base_size = 12)\n"
            + "arfex_plot(p)"
        ),
    },
    {
        "id": "gg_bar",
        "cat": "Gráficas",
        "reqs": ("ggplot2",),
        "name": "ggplot2 barras ordenadas (horizontal)",
        "desc": "Comparación rápida por categoría (PNG + PDF vectorial).",
        "fields": ("df", "x", "y", "title"),
        "fn": lambda p: (
            "\n".join(_req_guard(("ggplot2",)))
            + "\nlibrary(ggplot2)\n"
            + f'p <- ggplot({p["df"]}, aes(x = reorder({p["x"]}, {p["y"]}), y = {p["y"]})) +\n'
            + '  geom_col(fill = "#6E1423", width = 0.72) +\n'
            + "  coord_flip() +\n"
            + f'  labs(title = "{p["title"]}", x = "{p["x"]}", y = "{p["y"]}") +\n'
            + "  theme_minimal(base_size = 12)\n"
            + "arfex_plot(p)"
        ),
    },
    {
        "id": "gg_hist",
        "cat": "Gráficas",
        "reqs": ("ggplot2",),
        "name": "ggplot2 histograma + densidad",
        "desc": "Distribución de variable numérica y (PNG + PDF vectorial).",
        "fields": ("df", "y", "title"),
        "fn": lambda p: (
            "\n".join(_req_guard(("ggplot2",)))
            + "\nlibrary(ggplot2)\n"
            + f'p <- ggplot({p["df"]}, aes(x = {p["y"]})) +\n'
            + '  geom_histogram(aes(y = after_stat(density)), bins = 20, fill = "#6E1423", alpha = 0.45, color = "white") +\n'
            + '  geom_density(color = "#6E1423", linewidth = 1.0) +\n'
            + f'  labs(title = "{p["title"]}", x = "{p["y"]}", y = "Densidad") +\n'
            + "  theme_minimal(base_size = 12)\n"
            + "arfex_plot(p)"
        ),
    },
    {
        "id": "gg_line",
        "cat": "Gráficas",
        "reqs": ("ggplot2",),
        "name": "ggplot2 serie / línea temporal",
        "desc": "Evolución temporal y vs x (PNG + PDF vectorial).",
        "fields": ("df", "x", "y", "title"),
        "fn": lambda p: (
            "\n".join(_req_guard(("ggplot2",)))
            + "\nlibrary(ggplot2)\n"
            + f'p <- ggplot({p["df"]}, aes(x = {p["x"]}, y = {p["y"]})) +\n'
            + '  geom_line(color = "#6E1423", linewidth = 1.0) +\n'
            + '  geom_point(color = "#6E1423", size = 1.6, alpha = 0.75) +\n'
            + f'  labs(title = "{p["title"]}", x = "{p["x"]}", y = "{p["y"]}") +\n'
            + "  theme_minimal(base_size = 12)\n"
            + "arfex_plot(p)"
        ),
    },
    {
        "id": "ts_plot",
        "cat": "Gráficas",
        "reqs": (),
        "name": "Serie económica (R base)",
        "desc": "Gráfica ligera sin dependencias externas (PNG + PDF vectorial).",
        "fields": ("df", "x", "y", "title"),
        "fn": lambda p: (
            "arfex_plot(function() {\n"
            f'  plot({p["df"]}${p["x"]}, {p["df"]}${p["y"]}, type = "l", lwd = 2.2, col = "#6E1423",\n'
            f'       xlab = "{p["x"]}", ylab = "{p["y"]}", main = "{p["title"]}")\n'
            '  grid(col = "gray86")\n'
            "})"
        ),
    },
    # --- LaTeX ---
    {
        "id": "tex_desc",
        "cat": "LaTeX",
        "reqs": (),
        "name": "Tabla booktabs de estadísticas descriptivas",
        "desc": "Genera tabla LaTeX de columnas numéricas sin paquetes externos.",
        "fields": ("df", "caption", "label"),
        "fn": lambda p: (
            f'nums <- {p["df"]}[, sapply({p["df"]}, is.numeric), drop = FALSE]\n'
            "res_desc <- data.frame(\n"
            "  Variable = colnames(nums),\n"
            "  N        = sapply(nums, function(z) sum(!is.na(z))),\n"
            "  Media    = sapply(nums, mean, na.rm = TRUE),\n"
            "  DE       = sapply(nums, sd, na.rm = TRUE),\n"
            "  Min      = sapply(nums, min, na.rm = TRUE),\n"
            "  Max      = sapply(nums, max, na.rm = TRUE),\n"
            "  row.names = NULL\n"
            ")\n"
            f'arfex_latex(res_desc, caption = "{p["caption"]}", label = "{p["label"]}", digits = 2)'
        ),
    },
    {
        "id": "tex_corr",
        "cat": "LaTeX",
        "reqs": (),
        "name": "Tabla booktabs de correlaciones",
        "desc": "Exporta matriz de correlación a LaTeX sin paquetes externos.",
        "fields": ("df", "caption", "label"),
        "fn": lambda p: (
            f'nums <- {p["df"]}[, sapply({p["df"]}, is.numeric), drop = FALSE]\n'
            'mc <- stats::cor(nums, use = "pairwise.complete.obs")\n'
            f'arfex_latex(mc, caption = "{p["caption"]}", label = "{p["label"]}", digits = 3, include_rownames = TRUE)'
        ),
    },
    {
        "id": "tex_tidy",
        "cat": "LaTeX",
        "reqs": ("broom",),
        "name": "Tabla de coeficientes + IC 95% (broom)",
        "desc": "Usa broom::tidy() + arfex_latex() (sin requerir modelsummary).",
        "fields": ("df", "y", "x", "caption", "label"),
        "fn": lambda p: (
            "\n".join(_req_guard(("broom",)))
            + f'\nmod_t <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + "tb <- as.data.frame(broom::tidy(mod_t, conf.int = TRUE))\n"
            + f'arfex_latex(tb, caption = "{p["caption"]}", label = "{p["label"]}", digits = 3)'
        ),
    },
    {
        "id": "tex_modelsummary",
        "cat": "LaTeX",
        "reqs": ("modelsummary",),
        "name": "Tabla de publicación (modelsummary)",
        "desc": "Opcional: requiere modelsummary.",
        "fields": ("df", "y", "x", "caption"),
        "fn": lambda p: (
            "\n".join(_req_guard(("modelsummary",)))
            + f'\nmod_ms <- lm({p["y"]} ~ {p["x"]}, data = {p["df"]})\n'
            + f'tab_ms <- modelsummary::modelsummary(mod_ms, output = "latex", stars = TRUE, title = "{p["caption"]}")\n'
            + "arfex_latex(as.character(tab_ms))"
        ),
    },
    {
        "id": "tex_tikzdevice",
        "cat": "LaTeX",
        "reqs": ("tikzDevice",),
        "name": "Exportar gráfica a TikZ/LaTeX (tikzDevice)",
        "desc": "Opcional: genera archivo grafica_r.tex con tipografía LaTeX.",
        "fields": ("df", "x", "y", "title"),
        "fn": lambda p: (
            "\n".join(_req_guard(("tikzDevice",)))
            + '\ntikzDevice::tikz(file = "grafica_r.tex", width = 5.5, height = 3.6, standAlone = FALSE)\n'
            + f'plot({p["df"]}${p["x"]}, {p["df"]}${p["y"]}, pch = 19, xlab = "{p["x"]}", ylab = "{p["y"]}", main = "{p["title"]}")\n'
            + "grDevices::dev.off()\n"
            + 'cat("Generado: grafica_r.tex\\n")'
        ),
    },
]


class RMacroPanel(QWidget):
    """Catálogo parametrizable de macros R para datos, econometría, series y LaTeX."""

    insert_requested = Signal(str)
    run_requested = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        highlighter_factory: Callable[[object], object] | None = None,
    ):
        super().__init__(parent)
        self._hl = None
        self._highlighter_factory = highlighter_factory
        self._installed = detect_installed_r_pkgs()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)

        self._form = QFormLayout()
        cat_row_w = QWidget()
        cat_lay = QHBoxLayout(cat_row_w)
        cat_lay.setContentsMargins(0, 0, 0, 0)
        self.cat_combo = QComboBox()
        cats = ["Todas"] + list(dict.fromkeys(str(m["cat"]) for m in _R_MACROS))
        for c in cats:
            self.cat_combo.addItem(c, c)
        self.chk_only_installed = QCheckBox("Solo instalados")
        self.btn_refresh = QPushButton("Recargar")
        self.btn_refresh.clicked.connect(self._refresh_packages)
        cat_lay.addWidget(self.cat_combo, 1)
        cat_lay.addWidget(self.chk_only_installed)
        cat_lay.addWidget(self.btn_refresh)
        self._form.addRow("Categoría:", cat_row_w)

        self.macro_combo = QComboBox()
        self._form.addRow("Macro R:", self.macro_combo)

        self._file_row_w = QWidget()
        f_lay = QHBoxLayout(self._file_row_w)
        f_lay.setContentsMargins(0, 0, 0, 0)
        self.file_edit = QLineEdit("datos.csv")
        self.btn_browse = QPushButton("Examinar…")
        self.btn_browse.clicked.connect(self._browse_file)
        f_lay.addWidget(self.file_edit, 1)
        f_lay.addWidget(self.btn_browse)
        self._form.addRow("Archivo:", self._file_row_w)

        self.df_edit = QLineEdit("datos")
        self._form.addRow("Data frame:", self.df_edit)

        self.y_edit = QLineEdit("log_w")
        self._form.addRow("Variable y:", self.y_edit)

        self.x_edit = QLineEdit("educ + exper")
        self._form.addRow("Variable / x:", self.x_edit)

        self.extra_edit = QLineEdit("4")
        self._form.addRow("Extra (FE/IV/frec):", self.extra_edit)

        self.title_edit = QLineEdit("Relación económica")
        self._form.addRow("Título gráfica:", self.title_edit)

        self.caption_edit = QLineEdit("Resultados de estimación")
        self._form.addRow("Caption LaTeX:", self.caption_edit)

        self.label_edit = QLineEdit("tab:modelo_r")
        self._form.addRow("Label LaTeX:", self.label_edit)

        self.desc_lbl = QLabel("")
        self.desc_lbl.setWordWrap(True)

        btns = QHBoxLayout()
        self.btn_insert = QPushButton("Insertar en cursor")
        self.btn_run = QPushButton("Ejecutar macro")
        self.btn_copy = QPushButton("Copiar")
        btns.addWidget(self.btn_insert)
        btns.addWidget(self.btn_run)
        btns.addWidget(self.btn_copy)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(_mono_font(10))
        self.preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        if self._highlighter_factory is not None:
            self._hl = self._highlighter_factory(self.preview.document())

        lay.addLayout(self._form)
        lay.addWidget(self.desc_lbl)
        lay.addLayout(btns)
        lay.addWidget(self.preview, 1)

        self._field_widgets = {
            "file": self._file_row_w,
            "df": self.df_edit,
            "y": self.y_edit,
            "x": self.x_edit,
            "extra": self.extra_edit,
            "title": self.title_edit,
            "caption": self.caption_edit,
            "label": self.label_edit,
        }

        self.cat_combo.currentIndexChanged.connect(self._populate_macros)
        self.chk_only_installed.toggled.connect(self._populate_macros)
        self.macro_combo.currentIndexChanged.connect(self._on_macro_changed)
        for edit in (
            self.file_edit,
            self.df_edit,
            self.y_edit,
            self.x_edit,
            self.extra_edit,
            self.title_edit,
            self.caption_edit,
            self.label_edit,
        ):
            edit.textChanged.connect(self._rebuild_preview)

        self.btn_insert.clicked.connect(lambda: self.insert_requested.emit(self.preview.toPlainText()))
        self.btn_run.clicked.connect(lambda: self.run_requested.emit(self.preview.toPlainText()))
        self.btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.preview.toPlainText()))

        self._populate_macros()

    def _refresh_packages(self) -> None:
        self._installed = detect_installed_r_pkgs(refresh=True)
        self._populate_macros()

    def set_theme(self, theme: str) -> None:
        if self._hl is not None and hasattr(self._hl, "set_theme"):
            self._hl.set_theme(theme)

    def _browse_file(self) -> None:
        chosen = _pick_data_file(self, self.file_edit.text())
        if chosen:
            self.file_edit.setText(chosen)

    def _populate_macros(self) -> None:
        cat = self.cat_combo.currentData() or "Todas"
        only_ok = self.chk_only_installed.isChecked()
        prev_id = None
        cur_data = self.macro_combo.currentData()
        if isinstance(cur_data, dict):
            prev_id = cur_data.get("id")

        self.macro_combo.blockSignals(True)
        self.macro_combo.clear()
        sel_idx = 0
        for m in _R_MACROS:
            if cat != "Todas" and m["cat"] != cat:
                continue
            reqs = tuple(m.get("reqs", ()))
            miss = _missing_pkgs(reqs, self._installed)
            if only_ok and miss:
                continue
            badge = _pkg_badge(reqs, self._installed)
            self.macro_combo.addItem(f"[{m['cat']}] {m['name']} {badge}", m)
            if m.get("id") == prev_id:
                sel_idx = self.macro_combo.count() - 1
        if self.macro_combo.count() > 0:
            self.macro_combo.setCurrentIndex(sel_idx)
        self.macro_combo.blockSignals(False)
        self._on_macro_changed()

    def _on_macro_changed(self) -> None:
        m = self.macro_combo.currentData()
        if not isinstance(m, dict):
            self.desc_lbl.setText("No hay macros que coincidan con el filtro.")
            self.preview.clear()
            return
        fields = set(m.get("fields", ()))
        for key, widget in self._field_widgets.items():
            _set_form_row_visible(self._form, widget, key in fields)

        desc = str(m.get("desc", ""))
        reqs = tuple(m.get("reqs", ()))
        miss = _missing_pkgs(reqs, self._installed)
        if miss:
            desc += f" — Falta: {_install_hint(miss)}"
        elif reqs:
            desc += f" — Listo ({', '.join(reqs)})."
        self.desc_lbl.setText(desc)
        self._rebuild_preview()

    def _rebuild_preview(self) -> None:
        m = self.macro_combo.currentData()
        if not isinstance(m, dict):
            return
        params = {
            "file": _r_path(self.file_edit.text() or "datos.csv"),
            "df": _safe_ident(self.df_edit.text(), "datos"),
            "y": _safe_ident(self.y_edit.text(), "y"),
            "x": _safe_ident(self.x_edit.text(), "x"),
            "extra": (self.extra_edit.text() or "4").strip(),
            "title": _r_str(self.title_edit.text() or "Relación económica"),
            "caption": _r_str(self.caption_edit.text() or "Resultados de estimación"),
            "label": _r_str(self.label_edit.text() or "tab:modelo_r"),
        }
        fn = m["fn"]
        self.preview.setPlainText(fn(params))
