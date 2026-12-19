# Lumen

Lector académico personal de PDF con notas, anotaciones, búsqueda y metadatos en línea (CrossRef, Google Books, OpenLibrary).

## Requisitos
- Python 3.10 o superior
- (Opcional) **Tesseract OCR** con paquetes de idioma (p. ej. `spa` y `eng`) para aplicar OCR a PDFs escaneados.
- (Opcional) Una distribución **LaTeX** (TeX Live, MiKTeX o MacTeX) si quieres compilar fórmulas con motor TeX externo; si no está instalada, se usa `matplotlib`.

## Instalación y ejecución

### Linux / macOS
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python Lumen_A1.py
```
### Windows
```bash
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python Lumen_A1.py
```
