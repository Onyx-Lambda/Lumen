# Lumen

**Menos pestañas abiertas, más foco.**

Lumen es una aplicación de escritorio **para Linux** pensada como un estudio personal de lectura y trabajo académico. Reúne en una sola ventana tu biblioteca local, lectura atenta con notas y fórmulas, edición de archivos LaTeX y Markdown con vista previa lado a lado, un IDE cuantitativo en Python, gestión de referencias BibTeX, OCR para PDFs escaneados y un modo de presentación.

![Estado: Beta pública](https://img.shields.io/badge/estado-beta_p%C3%BAblica-6E1423)
![Plataforma: Linux](https://img.shields.io/badge/plataforma-Linux-181A1D)
![Python 3](https://img.shields.io/badge/Python-3.x-2E3238)
![UI: PySide6](https://img.shields.io/badge/UI-PySide6-2E3238)
![Licencia: Por definir](https://img.shields.io/badge/licencia-por_definir-57534E)

> **Página del proyecto:** https://arturo-trejo.github.io/Lumen/  
> **Descargas:** [Último Release en GitHub](https://github.com/Arturo-Trejo/Lumen/releases/latest)

---

## Capturas

![Biblioteca principal de Lumen](docs/ss/Main_page.png)

| Lector | Editor LaTeX y Markdown |
| :---: | :---: |
| ![Lector de documentos](docs/ss/lector.png) | ![Lumen Editor](docs/ss/editor%20de%20latex.png) |

| Modo presentación | Metadatos, BibTeX y pendientes |
| :---: | :---: |
| ![Modo presentación](docs/ss/presentaci%C3%B3n.png) | ![Ficha del documento](docs/ss/document%20menu.png) |

---

## Qué incluye

- **Biblioteca local en SQLite (escalable a 1,000+ documentos):** indexa archivos `PDF`, `EPUB`, `MOBI`, `FB2`, `XPS`, `CBZ`, `TXT` y documentos `.tex`. Utiliza una vista virtualizada (`QListView` + `QAbstractListModel`) con carga diferida de portadas y caché LRU acotada para mantener el arranque y el desplazamiento fluidos. Incluye:
  - Vista híbrida con selector **Tarjetas / Portadas** y tarjeta rápida para agregar archivos o carpetas.
  - Barra lateral colapsable con **Categorías** (y subcarpetas), **Materias**, **Semestres**, **Etiquetas** y **Pendientes de tarea** con control de vencimiento.
  - Chips de filtro por tipo (`Todos`, `PDF`, `.tex`, `Pendientes`, `Libros`, `Otros`), ordenación (`Recientes`, `Título`, `Autor`, `Añadidos`), búsqueda instantánea y búsqueda de texto dentro de la biblioteca.
  - Reubicación de archivos movidos con verificación de contenido mediante `SHA-256`.
- **Navegación unificada:** barra superior para moverse entre **Lector y notas**, **Editor LaTeX**, **IDE**, **Biblioteca** y **Presentación**.
- **Lector de escritorio:** desplazamiento continuo, vista de doble página, panel lateral (índice, marcadores, búsqueda interna y anotaciones), temas de interfaz/lectura (`Noche`, `Día` y soporte `Sepia`), marcadores, subrayados y notas con renderizado de fórmulas.
- **Lumen Editor (LaTeX y Markdown):** ventana independiente con vista previa `PDF` o `MD` lado a lado, compilación con `F5`, opción de `Auto-compilar`, selector de motor LaTeX (`Automático`, `pdflatex`, `xelatex`) y barra de estado (`UTF-8`, `LF`, conteo de palabras y caracteres).
- **IDE cuantitativo (Python):** ventana independiente orientada a matemáticas y economía (`ui/quant_ide.py`), con editor de código con numeración de líneas y resaltado de sintaxis, ejecución en hilo separado con límite de tiempo, cálculo simbólico con **SymPy**, gráficas con **Matplotlib** (backend `Agg`), plantillas predefinidas de economía y envío de resultados en LaTeX hacia el editor.
- **Metadatos y citas BibTeX:** detección automática de ISBN/DOI, búsqueda en línea, portada personalizada, exportación e importación de archivos `.bib` y copia rápida de citas BibTeX.
- **OCR en segundo plano:** reconocimiento de texto con `tesseract-ocr` para buscar y subrayar documentos escaneados sin congelar la interfaz.
- **Modo presentación:** barra flotante con navegación entre diapositivas, puntero láser, lápiz, resaltador, borrador, selector de color, deshacer/limpiar, pantalla negra o blanca, exportación a `PNG` y cronómetro.

---

## Atajos principales

| Contexto | Atajo | Acción |
| :--- | :---: | :--- |
| Ventana principal | `F5` | Iniciar modo presentación del documento actual |
| Ventana principal | `Ctrl+Shift+E` | Abrir **Lumen Editor** (texto / LaTeX / Markdown) |
| Ventana principal | `Ctrl+Shift+I` | Abrir **IDE cuantitativo** |
| Biblioteca | `T` | Cambiar tema |
| Lumen Editor | `F5` | Compilar documento |

---

## Requisitos e instalación (Linux)

### Dependencias principales

- Python 3
- `PySide6`
- `PyMuPDF` (`pymupdf`)

### Dependencias opcionales

- **IDE cuantitativo (`requirements-quant.txt`):** paquetes para cálculo simbólico y gráficas (incluye `SymPy` y `Matplotlib`).
- **`matplotlib`:** renderizado de fórmulas sin instalar LaTeX.
- **TeX Live:** compilación de documentos `.tex` y fórmulas con macros o entornos (`pdflatex`, `xelatex`).
- **`tesseract-ocr`:** OCR para PDFs escaneados (`tesseract-ocr-spa` y `tesseract-ocr-eng` recomendados).

### 1. Instalar herramientas del sistema (Debian/Ubuntu)

```bash
sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng texlive-latex-recommended
```

### 2. Clonar e instalar dependencias en un entorno virtual

```bash
git clone [https://github.com/Arturo-Trejo/Lumen.git](https://github.com/Arturo-Trejo/Lumen.git)
cd Lumen
python3 -m venv .venv
source .venv/bin/activate
pip install PySide6 pymupdf
# Opcional — IDE cuantitativo (y renderizado de fórmulas sin LaTeX):
pip install -r requirements-quant.txt
```

*(Si ya tienes `PySide6` o `pymupdf` instalados a nivel de sistema, puedes crear el entorno con `python3 -m venv --system-site-packages .venv`.)*

---

## Uso

```bash
python3 Lumen.py
```

También puedes pasar uno o varios archivos al arrancar o ajustar el tamaño base de fuente mediante la variable de entorno `LUMEN_FONT_PX`:

```bash
python3 Lumen.py ruta/al/documento.pdf
LUMEN_FONT_PX=15 python3 Lumen.py
```

---

## Pruebas

Los módulos puros (sin dependencia de Qt ni PyMuPDF) se prueban con `pytest`:

```bash
pytest test/test_lumen_core.py
```

---

## Estructura del proyecto

```text
Lumen/
├── Lumen.py                 # Punto de entrada de la aplicación
├── annotations.py           # Gestión de anotaciones
├── config.py                # Constantes y extensiones soportadas
├── covers.py                # Generación y caché de portadas
├── icon_loader.py           # Carga de iconos de marca
├── latex.py                 # Utilidades y compilación LaTeX
├── lumen_core.py            # Lógica pura (DOI, BibTeX, fórmulas, utilidades)
├── ocr.py                   # Integración con Tesseract OCR
├── paths.py                 # Rutas de datos locales
├── reportes.py              # Generación pura de reportes/reseñas/fichas en LaTeX (sin Qt)
├── store.py                 # Persistencia SQLite y hashing SHA-256
├── theme.py                 # Temas, paletas, QSS e iconos SVG
├── workers.py               # Tareas en segundo plano
├── requirements-quant.txt   # Dependencias opcionales del IDE cuantitativo
├── ui/
│   ├── main_window.py       # Ventana principal y barra superior de navegación
│   ├── library.py           # Biblioteca virtualizada (QListView + carga diferida)
│   ├── card_delegate.py     # Pintado de tarjetas horizontales (vista Tarjetas)
│   ├── page_view.py         # Visor de páginas del lector
│   ├── dialogs.py           # Diálogos, ficha del documento y ajustes
│   ├── editor.py            # Lumen Editor (LaTeX y Markdown)
│   ├── latex_tools.py       # Herramientas auxiliares de LaTeX
│   ├── presentation.py      # Modo presentación
│   └── quant_ide.py         # IDE cuantitativo en Python
├── test/
│   └── test_lumen_core.py   # Pruebas unitarias de lumen_core
├── assets/                  # Recursos gráficos de escritorio
└── Web Page/Lumen.html      # Página estática del proyecto
```

> **Nota:** `reportes.py` ya está disponible como módulo independiente (plantillas `reporte`, `resena` y `ficha` en LaTeX), pendiente de integrarse en la interfaz gráfica.

---

## Licencia

Por definir. Añade un archivo `LICENSE` en la raíz del repositorio antes de publicar la versión estable.
