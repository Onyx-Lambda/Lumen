"""Soporte puro del motor R para el IDE cuantitativo de ArfeX.

Módulo independiente de PySide6 para facilitar pruebas unitarias y de CI.
Reutiliza ``env_manager.py`` para resolver ``Rscript`` y respeta el protocolo
de etiquetas ``[[ARFEX_PLOT:...]]`` / ``[[ARFEX_LATEX:...]]`` del IDE.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Sequence

try:
    from env_manager import R_OPTIONAL_PACKAGES as _ENV_R_OPTIONAL_PACKAGES
except Exception:
    _ENV_R_OPTIONAL_PACKAGES = ("ggplot2", "modelsummary", "fixest")

R_OPTIONAL_PACKAGES: tuple[str, ...] = tuple(_ENV_R_OPTIONAL_PACKAGES)

PLOT_TAG_RE = re.compile(r"^\[\[ARFEX_PLOT:(.+)\]\]$")
LATEX_TAG_RE = re.compile(r"^\[\[ARFEX_LATEX:(.+)\]\]$")
LATEX_BLOCK_BEGIN = "[[ARFEX_LATEX_BEGIN]]"
LATEX_BLOCK_END = "[[ARFEX_LATEX_END]]"

_LATEX_ENV_START_RE = re.compile(
    r"^(?:\\begin\{|\\\[|\$\$|\\documentclass\b|%)",
    re.MULTILINE,
)


def resolve_rscript_executable() -> tuple[str | None, str | None]:
    """Resuelve el ejecutable ``Rscript`` usando ``env_manager`` o ``PATH``."""
    try:
        import env_manager as _em  # noqa: PLC0415
    except ImportError:
        exe = shutil.which("Rscript")
        if exe:
            return exe, None
        return None, (
            "No se encontró 'Rscript' en el sistema. "
            "Instala R y asegúrate de que 'Rscript' esté en el PATH."
        )

    cfg = _em.load_config()
    r_exe = _em.resolve_rscript(cfg)
    if r_exe:
        return r_exe, None

    diag = None
    if hasattr(_em, "diagnose_capability"):
        try:
            diag = _em.diagnose_capability("quant_r", cfg)
        except Exception:
            diag = None
    if diag is None and hasattr(_em, "diagnose_quant_r"):
        try:
            diag = _em.diagnose_quant_r(cfg)
        except Exception:
            diag = None

    msg = getattr(diag, "summary", None) or (str(diag) if diag else None)
    return None, msg or "El motor R está deshabilitado o 'Rscript' no se encuentra disponible."


def parse_quant_stdout(stdout_raw: str) -> tuple[str, list[str], list[str]]:
    """Separa salida estándar limpia, bloques LaTeX (línea o multilínea) y rutas de gráficas."""
    clean_out: list[str] = []
    latex_blocks: list[str] = []
    plot_paths: list[str] = []
    seen_plots: set[str] = set()

    in_latex_block = False
    buf: list[str] = []

    for line in stdout_raw.splitlines():
        stripped = line.strip()
        if in_latex_block:
            if stripped == LATEX_BLOCK_END:
                in_latex_block = False
                joined = "\n".join(buf).strip()
                if joined:
                    latex_blocks.append(joined)
                buf.clear()
            else:
                buf.append(line)
            continue

        if stripped == LATEX_BLOCK_BEGIN:
            in_latex_block = True
            buf.clear()
            continue

        mp = PLOT_TAG_RE.match(stripped)
        if mp:
            p = mp.group(1).strip()
            if p and p not in seen_plots and Path(p).is_file():
                seen_plots.add(p)
                plot_paths.append(p)
            continue

        ml = LATEX_TAG_RE.match(stripped)
        if ml:
            blk = ml.group(1).strip()
            if blk:
                latex_blocks.append(blk)
            continue

        clean_out.append(line)

    if in_latex_block and buf:
        joined = "\n".join(buf).strip()
        if joined:
            latex_blocks.append(joined)

    return "\n".join(clean_out), latex_blocks, plot_paths


def format_latex_blocks_for_output(blocks: Sequence[str]) -> str:
    """Formatea bloques LaTeX: conserva entornos/tablas tal cual y envuelve ecuaciones sueltas."""
    formatted: list[str] = []
    for raw in blocks:
        s = (raw or "").strip()
        if not s:
            continue
        if _LATEX_ENV_START_RE.match(s):
            formatted.append(s)
        else:
            formatted.append(f"\\[\n{s}\n\\]")
    return "\n\n".join(formatted)


_R_RUNNER_PREAMBLE = r'''
.arfex_plot_dir <- Sys.getenv("ARFEX_PLOT_DIR", unset = ".")
if (!dir.exists(.arfex_plot_dir)) {
  dir.create(.arfex_plot_dir, recursive = TRUE, showWarnings = FALSE)
}
.arfex_plot_dir <- normalizePath(.arfex_plot_dir, winslash = "/", mustWork = FALSE)
.arfex_exp_idx <- 0L
.arfex_emitted_plots <- character(0)

.arfex_open_png <- function(path, width = 1008, height = 672, res = 140) {
  if (isTRUE(capabilities("cairo"))) {
    grDevices::png(filename = path, width = width, height = height, res = res, bg = "white", type = "cairo")
  } else {
    grDevices::png(filename = path, width = width, height = height, res = res, bg = "white")
  }
}

.arfex_escape_tex <- function(x) {
  s <- as.character(x)
  s[is.na(s)] <- ""
  s <- gsub("\\", "<<ARFEX_BS>>", s, fixed = TRUE)
  s <- gsub("{", "\\{", s, fixed = TRUE)
  s <- gsub("}", "\\}", s, fixed = TRUE)
  s <- gsub("&", "\\&", s, fixed = TRUE)
  s <- gsub("%", "\\%", s, fixed = TRUE)
  s <- gsub("$", "\\$", s, fixed = TRUE)
  s <- gsub("#", "\\#", s, fixed = TRUE)
  s <- gsub("_", "\\_", s, fixed = TRUE)
  s <- gsub("~", "\\textasciitilde{}", s, fixed = TRUE)
  s <- gsub("^", "\\textasciicircum{}", s, fixed = TRUE)
  s <- gsub("<<ARFEX_BS>>", "\\textbackslash{}", s, fixed = TRUE)
  s
}

.arfex_fmt_num <- function(val, digits = 3L) {
  if (length(val) == 0L || is.na(val)) return("--")
  if (!is.finite(val)) return(as.character(val))
  formatC(val, format = "f", digits = as.integer(digits))
}

.arfex_fmt_pval <- function(p, digits = 3L) {
  if (length(p) == 0L || is.na(p)) return("--")
  if (p < 0.001) return("$<0.001$")
  .arfex_fmt_num(p, digits = digits)
}

.arfex_stars <- function(p) {
  if (length(p) == 0L || is.na(p)) return("")
  if (p < 0.01) return("$^{***}$")
  if (p < 0.05) return("$^{**}$")
  if (p < 0.10) return("$^{*}$")
  ""
}

.arfex_emit_latex <- function(tex) {
  txt <- paste(as.character(tex), collapse = "\n")
  txt <- trimws(txt)
  if (nzchar(txt)) {
    cat("[[ARFEX_LATEX_BEGIN]]\n", txt, "\n[[ARFEX_LATEX_END]]\n", sep = "")
    flush.console()
  }
  invisible(txt)
}

.arfex_df_to_latex <- function(df, caption = NULL, label = NULL, digits = 3L, include_rownames = FALSE) {
  df <- as.data.frame(df, stringsAsFactors = FALSE)
  if (isTRUE(include_rownames) && !is.null(rownames(df))) {
    df <- cbind(Variable = rownames(df), df, stringsAsFactors = FALSE)
  }
  col_names <- .arfex_escape_tex(colnames(df))
  aligns <- vapply(df, function(col) if (is.numeric(col)) "r" else "l", character(1))
  spec <- paste(aligns, collapse = "")

  rows <- character(nrow(df))
  for (i in seq_len(nrow(df))) {
    cells <- character(ncol(df))
    for (j in seq_len(ncol(df))) {
      v <- df[[j]][i]
      if (is.numeric(v)) {
        cells[j] <- .arfex_fmt_num(v, digits = digits)
      } else {
        cells[j] <- .arfex_escape_tex(v)
      }
    }
    rows[i] <- paste0(paste(cells, collapse = " & "), " \\\\")
  }

  lines <- c(
    paste0("\\begin{tabular}{", spec, "}"),
    "\\toprule",
    paste0(paste(col_names, collapse = " & "), " \\\\"),
    "\\midrule",
    rows,
    "\\bottomrule",
    "\\end{tabular}"
  )

  if (!is.null(caption) && nzchar(caption)) {
    lbl <- if (!is.null(label) && nzchar(label)) paste0("\\label{", label, "}") else NULL
    lines <- c(
      "\\begin{table}[htbp]",
      "\\centering",
      paste0("\\caption{", .arfex_escape_tex(caption), "}"),
      lbl,
      lines,
      "\\end{table}"
    )
  }
  paste(lines, collapse = "\n")
}

.arfex_lm_to_latex <- function(obj, caption = "Resultados de regresión", label = NULL, digits = 3L) {
  is_summary <- inherits(obj, c("summary.lm", "summary.glm"))
  s <- if (is_summary) obj else summary(obj)
  coefs <- s$coefficients
  if (is.null(coefs) || nrow(coefs) == 0L) {
    return("% Modelo sin coeficientes estimados.")
  }

  term_names <- rownames(coefs)
  term_names[term_names == "(Intercept)"] <- "Constante"
  stat_col_hdr <- if (inherits(s, "summary.glm") && grepl("z", colnames(coefs)[3], ignore.case = TRUE)) "$z$" else "$t$"

  rows <- character(nrow(coefs))
  for (i in seq_len(nrow(coefs))) {
    est <- .arfex_fmt_num(coefs[i, 1], digits = digits)
    se <- if (ncol(coefs) >= 2L) .arfex_fmt_num(coefs[i, 2], digits = digits) else "--"
    st <- if (ncol(coefs) >= 3L) .arfex_fmt_num(coefs[i, 3], digits = 2L) else "--"
    pv <- if (ncol(coefs) >= 4L) coefs[i, 4] else NA_real_
    rows[i] <- paste0(
      .arfex_escape_tex(term_names[i]), " & ",
      est, .arfex_stars(pv), " & (", se, ") & ",
      st, " & ", .arfex_fmt_pval(pv, digits = digits), " \\\\"
    )
  }

  n_obs <- tryCatch(
    if (is_summary) length(s$residuals) else stats::nobs(obj),
    error = function(e) NA_integer_
  )
  stats_rows <- character(0)
  if (!is.na(n_obs)) {
    stats_rows <- c(stats_rows, paste0("Observaciones ($N$) & \\multicolumn{4}{r}{", n_obs, "} \\\\"))
  }
  if (!is.null(s$r.squared)) {
    stats_rows <- c(stats_rows, paste0("$R^2$ & \\multicolumn{4}{r}{", .arfex_fmt_num(s$r.squared, digits = digits), "} \\\\"))
  }
  if (!is.null(s$adj.r.squared)) {
    stats_rows <- c(stats_rows, paste0("$R^2$ ajustado & \\multicolumn{4}{r}{", .arfex_fmt_num(s$adj.r.squared, digits = digits), "} \\\\"))
  }
  if (!is.null(s$aic) && is.finite(s$aic)) {
    stats_rows <- c(stats_rows, paste0("AIC & \\multicolumn{4}{r}{", .arfex_fmt_num(s$aic, digits = 2L), "} \\\\"))
  }

  lbl <- if (!is.null(label) && nzchar(label)) paste0("\\label{", label, "}") else NULL
  cap <- if (!is.null(caption) && nzchar(caption)) paste0("\\caption{", .arfex_escape_tex(caption), "}") else NULL

  lines <- c(
    "\\begin{table}[htbp]",
    "\\centering",
    cap,
    lbl,
    "\\begin{tabular}{lrrrr}",
    "\\toprule",
    paste0("Variable & Estimador & Error est. & ", stat_col_hdr, " & Valor $p$ \\\\"),
    "\\midrule",
    rows,
    "\\midrule",
    stats_rows,
    "\\bottomrule",
    "\\multicolumn{5}{l}{\\footnotesize Notas: $^{***}p<0.01$, $^{**}p<0.05$, $^{*}p<0.10$.} \\\\",
    "\\end{tabular}",
    "\\end{table}"
  )
  paste(lines, collapse = "\n")
}

arfex_latex <- function(x, caption = NULL, label = NULL, digits = 3L, include_rownames = FALSE) {
  if (inherits(x, c("lm", "summary.lm", "glm", "summary.glm"))) {
    cap <- if (is.null(caption)) "Resultados de regresión" else caption
    return(.arfex_emit_latex(.arfex_lm_to_latex(x, caption = cap, label = label, digits = digits)))
  }
  if (is.data.frame(x) || is.matrix(x) || is.table(x)) {
    return(.arfex_emit_latex(.arfex_df_to_latex(
      x, caption = caption, label = label, digits = digits, include_rownames = include_rownames
    )))
  }
  if (is.character(x)) {
    return(.arfex_emit_latex(x))
  }
  raw <- paste(utils::capture.output(print(x)), collapse = "\n")
  .arfex_emit_latex(raw)
}

arfex_read_data <- function(path, ...) {
  if (!is.character(path) || length(path) != 1L || !nzchar(path)) {
    stop("arfex_read_data() requiere una ruta de archivo válida.", call. = FALSE)
  }
  if (!file.exists(path)) {
    stop(paste0("Archivo no encontrado: ", path), call. = FALSE)
  }
  ext <- tolower(tools::file_ext(path))
  if (ext == "csv") {
    first_line <- tryCatch(readLines(path, n = 1L, warn = FALSE), error = function(e) "")
    if (length(first_line) == 1L && grepl(";", first_line, fixed = TRUE) && !grepl(",", first_line, fixed = TRUE)) {
      return(utils::read.csv2(path, stringsAsFactors = FALSE, ...))
    }
    return(utils::read.csv(path, stringsAsFactors = FALSE, ...))
  }
  if (ext %in% c("tsv", "tab", "txt")) {
    return(utils::read.delim(path, stringsAsFactors = FALSE, ...))
  }
  if (ext == "rds") {
    return(readRDS(path))
  }
  if (ext %in% c("rdata", "rda")) {
    e <- new.env(parent = emptyenv())
    objs <- load(path, envir = e)
    if (length(objs) == 1L) return(get(objs[1L], envir = e))
    return(as.list(e))
  }
  if (ext %in% c("xlsx", "xls")) {
    if (requireNamespace("readxl", quietly = TRUE)) {
      return(as.data.frame(readxl::read_excel(path, ...)))
    }
    if (ext == "xlsx" && requireNamespace("openxlsx", quietly = TRUE)) {
      return(openxlsx::read.xlsx(path, ...))
    }
    stop("Para leer Excel (.xlsx/.xls) instala el paquete 'readxl': install.packages('readxl')", call. = FALSE)
  }
  if (ext == "dta") {
    if (requireNamespace("haven", quietly = TRUE)) {
      return(as.data.frame(haven::read_dta(path, ...)))
    }
    if (requireNamespace("foreign", quietly = TRUE)) {
      return(foreign::read.dta(path, ...))
    }
    stop("Para leer bases Stata (.dta) instala el paquete 'haven': install.packages('haven')", call. = FALSE)
  }
  if (ext == "sav") {
    if (requireNamespace("haven", quietly = TRUE)) {
      return(as.data.frame(haven::read_sav(path, ...)))
    }
    stop("Para leer bases SPSS (.sav) instala el paquete 'haven': install.packages('haven')", call. = FALSE)
  }
  if (ext == "json") {
    if (requireNamespace("jsonlite", quietly = TRUE)) {
      return(jsonlite::fromJSON(path, ...))
    }
    stop("Para leer JSON instala el paquete 'jsonlite': install.packages('jsonlite')", call. = FALSE)
  }
  if (ext == "parquet") {
    if (requireNamespace("arrow", quietly = TRUE)) {
      return(as.data.frame(arrow::read_parquet(path, ...)))
    }
    stop("Para leer Parquet instala el paquete 'arrow': install.packages('arrow')", call. = FALSE)
  }
  stop(paste0("Formato no soportado (.", ext, "). Usa csv, tsv, rds, rdata, xlsx, dta, sav, json o parquet."), call. = FALSE)
}

arfex_plot <- function(obj = NULL, width = 7.2, height = 4.8, dpi = 140) {
  .arfex_exp_idx <<- .arfex_exp_idx + 1L
  stem <- sprintf("plot_exp_%03d", .arfex_exp_idx)
  png_path <- file.path(.arfex_plot_dir, paste0(stem, ".png"))
  pdf_path <- file.path(.arfex_plot_dir, paste0(stem, ".pdf"))
  prev_dev <- grDevices::dev.cur()

  render_obj <- function() {
    if (is.function(obj)) {
      obj()
    } else if (inherits(obj, "grob")) {
      grid::grid.newpage()
      grid::grid.draw(obj)
    } else {
      print(obj)
    }
  }

  if (is.null(obj)) {
    if (prev_dev <= 1L) return(invisible(NULL))
    tryCatch({
      grDevices::dev.copy(
        grDevices::png,
        filename = png_path,
        width = round(width * dpi),
        height = round(height * dpi),
        res = dpi,
        bg = "white"
      )
      grDevices::dev.off()
    }, error = function(e) NULL)
    tryCatch({
      grDevices::dev.copy(grDevices::pdf, file = pdf_path, width = width, height = height)
      grDevices::dev.off()
    }, error = function(e) NULL)
  } else {
    .arfex_open_png(png_path, width = round(width * dpi), height = round(height * dpi), res = dpi)
    tryCatch(render_obj(), finally = grDevices::dev.off())

    tryCatch({
      grDevices::pdf(file = pdf_path, width = width, height = height)
      tryCatch(render_obj(), finally = grDevices::dev.off())
    }, error = function(e) NULL)
  }

  if (prev_dev > 1L && prev_dev %in% grDevices::dev.list()) {
    try(grDevices::dev.set(prev_dev), silent = TRUE)
  }
  if (file.exists(png_path) && isTRUE(file.info(png_path)$size > 0)) {
    norm_p <- normalizePath(png_path, winslash = "/", mustWork = FALSE)
    .arfex_emitted_plots <<- unique(c(.arfex_emitted_plots, norm_p))
    cat("[[ARFEX_PLOT:", norm_p, "]]\n", sep = "")
    flush.console()
  }
  invisible(png_path)
}

.arfex_finalize <- function() {
  while (grDevices::dev.cur() > 1L) {
    try(grDevices::dev.off(), silent = TRUE)
  }
  files <- sort(list.files(.arfex_plot_dir, pattern = "^plot_.*\\.png$", full.names = TRUE))
  for (f in files) {
    if (file.exists(f) && isTRUE(file.info(f)$size > 0)) {
      norm_p <- normalizePath(f, winslash = "/", mustWork = FALSE)
      if (!(norm_p %in% .arfex_emitted_plots)) {
        .arfex_emitted_plots <<- c(.arfex_emitted_plots, norm_p)
        cat("[[ARFEX_PLOT:", norm_p, "]]\n", sep = "")
      }
    }
  }
  flush.console()
}

tryCatch({
  .arfex_open_png(file.path(.arfex_plot_dir, "plot_%03d.png"), width = 1008, height = 672, res = 140)
  try(grDevices::dev.control(displaylist = "enable"), silent = TRUE)
}, error = function(e) NULL)
'''


def build_r_preamble() -> str:
    """Devuelve el preámbulo R con helpers de datos, gráficas y exportación LaTeX."""
    return _R_RUNNER_PREAMBLE


def prepare_r_execution(code: str, plot_dir: str | Path) -> tuple[Path, Path]:
    """Crea ``_arfex_user.R`` y ``_arfex_run.R`` dentro de ``plot_dir``.

    Ejecutar el script del usuario vía ``source(..., print.eval = TRUE)`` preserva
    los números de línea en errores, auto-imprime objetos ``ggplot`` y garantiza
    que ``.arfex_finalize()`` cierre dispositivos gráficos y emita las gráficas.
    """
    out_dir = Path(plot_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    user_script = out_dir / "_arfex_user.R"
    runner_script = out_dir / "_arfex_run.R"

    user_script.write_text(code.rstrip() + "\n", encoding="utf-8")
    user_posix = user_script.resolve().as_posix().replace("\\", "/").replace('"', '\\"')

    wrapper = (
        _R_RUNNER_PREAMBLE
        + "\n.arfex_status <- 0L\n"
        + "tryCatch(\n"
        + f'  source("{user_posix}", local = globalenv(), echo = FALSE, print.eval = TRUE, encoding = "UTF-8"),\n'
        + "  error = function(e) {\n"
        + '    cat("Error en R:", conditionMessage(e), "\\n", file = stderr())\n'
        + "    .arfex_status <<- 1L\n"
        + "  },\n"
        + "  finally = .arfex_finalize()\n"
        + ")\n"
        + 'if (.arfex_status != 0L) quit(save = "no", status = .arfex_status)\n'
    )
    runner_script.write_text(wrapper, encoding="utf-8")
    return runner_script, user_script


R_ECONOMICS_TEMPLATES: dict[str, str] = {
    "Regresión OLS + gráfica y LaTeX": '''# Ecuación de Mincer en R: estimación OLS, gráfica y tabla LaTeX
set.seed(42)
n <- 120
datos <- data.frame(
  educ  = rnorm(n, mean = 12, sd = 2.5),
  exper = runif(n, min = 0, max = 20)
)
datos$log_w <- 1.15 + 0.088 * datos$educ + 0.024 * datos$exper + rnorm(n, 0, 0.24)

modelo <- lm(log_w ~ educ + exper, data = datos)
print(summary(modelo))

# Exportar tabla de regresión (booktabs) directamente a la pestaña LaTeX
arfex_latex(
  modelo,
  caption = "Estimación OLS de ecuación salarial (Mincer)",
  label = "tab:mincer_ols"
)

# Gráfica con recta ajustada y banda de confianza al 95% (PNG + PDF vectorial)
arfex_plot(function() {
  ord <- order(datos$educ)
  grid <- data.frame(educ = datos$educ[ord], exper = mean(datos$exper))
  pred <- predict(modelo, newdata = grid, interval = "confidence")

  plot(
    datos$educ, datos$log_w,
    pch = 19, col = rgb(0.43, 0.08, 0.14, 0.55),
    xlab = "Años de educación",
    ylab = "ln(salario)",
    main = "Retornos a la educación (OLS con IC 95%)"
  )
  grid(col = "gray85")
  polygon(
    c(grid$educ, rev(grid$educ)),
    c(pred[, "lwr"], rev(pred[, "upr"])),
    col = rgb(0.43, 0.08, 0.14, 0.16), border = NA
  )
  lines(grid$educ, pred[, "fit"], col = "#6E1423", lwd = 2.4)
  legend(
    "topleft",
    legend = c("Observaciones", "Ajuste OLS (exper media)", "IC 95%"),
    pch = c(19, NA, 15), lty = c(NA, 1, NA), lwd = c(NA, 2.4, NA),
    col = c(rgb(0.43, 0.08, 0.14, 0.7), "#6E1423", rgb(0.43, 0.08, 0.14, 0.25)),
    bty = "n"
  )
})
''',
    "Importar datos (CSV / TSV / Excel / Stata / RDS)": '''# Importación unificada en múltiples formatos con arfex_read_data()
# Formatos soportados: .csv, .tsv/.txt, .rds/.RData (R base),
#                      .xlsx/.xls (readxl), .dta/.sav (haven), .json, .parquet

# --- 1) Ejemplo autocontenido: creamos 3 archivos temporales para probar ---
tmp <- tempdir()
muestra <- data.frame(
  pais      = c("MX", "CL", "CO", "PE", "BR", "AR", "UY", "CR"),
  pib_pc    = c(11.4, 16.2, 7.0, 7.8, 10.3, 13.7, 21.8, 16.6),
  inflacion = c(4.6, 3.9, 6.2, 3.1, 4.4, 38.0, 5.1, 1.8),
  inversion = c(23.5, 24.1, 18.9, 22.8, 17.4, 16.2, 19.3, 18.5)
)

ruta_csv <- file.path(tmp, "macro_latam.csv")
ruta_tsv <- file.path(tmp, "macro_latam.tsv")
ruta_rds <- file.path(tmp, "macro_latam.rds")

write.csv(muestra, ruta_csv, row.names = FALSE)
write.table(muestra, ruta_tsv, sep = "\\t", row.names = FALSE, quote = FALSE)
saveRDS(muestra, ruta_rds)

# --- 2) Importación real (cambia estas rutas por tus archivos locales) ---
df_csv <- arfex_read_data(ruta_csv)
df_tsv <- arfex_read_data(ruta_tsv)
df_rds <- arfex_read_data(ruta_rds)

# Para Excel o Stata en tu equipo, solo descomenta:
# df_xlsx <- arfex_read_data("/ruta/a/base.xlsx")   # requiere readxl
# df_dta  <- arfex_read_data("/ruta/a/encuesta.dta") # requiere haven

cat("Filas importadas -> CSV:", nrow(df_csv),
    "| TSV:", nrow(df_tsv),
    "| RDS:", nrow(df_rds), "\\n\\n")
print(df_csv)

# --- 3) Tabla de estadísticas descriptivas hacia LaTeX ---
nums <- df_csv[, c("pib_pc", "inflacion", "inversion")]
resumen <- data.frame(
  Variable = c("PIB per cápita (miles USD)", "Inflación (%)", "Inversión (% PIB)"),
  Media    = sapply(nums, mean, na.rm = TRUE),
  DE       = sapply(nums, sd, na.rm = TRUE),
  Min      = sapply(nums, min, na.rm = TRUE),
  Max      = sapply(nums, max, na.rm = TRUE)
)
arfex_latex(
  resumen,
  caption = "Estadísticas descriptivas de muestra macroeconómica",
  label = "tab:desc_macro",
  digits = 2
)

# --- 4) Gráfica comparativa ---
arfex_plot(function() {
  ord <- order(df_csv$pib_pc)
  barplot(
    df_csv$pib_pc[ord],
    names.arg = df_csv$pais[ord],
    col = "#6E1423",
    border = NA,
    ylab = "Miles de USD",
    main = "PIB per cápita por país (datos importados)"
  )
  grid(nx = NA, ny = NULL, col = "gray85")
})
''',
    "Regresión múltiple y diagnóstico": '''# Regresión múltiple con panel 2x2 de diagnóstico y exportación LaTeX
set.seed(2026)
n <- 100
precio  <- runif(n, 10, 50)
ingreso <- rnorm(n, mean = 100, sd = 18)
publi   <- runif(n, 1, 15)
log_q   <- 2.8 - 1.15 * log(precio) + 0.72 * log(ingreso) + 0.18 * log(publi) + rnorm(n, 0, 0.14)

demanda <- data.frame(
  log_q = log_q,
  log_p = log(precio),
  log_y = log(ingreso),
  log_a = log(publi)
)

mod_dem <- lm(log_q ~ log_p + log_y + log_a, data = demanda)
print(summary(mod_dem))

# Exportar tabla de elasticidades a LaTeX
arfex_latex(
  mod_dem,
  caption = "Estimación log-lineal de demanda (elasticidades)",
  label = "tab:demanda_elast"
)

# Panel 2x2 de diagnóstico estándar de R
arfex_plot(function() {
  op <- par(mfrow = c(2, 2), mar = c(4.2, 4.2, 2.6, 1.2))
  on.exit(par(op), add = TRUE)
  plot(mod_dem, col = rgb(0.43, 0.08, 0.14, 0.65), pch = 19)
}, width = 8.0, height = 6.2)
''',
    "Gráfica económica y exportación": '''# Estática comparativa (oferta y demanda) exportable a PNG + PDF vectorial
q <- seq(0, 120, length.out = 300)
p_d1 <- 100 - 0.8 * q
p_d2 <- 120 - 0.8 * q   # expansión de demanda
p_s  <- 20  + 0.6 * q

q1 <- (100 - 20) / (0.8 + 0.6)
p1 <- 20 + 0.6 * q1
q2 <- (120 - 20) / (0.8 + 0.6)
p2 <- 20 + 0.6 * q2

cat(sprintf("Equilibrio inicial: Q1* = %.2f, P1* = %.2f\\n", q1, p1))
cat(sprintf("Equilibrio final:   Q2* = %.2f, P2* = %.2f\\n", q2, p2))

# Exportar ecuaciones de equilibrio a la pestaña LaTeX
arfex_latex(sprintf("Q_1^* = %.2f, \\\\quad P_1^* = %.2f", q1, p1))
arfex_latex(sprintf("Q_2^* = %.2f, \\\\quad P_2^* = %.2f", q2, p2))

# Gráfica en R base (o pasa un objeto ggplot a arfex_plot(p))
arfex_plot(function() {
  plot(
    q, p_d1, type = "l", lwd = 2.2, col = "#6E1423",
    ylim = c(0, 125), xlab = "Cantidad (Q)", ylab = "Precio (P)",
    main = "Estática comparativa: desplazamiento de demanda"
  )
  grid(col = "gray86")
  lines(q, p_d2, lwd = 2.2, lty = 2, col = "#A62639")
  lines(q, p_s,  lwd = 2.2, col = "#1F4E79")
  points(c(q1, q2), c(p1, p2), pch = 19, cex = 1.2, col = "#111214")
  text(q1, p1, labels = " E1", pos = 4, cex = 0.9)
  text(q2, p2, labels = " E2", pos = 4, cex = 0.9)
  legend(
    "topright",
    legend = c("Demanda D1", "Demanda D2", "Oferta S"),
    col = c("#6E1423", "#A62639", "#1F4E79"),
    lty = c(1, 2, 1), lwd = 2.2, bty = "n"
  )
})
''',
    "Cobb-Douglas (optimización y tabla LaTeX)": r"""# Maximización de utilidad Cobb-Douglas sujeta a restricción presupuestaria
alpha <- 0.40
beta <- 0.60
px <- 2
py <- 4
M <- 120

# Solución analítica marshalliana
x_star <- (alpha / (alpha + beta)) * (M / px)
y_star <- (beta / (alpha + beta)) * (M / py)
u_star <- (x_star^alpha) * (y_star^beta)
mrs_star <- (alpha / beta) * (y_star / x_star)

# Verificación numérica sobre la restricción
opt <- stats::optimize(
  function(x) (x^alpha) * (((M - px * x) / py)^beta),
  interval = c(1e-6, M / px - 1e-6),
  maximum = TRUE
)
x_num <- opt$maximum
y_num <- (M - px * x_num) / py

tabla <- data.frame(
  Magnitud = c("x* (analítico)", "y* (analítico)", "x* (numérico)", "y* (numérico)", "U(x*, y*)", "TMS(x*, y*)", "px / py"),
  Valor = c(x_star, y_star, x_num, y_num, u_star, mrs_star, px / py)
)
print(tabla)
arfex_latex(tabla, caption = "Óptimo del consumidor Cobb-Douglas", label = "tab:cd_opt", digits = 4L)

arfex_plot(function() {
  x_grid <- seq(2, M / px, length.out = 250)
  y_pres <- (M - px * x_grid) / py
  u_low <- 0.78 * u_star
  u_high <- 1.22 * u_star
  y_low <- (u_low / (x_grid^alpha))^(1 / beta)
  y_opt <- (u_star / (x_grid^alpha))^(1 / beta)
  y_high <- (u_high / (x_grid^alpha))^(1 / beta)

  plot(x_grid, y_pres, type = "l", lwd = 2.4, col = "#DC2626",
       xlim = c(0, M / px), ylim = c(0, 1.3 * M / py),
       xlab = "Bien x", ylab = "Bien y",
       main = "Cobb-Douglas: restricción presupuestaria y tangencia")
  graphics::grid(col = "#E5E7EB")
  graphics::lines(x_grid, y_low, col = "#64748B", lty = 2, lwd = 1.6)
  graphics::lines(x_grid, y_opt, col = "#2563EB", lwd = 2.4)
  graphics::lines(x_grid, y_high, col = "#94A3B8", lty = 3, lwd = 1.6)
  graphics::segments(x_star, 0, x_star, y_star, lty = 2, col = "#334155")
  graphics::segments(0, y_star, x_star, y_star, lty = 2, col = "#334155")
  graphics::points(x_star, y_star, pch = 19, cex = 1.25, col = "#2563EB")
  graphics::text(x_star + 1.8, y_star + 1.8, sprintf("E* (%.1f, %.1f)", x_star, y_star), pos = 4, cex = 0.85)
  graphics::legend("topright",
    legend = c("Restricción presupuestaria", "Curva óptima U*", "U < U*", "U > U*"),
    col = c("#DC2626", "#2563EB", "#64748B", "#94A3B8"),
    lty = c(1, 1, 2, 3), lwd = c(2.4, 2.4, 1.6, 1.6), bty = "n", cex = 0.85
  )
})
""",
    "Oferta y demanda (equilibrio y excedentes)": r"""# Equilibrio de mercado lineal, excedentes (EC, EP) y choque de demanda
a0 <- 100; b <- 2   # Demanda inicial: P_d = a0 - b*Q
a1 <- 120           # Demanda expandida: P_d' = a1 - b*Q
c0 <- 20;  d <- 2   # Oferta: P_s = c0 + d*Q

q0 <- (a0 - c0) / (b + d)
p0 <- a0 - b * q0
ec0 <- 0.5 * (a0 - p0) * q0
ep0 <- 0.5 * (p0 - c0) * q0

q1 <- (a1 - c0) / (b + d)
p1 <- a1 - b * q1
ec1 <- 0.5 * (a1 - p1) * q1
ep1 <- 0.5 * (p1 - c0) * q1

resumen <- data.frame(
  Escenario = c("Inicial", "Expansión de demanda", "Variación"),
  Q_eq = c(q0, q1, q1 - q0),
  P_eq = c(p0, p1, p1 - p0),
  EC = c(ec0, ec1, ec1 - ec0),
  EP = c(ep0, ep1, ep1 - ep0),
  ET = c(ec0 + ep0, ec1 + ep1, (ec1 + ep1) - (ec0 + ep0))
)
print(resumen)
arfex_latex(resumen, caption = "Equilibrio de mercado y excedentes", label = "tab:oferta_demanda", digits = 2L)

arfex_plot(function() {
  q_grid <- seq(0, 48, length.out = 200)
  pd0 <- a0 - b * q_grid
  pd1 <- a1 - b * q_grid
  ps <- c0 + d * q_grid

  plot(q_grid, pd0, type = "l", lwd = 2.4, col = "#2563EB",
       xlim = c(0, 48), ylim = c(0, 128),
       xlab = "Cantidad (Q)", ylab = "Precio (P)",
       main = "Oferta y demanda: excedentes iniciales y desplazamiento")
  graphics::grid(col = "#E5E7EB")
  graphics::polygon(c(0, q0, 0), c(a0, p0, p0), col = grDevices::adjustcolor("#2563EB", alpha.f = 0.22), border = NA)
  graphics::polygon(c(0, q0, 0), c(c0, p0, p0), col = grDevices::adjustcolor("#16A34A", alpha.f = 0.22), border = NA)
  graphics::lines(q_grid, pd0, lwd = 2.4, col = "#2563EB")
  graphics::lines(q_grid, pd1, lwd = 2.0, col = "#2563EB", lty = 2)
  graphics::lines(q_grid, ps, lwd = 2.4, col = "#DC2626")
  graphics::segments(q0, 0, q0, p0, lty = 3, col = "#334155")
  graphics::segments(0, p0, q0, p0, lty = 3, col = "#334155")
  graphics::segments(q1, 0, q1, p1, lty = 3, col = "#64748B")
  graphics::segments(0, p1, q1, p1, lty = 3, col = "#64748B")
  graphics::points(c(q0, q1), c(p0, p1), pch = 19, cex = 1.2, col = c("#0F172A", "#2563EB"))
  graphics::text(q0 + 0.8, p0 - 4, sprintf("E0 (%.0f, %.0f)", q0, p0), pos = 4, cex = 0.82)
  graphics::text(q1 + 0.8, p1 + 3, sprintf("E1 (%.0f, %.0f)", q1, p1), pos = 4, cex = 0.82)
  graphics::legend("topright",
    legend = c("Demanda D0", "Demanda D1", "Oferta S", "Excedente consumidor (EC0)", "Excedente productor (EP0)"),
    col = c("#2563EB", "#2563EB", "#DC2626", grDevices::adjustcolor("#2563EB", 0.35), grDevices::adjustcolor("#16A34A", 0.35)),
    lty = c(1, 2, 1, NA, NA), lwd = c(2.4, 2.0, 2.4, NA, NA), pch = c(NA, NA, NA, 15, 15),
    pt.cex = 1.4, bty = "n", cex = 0.82
  )
})
""",
    "Modelo IS-LM (equilibrio y política fiscal)": r"""# Modelo IS-LM lineal: equilibrio simultáneo y expansión fiscal (dG = +80)
C0 <- 100; c_pmc <- 0.75; I0 <- 200; b <- 25
G0 <- 200; G1 <- 280; T0 <- 100
M_P <- 275; k <- 0.25; h <- 25

A0 <- C0 - c_pmc * T0 + I0 + G0
A1 <- C0 - c_pmc * T0 + I0 + G1

# Sistema matricial: [ (1-c)  b ; k  -h ] * [Y; r] = [A; M/P]
mat_sis <- matrix(c(1 - c_pmc, k, b, -h), nrow = 2)
eq0 <- solve(mat_sis, c(A0, M_P))
eq1 <- solve(mat_sis, c(A1, M_P))
mult_fiscal <- (eq1[1] - eq0[1]) / (G1 - G0)
mult_keynes <- 1 / (1 - c_pmc)

cat(sprintf("Multiplicador fiscal IS-LM: %.3f (vs. keynesiano %.3f)\n", mult_fiscal, mult_keynes))

tabla <- data.frame(
  Escenario = c("Inicial (G = 200)", "Expansión fiscal (G = 280)", "Cambio (Delta)"),
  Y = c(eq0[1], eq1[1], eq1[1] - eq0[1]),
  r_pct = c(eq0[2], eq1[2], eq1[2] - eq0[2])
)
print(tabla)
arfex_latex(tabla, caption = "Estática comparativa del modelo IS-LM", label = "tab:islm_eq", digits = 2L)

arfex_plot(function() {
  y_grid <- seq(1100, 1800, length.out = 200)
  r_is0 <- (A0 - (1 - c_pmc) * y_grid) / b
  r_is1 <- (A1 - (1 - c_pmc) * y_grid) / b
  r_lm <- (k * y_grid - M_P) / h

  plot(y_grid, r_is0, type = "l", lwd = 2.4, col = "#2563EB",
       xlim = c(1100, 1800), ylim = c(0, 8.2),
       xlab = "Producto / Renta (Y)", ylab = "Tasa de interés (r, %)",
       main = "Modelo IS-LM: efecto desplazamiento ante expansión fiscal")
  graphics::grid(col = "#E5E7EB")
  graphics::lines(y_grid, r_is1, lwd = 2.2, col = "#2563EB", lty = 2)
  graphics::lines(y_grid, r_lm, lwd = 2.4, col = "#DC2626")
  graphics::segments(eq0[1], 0, eq0[1], eq0[2], lty = 3, col = "#334155")
  graphics::segments(1100, eq0[2], eq0[1], eq0[2], lty = 3, col = "#334155")
  graphics::segments(eq1[1], 0, eq1[1], eq1[2], lty = 3, col = "#64748B")
  graphics::segments(1100, eq1[2], eq1[1], eq1[2], lty = 3, col = "#64748B")
  graphics::points(c(eq0[1], eq1[1]), c(eq0[2], eq1[2]), pch = 19, cex = 1.25, col = c("#0F172A", "#2563EB"))
  graphics::text(eq0[1], eq0[2] - 0.55, sprintf("E0 (%.0f, %.1f%%)", eq0[1], eq0[2]), cex = 0.83)
  graphics::text(eq1[1], eq1[2] + 0.55, sprintf("E1 (%.0f, %.1f%%)", eq1[1], eq1[2]), cex = 0.83)
  graphics::legend("topleft",
    legend = c("IS0 (G = 200)", "IS1 (G = 280)", "LM"),
    col = c("#2563EB", "#2563EB", "#DC2626"),
    lty = c(1, 2, 1), lwd = c(2.4, 2.2, 2.4), bty = "n", cex = 0.85
  )
})
""",
    "Series de tiempo (ADF, ARIMA y pronóstico)": r"""# Serie trimestral simulada: prueba ADF, ajuste ARIMA y pronóstico a 8 trimestres
set.seed(123)
raw <- stats::arima.sim(model = list(order = c(1, 1, 0), ar = 0.55), n = 95, sd = 1.1)
y <- stats::ts(100 + as.numeric(raw) + 0.30 * seq_along(raw), start = c(2003, 1), frequency = 4)

if (requireNamespace("tseries", quietly = TRUE)) {
  adf_niv <- suppressWarnings(tseries::adf.test(y))
  adf_dif <- suppressWarnings(tseries::adf.test(diff(y)))
  cat(sprintf("ADF niveles: stat = %.3f, p = %.4f\n", unname(adf_niv$statistic), adf_niv$p.value))
  cat(sprintf("ADF 1ra dif: stat = %.3f, p = %.4f\n", unname(adf_dif$statistic), adf_dif$p.value))
} else {
  cat("Instala 'tseries' para ejecutar la prueba ADF.\n")
}

h <- 8L
if (requireNamespace("forecast", quietly = TRUE)) {
  fit <- forecast::auto.arima(y)
  fc <- forecast::forecast(fit, h = h, level = 95)
  fc_mean <- as.numeric(fc$mean)
  fc_lo <- as.numeric(fc$lower[, 1])
  fc_hi <- as.numeric(fc$upper[, 1])
  modelo_lbl <- paste0("auto.arima: ", as.character(fit))
} else {
  fit <- stats::arima(y, order = c(1, 1, 0))
  pr <- stats::predict(fit, n.ahead = h)
  fc_mean <- as.numeric(pr$pred)
  fc_lo <- as.numeric(pr$pred - 1.96 * pr$se)
  fc_hi <- as.numeric(pr$pred + 1.96 * pr$se)
  modelo_lbl <- "ARIMA(1,1,0)"
}

cat("Modelo ajustado:", modelo_lbl, "\n")
t_hist <- as.numeric(stats::time(y))
t_fc <- max(t_hist) + seq_len(h) / stats::frequency(y)

tabla_fc <- data.frame(
  Horizonte = seq_len(h),
  Periodo = round(t_fc, 2),
  Pronostico = fc_mean,
  LI_95 = fc_lo,
  LS_95 = fc_hi
)
print(tabla_fc)
arfex_latex(tabla_fc, caption = "Pronóstico ARIMA a 8 trimestres (IC 95%)", label = "tab:arima_fc", digits = 2L)

arfex_plot(function() {
  y_lim <- range(c(as.numeric(y), fc_lo, fc_hi), na.rm = TRUE)
  plot(t_hist, as.numeric(y), type = "l", lwd = 2.0, col = "#0F172A",
       xlim = c(min(t_hist), max(t_fc)), ylim = y_lim,
       xlab = "Año", ylab = "Índice",
       main = paste("Serie trimestral y pronóstico —", modelo_lbl))
  graphics::grid(col = "#E5E7EB")
  graphics::polygon(c(t_fc, rev(t_fc)), c(fc_lo, rev(fc_hi)),
                    col = grDevices::adjustcolor("#2563EB", alpha.f = 0.22), border = NA)
  graphics::lines(c(utils::tail(t_hist, 1), t_fc), c(utils::tail(as.numeric(y), 1), fc_mean),
                  lwd = 2.2, col = "#2563EB")
  graphics::abline(v = max(t_hist), lty = 2, col = "#64748B")
  graphics::legend("topleft",
    legend = c("Serie observada", "Pronóstico", "Banda IC 95%"),
    col = c("#0F172A", "#2563EB", grDevices::adjustcolor("#2563EB", 0.35)),
    lty = c(1, 1, NA), lwd = c(2.0, 2.2, NA), pch = c(NA, NA, 15),
    pt.cex = 1.4, bty = "n", cex = 0.85
  )
})
""",

    'Variables instrumentales (IV / 2SLS)': r"""
# Variables instrumentales (IV / 2SLS) en R base (sin AER ni sandwich)
# Para usar tus datos: pulsa "Cargar CSV/TSV…" y ajusta las columnas abajo.
RUTA_DATOS <- NULL

if (!is.null(RUTA_DATOS)) {
  df <- read.csv(RUTA_DATOS)
  y_col <- "log_w"; endog_col <- "educ"; exog_cols <- c("exp"); z_cols <- c("z_dist")
  true_beta <- NA_real_
} else {
  set.seed(42)
  n_sim <- 800
  habilidad <- rnorm(n_sim)
  z_dist <- rnorm(n_sim)
  exp <- runif(n_sim, 1, 20)
  educ <- 11.0 + 0.90 * z_dist + 0.05 * exp + 0.80 * habilidad + rnorm(n_sim, 0, 1.0)
  log_w <- 1.20 + 0.10 * educ + 0.03 * exp + 0.60 * habilidad + rnorm(n_sim, 0, 0.50)
  df <- data.frame(log_w = log_w, educ = educ, exp = exp, z_dist = z_dist)
  y_col <- "log_w"; endog_col <- "educ"; exog_cols <- c("exp"); z_cols <- c("z_dist")
  true_beta <- 0.10
}

cols <- unique(c(y_col, endog_col, exog_cols, z_cols))
df <- df[complete.cases(df[, cols, drop = FALSE]), cols, drop = FALSE]
n <- nrow(df)

y <- as.numeric(df[[y_col]])
x_end <- as.numeric(df[[endog_col]])
X <- as.matrix(cbind(Intercepto = 1, df[, c(endog_col, exog_cols), drop = FALSE]))
Z <- as.matrix(cbind(Intercepto = 1, df[, c(z_cols, exog_cols), drop = FALSE]))
k <- ncol(X)
q_excl <- length(z_cols)

# 1) Primera etapa y F parcial
fs_full <- lm.fit(Z, x_end)
Z_rest <- as.matrix(cbind(Intercepto = 1, df[, exog_cols, drop = FALSE]))
fs_rest <- lm.fit(Z_rest, x_end)
ssr_u <- sum(fs_full$residuals^2)
ssr_r <- sum(fs_rest$residuals^2)
f_first <- ((ssr_r - ssr_u) / q_excl) / (ssr_u / (n - ncol(Z)))
p_first <- pf(f_first, df1 = q_excl, df2 = n - ncol(Z), lower.tail = FALSE)

# 2) OLS de referencia con EE HC1
fit_ols <- lm.fit(X, y)
e_ols <- fit_ols$residuals
A_ols <- solve(crossprod(X))
V_ols <- (n / (n - k)) * A_ols %*% crossprod(X * e_ols) %*% A_ols
se_ols <- sqrt(V_ols[cbind(seq_len(k), seq_len(k))])
b_ols <- as.numeric(fit_ols$coefficients)

# 3) 2SLS exacto (residuos usando X original, no X_hat)
gamma_hat <- qr.solve(Z, X)
X_hat <- Z %*% gamma_hat
b_iv <- as.numeric(qr.solve(X_hat, y))
e_iv <- as.numeric(y - X %*% b_iv)
A_iv <- solve(crossprod(X_hat))
V_iv <- (n / (n - k)) * A_iv %*% crossprod(X_hat * e_iv) %*% A_iv
se_iv <- sqrt(V_iv[cbind(seq_len(k), seq_len(k))])
t_iv <- b_iv / se_iv
p_iv <- 2 * pt(-abs(t_iv), df = n - k)

# 4) Prueba de endogeneidad Wu-Hausman (función de control)
X_wh <- cbind(X, v_hat = fs_full$residuals)
fit_wh <- lm.fit(X_wh, y)
A_wh <- solve(crossprod(X_wh))
V_wh <- (n / (n - ncol(X_wh))) * A_wh %*% crossprod(X_wh * fit_wh$residuals) %*% A_wh
se_wh <- sqrt(V_wh[cbind(seq_len(ncol(X_wh)), seq_len(ncol(X_wh)))])
wh_t <- fit_wh$coefficients[ncol(X_wh)] / se_wh[ncol(X_wh)]
wh_p <- 2 * pt(-abs(wh_t), df = n - ncol(X_wh))

cat(sprintf("N = %d | F 1.a etapa = %.2f (p = %.4g) | Wu-Hausman p = %.4g\n", n, f_first, p_first, wh_p))
cat(sprintf("OLS  (%s) = %.4f (EE HC1 = %.4f)\n", endog_col, b_ols[2], se_ols[2]))
cat(sprintf("2SLS (%s) = %.4f (EE HC1 = %.4f, p = %.4g)\n", endog_col, b_iv[2], se_iv[2], p_iv[2]))

# Tabla hacia LaTeX
tab <- data.frame(
  Variable = colnames(X),
  OLS = b_ols,
  EE_OLS_HC1 = se_ols,
  IV_2SLS = b_iv,
  EE_2SLS_HC1 = se_iv,
  p_2SLS = p_iv
)
arfex_latex(
  tab,
  caption = sprintf("OLS vs. 2SLS (EE HC1; F 1.a etapa = %.2f, Wu-Hausman p = %.3g)", f_first, wh_p),
  label = "tab:iv_2sls_r",
  digits = 4
)

# Gráfica diagnóstica
arfex_plot(function() {
  op <- par(mfrow = c(1, 2), mar = c(4.3, 4.3, 2.8, 1.0))
  on.exit(par(op), add = TRUE)
  z0 <- df[[z_cols[1]]]
  plot(z0, x_end, pch = 16, cex = 0.55, col = rgb(0.29, 0.33, 0.41, 0.35),
       xlab = z_cols[1], ylab = endog_col,
       main = sprintf("1.a etapa (F = %.1f)", f_first))
  abline(lm(x_end ~ z0), col = "#6E1423", lwd = 2.2)
  grid(col = "gray88")

  crit <- qt(0.975, df = n - k)
  est <- c(b_ols[2], b_iv[2])
  lo <- est - crit * c(se_ols[2], se_iv[2])
  hi <- est + crit * c(se_ols[2], se_iv[2])
  xlim <- range(c(lo, hi, if (!is.na(true_beta)) true_beta else est))
  pad <- 0.12 * diff(xlim)
  plot(est, c(2, 1), xlim = c(xlim[1] - pad, xlim[2] + pad), ylim = c(0.4, 2.6),
       yaxt = "n", pch = 16, cex = 1.4, col = "#6E1423",
       xlab = sprintf("Efecto de %s (IC 95%% HC1)", endog_col), ylab = "",
       main = "OLS vs. 2SLS")
  axis(2, at = c(2, 1), labels = c("OLS", "2SLS"), las = 1)
  arrows(lo, c(2, 1), hi, c(2, 1), angle = 90, code = 3, length = 0.08, col = "#2C5282", lwd = 2)
  if (!is.na(true_beta)) {
    abline(v = true_beta, col = "#B7791F", lty = 2, lwd = 1.8)
  }
  grid(nx = NULL, ny = NA, col = "gray88")
})
""",
    'Datos de panel (efectos fijos y errores agrupados)': r"""
# Datos de panel en R base: OLS agrupado vs. FE entidad y FE doble (FWL, EE CR1)
# Válido para paneles balanceados y desbalanceados sin plm, fixest ni sandwich.
RUTA_DATOS <- NULL

if (!is.null(RUTA_DATOS)) {
  df <- read.csv(RUTA_DATOS)
  id_col <- "id"; t_col <- "t"; y_col <- "y"; x_cols <- c("x", "z")
  true_bx <- NA_real_
} else {
  set.seed(42)
  n_ent <- 60; n_per <- 10
  ids <- rep(seq_len(n_ent), each = n_per)
  ts <- rep(seq_len(n_per), times = n_ent)
  alpha_i <- rnorm(n_ent, 0, 1.5)
  alpha_vec <- alpha_i[ids]
  x <- 0.90 * alpha_vec + 0.40 * ts + rnorm(n_ent * n_per)
  z <- rnorm(n_ent * n_per)
  eps <- numeric(n_ent * n_per)
  for (i in seq_len(n_ent)) {
    idx <- ((i - 1) * n_per + 1):(i * n_per)
    e_prev <- rnorm(1, 0, 0.8)
    for (j in seq_along(idx)) {
      e_prev <- 0.40 * e_prev + rnorm(1, 0, 0.8)
      eps[idx[j]] <- e_prev
    }
  }
  y <- 1.0 + 0.50 * x - 0.30 * z + alpha_vec + 0.08 * ts + eps
  df <- data.frame(id = ids, t = ts, y = y, x = x, z = z)
  id_col <- "id"; t_col <- "t"; y_col <- "y"; x_cols <- c("x", "z")
  true_bx <- 0.50
}

cols <- c(id_col, t_col, y_col, x_cols)
df <- df[complete.cases(df[, cols, drop = FALSE]), cols, drop = FALSE]
grp <- as.factor(df[[id_col]])
n_obs <- nrow(df)
n_groups <- nlevels(grp)

demean_by <- function(M, g) {
  M <- as.matrix(M)
  out <- matrix(0, nrow = nrow(M), ncol = ncol(M))
  colnames(out) <- colnames(M)
  for (j in seq_len(ncol(M))) {
    out[, j] <- M[, j] - ave(M[, j], g, FUN = mean)
  }
  out
}

fit_cr1 <- function(y_vec, X_mat, g, k_eff) {
  X_mat <- as.matrix(X_mat)
  fit <- lm.fit(X_mat, y_vec)
  b <- as.numeric(fit$coefficients)
  e <- as.numeric(fit$residuals)
  XtX_inv <- solve(crossprod(X_mat))
  scores <- rowsum(X_mat * e, group = g, reorder = FALSE)
  G <- nrow(scores)
  scale <- (G / (G - 1)) * ((length(y_vec) - 1) / max(length(y_vec) - k_eff, 1))
  V <- scale * XtX_inv %*% crossprod(scores) %*% XtX_inv
  se <- sqrt(pmax(V[cbind(seq_len(nrow(V)), seq_len(ncol(V)))], 0))
  tval <- b / se
  pval <- 2 * pt(-abs(tval), df = max(G - 1, 1))
  tss <- sum((y_vec - mean(y_vec))^2)
  r2 <- if (tss > 0) 1 - sum(e^2) / tss else NA_real_
  list(beta = b, se = se, t = tval, p = pval, r2 = r2, G = G)
}

y_raw <- as.numeric(df[[y_col]])
X_raw <- as.matrix(df[, x_cols, drop = FALSE])
X_pool <- cbind(Intercepto = 1, X_raw)
res_pool <- fit_cr1(y_raw, X_pool, grp, k_eff = ncol(X_pool))

y_dm <- as.numeric(demean_by(y_raw, grp)[, 1])
X_fe <- demean_by(X_raw, grp)
res_fe <- fit_cr1(y_dm, X_fe, grp, k_eff = ncol(X_raw) + n_groups)

T_dum <- model.matrix(~ factor(df[[t_col]]))[, -1, drop = FALSE]
Z_tw <- demean_by(cbind(X_raw, T_dum), grp)
res_tw <- fit_cr1(y_dm, Z_tw, grp, k_eff = ncol(X_raw) + n_groups + ncol(T_dum))

cat(sprintf("Panel: N = %d | G = %d entidades | R2w (FE doble) = %.3f\n", n_obs, n_groups, res_tw$r2))
cat(sprintf("OLS agrupado (%s) = %.4f (EE CR1 = %.4f)\n", x_cols[1], res_pool$beta[2], res_pool$se[2]))
cat(sprintf("FE entidad   (%s) = %.4f (EE CR1 = %.4f)\n", x_cols[1], res_fe$beta[1], res_fe$se[1]))
cat(sprintf("FE doble     (%s) = %.4f (EE CR1 = %.4f)\n", x_cols[1], res_tw$beta[1], res_tw$se[1]))

tab <- data.frame(
  Variable = x_cols,
  OLS_agrupado = res_pool$beta[-1],
  EE_OLS = res_pool$se[-1],
  FE_entidad = res_fe$beta,
  EE_FE = res_fe$se,
  FE_doble = res_tw$beta[seq_along(x_cols)],
  EE_TWFE = res_tw$se[seq_along(x_cols)]
)
arfex_latex(
  tab,
  caption = sprintf("Datos de panel (EE CR1 por entidad; N = %d, G = %d, R2w = %.3f)", n_obs, n_groups, res_tw$r2),
  label = "tab:panel_fe_r",
  digits = 4
)

arfex_plot(function() {
  op <- par(mfrow = c(1, 2), mar = c(4.3, 5.2, 2.8, 1.0))
  on.exit(par(op), add = TRUE)
  crit <- qt(0.975, df = max(n_groups - 1, 1))
  est <- c(res_pool$beta[2], res_fe$beta[1], res_tw$beta[1])
  ses <- c(res_pool$se[2], res_fe$se[1], res_tw$se[1])
  lo <- est - crit * ses
  hi <- est + crit * ses
  xlim <- range(c(lo, hi, if (!is.na(true_bx)) true_bx else est))
  pad <- 0.12 * diff(xlim)
  plot(est, c(3, 2, 1), xlim = c(xlim[1] - pad, xlim[2] + pad), ylim = c(0.4, 3.6),
       yaxt = "n", pch = 16, cex = 1.35, col = "#6E1423",
       xlab = sprintf("Efecto de %s (IC 95%% CR1)", x_cols[1]), ylab = "",
       main = "OLS agrupado vs. FE")
  axis(2, at = c(3, 2, 1), labels = c("OLS", "FE ent.", "FE doble"), las = 1)
  arrows(lo, c(3, 2, 1), hi, c(3, 2, 1), angle = 90, code = 3, length = 0.08, col = "#2C5282", lwd = 2)
  if (!is.na(true_bx)) {
    abline(v = true_bx, col = "#B7791F", lty = 2, lwd = 1.8)
  }
  grid(nx = NULL, ny = NA, col = "gray88")

  xm <- tapply(df[[x_cols[1]]], grp, mean)
  ym <- tapply(df[[y_col]], grp, mean)
  plot(xm, ym, pch = 16, cex = 0.9, col = "#2C5282",
       xlab = paste("Media por entidad:", x_cols[1]),
       ylab = paste("Media por entidad:", y_col),
       main = "Variación between")
  grid(col = "gray88")
})
""",
    'Diferencias en diferencias (DiD y estudio de evento)': r"""
# Diferencias en diferencias (DiD) y estudio de evento en R base (TWFE + EE CR1)
# Referencia omitida en el estudio de evento: k = -1.
RUTA_DATOS <- NULL

if (!is.null(RUTA_DATOS)) {
  df <- read.csv(RUTA_DATOS)
  id_col <- "id"; t_col <- "t"; y_col <- "y"; treat_col <- "treated"
  t_treat <- 0L
} else {
  set.seed(42)
  n_ent <- 80; times <- -4:3; n_per <- length(times); t_treat <- 0L
  true_taus <- c("0" = 1.5, "1" = 2.2, "2" = 2.6, "3" = 2.8)
  ids <- rep(seq_len(n_ent), each = n_per)
  ts <- rep(times, times = n_ent)
  treated_ent <- as.integer(seq_len(n_ent) > n_ent / 2)
  treated <- treated_ent[ids]
  alpha_i <- rnorm(n_ent, 0, 0.8) + 2.0 * treated_ent
  lambda_t <- 0.25 * ts + 0.15 * sin(ts)
  tau_vec <- ifelse(as.character(ts) %in% names(true_taus), true_taus[as.character(ts)], 0) * treated
  eps <- numeric(n_ent * n_per)
  for (i in seq_len(n_ent)) {
    idx <- ((i - 1) * n_per + 1):(i * n_per)
    e_prev <- rnorm(1, 0, 0.7)
    for (j in seq_along(idx)) {
      e_prev <- 0.35 * e_prev + rnorm(1, 0, 0.7)
      eps[idx[j]] <- e_prev
    }
  }
  y <- 10.0 + alpha_i[ids] + lambda_t + tau_vec + eps
  df <- data.frame(id = ids, t = ts, treated = treated, y = y)
  id_col <- "id"; t_col <- "t"; y_col <- "y"; treat_col <- "treated"
}

cols <- c(id_col, t_col, y_col, treat_col)
df <- df[complete.cases(df[, cols, drop = FALSE]), cols, drop = FALSE]
df$k <- as.integer(df[[t_col]]) - as.integer(t_treat)
df$post <- as.integer(df$k >= 0L)
df$did <- as.integer(df[[treat_col]]) * df$post
grp <- as.factor(df[[id_col]])
n_obs <- nrow(df)
n_groups <- nlevels(grp)

demean_by <- function(M, g) {
  M <- as.matrix(M)
  out <- matrix(0, nrow = nrow(M), ncol = ncol(M))
  colnames(out) <- colnames(M)
  for (j in seq_len(ncol(M))) {
    out[, j] <- M[, j] - ave(M[, j], g, FUN = mean)
  }
  out
}

fit_twfe_cr1 <- function(y_vec, X_mat, t_vec, g) {
  X_mat <- as.matrix(X_mat)
  T_dum <- model.matrix(~ factor(t_vec))[, -1, drop = FALSE]
  y_dm <- as.numeric(demean_by(y_vec, g)[, 1])
  Z_dm <- demean_by(cbind(X_mat, T_dum), g)
  fit <- lm.fit(Z_dm, y_dm)
  b <- as.numeric(fit$coefficients)
  e <- as.numeric(fit$residuals)
  XtX_inv <- solve(crossprod(Z_dm))
  scores <- rowsum(Z_dm * e, group = g, reorder = FALSE)
  G <- nrow(scores)
  k_eff <- ncol(X_mat) + G + ncol(T_dum)
  scale <- (G / (G - 1)) * ((length(y_dm) - 1) / max(length(y_dm) - k_eff, 1))
  V <- scale * XtX_inv %*% crossprod(scores) %*% XtX_inv
  se <- sqrt(pmax(V[cbind(seq_len(nrow(V)), seq_len(ncol(V)))], 0))
  tval <- b / se
  pval <- 2 * pt(-abs(tval), df = max(G - 1, 1))
  list(beta = b, se = se, t = tval, p = pval, V = V, G = G)
}

# 1) DiD 2x2 y TWFE
res_did <- fit_twfe_cr1(as.numeric(df[[y_col]]), matrix(df$did, ncol = 1), df[[t_col]], grp)
att_hat <- res_did$beta[1]; att_se <- res_did$se[1]; att_p <- res_did$p[1]

# 2) Estudio de evento (ref. k = -1)
k_vals <- sort(setdiff(unique(df$k), -1L))
X_es <- sapply(k_vals, function(kv) as.numeric(df$k == kv & df[[treat_col]] == 1L))
X_es <- as.matrix(X_es)
colnames(X_es) <- paste0("k=", k_vals)
res_es <- fit_twfe_cr1(as.numeric(df[[y_col]]), X_es, df[[t_col]], grp)

# 3) Prueba conjunta de pre-tendencias (k < -1)
pre_idx <- which(k_vals < -1L)
if (length(pre_idx) > 0) {
  b_pre <- res_es$beta[pre_idx]
  V_pre <- res_es$V[pre_idx, pre_idx, drop = FALSE]
  f_pre <- as.numeric(t(b_pre) %*% solve(V_pre, b_pre)) / length(pre_idx)
  p_pre <- pf(f_pre, df1 = length(pre_idx), df2 = max(n_groups - 1, 1), lower.tail = FALSE)
} else {
  f_pre <- NA_real_; p_pre <- NA_real_
}

cat(sprintf("TWFE DiD ATT = %.4f (EE CR1 = %.4f, p = %.4g)\n", att_hat, att_se, att_p))
cat(sprintf("Pre-tendencias F = %.3f (p = %.4g)\n", f_pre, p_pre))

tab <- data.frame(
  Estimador = c("ATT (TWFE 2x2)", paste0("k = ", k_vals)),
  Coef = c(att_hat, res_es$beta[seq_along(k_vals)]),
  EE_CR1 = c(att_se, res_es$se[seq_along(k_vals)]),
  p_valor = c(att_p, res_es$p[seq_along(k_vals)])
)
arfex_latex(
  tab,
  caption = sprintf("DiD TWFE y estudio de evento (ref. k=-1; pre-tend. p = %.3f)", p_pre),
  label = "tab:did_event_r",
  digits = 4
)

arfex_plot(function() {
  op <- par(mfrow = c(1, 2), mar = c(4.3, 4.3, 2.8, 1.0))
  on.exit(par(op), add = TRUE)

  ks <- sort(unique(df$k))
  m_ctrl <- sapply(ks, function(kv) mean(df[[y_col]][df$k == kv & df[[treat_col]] == 0L]))
  m_trt  <- sapply(ks, function(kv) mean(df[[y_col]][df$k == kv & df[[treat_col]] == 1L]))
  yr <- range(c(m_ctrl, m_trt))
  plot(ks, m_ctrl, type = "o", pch = 16, col = "#4A5568", lwd = 2, ylim = yr,
       xlab = "Tiempo relativo (k)", ylab = y_col, main = "Medias por grupo")
  lines(ks, m_trt, type = "o", pch = 15, col = "#6E1423", lwd = 2)
  abline(v = -0.5, col = "#B7791F", lty = 2, lwd = 1.5)
  legend("topleft", legend = c("Control", "Tratados"),
         col = c("#4A5568", "#6E1423"), pch = c(16, 15), lty = 1, bty = "n", cex = 0.85)
  grid(col = "gray88")

  crit <- qt(0.975, df = max(n_groups - 1, 1))
  all_k <- sort(c(k_vals, -1L))
  b_all <- sapply(all_k, function(kv) if (kv == -1L) 0 else res_es$beta[match(kv, k_vals)])
  s_all <- sapply(all_k, function(kv) if (kv == -1L) 0 else res_es$se[match(kv, k_vals)])
  lo <- b_all - crit * s_all; hi <- b_all + crit * s_all
  plot(all_k, b_all, ylim = range(c(lo, hi, 0)), pch = 16, cex = 1.2, col = "#6E1423",
       xlab = "Tiempo relativo (k, ref. k = -1)", ylab = "Efecto estimado (IC 95% CR1)",
       main = sprintf("Estudio de evento (pre p = %.3f)", p_pre))
  abline(h = 0, col = "#4A5568", lwd = 1.0)
  abline(v = -0.5, col = "#B7791F", lty = 2, lwd = 1.5)
  arrows(all_k, lo, all_k, hi, angle = 90, code = 3, length = 0.05, col = "#2C5282", lwd = 1.8)
  grid(col = "gray88")
})
""",
}
