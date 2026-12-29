# Política de seguridad

## Versiones con soporte

| Versión | Soporte de seguridad |
| :--- | :--- |
| `0.2.x` (última publicada / prerelease `0.2.8-beta.1`) | Sí |
| `< 0.2.0` | No (se recomienda actualizar) |

## Cómo reportar una vulnerabilidad

**No abras un *issue* público** para fallos de seguridad explotables. Repórtalos de forma privada mediante cualquiera de estos dos canales:

- **GitHub Security Advisories:** <https://github.com/Onyx-Lambda/Lumen/security/advisories/new>
- **Correo electrónico:** `onyxlambda@proton.me` (asunto: `[SECURITY] Lumen — resumen breve`).

## Qué incluir en el reporte

- Versión de Lumen y sistema operativo.
- Pasos mínimos o archivo de prueba para reproducir el problema.
- Impacto esperado (p. ej. escritura fuera de directorio, ejecución de código, denegación de servicio o corrupción de biblioteca).

## Áreas de especial atención

- Importación y exportación de paquetes `.lumenpkg` (validación ZIP, *zip-slip*, enlaces simbólicos, límites de tamaño y restauración SQLite).
- Scripts de instalación o descargas opcionales (TinyTeX, `uv`, modelos `tessdata`).
- Parseo de documentos externos (`PDF`, `EPUB`, `.bib`, rutas locales) y compilación de `LaTeX`.
- Integridad de las direcciones de donación publicadas en `README.md`, `docs/README.md` y `docs/index.html` (compara siempre con <https://onyx-lambda.github.io/Lumen/#donaciones>).

## Tiempos de respuesta

Lumen se mantiene con recursos limitados; el objetivo es acusar recibo en un plazo de **7 días**, evaluar la severidad y coordinar un parche antes de divulgar los detalles públicamente.
