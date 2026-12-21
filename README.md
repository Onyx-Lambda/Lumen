# Lumen

**Menos pestañas abiertas, más foco.**

Lumen es una aplicación de escritorio **para Linux** pensada como un estudio personal de lectura y trabajo académico. Reúne tu biblioteca local, lectura atenta con notas y fórmulas, edición de archivos LaTeX y Markdown con vista previa lado a lado, referencias BibTeX, OCR para PDFs escaneados y un modo de presentación en una sola ventana.

![Estado: Beta pública](https://img.shields.io/badge/estado-beta_p%C3%BAblica-6E1423)
![Plataforma: Linux](https://img.shields.io/badge/plataforma-Linux-181A1D)
![Python 3](https://img.shields.io/badge/Python-3.x-2E3238)
![UI: PySide6](https://img.shields.io/badge/UI-PySide6-2E3238)
![Licencia](https://img.shields.io/badge/licencia-[por_definir]-57534E)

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

- **Biblioteca local en SQLite:** indexa archivos `PDF`, `EPUB`, `MOBI`, `FB2`, `XPS`, `CBZ`, `TXT` y documentos `.tex`. Permite filtrar por formato, categorías, materias, semestres, etiquetas y tareas pendientes con fecha límite.
- **Lector de escritorio:** desplazamiento continuo, vista de doble página, panel lateral (índice, marcadores, búsqueda interna y anotaciones), modo de lectura papel Día, marcadores, subrayados y notas con soporte de fórmulas.
- **Lumen Editor (LaTeX y Markdown):** editor con vista previa `PDF` o `MD` lado a lado, compilación con `F5`, opción de `Auto-compilar`, selector de motor LaTeX (`Automático`, `pdflatex`, `xelatex` [añadir otros motores si tu build actual ya los soporta]) y barra de estado (`UTF-8`, `LF`, conteo de palabras y caracteres).
- **Metadatos y citas BibTeX:** detección automática de ISBN/DOI, búsqueda en línea, cambio de portada y generación o copia rápida de entradas `.bib`.
- **OCR en segundo plano:** reconocimiento de texto con `tesseract-ocr` para buscar y subrayar documentos escaneados sin congelar la interfaz.
- **Modo presentación:** barra flotante con navegación entre diapositivas, puntero láser, lápiz, resaltador, borrador, selector de color, deshacer/limpiar, pantalla negra o blanca, exportación a `PNG` y cronómetro.

---

## Requisitos e instalación (Linux)

### Dependencias principales

- Python 3
- `PySide6`
- `PyMuPDF`

### Dependencias opcionales

- **`matplotlib`:** renderizado de fórmulas sin instalar LaTeX.
- **TeX Live:** compilación de documentos `.tex` y fórmulas con macros/entornos (`pdflatex`, `xelatex`).
- **`tesseract-ocr`:** OCR para PDFs escaneados (`tesseract-ocr-spa` y `tesseract-ocr-eng` recomendados).

En Debian/Ubuntu:

```bash
sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng texlive-latex-recommended
