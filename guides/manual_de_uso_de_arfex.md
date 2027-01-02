# Manual de Uso de ArfeX

**ArfeX** es una aplicación de escritorio para **Linux y Windows** que integra lectura académica, gestión de bibliografía, escritura en LaTeX/Markdown, cómputo cuantitativo/simbólico, generación visual de macros TikZ/pgfplots para economía y respaldo local de tu biblioteca. Este manual describe cómo instalar, configurar y utilizar cada módulo de la aplicación.

> **Página del proyecto:** https://onyx-lambda.github.io/ArfeX/  
> **Documentación relacionada:** [`README.md`](../README.md) · [`CHANGELOG.md`](../CHANGELOG.md) · [`ROADMAP.md`](../ROADMAP.md) · [`VERSIONING.md`](VERSIONING.md) · [`CONTRIBUTING.md`](../.github/CONTRIBUTING.md) · [`SECURITY.md`](../.github/SECURITY.md) · [`CODE_OF_CONDUCT.md`](../.github/CODE_OF_CONDUCT.md) · [`LICENSE`](../LICENSE) (GNU AGPL-3.0)

---

## 1. Requisitos e Instalación

### Descarga rápida (binarios compilados)
Desde el [último Release en GitHub](https://github.com/Onyx-Lambda/ArfeX/releases/latest) puedes descargar los paquetes compilados sin instalar Python manualmente *(ejemplo para `v0.2.7`; sustituye la versión si descargas una posterior)*:

- **Linux (`x86_64`):** `ArfeX-v0.2.7-linux-x86_64.tar.gz` y su archivo `.sha256`.
- **Windows (`x86_64`):** `ArfeX-v0.2.7-windows-x86_64.zip` y su archivo `.sha256`.

*(**macOS:** no cuenta con binarios oficiales compilados ni soporte activo en este momento; quienes deseen usarlo en macOS pueden ejecutarlo manualmente desde el código fuente.)*

Para verificar integridad antes de descomprimir:

```bash
# Linux
sha256sum -c ArfeX-v0.2.7-linux-x86_64.tar.gz.sha256
tar -xzf ArfeX-v0.2.7-linux-x86_64.tar.gz
```

```powershell
# Windows (PowerShell / CMD) — compara la salida con el contenido del archivo .sha256
certutil -hashfile ArfeX-v0.2.7-windows-x86_64.zip SHA256
```

### Requisitos para ejecutar desde código fuente
- **Python 3.11+** (con `PySide6`, `PyMuPDF` —centralizado en `pdf_engine.py`— y dependencias listadas en `requirements.txt`).
- **Distribución de LaTeX** (TeX Live) con soporte para `pdflatex`, `xelatex` o `lualatex`, además de `bibtex` / `biber`.
- *(Opcional)* **Dependencias cuantitativas** (`requirements-quant.txt`): `sympy`, `numpy`, `matplotlib`, `scipy`, `pandas` y `statsmodels` para el IDE Cuantitativo, la vista previa rápida de TikZ y el renderizado de fórmulas sin LaTeX.
- *(Opcional)* **`tesseract-ocr`** (`tesseract-ocr-spa` y `tesseract-ocr-eng` recomendados) para aplicar OCR a PDFs escaneados.
- *(Opcional)* **`dvisvgm`** para vista previa SVG embebida en el panel de macros TikZ cuando se compila con `xelatex` (alternativa si no se renderiza PDF con `PyMuPDF`).

### Instalación desde código fuente

```bash
git clone https://github.com/Onyx-Lambda/ArfeX.git
cd ArfeX
python3 -m venv .venv
source .venv/bin/activate        # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
# Opcional — IDE cuantitativo y vista previa Matplotlib:
pip install -r requirements-quant.txt
python3 ArfeX.py
```

*(En Linux, si ya tienes `PySide6` o `PyMuPDF` instalados desde el gestor de paquetes de tu distribución, puedes crear el entorno con `python3 -m venv --system-site-packages .venv`.)*

Al iniciar por primera vez, el **gestor de entorno** (`env_manager`) detecta qué herramientas externas están disponibles (LaTeX, Tesseract y dependencias cuantitativas) y ofrece un asistente de configuración.

---

## 2. Navegación Principal

En la barra superior de ArfeX encontrarás las secciones principales del entorno:

- **Biblioteca:** Organiza tus documentos (`PDF`, `EPUB`, `MOBI`, `FB2`, `XPS`, `CBZ`, `TXT` y `.tex`) por categorías, materias, semestres, etiquetas, carpetas vigiladas y pendientes proactivos con vencimiento. Incluye diagnóstico visible de salud de PDFs e indexación paralela en segundo plano.
- **Lector y notas:** Visualiza documentos, realiza subrayados, añade marcadores y notas, consulta el diccionario sin conexión, aplica OCR y edita metadatos.
- **Proyectos (Thesis Studio):** Asistente para crear tesis, artículos y reportes rápidos, gestionar secciones y sincronizar `referencias.bib`.
- **Editor LaTeX:** Editor de texto (LaTeX y Markdown) con resaltado de sintaxis, vista previa lado a lado, compilación integrada (`F5`, `-file-line-error`) y lista clicable de errores y avisos en español (`TexLogPanel`).
- **IDE (Quant IDE):** Entorno Python/SymPy para cálculos simbólicos, gráficas vectoriales y exportación directa de figuras y tablas al proyecto activo.
- **Presentación:** Modo de visualización de diapositivas con anotaciones y cronómetro para el documento activo (`F5`).
- **Paleta rápida (`Ctrl+K`) y ayuda (`F1`):** Buscador flotante (también en el menú `?`) para saltar a módulos, filtros, temas, exportaciones y libros; tutorial interactivo (incluyendo pasos de **Respaldo** y **Macros TikZ**) y guía buscable de controles y atajos.

Además, ArfeX incluye el **Panel de macros TikZ de economía** (`src/ui/tikz_panel.py`), integrado como la pestaña **Macros TikZ** dentro del **IDE** (acceso directo con `Ctrl+Shift+K`), para generar gráficas 2D/3D, Caja de Edgeworth y FPP con vista previa instantánea y compilación TeX real.

*(Tip: Puedes alternar entre los temas **Día** y **Noche** desde la barra de herramientas; los cambios se sincronizan automáticamente con el Editor LaTeX y el Quant IDE. Aunque el tema **Sepia** está desactivado temporalmente en la interfaz general, el panel TikZ sí incluye las tres paletas de exportación: `claro`, `sepia` y `noche`. En **Ajustes** también encontrarás el botón **Exportar biblioteca…** dentro de **Respaldo** y un diálogo opcional de apoyo BTC/SOL.)*

### Atajos principales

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

## 3. Gestión de Biblioteca y Lector

1. **Importar y reubicar documentos:** Añade archivos o carpetas a tu biblioteca y completa sus metadatos (título, autor, año, DOI/ISBN, materia, semestre y etiquetas). Si mueves archivos en disco, ArfeX permite reubicarlos verificando su contenido mediante `SHA-256`.
2. **Anotaciones:** Mientras lees en la pestaña **Lector y notas**, puedes subrayar o resaltar fragmentos de texto, añadir marcadores y asociar notas personales con fórmulas.
3. **Diccionario offline (`Ctrl+Shift+D`):** Consulta definiciones localmente desde la barra de anotaciones (**Definir** en `AnnotBar`) o desde la ventana principal sin necesidad de conexión.
4. **OCR en segundo plano (`Ctrl+Shift+O`):** Aplica reconocimiento de texto con `tesseract-ocr` sobre PDFs escaneados sin congelar la interfaz para poder buscar y subrayar su contenido.
5. **Búsqueda global:** Todas las anotaciones y metadatos se almacenan en la base de datos local SQLite, lo que permite buscar en toda la biblioteca (`Ctrl+Shift+F`), exportar/importar archivos `.bib` y recuperar citas desde el panel de fuentes.
6. **Sincronización incremental e indexación paralela:** Las carpetas importadas quedan registradas como carpetas vigiladas para detectar únicamente archivos nuevos o modificados (tamaño y fecha) sin reabrir PDFs intactos. En bibliotecas grandes, la primera carga ejecuta una fase inicial de escaneo y verificación seguida de indexación paralela en subprocesos ligeros; puedes ajustar el número de procesos con `ARFEX_INDEX_WORKERS` (`1–16`; por defecto `min(6, max(1, cpus // 2))`).
7. **Pendientes proactivos:** Usa la vista **Pendientes** y la ordenación por fecha límite para ver etiquetas relativas de vencimiento en español. Cuando hay tareas vencidas o que vencen hoy aparece un banner superior descartable.
8. **Diagnóstico de salud de PDFs:** Si MuPDF reporta daños o páginas ilegibles, el estado y detalle se muestran en la ficha del documento (con sugerencias manuales de `qpdf` o `mutool clean` sobre una copia); los defectos graves se destacan también en la tarjeta y avisan al abrir. Durante la indexación paralela, un PDF corrupto se aísla para no detener el resto del lote. *(En `v0.2.7`, algunos avisos menores —como fuentes ausentes en EPUB o configuraciones opcionales de capas— pueden mostrarse como graves aunque el archivo abra con normalidad.)*
9. **Paleta rápida (`Ctrl+K`):** Abre el buscador flotante desde cualquier vista (o desde el menú `?`) y filtra sin distinguir acentos para acceder a módulos, filtros rápidos, temas, sincronización, exportación `.arfexpkg`/`.bib` o cualquier libro reciente o guardado.
10. **Respaldo local y paquetes portables (`.arfexpkg`):** Crea respaldos locales desde **Configuración → Respaldo** (`Ctrl+Shift+B`) y exporta o importa paquetes `.arfexpkg` en segundo plano (colecciones o biblioteca completa, con deduplicación por `SHA-256`, portadas, marcadores, anotaciones y `.bib`/`.csv` opcionales).
11. **Detección de PDFs sin capa de texto (`IMG` / «Solo imagen»):** Desde `0.2.8-beta.1`, ArfeX muestrea páginas para distinguir documentos con texto, `image_only` o vacíos, muestra la insignia `IMG` y el filtro **Solo imagen**, y ofrece **Aplicar OCR…** en la ficha del documento.
12. **Convertir texto o PDF a LaTeX (`.tex`):** Abre la **Paleta rápida (`Ctrl+K`)** y ejecuta **Convertir texto/PDF a .tex…** para limpiar saltos/encabezados, balancear comillas y abrir el resultado como borrador en **ArfeX Editor** sin modificar el archivo original. También existe como CLI independiente (`python3 text_to_tex.py --help`).

---

## 4. Proyectos de Escritura (`Thesis Studio`)

Accede desde el botón **Proyectos** en la barra de navegación.

### 4.1. Crear y administrar un proyecto
1. Haz clic en **Nuevo proyecto…** para elegir una plantilla (Tesis, Artículo IEEE/APA, etc.), motor de compilación (`pdflatex`/`xelatex`/`lualatex`) y gestor bibliográfico (`bibtex`/`biber`).
2. ArfeX generará automáticamente la estructura de carpetas:
   - `main.tex`
   - `referencias.bib`
   - `secciones/`
   - `figuras/`
   - `tablas/`
   - `reportes/`
   - `arfex_project.json` (manifiesto del proyecto)
3. Usa **Nueva sección…** para agregar capítulos o apartados que se enlazan automáticamente en `main.tex`.
4. Pulsa **Sincronizar referencias.bib** para exportar las claves bibliográficas congeladas de las fuentes asociadas al proyecto.

### 4.2. Reportes rápidos
En la pestaña **Reportes rápidos** puedes generar plantillas `.tex` preconfiguradas en la carpeta `reportes/` y abrirlas inmediatamente en el **Editor LaTeX** con el botón **Abrir en Editor**.

### 4.3. Diagnóstico de errores de LaTeX (`TexLogPanel`)
Al compilar con `F5` (o desde la biblioteca), ArfeX ejecuta el motor con `-file-line-error` y extrae errores y avisos del `.log` en español. Haz clic en cualquier entrada de la lista para saltar a la línea exacta (pide confirmación si proviene de otro archivo `\input`) o pulsa **Ver registro** para consultar el `.log` crudo.

---

## 5. Fuentes y Citas (`src/ui/sources_panel.py`)

Dentro de **Proyectos**, abre la pestaña **Fuentes y citas** para conectar tus lecturas con tu escritura en LaTeX:

- **Búsqueda tolerante:** Filtra por autor, título, año, clave, etiqueta, texto subrayado o nota (sin distinguir acentos ni mayúsculas).
- **Indicador de sincronización:**
  - `✓` indica que la obra ya está registrada en `referencias.bib` del proyecto activo.
  - `⚠` indica que falta sincronizar el proyecto antes de compilar.
- **Citas en línea:** Selecciona una o varias fuentes (usa `Ctrl+Clic` o `Shift+Clic` para citas múltiples), elige el formato (**Paréntesis**, **Narrativa** o **Simple**) y pulsa **Insertar cita** (o haz doble clic). ArfeX adapta el comando automáticamente a `\citep`/`\citet` (`bibtex`) o `\parencite`/`\textcite` (`biber`).
- **Bloques de cita (`quote`):** Selecciona un subrayado o nota y pulsa **Insertar bloque** (o haz doble clic en la anotación). ArfeX limpia los saltos de línea del PDF, preserva las fórmulas matemáticas (`$...$`), añade la página correspondiente e incluye tu nota personal como comentario `% Nota: ...`.
- **Portapapeles:** Los botones **Copiar cita** y **Copiar bloque** te permiten llevar el código LaTeX a cualquier editor externo.

---

## 6. IDE Cuantitativo (`src/ui/quant_ide.py`, `src/quant_r.py` y `src/ui/r_macros_panel.py`)

El **IDE cuantitativo** permite ejecutar scripts de **Python** y **R**, resolver cálculos simbólicos, previsualizar gráficas y capturar bloques LaTeX sin salir de ArfeX.

- **Acceso:** pulsa **IDE** en la barra principal o usa `Ctrl+Shift+I`. Para entrar directamente en la pestaña de **Macros TikZ**, usa `Ctrl+Shift+K`.
- **Carga rápida de datos (`Cargar CSV/TSV…`):** abre un selector de archivos (CSV, TSV, TXT y formatos tabulares/econométricos compatibles) para actualizar `RUTA_DATOS` (Python) o `read.csv(...)` / `read.delim(...)` / `arfex_read_data(...)` (R) si ya existen en el script, o insertar un bloque listo para ejecutar en el cursor.
- **Dependencias opcionales:**
  - **Python (`requirements-quant.txt`):** `sympy>=1.12`, `numpy>=1.26`, `matplotlib>=3.8`, `scipy>=1.11`, `pandas>=2.1` y `statsmodels>=0.14`.
  - **R:** requiere `Rscript` instalado en el sistema (detectado automáticamente) y los paquetes opcionales que pida cada plantilla o macro.

### 6.1. Pestañas del IDE

1. **Consola:** muestra la salida estándar y errores de la ejecución en Python o R.
2. **Simbólico:** en modo Python ofrece el panel de cálculo simbólico con `SymPy`; en modo R muestra el panel de opciones de R (`ROptionsPanel`).
3. **Gráficas:** presenta las figuras generadas durante la ejecución, con soporte para exportarlas al proyecto activo.
4. **LaTeX:** acumula los bloques LaTeX generados por el script para copiarlos o insertarlos en el editor.
5. **Macros TikZ:** aloja el panel visual **Macros TikZ** (`src/ui/tikz_panel.py`) en modo Python y el panel de macros de R (`RMacroPanel`, `src/ui/r_macros_panel.py`) en modo R.

### 6.2. Helpers en Python

Dentro de los scripts Python del IDE tienes disponibles dos utilidades integradas:

- `arfex_latex(expr)`: envía un bloque o expresión a la pestaña **LaTeX**.
- `arfex_plot(fig=None)`: captura una figura de Matplotlib para mostrarla en la pestaña **Gráficas**.

### 6.3. Plantillas económicas integradas

- **Python (7):**
  - `Cobb-Douglas (Lagrangiano)`
  - `Oferta y demanda (gráfica)`
  - `Regresión OLS rápida`
  - `Modelo IS-LM`
  - `Variables instrumentales (IV / 2SLS)`
  - `Datos de panel (efectos fijos y errores agrupados)`
  - `Diferencias en diferencias (DiD y estudio de evento)`
- **R (11):**
  - `Regresión OLS + gráfica y LaTeX`
  - `Importar datos (CSV / TSV / Excel / Stata / RDS)`
  - `Regresión múltiple y diagnóstico`
  - `Gráfica económica y exportación`
  - `Cobb-Douglas (optimización y tabla LaTeX)`
  - `Oferta y demanda (equilibrio y excedentes)`
  - `Modelo IS-LM (equilibrio y política fiscal)`
  - `Series de tiempo (ADF, ARIMA y pronóstico)`
  - `Variables instrumentales (IV / 2SLS)`
  - `Datos de panel (efectos fijos y errores agrupados)`
  - `Diferencias en diferencias (DiD y estudio de evento)`

Las figuras y tablas generadas se pueden exportar directamente al proyecto activo de **Thesis Studio**.

## 7. Macros TikZ de Economía (`src/ui/tikz_panel.py` y `src/econ_tikz_macros.py`)

El panel **ArfeX — Macros TikZ de Economía** genera código TikZ/pgfplots listo para compilar en LaTeX, con vista previa rápida y compilación TeX real.

- **Acceso:** desde la pestaña **Macros TikZ** del IDE o con `Ctrl+Shift+K`.

### 7.1. Pestañas de salida y controles

- **Código TikZ / LaTeX:** muestra el código generado con botones para **Copiar código** e **Insertar en editor**.
- **Vista previa rápida:** renderizado inmediato con Matplotlib (requiere `matplotlib`).
- **TeX compilado:** ejecuta **Compilar vista previa TeX** con el motor TeX disponible en el equipo (usa `dvisvgm` si está disponible para SVG con `xelatex`, o `PyMuPDF` para PDF).
- **Notación, derivadas y términos extra:**
  - Preajustes y campos editables de notación para variables, exponentes, precios y presupuesto.
  - Botón **Copiar LaTeX** (copia la ecuación de la función y derivadas si están activadas), botón **+ Añadir las 2 derivadas** y opción para incluir un bloque `align*` debajo de `\end{tikzpicture}`.
  - Atajos rápidos de términos extra (`+ 2`, `+ 0.5·x`, `+ 0.5·y`, `+ g·Z`, **Limpiar**) y botón **+ Añadir variable extra (ceteris paribus)**.
- **Paleta ArfeX:** en las macros de equilibrio general (`edgeworth_produccion_2d`, `fpp_2d`, `edgeworth_fpp_2d`) se puede elegir entre las paletas `claro`, `sepia` y `noche`, usar **Usar tema de ArfeX** para sincronizar con la aplicación, personalizar cada token de color o pulsar **Restablecer**.

### 7.2. Catálogo de macros (16)

| ID | Título | Dim. | Descripción |
| :--- | :--- | :---: | :--- |
| `cobb_douglas_2d` | Cobb-Douglas 2D + Gradiente | 2D | Curvas de indiferencia/isocuantas, campo gradiente y óptimo con recta presupuestaria. |
| `ces_2d` | CES 2D + Gradiente | 2D | Utilidad/producción con elasticidad de sustitución constante ($\sigma = 1/(1-\rho)$). |
| `quadratic_2d` | Cuadrática / Beneficio 2D | 2D | Curvas de nivel, gradiente y punto crítico estacionario. |
| `custom_2d` | Personalizada 2D + Gradiente | 2D | Función libre con tus variables y términos extra. |
| `leontief_2d` | Leontief 2D (Proporciones fijas) | 2D | Curvas en L exactas, senda de expansión y óptimo en el vértice. |
| `quasilineal_2d` | Cuasilineal 2D + Esquinas | 2D | Curvas exactas $A\cdot g(x) + b\cdot y$ (`ln`/`sqrt`/`pow`) con óptimo interior o de esquina. |
| `cobb_douglas_3d` | Cobb-Douglas 3D + Plano tangente | 3D | Superficie de utilidad/producción 3D, plano tangente y vector gradiente. |
| `ces_3d` | CES 3D + Plano tangente | 3D | Superficie CES 3D con plano tangente y proyección del gradiente en la base. |
| `quadratic_3d` | Cuadrática / Beneficio 3D | 3D | Paraboloide o punto silla 3D con plano tangente y gradiente. |
| `custom_3d` | Personalizada 3D + Plano tangente | 3D | Superficie libre con tus variables, términos extra y derivadas simbólicas. |
| `edgeworth_produccion_2d` | Caja de Edgeworth (Producción) | 2D | Curva de contrato exacta, isocuantas, tangentes TMST y lente de mejora paretiana. |
| `fpp_2d` | FPP (Frontera de Posibilidades) | 2D | FPP exacta derivada de la curva de contrato, proyección radial de eficiencia y TMT. |
| `edgeworth_fpp_2d` | Caja de Edgeworth + FPP (ArfeX) | 2D | Vista acoplada sin `groupplots`: Caja de Edgeworth y FPP sincronizadas con colores ArfeX. |
| `cournot_stackelberg_2d` | Oligopolio: Cournot vs. Stackelberg | 2D | Funciones de reacción, isobeneficio líder, equilibrio de Nash, Stackelberg y cártel simétrico. |
| `phillips_2d` | Curva de Phillips (CP y LP) | 2D | Curva ampliada por expectativas, NAIRU vertical, choque de oferta y desplazamiento. |
| `slutsky_hicks_2d` | Descomposición Slutsky / Hicks | 2D | Efecto sustitución y renta exactos (Cobb-Douglas) con compensación de Hicks y Slutsky. |
