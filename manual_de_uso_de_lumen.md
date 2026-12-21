# Manual de Uso de Lumen

**Lumen** es un entorno integrado para lectura académica, gestión de bibliografía, escritura en LaTeX y cómputo cuantitativo/simbólico. Este manual describe cómo instalar, configurar y utilizar cada uno de los módulos de la aplicación.

---

## 1. Requisitos e Instalación

### Requisitos del sistema
* **Python 3.10+** (con `PySide6`, `PyMuPDF` y dependencias listadas en `requirements.txt`).
* **Distribución de LaTeX** (TeX Live, MikTeX o MacTeX) con soporte para `pdflatex`, `xelatex` o `lualatex`, además de `bibtex` / `biber`.
* *(Opcional)* **Matplotlib**, **SymPy**, **NumPy** y **Pandas** para aprovechar al máximo el IDE Cuantitativo.

### Instalación rápida
```bash
git clone git@github.com:Arturo-Trejo/Lumen.git
cd Lumen
python -m venv .venv
source .venv/bin/activate  # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
python Lumen.py
```

---

## 2. Navegación Principal

En la barra superior de Lumen encontrarás las secciones principales del entorno:

* **Biblioteca:** Organiza tus PDFs por colecciones, materias, semestres y etiquetas.
* **Lector y notas:** Visualiza documentos PDF, realiza subrayados, añade notas y consulta metadatos.
* **Editor LaTeX:** Editor de texto con resaltado de sintaxis, vista previa y compilación integrada.
* **Proyectos (Thesis Studio):** Asistente para crear tesis, artículos y reportes rápidos, gestionar secciones y sincronizar `referencias.bib`.
* **IDE (Quant IDE):** Entorno Python/SymPy para cálculos simbólicos, gráficas vectoriales y exportación directa de figuras y tablas al proyecto activo.
* **Presentación:** Modo de visualización de diapositivas para el PDF activo.

*(Tip: Puedes alternar entre los temas **Día** y **Noche** desde la barra de herramientas; los cambios se sincronizan automáticamente con el Editor LaTeX y el Quant IDE.)*

---

## 3. Gestión de Biblioteca y Lector

1. **Importar documentos:** Añade archivos PDF a tu biblioteca y completa sus metadatos (título, autor, año, materia, semestre y etiquetas).
2. **Anotaciones:** Mientras lees en la pestaña **Lector y notas**, puedes subrayar fragmentos de texto y asociar notas personales.
3. **Búsqueda global:** Todas las anotaciones y metadatos se almacenan en la base de datos local SQLite, lo que permite buscarlos más adelante desde el panel de citas.

---

## 4. Proyectos de Escritura (`Thesis Studio`)

Accede desde el botón **Proyectos** en la barra de navegación.

### 4.1. Crear y administrar un proyecto
1. Haz clic en **Nuevo proyecto…** para elegir una plantilla (Tesis, Artículo IEEE/APA, etc.), motor de compilación (`pdflatex`/`xelatex`/`lualatex`) y gestor bibliográfico (`bibtex`/`biber`).
2. Lumen generará automáticamente la estructura de carpetas:
   * `main.tex`
   * `referencias.bib`
   * `secciones/`
   * `figuras/`
   * `tablas/`
   * `reportes/`
   * `lumen_project.json` (manifiesto del proyecto)
3. Usa **Nueva sección…** para agregar capítulos o apartados que se enlazan automáticamente en `main.tex`.
4. Pulsa **Sincronizar referencias.bib** para exportar las claves bibliográficas congeladas de las fuentes asociadas al proyecto.

### 4.2. Reportes rápidos
En la pestaña **Reportes rápidos** puedes generar plantillas `.tex` preconfiguradas en la carpeta `reportes/` y abrirlas inmediatamente en el **Editor LaTeX** con el botón **Abrir en Editor**.

---

## 5. Fuentes y Citas (`ui/sources_panel.py`)

Dentro de **Proyectos**, abre la pestaña **Fuentes y citas** para conectar tus lecturas con tu escritura en LaTeX:

* **Búsqueda tolerante:** Filtra por autor, título, año, clave, etiqueta, texto subrayado o nota (sin distinguir acentos ni mayúsculas).
* **Indicador de sincronización:**
  * `✓` indica que la obra ya está registrada en `referencias.bib` del proyecto activo.
  * `⚠` indica que falta sincronizar el proyecto antes de compilar.
* **Citas en línea:** Selecciona una o varias fuentes (usa `Ctrl+Clic` o `Shift+Clic` para citas múltiples), elige el formato (**Paréntesis**, **Narrativa** o **Simple**) y pulsa **Insertar cita** (o haz doble clic). Lumen adapta el comando automáticamente a `\citep`/`\citet` (`bibtex`) o `\parencite`/`\textcite` (`biber`).
* **Bloques de cita (`quote`):** Selecciona un subrayado o nota y pulsa **Insertar bloque** (o haz doble clic en la anotación). Lumen limpia los saltos de línea del PDF, preserva las fórmulas matemáticas (`$...$`), añade la página correspondiente e incluye tu nota personal como comentario `% Nota: ...`.
* **Portapapeles:** Los botones **Copiar cita** y **Copiar bloque** te permiten llevar el código LaTeX a cualquier editor externo.

---

## 6. IDE Cuantitativo y Exportación (`ui/quant_ide.py`)

Accede desde el botón **IDE**. Esta ventana se sincroniza automáticamente con el proyecto activo abierto en **Proyectos**.

### 6.1. Ejecución de scripts y SymPy
* Escribe scripts de Python en el editor y ejecútalos para ver la salida en la pestaña **Consola**.
* Usa la pestaña **Simbólico (SymPy)** para calcular derivadas/gradientes, Lagrangianos (CPO) y matrices Hessianas con salida en LaTeX lista para insertar.

### 6.2. Exportar gráficas vectoriales a `figuras/`
1. Genera una gráfica con `matplotlib` (o usando `lumen_plot(fig)`). Lumen genera automáticamente un archivo **`.pdf` vectorial acompañante** junto al `.png` de vista previa.
2. Ve a la pestaña de gráficas y pulsa **Enviar al proyecto…**.
3. En el diálogo de exportación, define el nombre, formato (`.pdf` vectorial recomendado o `.png`), *caption*, *label*, ancho, ubicación (`htbp`, `H`, etc.) y fuente.
4. Al confirmar:
   * La imagen se guarda en `figuras/<nombre>.<ext>` (protegiendo contra sobrescrituras con sufijos `_2`, `_3`, etc.).
   * Se inserta el bloque `\begin{figure}...\end{figure}` en el Editor LaTeX.
   * El árbol de archivos en **Proyectos** se actualiza automáticamente.

### 6.3. Exportar tablas a `tablas/`
1. Selecciona texto en la **Consola** (CSV, TSV, `;` o la salida de `df.to_latex()` / `statsmodels`) o deja que Lumen tome la salida completa.
2. Pulsa **Tabla → proyecto…**.
3. Configura el nombre, *caption*, *label*, fuente y opciones de formato (`booktabs`, encabezado en la primera fila, tamaño de letra).
4. Al confirmar, Lumen guarda el archivo en `tablas/<nombre>.tex`, inserta `\input{tablas/<nombre>.tex}` en el Editor LaTeX y actualiza el árbol de archivos de **Proyectos**.

---

## 7. Pruebas Automatizadas

Lumen incluye pruebas unitarias puras (sin depender de la interfaz gráfica) para validar la gestión de proyectos, el formateo de citas y la exportación de recursos LaTeX.

Para ejecutarlas:
```bash
python -m unittest -v test/test_proyectos.py test/test_citas.py test/test_export_proyecto.py
```

---

## 8. Flujo de Trabajo Recomendado con Git/GitHub

Cada proyecto de tesis o artículo creado con Lumen es una carpeta independiente con archivos de texto plano (`.tex`, `.bib`, `lumen_project.json`), ideal para control de versiones. Para mantener limpio tu repositorio de **Lumen** (código fuente):
* Asegúrate de mantener `.gitignore` actualizado para excluir `.venv/`, `__pycache__/`, `*.db`, `covers/`, y temporales de compilación LaTeX (`*.aux`, `*.log`, `*.bbl`, `*.synctex.gz`, etc.).
* Usa ramas por funcionalidad (ej. `feat/thesis-studio`) y realiza commits descriptivos antes de hacer `git push`.
