# Hoja de ruta (Roadmap) de Lumen

Este documento registra los pendientes abiertos, la deuda técnica de mayor complejidad y el plan hacia **`v0.3.0`** (soporte para manga). Los cambios ya publicados se documentan en [`CHANGELOG.md`](CHANGELOG.md).

**Estado actual:** `v0.2.7` (calidad de vida, sincronización incremental, pendientes proactivos, diagnóstico de PDFs, errores de LaTeX clicables, paleta rápida `Ctrl+K` e indexación paralela en subprocesos).

---

## 1. Ronda de feedback y ajustes cortos (`v0.2.x`)

*Elementos por recoger y pulir antes de cerrar la serie `0.2.x`:*

- [ ] **Nueva ronda de opiniones de uso:** registrar y priorizar hallazgos sobre exportación/importación `.lumenpkg`, usabilidad de la banda rápida (`#quickDeck`) y navegación por **Autores**.
- [ ] **Revisión visual y de temas:** validar alineación y contraste de los iconos (`resume.svg`, `star.svg`, `star-filled.svg`, `to-read.svg`, `folder-plus.svg`) en los temas `Noche`, `Día` y `Sepia`, y verificar el resaltado de los pasos `mw_quick_*` en el tutorial (`F1`).
- [ ] **Pruebas de campo en bibliotecas grandes (95,997 registros):** indexación desde cero completada con 6 workers (`29.5 %` CPU promedio, pico cercano al `50 %`, `9.1 GiB` de RAM física estable): `95,996 / 95,997` indexados (`sin_hash=0`, ~48 min totales de `11:42` a `12:30` incluyendo cola final de ~300 PDFs de manga; `99 %` a las `12:18`), `library.db` final de `9.0G` (sin `-wal`/`-shm` residuales), `1,442,924` filas en `fts_page_map` y `health_status`: `95,807` limpios, `64` `minor`, `126` `severe` (`55x startxref`, fuentes ausentes en EPUB, `1x Optional Content` y el único no abrible: `EHJR-Boku-no-Kanojo-Sensei-Vol-1.pdf` con `code=7: Invalid number of pages`). Pendiente medir exportación `.lumenpkg` y respuesta en caliente de `rebuild_filters()` / `Ctrl+K`.
- [ ] **Estado de Releases (`v0.2.7`):** confirmar que `v0.2.2` quede en *Draft*, que `v0.2.7` quede marcado como *Latest* con sus binarios y `.sha256`, y revisar la visibilidad del repositorio si las descargas serán públicas. *(Documentación `CHANGELOG.md`, `ROADMAP.md`, `README.md`, `docs/README.md` y `manual_de_uso_de_lumen.md` ya alineada y sin el enlace roto de la sección 7.)*
- [ ] *(Ronda de feedback volcada en el lote `v0.2.7` de abajo; añadir nuevos puntos conforme lleguen.)*

### Lote completado `v0.2.7` — Calidad de vida, diagnóstico y sincronización

*Regla de ritmo:* cambios agrupados en `feat/v0.2.7` (139 pruebas `unittest` y 31 pruebas `pytest` en verde).

- [x] **Sincronización incremental de carpetas sin congelar la UI (`ui/main_window.py`, `workers.py`, `store.py`, `test/test_folder_sync.py`):**
  - Escaneo y detección de cambios en segundo plano (`scan_and_add_paths_bg`, `_row_needs_reindex`, `set_file_stat`) antes de reabrir PDFs o rehashear archivos sin cambios.
  - Persistencia de carpetas importadas (`watched_folders`) y acción **Sincronizar carpetas** (`sync_folders()`). *(Comprobación opcional al iniciar queda fuera de este cierre si no se activa aparte.)*
- [x] **Pendientes proactivos (`lumen_core.py`, `ui/library.py`, `test/test_pending_tasks.py`):**
  - Clasificación y etiquetas relativas (`due_status`, `due_label`), ordenación por fecha límite (`_on_sort_changed`, `_sync_pending_sort`) y vista `show_pending()`.
  - Banner superior descartable cuando hay tareas vencidas o que vencen hoy (`_update_pending_banner`).
- [x] **Diagnóstico de PDFs visible en UI (`pdf_health.py`, `pdf_engine.py`, `store.py`, `workers.py`, `ui/card_delegate.py`, `ui/dialogs.py`, `ui/main_window.py`, `test/test_pdf_health.py`):**
  - Estado y detalle local (`set_health()`) distinguiendo avisos menores en la ficha de defectos graves en tarjeta y aviso al abrir, con sugerencias manuales de `qpdf` / `mutool clean` sobre una copia.
- [x] **Errores de LaTeX amigables (`latex_errors.py`, `latex.py`, `ui/editor.py`, `ui/main_window.py`, `test/test_latex_errors.py`):**
  - Compilación con `-file-line-error` y parser puro en español con diagnósticos clicables en `TexLogPanel`, salto a línea, acceso al `.log` completo y resumen en el diálogo de compilación desde la biblioteca.
- [x] **Paleta rápida de acciones (`command_palette.py`, `ui/command_palette.py`, `ui/main_window.py`, `test/test_command_palette.py`):**
  - Buscador flotante con `Ctrl+K` (y entrada en `?`) construido directamente desde `_build_palette_actions()` sobre los métodos y atajos de `MainWindow` (módulos, filtros rápidos, tema, exportar `.lumenpkg`/`.bib`, sincronización y libros recientes/biblioteca).
- [x] **Indexación paralela en subprocesos ligeros (`index_worker.py`, `workers.py`, `Lumen.py`, `test/test_index_worker.py`):**
  - Extracción con `ProcessPoolExecutor` (`spawn`, `max_tasks_per_child=1000`, `LUMEN_INDEX_WORKERS`), escritor SQLite único por lotes (`32` libros o `0.5 s`), aislamiento ante `BrokenProcessPool`, silenciado de consola de MuPDF en workers, cancelación con `terminate_workers()` (Python 3.14), `emit_cb` regulado a `120 ms` y `freeze_support()` + imports diferidos en `Lumen.py`.

---

## 2. Problemas complejos y mejoras técnicas (previos a `v0.3.0`)

- [ ] **PDFs estructuralmente dañados y avisos de MuPDF:**
  - Silenciado aplicado en subprocesos de indexación (`index_worker.py`); verificar que la apertura interactiva en `pdf_engine.py` también suprima salida ruidosa a consola sin perder el búfer de `pdf_health`.
  - Tratar de forma robusta casos como `cycle in page tree`, `too many kids in page tree`, errores `zlib` y fuentes/CMap no incrustados (evitando bucles infinitos de reintento al reindexar y evaluando aviso o reparación guiada opcional con `qpdf`/`mutool`).
- [ ] **Escalabilidad de escaneo, verificación y hashing (hallazgos del stress test de 95k):**
  - Paralelizar u optimizar `scan_and_add_paths_bg()` y `hash_and_dedupe_bg()` (aún secuenciales; la fase de verificación marcó `7.0 %` de CPU y `93.0 %` de GPU integrada `Renoir` por repintado del diálogo).
  - Evitar doble lectura en PDFs/EPUBs al calcular `SHA-256` (ya resuelto en memoria para `.tex`) y revisar si conviene omitir el cálculo de hashes faltantes en exportaciones de solo metadatos.
  - Revisar `store.py:remove()` y rutas de borrado/reubicación para garantizar cero filas huérfanas en `fts_page_map`.
- [ ] **Detección de cambios y fluidez en UI (bibliotecas de 95k+):**
  - Confirmar que `needs_reindex()` considere `file_size` además de `file_mtime` en todas las rutas (ya aplicado en `_row_needs_reindex()`).
  - Optimizar la paleta `Ctrl+K` (evitar `self.store.all()` en memoria y consultar SQL/FTS con `LIMIT`) y revisar que `rebuild_filters()` y `refresh()` no repitan consultas innecesarias con decenas de miles de documentos.
  - Ajustar la cadencia legible de los diálogos de progreso (ej. refresco ~`0.3 s` con ritmo `docs/s` o ETA) y reducir el repintado continuo en la fase de verificación.
- [ ] **Integración de escritorio en Linux:**
  - Resolver el aviso `qt.qpa.services: Could not register app ID: App info not found for 'lumen'` documentando o incluyendo un archivo `lumen.desktop` coherente con `setDesktopFileName()`.
- [ ] **Portabilidad de favoritos locales:**
  - Decidir si `favorite` se mantendrá siempre local o si tendrá una casilla opcional al crear respaldos personales `.lumenpkg`.

---

### Lote pendiente `v0.2.8` — PDFs de solo imagen y pulido post-95k (siguiente revisión)

*Prioridad previa a `v0.3.0`: evitar cuellos de botella con tomos de manga, cómics y libros escaneados sin capa de texto, y recoger los ajustes finos de la corrida de 95,997 archivos.*

- [ ] **Detección temprana de PDFs de solo imagen (`index_worker.py`, `pdf_engine.py`, `store.py`):**
  - Implementar muestreo distribuido (inicio, ~25 %, ~50 %, ~75 % y cerca del final; tope de 8–10 páginas o pocos cientos de ms) para no generar falsos positivos con portadas o ilustraciones.
  - Cortar el recorrido completo si todas las páginas muestreadas carecen de texto útil y predominan imágenes; si al menos una tiene texto (p. ej. OCR previo), indexar normal.
  - Guardar una marca propia distinta de `pdf_health` (p. ej. `image_only` / `sin texto`) para no confundirlo con PDF dañado, sugerir **OCR (`Ctrl+Shift+O`)** y limpiar la marca al ejecutar OCR.
  - Evaluar tope de tiempo por documento o detección defensiva de tablas `xref` enormes para evitar colas largas en workers.
- [ ] **Revisión de `pdf_health` y consola de MuPDF:**
  - Reclasificar en `pdf_health.py` los falsos `severe` provocados por el prefijo `format error:`: fuentes ausentes en EPUB (`cannot locate font ... specified by css`, `cannot find entry .../*.otf|*.ttf`) y *Optional Content* roto (`No default Layer config` en `Trotsky-Mi_Vida.pdf`), reservando `severe` para errores reales (`cannot find startxref` —55 casos— o fallos de apertura como `code=7: Invalid number of pages`).
  - Confirmar si conviene aplicar `mupdf_display_errors(False)` / `mupdf_display_warnings(False)` en la apertura interactiva de `pdf_engine.py` sin perder el búfer que alimenta `pdf_health`.
- [ ] **Ajustes finos según métricas finales de los 95k:**
  - Optimizar/paralelizar `scan_and_add_paths_bg()` y `hash_and_dedupe_bg()`, y reducir el repintado continuo del diálogo en verificación (`7.0 %` CPU / `93.0 %` GPU integrada `Renoir`).
  - Optimizar `Ctrl+K` (evitar `self.store.all()` y consultar SQL/FTS con `LIMIT`) y `rebuild_filters()` si se detectan pausas con 95k registros.
  - Mejorar la cadencia legible de los diálogos de progreso (~`0.3 s` con ritmo `docs/s` o ETA).
  - Valorar si en otra revisión se documentan las secciones de IDE cuantitativo y Macros TikZ al final de `manual_de_uso_de_lumen.md`.

---

## 3. Hito `v0.3.0` — Soporte para manga (estable)

*Criterio de lanzamiento:* resolver o acotar la mayoría de los puntos pendientes de las secciones **1** y **2**, y publicar **`v0.3.0`** incorporando lectura dedicada para manga.

- [ ] **Formatos de archivo:**
  - Consolidar soporte completo de `CBZ` (ya listado en `EXTS`) y evaluar `CBR` / carpetas de imágenes (`PNG`, `JPG`, `WEBP`, `AVIF`) con ordenación natural de páginas (`1, 2, ..., 10`).
- [ ] **Modos de lectura de manga:**
  - Sentido de lectura **derecha a izquierda (RTL)** además de izquierda a derecha (LTR).
  - Modo **cascada vertical (webtoon / manhwa)** continuo.
  - Vista de **doble página (*spreads*)** respetando portada individual y ajuste de paridad (`offset +1`).
  - Modos de escalado (ajustar a ancho, ajustar a alto, tamaño real) y precarga/caché diferida de páginas cercanas.
- [ ] **Organización en biblioteca y metadatos:**
  - Agrupación por **serie / volumen / capítulo** para no saturar la vista principal con capítulos sueltos.
  - Metadatos específicos (serie, tomo/capítulo, autor/ilustrador) y compatibilidad con `Retomar`, `Favoritos` y `Por leer`.
- [ ] **Cobertura e integración:**
  - Compatibilidad con marcadores, temas (`Noche`/`Día`/`Sepia`), exportación `.lumenpkg` y suite de pruebas automatizadas para ordenamiento de páginas, RTL y agrupación.
