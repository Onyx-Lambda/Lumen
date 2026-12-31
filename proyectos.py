# Lumen

*Menos pestañas abiertas, más foco.*

Aplicación de escritorio de código abierto (Python, **PySide6** y **PyMuPDF**) para leer, organizar, anotar y redactar documentos académicos, libros, novelas y mangas en local.

- **Última versión publicada:** `0.2.8-beta.1` (cambios recientes en desarrollo documentados en [`CHANGELOG.md`](CHANGELOG.md))
- **Descargas:** [GitHub Releases](https://github.com/Arturo-Trejo/Lumen/releases) (Linux `x86_64` y Windows `x86_64`, con verificación SHA-256)
- **Licencia:** GNU **AGPL-3.0** (ver [`LICENSE`](LICENSE))
- **Manual completo:** [`manual_de_uso_de_lumen.md`](manual_de_uso_de_lumen.md) · **Hoja de ruta:** [`ROADMAP.md`](ROADMAP.md)

---

## Características principales

### Lectura adaptable y personalización
- **Dos modos de lectura:**
  - **Lector casual:** pensado para mangas, novelas y literatura; reduce botones y opciones para leer sin distracciones.
  - **Lector académico:** despliega todas las herramientas y controles de estudio.
- **Formatos soportados:** **PDF**, **EPUB**, **MOBI**, **FB2**, **XPS**, **CBZ** y **TXT** (más archivos `.tex`), incluyendo PDFs protegidos con contraseña, *drag & drop* y apertura desde línea de comandos.
- **Temas independientes** para aplicación y documento (`theme.py`): **Noche** (predeterminado: `#111214`, `#F4F1EA`, `#6E1423`), **Día** (papel antiguo), **Sepia** y la suite **Catppuccin** (**Mocha**, **Macchiato**, **Frappé** y **Latte**) con acentos seleccionables: **Mauve**, **Maroon**, **Peach** y **Borgoña**.
- **Controles de lectura:** panel lateral con índice, marcadores y búsqueda (`F9`), vista doble con desplazamiento de portada, zoom (`Ctrl+-` / `Ctrl+=` / `Ctrl+0`), tamaño de fuente en formatos reflujo (`Ctrl+[` / `Ctrl+]`), historial atrás/adelante (`Alt+Z` / `Alt+X`), salto a página o porcentaje (`Ctrl+G`), búsqueda en documento (`Ctrl+F`, `F3` / `Shift+F3`), pantalla completa (`F11`) y navegación rápida (`#quickDeck`).

### Biblioteca, búsqueda y salud de PDFs
- **Almacenamiento local en SQLite** (`library.db`, modo WAL) con migraciones automáticas, colecciones jerárquicas con subcolecciones, filtros por materia, semestre, etiquetas y autores, detección de duplicados por hash y reubicación de archivos movidos.
- **Sincronización incremental de carpetas:** vigila carpetas importadas y detecta cambios en segundo plano (`file_size` / `file_mtime`) sin reabrir ni rehashear archivos sin cambios.
- **Indexación paralela y búsqueda global:** subprocesos ligeros sin `PySide6` (`index_worker.py`, `ProcessPoolExecutor` con `spawn` y escritura SQLite por lotes) y búsqueda de texto completo con **FTS5** (`Ctrl+Shift+F`, con respaldo `plain_pages`).
- **Pendientes proactivos:** tareas con fecha límite, clasificación y etiquetas relativas en español, vista dedicada, ordenación por vencimiento y banner descartable.
- **Detección de capa de texto y OCR:** clasifica PDFs automáticamente (`text`, `image_only`, `empty`) con insignia **`IMG`** en tarjetas, filtro auto-ocultable **«Solo imagen»**, aviso en detalles y botón **«Aplicar OCR…»** con **Tesseract** (`Ctrl+Shift+O`).
- **Diagnóstico de salud de PDFs:** registra defectos del archivo y los muestra en tarjetas, detalles (con sugerencias manuales de `qpdf` / `mutool clean`) y al abrir documentos con errores graves.
- **Metadatos y bibliografía:** detección local de **ISBN/DOI**, consulta en línea (**CrossRef**, **Google Books**, **OpenLibrary**), portadas personalizadas, gestión **BibTeX (`.bib`)** (importación, copiado y exportación) y paquetes `.lumenpkg`.

### Anotaciones, estudio y fórmulas LaTeX
- Resaltado (`Ctrl+H`), subrayado (`Ctrl+U`), tachado y notas (`Ctrl+Shift+N`) con deshacer/rehacer, panel de anotaciones (`Ctrl+Shift+A`) y vista de repaso de estudio (`StudyReviewDialog`).
- Soporte para fórmulas matemáticas en notas (`$...$` y `$$...$$`) con compilación TeX aislada (`-no-shell-escape`, `openin_any="p"`, `openout_any="p"`) vía `xelatex` / `pdflatex` y respaldo con `matplotlib` (`mathtext`).
- Exportación de anotaciones a **Markdown (`.md`)**, **JSON (`.json`)**, **CSV (`.csv` con BOM `utf-8-sig`)**, **PDF con anotaciones incrustadas** y **LaTeX (`.tex`)**.

### Proyectos de escritura: tesis y artículos (`proyectos.py`)
Lumen incluye gestión modular de proyectos de escritura académica en Python puro (sin dependencias de Qt ni PyMuPDF, directamente comprobable con `pytest`):

- **Plantillas incluidas:**
  - **Tesis modular (`tesis`):** documento `report` (`12pt`, `letterpaper`) con índice general, de figuras y de tablas, y capítulos iniciales (`01_introduccion.tex`, `02_marco_teorico.tex`, `03_metodologia.tex`, `04_resultados.tex`, `05_conclusiones.tex`, `06_anexos.tex`).
  - **Artículo académico IMRyD (`articulo`):** documento `article` (`11pt`, `letterpaper`) con secciones iniciales (`01_introduccion.tex`, `02_revision_literatura.tex`, `03_metodologia.tex`, `04_resultados.tex`, `05_discusion.tex`, `06_conclusiones.tex`).
- **Estructura generada en disco:**
  ```text
  mi_proyecto/
  ├── lumen_project.json   # Manifiesto (esquema v1, metadatos, secciones y mapa de bibkeys)
  ├── main.tex             # Documento raíz con marcadores automáticos de \input
  ├── referencias.bib      # Bibliografía sincronizada desde la biblioteca
  ├── secciones/           # Capítulos o secciones numeradas (.tex)
  ├── figuras/             # Configurada automáticamente con \graphicspath{{figuras/}}
  ├── tablas/
  ├── presentacion/
  └── build/
  ```
- **Opciones configurables:** motores **`pdflatex`** (predeterminado) y **`xelatex`** (`fontspec` + `babel`), estilos de cita **APA (autor-año)**, **IEEE (numérico)** y **Chicago (autor-año)**, y backends **`bibtex`** (`natbib`) o **`biber`** (`biblatex`).
- **Secciones seguras y escritura atómica:** `add_section()` crea archivos numerados en `secciones/` y actualiza únicamente el bloque entre `% >>> LUMEN_SECTIONS_START` y `% <<< LUMEN_SECTIONS_END` en `main.tex`, preservando el resto del preámbulo y contenido manual.
- **Bibliografía con claves estables (`sync_bibliography()`):** reutiliza `lumen_core.format_bibtex()` y guarda el mapeo `ruta -> bibkey` en `lumen_project.json` reservando claves históricas, de modo que editar un título o año en la biblioteca (o cambiar el filtro) no rompa las citas `\cite{...}` existentes.
- **Descubrimiento y listado:** utilidades `load_project()`, `save_project()`, `list_project_files()` y `discover_projects()` para integrar proyectos con los módulos de estudio y exportación (`ui/thesis_studio.py`, `ui/sources_panel.py`, `ui/export_dialogs.py`, `export_proyecto.py`, `citas.py`, `reportes.py`).

### Editor LaTeX, conversor, Quant IDE y presentaciones
- **Editor de texto y LaTeX (`ui/editor.py`, `Ctrl+Shift+E`):** resaltado de sintaxis, autocompletado LaTeX, buscar/reemplazar, vista previa Markdown y PDF integrada, compilación (`F5`), auto-compilación con *debounce* (1.5 s) y panel `TexLogPanel` con errores y avisos clicables en español (`latex_errors.py`).
- **Conversor a borrador LaTeX (`text_to_tex.py`, `ui/text_to_tex_dialog.py`):** convierte texto plano y PDF a un borrador `.tex` editable en el editor integrado (accesible desde la paleta rápida `Ctrl+K` con `lib:text_to_tex`).
- **Paleta rápida de acciones (`Ctrl+K`):** buscador flotante insensible a acentos para saltar a libros, módulos, filtros rápidos, temas, sincronización, exportación `.lumenpkg`/`.bib` y guía `F1`.
- **Modo presentación para PDF (`F5`):** pantalla completa con caché LRU de 12 diapositivas, puntero láser (`L`), lápiz (`P`/`D`), resaltador (`H`), borrador (`E`), 6 colores (`1–6`), 4 grosores (`+`/`-`), deshacer/rehacer (`Ctrl+Z`/`Ctrl+Y`), limpieza (`C`), pantalla negra (`B`/`.`), pizarra blanca (`W`/`,`), cronómetro (`T`/`Shift+T`), miniaturas (`G`), exportación PNG (`S`) y ayuda (`?`/`F1`).
- **Lumen Quant IDE (`Ctrl+Shift+I`) y TikZ (`Ctrl+Shift+K`):** editor Python en subproceso aislado (`MPLBACKEND=Agg`, límite de 20 s), panel simbólico **SymPy**, captura de figuras Matplotlib, helpers `lumen_plot()` / `lumen_latex()`, plantillas de economía y macros TikZ (`econ_tikz_macros.py`).

---

## Instalación

### Para usuarios (paquetes precompilados)
1. Descarga el archivo correspondiente a tu sistema desde [Releases](https://github.com/Arturo-Trejo/Lumen/releases):
   - **Linux `x86_64`:** archivo `.tar.gz`
   - **Windows `x86_64`:** archivo `.zip`
2. Verifica la integridad usando el archivo **SHA-256** adjunto a la release.
3. Descomprime y ejecuta `Lumen` (en Linux) o `Lumen.exe` (en Windows).

> **Nota sobre herramientas externas:** **Tesseract OCR** y tu distribución **LaTeX** (`xelatex` / `pdflatex` / `biber` / `bibtex`) no se incluyen en el binario; si no hay LaTeX instalado, las fórmulas en notas usan `matplotlib`.

### Desde código fuente (desarrolladores)

#### Requisitos
- **Python 3.10 o superior** (compatible también con Python 3.14)
- *(Opcional)* **Tesseract OCR** con paquetes de idioma (p. ej. `spa` y `eng`)
- *(Opcional)* Distribución **LaTeX** (TeX Live, MiKTeX o MacTeX) para compilar `.tex` y proyectos de escritura
- *(Opcional)* Dependencias de **Quant IDE / SymPy** listadas en `requirements-quant.txt`

#### Linux / macOS
```bash
git clone [https://github.com/Arturo-Trejo/Lumen.git](https://github.com/Arturo-Trejo/Lumen.git)
cd Lumen
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Opcional: soporte para Quant IDE / SymPy
# pip install -r requirements-quant.txt
python3 Lumen.py
```

#### Windows (PowerShell)
```powershell
git clone [https://github.com/Arturo-Trejo/Lumen.git](https://github.com/Arturo-Trejo/Lumen.git)
cd Lumen
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
# Opcional: soporte para Quant IDE / SymPy
# pip install -r requirements-quant.txt
python Lumen.py
```

También puedes abrir archivos directamente desde la terminal:
```bash
python3 Lumen.py /ruta/a/tu/documento.pdf
```

#### Variables de entorno útiles
- `LUMEN_FONT_PX`: tamaño base de la fuente de la interfaz en píxeles (ejemplo: `LUMEN_FONT_PX=15 python3 Lumen.py`).
- `LUMEN_INDEX_WORKERS`: número de workers para indexación paralela en subprocesos (rango `1–16`; por defecto `min(6, max(1, cpus // 2))`).

---

## Pruebas

La lógica pura (incluidos `proyectos.py`, `lumen_core.py`, `command_palette.py`, `latex_errors.py`, `pdf_health.py` y `text_to_tex.py`) no depende de Qt ni de PyMuPDF:

```bash
python3 -m unittest discover -s test
QT_QPA_PLATFORM=offscreen python3 -m pytest test/test_packages.py test/test_packages_edge_cases.py -v
```

---

## Atajos principales

| Atajo | Acción |
| --- | --- |
| `Ctrl+K` | Paleta rápida de acciones y conversor a borrador LaTeX |
| `Ctrl+Shift+F` | Búsqueda global en biblioteca (FTS5) |
| `Ctrl+F` / `F3` / `Shift+F3` | Buscar dentro del documento |
| `Ctrl+G` | Ir a página o porcentaje |
| `F9` | Mostrar/ocultar panel lateral (índice, marcadores, búsqueda) |
| `F11` | Pantalla completa |
| `T` | Cambiar tema en lectura |
| `Ctrl+H` / `Ctrl+U` / `Ctrl+Shift+N` | Resaltar / subrayar / nueva nota |
| `Ctrl+Shift+A` | Panel de anotaciones |
| `Ctrl+Shift+O` | Aplicar OCR al PDF actual |
| `F5` | Modo presentación (PDF) / Compilar (en editor LaTeX) |
| `Ctrl+Shift+E` | Editor de texto y LaTeX |
| `Ctrl+Shift+I` | Lumen Quant IDE |
| `Ctrl+Shift+K` | Panel TikZ |
| `F1` | Tutorial / guía interactiva |

---

## Contribuir

Las contribuciones, reportes de errores y propuestas son bienvenidos. Antes de abrir un *Pull Request* o reporte, revisa:

- [`CONTRIBUTING.md`](CONTRIBUTING.md) — guía de entorno, estilo y flujo de contribución
- [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) — normas de convivencia
- [`SECURITY.md`](SECURITY.md) — reporte responsable de vulnerabilidades
- [`VERSIONING.md`](VERSIONING.md) — esquema de versionado semántico
- [`ROADMAP.md`](ROADMAP.md) — pendientes activos y próximos hitos (incluido `v0.3.0`, soporte para manga)

Si existe un registro de fallos tras un cierre inesperado, revisa `crash_log.py` / los logs locales junto con tus pasos para reproducir el problema.

---

## Licencia

Lumen se distribuye bajo la licencia **GNU AGPL-3.0** (compatible con PyMuPDF; PySide6 y matplotlib son compatibles). Consulta [`LICENSE`](LICENSE) para los términos completos.