## Resumen

<!-- Explica brevemente qué cambia y por qué. -->

## Tipo de cambio

- [ ] Corrección de error (`fix`)
- [ ] Nueva funcionalidad (`feat`)
- [ ] Refactor o pruebas (`refactor` / `test`)
- [ ] Empaquetado o CI (`build` / `ci`)
- [ ] Documentación (`docs`)

## Checklist

- [ ] Las pruebas pasan en local: `QT_QPA_PLATFORM=offscreen python3 -m pytest -q test`
- [ ] No se incluyen bases de datos, portadas, respaldos ni archivos temporales
- [ ] Si toca rutas, archivos `.arfexpkg`, subprocesos o LaTeX, incluye revisión/pruebas de seguridad
- [ ] Si cambia empaquetado o módulos importados dinámicamente, se actualizó `packaging/ArfeX.spec`
- [ ] Documentación o `CHANGELOG.md` actualizados (si aplica)
