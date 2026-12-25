# Changelog

Todos los cambios relevantes de **Lumen** se documentan en este archivo.

## [0.2.0-beta.2] - 2026-12-25

### Cambios
- Migración completa de imports y alias legacy `fitz` a `pymupdf` (incluye `ui/tikz_panel.py`, `env_manager.py` y `test/test_env_manager.py`).
- Nuevo módulo `pdf_engine.py` para centralizar la importación de `pymupdf`.
- Nuevo exportador local de biblioteca (`library_exporter.py`): carpeta ligera (JSON, CSV, Markdown, BibTeX) y respaldo completo `.zip` portable con deduplicación SHA-256, portadas opcionales y copia consistente de SQLite.
- Integración en segundo plano con `TaskWorker` (`export_library_bg`), acción en el menú/barra (`Ctrl+Shift+E`) y cierre limpio del diálogo al cancelar (`worker.finished.connect(_cleanup)`).
- Actualización de `config.VERSION` de `0.1.1-beta` a `0.2.0-beta.2`.

## [0.2.0-beta] - 2026-12-24

### Agregado
- **Panel y catálogo de macros TikZ para economía (`econ_tikz_macros.py`, `ui/tikz_panel.py`)**:
  - Nuevas macros microeconómicas 2D: `edgeworth_produccion_2d` (curva de contrato exacta, isocuantas, lente paretiana y tangentes `TMST`), `fpp_2d` (frontera derivada de la curva de contrato, proyección radial, pendiente `TMT`, FPP de referencia opcional y eficiencia radial) y `edgeworth_fpp_2d` (vista acoplada de dos ejes en TikZ sin `groupplots` ni `gnuplot`).
  - Paletas temáticas **Lumen** editables (`claro`, `sepia` con alias `papel`, y `noche`): `get_lumen_palette()` con validación hexadecimal y overrides sobre los 11 tokens de color exportados a `\definecolor{...}{HTML}{...}`.
  - Integración en `TikzEconomyPanel` (`ui/tikz_panel.py`): selector `QComboBox` de tema persistente entre macros, sección **Paleta Lumen (editable)** con `QColorDialog`, **Restablecer** y botón **Usar tema de Lumen** (sincronizado por luminancia desde `QPalette.Window`); ocultado contextual del término extra y derivadas dentro de la gráfica en macros Edgeworth/FPP; banner con asignación `A`, punto eficiente `E`, `TMST^X`, `TMST^Y`, `TMT(E)` y eficiencia radial; y renderizado de Edgeworth, FPP o ambos lado a lado en la vista previa rápida de **Matplotlib**.
  - Bloque opcional `align*` y diálogo contextual al insertar para añadir el resumen numérico (`TMST`, `TMT` y eficiencia radial) junto al código TikZ.
- **Pruebas (`test/test_econ_tikz.py`)**: suite de 16 pruebas puras (sin Qt) validando seguridad de comandos TeX (`-no-shell-escape`), `wrap_standalone`, extracción de errores, diferenciación AST, formateo de coeficientes cero en cuadráticas, temas y overrides Lumen, igualdad exacta de `TMST` en la curva de contrato, lente paretiana, eficiencia radial y salida TikZ de dos ejes.
- **Thesis Studio y gestión de proyectos (`proyectos.py`, `ui/thesis_studio.py`, `reportes.py`)**:
  - Asistente para crear proyectos de tesis, artículos (APA/IEEE) y reportes rápidos con estructura estandarizada (`main.tex`, `referencias.bib`, `secciones/`, `figuras/`, `tablas/`, `reportes/`, `lumen_project.json`).
  - Alta de nuevas secciones enlazadas en `main.tex` y sincronización de `referencias.bib` preservando claves congeladas.
- **Motor de fuentes y citas (`citas.py`, `ui/sources_panel.py`)**:
  - Búsqueda tolerante a acentos sobre biblioteca y anotaciones SQLite con indicador de sincronización (`✓` / `⚠`).
  - Inserción y copiado de citas simples o múltiples adaptadas a `bibtex` (`\citep`/`\citet`) o `biber` (`\parencite`/`\textcite`), y bloques `quote` que preservan fórmulas matemáticas (`$...$`).
- **Exportación directa desde Quant IDE (`export_proyecto.py`, `ui/export_dialogs.py`)**:
  - Exportación de figuras vectoriales (`.pdf`) o rasterizadas (`.png`) hacia `figuras/` y tablas (`booktabs` desde CSV/TSV/`df.to_latex()`/`statsmodels`) hacia `tablas/`, insertando automáticamente los bloques LaTeX en el editor activo.
- **IDE cuantitativo (`ui/quant_ide.py`)**:
  - Ventana independiente con editor Python (números de línea, indentación de 4 espacios y resaltado para temas Noche/Día).
  - Ejecución aislada en subproceso con `MPLBACKEND=Agg`, cancelación y límite de 20 s.
  - Panel simbólico (`SymPy`): derivadas/gradiente, lagrangiano (CPO), matriz hessiana, resolución de ecuaciones/sistemas, integrales, simplificación y series de Taylor, con vista previa PNG vía `matplotlib mathtext`.
  - Helpers `lumen_plot()` y `lumen_latex()`, captura automática de figuras Matplotlib y plantillas de economía (Cobb-Douglas, oferta y demanda, regresión OLS e IS-LM).
  - Integración en `ui/main_window.py` (`Ctrl+Shift+I`), sincronización de tema y cierre limpio en `closeEvent`.
- **Documentación, pruebas y CI/Release**:
  - Manual completo en `manual_de_uso_de_lumen.md`.
  - Nuevas suites de pruebas puras: `test/test_proyectos.py`, `test/test_citas.py` y `test/test_export_proyecto.py`.
  - Dependencias opcionales en `requirements-quant.txt`.
  - Workflows de GitHub Actions para CI (`pytest` + verificación de sintaxis) y empaquetado de releases en Linux con PyInstaller.

### Corregido
- **`ui/tikz_panel.py`**: el botón **Copiar LaTeX** ahora copia `deriv_block_latex` cuando `formula_num_latex` viene vacío (macros Edgeworth/FPP), evitando copiar `$$`.
- **`test/test_econ_tikz.py`**: eliminada la copia antigua de `econ_tikz_macros.py` dentro de `test/` que ocultaba el módulo actualizado de la raíz durante la ejecución de `pytest`.
- **`paths.py`**: soporte para `sys._MEIPASS` para resolver `assets/` y `fonts/` correctamente en compilaciones empaquetadas con PyInstaller.
- **`README.md`**: corregido el comando `git clone`, actualizados los módulos y agregadas las capturas en `docs/ss/`.
- **`assets/`**: optimizado el peso de `lumen_desktop.png` y `lumen_task.png` (512×512).
