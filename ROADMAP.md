# Hoja de ruta (Roadmap) de ArfeX

Este documento registra los pendientes abiertos, la deuda técnica de mayor complejidad y el plan hacia **`v0.2.8`** (capa para PDFs con imágenes y piloto ARM64), **`v0.2.9`** (compatibilidad avanzada ARM64, núcleo desacoplado y evaluación de plugin opcional de música local) y **`v0.3.0`** (soporte para manga). Los cambios ya publicados se documentan en [`CHANGELOG.md`](CHANGELOG.md).

**Estado actual:** serie `v0.2.8` en desarrollo (`0.2.8-beta.1` como *pre-release*; `v0.2.7` se mantiene como última estable *Latest*). Ya integrados en `main`: detección de capa de texto (`text_status`, insignia `IMG`, filtro **Solo imagen**), unificación BibTeX/SQL, límite de workers por RAM e instaladores endurecidos (PR #2, `2ccdcde`), conversor `text_to_tex.py` + `ui/text_to_tex_dialog.py` y documentación de comunidad.

---

## 0. Criterio de entrada al núcleo

Para sostener la promesa *«menos pestañas, más foco»*, toda funcionalidad nueva destinada al núcleo pasa por cuatro filtros antes de aceptarse:

1. **Foco académico:** reduce fricción o pestañas al leer, anotar, buscar, citar o escribir en LaTeX.
2. **Offline y sin peso extra:** funciona en local sin añadir dependencias obligatorias pesadas.
3. **Equipos de 8 GB:** mantiene consumo acotado de RAM y UI fluida sin bloquear el hilo principal.
4. **Verificabilidad:** su lógica pura se separa de Qt/PyMuPDF y entra con pruebas en `test/`.

Las ampliaciones fuera de ese núcleo (p. ej. manga/cómics, pilotos ARM64, plugins opcionales como música local o extras cuantitativos) se mantienen como módulos opcionales o hitos separados.

---

## 1. Ronda de feedback y ajustes cortos (`v0.2.x`)

*Elementos por recoger y pulir antes de cerrar la serie `0.2.x`:*

- [ ] **Nueva ronda de opiniones de uso:** registrar y priorizar hallazgos sobre exportación/importación `.arfexpkg`, usabilidad de la banda rápida (`#quickDeck`) y navegación por **Autores**.
- [ ] **Revisión visual y de temas:** validar alineación y contraste de los iconos (`resume.svg`, `star.svg`, `star-filled.svg`, `to-read.svg`, `folder-plus.svg`) en los temas `Noche`, `Día` y `Sepia`, y verificar el resaltado de los pasos `mw_quick_*` en el tutorial (`F1`).
- [ ] **Pruebas de campo en bibliotecas grandes (95,997 registros):** indexación desde cero completada con 6 workers (`29.5 %` CPU promedio, pico cercano al `50 %`, `9.1 GiB` de RAM física estable): `95,996 / 95,997` indexados (`sin_hash=0`, ~48 min totales de `11:42` a `12:30` incluyendo cola final de ~300 PDFs de manga; `99 %` a las `12:18`), `library.db` final de `9.0G` (sin `-wal`/`-shm` residuales), `1,442,924` filas en `fts_page_map` y `health_status`: `95,807` limpios, `64` `minor`, `126` `severe` (`55x startxref`, fuentes ausentes en EPUB, `1x Optional Content` y el único no abrible: `EHJR-Boku-no-Kanojo-Sensei-Vol-1.pdf` con `code=7: Invalid number of pages`). Pendiente medir exportación `.arfexpkg` y respuesta en caliente de `rebuild_filters()` / `Ctrl+K`.
- [ ] **Estado de Releases (`v0.2.7`):** confirmar que `v0.2.2` quede en *Draft*, que `v0.2.7` quede marcado como *Latest* con sus binarios y `.sha256`, y revisar la visibilidad del repositorio si las descargas serán públicas. *(Documentación `CHANGELOG.md`, `ROADMAP.md`, `README.md`, `docs/README.md` y `manual_de_uso_de_arfex.md` ya alineada y sin el enlace roto de la sección 7.)*
- [ ] *(Ronda de feedback volcada en el lote `v0.2.7` de abajo; añadir nuevos puntos conforme lleguen.)*

### Lote completado `v0.2.7` — Calidad de vida, diagnóstico y sincronización

*Regla de ritmo:* cambios desarrollados en `feat/v0.2.7`, integrados en `main` (`367b980`) y ajustados para CI en `9374322` (139 pruebas `unittest` y 31 pruebas `pytest` en verde; simulación sin `PySide6`/`pymupdf`: `172 passed, 1 skipped` sin `test_folder_sync.py`, y `6 passed` locales en `test/test_folder_sync.py`).

- [x] **Sincronización incremental de carpetas sin congelar la UI (`ui/main_window.py`, `workers.py`, `store.py`, `test/test_folder_sync.py`):**
  - Escaneo y detección de cambios en segundo plano (`scan_and_add_paths_bg`, `_row_needs_reindex`, `set_file_stat`) antes de reabrir PDFs o rehashear archivos sin cambios.
  - Persistencia de carpetas importadas (`watched_folders`) y acción **Sincronizar carpetas** (`sync_folders()`). *(Comprobación opcional al iniciar queda fuera de este cierre si no se activa aparte.)*
- [x] **Pendientes proactivos (`arfex_core.py`, `ui/library.py`, `test/test_pending_tasks.py`):**
  - Clasificación y etiquetas relativas (`due_status`, `due_label`), ordenación por fecha límite (`_on_sort_changed`, `_sync_pending_sort`) y vista `show_pending()`.
  - Banner superior descartable cuando hay tareas vencidas o que vencen hoy (`_update_pending_banner`).
- [x] **Diagnóstico de PDFs visible en UI (`pdf_health.py`, `pdf_engine.py`, `store.py`, `workers.py`, `ui/card_delegate.py`, `ui/dialogs.py`, `ui/main_window.py`, `test/test_pdf_health.py`):**
  - Estado y detalle local (`set_health()`) distinguiendo avisos menores en la ficha de defectos graves en tarjeta y aviso al abrir, con sugerencias manuales de `qpdf` / `mutool clean` sobre una copia.
- [x] **Errores de LaTeX amigables (`latex_errors.py`, `latex.py`, `ui/editor.py`, `ui/main_window.py`, `test/test_latex_errors.py`):**
  - Compilación con `-file-line-error` y parser puro en español con diagnósticos clicables en `TexLogPanel`, salto a línea, acceso al `.log` completo y resumen en el diálogo de compilación desde la biblioteca.
- [x] **Paleta rápida de acciones (`command_palette.py`, `ui/command_palette.py`, `ui/main_window.py`, `test/test_command_palette.py`):**
  - Buscador flotante con `Ctrl+K` (y entrada en `?`) construido directamente desde `_build_palette_actions()` sobre los métodos y atajos de `MainWindow` (módulos, filtros rápidos, tema, exportar `.arfexpkg`/`.bib`, sincronización y libros recientes/biblioteca).
- [x] **Indexación paralela en subprocesos ligeros (`index_worker.py`, `workers.py`, `ArfeX.py`, `test/test_index_worker.py`):**
  - Extracción con `ProcessPoolExecutor` (`spawn`, `max_tasks_per_child=1000`, `ARFEX_INDEX_WORKERS`), escritor SQLite único por lotes (`32` libros o `0.5 s`), aislamiento ante `BrokenProcessPool`, silenciado de consola de MuPDF en workers, cancelación con `terminate_workers()` (Python 3.14), `emit_cb` regulado a `120 ms` y `freeze_support()` + imports diferidos en `ArfeX.py`.
- [x] **Ajuste de CI en entorno limpio (`test/test_folder_sync.py`, `9374322`):**
  - Omitir `TestFolderSync` mediante `@unittest.skipIf` cuando no estén disponibles `pymupdf`, `fitz` o `PySide6`, permitiendo correr el job de pruebas en GitHub Actions sin dependencias pesadas.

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
- [ ] **Deuda de CI y desacoplamiento (`store.py`, `annotations.py`, `workers.py`):**
  - Separar los imports superiores de `pymupdf` y `PySide6` respecto a la lógica pura de sincronización de carpetas para que `test/test_folder_sync.py` vuelva a ejecutarse en CI sin dependencias pesadas.
- [ ] **Integración de escritorio en Linux:**
  - Resolver el aviso `qt.qpa.services: Could not register app ID: App info not found for 'arfex'` documentando o incluyendo un archivo `arfex.desktop` coherente con `setDesktopFileName()`.
- [ ] **Portabilidad de favoritos locales:**
  - Decidir si `favorite` se mantendrá siempre local o si tendrá una casilla opcional al crear respaldos personales `.arfexpkg`.
- [ ] **Catálogo descargable bajo demanda en fichas Nevermore (sin peso en la raíz):**
  - Alojar los libros fuera del repositorio principal (p. ej. assets de un Release en un repo aparte o enlaces públicos) en formato `.epub` ligero (sin fuentes incrustadas ni imágenes pesadas).
  - Mantener solo un `manifest.json` con `id`, `title`, `author`, `filename`, `url`, `size_bytes`, `sha256` y `lang`.
  - Descargar en segundo plano con `TaskWorker` hacia `DATA / "nevermore_books"` (archivo `.part` + verificación SHA-256) y añadir botones **Descargar**, **Leer** y **Eliminar descarga** dentro de `_open_nevermore_card`.
  - Verificar dominio público o licencia de redistribución de cada edición/traducción antes de alojarla públicamente.
---
- [ ] **Tareas 1:N por documento (`store.py`, UI):** migrar de las columnas `task_desc`/`task_done`/`due_date` a una tabla `tasks` ligada a `books(path)` (migración idempotente conservando lectura de `.arfexpkg` y respaldos previos).
- [ ] **Modularización incremental y pruebas Qt `offscreen`:** extraer bloques independientes de `ui/main_window.py` (~3,659 líneas) y `ui/editor.py` (~3,147 líneas) en módulos hermanos sin romper firmas públicas, e incorporar un fixture único de `QApplication` en `test/` ejecutado con `QT_QPA_PLATFORM=offscreen` en CI.
- [ ] **Accesibilidad (`setAccessibleName`):** añadir nombres accesibles y orden de tabulación en botones de solo icono, `AnnotBar`, `TexLogPanel` y diálogos nuevos, con comprobación automatizada en modo `offscreen`.

### Lote pendiente `v0.2.8` — Capa para PDFs con imágenes, piloto ARM64 y pulido post-95k

*Objetivo:* evitar cuellos de botella con tomos de manga, cómics y libros escaneados sin capa de texto, añadir OCR opcional bajo demanda, limpiar el ruido de `pdf_health` y lanzar el primer piloto ARM64 en CI (Linux y prueba experimental en Windows).

- [ ] **Detección temprana y capa de texto para PDFs de solo imagen (`index_worker.py`, `pdf_engine.py`, `store.py`):** *(parcial en `0.2.8-beta.1`: ya implementados `text_status`, `page_has_images()`, `probe_text_layer()`, `idx_books_text_status`, insignia `IMG`, filtro **Solo imagen** y botón **Aplicar OCR…** vía `run_ocr_path()`; falta completar OCR/indexación FTS5 automática y tope ante tablas `xref` enormes.)*
  - Implementar muestreo distribuido (inicio, ~25 %, ~50 %, ~75 % y cerca del final; tope de 8–10 páginas o pocos cientos de ms) para no generar falsos positivos con portadas o ilustraciones.
  - Cortar el recorrido completo si todas las páginas muestreadas carecen de texto útil y predominan imágenes; si al menos una tiene texto (p. ej. OCR previo), indexar normal.
  - Guardar una marca propia distinta de `pdf_health` (p. ej. `image_only` / `sin texto`) para no confundirlo con PDF dañado, sugerir **OCR (`Ctrl+Shift+O`)** y limpiar la marca al ejecutar OCR.
  - Añadir/refinar la capa de texto bajo demanda usando Tesseract (respetando la detección y avisos de `env_manager.py`), indexando el resultado en FTS5 en segundo plano sin bloquear la UI.
  - Evaluar tope de tiempo por documento o detección defensiva de tablas `xref` enormes para evitar colas largas en workers.
- [ ] **Piloto ARM64 en CI (`release.yml`, no bloqueante):**
  - Añadir compilación piloto para **Linux `aarch64`** (`ubuntu-24.04-arm`) con su `.sha256`, etiquetada como experimental.
  - Añadir prueba de compilación para **Windows `arm64`** (`windows-11-arm`) como experimental y no bloqueante (sin frenar las releases `x86_64`).
  - Registrar compatibilidad real y posibles fallos de empaquetado (`PyInstaller`, `PySide6`, `pymupdf`) como insumo para `v0.2.9`.
- [ ] **Revisión de `pdf_health` y consola de MuPDF:**
  - Reclasificar en `pdf_health.py` los falsos `severe` provocados por el prefijo `format error:`: fuentes ausentes en EPUB (`cannot locate font ... specified by css`, `cannot find entry .../*.otf|*.ttf`) y *Optional Content* roto (`No default Layer config` en `Trotsky-Mi_Vida.pdf`), reservando `severe` para errores reales (`cannot find startxref` —55 casos— o fallos de apertura como `code=7: Invalid number of pages`).
  - Confirmar si conviene aplicar `mupdf_display_errors(False)` / `mupdf_display_warnings(False)` en la apertura interactiva de `pdf_engine.py` sin perder el búfer que alimenta `pdf_health`.
- [ ] **Ajustes finos según métricas finales de los 95k:**
  - Optimizar/paralelizar `scan_and_add_paths_bg()` y `hash_and_dedupe_bg()`, y reducir el repintado continuo del diálogo en verificación (`7.0 %` CPU / `93.0 %` GPU integrada `Renoir`).
  - Optimizar `Ctrl+K` (evitar `self.store.all()` y consultar SQL/FTS con `LIMIT`) y `rebuild_filters()` si se detectan pausas con 95k registros.
  - Mejorar la cadencia legible de los diálogos de progreso (~`0.3 s` con ritmo `docs/s` o ETA).
  - Valorar si en otra revisión se documentan las secciones de IDE cuantitativo y Macros TikZ al final de `manual_de_uso_de_arfex.md`.
- [ ] **Deuda de CI (`test/test_folder_sync.py`):**
  - Desacoplar la lógica pura de sincronización respecto a `pymupdf` y `PySide6` (`store.py`, `annotations.py`, `workers.py`) para volver a ejecutarla en CI.

**Criterio de cierre `v0.2.8`:**
- Suite de pruebas en verde en CI y local (con `test_folder_sync.py` activo o debidamente separado).
- Un PDF de solo imagen se detecta automáticamente y permite generar/indexar capa de texto con OCR opcional cuando Tesseract está disponible.
- Reducción clara de falsos positivos `severe` en la muestra real (EPUB y capas opcionales).
- Binario piloto Linux `aarch64` generado en CI y estado real de `windows-11-arm` documentado.

---

### Lote pendiente `v0.2.9` — Compatibilidad avanzada ARM64, núcleo desacoplado y plugin opcional de música local

*Objetivo:* estabilizar ARM64 en escritorio según los hallazgos del piloto de `v0.2.8`, dejar el núcleo Python desacoplado de la UI y del motor PDF de escritorio, y evaluar un plugin opcional y descargable bajo demanda para reproducir música localmente.

- [ ] **Promoción de ARM64:**
  - Pasar **Linux `aarch64`** (y **Windows `arm64`** si el piloto resultó estable) de compilación piloto a artefacto soportado en `release.yml`, con sus archivos `.sha256`.
- [ ] **Entorno y rendimiento en ARM64:**
  - Verificar detección de herramientas en `env_manager.py`, empaquetado con `PyInstaller`, consumo de RAM, número de `workers` por defecto y tiempos de render/indexación en hardware ARM (o emulación documentada).
- [ ] **Desacoplamiento del núcleo Python:**
  - Aislar SQLite/FTS5, lectura/escritura de paquetes `.arfexpkg`, metadatos y tareas base respecto a `PySide6` y `pymupdf` para facilitar pruebas en CI y futuros clientes alternativos.
- [ ] **Evaluación de plugin opcional de música local (descarga bajo demanda):**
  - Valorar su viabilidad técnica antes de implementarlo: se abordará solo si puede integrarse sin refactorizar toda la arquitectura ni alterar el flujo actual del núcleo.
  - Mantenerlo **fuera del paquete base y de sus dependencias obligatorias** (alineado con la sección 0): el plugin será completamente opcional y solo se descargará si el usuario lo desea explícitamente.
  - Orientado a reproducción **local / offline**, sin añadir peso ni impacto en RAM o arranque cuando no esté instalado.
- [ ] **Matriz de soporte oficial:**
  - Documentar con claridad el nivel de soporte (`Linux x86_64`/`aarch64`, `Windows x64`/`arm64`) y los requisitos mínimos por plataforma.

**Criterio de cierre `v0.2.9`:**
- Artefactos ARM64 publicados con `.sha256` y *smoke test* básico documentado.
- Núcleo de datos importable y testeable sin `PySide6`.
- Decisión documentada sobre el plugin opcional de música local (incluido como descarga independiente bajo demanda si el esfuerzo es acotado, o descartado/pospuesto si requiere cambios estructurales mayores).
- Sin regresiones de rendimiento en `x86_64`.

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
  - Metadatos específicos (serie, tomo/capítulo, autor/ilustrador) y compatibilidad con `Retomar`, `Favoritos`, `Por leer` y búsqueda en `Ctrl+K`.
- [ ] **Cobertura e integración:**
  - Compatibilidad con marcadores, temas (`Noche`/`Día`/`Sepia`), exportación `.arfexpkg` y suite de pruebas automatizadas para ordenamiento de páginas, RTL y agrupación.

---

## 4. Backlog / Exploración (sin fecha comprometida)

- [ ] **Android (lector compañero mínimo):** evaluar un cliente ligero centrado en leer, buscar, anotar y sincronizar `.arfexpkg` / `library.db` (sin LaTeX ni entorno cuantitativo), apoyado en el núcleo desacoplado de `v0.2.9` y un motor PDF nativo de Android (sin depender de `PyMuPDF`).
- [ ] **Conector opcional de IA local (`localhost`):** reservado para `v1.0.0`.
- [ ] **macOS (fuera del alcance activo):** sin soporte oficial ni binarios firmados/notarizados por el mantenimiento principal (solo ejecución desde código fuente). Se reconsiderará únicamente si aparecen colaboradores dedicados o financiación/donaciones suficientes.