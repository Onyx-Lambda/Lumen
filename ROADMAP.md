# Hoja de ruta (Roadmap) de Lumen

Este documento registra los pendientes abiertos, la deuda técnica de mayor complejidad y el plan hacia **`v0.3.0`** (soporte para manga). Los cambios ya publicados se documentan en [`CHANGELOG.md`](CHANGELOG.md).

**Estado actual:** `v0.2.6` (base tras integrar paquetes `.lumenpkg`, banda rápida minimalista de 4 iconos, favoritos locales, filtro de autores y optimizaciones iniciales de indexación/exportación).

---

## 1. Ronda de feedback y ajustes cortos (`v0.2.x`)

*Elementos por recoger y pulir antes de cerrar la serie `0.2.x`:*

- [ ] **Nueva ronda de opiniones de uso:** registrar y priorizar hallazgos sobre exportación/importación `.lumenpkg`, usabilidad de la banda rápida (`#quickDeck`) y navegación por **Autores**.
- [ ] **Revisión visual y de temas:** validar alineación y contraste de los iconos (`resume.svg`, `star.svg`, `star-filled.svg`, `to-read.svg`, `folder-plus.svg`) en los temas `Noche`, `Día` y `Sepia`, y verificar el resaltado de los pasos `mw_quick_*` en el tutorial (`F1`).
- [ ] **Pruebas de campo en bibliotecas grandes (959+ registros):** medir tiempos reales de reindexación (`fts_page_map` + transacciones cortas en `workers.py`) y exportación (`ZIP_STORED` en `packages.py`) desde cero.
- [ ] **Estado de Releases y documentación:** confirmar que `v0.2.2` quede en *Draft*, que `v0.2.6` quede marcado como *Latest* con sus binarios y `.sha256`, revisar la visibilidad del repositorio si las descargas serán públicas y alinear `manual_de_uso_de_lumen.md` / `docs/`.
- [ ] *(Añadir aquí los puntos concretos que salgan de la próxima ronda de feedback.)*

---

## 2. Problemas complejos y mejoras técnicas (previos a `v0.3.0`)

- [ ] **PDFs estructuralmente dañados y avisos de MuPDF:**
  - Capturar y registrar de forma controlada los errores/avisos de MuPDF (`mupdf_display_errors(False)`) para evitar inundar la consola.
  - Tratar de forma robusta casos como `cycle in page tree`, `too many kids in page tree`, errores `zlib` y fuentes/CMap no incrustados (evitando bucles infinitos de reintento al reindexar y evaluando aviso o reparación guiada opcional con `qpdf`/`mutool`).
- [ ] **Escalabilidad de indexación y hashing:**
  - Evitar doble lectura de disco al calcular `SHA-256` durante la indexación inicial y revisar si conviene omitir el cálculo de hashes faltantes en exportaciones de solo metadatos.
  - Revisar `store.py:remove()` y rutas de borrado/reubicación para garantizar cero filas huérfanas en `fts_page_map`.
  - Evaluar extracción de texto en paralelo (`ProcessPoolExecutor`) con un único escritor SQLite para bibliotecas muy grandes.
- [ ] **Detección de cambios y fluidez en UI:**
  - Ampliar `needs_reindex()` para considerar tamaño además de `mtime`.
  - Revisar que `rebuild_filters()` y `refresh()` no repitan consultas innecesarias con miles de documentos.
- [ ] **Integración de escritorio en Linux:**
  - Resolver el aviso `qt.qpa.services: Could not register app ID: App info not found for 'lumen'` documentando o incluyendo un archivo `lumen.desktop` coherente con `setDesktopFileName()`.
- [ ] **Portabilidad de favoritos locales:**
  - Decidir si `favorite` se mantendrá siempre local o si tendrá una casilla opcional al crear respaldos personales `.lumenpkg`.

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
