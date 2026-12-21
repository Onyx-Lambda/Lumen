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
python Lumen.py
```
### Windows
```bash
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python Lumen.py
```
# Dependencias opcionales para Lumen Quant IDE (ui/quant_ide.py)
sympy>=1.12
numpy>=1.26
matplotlib>=3.8
scipy>=1.11
pandas>=2.1
statsmodels>=0.14
