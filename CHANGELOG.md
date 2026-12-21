# Changelog

## [Unreleased] — Lumen Quant IDE (v0.1)

### Agregado
- **IDE cuantitativo (`ui/quant_ide.py`)**: ventana independiente con editor Python (números de línea, indentación de 4 espacios y resaltado para temas Noche/Día).
- **Ejecución aislada**: subproceso con `MPLBACKEND=Agg`, cancelación y límite de 20 s.
- **Panel simbólico (`SymPy`)**: derivadas/gradiente, lagrangiano (CPO), matriz hessiana, resolución de ecuaciones/sistemas, integrales, simplificación y series de Taylor, con vista previa PNG vía `matplotlib mathtext`.
- **Gráficas y LaTeX**: helpers `lumen_plot()` y `lumen_latex()`, captura automática de figuras Matplotlib y pestaña acumulativa de bloques LaTeX.
- **Plantillas de economía**: Cobb-Douglas, oferta y demanda, regresión OLS e IS-LM.
- **Integración en `ui/main_window.py`**: botón **IDE** (`Ctrl+Shift+I`), sincronización de tema, cierre en `closeEvent`, contexto (`bibkey` y página) e inserción de LaTeX en el editor integrado.
- **Dependencias opcionales**: archivo `requirements-quant.txt` (importaciones bajo demanda).
