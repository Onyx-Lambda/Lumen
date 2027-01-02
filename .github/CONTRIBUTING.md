# Guía de contribución

Gracias por ayudar a mejorar ArfeX. Todo aporte —código, pruebas, reportes de errores, accesibilidad o documentación— es bienvenido.

## Cómo preparar el entorno

```bash
git clone https://github.com/Onyx-Lambda/ArfeX.git
cd ArfeX
python3 -m venv .venv
source .venv/bin/activate   # En Windows: .venv\Scripts\activate
pip install -r requirements.txt
# Opcional (IDE cuantitativo y linter):
pip install -r requirements-quant.txt ruff
```

## Pruebas antes de abrir un Pull Request

Ejecuta la suite local (biblioteca estándar o `pytest` si lo tienes instalado):

```bash
ruff check .
QT_QPA_PLATFORM=offscreen python3 -m pytest
# o solo con biblioteca estándar (pruebas puras sin Qt):
python3 -m unittest discover -s test
```

En CI se ejecutan `lint` (`ruff check .`), la suite en Ubuntu (Python 3.11–3.14), `windows-latest` y las pruebas Qt en modo `offscreen`.

Si modificas interfaz gráfica, incluye capturas breves en la descripción del PR (idealmente en los temas Noche, Día o Sepia cuando afecte contraste o iconos).

## Convenciones del repositorio

- **Ramas y commits:** crea una rama específica por cambio y describe qué problema resuelve.
- **Alcance:** los PRs pequeños y enfocados se revisan más rápido. Antes de proponer funciones nuevas ajenas al flujo principal de lectura, anotación, búsqueda o citas, abre un *issue* para evaluarlas con el **criterio de entrada al núcleo** en `ROADMAP.md`.
- **Versionado:** seguimos SemVer (`MAJOR.MINOR.PATCH[-prerelease]`, por ejemplo `0.2.8-beta.1`) según [`guides/VERSIONING.md`](../guides/VERSIONING.md).
- **Documentación y sitio:** en `docs/` las capturas se referencian relativas a `docs/` (`ss/...`, salvo `og:image`, `twitter:image` y `"image"` en JSON-LD que llevan URL absoluta). En el `README.md` raíz sí se usa `docs/ss/...`.
- **Direcciones de donación:** no modifiques las direcciones de donación de `README.md`, `docs/README.md` ni `docs/index.html` en un PR sin avisar; se revisan manualmente.
- **Archivos locales:** no subas bases de datos (`library.db`, `-wal`, `-shm`), portadas cacheadas (`covers/`), entornos virtuales ni PDFs personales.

## Qué es especialmente útil ahora

- Pruebas automatizadas para lógica pura y flujos de interfaz (`QT_QPA_PLATFORM=offscreen`).
- Accesibilidad por teclado y nombres accesibles (`setAccessibleName`) en botones de solo icono.
- Reportes reproducibles de rendimiento o memoria en equipos de 8 GB (adjunta `logs/arfex.log` dentro del directorio de datos de la app; respaldo `~/.local/share/arfex/logs/arfex.log`).
- Correcciones de documentación y ejemplos reproducibles en `LaTeX`/`BibTeX`.

## Conducta y seguridad

- La participación se rige por [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- **No reportes vulnerabilidades en *issues* públicos**; sigue [`SECURITY.md`](SECURITY.md).

## Licencia de las contribuciones

Al enviar un Pull Request, aceptas que tu aporte se publique bajo la misma licencia que rige este repositorio (consulta `LICENSE`).
