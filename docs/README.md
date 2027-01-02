# ArfeX

**Menos pestañas abiertas, más foco.**

Estudio personal de escritorio para Linux y Windows: biblioteca local, lector con notas y fórmulas, proyectos LaTeX/BibTeX, IDE cuantitativo en Python y R, macros TikZ para economía y paquetes portables .arfexpkg.

- **Sitio web:** <https://onyx-lambda.github.io/ArfeX/>
- **Última versión:** [v0.2.10 en GitHub Releases](https://github.com/Onyx-Lambda/ArfeX/releases/latest) (Linux `.tar.gz` y Windows `.zip`, con su archivo `.sha256`)
- **Contacto:** [onyxlambda@proton.me](mailto:onyxlambda@proton.me)
- **Licencia:** [GNU AGPL-3.0](../LICENSE) · Copyright © 2026 Onyx Lambda

<p align="center">
  <img src="ss/main_page.png" alt="Ventana principal de ArfeX con la biblioteca de documentos" width="900">
</p>

---

## Qué es

ArfeX es una aplicación de escritorio de código abierto (Python, PySide6, PyMuPDF, SymPy, Matplotlib y soporte opcional para R/Rscript) para **leer, organizar y estudiar libros y documentos académicos en tu propio equipo**. Todo permanece en local: sin cuentas, sin nube obligatoria, sin anuncios y sin funciones bloqueadas. Funciona en **Linux y Windows**; los binarios se compilan automáticamente con GitHub Actions.

## Galería

| Lector y presentación | |
| :---: | :---: |
| ![Lector de PDF](ss/lector_de_pdf.png) | ![Menú del lector PDF](ss/menu_de_pdf.png) |
| ![Modo presentación](ss/modo_de_presentacion.png) | ![Ajustes](ss/ajustes.png) |

<details>
<summary>Más capturas</summary>

| Galería | |
| :---: | :---: |
| ![Entorno y motores](ss/entorno_y_motores.png) | ![Configuración de entorno y motores](ss/entorno_y_motores_conf.png) |
| ![Exportar](ss/exportar.png) | ![Proyectos](ss/proyectos_main.png) |
| ![Proyectos: fuentes y citas](ss/proyectos_fuentesycitas.png) | ![Proyectos: reportes](ss/proyectos_reportes.png) |
| ![IDE Python: consola](ss/ide_python_consola.png) | ![IDE Python: cálculo simbólico](ss/ide_python_simbolico.png) |
| ![IDE Python: macros TikZ](ss/ide_python_macros.png) | ![IDE Python: macros TikZ 2](ss/ide_python_macrostikz2.png) |
| ![IDE Python: lista de macros](ss/ide_python_lista_macros.png) | ![IDE R: gráficas](ss/ide_r_graficas.png) |
| ![IDE R: macros](ss/ide_r_macrosr.png) | ![IDE R: lista de macros](ss/ide_r_listamacrosr.png) |

</details>

## Funcionalidades

**Lectura**
- Formatos: **PDF, EPUB, MOBI, FB2, XPS, CBZ, TXT y `.tex`**.
- Desplazamiento continuo, vista doble, zoom y ajuste, tamaño de fuente en formatos de texto reflujo, pantalla completa, marcadores, índice (TOC) e historial Atrás/Adelante.
- Temas **Noche** (predeterminado) y **Día**.

**Biblioteca local (SQLite)**
- Categorías y subcarpetas, materias, semestres, etiquetas, tareas y **pendientes proactivos** con fecha límite (vista dedicada, orden por vencimiento y banner descartable), arrastrar y soltar y detección de duplicados.
- **Paleta rápida (`Ctrl+K`)** para buscar libros y lanzar acciones, navegación, filtros, temas y exportaciones (insensible a acentos).
- Búsqueda global indexada con **FTS5** en paralelo (configurable con `ARFEX_INDEX_WORKERS`, rango `1–16`), **sincronización incremental** de carpetas vigiladas, **diagnóstico de salud de PDFs** y **OCR** con Tesseract para PDFs escaneados.
- **Respaldo local y paquetes portables `.arfexpkg`** en segundo plano (colecciones o biblioteca completa, deduplicación por `SHA-256` y exportación opcional a `.bib`/`.csv`).

**Metadatos y citas**
- Detección de ISBN/DOI, consulta en CrossRef, Google Books y OpenLibrary, portadas manuales y generación/exportación **BibTeX (`.bib`)**.

**Anotaciones**
- Resaltado en 5 colores, subrayado, tachado y dibujo libre, con soporte LaTeX (`$...$` y `$$...$$`) en las notas.
- Exportación a **Markdown, JSON, CSV** y **PDF anotado**; importación de respaldos **JSON**.
- Modo de estudio/repaso de anotaciones.

**Escritura y tesis**
- Editor LaTeX/Markdown integrado con vista previa PDF/MD, resaltado de sintaxis derivado del tema activo, conversión de texto/PDF a `.tex`, proyectos BibTeX/Biber y diagnósticos clicables de errores/avisos en español (`-file-line-error` en `TexLogPanel`).
- Selector de motor: `auto`, `pdflatex`, `xelatex`, `lualatex`, `latexmk` y `tectonic`.
- Modo presentación (pantalla completa, láser, lápiz, resaltador y cronómetro).

**Cómputo cuantitativo**
- **IDE cuantitativo en Python y R (`Rscript`)** con SymPy, Matplotlib, carga de datos **CSV/TSV**, **10 plantillas R** y plantillas Python (OLS, IV/2SLS, Panel FE, DiD, IS-LM, ARIMA y lagrangianos), además del panel de **Macros R** (OLS, GLM, RLM, descriptivos, correlaciones y gráficas).
- **16 macros TikZ / PGFPlots para economía**: 2D, 3D, **Caja de Edgeworth + FPP**, **Leontief**, **cuasilineal**, **Cournot/Stackelberg**, **curva de Phillips** y **Slutsky/Hicks**, con vista previa en Matplotlib y código TikZ autocontenido alineado con la paleta oficial de ArfeX.

---

## Para usuarios

### Descarga

1. Abre la [última release](https://github.com/Onyx-Lambda/ArfeX/releases/latest) (v0.2.10).
2. Descarga el paquete de tu sistema **y su archivo `.sha256`**:
   - **Linux:** `ArfeX-<versión>-linux-x86_64.tar.gz`
   - **Windows:** `ArfeX-<versión>-windows-x86_64.zip`
3. Verifica la integridad antes de ejecutarlo:

   ```bash
   # Linux
   sha256sum -c ArfeX-<versión>-linux-x86_64.tar.gz.sha256
   ```
   ```powershell
   # Windows (PowerShell): compara el resultado con el contenido del archivo .sha256
   Get-FileHash .\ArfeX-<versión>-windows-x86_64.zip -Algorithm SHA256
   ```
4. **Linux:** descomprime el `.tar.gz` y ejecuta el binario incluido.
   **Windows:** descomprime el **`.zip` completo** y abre `ArfeX.exe` desde esa carpeta. Si lo compartes con alguien, comparte el `.zip` completo, **no solo el `.exe` suelto**.

Tus datos (biblioteca SQLite, anotaciones y ajustes) se quedan en tu equipo.

### Asistente inicial en Windows: «Instalar perfil en Windows…»

En Windows, el asistente inicial muestra el botón **«Instalar perfil en Windows…»**. Detecta lo que falta y propone únicamente los pasos pendientes según el perfil que elijas:

| Perfil | Qué instala |
|---|---|
| **Base** | Nada adicional (el botón queda deshabilitado). |
| **Escritura** | TinyTeX, `biber`, Tesseract OCR y modelos rápidos de español e inglés. |
| **Cuantitativo** | TinyTeX, `uv`, un entorno virtual de Python aislado con los paquetes del IDE cuantitativo y R. |
| **Completo** | TinyTeX + `biber`, `uv` + entorno de Python, R y Tesseract OCR con idiomas. |

La ventana incluye casillas de selección, avisos de red y UAC, barra de progreso y registro en vivo; puedes detenerlo (termina el paso en curso) y, al cerrarla, se vuelve a detectar lo instalado.

**Notas de Windows**
- Sin `winget` (*Instalador de aplicación* de Microsoft Store), TinyTeX y `uv` se instalan igualmente; **R y Tesseract requieren** ese instalador o una instalación manual.
- R y Tesseract pueden pedir confirmación de administrador (UAC). Si Tesseract está en `C:\Program Files\Tesseract-OCR`, escribir idiomas (`.traineddata`) en `tessdata` también puede requerir permisos de administrador; el asistente avisa.
- Tras instalar R puede ser necesario **reiniciar ArfeX** para que tome el `PATH` actualizado.

### Dependencias opcionales

La lectura, la biblioteca, las anotaciones y la presentación funcionan sin nada más. Para compilar `.tex` necesitas una distribución LaTeX (TeX Live o TinyTeX), para OCR necesitas Tesseract, y para el IDE cuantitativo puedes instalar `requirements-quant.txt` (`sympy`, `matplotlib`, `statsmodels`, etc.) y opcionalmente `R` (`Rscript`).

---

## Para desarrolladores: ejecutar desde el código fuente

Requiere **Python 3.11+** (`>=3.11,<3.16`).

```bash
git clone https://github.com/Onyx-Lambda/ArfeX.git
cd ArfeX
```

```bash
# Linux
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
```powershell
# Windows (PowerShell)
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Arranque:

```bash
python3 ArfeX.py
```

**Dependencias opcionales** (Debian/Ubuntu):

```bash
sudo apt install tesseract-ocr tesseract-ocr-spa texlive-latex-recommended
# Opcional para el IDE cuantitativo:
pip install -r requirements-quant.txt
# Opcional para el motor R:
sudo apt install r-base
```

**Pruebas**

```bash
python3 -m pytest                              # Suite completa (incluye pruebas Qt si está PySide6)
python3 -m unittest discover -s test           # Pruebas puras con unittest
python3 -m pytest -q test/test_econ_tikz.py    # Macros TikZ/pgfplots
```

**Integración continua** (GitHub Actions)
- `ci.yml`: pruebas puras y pruebas Qt separadas en `main`, `feat/**` y pull requests.
- `release.yml`: ejecuta las pruebas y compila/empaqueta los binarios de Linux y Windows al subir un tag `v*` (o con `workflow_dispatch`).

---

## Contribuir

- **Reportar un fallo o proponer una mejora:** abre un [Issue](https://github.com/Onyx-Lambda/ArfeX/issues) indicando tu sistema (Linux o Windows), la versión y cómo reproducirlo.
- **Enviar un Pull Request:** crea una rama descriptiva (`feat/mi-mejora`, `fix/visor-pdf`), ejecuta las pruebas y explica qué resuelve y cómo probarlo.
- **Versiones y cambios:** el proyecto sigue [SemVer 2.0.0](../guides/VERSIONING.md) y registra los cambios en [`CHANGELOG.md`](../CHANGELOG.md) (formato *Keep a Changelog*).
- **Contacto:** [onyxlambda@proton.me](mailto:onyxlambda@proton.me)

---

## Licencia y terceros

ArfeX se distribuye bajo la **[GNU Affero General Public License v3.0](../LICENSE)** (AGPL-3.0), elegida por compatibilidad con **PyMuPDF** (doble licencia AGPL-3.0 / comercial). Si distribuyes binarios, debes poner a disposición de sus destinatarios el código fuente correspondiente.

- **PyMuPDF:** AGPL-3.0 o licencia comercial.
- **PySide6:** LGPLv3, enlazado dinámicamente.
- **Matplotlib:** licencia compatible con la AGPL-3.0.
- **Tipografías empaquetadas:** *Plus Jakarta Sans* y *Space Grotesk*, bajo la **SIL Open Font License 1.1** (ver `fonts/OFL-PlusJakartaSans.txt` y `fonts/OFL-SpaceGrotesk.txt`).

El resto de dependencias conservan sus licencias originales.

---

## Aviso de migración

Este repositorio se trasladó desde `Arturo-Trejo/Lumen` a `Onyx-Lambda/Lumen` **con el historial reescrito** y posteriormente pasó a llamarse **`Onyx-Lambda/ArfeX`**. Si tienes un clon anterior, lo más seguro es volver a clonar. Si prefieres conservarlo, actualiza el remoto y revisa que no queden ramas antiguas:

```bash
git remote set-url origin https://github.com/Onyx-Lambda/ArfeX.git
git fetch origin
```
