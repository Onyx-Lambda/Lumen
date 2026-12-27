# Convención de versionado de Lumen

Lumen sigue **Semantic Versioning 2.0.0** (`vMAJOR.MINOR.PATCH[-prerelease]`), que corresponde directamente al esquema original `vN.F.SC-betaA`:

- **`MAJOR` (`N` — Versión número):** cambios incompatibles o el salto a la primera versión madura (`v1.0.0`). Mientras se mantenga `0.x.y`, el proyecto sigue en evolución previa a estabilizar su API/formato definitivo.
- **`MINOR` (`F` — Función):** nuevas funcionalidades compatibles con versiones anteriores (ej. `v0.3.0`).
- **`PATCH` (`SC` — Estable corregido):** correcciones de errores, ajustes visuales, documentación o licencia sin funciones nuevas (ej. `v0.2.1`, `v0.2.2`).
- **`-prerelease` (`-betaA`):** versiones de prueba previas a una versión estable, en orden `-alpha.N` < `-beta.N` < `-rc.N` < versión final.

## Reglas obligatorias

1. **Sin ceros a la izquierda:** usar `v0.1.0`, nunca `v0.01.0`.
2. **Guion medio (`-`), no guion bajo (`_`):** usar `-beta.1`, nunca `_beta`.
3. **Numeración con punto desde la primera prueba:** usar `-beta.1`, `-beta.2`, `-beta.3`, ..., para que el ordenamiento sea numérico (`beta.2` < `beta.10`). No omitir el `.1` ni añadir texto de acción al tag; el detalle del cambio va en el mensaje del commit y en `CHANGELOG.md`.
4. **Coincidencia exacta en tres sitios:** el **tag de Git**, el **título del Release** y `config.VERSION` en `config.py` (este último sin la `v` inicial) deben coincidir siempre.
5. **Pre-releases marcados como tal:** toda versión con `-alpha`, `-beta` o `-rc` se publica como **Pre-release** para no quitar el puesto de **Latest** a la versión estable.
6. **Tres segmentos exactos (`MAJOR.MINOR.PATCH`):** no añadir un cuarto segmento (usar `v0.2.6` o `v0.3.0`, no `v0.2.6.0`).
7. **Nunca crear pre-releases de una versión ya publicada como estable:** bajo SemVer 2.0.0, `0.2.5-beta.4 < 0.2.5`. Una vez lanzada una estable, los siguientes `-beta.N` deben apuntar al siguiente `PATCH` o `MINOR` (p. ej., `v0.2.6-beta.1` o `v0.3.0-beta.1`).
8. **Verificación previa al tag y etiqueta `Latest` en GitHub:** confirmar que `config.VERSION` coincide con el tag antes de etiquetar y, al editar o publicar releases antiguos en GitHub, verificar que la marca **Latest** siga asignada al release estable vigente (los enlaces `/releases/latest` también requieren que el repositorio sea público para terceros).

## Ejemplos rápidos

| Tipo de lanzamiento | Tag / Título en GitHub | `config.VERSION` | Estado en Releases |
| :--- | :--- | :--- | :--- |
| Corrección rápida / mantenimiento | `v0.2.3` | `"0.2.3"` | Latest |
| Primera prueba de función nueva | `v0.3.0-beta.1` | `"0.3.0-beta.1"` | Pre-release |
| Segunda prueba de esa función | `v0.3.0-beta.2` | `"0.3.0-beta.2"` | Pre-release |
| Candidata final (opcional) | `v0.3.0-rc.1` | `"0.3.0-rc.1"` | Pre-release |
| Función nueva estable | `v0.3.0` | `"0.3.0"` | Latest |
| Primera versión madura | `v1.0.0` | `"1.0.0"` | Latest |

## Nota histórica

Al adoptar esta guía se eliminó el borrador duplicado `v0.2.0-beta` (mismo commit que `v0.2.0-beta.1`) y se normalizaron las etiquetas iniciales (`v0.01.0_beta` / `v0.1.0` → `v0.1.0-beta.1` y `v0.1.1-beta` → `v0.1.1-beta.1`). Las referencias textuales en commits previos y en entradas anteriores de `CHANGELOG.md` conservan la etiqueta con la que se redactaron originalmente.

Tras publicarse `v0.2.5`, la rama `feat/paquetes-portables-v0.2.5` creó los pre-releases `v0.2.5-beta.1` a `v0.2.5-beta.4` (con `config.py` detenido en `0.2.5-beta.3`). Para evitar esa inversión de orden en adelante se añadieron las reglas 6–8, y las mejoras acumuladas tras `v0.2.5` se publican en `v0.2.6` (reservando `v0.3.0` para el hito con soporte de manga; ver `ROADMAP.md`).
