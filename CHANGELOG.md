# Changelog

Todos los cambios relevantes de **Lumen** se documentan en este archivo.

## [Unreleased]

### Agregado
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
- **`paths.py`**: soporte para `sys._MEIPASS` para resolver `assets/` y `fonts/` correctamente en compilaciones empaquetadas con PyInstaller.
- **`README.md`**: corregido el comando `git clone`, actualizados los módulos y agregadas las capturas en `docs/ss/`.
- **`assets/`**: optimizado el peso de `lumen_desktop.png` y `lumen_task.png` (512×512).
