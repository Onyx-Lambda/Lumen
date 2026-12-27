# Changelog

Todos los cambios relevantes de **Lumen** se documentan en este archivo. El formato está basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto sigue [Semantic Versioning 2.0.0](VERSIONING.md).


## [Unreleased]

- Seguimiento de pendientes, problemas complejos y el hito `v0.3.0` (soporte para manga): ver [`ROADMAP.md`](ROADMAP.md).

## [0.2.6] - 2026-12-27

### Añadido
- **Paquetes portables `.lumenpkg` (rama `feat/paquetes-portables-v0.2.5`, Fases 1–4):**
  - Formato `.lumenpkg` (`packages.py`, esquema `1.0.0`) con exportación selectiva de colecciones o biblioteca completa, deduplicación por `SHA-256`, portadas, marcadores, anotaciones y formatos adicionales (`.bib`, `.csv`).
  - Inspección previa e importación con fusión segura, validación de límites de tamaño y pruebas de endurecimiento/casos borde (`test/test_packages.py`, `test/test_packages_edge_cases.py`; 31 pruebas aprobadas).
  - Diálogos e integración en interfaz (`ui/package_dialogs.py`), acceso desde menú contextual de colecciones y Ajustes, y `commit()` previo de SQLite desde UI.
- **Barra lateral rápida minimalista y favoritos (`ui/library.py`, `store.py`):**
  - Banda horizontal `#quickDeck` con 4 botones solo-icono centrados (`Retomar`, `Favoritos`, `Por leer` y `Crear una colección`, sin contadores numéricos).
  - Columna local `favorite` en SQLite con migración automática y acción *Añadir/Quitar de favoritos* en el menú contextual (mantenida fuera de `.lumenpkg` compartidos por defecto).
  - Grupo **Autores** en el árbol de filtros (separación de múltiples autores por `;`).
- **Iconos SVG propios (`assets/icons/`):** nuevos `resume.svg` y `to-read.svg`, y actualización de `star.svg`, `star-filled.svg` y `folder-plus.svg` al estilo monolineal `24×24` de Lumen con recoloreo dinámico por tema.
- **Tour guiado (`ui/tour_catalog.py`, `test/test_tour_catalog.py`):** 4 nuevos pasos para explicar los iconos de la banda rápida (`mw_quick_resume`, `mw_quick_favorite`, `mw_quick_to_read`, `mw_quick_new_collection`) con `_mw_prep_library_sidebar` y cobertura en las pruebas del catálogo.

### Cambiado
- **Optimización de indexación en bibliotecas grandes (`store.py`, `workers.py`):**
  - Tabla auxiliar indexada `fts_page_map(fts_rowid, path)` para evitar escaneos completos sobre `fts_pages` (donde `path` es `UNINDEXED`) al actualizar o borrar libros, con relleno único sin reconstruir el índice existente.
  - Extracción de texto (PyMuPDF / lectura de `.tex`) y cálculo de `SHA-256` fuera del bloqueo de escritura SQLite, transacciones cortas con `BEGIN IMMEDIATE` e inserción por lotes (`executemany`).
  - Ajuste de PRAGMAs en la conexión del worker (`busy_timeout=15000`, `synchronous=NORMAL`, `temp_store=MEMORY`, `cache_size=-65536`) y aviso de progreso espaciado cada 5 páginas también en `store.index_book()`.
- **Optimización de exportación `.lumenpkg` (`packages.py`):** uso de `ZIP_STORED` para archivos y portadas ya comprimidos (PDF, EPUB, CBZ, imágenes) manteniendo `ZIP_DEFLATED` para metadatos y textos.

### Notas
- Diagnóstico sobre una biblioteca real de 959 registros: 63 archivos con avisos menores de MuPDF y 3 con defectos estructurales/de fuentes externos a Lumen (`cycle in page tree`, `too many kids in page tree` y CMap/fuente no incrustada).
- Consolidación de la rama `feat/paquetes-portables-v0.2.5` (tras `v0.2.5-beta.4`, `45daf0e`) en `v0.2.6` (`config.VERSION = "0.2.6"`). Los pendientes abiertos y el hito `v0.3.0` (manga) se siguen en [`ROADMAP.md`](ROADMAP.md).

## [0.2.5] - 2026-12-25

### Añadido
- Menú de instalación guiada en Windows desde el asistente inicial (`win_installer.py`, `ui/win_setup_dialog.py`, `ui/env_dialog.py`) según el perfil elegido (*Base*, *Escritura*, *Cuantitativo* y *Completo*), con ejecución en segundo plano (`QThread`), registro en vivo y re-detección automática.
- Pruebas unitarias en `test/test_win_installer.py`.

## [0.2.4] - 2026-12-25

### Corregido
- Evitar que `env_manager.py` y `ui/quant_ide.py` reutilicen `sys.executable` como intérprete Python en binarios congelados (`sys.frozen`), corrigiendo la reapertura de una segunda ventana de `Lumen.exe` en Windows cuando no hay Python en el sistema.

## [0.2.3] - 2026-12-25

### Corregido
- **Selector de macros TikZ (`ui/tikz_panel.py`):** se amplía `maxVisibleItems` (`setMaxVisibleItems(min(len(etm.MACROS), 20))`) para mostrar las 11 macros sin ocultar `edgeworth_fpp_2d` bajo el scroll.
- **Alineación con la paleta Lumen (`econ_tikz_macros.py`, `ui/tikz_panel.py`):** se reemplazan tonos verdes/turquesas heredados (`#0f766e`, `teal`, `viridis`, `cmap="cool"`, `#2C6E63`, `#4ECDC4`, `#58C792`) por la paleta oficial de Lumen (grafito, marfil, burdeos `#6E1423`/`#D06073`, azul pizarra y dorado/ámbar) en `LUMEN_THEMES`, definiciones `\definecolor`/`colormap={lumen}`, vista previa Matplotlib 2D/3D, botón **Insertar en editor** y badges.

### Agregado
- **`VERSIONING.md`:** guía formal de versionado basada en SemVer 2.0.0 (equivalente al esquema original `vN.F.SC-betaA`).

### Cambiado
- **Normalización de tags y borradores:** eliminación del borrador duplicado `v0.2.0-beta` y renombrado de etiquetas iniciales (`v0.01.0_beta` / `v0.1.0` → `v0.1.0-beta.1`, `v0.1.1-beta` → `v0.1.1-beta.1`). Los releases anteriores a `v0.2.2` permanecen en estado *Draft*.
- **Documentación (`README.md`, `CHANGELOG.md`):** corrección de formato Markdown, actualización de plataforma (**Linux y Windows**), descarga de binarios compilados, verificación con `unittest` y alineación con la estructura actual.

## [0.2.2] - 2026-12-25

### Agregado
- **Licencia GNU AGPL-3.0 (`LICENSE`):** se incorpora el texto oficial íntegro de la GNU Affero General Public License v3.0 en la raíz del repositorio (661 líneas), alineada con `pymupdf` (doble licencia AGPL-3.0 / comercial), junto con el aviso de copyright (`Onyx Lambda`) y licencias de terceros en `README.md`.
- **Artefactos compilados:** paquetes `Lumen-v0.2.2-linux-x86_64.tar.gz` (`165.39 MiB`), `Lumen-v0.2.2-windows-x86_64.zip` (`124.00 MiB`) y sus respectivos archivos `.sha256` generados por GitHub Actions.

### Cambiado
- **Identidad y enlaces del proyecto:** actualización de URLs del repositorio, GitHub Pages y comando `git clone` hacia `Onyx-Lambda/Lumen` en `README.md` y `manual_de_uso_de_lumen.md` (se corrigen además corchetes sobrantes en `git clone`), y actualización de `config.VERSION` de `0.2.1` a `0.2.2`.
- **Badge de licencia en `README.md`:** actualizado de *Por definir* a **AGPL-3.0**.

### Notas para quienes ya tenían un clon
- El historial de Git se reescribió y el remoto oficial pasó a `https://github.com/Onyx-Lambda/Lumen.git`. Los clones creados antes de `v0.2.2` tienen hashes distintos y deben volver a clonarse (o actualizar el remoto y re-sincronizar con `main`).

### Verificado
- Pruebas automatizadas: `python3 -m unittest discover -s test` (91 pruebas aprobadas).

## [0.2.1] - 2026-12-25

### Corregido
- **Iconos de marca (`assets/lumen_task.svg`, `assets/lumen_launcher.svg`):** separación visual correcta entre el isotipo con marco `#111214` (ventana/barra de tareas) y el busto transparente (barra lateral a `20×20`), evitando recorte o marco innecesario en tamaños pequeños.

### Verificado
- Pruebas automatizadas: `python3 -m unittest discover -s test` (91 pruebas aprobadas).

## [0.2.0] - 2026-12-25

### Agregado
- **Diccionario offline (`Ctrl+Shift+D`) y botón de apoyo opcional:** consulta local de definiciones integrada en el lector (**Definir** en `AnnotBar`) y en la aplicación, más diálogo opcional de donaciones BTC/SOL en Ajustes.
- **25 iconos SVG nuevos en `assets/icons/` (116 en total):** integrados con recoloreo dinámico en barra superior, pie lateral (`icon-only` 30×30), selector de ordenamiento, alternador de vista, filtros, IDE, Editor, `AnnotBar`, Ajustes y diálogo de apoyo.
- **Acceso visible a respaldo:** botón **Exportar biblioteca…** dentro de **Configuración → Respaldo** con `export-library.svg` y *tooltip* sincronizado con el atajo activo.
- **Nuevos pasos guiados en `ui/tour_catalog.py`:** `mw_settings_backup` (`settings_btn` / Respaldo) e `ide_tikz` (pestaña **Macros TikZ**), con cobertura ampliada en `test/test_tour_catalog.py`.
- **Suite de pruebas del exportador (`test/test_library_exporter.py`):** 14 pruebas unitarias puras (sin Qt ni PyMuPDF) para `library_exporter.py` y `export_library_bg`: bundle ligero, `.zip` portable, deduplicación y verificación SHA-256, portadas opcionales, copia consistente de SQLite, sanitización de fórmulas CSV, esquemas mínimos y cancelación limpia con borrado de `.zip` parcial.

### Cambiado
- **Separación del triple choque de `Ctrl+Shift+E`:** editor integrado mantiene `Ctrl+Shift+E`, **Exportar biblioteca…** pasa a `Ctrl+Shift+B` y **Editor de texto…** en ventana aparte pasa a `Ctrl+Alt+E`.
- **Iconografía del pie lateral:** `export_bib.svg` reemplazado por `file-bib.svg` en el botón `.bib`.
- **Tutoriales y documentación:** actualización de descripciones/atajos en `ui/tour_catalog.py`, tabla completa de atajos en `README.md` y ruta de respaldo en `manual_de_uso_de_lumen.md`; actualización de `config.VERSION` de `0.2.0-beta.2` a `0.2.0`.
- Consolida los cambios de `[0.2.0-beta.1]` y `[0.2.0-beta.2]` (panel de macros TikZ de economía, Edgeworth/FPP, paletas Lumen, migración a `pymupdf` y exportador local de biblioteca).

### Verificado
- Diccionario offline (**Definir** / `Ctrl+Shift+D`) probado en la interfaz.
- Pruebas automatizadas: `python3 -m unittest discover -s test` (91 pruebas aprobadas).

## [0.2.0-beta.2] - 2026-12-25

### Agregado
- **Módulo `pdf_engine.py`:** centraliza la importación de `pymupdf`.
- **Exportador local de biblioteca (`library_exporter.py`):** carpeta ligera (JSON, CSV, Markdown, BibTeX) y respaldo completo `.zip` portable con deduplicación SHA-256, portadas opcionales y copia consistente de SQLite.
- **Integración en segundo plano:** `TaskWorker` (`export_library_bg`), acción en el menú/barra (`Ctrl+Shift+E` en esta beta; movida a `Ctrl+Shift+B` en `0.2.0`) y cierre limpio del diálogo al cancelar (`worker.finished.connect(_cleanup)`).

### Cambiado
- **Migración completa de `fitz` a `pymupdf`:** actualizados imports y alias legacy (incluyendo `ui/tikz_panel.py`, `env_manager.py` y `test/test_env_manager.py`).
- **Metadatos:** actualización de `config.VERSION` de `0.1.1-beta` (etiqueta luego normalizada a `v0.1.1-beta.1`) a `0.2.0-beta.2`.

## [0.2.0-beta.1] - 2026-12-24

### Agregado
- **Panel y catálogo de macros TikZ para economía (`econ_tikz_macros.py`, `ui/tikz_panel.py`):**
  - Nuevas macros microeconómicas 2D: `edgeworth_produccion_2d` (curva de contrato exacta, isocuantas, lente paretiana y tangentes `TMST`), `fpp_2d` (frontera derivada de la curva de contrato, proyección radial, pendiente `TMT`, FPP de referencia opcional y eficiencia radial) y `edgeworth_fpp_2d` (vista acoplada de dos ejes en TikZ sin `groupplots` ni `gnuplot`).
  - Paletas temáticas **Lumen** editables (`claro`, `sepia` con alias `papel`, y `noche`): `get_lumen_palette()` con validación hexadecimal y overrides sobre los 11 tokens de color exportados a `\definecolor{...}{HTML}{...}`.
  - Integración en `TikzEconomyPanel` (`ui/tikz_panel.py`): selector `QComboBox` de tema persistente entre macros, sección **Paleta Lumen (editable)** con `QColorDialog`, **Restablecer** y botón **Usar tema de Lumen** (sincronizado por luminancia desde `QPalette.Window`); ocultado contextual del término extra y derivadas dentro de la gráfica en macros Edgeworth/FPP; banner con asignación `A`, punto eficiente `E`, `TMST^X`, `TMST^Y`, `TMT(E)` y eficiencia radial; y renderizado de Edgeworth, FPP o ambos lado a lado en la vista previa rápida de **Matplotlib**.
  - Bloque opcional `align*` y diálogo contextual al insertar para añadir el resumen numérico (`TMST`, `TMT` y eficiencia radial) junto al código TikZ.
- **Pruebas (`test/test_econ_tikz.py`):** suite de 16 pruebas puras (sin Qt) validando seguridad de comandos TeX (`-no-shell-escape`), `wrap_standalone`, extracción de errores, diferenciación AST, formateo de coeficientes cero en cuadráticas, temas y overrides Lumen, igualdad exacta de `TMST` en la curva de contrato, lente paretiana, eficiencia radial y salida TikZ de dos ejes.
- **Thesis Studio y gestión de proyectos (`proyectos.py`, `ui/thesis_studio.py`, `reportes.py`):**
  - Asistente para crear proyectos de tesis, artículos (APA/IEEE) y reportes rápidos con estructura estandarizada (`main.tex`, `referencias.bib`, `secciones/`, `figuras/`, `tablas/`, `reportes/`, `lumen_project.json`).
  - Alta de nuevas secciones enlazadas en `main.tex` y sincronización de `referencias.bib` preservando claves congeladas.
- **Motor de fuentes y citas (`citas.py`, `ui/sources_panel.py`):**
  - Búsqueda tolerante a acentos sobre biblioteca y anotaciones SQLite con indicador de sincronización (`✓` / `⚠`).
  - Inserción y copiado de citas simples o múltiples adaptadas a `bibtex` (`\citep`/`\citet`) o `biber` (`\parencite`/`\textcite`), y bloques `quote` que preservan fórmulas matemáticas (`$...$`).
- **Exportación directa desde Quant IDE (`export_proyecto.py`, `ui/export_dialogs.py`):**
  - Exportación de figuras vectoriales (`.pdf`) o rasterizadas (`.png`) hacia `figuras/` y tablas (`booktabs` desde CSV/TSV/
