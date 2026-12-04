# Radar de Startups: estado

Punto de entrada para retomar. Actualizado: 2026-12-03, America/Lima.

## Estado

- **Hecho y verificado (3-dic-2026):** código completo, 29 de 29 pruebas, corrida real con red: 19 feeds (18 o 19 responden), unas 230 noticias nuevas, ~45 rondas, Y Combinator leído. La página se revisó en el navegador (escritorio y 375 px, sin errores de consola) y pasó una revisión independiente de UX y accesibilidad; se aplicaron sus 8 hallazgos importantes.
- **PUBLICADO (3-dic-2026, 19:27 Lima):** JP corrió `SUBIR_A_GITHUB.bat`. Repo público https://github.com/juanpradomts-dev/radar-startups y página https://juanpradomts-dev.github.io/radar-startups/ (Pages por Actions). Las 2 primeras ejecuciones terminaron bien; la página en línea mostró 67 startups, 95 noticias en 7 días y 19 rondas en 90 días.
- Desde GitHub, Semana Económica no respondió (18 de 19 feeds). Si sigue así, revisar si bloquea las IP de GitHub.
- El robot hace commits en `datos/`: antes de subir cambios locales, `git pull --rebase`.

## Cómo retomar

1. `python -m unittest -v test_radar`
2. `python radar.py --abrir` (o `--sin-red` para solo regenerar la página).
3. Cambios de código: commit y `git push`; el robot vuelve a publicar solo.

## Reglas del proyecto

- Catálogo editorial: **sin fuente no entra**. Cada ronda e hito lleva la URL de la nota. Etapa = la de la última ronda o hecho verificable.
- Campos de una startup en `startups.json`: `id`, `nombre`, `pais` (ISO-2; debe existir en `paises`), `sector`, `etapa` (presemilla, semilla, serie_a, escala), `estado` (activa o adquirida), `anio`, `que_hace` (≤ 110 caracteres, español llano), `web`, `rondas` [{fecha AAAA-MM, tipo, monto_usd o null, inversionistas, fuente}], `hitos`, `bing` (1–2 búsquedas), `claves` (regex sobre títulos en minúsculas sin tildes), `ambiguo` + `contexto` (si el nombre es palabra común: «Manzana Verde», «Plata», «Stripe»), `carreras`, `fuente_ficha`.
- El contexto de un nombre ambiguo debe ser específico (no «perú», «salud», «comida»): con palabras genéricas entraban notas de la fruta manzana verde.
- Primero lo cercano: impulso por región, «Se mueven ahora» muestra 3 de Perú, 2 de Latinoamérica y 2 del mundo, y «Lo último» abre en Perú.
- Interfaz: un visitante nuevo debe entender en 5 segundos (ver memoria «intuitivo a primera vista»). Los filtros nunca cambian otros filtros y los números coinciden con lo que se ve.

## Pendientes y decisiones abiertas

- Dudas del catálogo para revisar con calma (detalle en `catalogo_notas.json`):
  - Sede de Crehana, Yavendió y Manzana Verde (operan sobre todo en México).
  - Etapa de Culqi y Monnet.
  - Mattilda y Solvento: su ronda es deuda, no capital.
- Rondas recientes que los investigadores vieron en búsquedas pero no abrieron, así que no entraron: Plata, Zipline (US$1.500 M, nov-2026), OpenAI y Databricks. El radar ya las detecta en noticias.
- Startups peruanas conocidas que no entraron por falta de fuente: Tumi Robotics, Fitia, Kashin y Keynua (las tres últimas están en Y Combinator). Pueden sumarse con fuente.
- Ruido conocido y aceptado: notas de entradas de Joinnus (mencionan a la startup, pero no hablan de ella) y algunas rondas de otro país marcadas como de Perú cuando la nota habla de su llegada a Perú.
- La aceleración se activa sola desde el 7-ene-2027, cuando haya 35 días de medición.
