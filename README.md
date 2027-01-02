# ArfeX

**Menos pestañas abiertas, más foco.**

ArfeX es una aplicación de escritorio para **Linux y Windows** pensada como un estudio personal de lectura, escritura académica y cómputo cuantitativo. Reúne en una sola ventana tu biblioteca local, lectura atenta con notas y fórmulas, gestión de proyectos de tesis y artículos (**Thesis Studio**) con citas BibTeX/Biber, edición de archivos LaTeX y Markdown con vista previa lado a lado, conversión de texto/PDF a borrador LaTeX, un IDE cuantitativo en Python y R con carga CSV/TSV, plantillas econométricas y exportación directa de figuras y tablas, OCR para PDFs escaneados, diccionario sin conexión, un modo de presentación y un panel visual de 16 macros TikZ/pgfplots para economía (incluyendo Caja de Edgeworth, FPP, Leontief, cuasilineal, Cournot/Stackelberg, curva de Phillips, Slutsky/Hicks y paletas editables).

![Versión: v0.2.10](https://img.shields.io/badge/versi%C3%B3n-v0.2.10-6E1423)
![Plataformas: Linux | Windows](https://img.shields.io/badge/plataformas-Linux%20%7C%20Windows-181A1D)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-2E3238)
![UI: PySide6](https://img.shields.io/badge/UI-PySide6-2E3238)
![Licencia: AGPL-3.0](https://img.shields.io/badge/licencia-AGPL--3.0-6E1423)

> **Página del proyecto:** https://onyx-lambda.github.io/ArfeX/  
> **Manual completo:** [`manual_de_uso_de_arfex.md`](guides/manual_de_uso_de_arfex.md)  
> **Versionado:** [`VERSIONING.md`](guides/VERSIONING.md)  
> **Hoja de ruta:** [`ROADMAP.md`](ROADMAP.md)  
> **Descargas:** [Último Release en GitHub](https://github.com/Onyx-Lambda/ArfeX/releases/latest)  
> **Comunidad:** [`CHANGELOG.md`](CHANGELOG.md) · [`CONTRIBUTING.md`](.github/CONTRIBUTING.md) · [`SECURITY.md`](.github/SECURITY.md) · [`CODE_OF_CONDUCT.md`](.github/CODE_OF_CONDUCT.md)

---

## Descarga rápida (binarios compilados)

En el [último Release en GitHub](https://github.com/Onyx-Lambda/ArfeX/releases/latest) están disponibles paquetes compilados para **Linux (`x86_64`, `.tar.gz`)** y **Windows (`x86_64`, `.zip`)**, cada uno acompañado de su archivo `.sha256` para verificar integridad:

```bash
# Linux — verificar integridad y descomprimir
sha256sum -c ArfeX-*-linux-x86_64.tar.gz.sha256
tar -xzf ArfeX-*-linux-x86_64.tar.gz
```

Una vez descomprimido en Linux, entra a la carpeta resultante y ejecuta el binario `ArfeX` (si el sistema no conserva el permiso de ejecución, añádelo con `chmod +x`).

```powershell
# Windows (PowerShell) — verificar hash SHA-256
Get-FileHash <archivo>.zip -Algorithm SHA256
```

*(También puedes comprobarlo con `certutil -hashfile <archivo>.zip SHA256`. Al no estar firmados comercialmente los binarios, **Windows SmartScreen** puede mostrar un aviso de editor desconocido en la primera ejecución; comprueba que el hash coincida con el archivo `.sha256` del Release antes de abrirlo.)*

---

## Capturas

![Ventana principal y biblioteca de ArfeX](docs/ss/main_page.png)

| Lector de PDF | Menú del lector PDF |
| :---: | :---: |
| ![Lector de PDF en ArfeX](docs/ss/lector_de_pdf.png) | ![Menú del lector PDF en ArfeX](docs/ss/menu_de_pdf.png) |

| Modo presentación | Ajustes |
| :---: | :---: |
| ![Modo presentación en ArfeX](docs/ss/modo_de_presentacion.png) | ![Ajustes de ArfeX](docs/ss/ajustes.png) |

| Entorno y motores | Configuración de entorno y motores |
| :---: | :---: |
| ![Entorno y motores](docs/ss/entorno_y_motores.png) | ![Configuración de entorno y motores](docs/ss/entorno_y_motores_conf.png) |

| Exportar | Thesis Studio — Proyectos de escritura |
| :---: | :---: |
| ![Exportar documentos y proyectos](docs/ss/exportar.png) | ![Thesis Studio — Proyectos de escritura](docs/ss/proyectos_main.png) |

| Panel de fuentes y citas | Reportes de proyecto |
| :---: | :---: |
| ![Panel de fuentes y citas](docs/ss/proyectos_fuentesycitas.png) | ![Reportes de proyecto](docs/ss/proyectos_reportes.png) |

| Cálculo simbólico en el IDE Python | Consola del IDE Python |
| :---: | :---: |
| ![Cálculo simbólico en el IDE Python](docs/ss/ide_python_simbolico.png) | ![Consola del IDE Python](docs/ss/ide_python_consola.png) |

| Macros TikZ en el IDE Python | Macros TikZ en Python (vista 2) |
| :---: | :---: |
| ![Macros TikZ en el IDE Python](docs/ss/ide_python_macros.png) | ![Segunda vista de macros TikZ en Python](docs/ss/ide_python_macrostikz2.png) |

| Lista de macros en Python | Gráficas en el IDE R |
| :---: | :---: |
| ![Lista de macros en Python](docs/ss/ide_python_lista_macros.png) | ![Gráficas en el IDE R](docs/ss/ide_r_graficas.png) |

| Macros en el IDE R | Lista de macros en R |
| :---: | :---: |
| ![Macros en el IDE R](docs/ss/ide_r_macrosr.png) | ![Lista de macros en R](docs/ss/ide_r_listamacrosr.png) |

---

## Qué incluye

- **Biblioteca local en SQLite (escalable a 1,000+ documentos):** indexa archivos `PDF`, `EPUB`, `MOBI`, `FB2`, `XPS`, `CBZ`, `TXT` y documentos `.tex` con vista virtualizada y carga diferida de portadas para mantener el arranque y el desplazamiento fluidos. Incluye:
  - Vista híbrida con selector **Tarjetas / Portadas**, tarjeta rápida para agregar archivos o carpetas e integración de **tarjetas Nevermore** en la cuadrícula.
  - Barra lateral colapsable con banda horizontal compacta de **4 accesos rápidos solo-icono** (**Retomar**, **Favoritos**, **Por leer** y **Crear una colección**), **Categorías** (y subcarpetas), **Autores** (separados por `;`), **Materias**, **Semestres**, **Etiquetas** y **Pendientes de tarea** con control de vencimiento.
  - Chips de filtro por tipo (`Todos`, `PDF`, `.tex`, `Pendientes`, `Libros`, `Otros`), ordenación (`Recientes`, `Título`, `Autor`, `Añadidos`), búsqueda instantánea, búsqueda global de texto (`Ctrl+Shift+F`), favoritos locales y reubicación de archivos movidos verificada por `SHA-256`.
  - Sincronización incremental de carpetas vigiladas en segundo plano, evitando reabrir PDFs o recalcular hashes de archivos sin cambios.
  - Pendientes proactivos con etiquetas relativas de vencimiento, ordenación por fecha límite y banner superior descartable.
  - Diagnóstico de salud de PDFs visible en tarjeta, ficha de detalles (con sugerencias manuales de `qpdf` / `mutool clean`) y aviso al abrir documentos con defectos graves.
  - Detección automática de capa de texto con insignia `IMG`, filtro **Solo imagen** y acceso directo **Aplicar OCR…** en la ficha del documento.
  - Paleta rápida de acciones y búsqueda de libros (`Ctrl+K`), con filtrado insensible a acentos y acceso a módulos, filtros, temas y biblioteca.
  - **Menú `.tex` y conversión a LaTeX:** desde el botón desplegable **`.tex`** de la biblioteca (o desde `Ctrl+K`) puedes **compilar archivos `.tex` a PDF** o **convertir texto plano y PDFs a borrador LaTeX**. La extracción de PDF respeta columnas, estilos y tablas, aplica limpieza automática (escape seguro, eliminación de encabezados repetidos, balanceo de comillas), genera una auditoría de calidad y abre el resultado en **ArfeX Editor**.
- **Gestor de entorno e instalación guiada en Windows:** detecta herramientas externas (LaTeX, Tesseract y dependencias del IDE cuantitativo) y ofrece un asistente en la primera ejecución. En **Windows**, incorpora un menú de instalación guiada según el perfil elegido (**Base**, **Escritura**, **Cuantitativo** o **Completo**), con ejecución en segundo plano, registro en vivo y re-detección automática al finalizar.
- **Tutorial guiado y guía de botones (`F1`):** recorrido interactivo bajo demanda en la ventana principal (compatible con todos los temas), mini-tours de primera vez con opción *Saltar* o *No volver a mostrar* en **Editor**, **IDE cuantitativo** y **Thesis Studio**, y guía buscable de controles y atajos.
- **Navegación unificada e identidad visual:** barra superior para moverse entre **Biblioteca**, **Lector y notas**, **Proyectos (Thesis Studio)**, **Editor LaTeX**, **IDE** y **Presentación**, con barra contextual unificada y controles de lectura más a la mano. El tema activo (`Noche`, `Día` y soporte `Sepia`) y los íconos se sincronizan en toda la aplicación (incluido **ArfeX Editor**, el **IDE cuantitativo**, la vista previa LaTeX y el tutorial guiado), junto con 118 íconos SVG y las tipografías **Space Grotesk** y **Plus Jakarta Sans** empaquetadas en los releases.
- **Lector de escritorio y diccionario sin conexión:** renderizado de páginas en segundo plano para no congelar la interfaz con PDFs pesados, desplazamiento continuo, vista de doble página, panel lateral (índice, marcadores, búsqueda interna y anotaciones), tema de lectura independiente, marcadores, subrayados, notas con renderizado de fórmulas y diccionario offline (`Ctrl+Shift+D`).
- **Proyectos de escritura — Thesis Studio (`src/ui/thesis_studio.py`, `src/proyectos.py`):** asistente para crear y gestionar proyectos de tesis, artículos (APA/IEEE) y reportes rápidos (`src/reportes.py`) con estructura estandarizada (`main.tex`, `referencias.bib`, `secciones/`, `figuras/`, `tablas/`, `reportes/` y manifiesto `arfex_project.json`), creación de secciones y sincronización de bibliografía con claves congeladas.
- **Panel de fuentes y citas (`src/ui/sources_panel.py`, `src/citas.py`):** conecta tus lecturas y anotaciones con el proyecto activo; ofrece búsqueda tolerante a acentos, indicador de sincronización con `referencias.bib`, inserción de citas simples o múltiples adaptadas a `bibtex` (`\citep`/`\citet`) o `biber` (`\parencite`/`\textcite`), y bloques `quote` desde subrayados preservando fórmulas matemáticas (`$...$`).
- **ArfeX Editor (LaTeX y Markdown):** ventana independiente con vista previa `PDF` o `MD` lado a lado, compilación con `F5` (`-file-line-error`), lista clicable de errores y avisos en español con salto directo a la línea y acceso al `.log` crudo, opción de `Auto-compilar`, selector de motor LaTeX (`Automático`, `pdflatex`, `xelatex`, `lualatex`), sincronización de tema y barra de estado (`UTF-8`, `LF`, conteo de palabras y caracteres).
- **IDE cuantitativo (Python y R) y exportación al proyecto (`src/ui/quant_ide.py`, `src/quant_python.py`, `src/quant_r.py`, `src/ui/r_macros_panel.py`, `src/export_proyecto.py`, `src/ui/export_dialogs.py`):** ventana independiente orientada a matemáticas y economía con editor con numeración de líneas y resaltado de sintaxis, ejecución en subproceso aislado con límite de tiempo, cálculo simbólico con **SymPy**, gráficas vectoriales (`.pdf` acompañante) y rasterizadas con **Matplotlib** (`Agg`), motor **R (`Rscript`)** con panel de **Macros R** (OLS, GLM, RLM, descriptivos, correlaciones y gráficas), botón de carga **CSV/TSV**, **10 plantillas R** y plantillas Python (incluyendo OLS, IV/2SLS, Panel FE, DiD, IS-LM y ARIMA), sincronización de tema/íconos/vista previa LaTeX y exportación directa de figuras a `figuras/` y tablas (`booktabs`) a `tablas/` con inserción automática en el Editor LaTeX.
- **Panel de macros TikZ para economía (`src/ui/tikz_panel.py`, `src/econ_tikz_macros.py`):** generador interactivo de **16 macros** 2D y 3D en TikZ/pgfplots sin dependencias de Qt en el núcleo puro.
  - **Catálogo 2D/3D (8 macros):** funciones `Cobb-Douglas`, `CES`, cuadrática y personalizada, con notación editable (`U(x, y)`, `Y(K, L)`, `π(q₁, q₂)` o personalizada), términos extra no homogéneos y variables exógenas (*ceteris paribus*) evaluados y derivados mediante AST seguro (sin `eval()`), más curvas de nivel por Marching Squares puro.
  - **Caja de Edgeworth y FPP (3 macros: `edgeworth_produccion_2d`, `fpp_2d`, `edgeworth_fpp_2d`):** curva de contrato exacta ($\text{TMST}^X = \text{TMST}^Y$), isocuantas, lente paretiana opcional, tangentes `TMST`/`TMT`, proyección radial, FPP de referencia, eficiencia radial y vista acoplada de ambos ejes lado a lado (sin `groupplots` ni `gnuplot`).
  - **Microeconomía, OI y macroeconomía (5 macros: `leontief_2d`, `quasilineal_2d`, `cournot_stackelberg_2d`, `phillips_2d`, `slutsky_hicks_2d`):** preferencias Leontief y cuasilineales, duopolio de Cournot/Stackelberg, curva de Phillips y descomposición de Slutsky/Hicks.
  - **Paletas ArfeX editables:** tres temas (`claro`, `sepia`, `noche`), sincronización por luminancia con el tema activo de la app, edición individual de los 11 tokens de color (`bg`, `surface`, `border`, `text`, `muted`, `sector_x`, `sector_y`, `contract`, `lens`, `accent`, `efficient`) con selector visual y exportación a `\definecolor{...}{HTML}{...}` en TikZ.
  - **Vista previa doble y bloque analítico:** renderizado instantáneo con **Matplotlib** (superficies 3D, contornos/gradiente, Edgeworth y FPP con paleta ArfeX), compilación TeX real en segundo plano (`pdflatex`, `xelatex`, `lualatex`) con `-no-shell-escape`, caché por hash y salida PDF (`PyMuPDF`) o SVG (`dvisvgm`), y bloque opcional `align*` con derivadas parciales o resumen numérico (`TMST`, `TMT` y eficiencia radial).
- **Exportación y respaldo local (`library_exporter.py`):** accesible desde **Configuración → Respaldo → Exportar biblioteca…** o con `Ctrl+Shift+B`, en segundo plano y cancelable. Incluye **exportación ligera** en carpeta (`manifest.json`, `library.json`, `library.csv` con neutralización de fórmulas, `references.bib` y `notes/*.md`) y **respaldo completo portable** (`.zip` con archivos originales deduplicados por `SHA-256`, verificación opcional de integridad, portadas personalizadas y copia consistente de la base de datos).
- **Paquetes portables `.arfexpkg` (`src/packages.py`, `src/ui/package_dialogs.py`):** exportación selectiva de colecciones o biblioteca completa (metadatos, archivos y portadas deduplicados por `SHA-256`, marcadores, anotaciones y formatos opcionales `.bib`/`.csv`), inspección previa e importación con fusión segura y límites de tamaño. Los favoritos locales se mantienen fuera del paquete compartido por defecto.
- **Metadatos y citas BibTeX:** detección automática de ISBN/DOI, búsqueda en línea, portada personalizada, exportación e importación de archivos `.bib` y copia rápida de citas BibTeX.
- **OCR en segundo plano:** reconocimiento de texto con `tesseract-ocr` para buscar y subrayar documentos escaneados sin congelar la interfaz (`Ctrl+Shift+O`).
- **Modo presentación:** barra flotante con navegación entre diapositivas, puntero láser, lápiz, resaltador, borrador, selector de color, deshacer/limpiar, pantalla negra o blanca, exportación a `PNG` y cronómetro (`F5`).

### Notas técnicas

- **Indexación y almacenamiento:** SQLite con FTS5 acelerado mediante `fts_page_map`, columnas locales `favorite` y `text_status`, carpetas vigiladas (`watched_folders`) y extracción paralela en subprocesos ligeros sin `PySide6` (`index_worker.py`, `workers.py`) con escritor único por lotes (`32` libros o `0.5 s`) y aislamiento ante fallos (`BrokenProcessPool`).
- **Motor PDF y empaquetado más ligero:** acceso a `PyMuPDF` y vista previa de PDF unificados en `pdf_engine.py`, excluyendo módulos de Qt sin uso y el stack científico opcional al empaquetar con PyInstaller.
- **Respaldo e intercambio:** en `.arfexpkg`, los formatos ya comprimidos (`PDF`, `EPUB`, `CBZ`, imágenes) se almacenan con `ZIP_STORED` y los metadatos con `ZIP_DEFLATED`; en el respaldo completo `.zip`, `library.db` se copia mediante `conn.backup()`.

---

## Atajos principales

| Contexto | Atajo | Acción |
| :--- | :---: | :--- |
| Ventana principal | `Ctrl+K` | Abrir **Paleta rápida** de acciones y búsqueda de libros |
| Ventana principal | `F1` | Abrir guía de botones y recorridos guiados |
| Ventana principal | `F5` | Iniciar modo presentación del documento actual |
| Ventana principal | `Ctrl+Shift+F` | Buscar en toda la biblioteca |
| Ventana principal | `Ctrl+Shift+E` | Abrir **ArfeX Editor** (texto / LaTeX / Markdown) |
| Ventana principal | `Ctrl+Alt+E` | Abrir editor de texto ligero en ventana aparte |
| Ventana principal | `Ctrl+Shift+I` | Abrir **IDE cuantitativo** |
| Ventana principal | `Ctrl+Shift+K` | Abrir **Panel de macros TikZ** de economía |
| Ventana principal | `Ctrl+Shift+D` | Abrir **Diccionario** sin conexión |
| Ventana principal | `Ctrl+Shift+B` | Exportar biblioteca (**Configuración → Respaldo**) |
| Biblioteca | `T` | Cambiar tema |
| Lector | `Ctrl+H` / `Ctrl+U` | Resaltar / Subrayar selección |
| Lector | `Ctrl+D` / `Ctrl+Shift+A` | Añadir marcador / Ver anotaciones |
| Lector | `Ctrl+E` / `Ctrl+Shift+O` | Editar metadatos / Aplicar OCR |
| ArfeX Editor | `F5` | Compilar documento |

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
- **`R` (`Rscript`):** motor opcional para scripts y el panel de **Macros R** dentro del IDE cuantitativo.

### 1. Instalar herramientas del sistema (Debian/Ubuntu)

```bash
sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng texlive-latex-recommended
```

*(Para bibliografía con Biber o vista previa SVG con `dvisvgm`, instala también los paquetes opcionales correspondientes de TeX Live en tu distribución.)*

### 2. Clonar e instalar dependencias en un entorno virtual

```bash
git clone [https://github.com/Onyx-Lambda/ArfeX.git](https://github.com/Onyx-Lambda/ArfeX.git)
cd ArfeX
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Opcional — IDE cuantitativo (y renderizado de fórmulas sin LaTeX):
pip install -r requirements-quant.txt
```

*(Si ya tienes `PySide6` o `pymupdf` instalados a nivel de sistema, puedes crear el entorno con `python3 -m venv --system-site-packages .venv`.)*

### 3. Iniciar ArfeX

```bash
python3 ArfeX.py
```

También puedes pasar un archivo al arrancar o ajustar el tamaño base de fuente (`ARFEX_FONT_PX`) y los procesos de indexación paralela (`ARFEX_INDEX_WORKERS`, rango `1–16`; por defecto `min(6, max(1, cpus // 2))`) mediante variables de entorno:

```bash
python3 ArfeX.py ruta/al/documento.pdf
ARFEX_FONT_PX=15 python3 ArfeX.py
ARFEX_INDEX_WORKERS=4 python3 ArfeX.py
```

---

## Pruebas

La suite automatizada cuenta con **264 pruebas** distribuidas en **29 módulos** bajo `test/` y se ejecuta con `pytest`:

```bash
python3 -m pytest
```

Para ejecutar las pruebas de paquetes portables `.arfexpkg` y casos borde en entorno sin pantalla:

```bash
QT_QPA_PLATFORM=offscreen python3 -m pytest test/test_packages.py test/test_packages_edge_cases.py -v
```

También puedes ejecutar los módulos basados en `unittest` de la biblioteca estándar sin instalar `pytest`:

```bash
python3 -m unittest discover -s test
```

---

## Estructura del proyecto

```text
ArfeX/
├── ArfeX.py                      # Lanzador principal (agrega src/ a sys.path)
├── pyproject.toml                # Configuración de pytest y ruff
├── requirements.txt              # Dependencias base (PySide6, PyMuPDF)
├── requirements-quant.txt        # Dependencias opcionales del IDE cuantitativo
├── README.md                     # Documentación principal del repositorio
├── CHANGELOG.md                  # Historial de cambios por versión
├── ROADMAP.md                    # Futuras actualizaciones, pendientes y hito v0.3.0 (manga)
├── LICENSE                       # Licencia GNU AGPL-3.0
├── .gitignore                    # Exclusiones locales de Git
├── .github/
│   ├── workflows/                # Flujos de CI/CD y compilación (Linux y Windows)
│   ├── ISSUE_TEMPLATE/           # Plantillas de reportes de errores y sugerencias
│   ├── PULL_REQUEST_TEMPLATE.md  # Plantilla de Pull Request
│   ├── FUNDING.yml               # Configuración de patrocinios
│   ├── CONTRIBUTING.md           # Guía de contribución y flujo de PRs
│   ├── SECURITY.md               # Política de reporte de vulnerabilidades
│   └── CODE_OF_CONDUCT.md        # Código de conducta (Contributor Covenant 2.1)
├── guides/
│   ├── manual_de_uso_de_arfex.md # Manual detallado de usuario
│   └── VERSIONING.md             # Convención de versionado (SemVer 2.0.0)
├── packaging/
│   ├── ArfeX.spec                # Especificación única de PyInstaller (Linux y Windows)
│   ├── arfex.desktop             # Lanzador de escritorio para Linux
│   ├── arfex.ico                 # Ícono multisize nativo para Windows
│   └── install_linux.sh          # Registro local de .desktop e ícono en Linux
├── src/
│   ├── annotations.py            # Gestión de anotaciones
│   ├── arfex_core.py             # Lógica pura (DOI, BibTeX, fórmulas, utilidades)
│   ├── citas.py                  # Motor de búsqueda de fuentes y formateo de citas LaTeX
│   ├── command_palette.py        # Motor puro de filtrado y ranking para la paleta rápida (Ctrl+K)
│   ├── config.py                 # Constantes, versión y extensiones soportadas
│   ├── covers.py                 # Generación y caché de portadas
│   ├── crash_log.py              # Registro de errores y cierres inesperados
│   ├── db_schema.py              # Esquema SQLite compartido
│   ├── dictionary.py             # Diccionario sin conexión
│   ├── econ_tikz_macros.py       # Catálogo puro de 16 macros TikZ/pgfplots (2D/3D, Edgeworth, FPP, Leontief, cuasilineal, Cournot/Stackelberg, Phillips, Slutsky/Hicks) y paletas ArfeX
│   ├── env_manager.py            # Detección y gestión de herramientas externas
│   ├── export_proyecto.py        # Exportación pura de figuras y tablas al proyecto activo
│   ├── icon_loader.py            # Carga y tintado de íconos SVG e identidad visual
│   ├── index_worker.py           # Worker ligero de extracción y SHA-256 (sin PySide6) para indexación paralela
│   ├── latex.py                  # Utilidades y compilación LaTeX
│   ├── latex_errors.py           # Parser puro en español de errores y avisos de LaTeX
│   ├── library_exporter.py       # Exportación y respaldo local (carpeta / .zip)
│   ├── nevermore_cards.py        # Tarjetas Nevermore integradas en la cuadrícula de la biblioteca
│   ├── ocr.py                    # Integración con Tesseract OCR
│   ├── packages.py               # Paquetes portables .arfexpkg (exportación/importación segura)
│   ├── paths.py                  # Rutas multiplataforma de datos y recursos (soporta PyInstaller)
│   ├── pdf_engine.py             # Capa centralizada de acceso a PyMuPDF y vista previa PDF unificada
│   ├── pdf_health.py             # Clasificación de salud y defectos de PDFs a partir de avisos de MuPDF
│   ├── pdf_to_tex.py             # Extracción estructurada de PDF a LaTeX
│   ├── proyectos.py              # Creación y gestión de proyectos LaTeX (Thesis Studio)
│   ├── quant_python.py           # Núcleo puro Python, plantillas y ejecución para el IDE cuantitativo
│   ├── quant_r.py                # Soporte puro del motor R y 10 plantillas para el IDE cuantitativo
│   ├── render_worker.py          # Renderizado de páginas en segundo plano
│   ├── reportes.py               # Generación pura de reportes/reseñas/fichas en LaTeX
│   ├── store.py                  # Persistencia SQLite, FTS5 (fts_page_map), carpetas vigiladas, salud, favoritos y SHA-256
│   ├── text_to_tex.py            # Pipeline puro y CLI para limpiar texto/PDF hacia LaTeX (.tex)
│   ├── theme.py                  # Temas, paletas centralizadas (get_theme_palette) y estilos QSS
│   ├── win_installer.py          # Instalación guiada por perfil en Windows
│   ├── workers.py                # Tareas en segundo plano, sincronización incremental e indexación paralela por lotes
│   └── ui/
│       ├── main_window.py        # Ventana principal, barra contextual unificada y controles de lectura
│       ├── library.py            # Biblioteca virtualizada, barra rápida solo-icono, menú .tex y filtro por autores
│       ├── card_delegate.py      # Pintado de tarjetas horizontales e indicador de salud de PDFs (vista Tarjetas)
│       ├── page_view.py          # Visor de páginas del lector con renderizado en segundo plano
│       ├── dialogs.py            # Diálogos, ficha del documento y ajustes
│       ├── command_palette.py    # Diálogo flotante de la paleta rápida (Ctrl+K)
│       ├── env_dialog.py         # Diálogo del gestor de entorno
│       ├── win_setup_dialog.py   # Asistente de instalación por perfil en Windows
│       ├── editor.py             # ArfeX Editor (LaTeX y Markdown) con lista clicable de diagnósticos (TexLogPanel)
│       ├── latex_tools.py        # Herramientas auxiliares de LaTeX
│       ├── presentation.py       # Modo presentación
│       ├── quant_ide.py          # IDE cuantitativo en Python y R
│       ├── r_macros_panel.py     # Paneles de Opciones R y Macros R para el IDE cuantitativo
│       ├── thesis_studio.py      # Panel de proyectos de escritura (Thesis Studio)
│       ├── sources_panel.py      # Panel de fuentes, citas y bloques desde anotaciones
│       ├── export_dialogs.py     # Diálogos de exportación de figuras y tablas
│       ├── package_dialogs.py    # Diálogos de exportación/importación .arfexpkg
│       ├── tikz_panel.py         # Panel interactivo de macros TikZ y vista previa Matplotlib/TeX
│       ├── tour.py               # Motor de recorridos guiados
│       ├── text_to_tex_dialog.py # Diálogos para convertir texto/PDF a borrador .tex
│       ├── tour_catalog.py       # Catálogo de tutoriales y guía de botones (F1)
│       └── ...                   # Otros módulos auxiliares de interfaz
├── test/
│   ├── test_arfex_core.py        # Pruebas unitarias de arfex_core
│   ├── test_proyectos.py         # Pruebas de gestión de proyectos y bibliografía
│   ├── test_econ_tikz.py         # Pruebas de macros TikZ, Edgeworth/FPP, paletas ArfeX y compilación segura
│   ├── test_citas.py             # Pruebas de búsqueda de fuentes y citas LaTeX
│   ├── test_export_proyecto.py   # Pruebas de exportación de figuras y tablas
│   ├── test_packages.py          # Pruebas de formato, exportación e importación .arfexpkg
│   ├── test_packages_edge_cases.py # Pruebas de endurecimiento y casos borde .arfexpkg
│   ├── test_tour_catalog.py      # Pruebas del catálogo de tutoriales y guía de botones
│   ├── test_text_to_tex.py       # Pruebas del conversor texto/PDF a LaTeX
│   ├── test_pdf_to_tex.py        # Pruebas de extracción estructurada PDF a LaTeX y auditoría de calidad
│   ├── test_win_installer.py     # Pruebas del instalador guiado de Windows
│   └── ...                       # Resto de pruebas unitarias (29 módulos en test/)
├── assets/                       # Recursos gráficos de marca e íconos SVG (assets/icons/)
├── fonts/                        # Tipografías Plus Jakarta Sans, Space Grotesk y licencias OFL
└── docs/                         # Sitio web en GitHub Pages (index.html, sitemap.xml, og-arfex-v2.png)
    └── ss/                       # Capturas de pantalla usadas en este README
```

---

## Licencia

Copyright (C) 2026 Onyx Lambda.

ArfeX se distribuye bajo la licencia **GNU Affero General Public License v3.0 (AGPL-3.0)**. Consulta el texto completo en [`LICENSE`](LICENSE).

### Dependencias y recursos de terceros
- **PyMuPDF (`pymupdf`):** doble licencia GNU AGPL-3.0 / comercial (Artifex Software).
- **PySide6:** licencia LGPLv3 (enlazado dinámicamente) / GPLv2 / GPLv3 / comercial.
- **Plus Jakarta Sans** y **Space Grotesk:** licencia SIL Open Font License 1.1 (ver `fonts/OFL-PlusJakartaSans.txt` y `fonts/OFL-SpaceGrotesk.txt`).

## Contribuir

Las contribuciones de código, pruebas, accesibilidad y documentación son bienvenidas:

- Revisa [`CONTRIBUTING.md`](.github/CONTRIBUTING.md) para preparar el entorno y correr las pruebas.
- Consulta [`CODE_OF_CONDUCT.md`](.github/CODE_OF_CONDUCT.md) para las normas de convivencia.
- Para fallos de seguridad, **no abras un *issue* público**; sigue [`SECURITY.md`](.github/SECURITY.md).

