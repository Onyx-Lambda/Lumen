# Changelog

Todos los cambios relevantes de **ArfeX** (antes *Lumen*) se documentan en este archivo. El formato está basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el proyecto sigue [Semantic Versioning 2.0.0](guides/VERSIONING.md).

## [Unreleased]

- Seguimiento de pendientes, problemas complejos y el hito `v0.3.0` (soporte para manga): ver [`ROADMAP.md`](ROADMAP.md).

## [0.2.10] - 2027-01-02

### Agregado
- **Soporte de R en el IDE cuantitativo (`quant_r.py`, `ui/r_macros_panel.py`):** motor opcional con `Rscript`, panel de **Macros R** y pruebas asociadas (`06e40c8`), más `--hidden-import` de `quant_r` y `ui.r_macros_panel` en el empaquetado de release (`64a68fd`).
- **Carga CSV/TSV en el IDE cuantitativo** y ajustes de sincronización de tema en el panel TikZ (`07e6fda`).
- **Plantillas econométricas IV/2SLS, Panel FE y DiD** para Python y R (`84c27a2`).
- **3 nuevas macros TikZ/pgfplots (catálogo total de 16):** `cournot_stackelberg_2d`, `phillips_2d` y `slutsky_hicks_2d`, con integración de paleta ArfeX y vistas previas (`2d03e33`, `fe6f18b`).
- **Resaltado de sintaxis derivado del tema activo** para LaTeX y Markdown en el editor integrado (`68aa967`).
- **Pruebas de catálogos TikZ/IDE** y documentación de `Quant IDE` y panel TikZ (`ecfe35f`).

### Cambiado
- El proyecto pasa a llamarse **ArfeX** (antes *Lumen*): punto de entrada (`ArfeX.py`), módulos internos, empaquetado, entradas de escritorio, documentación, activos de marca y repositorio actualizados, conservando la identidad visual y los temas existentes (`a6259e4`, `34683fb`).
- **CI (`ci.yml`):** separación de las pruebas Qt respecto a la matriz de pruebas puras (`2f8992f`).
- **Documentación y sitio web:** actualización de `README.md`, `docs/README.md`, `docs/index.html` y capturas de pantalla a `v0.2.10` con soporte de R, 16 macros TikZ, `.arfexpkg` y cambios del editor (`d51aad4`, `30e65f4`, `c99b972`, `6945ade`, `c564064`, `562bc94`).

### Eliminado
- Se retiró la información de donaciones de `README.md` y `docs/README.md` (`b1d80ad`, `77bc908`, `c99b972`).

## [0.2.9] - 2026-12-31

### Agregado
- feat(library): agrega menú .tex (compilar o convertir texto/PDF) (c298086)
- feat(pdf-to-tex): extracción estructurada con columnas, estilos, tablas y auditoría de calidad (a6710b8)
- feat(nevermore): añadir nevermore_cards.py y ajustes de UI/tema (eb3b1a2)
- feat(text-to-tex): add pure text/PDF to LaTeX converter and integrate in UI (f326934)

### Corregido
- fix(theme): centralizar get_theme_palette en theme.py y soportar todos los temas en tour (f7cd4ed)
- fix(reader): detener render_worker al cerrar MainWindow (d27a859)
- fix(render): blindar worker, cache/fallos en visor y hidden-import (87157d1)
- fix(proyectos): restaurar módulo sobrescrito en b169618 (0a82c8e)
- fix(ui): ajustar tema y dock en ventana principal (6c07715)
- fix(ui): eliminar marcadores de conflicto en ui/main_window.py tras merge (c43b24c)

### Rendimiento
- perf(reader): mover renderizado de páginas a hilo secundario (c13c3d9)

### Cambiado / Refactor
- refactor(editor): unificar vista previa PDF en pdf_engine y excluir QtPdf/QtNetwork (3875022)
- build(ci): excluir módulos Qt sin uso y stack científico en PyInstaller (91c864b)
- docs(changelog): actualización de los avances presentes del proyecto (5323883)
- docs(roadmap): actualización del futuro del proyecto (335d2be)
- docs(roadmap): agregar catálogo descargable de Nevermore como pendiente (d6c58dd)
- docs: sincronizar documentación y requirements (315fb32)

### Otros
- Unificar barra contextual y promover controles de lectura en main_window (7ffcb62)
- Sincronizar tema activo, iconos y vista previa LaTeX en el IDE (2c66c12)
- Sincronizar tema activo de Lumen en el editor integrado (ed83026)
- Aceptar contadores enteros en format_report y tolerar nombres con doble espacio al compilar LaTeX (b15c04b)
- Aceptar contadores enteros en format_report (dd7ac63)
- Desacoplar imports top-level de PySide6 y pymupdf; migrar fitz a pymupdf (e27418d)
- Actualiza changelog, versionado y proyectos (b169618)
- Integra tarjetas Nevermore en la cuadrícula de biblioteca (0c69863)

## [0.2.8-beta.1] - 2026-12-28

### Añadido
- Modos de lectura **Lector casual** (orientado a mangas, novelas y literatura, con interfaz simplificada que reduce botones y opciones) y **Lector académico** (inserta todas las herramientas y opciones).
- Temas **Catppuccin** (**Mocha**, **Macchiato**, **Frappé** y **Latte**) con acentos seleccionables: **Mauve**, **Maroon**, **Peach** y **Borgoña**.
- Conversor de texto plano y PDF a borrador LaTeX (`text_to_tex.py`, `ui/text_to_tex_dialog.py`, `test/test_text_to_tex.py`), integrado en `MainWindow` vía `Ctrl+K` (`lib:text_to_tex`), `EditorWindow.load_generated_text` y `--hidden-import` en `.github/workflows/release.yml`.
- Documentación de comunidad (`CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`) y sección **Contribuir** en `README.md`.
- Detección automática de capa de texto (`text_status`: `text`, `image_only`, `empty`) con muestreo de páginas en `pdf_engine.py` e `index_worker.py`, columna e índice `idx_books_text_status` en `store.py` y comprobación al abrir en `ui/main_window.py`.
- Insignia discreta **`IMG`** y estado `Sin texto` en las tarjetas (`ui/card_delegate.py`, `ui/library.py`), además de aviso en el tooltip.
- Filtro **«Solo imagen»** auto-ocultable con icono `image.svg` y contador en la barra de chips de la biblioteca (`ui/library.py`).
- Recuadro informativo `#pdfTextStatusBox` con botón **«Aplicar OCR…»** en `BookDetailDialog` (`ui/dialogs.py`), conectado a `run_ocr_path()` compartido con `run_ocr_current()` (`ui/main_window.py`).

### Cambiado
- Tema **Sepia** disponible nuevamente en la selección de temas junto con **Noche**, **Día** y la familia **Catppuccin**.

### Corregido
- PR #2 (`2ccdcde`): unificación de BibTeX/esquema SQL, límite de workers según RAM y endurecimiento de instaladores.
- Comandos `git clone` con sintaxis Markdown rota dentro de bloques `bash` en `manual_de_uso_de_lumen.md` y `CONTRIBUTING.md`, y alineación de `ROADMAP.md`/`README.md` con `0.2.8-beta.1`.
- Restaurada la actualización de `content_hash` en `_flush_index_batch()` (`workers.py`) al reindexar archivos modificados con `rehash_paths`.
- Reubicados `page_has_images()` y `probe_text_layer()` en `pdf_engine.py` (con `import time`) y reconstruido `index_worker.py` con imports diferidos.
- Corregidos imports y parámetro `self` en los tests de clasificación de capa de texto en `test/test_index_worker.py`.

## [0.2.7] - 2026-12-27

### Añadido
- **Sincronización incremental de carpetas (`store.py`, `workers.py`, `ui/main_window.py`, `test/test_folder_sync.py`):**
  - Detección de cambios en segundo plano (`scan_and_add_paths_bg`, `_iter_supported_files`, `_extract_doc_meta`, `extract_text_meta`) apoyada en `_row_needs_reindex`, `paths_needing_reindex()` y `set_file_stat(file_size, file_mtime)` para evitar reabrir archivos sin cambios.
  - Persistencia de carpetas vigiladas en SQLite (`upsert_watched_folder()`, `watched_folders()`, `remove_watched_folder()`) y acción `sync_folders()`.
- **Pendientes proactivos (`lumen_core.py`, `ui/library.py`, `test/test_pending_tasks.py`):**
  - Clasificación y etiquetas relativas de fecha límite en español (`due_status()`, `due_label()`).
  - Vista dedicada (`show_pending()`), ordenación por vencimiento (`_on_sort_changed()`, `_sync_pending_sort()`) y banner superior descartable (`_update_pending_banner()`, `_style_pending_banner()`, `_dismiss_pending_banner()`).
- **Diagnóstico de salud de PDFs visible en UI (`pdf_health.py`, `pdf_engine.py`, `store.py`, `workers.py`, `ui/card_delegate.py`, `ui/dialogs.py`, `ui/main_window.py`, `test/test_pdf_health.py`):**
  - Persistencia local del estado y detalle del archivo mediante `set_health()`.
  - Visualización diferenciada en la tarjeta (`ui/card_delegate.py`), en la ficha de detalles (`ui/dialogs.py`, con sugerencias manuales de `qpdf` / `mutool clean` sobre una copia) y aviso al abrir documentos con defectos graves.
- **Errores y avisos de LaTeX amigables (`latex_errors.py`, `latex.py`, `ui/editor.py`, `ui/main_window.py`, `test/test_latex_errors.py`):**
  - Compilación con `-file-line-error` y extracción de diagnósticos sobre el `.log` completo (`_extract_diagnostics()`) tanto en fallos como en compilaciones exitosas con avisos, preservando `res["log"]` y `res["missing_packages"]`.
  - Lista clicable en `TexLogPanel` (`diag_list`, señal `diagnosticActivated`) con sugerencia accionable, colores adaptados al tema, salto directo a la línea (con confirmación previa si el error proviene de otro archivo `\input`) y botón **Ver registro** para desplegar el `.log` crudo.
  - Resumen legible (`format_diagnostics_text()`) al compilar `.tex` desde la biblioteca en `ui/main_window.py`.
- **Paleta rápida de acciones (`command_palette.py`, `ui/command_palette.py`, `ui/main_window.py`, `test/test_command_palette.py`):**
  - Motor puro de filtrado y ranking insensible a acentos, multi-token y por subsecuencia compacta (`PaletteAction`, `fold_text()`, `score_action()`, `filter_palette_actions()`, `build_book_actions()`, `dedupe_actions()`).
  - Diálogo flotante `CommandPaletteDialog` con atajo global `Ctrl+K` (sin colisión con `Ctrl+Shift+K` de TikZ) y acceso desde el menú `?`: incluye navegación a módulos, filtros rápidos, exportación `.lumenpkg`/`.bib`, sincronización, temas, guía `F1`, acciones contextuales del lector y todos los libros recientes/biblioteca (indexando autor, año, materia, `bibkey`, etiquetas y archivo).

### Cambiado
- **Indexación paralela en subprocesos ligeros (`index_worker.py`, `workers.py`, `Lumen.py`, `test/test_index_worker.py`):**
  - Nuevo módulo ligero `index_worker.py` (sin importar `PySide6`) con `resolve_index_workers()`, `sha256_file()`, `init_index_worker()`, `classify_worker_crash()` y `extract_book_payload()`. Los archivos `.tex` se leen una sola vez en memoria para texto y `SHA-256`; en subprocesos se silencian los avisos de consola de MuPDF (`mupdf_display_errors(False)` y `mupdf_display_warnings(False)`) manteniendo el búfer que alimenta `pdf_health`.
  - `index_books_bg()` usa `ProcessPoolExecutor` (contexto `spawn`, ventana acotada `workers * 3` con `FIRST_COMPLETED`, `max_tasks_per_child=1000`), escritor SQLite único con transacciones por lote (`32` libros o `0.5 s`), aislamiento y reintento unitario ante `BrokenProcessPool`, cancelación con `terminate_workers()` en Python 3.14 (con fallback a `shutdown()`) y progreso regulado a `120 ms`. Por defecto usa `min(6, max(1, cpus // 2))` workers (configurable con `LUMEN_INDEX_WORKERS`, rango `1–16`).
  - `Lumen.py` añade `multiprocessing.freeze_support()` en `__main__` y difiere las importaciones de `PySide6` y `ui.main_window` dentro de `main()` y `load_bundled_fonts()` para que los procesos hijos arranquen ligeros.
- **Pruebas de aislamiento en `test/test_env_manager.py`:** `test_no_gui_or_pdf_imports_and_no_real_subprocess` ahora comprueba en un subproceso limpio que no se importen `PySide6`, `fitz` ni `pymupdf`.

### Verificado
- `python3 -m unittest discover -s test` (139 pruebas aprobadas, incluyendo `test/test_index_worker.py`) y `QT_QPA_PLATFORM=offscreen python3 -m pytest test/test_packages.py test/test_packages_edge_cases.py -v` (31 pruebas aprobadas).
- Prueba de humo con `spawn` (`index_books_bg` sobre 8 `.tex` + 1 `.pdf` con `use_fts=True`): 9/9 indexados, cancelación en `0`, avisos regulados en UI y PDF corrupto aislado como `severe`.

## [0.2.0-beta.1]

*(Commit `37f3a81`; pre-release generada automáticamente desde `.github/workflows/release.yml`.)*

### Cambiado
- **Identidad visual unificada (`icon_loader.py`, `assets/`, `ui/library.py`):** iconos UI SVG monocromáticos en `assets/icons/` tintados con `QPainter.CompositionMode_SourceIn` según tema **Noche** / **Día**, logotipos de marca del cuervo (`lumen_desktop.svg`, `lumen_task.svg`, `lumen_launcher.svg`) preservando sus colores originales y escalado correcto en la cabecera de la barra lateral (`setScaledContents(True)`).
- **Empaquetado y CI (`.github/workflows/ci.yml`, `.github/workflows/release.yml`):** flujo de pruebas `Pruebas (Python)` y compilación con PyInstaller (`--onedir`, `--windowed`, fuentes verificadas en `fonts/`) para **Linux `x86_64` (`.tar.gz`)** y **Windows `x86_64` (`.zip`)**, con sumas **SHA-256** adjuntas y módulos integrados en `--hidden-import` (`ui.quant_ide`, `ui.tikz_panel`, `econ_tikz_macros`, `ui.thesis_studio`, `ui.sources_panel`, `ui.export_dialogs`, `export_proyecto`, `citas`, `proyectos`, `reportes`).

### Corregido
- Corrección de indentación/arranque en `Lumen.py` y ruta de icono de ventana.

## Capacidades base (consolidadas antes de `0.2.7`)

Resumen funcional de todo lo que ya incluye Lumen desde sus iteraciones iniciales (sin desglose individual para tags intermedios no registrados aquí).

### Lector de documentos (`ui/main_window.py`, `ui/page_view.py`, `config.py`)
- Soporte de lectura para **PDF**, **EPUB**, **MOBI**, **FB2**, **XPS**, **CBZ** y **TXT** (más archivos `.tex` en `TEXT_EXTS`), incluyendo PDFs protegidos con contraseña, arrastrar y soltar (`drag & drop`) y apertura directa por línea de comandos.
- Controles de lectura: panel lateral con índice, marcadores y búsqueda (`F9`), historial atrás/adelante (`Alt+Z` / `Alt+X`), salto a página o porcentaje (`Ctrl+G`), búsqueda dentro del documento (`Ctrl+F`, `F3` / `Shift+F3`), zoom (`Ctrl+-` / `Ctrl+=` / `Ctrl+0`), tamaño de fuente en formatos reflujo (`Ctrl+[` / `Ctrl+]`), vista doble con desplazamiento de portada, pantalla completa (`F11`) y navegación rápida (`#quickDeck`).
- **Temas independientes** para aplicación y documento (`theme.py`): **Noche** (predeterminado: `#111214`, `#F4F1EA`, `#6E1423`) y **Día** (papel antiguo), conservando Sepia en el código (`THEME_ORDER = ["night", "day"]`) con cambio rápido (`T`) y QSS global unificado.

### Biblioteca, búsqueda y metadatos (`store.py`, `covers.py`, `lumen_core.py`, `ui/library.py`, `ui/dialogs.py`)
- Almacenamiento local en SQLite (`library.db`, modo WAL) con migraciones de esquema, búsqueda de texto completo **FTS5** (`Ctrl+Shift+F`, con respaldo `plain_pages` cuando FTS5 no está disponible), detección de duplicados por hash y reubicación de archivos movidos (`relocate_book`).
- Colecciones jerárquicas (con subcolecciones), filtros por materia, semestre, etiquetas y autores, y ordenación de biblioteca (`Recientes`, `Título`, `Autor`, `Añadidos`).
- Metadatos académicos (`title`, `author`, `subject`, `semester`, `tags`, `year`, `venue`, `identifier`, `bibkey`, `task_desc`, `due_date`) con detección local de **ISBN/DOI** y consulta en línea (**CrossRef**, **Google Books**, **OpenLibrary**) para autocompletar ficha y portada, además de portadas personalizadas.
- Gestión **BibTeX (`.bib`)** (generación de `bibkey`, copiado de citas, exportación de la vista actual e importación `.bib`) y paquetes `.lumenpkg`.

### Anotaciones, estudio y fórmulas LaTeX (`annotations.py`, `latex.py`, `ui/dialogs.py`)
- Resaltado (`Ctrl+H`), subrayado (`Ctrl+U`), tachado y notas (`Ctrl+Shift+N`) con deshacer/rehacer, panel de anotaciones (`Ctrl+Shift+A`) y vista de repaso de estudio (`StudyReviewDialog`).
- Renderizado de fórmulas matemáticas (`$...$` y `$$...$$`) en notas con aislamiento de TeX (`-no-shell-escape`, `openin_any="p"`, `openout_any="p"`, rutas relativas temporales) mediante `xelatex` / `pdflatex` y respaldo sin TeX con `matplotlib` (`mathtext`), caché y *debounce*.
- Exportación de anotaciones a **Markdown (`.md`)**, **JSON (`.json`)**, **CSV (`.csv` con BOM `utf-8-sig`)**, **PDF con anotaciones incrustadas** y **LaTeX (`.tex`)**.

### OCR (`ocr.py`, `ui/main_window.py`)
- Detección automática de `tessdata` (`find_tessdata()`) y aplicación de **OCR** bajo demanda con Tesseract a PDFs escaneados (`Ctrl+Shift+O`).

### Modo presentación para PDF (`ui/presentation.py`, `ui/main_window.py`, `ui/dialogs.py`)
- Ventana independiente a pantalla completa (**`F5`** o botón **Presentar** desde el lector y `BookDetailDialog`), compatible con PDFs con contraseña, caché LRU de 12 diapositivas y precarga.
- Puntero láser con estela (`L`), lápiz (`P` / `D`), resaltador (`H`), borrador (`E`), 6 colores (`1–6`), 4 grosores (`+` / `-`), deshacer/rehacer (`Ctrl+Z` / `Ctrl+Y`) y limpieza (`C`) con trazos normalizados por diapositiva.
- Pantalla negra (`B` / `.`), pizarra blanca (`W` / `,`), cronómetro (`T` / `Shift+T`), cuadrícula de miniaturas (`G`), exportación de la vista anotada a PNG (`S`), barra flotante auto-ocultable, overlay de ayuda (`?` / `F1`) y sincronización con la última diapositiva vista al salir.

### Editor integrado y ecosistema cuantitativo (`ui/editor.py`, `ui/quant_ide.py`, `requirements-quant.txt`)
- **Editor de texto y LaTeX (`ui/editor.py`, `Ctrl+Shift+E`):** números de línea, resaltado de sintaxis, autocompletado LaTeX, buscar/reemplazar, vista previa Markdown y PDF integrada en `QStackedWidget`, selector de motor (`xelatex` / `pdflatex` / `lualatex` / `auto`), compilación (**`F5`**), auto-compilación con *debounce* (1.5 s) y registro plegable (`TexLogPanel`).
- **Lumen Quant IDE (`ui/quant_ide.py`, `Ctrl+Shift+I`):** editor Python con ejecución aislada en subproceso (`MPLBACKEND=Agg`, cancelación y límite de 20 s), panel simbólico **SymPy** (derivadas/gradiente, lagrangiano CPO, hessiana, ecuaciones/sistemas, integrales, simplificación y series de Taylor con vista previa PNG vía `matplotlib mathtext`), helpers `lumen_plot()` y `lumen_latex()`, captura automática de figuras Matplotlib, pestaña acumulativa de bloques LaTeX, plantillas de economía (Cobb-Douglas, oferta y demanda, regresión OLS e IS-LM) y puente de contexto (`bibkey`, página y envío de LaTeX al editor). Dependencias opcionales en `requirements-quant.txt`.
- **Módulos de proyecto, TikZ y exportación académica:** `ui/tikz_panel.py` (`Ctrl+Shift+K`), `econ_tikz_macros.py`, `ui/thesis_studio.py`, `ui/sources_panel.py`, `ui/export_dialogs.py`, `export_proyecto.py`, `citas.py`, `proyectos.py` y `reportes.py` (incluidos en el empaquetado de `release.yml`).

### Estabilidad, ayuda y documentación
- Registro de fallos (`crash_log.py`), detección de entorno (`env_manager.py`), tutorial interactivo (`F1`) y manual de usuario (`manual_de_uso_de_lumen.md`).
