# Radar de Startups

Qué startups se mueven en Perú, Latinoamérica y el mundo, en qué sectores entra el dinero y qué huecos quedan en Perú. **Se actualiza solo** cada 3 horas, en la misma línea que el [Radar de Innovación](https://juanpradomts-dev.github.io/radar-innovacion/) y el [Radar Lima](https://juanpradomts-dev.github.io/radar-eventos-lima/).

**Página (cuando se publique):** https://juanpradomts-dev.github.io/radar-startups/

## Cómo se lee

- **Rebanadas:** 8 sectores (finanzas y pagos, salud, educación, logística, agro y alimentos, comercio, clima y energía, IA y software).
- **Anillos:** la etapa, como los anillos de un árbol. Al centro, pre-semilla; hacia afuera, semilla, Serie A y escala (Serie B o más, comprada o en bolsa).
- **Color:** Perú (naranja), Latinoamérica (azul) y referentes del mundo (gris).
- **Tamaño:** impulso de 0 a 100.

## Datos

| Qué | Fuente | Frecuencia |
|---|---|---|
| Catálogo (67 startups: 31 de Perú, 20 de Latinoamérica, 16 referentes) | `startups.json`, editorial; cada ronda e hito con la URL de su fuente | a mano |
| Noticias | 19 feeds RSS (`fuentes.json`) + Bing News RSS (1–2 búsquedas por startup y 10 del ecosistema). La fecha de cada nota de Bing se comprueba en su propio artículo; si no se puede, queda marcada «sin comprobar» en los datos | cada 3 h |
| Y Combinator | directorio abierto yc-oss (startups de Latinoamérica y de Perú) | 1 vez al día |

Con eso se calcula:

- **Impulso** = 40 % noticias de 30 días + 30 % aceleración (7 días frente a las 4 semanas previas; se activa con 35 días de medición) + 30 % dinero de 12 meses según el catálogo. Percentiles **dentro de cada región**: una peruana se compara con peruanas.
- **Rondas:** tipo de noticia por reglas (ronda, fondo nuevo, adquisición, premio o aceleradora, cierre o despidos, lanzamiento). El monto sale del titular; soles, reales, euros y libras se pasan a dólares con un cambio fijo y se marcan «aprox.». La misma ronda en varios medios cuenta una vez (misma startup, mismo titular o mismo monto en 10 días si los nombres no se contradicen).
- **Pistas de huecos:** sector entre los 4 de más peso en Latinoamérica (Y Combinator + rondas en noticias), con peso ≥ 5 % y con tantas o menos startups peruanas conocidas que la mediana.
- **Fuera del radar:** rondas de Perú y Latinoamérica de startups que no están en el catálogo (candidatas a sumarse).

Todo es local y sin IA ni costo. Solo biblioteca estándar de Python 3.10+.

## Uso

```bash
python radar.py            # recolecta, mide y genera site/index.html (~2 a 3 min)
python radar.py --sin-red  # regenera la página con los datos guardados
python radar.py --abrir    # abre la página al terminar
python -m unittest -v test_radar
python marca/generar_marca.py   # og.png e icono-180.png (Edge o Chrome)
```

## Archivos

- `startups.json`: catálogo. **Aquí se agregan startups** (ver campos en `ESTADO.md`).
- `fuentes.json`: feeds, búsquedas generales, medios de referencia y excluidos.
- `radar.py` (orquesta), `fuentes.py` (red), `clasificar.py` (reglas), `metricas.py` (cálculos), `plantilla.html` (página).
- `datos/`: estado acumulado que guarda el robot en cada corrida.
- `catalogo_notas.json`: startups excluidas del catálogo y por qué.
- `.github/workflows/actualizar.yml`: pruebas, actualización y publicación cada 3 h (acciones fijadas por commit).

## Respeto a las fuentes

Se lee el robots.txt de cada medio antes de su feed o de un artículo. Si falla (error 5xx) o no responde, no se lee nada de ese sitio, como pide la norma RFC 9309. Se espera 1 s entre búsquedas, y los artículos se visitan de uno en uno por dominio, con 1 s de pausa. Cada noticia enlaza a su medio.
