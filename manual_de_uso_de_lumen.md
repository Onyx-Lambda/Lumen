# Manual de Uso de Lumen

**Lumen** es una aplicación de escritorio **para Linux** que integra lectura académica, gestión de bibliografía, escritura en LaTeX/Markdown, cómputo cuantitativo/simbólico y generación visual de macros TikZ/pgfplots para economía. Este manual describe cómo instalar, configurar y utilizar cada módulo de la aplicación.

---

## 1. Requisitos e Instalación

### Requisitos del sistema
- **Python 3.10+** (con `PySide6`, `PyMuPDF` y dependencias listadas en `requirements.txt`).
- **Distribución de LaTeX** (TeX Live) con soporte para `pdflatex`, `xelatex` o `lualatex`, además de `bibtex` / `biber`.
- *(Opcional)* **Dependencias cuantitativas** (`requirements-quant.txt`): `sympy`, `numpy`, `matplotlib`, `scipy`, `pandas` y `statsmodels` para el IDE Cuantitativo, la vista previa rápida de TikZ y el renderizado de fórmulas sin LaTeX.
- *(Opcional)* **`tesseract-ocr`** (`tesseract-ocr-spa` y `tesseract-ocr-eng` recomendados) para aplicar OCR a PDFs escaneados.
- *(Opcional)* **`dvisvgm`** para vista previa SVG embebida en el panel de macros TikZ cuando se compila con `xelatex` y no está instalado `PyMuPDF`.

### Instalación rápida (Linux)
```bash
git clone [https://github.com/Arturo-Trejo/Lumen.git](https://github.com/Arturo-Trejo/Lumen.git)
cd Lumen
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
# Opcional — IDE cuantitativo y vista previa Matplotlib:
pip install -r requirements-quant.txt
python3 Lumen.py
```

*(Si ya tienes `PySide6` o `PyMuPDF` instalados desde el gestor de paquetes de tu distribución, puedes crear el entorno con `python3 -m venv --system-site-packages .venv`.)*

---

## 2. Navegación Principal

En la barra superior de Lumen encontrarás las secciones principales del entorno:

- **Biblioteca:** Organiza tus documentos (`PDF`, `EPUB`, `MOBI`, `FB2`, `XPS`, `CBZ`, `TXT` y `.tex`) por categorías, materias, semestres, etiquetas y pendientes de tarea.
- **Lector y notas:** Visualiza documentos, realiza subrayados, añade marcadores y notas, aplica OCR y consulta metadatos.
- **Proyectos (Thesis Studio):** Asistente para crear tesis, artículos y reportes rápidos, gestionar secciones y sincronizar `referencias.bib`.
- **Editor LaTeX:** Editor de texto (LaTeX y Markdown) con resaltado de sintaxis, vista previa lado a lado y compilación integrada (`F5`).
- **IDE (Quant IDE):** Entorno Python/SymPy para cálculos simbólicos, gráficas vectoriales y exportación directa de figuras y tablas al proyecto activo.
- **Presentación:** Modo de visualización de diapositivas con anotaciones y cronómetro para el documento activo (`F5`).
- **Ayuda y recorrido (`F1`):** Tutorial interactivo y guía buscable de controles y atajos.

Además, Lumen incluye el **Panel de macros TikZ de economía** (`ui/tikz_panel.py`), integrado como la pestaña **Macros TikZ** dentro del **IDE** (acceso directo con `Ctrl+Shift+K`), para generar gráficas 2D/3D, Caja de Edgeworth y FPP con vista previa instantánea y compilación TeX real (ver [sección 7](#7-panel-de-macros-tikz-para-economía-uitikz_panelpy)).

*(Tip: Puedes alternar entre los temas **Día** y **Noche** desde la barra de herramientas; los cambios se sincronizan automáticamente con el Editor LaTeX y el Quant IDE. Aunque el tema **Sepia** está desactivado temporalmente en la interfaz general, el panel TikZ sí incluye las tres paletas de exportación: `claro`, `sepia` y `noche`.)*

---

## 3. Gestión de Biblioteca y Lector

1. **Importar documentos:** Añade archivos o carpetas a tu biblioteca y completa sus metadatos (título, autor, año, DOI/ISBN, materia, semestre y etiquetas).
2. **Anotaciones:** Mientras lees en la pestaña **Lector y notas**, puedes subrayar o resaltar fragmentos de texto, añadir marcadores y asociar notas personales con fórmulas.
3. **Búsqueda global:** Todas las anotaciones y metadatos se almacenan en la base de datos local SQLite, lo que permite buscar en toda la biblioteca (`Ctrl+Shift+F`) y recuperar citas desde el panel de fuentes.

---

## 4. Proyectos de Escritura (`Thesis Studio`)

Accede desde el botón **Proyectos** en la barra de navegación.

### 4.1. Crear y administrar un proyecto
1. Haz clic en **Nuevo proyecto…** para elegir una plantilla (Tesis, Artículo IEEE/APA, etc.), motor de compilación (`pdflatex`/`xelatex`/`lualatex`) y gestor bibliográfico (`bibtex`/`biber`).
2. Lumen generará automáticamente la estructura de carpetas:
   - `main.tex`
   - `referencias.bib`
   - `secciones/`
   - `figuras/`
   - `tablas/`
   - `reportes/`
   - `lumen_project.json` (manifiesto del proyecto)
3. Usa **Nueva sección…** para agregar capítulos o apartados que se enlazan automáticamente en `main.tex`.
4. Pulsa **Sincronizar referencias.bib** para exportar las claves bibliográficas congeladas de las fuentes asociadas al proyecto.

### 4.2. Reportes rápidos
En la pestaña **Reportes rápidos** puedes generar plantillas `.tex` preconfiguradas en la carpeta `reportes/` y abrirlas inmediatamente en el **Editor LaTeX** con el botón **Abrir en Editor**.

---

## 5. Fuentes y Citas (`ui/sources_panel.py`)

Dentro de **Proyectos**, abre la pestaña **Fuentes y citas** para conectar tus lecturas con tu escritura en LaTeX:

- **Búsqueda tolerante:** Filtra por autor, título, año, clave, etiqueta, texto subrayado o nota (sin distinguir acentos ni mayúsculas).
- **Indicador de sincronización:**
  - `✓` indica que la obra ya está registrada en `referencias.bib` del proyecto activo.
  - `⚠` indica que falta sincronizar el proyecto antes de compilar.
- **Citas en línea:** Selecciona una o varias fuentes (usa `Ctrl+Clic` o `Shift+Clic` para citas múltiples), elige el formato (**Paréntesis**, **Narrativa** o **Simple**) y pulsa **Insertar cita** (o haz doble clic). Lumen adapta el comando automáticamente a `\citep`/`\citet` (`bibtex`) o `\parencite`/`\textcite` (`biber`).
- **Bloques de cita (`quote`):** Selecciona un subrayado o nota y pulsa **Insertar bloque** (o haz doble clic en la anotación). Lumen limpia los saltos de línea del PDF, preserva las fórmulas matemáticas (`$...$`), añade la página correspondiente e incluye tu nota personal como comentario `% Nota: ...`.
- **Portapapeles:** Los botones **Copiar cita** y **Copiar bloque** te permiten llevar el código LaTeX a cualquier editor externo.

---

## 6. IDE Cuantitativo y Exportación (`ui/quant_ide.py`)

Accede desde el botón **IDE** (`Ctrl+Shift+I`). Esta ventana se sincroniza automáticamente con el proyecto activo abierto en **Proyectos**.

### 6.1. Ejecución de scripts y SymPy
- Escribe scripts de Python en el editor y ejecútalos en subproceso aislado para ver la salida en la pestaña **Consola** (con límite de 20 s y cancelación).
- Usa la pestaña **Simbólico (SymPy)** para calcular derivadas/gradientes, Lagrangianos (CPO), matrices Hessianas, resolución de ecuaciones, integrales, simplificaciones y series de Taylor con salida en LaTeX lista para insertar.

### 6.2. Exportar gráficas vectoriales a `figuras/`
1. Genera una gráfica con `matplotlib` (o usando `lumen_plot(fig)`). Lumen genera automáticamente un archivo **`.pdf` vectorial acompañante** junto al `.png` de vista previa.
2. Ve a la pestaña de gráficas y pulsa **Enviar al proyecto…**.
3. En el diálogo de exportación, define el nombre, formato (`.pdf` vectorial recomendado o `.png`), *caption*, *label*, ancho, ubicación (`htbp`, `H`, etc.) y fuente.
4. Al confirmar:
   - La imagen se guarda en `figuras/<nombre>.<ext>` (protegiendo contra sobrescrituras con sufijos `_2`, `_3`, etc.).
   - Se inserta el bloque `\begin{figure}...\end{figure}` en el Editor LaTeX.
   - El árbol de archivos en **Proyectos** se actualiza automáticamente.

### 6.3. Exportar tablas a `tablas/`
1. Selecciona texto en la **Consola** (CSV, TSV, `;` o la salida de `df.to_latex()` / `statsmodels`) o deja que Lumen tome la salida completa.
2. Pulsa **Tabla → proyecto…**.
3. Configura el nombre, *caption*, *label*, fuente y opciones de formato (`booktabs`, encabezado en la primera fila, tamaño de letra).
4. Al confirmar, Lumen guarda el archivo en `tablas/<nombre>.tex`, inserta `\input{tablas/<nombre>.tex}` en el Editor LaTeX y actualiza el árbol de archivos de **Proyectos**.

---

## 7. Panel de Macros TikZ para Economía (`ui/tikz_panel.py`)

El módulo `econ_tikz_macros.py` (lógica pura sin dependencias de Qt) junto con `ui/tikz_panel.py` permite diseñar, previsualizar y compilar diagramas económicos en TikZ/pgfplots sin depender de `groupplots` ni de `gnuplot`.

### 7.1. Catálogo de macros disponibles
- **Funciones 2D y 3D:** `Cobb-Douglas`, `CES`, cuadrática y función personalizada. Permiten elegir esquema de notación (`U(x, y)`, `Y(K, L)`, `π(q₁, q₂)` o personalizado), agregar términos extra no homogéneos y definir variables exógenas (*ceteris paribus*) evaluadas y derivadas de forma segura mediante AST.
- **Producción y equilibrio general (2D):**
  - **Caja de Edgeworth (Producción)** (`edgeworth_produccion_2d`): curva de contrato exacta ($\text{TMST}^X = \text{TMST}^Y$), isocuantas, lente paretiana opcional y tangentes `TMST`.
  - **FPP (Frontera de Posibilidades)** (`fpp_2d`): frontera derivada de la curva de contrato, proyección radial, pendiente `TMT`, FPP de referencia opcional y eficiencia radial.
  - **Caja de Edgeworth + FPP (Lumen)** (`edgeworth_fpp_2d`): ambos diagramas acoplados lado a lado en dos ejes independientes (`\begin{axis}[...]`).

### 7.2. Paletas Lumen editables
Al seleccionar cualquiera de las tres macros de Edgeworth/FPP se activa el bloque **Paleta Lumen (editable)**:
- **Selector de tema:** `Claro (papel blanco)` (`claro`), `Sepia (papel cálido)` (`sepia`, alias `papel`) y `Noche (fondo oscuro)` (`noche`). El tema elegido se conserva al cambiar entre estas tres macros.
- **Edición por token:** los 11 colores (`sector_x`, `sector_y`, `contract`, `lens`, `accent`, `efficient`, `bg`, `surface`, `border`, `text`, `muted`) pueden ajustarse con un selector visual y se marcan con `*` cuando han sido modificados; todos se exportan como `\definecolor{...}{HTML}{...}` dentro del código TikZ.
- **Usar tema de Lumen:** detecta la luminancia del tema activo de la aplicación y sincroniza la paleta del diagrama.
- **Restablecer:** vuelve a los colores por defecto del tema seleccionado.

### 7.3. Banner analítico, vista previa y exportación
- **Banner superior:** en funciones 2D/3D muestra la ecuación numérica, la etiqueta de homogeneidad y ambas derivadas parciales; en macros Edgeworth/FPP muestra la asignación $A$, el punto eficiente $E$, la eficiencia radial, $\text{TMST}^X$, $\text{TMST}^Y$ y $\text{TMT}(E)$.
- **Bloque analítico opcional (`align*`):** debajo de `\end{tikzpicture}` puedes añadir las dos derivadas parciales (o el resumen numérico de `TMST`, `TMT` y eficiencia radial en Edgeworth/FPP). El botón **Copiar LaTeX** copia ese bloque cuando está activo o cuando la macro no tiene `formula_num_latex`.
- **Pestañas de salida:**
  - **Código TikZ / LaTeX:** código generado con botones **Copiar código** e **Insertar en editor** (emite la señal `insert_requested` y copia al portapapeles; si aún falta el bloque `align*`, puede preguntar antes de insertar).
  - **Vista previa rápida:** renderizado instantáneo con **Matplotlib** (superficies 3D, contornos/gradiente/restricción presupuestaria en 2D, o Edgeworth, FPP y vista acoplada con la paleta Lumen activa).
  - **TeX compilado:** compila en segundo plano con `-no-shell-escape`, `-interaction=nonstopmode`, `-halt-on-error` y tiempo límite de 20 s, guardando resultados en caché por hash. Muestra el PDF renderizado con `PyMuPDF` o SVG con `dvisvgm` (cuando se compila con `xelatex` y no está presente `PyMuPDF`).

*(Acceso: abre el botón **IDE** en la barra superior y entra a la pestaña **Macros TikZ**, o usa directamente `Ctrl+Shift+K`.)*

---

## 8. Pruebas Automatizadas

Lumen incluye pruebas unitarias puras (sin depender de Qt ni PyMuPDF) para validar la gestión de proyectos, citas, exportación de recursos, núcleo y macros TikZ/Edgeworth/FPP.

Con `pytest`:
```bash
python3 -m pytest -v test
```

En **Arch Linux**, si prefieres instalar `pytest` desde los repositorios del sistema:
```bash
sudo pacman -S python-pytest
python3 -m pytest -v test/test_econ_tikz.py
```

Si prefieres ejecutar las suites basadas en la biblioteca estándar sin instalar `pytest`:
```bash
python3 -m unittest -v test/test_proyectos.py test/test_citas.py test/test_export_proyecto.py
```

---

## 9. Flujo de Trabajo Recomendado con Git/GitHub

Cada proyecto de tesis o artículo creado con Lumen es una carpeta independiente con archivos de texto plano (`.tex`, `.bib`, `lumen_project.json`), ideal para control de versiones. Para mantener limpio el repositorio de **Lumen** (código fuente):
- Mantén `.gitignore` actualizado para excluir `.venv/`, `__pycache__/`, `*.db`, `*.bak`, `covers/` y temporales de compilación LaTeX (`*.aux`, `*.log`, `*.bbl`, `*.synctex.gz`, etc.).
- Revisa `git status` antes de confirmar para evitar subir copias duplicadas de archivos de prueba.
- Usa ramas por funcionalidad (ej. `feat/thesis-studio`, `feat/tikz-panel`), realiza commits descriptivos y verifica que CI pase antes de etiquetar un release.

<!-- lumen-doc-v0.2.0-beta.2 -->
## Exportar la biblioteca y respaldar tus datos

Puedes respaldar tu biblioteca local en cualquier momento desde **Exportar biblioteca…** (menú **Herramientas** / **Archivo** o barra de herramientas) o pulsando **`Ctrl+Shift+E`**.

1. **Elige el modo de exportación:**
   - **Exportación ligera (carpeta):** guarda solo metadatos, marcadores, subrayados, notas y citas en una subcarpeta `lumen_export_YYYYMMDD_HHMMSS/`.
   - **Respaldo completo portable (`.zip`):** empaqueta además los documentos originales (deduplicados por SHA-256), las portadas personalizadas opcionales y, si lo marcas, una copia consistente de `library.db`.
2. **Selecciona los formatos:** `JSON` (`library.json`), `CSV` (`library.csv`), `Markdown` (`notes/*.md`) y/o `BibTeX` (`references.bib`).
3. **Opciones adicionales (solo `.zip`):** incluir portadas personalizadas, incluir copia de `library.db` (SQLite) y verificar integridad SHA-256.
4. **Pulsa Exportar… y elige destino:** la operación corre en segundo plano. Si pulsas **Cancelar** durante un respaldo `.zip`, la tarea se detiene, el diálogo se cierra y se elimina el archivo `.zip` parcial.
5. **Revisa el resumen final:** muestra el total de libros, subrayados/notas, marcadores, colecciones y cualquier aviso por archivos faltantes, portadas faltantes o discrepancias de SHA-256.
