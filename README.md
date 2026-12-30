# Lumen

**Menos pestañas abiertas, más foco.**

Lumen es una aplicación de escritorio para **Linux y Windows** pensada como un estudio personal de lectura, escritura académica y cómputo cuantitativo. Reúne en una sola ventana tu biblioteca local, lectura atenta con notas y fórmulas, gestión de proyectos de tesis y artículos (**Thesis Studio**) con citas BibTeX/Biber, edición de archivos LaTeX y Markdown con vista previa lado a lado, un IDE cuantitativo en Python con exportación directa de figuras y tablas, OCR para PDFs escaneados, diccionario sin conexión, un modo de presentación y un panel visual de macros TikZ/pgfplots para economía (incluyendo Caja de Edgeworth, FPP y paletas editables).

![Estado: Beta pública](https://img.shields.io/badge/estado-beta_p%C3%BAblica-6E1423)
![Plataformas: Linux | Windows](https://img.shields.io/badge/plataformas-Linux%20%7C%20Windows-181A1D)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-2E3238)
![UI: PySide6](https://img.shields.io/badge/UI-PySide6-2E3238)
![Licencia: AGPL-3.0](https://img.shields.io/badge/licencia-AGPL--3.0-6E1423)

> **Página del proyecto:** https://onyx-lambda.github.io/Lumen/  
> **Manual completo:** [`manual_de_uso_de_lumen.md`](manual_de_uso_de_lumen.md)  
> **Versionado:** [`VERSIONING.md`](VERSIONING.md)  
> **Hoja de ruta:** [`ROADMAP.md`](ROADMAP.md)  
> **Descargas:** [Último Release en GitHub](https://github.com/Onyx-Lambda/Lumen/releases/latest)  
> **Comunidad:** [`CHANGELOG.md`](CHANGELOG.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)

---

## Capturas

![Menú principal y biblioteca de Lumen](docs/ss/menu_principal.png)

| Barra lateral | Ajustes |
| :---: | :---: |
| ![Menú de la barra lateral](docs/ss/menu_barra_lateral.png) | ![Ajustes de Lumen](docs/ss/ajustes.png) |

| Guía de botones y controles | Lector |
| :---: | :---: |
| ![Guía de botones](docs/ss/botones.png) | ![Lector de documentos](docs/ss/lector.png) |

| Modo presentación | Lumen Editor (LaTeX y Markdown) |
| :---: | :---: |
| ![Modo presentación](docs/ss/presentacion.png) | ![Lumen Editor](docs/ss/editor.png) |

![Thesis Studio — Proyectos de escritura](docs/ss/proyectos.png)

| Fuentes y citas | Reportes rápidos |
| :---: | :---: |
| ![Panel de fuentes y citas](docs/ss/proyectos_fuentes_citas.png) | ![Reportes rápidos de proyecto](docs/ss/proyectos_reportes_rapidos.png) |

| IDE cuantitativo — Cálculo simbólico | IDE cuantitativo — Consola |
| :---: | :---: |
| ![Cálculo simbólico en el IDE](docs/ss/ide_simbolico.png) | ![Consola del IDE cuantitativo](docs/ss/ide_consola.png) |

| IDE cuantitativo — Salida LaTeX | Panel de macros TikZ |
| :---: | :---: |
| ![Exportación LaTeX desde el IDE](docs/ss/ide_latex.png) | ![Macros TikZ para economía](docs/ss/ide_macros_tikz_1.png) |

---

## Qué incluye

- **Biblioteca local en SQLite (escalable a 1,000+ documentos):** indexa archivos `PDF`, `EPUB`, `MOBI`, `FB2`, `XPS`, `CBZ`, `TXT` y documentos `.tex`. Utiliza una vista virtualizada (`QListView` + `QAbstractListModel`) con carga diferida de portadas y caché LRU acotada para mantener el arranque y el desplazamiento fluidos. Incluye:
  - Vista híbrida con selector **Tarjetas / Portadas** y tarjeta rápida para agregar archivos o carpetas.
  - Barra lateral colapsable con banda horizontal compacta de **4 accesos rápidos solo-icono** (**Retomar**, **Favoritos**, **Por leer** y **Crear una colección**, sin contadores numéricos), **Categorías** (y subcarpetas), **Autores** (separados por `;`), **Materias**, **Semestres**, **Etiquetas** y **Pendientes de tarea** con control de vencimiento.
  - Chips de filtro por tipo (`Todos`, `PDF`, `.tex`, `Pendientes`, `Libros`, `Otros`), ordenación (`Recientes`, `Título`, `Autor`, `Añadidos`), búsqueda instantánea y búsqueda global de texto dentro de la biblioteca (`Ctrl+Shift+F`).
  - Favoritos locales (columna `favorite` en SQLite desde el menú contextual, no incluidos en paquetes compartidos por defecto), indexación FTS5 acelerada mediante tabla auxiliar `fts_page_map`, extracción paralela en subprocesos ligeros sin `PySide6` (`index_worker.py`, `workers.py`) con escritor SQLite único por lotes (`32` libros o `0.5 s`), aislamiento ante fallos de MuPDF (`BrokenProcessPool`) y reubicación de archivos movidos con verificación `SHA-256`.
  - Sincronización incremental de carpetas vigiladas (`watched_folders`) en segundo plano, evitando reabrir PDFs o rehashear archivos sin cambios.
  - Pendientes proactivos con etiquetas relativas de vencimiento, ordenación por fecha límite y banner superior descartable.
  - Diagnóstico de salud de PDFs (`pdf_health.py`) visible en tarjeta, ficha de detalles (con sugerencias manuales de `qpdf` / `mutool clean`) y aviso al abrir documentos con defectos graves.
  - Paleta rápida de acciones y búsqueda de libros (`Ctrl+K`, `command_palette.py` y `ui/command_palette.py`), con filtrado insensible a acentos y acceso a módulos, filtros, temas y biblioteca.
  - Detección automática de capa de texto (`text_status`: `text`, `image_only`, `empty`) con insignia `IMG`, filtro **Solo imagen** y acceso directo **Aplicar OCR…** en la ficha del documento (`0.2.8-beta.1`).
  - Conversor de texto plano y PDF hacia borrador LaTeX (**Convertir texto/PDF a .tex…** desde `Ctrl+K`; `text_to_tex.py` y `ui/text_to_tex_dialog.py`), con escape en una pasada, eliminación de encabezados repetidos, balanceo de comillas, vista de reporte y apertura directa en **Lumen Editor**.
- **Gestor de entorno (`env_manager`) y asistente inicial:** detecta herramientas externas (LaTeX, Tesseract y dependencias del IDE cuantitativo), muestra guía de instalación y ofrece un asistente en la primera ejecución.
- **Tutorial guiado y guía de botones (`F1`):** recorrido interactivo bajo demanda en la ventana principal, mini-tours de primera vez con opción *Saltar* o *No volver a mostrar* en **Editor**, **IDE cuantitativo** y **Thesis Studio**, y guía buscable de controles y atajos (`ui/tour.py`, `ui/tour_catalog.py`), incluyendo pasos para los accesos rápidos de la barra lateral (**Retomar lectura**, **Favoritos**, **Por leer** y **Crear una colección**), **Respaldo** y **Macros TikZ**.
- **Navegación unificada e identidad visual:** barra superior para moverse entre **Biblioteca**, **Lector y notas**, **Proyectos (Thesis Studio)**, **Editor LaTeX**, **IDE** y **Presentación**, con sincronización automática de tema (`Noche` / `Día`), 118 iconos SVG y tipografías **Space Grotesk** y **Plus Jakarta Sans** empaquetadas en los releases.
- **Lector de escritorio y diccionario sin conexión:** desplazamiento continuo, vista de doble página, panel lateral (índice, marcadores, búsqueda interna y anotaciones), temas de interfaz/lectura (`Noche`, `Día` y soporte `Sepia`), marcadores, subrayados, notas con renderizado de fórmulas y diccionario offline (`Ctrl+Shift+D`).
- **Proyectos de escritura — Thesis Studio (`ui/thesis_studio.py`, `proyectos.py`):** asistente para crear y gestionar proyectos de tesis, artículos (APA/IEEE) y reportes rápidos (`reportes.py`) con estructura estandarizada (`main.tex`, `referencias.bib`, `secciones/`, `figuras/`, `tablas/`, `reportes/` y manifiesto `lumen_project.json`), creación de secciones y sincronización de bibliografía con claves congeladas.
- **Panel de fuentes y citas (`ui/sources_panel.py`, `citas.py`):** conecta tus lecturas y anotaciones con el proyecto activo; ofrece búsqueda tolerante a acentos, indicador de sincronización con `referencias.bib`, inserción de citas simples o múltiples adaptadas a `bibtex` (`\citep`/`\citet`) o `biber` (`\parencite`/`\textcite`), y bloques `quote` desde subrayados preservando fórmulas matemáticas (`$...$`).
- **Lumen Editor (LaTeX y Markdown):** ventana independiente con vista previa `PDF` o `MD` lado a lado, compilación con `F5` (`-file-line-error`), lista clicable de errores y avisos en español dentro de `TexLogPanel` (`latex_errors.py`) con salto directo a la línea y botón **Ver registro** para el `.log` crudo, opción de `Auto-compilar`, selector de motor LaTeX (`Automático`, `pdflatex`, `xelatex`, `lualatex`) y barra de estado (`UTF-8`, `LF`, conteo de palabras y caracteres).
- **IDE cuantitativo (Python) y exportación al proyecto (`ui/quant_ide.py`, `export_proyecto.py`, `ui/export_dialogs.py`):** ventana independiente orientada a matemáticas y economía con editor con numeración de líneas y resaltado de sintaxis, ejecución en subproceso aislado con límite de tiempo, cálculo simbólico con **SymPy**, gráficas vectoriales (`.pdf` acompañante) y rasterizadas con **Matplotlib** (`Agg`), plantillas predefinidas de economía, y exportación directa de figuras a `figuras/` y tablas (`booktabs`) a `tablas/` con inserción automática en el Editor LaTeX.
- **Panel de macros TikZ para economía (`ui/tikz_panel.py`, `econ_tikz_macros.py`):** generador interactivo de **11 macros** 2D y 3D en TikZ/pgfplots sin dependencias de Qt en el núcleo puro.
  - **Catálogo 2D/3D (8 macros):** funciones `Cobb-Douglas`, `CES`, cuadrática y personalizada, con notación editable (`U(x, y)`, `Y(K, L)`, `π(q₁, q₂)` o personalizada), términos extra no homogéneos y variables exógenas (*ceteris paribus*) evaluados y derivados mediante AST seguro (sin `eval()`), más curvas de nivel por Marching Squares puro.
  - **Caja de Edgeworth y FPP (3 macros: `edgeworth_produccion_2d`, `fpp_2d`, `edgeworth_fpp_2d`):** curva de contrato exacta ($\text{TMST}^X = \text{TMST}^Y$), isocuantas, lente paretiana opcional, tangentes `TMST`/`TMT`, proyección radial, FPP de referencia, eficiencia radial y vista acoplada de ambos ejes lado a lado (sin `groupplots` ni `gnuplot`).
  - **Paletas Lumen editables:** tres temas (`claro`, `sepia`, `noche`), sincronización por luminancia con el tema activo de la app, edición individual de los 11 tokens de color (`bg`, `surface`, `border`, `text`, `muted`, `sector_x`, `sector_y`, `contract`, `lens`, `accent`, `efficient`) con selector visual y exportación a `\definecolor{...}{HTML}{...}` en TikZ.
  - **Vista previa doble y bloque analítico:** renderizado instantáneo con **Matplotlib** (superficies 3D, contornos/gradiente, Edgeworth y FPP con paleta Lumen), compilación TeX real en segundo plano (`pdflatex`, `xelatex`, `lualatex`) con `-no-shell-escape`, caché por hash y salida PDF (`PyMuPDF`) o SVG (`dvisvgm`), y bloque opcional `align*` con derivadas parciales o resumen numérico (`TMST`, `TMT` y eficiencia radial).
- **Exportación y respaldo local (`library_exporter.py`):** accesible desde **Configuración → Respaldo → Exportar biblioteca…** o con `Ctrl+Shift+B`. Se ejecuta en segundo plano con cancelación limpia:
  - **Exportación ligera (carpeta):** genera `lumen_export_YYYYMMDD_HHMMSS/` con `manifest.json`, `library.json`, `library.csv` (con neutralización de fórmulas), `references.bib` (claves únicas y detección automática DOI/ISBN) y `notes/*.md` (metadatos, tareas, marcadores, subrayados con página y notas).
  - **Respaldo completo portable (`.zip`):** añade los archivos originales en `files/` deduplicados por `SHA-256`, verificación opcional de integridad, portadas personalizadas opcionales en `covers/` y copia consistente opcional de `library.db` mediante `conn.backup()`.
- **Paquetes portables `.lumenpkg` (`packages.py`, `ui/package_dialogs.py`):** exportación selectiva de colecciones o biblioteca completa (`data/bundle.json`, `manifest.json`, archivos y portadas deduplicados por `SHA-256`, marcadores, anotaciones y formatos opcionales `.bib`/`.csv`), inspección previa e importación con fusión segura y límites de tamaño. Los formatos ya comprimidos (PDF, EPUB, CBZ, imágenes) se guardan con `ZIP_STORED` y los metadatos con `ZIP_DEFLATED` para acelerar exportaciones grandes. *(La columna local `favorite` se mantiene fuera del paquete compartido por defecto.)*
- **Metadatos y citas BibTeX:** detección automática de ISBN/DOI, búsqueda en línea, portada personalizada, exportación e importación de archivos `.bib` y copia rápida de citas BibTeX.
- **OCR en segundo plano:** reconocimiento de texto con `tesseract-ocr` para buscar y subrayar documentos escaneados sin congelar la interfaz (`Ctrl+Shift+O`).
- **Modo presentación:** barra flotante con navegación entre diapositivas, puntero láser, lápiz, resaltador, borrador, selector de color, deshacer/limpiar, pantalla negra o blanca, exportación a `PNG` y cronómetro (`F5`).

---

## Atajos principales

| Contexto | Atajo | Acción |
| :--- | :---: | :--- |
| Ventana principal | `Ctrl+K` | Abrir **Paleta rápida** de acciones y búsqueda de libros |
| Ventana principal | `F1` | Abrir guía de botones y recorridos guiados |
| Ventana principal | `F5` | Iniciar modo presentación del documento actual |
| Ventana principal | `Ctrl+Shift+F` | Buscar en toda la biblioteca |
| Ventana principal | `Ctrl+Shift+E` | Abrir **Lumen Editor** (texto / LaTeX / Markdown) |
| Ventana principal | `Ctrl+Alt+E` | Abrir editor de texto ligero en ventana aparte |
| Ventana principal | `Ctrl+Shift+I` | Abrir **IDE cuantitativo** |
| Ventana principal | `Ctrl+Shift+K` | Abrir **Panel de macros TikZ** de economía |
| Ventana principal | `Ctrl+Shift+D` | Abrir **Diccionario** sin conexión |
| Ventana principal | `Ctrl+Shift+B` | Exportar biblioteca (**Configuración → Respaldo**) |
| Biblioteca | `T` | Cambiar tema |
| Lector | `Ctrl+H` / `Ctrl+U` | Resaltar / Subrayar selección |
| Lector | `Ctrl+D` / `Ctrl+Shift+A` | Añadir marcador / Ver anotaciones |
| Lector | `Ctrl+E` / `Ctrl+Shift+O` | Editar metadatos / Aplicar OCR |
| Lumen Editor | `F5` | Compilar documento |

---

## Descarga rápida (binarios compilados)

En el [último Release en GitHub](https://github.com/Onyx-Lambda/Lumen/releases/latest) están disponibles paquetes compilados para **Linux (`x86_64`, `.tar.gz`)** y **Windows (`x86_64`, `.zip`)**, cada uno acompañado de su archivo `.sha256` para verificar integridad:

```bash
# Linux — verificar integridad y descomprimir
sha256sum -c Lumen-*-linux-x86_64.tar.gz.sha256
tar -xzf Lumen-*-linux-x86_64.tar.gz
```

*(En Windows puedes descomprimir el `.zip` y validar el hash con `certutil -hashfile <archivo>.zip SHA256`.)*

---

## Ejecutar desde el código fuente

### Dependencias principales

- Python 3.11+
- `PySide6`
- `PyMuPDF` (`pymupdf`, centralizado en `pdf_engine.py`)

### Dependencias opcionales

- **IDE cuantitativo (`requirements-quant.txt`):** `sympy`, `numpy`, `matplotlib`, `scipy`, `pandas`, `statsmodels`.
- **`matplotlib`:** renderizado de fórmulas sin instalar LaTeX (también incluido en `requirements-quant.txt`).
- **TeX Live:** compilación de documentos `.tex` y bibliografía (`pdflatex`, `xelatex`, `lualatex`, `bibtex`, `biber`).
- **`dvisvgm`:** vista previa SVG embebida en el panel de macros TikZ cuando se compila con `xelatex`.
- **`tesseract-ocr`:** OCR para PDFs escaneados (`tesseract-ocr-spa` y `tesseract-ocr-eng` recomendados).

### 1. Instalar herramientas del sistema (Debian/Ubuntu)

```bash
sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng texlive-latex-recommended
```

### 2. Clonar e instalar dependencias en un entorno virtual

```bash
git clone https://github.com/Onyx-Lambda/Lumen.git
cd Lumen
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Opcional — IDE cuantitativo (y renderizado de fórmulas sin LaTeX):
pip install -r requirements-quant.txt
```

*(Si ya tienes `PySide6` o `pymupdf` instalados a nivel de sistema, puedes crear el entorno con `python3 -m venv --system-site-packages .venv`.)*

### 3. Iniciar Lumen

```bash
python3 Lumen.py
```

También puedes pasar un archivo al arrancar o ajustar el tamaño base de fuente (`LUMEN_FONT_PX`) y los procesos de indexación paralela (`LUMEN_INDEX_WORKERS`, rango `1–16`; por defecto `min(6, max(1, cpus // 2))`) mediante variables de entorno:

```bash
python3 Lumen.py ruta/al/documento.pdf
LUMEN_FONT_PX=15 python3 Lumen.py
LUMEN_INDEX_WORKERS=4 python3 Lumen.py
```

---

## Pruebas

La suite automatizada utiliza `unittest` de la biblioteca estándar de Python (sin necesidad de instalar `pytest`; 139 pruebas en verde, incluyendo `test_folder_sync`, `test_pending_tasks`, `test_pdf_health`, `test_latex_errors`, `test_command_palette` y `test_index_worker`):

```bash
python3 -m unittest discover -s test
```

Para ejecutar un módulo de pruebas concreto con más detalle:

```bash
python3 -m unittest -v test.test_proyectos test.test_citas test.test_export_proyecto test.test_econ_tikz
```

La suite de paquetes portables `.lumenpkg` y casos borde (31 pruebas en verde) también puede ejecutarse con `pytest`:

```bash
QT_QPA_PLATFORM=offscreen python3 -m pytest test/test_packages.py test/test_packages_edge_cases.py -v
```

---

## Estructura del proyecto

```text
Lumen/
├── Lumen.py                      # Punto de entrada de la aplicación
├── annotations.py                # Gestión de anotaciones
├── citas.py                      # Motor de búsqueda de fuentes y formateo de citas LaTeX
├── command_palette.py            # Motor puro de filtrado y ranking para la paleta rápida (Ctrl+K)
├── config.py                     # Constantes, versión y extensiones soportadas
├── covers.py                     # Generación y caché de portadas
├── crash_log.py                  # Registro de errores y cierres inesperados
├── dictionary.py                 # Diccionario sin conexión
├── econ_tikz_macros.py           # Catálogo puro de 11 macros TikZ/pgfplots (2D/3D, Edgeworth, FPP) y paletas Lumen
├── env_manager.py                # Detección y gestión de herramientas externas
├── export_proyecto.py            # Exportación pura de figuras y tablas al proyecto activo
├── icon_loader.py                # Carga y tintado de íconos SVG e identidad visual
├── index_worker.py               # Worker ligero de extracción y SHA-256 (sin PySide6) para indexación paralela
├── latex.py                      # Utilidades y compilación LaTeX
├── latex_errors.py               # Parser puro en español de errores y avisos de LaTeX
├── library_exporter.py           # Exportación y respaldo local (carpeta / .zip)
├── lumen_core.py                 # Lógica pura (DOI, BibTeX, fórmulas, utilidades)
├── ocr.py                        # Integración con Tesseract OCR
├── packages.py                   # Paquetes portables .lumenpkg (exportación/importación segura)
├── paths.py                      # Rutas multiplataforma de datos y recursos (soporta PyInstaller)
├── pdf_engine.py                 # Capa centralizada de acceso a PyMuPDF
├── pdf_health.py                 # Clasificación de salud y defectos de PDFs a partir de avisos de MuPDF
├── proyectos.py                  # Creación y gestión de proyectos LaTeX (Thesis Studio)
├── reportes.py                   # Generación pura de reportes/reseñas/fichas en LaTeX
├── store.py                      # Persistencia SQLite, FTS5 (fts_page_map), carpetas vigiladas, salud, favoritos y SHA-256
├── text_to_tex.py                # Pipeline puro y CLI para limpiar texto/PDF hacia LaTeX (.tex)
├── theme.py                      # Temas, paletas y estilos QSS
├── workers.py                    # Tareas en segundo plano, sincronización incremental e indexación paralela por lotes
├── win_installer.py              # Instalación guiada por perfil en Windows
├── requirements.txt              # Dependencias base (PySide6, PyMuPDF)
├── requirements-quant.txt        # Dependencias opcionales del IDE cuantitativo
├── CHANGELOG.md                  # Historial de cambios por versión
├── VERSIONING.md                 # Convención de versionado (SemVer 2.0.0)
├── ROADMAP.md                    # Futuras actualizaciones, pendientes y hito v0.3.0 (manga)
├── manual_de_uso_de_lumen.md     # Manual detallado de usuario
├── CONTRIBUTING.md               # Guía de contribución y flujo de PRs
├── SECURITY.md                   # Política de reporte de vulnerabilidades
├── CODE_OF_CONDUCT.md            # Código de conducta (Contributor Covenant 2.1)
├── LICENSE                       # Licencia GNU AGPL-3.0
├── .github/workflows/            # Flujos de CI/CD y compilación (Linux y Windows)
├── ui/
│   ├── main_window.py            # Ventana principal y barra superior de navegación
│   ├── library.py                # Biblioteca virtualizada, barra rápida solo-icono y filtro por autores
│   ├── card_delegate.py          # Pintado de tarjetas horizontales e indicador de salud de PDFs (vista Tarjetas)
│   ├── page_view.py              # Visor de páginas del lector
│   ├── dialogs.py                # Diálogos, ficha del documento y ajustes
│   ├── command_palette.py        # Diálogo flotante de la paleta rápida (Ctrl+K)
│   ├── env_dialog.py             # Diálogo del gestor de entorno
│   ├── win_setup_dialog.py       # Asistente de instalación por perfil en Windows
│   ├── editor.py                 # Lumen Editor (LaTeX y Markdown) con lista clicable de diagnósticos (TexLogPanel)
│   ├── latex_tools.py            # Herramientas auxiliares de LaTeX
│   ├── presentation.py           # Modo presentación
│   ├── quant_ide.py              # IDE cuantitativo en Python
│   ├── thesis_studio.py          # Panel de proyectos de escritura (Thesis Studio)
│   ├── sources_panel.py          # Panel de fuentes, citas y bloques desde anotaciones
│   ├── export_dialogs.py         # Diálogos de exportación de figuras y tablas
│   ├── package_dialogs.py        # Diálogos de exportación/importación .lumenpkg
│   ├── tikz_panel.py             # Panel interactivo de macros TikZ y vista previa Matplotlib/TeX
│   ├── tour.py                   # Motor de recorridos guiados
│   ├── text_to_tex_dialog.py     # Diálogos para convertir texto/PDF a borrador .tex
│   ├── tour_catalog.py           # Catálogo de tutoriales y guía de botones (F1)
│   └── ...                       # Otros módulos auxiliares de interfaz
├── test/
│   ├── test_lumen_core.py        # Pruebas unitarias de lumen_core
│   ├── test_proyectos.py         # Pruebas de gestión de proyectos y bibliografía
│   ├── test_econ_tikz.py         # Pruebas de macros TikZ, Edgeworth/FPP, paletas Lumen y compilación segura
│   ├── test_citas.py             # Pruebas de búsqueda de fuentes y citas LaTeX
│   ├── test_export_proyecto.py   # Pruebas de exportación de figuras y tablas
│   ├── test_packages.py          # Pruebas de formato, exportación e importación .lumenpkg
│   ├── test_packages_edge_cases.py # Pruebas de endurecimiento y casos borde .lumenpkg
│   ├── test_tour_catalog.py      # Pruebas del catálogo de tutoriales y guía de botones
│   ├── test_text_to_tex.py       # Pruebas del conversor texto/PDF a LaTeX
│   ├── test_win_installer.py     # Pruebas del instalador guiado de Windows
│   └── ...                       # Otras pruebas unitarias
├── assets/                       # Recursos gráficos de marca e íconos SVG (assets/icons/)
├── fonts/                        # Tipografías Plus Jakarta Sans, Space Grotesk y licencias OFL
└── docs/ss/                      # Capturas de pantalla usadas en este README
```

---

## Licencia

Copyright (C) 2026 Onyx Lambda.

Lumen se distribuye bajo la licencia **GNU Affero General Public License v3.0 (AGPL-3.0)**. Consulta el texto completo en [`LICENSE`](LICENSE).

### Dependencias y recursos de terceros
- **PyMuPDF (`pymupdf`):** doble licencia GNU AGPL-3.0 / comercial (Artifex Software).
- **PySide6:** licencia LGPLv3 (enlazado dinámicamente) / GPLv2 / GPLv3 / comercial.
- **Plus Jakarta Sans** y **Space Grotesk:** licencia SIL Open Font License 1.1 (ver `fonts/OFL-PlusJakartaSans.txt` y `fonts/OFL-SpaceGrotesk.txt`).

## Contribuir

Las contribuciones de código, pruebas, accesibilidad y documentación son bienvenidas:

- Revisa [`CONTRIBUTING.md`](CONTRIBUTING.md) para preparar el entorno y correr las pruebas.
- Consulta [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) para las normas de convivencia.
- Para fallos de seguridad, **no abras un *issue* público**; sigue [`SECURITY.md`](SECURITY.md).

## Apoyar el proyecto (opcional)

Lumen es **gratuito, de código abierto, sin anuncios y sin funciones bloqueadas**; no necesitas donar para usarlo. Hoy se mantiene de forma individual y seguirá mejorando aunque no haya ingresos. Donar es voluntario y **no garantiza soporte inmediato ni plazos fijos**. Si en el futuro se suman colaboradores constantes, acordaremos de forma transparente cómo administrar o repartir cualquier apoyo recibido.

| Moneda | Red | Dirección |
|---|---|---|
| **BTC** | Bitcoin | `bc1qs2sgn76khvegkxaew9889pxakxqq9qp4shayh3` |
| **SOL** | Solana | `6PmpwNJ8bRXovEWXnJb7PmSDjXpWqJRzr3f5hgNVGEhS` |
| **USDT** | Solana (SPL) | `6PmpwNJ8bRXovEWXnJb7PmSDjXpWqJRzr3f5hgNVGEhS` |

> **Verifica la red antes de enviar.** SOL y USDT comparten la misma dirección de Solana. **No envíes USDT por Tron ni por Ethereum** a esa dirección: los fondos se perderían.

Compara siempre la dirección con la del [sitio web](https://onyx-lambda.github.io/Lumen/#donaciones). Lumen nunca te pedirá frases semilla ni llaves privadas.
