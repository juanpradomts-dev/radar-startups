# Radar de Startups: estado

Punto de entrada para retomar. Actualizado: 2026-12-23, America/Lima.

## Estado

- **Hora de Bing corregida (23-dic-2026, con el sí de JP):** las notas «sin comprobar» salían 7 u 8 h más viejas de lo que son. 62 de 62 pruebas. Detalle en «Cambio del 22-dic-2026».
- **Buscador arriba, «Guardados» y filtro por sector en la web (23-dic-2026, con el sí de JP):** es el cambio de `plantilla.html` del 4-dic, hecho para la aplicación de escritorio. 59 de 59 pruebas y recorrido completo en 1340 y 375 px, sin errores.
  - Antes de subirlo se corrigieron dos defectos: buscar «fintech» no encontraba nada y el botón «Guardar» se estiraba en la ficha.
  - El filtro por región vuelve a funcionar. En la web no filtraba desde el 3-dic: `filter(coincide)` le pasaba el índice como segundo dato.
  - Lo guardado queda solo en ese navegador: no pasa a la aplicación ni a otros equipos.
- **Corregido y subido a GitHub (22-dic-2026, con el sí de JP):** fechas falsas de Bing y permiso mal dado cuando falla `robots.txt`. 58 de 58 pruebas. Detalle en «Cambio del 22-dic-2026».
- **Publicación con segundo intento (22-dic-2026):** 8 de 50 corridas no habían publicado la página; en 7, porque GitHub tardó en ver el paquete recién subido. Es una falla suya, conocida y sin arreglo oficial: https://github.com/actions/deploy-pages/issues/451. Ahora, si el primer intento falla, el robot espera 90 s y publica de nuevo. Se probó forzando la falla. Cuando GitHub la corrija, se puede quitar.
- **Hecho y verificado (3-dic-2026):** código completo, 29 de 29 pruebas, corrida real con red: 19 feeds (18 o 19 responden), unas 230 noticias nuevas, ~45 rondas, Y Combinator leído. La página se revisó en el navegador (escritorio y 375 px, sin errores de consola) y pasó una revisión independiente de UX y accesibilidad; se aplicaron sus 8 hallazgos importantes.
- **PUBLICADO (3-dic-2026, 19:27 Lima):** JP corrió `SUBIR_A_GITHUB.bat`. Repo público https://github.com/juanpradomts-dev/radar-startups y página https://juanpradomts-dev.github.io/radar-startups/ (Pages por Actions). Las 2 primeras ejecuciones terminaron bien; la página en línea mostró 67 startups, 95 noticias en 7 días y 19 rondas en 90 días.
- Desde GitHub, Semana Económica no respondió (18 de 19 feeds). Si sigue así, revisar si bloquea las IP de GitHub.
- El robot hace commits en `datos/`: antes de subir cambios locales, `git pull --rebase`.

## Cómo retomar

1. `python -m unittest -v test_radar`
2. `python radar.py --abrir` (o `--sin-red` para solo regenerar la página).
3. Cambios de código: commit y `git push`; el robot vuelve a publicar solo.
4. Si una corrida falla al publicar, lanza una nueva (`gh workflow run actualizar.yml`) en vez de repetirla con «Re-run». Repetirla sube un segundo paquete y vuelve a fallar, según cuentan en el aviso 451 de `deploy-pages`.

## Cambio del 22-dic-2026: fechas y permisos

**Qué fallaba**

1. Bing a veces entrega una fecha falsa. Una nota de Anime News Network sobre Duolingo es del 18-may-2023 y figuraba como del 17-nov-2026. No era la única: otra sobre Kavak, del 18-feb-2026, figuraba como del 8-nov-2026.
2. Si el `robots.txt` de un medio respondía con un error 5xx o no respondía, el radar leía igual. La norma RFC 9309 pide no leer.

**Cómo funciona ahora**

- La fecha de cada nota de Bing sale de su propio artículo. El campo `fuente_fecha`, en `datos/senales.json` y `site/datos.json`, dice de dónde se tomó:

  | `fuente_fecha` | Qué significa |
  |---|---|
  | `articulo` | la declara la página (`datePublished` o `article:published_time`) |
  | `direccion` | la página no la dice, pero su dirección sí (`/2026/12/10/`) |
  | `sin comprobar` | no se pudo saber: queda la fecha de Bing, con la hora ya corregida |

  Las notas de los feeds no llevan el campo: su fecha la pone el propio medio.
- Si el artículo dice una fecha más de 2 días posterior a la de Bing, no se usa: el medio volvió a fechar una nota que ya existía (pasó con latamfintech.co).
- Hora de Bing (desde el 23-dic-2026): Bing la rotula como GMT, pero es la del Pacífico de EE. UU. Llega 8 h atrasada, o 7 h en su horario de verano. `de_pacifico_a_utc`, en `fuentes.py`, la corrige al leerla. Las notas guardadas antes se corrigen una sola vez: lo recuerda `bing_en_utc`, en `datos/estado.json`.
- Cada nota se revisa una sola vez. También las que ya estaban guardadas, así que los datos del robot se corrigen solos en las primeras corridas. Si una nota resulta tener más de 100 días, sale, y deja de contar en el impulso.
- Para leer un artículo: primero su `robots.txt`, una petición a la vez por dominio, 1 s de pausa entre dos y 60 s como máximo para todo el paso. Lo que no alcanza queda para la corrida siguiente.
- `robots.txt`: con un 4xx se puede leer; con un 5xx o sin respuesta, no. El registro dice la causa real en vez de «no lo permite».

**Qué se comprobó**

- 29 pruebas nuevas, 58 en total, en Python 3.12 (el de GitHub), 3.13 y 3.14. Además se rompió el código a propósito de 24 maneras y las pruebas detectaron las 24.
- Corrida real completa en una copia aparte, con los datos del robot del 22-dic: 195 s, con el paso nuevo en su tope de 60 s porque revisó todo lo guardado (el límite en GitHub es de 25 min). Las dos notas falsas salieron de los datos. En la página solo se veía la de Kavak: muestra las 8 mejores noticias de cada startup, y la de 2023 ya no estaba entre ellas.
- Con 20 notas nuevas, que es lo normal, el paso tarda unos 8 s.
- Primera corrida en GitHub (22-dic, 17:09 en Lima): 163 s. De 340 notas revisadas, 252 (74 %) quedaron con fecha comprobada, igual que desde esta PC, y las dos falsas salieron. Ninguna fuente se omitió por `robots.txt`.
- Tras dos pasadas quedaron revisadas 338 notas de Bing: 250 (74 %) con fecha comprobada y 88 sin comprobar.
- Hora de Bing (23-dic), con notas reales: en 69 que declaran su hora, la de Bing coincidía (menos de 15 min) en 1; corregida, en 56. MSN no la muestra en la página, así que se comparó con la que da su propio servicio (`assets.msn.com/content/view/v2/Detail/<idioma>/<id>`): coincide (menos de 30 min) en 45 de 50, y ninguna tenía un día falso.
- La corrección sobre los datos guardados: cambian las 128 fichas «sin comprobar» (114 en 8 h y 14 en 7 h), las otras 541 quedan igual y el total de noticias contadas es el mismo. Corrida real completa en una copia: 199 s y ninguna nota en el futuro.
- 3 pruebas nuevas, 62 en total. Se rompió ese código de 15 maneras y las pruebas detectaron 14; la otra no tiene efecto visible (conteos de hace más de 100 días).
- Primera corrida en GitHub con la hora corregida (23-dic, 16:09 en Lima): las 128 fichas corregidas, las otras 541 iguales y ninguna en el futuro. En la página publicada, una nota que saldría como «hace 13 h» dice «hace 5 h».

**Límites**

- MSN no dice la fecha y otros medios bloquean a los robots: esas notas siguen «sin comprobar».
- La página aún no muestra esa marca; solo está en los datos.
- En algunas notas Bing se equivoca además en 1 a 5 h, porque no toma en cuenta la zona horaria que declara el medio (pasa con El Comercio y Líbero). Si el artículo se pudo leer, manda su hora; en las «sin comprobar», ese error queda.
- Bing no da lo mismo en todos los países. El 23-dic, desde esta PC aparecieron 25 notas ya publicadas que el robot, en Estados Unidos, no había visto (24 globales, 1 de Latinoamérica y ninguna de Perú). Por eso una corrida local puede traer muchas notas nuevas y la del robot, ninguna.
- Si un medio empieza a bloquear al robot, se ve en el registro de la corrida: la línea «fechas: …» y las fuentes omitidas por `robots.txt`.
- El lector de `robots.txt` de Python 3.12 no entiende comodines (`*` en medio de una regla). En 301 direcciones reales decidió lo mismo que la norma.

**Para quien retome**

- La aplicación de escritorio «Radar de Startups» usa la `plantilla.html` de esta carpeta: un cambio de diseño se ve ahí antes de subirlo.
- No edites `datos/` a mano: la escribe el robot.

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
- Feeds caídos en el robot al 22-dic: Andina (404; su última lectura buena fue el 11-dic) y Semana Económica (403 desde el 20-dic, aunque desde esta PC responde). LAVCA dio 403 en dos corridas de ese día y luego volvió a responder.
- Ruido conocido y aceptado: notas de entradas de Joinnus (mencionan a la startup, pero no hablan de ella) y algunas rondas de otro país marcadas como de Perú cuando la nota habla de su llegada a Perú.
- La aceleración se activa sola desde el 7-ene-2027, cuando haya 35 días de medición.
