# Convención de versionado de Lumen

Lumen sigue **Semantic Versioning 2.0.0** (`vMAJOR.MINOR.PATCH[-prerelease]`), que corresponde directamente al esquema original `vN.F.SC-betaA`:

- **`MAJOR` (`N` — Versión número):** cambios incompatibles o el salto a la primera versión madura (`v1.0.0`). Mientras se mantenga `0.x.y`, el proyecto sigue en evolución previa a estabilizar su API y formato definitivo.
- **`MINOR` (`F` — Función):** nuevas funcionalidades compatibles con versiones anteriores (ej. `v0.3.0`).
- **`PATCH` (`SC` — Estable corregido):** correcciones de errores, ajustes visuales, documentación o licencia sin funciones nuevas (ej. `v0.2.1`, `v0.2.2`, `v0.2.7`).
- **`-prerelease` (`-betaA`):** versiones de prueba previas a una versión estable, en orden `-alpha.N` < `-beta.N` < `-rc.N` < versión final.

## Reglas obligatorias

1. **Sin ceros a la izquierda:** usar `v0.1.0`, nunca `v0.01.0`.
2. **Guion medio (`-`), no guion bajo (`_`):** usar `-beta.1`, nunca `_beta`. En `.github/workflows/release.yml`, el workflow usa `contains(github.ref_name, '-')` para decidir automáticamente si el Release es un pre-release.
3. **Numeración con punto desde la primera prueba:** usar `-beta.1`, `-beta.2`, `-beta.3`, ..., para que el ordenamiento sea numérico (`beta.2` < `beta.10`). No omitir el `.1` ni añadir texto de acción al tag; el detalle del cambio va en el mensaje del commit y en `CHANGELOG.md`.
4. **Coincidencia exacta en tres sitios:** el **tag de Git**, el **título del Release** y `config.VERSION` en `config.py` (este último sin la `v` inicial) deben coincidir siempre. Al cerrar una versión, mantener también alineados `CHANGELOG.md` (y `README.md` / `ROADMAP.md` si muestran la versión vigente).
5. **Pre-releases marcados como tal:** toda versión con `-alpha`, `-beta` o `-rc` se publica como **Pre-release** para no quitar el puesto de **Latest** a la versión estable. En `release.yml`, `softprops/action-gh-release@v3` aplica `draft: false`, `generate_release_notes: true` y `prerelease: ${{ contains(github.ref_name, '-') }}`.
6. **Tres segmentos exactos (`MAJOR.MINOR.PATCH`):** no añadir un cuarto segmento (usar `v0.2.8` o `v0.3.0`, no `v0.2.8.0`).
7. **Nunca crear pre-releases de una versión ya publicada como estable:** bajo SemVer 2.0.0, `0.2.5-beta.4 < 0.2.5`. Una vez lanzada una estable, los siguientes `-beta.N` deben apuntar al siguiente `PATCH` o `MINOR` (p. ej., `v0.2.8-beta.1`, `v0.2.9-beta.1` o `v0.3.0-beta.1`).
8. **Verificación previa al tag y etiqueta `Latest` en GitHub:** confirmar que `config.VERSION` coincide con el tag antes de etiquetar y, al editar o publicar releases en GitHub, verificar que la marca **Latest** siga asignada al release estable vigente (los enlaces `/releases/latest` también requieren que el repositorio sea público para terceros).
9. **No mover ni reutilizar tags ya publicados:** evitar `git push -f` sobre un tag que ya disparó un Release o compilación en GitHub Actions (genera ejecuciones paralelas, artefactos desalineados o problemas de caché). Si se requiere un nuevo binario o un arreglo posterior, publicar el siguiente `-beta.N` o `PATCH`.

## Ejemplos rápidos

| Tipo de lanzamiento | Tag / Título en GitHub | `config.VERSION` | Estado en Releases |
| :--- | :--- | :--- | :--- |
| Estable vigente (referencia) | `v0.2.7` | `"0.2.7"` | Latest |
| Primera prueba de la serie actual | `v0.2.8-beta.1` | `"0.2.8-beta.1"` | Pre-release |
| Siguiente prueba de la misma serie | `v0.2.8-beta.2` | `"0.2.8-beta.2"` | Pre-release |
| Candidata final (opcional) | `v0.2.8-rc.1` | `"0.2.8-rc.1"` | Pre-release |
| Cierre estable de la serie | `v0.2.8` | `"0.2.8"` | Latest |
| Siguiente iteración previa a `0.3.0` | `v0.2.9-beta.1` | `"0.2.9-beta.1"` | Pre-release |
| Primera prueba de hito nuevo | `v0.3.0-beta.1` | `"0.3.0-beta.1"` | Pre-release |
| Función nueva estable (manga) | `v0.3.0` | `"0.3.0"` | Latest |
| Primera versión madura | `v1.0.0` | `"1.0.0"` | Latest |

## Serie actual y hoja de ruta

- **`v0.2.7` (estable):** sincronización incremental de carpetas, pendientes proactivos, diagnóstico de PDFs (`pdf_health`), errores de LaTeX clicables, paleta rápida (`Ctrl+K`), indexación paralela en subprocesos y ajuste de CI en `test/test_folder_sync.py`.
- **`v0.2.8` (en curso; último pre-release: `v0.2.8-beta.1`):** detección temprana y OCR opcional para PDFs de solo imagen, piloto ARM64 experimental en CI (Linux `aarch64` / Windows `arm64`), reclasificación de `pdf_health`, pulido post-95k y deuda de CI en `test/test_folder_sync.py`. Los cambios en `[Unreleased]` (modos de lectura casual/académico, temas Sepia y familia Catppuccin) se asignarán a `v0.2.8` o a la siguiente serie al cerrar el alcance.
- **`v0.2.9`:** compatibilidad avanzada ARM64 y núcleo Python desacoplado de PySide6 y PyMuPDF.
- **`v0.3.0`:** hito estable con soporte completo para lectura de manga.
- **`v1.0.0`:** primera versión madura (reservada junto con el conector opcional de IA local en `localhost`).

*(Para el detalle de pendientes y criterios de cierre, ver `ROADMAP.md` y `CHANGELOG.md`.)*

## Verificación rápida antes de etiquetar

1. Comprobar que `config.VERSION` coincide exactamente con el tag (sin `v`):
   ```bash
   python3 -c 'import config; print(config.VERSION)'
   ```
2. Mover los cambios desde `[Unreleased]` en `CHANGELOG.md` a la nueva sección de versión y verificar que las pruebas locales / CI estén en verde.
3. Crear y subir un **tag anotado** (sin `-f`):
   ```bash
   git tag -a v0.2.8-beta.2 -m "v0.2.8-beta.2: resumen breve del cambio"
   git push origin v0.2.8-beta.2
   ```
4. En GitHub, confirmar que **Actions** termine en verde (artefactos y `.sha256`), que la marca **Pre-release** / **Latest** sea correcta y que no queden releases duplicados apuntando al mismo commit.

## Nota histórica

Al adoptar esta guía se eliminó el borrador duplicado `v0.2.0-beta` (mismo commit que `v0.2.0-beta.1`, tras un `push -f` que motivó la regla 9) y se normalizaron las etiquetas iniciales (`v0.01.0_beta` / `v0.1.0` → `v0.1.0-beta.1` y `v0.1.1-beta` → `v0.1.1-beta.1`). Las referencias textuales en commits previos y en entradas anteriores de `CHANGELOG.md` conservan la etiqueta con la que se redactaron originalmente.

Tras publicarse `v0.2.5`, la rama `feat/paquetes-portables-v0.2.5` creó los pre-releases `v0.2.5-beta.1` a `v0.2.5-beta.4` (con `config.py` detenido en `0.2.5-beta.3`). Para evitar esa inversión de orden se añadieron las reglas 6–8, planificando `v0.2.6` para las mejoras acumuladas tras `v0.2.5` y reservando `v0.3.0` para el hito con soporte de manga (ver `ROADMAP.md`).

Posteriormente se cerró la serie `v0.2.7` (commit `9374322` en `main`, tag `v0.2.7`) y se abrió la serie de pruebas siguiente con `v0.2.8-beta.1`, cumpliendo la regla 7 al apuntar los nuevos pre-releases al siguiente número de versión en lugar de `v0.2.7`.