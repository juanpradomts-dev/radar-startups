"""Lectura de fuentes públicas: feeds RSS/Atom, Bing News RSS y el directorio abierto de Y Combinator (yc-oss).

Solo biblioteca estándar. Cada función devuelve datos o lanza excepción; quien
llama decide qué hacer si una fuente cae (el radar conserva lo anterior).
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
import zlib
from collections import deque
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

from clasificar import limpiar_html

UA = "RadarStartups/1.0 (+https://github.com/juanpradomts-dev/radar-startups; proyecto estudiantil)"
UA_NAVEGADOR = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0 Safari/537.36"
MAXIMO_PAGINA = 2_000_000  # bytes que se leen, como mucho, de un artículo o de un robots.txt


def http_get(url: str, ua: str = UA, timeout: int = 25, intentos: int = 3, aceptar: str = "*/*", abrir=urllib.request.urlopen,
             maximo: int | None = None) -> bytes:
    """GET con reintentos. Respeta Retry-After en 429/503 (tope 30 s). Con `maximo` lee solo esos bytes."""
    ultimo = None
    for i in range(intentos):
        req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": aceptar,
                                                   "Accept-Language": "en-US,en;q=0.8,es;q=0.6"})
        try:
            with abrir(req, timeout=timeout) as r:
                return r.read(maximo)
        except urllib.error.HTTPError as e:
            e.close()  # no deja la conexión abierta
            ultimo = e
            if e.code in (429, 503) and i < intentos - 1:
                espera = e.headers.get("Retry-After")
                try:
                    espera = min(30.0, float(espera))
                except (TypeError, ValueError):
                    espera = 4.0 * (i + 1)
                time.sleep(espera)
                continue
            if e.code in (500, 502, 504) and i < intentos - 1:
                time.sleep(2.0 * (i + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            ultimo = e
            if i < intentos - 1:
                time.sleep(2.0 * (i + 1))
                continue
            raise
    raise ultimo  # pragma: no cover


def http_json(url: str, **kw):
    return json.loads(http_get(url, aceptar="application/json", **kw))


# ---------------------------------------------------------------- robots.txt

_ROBOTS: dict[str, urllib.robotparser.RobotFileParser | str | None] = {}


def motivo_robots(url: str, ua: str = UA, intentos: int = 2) -> str | None:
    """None si se puede leer la URL; si no, el motivo. Norma RFC 9309: con un 4xx no hay reglas y se puede leer;
    con un 5xx o sin respuesta no se sabe qué pide el sitio, así que no se lee."""
    p = urllib.parse.urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _ROBOTS:
        rp = urllib.robotparser.RobotFileParser()
        try:
            datos = http_get(base + "/robots.txt", timeout=12, intentos=intentos, maximo=MAXIMO_PAGINA)
            rp.parse(datos.decode("utf-8-sig", "replace").splitlines())
            _ROBOTS[base] = rp
        except urllib.error.HTTPError as e:
            _ROBOTS[base] = None if e.code < 500 else f"robots.txt respondió con error {e.code}"
        except Exception as e:
            _ROBOTS[base] = f"robots.txt no respondió ({type(e).__name__})"
    reglas = _ROBOTS[base]
    if reglas is None or isinstance(reglas, str):
        return reglas
    return None if reglas.can_fetch(ua.split("/")[0], url) else "robots.txt no lo permite"


def permitido(url: str, ua: str = UA) -> bool:
    return motivo_robots(url, ua) is None


# ---------------------------------------------------------------- fechas

def parse_fecha(txt: str | None) -> datetime | None:
    if not txt:
        return None
    txt = txt.strip()
    try:
        d = parsedate_to_datetime(txt)
        if d is not None:
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass
    t = txt.replace("Z", "+00:00")
    for f in (None, "%a, %d %b %Y", "%d %b %Y", "%Y-%m-%d"):
        try:
            d = datetime.fromisoformat(t) if f is None else datetime.strptime(txt, f)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------- fecha del propio artículo

_DIA_EN_URL = re.compile(r"/(20\d\d)/(\d\d?)/(\d\d?)(?=/|$)|(?<!\d)(20\d\d)-(\d\d)-(\d\d)(?!\d)")
_ETIQUETA = re.compile(r"<(?:meta|time)\b[^<>]{0,1000}>", re.I)
_VALOR = re.compile(r"\b(?:content|datetime)\s*=\s*[\"']([^\"']+)", re.I)
_JSON_LD = re.compile(r'"datePublished"\s*:\s*"([^"]{8,40})"')


def fecha_en_url(url: str) -> datetime | None:
    """Fecha que lleva la dirección (/2026/12/10/… o …2026-12-10…). No trae hora: se usa el mediodía UTC, que cae el mismo día en Lima."""
    m = _DIA_EN_URL.search(urllib.parse.urlsplit(url).path)
    try:
        return datetime(*(int(x) for x in m.groups() if x), 12, tzinfo=timezone.utc) if m else None
    except ValueError:  # /2026/13/45/ no es una fecha
        return None


def fecha_en_html(html: str) -> datetime | None:
    """Fecha de publicación que declara la página: article:published_time o datePublished (metadatos, microdatos o JSON-LD)."""
    textos = [v[1] for e in _ETIQUETA.findall(html) if re.search("article:published_time|datePublished", e, re.I) and (v := _VALOR.search(e))]
    textos += _JSON_LD.findall(html)[:1]
    for txt in textos:
        d = parse_fecha(txt)
        if d and d.year >= 2000:  # 1970 y similares son valores de relleno
            return d.replace(hour=12) if d.hour == d.minute == 0 else d  # sin hora real, mediodía
    return None


def de_pacifico_a_utc(d: datetime) -> datetime:
    """Bing rotula como GMT la hora del Pacífico de EE. UU.: va 8 h atrasada, o 7 h en su horario de verano
    (del segundo domingo de marzo al primero de noviembre, a las 2:00)."""
    def domingo(mes: int, n: int) -> datetime:
        uno = datetime(d.year, mes, 1, 2, tzinfo=timezone.utc)
        return uno + timedelta(days=(6 - uno.weekday()) % 7 + 7 * (n - 1))
    return d + timedelta(hours=7 if domingo(3, 2) <= d < domingo(11, 1) else 8)


def fecha_real(bing: datetime, url: str, articulo: datetime | None) -> tuple[datetime, str]:
    """Fecha de una nota de Bing y de dónde sale. Manda la que declara el artículo y, si no hay, la de la dirección.
    Una fecha más de 2 días posterior a la de Bing no sirve: el medio volvió a fechar una nota que ya existía."""
    for fecha, origen in ((articulo, "articulo"), (fecha_en_url(url), "direccion")):
        if fecha and fecha <= bing + timedelta(days=2):
            return fecha, origen
    return bing, "sin comprobar"


HILOS_ARTICULOS = 12   # dominios que se visitan al mismo tiempo
PAUSA_ARTICULOS = 1.0  # segundos entre dos visitas al mismo dominio


def dominio(url: str) -> str:
    """www.gestion.pe y m.gestion.pe → gestion.pe; www.forbes.com.mx → forbes.com.mx."""
    partes = (urllib.parse.urlsplit(url).hostname or "").split(".")
    compuesto = len(partes) > 2 and len(partes[-1]) == 2 and partes[-2] in {"ac", "co", "com", "edu", "gob", "gov", "net", "org"}
    return ".".join(partes[-3 if compuesto else -2:])


class _MismoDominio(urllib.request.HTTPRedirectHandler):
    """Sigue una redirección solo si queda en el mismo dominio y su robots.txt la permite."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if dominio(newurl) != dominio(req.full_url) or motivo_robots(newurl, intentos=1):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_ABRIR_ARTICULO = urllib.request.build_opener(_MismoDominio).open


def leer_articulo(url: str) -> str:
    datos = http_get(url, timeout=8, intentos=1, aceptar="text/html,*/*;q=0.5", abrir=_ABRIR_ARTICULO, maximo=MAXIMO_PAGINA)
    if datos[:2] == b"\x1f\x8b":  # algunos medios comprimen aunque no se les pida
        datos = zlib.decompressobj(31).decompress(datos, MAXIMO_PAGINA)
    return datos.decode("utf-8", "replace")


def fechas_de_articulos(urls: list[str], segundos: float = 60) -> dict[str, datetime | None]:
    """Visita cada nota y devuelve la fecha que declara; None si no la dice o no se pudo leer. Una sola petición a la vez por dominio.
    Termina a los `segundos` pase lo que pase: la nota que no alcanzó a leerse no aparece en el resultado."""
    fin = time.monotonic() + segundos
    por_dominio: dict[str, list[str]] = {}
    for u in dict.fromkeys(urls):
        por_dominio.setdefault(dominio(u), []).append(u)
    cola, fechas = deque(por_dominio.values()), {}

    def visitar():
        while True:
            try:
                del_dominio = cola.popleft()
            except IndexError:  # no quedan dominios
                return
            for i, u in enumerate(del_dominio):
                if i:
                    time.sleep(PAUSA_ARTICULOS)
                if time.monotonic() >= fin:
                    return
                try:
                    fechas[u] = None if motivo_robots(u, intentos=1) else fecha_en_html(leer_articulo(u))
                except Exception:  # bloquea o falla: no se le insiste en esta corrida
                    fechas[u] = None
                    break

    hilos = [threading.Thread(target=visitar, daemon=True) for _ in range(min(HILOS_ARTICULOS, len(cola)))]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join(max(0.0, fin - time.monotonic()))
    return dict(fechas)


# ---------------------------------------------------------------- RSS / Atom

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "dc": "http://purl.org/dc/elements/1.1/",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "media": "http://search.yahoo.com/mrss/",
    "rss1": "http://purl.org/rss/1.0/",
    "prism": "http://prismstandard.org/namespaces/basic/2.0/",
}


def _texto(el, *rutas):
    for r in rutas:
        x = el.find(r, _NS)
        if x is not None:
            if x.text and x.text.strip():
                return x.text.strip()
            if x.get("href"):
                return x.get("href").strip()
    return None


def _imagen(el) -> str | None:
    for r in ("media:content", "media:thumbnail", "media:group/media:content", "enclosure"):
        for x in el.findall(r, _NS):
            u = x.get("url")
            tipo = (x.get("type") or x.get("medium") or "image").lower()
            if u and ("image" in tipo or u.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp"))):
                return u
    html = _texto(el, "content:encoded", "description", "atom:content", "atom:summary") or ""
    i = html.find("<img")
    if i >= 0:
        j = html.find("src=", i)
        if j > 0:
            q = html[j + 4]
            if q in "\"'":
                fin = html.find(q, j + 5)
                if fin > 0:
                    return html[j + 5:fin]
    return None


def parse_feed(datos: bytes, fuente: str) -> list[dict]:
    """Lee RSS 2.0, RSS 1.0 (RDF) o Atom. Devuelve [{titulo, url, fecha, resumen, imagen, fuente}]."""
    raiz = ET.fromstring(datos)
    items = raiz.findall(".//item") or raiz.findall(".//rss1:item", _NS) or raiz.findall(".//atom:entry", _NS)
    out = []
    for it in items:
        titulo = _texto(it, "title", "rss1:title", "atom:title")
        url = _texto(it, "link", "rss1:link") or None
        if not url:
            for l in it.findall("atom:link", _NS):
                if l.get("rel", "alternate") == "alternate" and l.get("href"):
                    url = l.get("href")
                    break
        if not titulo or not url:
            continue
        fecha = parse_fecha(_texto(it, "pubDate", "dc:date", "prism:publicationDate", "atom:published", "atom:updated"))
        resumen = limpiar_html(_texto(it, "description", "rss1:description", "atom:summary", "content:encoded", "atom:content") or "")
        out.append({"titulo": limpiar_html(titulo, 300), "url": url.strip(), "fecha": fecha, "resumen": resumen,
                     "imagen": _imagen(it), "fuente": fuente})
    return out


def leer_feed(feed: dict) -> list[dict]:
    datos = http_get(feed["url"], ua=UA_NAVEGADOR if feed.get("navegador") else UA, intentos=2)
    return parse_feed(datos, feed["nombre"])


# ---------------------------------------------------------------- Bing News RSS

BING = "https://www.bing.com/news/search?format=rss&count=50&setlang=en-us&q="
BING_LOCAL = "https://www.bing.com/news/search?format=rss&count=50&setlang=es&cc=PE&q="


def _url_real(link: str) -> str:
    """Bing envuelve los enlaces en apiclick.aspx?...&url=<destino>."""
    try:
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(link).query))
        if q.get("url", "").startswith("http"):
            return q["url"]
    except ValueError:
        pass
    return link


def bing_news(consulta: str, local: bool = False) -> list[dict]:
    # desde IPs de GitHub, Bing a veces responde algo que no es RSS válido; se reintenta una vez
    for intento in range(2):
        datos = http_get((BING_LOCAL if local else BING) + urllib.parse.quote_plus(consulta), ua=UA_NAVEGADOR, intentos=2)
        try:
            raiz = ET.fromstring(datos)
            break
        except ET.ParseError as e:
            if intento:
                muestra = datos[:160].decode("utf-8", "replace").replace("\n", " ")
                raise ValueError(f"respuesta no es RSS ({e}); empieza con: {muestra!r}") from None
            time.sleep(4)
    out = []
    for it in raiz.findall(".//item"):
        titulo = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not titulo or not link:
            continue
        fuente = None
        imagen = None
        for hijo in it:
            etiqueta = hijo.tag.split("}")[-1].lower()
            if etiqueta == "source" and hijo.text:
                fuente = hijo.text.strip()
            elif etiqueta == "image" and hijo.text:
                imagen = hijo.text.strip()
        fecha = parse_fecha(it.findtext("pubDate"))
        out.append({"titulo": limpiar_html(titulo, 300), "url": _url_real(link),
                     # puede ser falsa: radar.comprobar_fechas la revisa en el artículo
                     "fecha": fecha and min(de_pacifico_a_utc(fecha), ahora()),
                     "resumen": limpiar_html(it.findtext("description") or ""),
                     "imagen": imagen, "fuente": fuente or urllib.parse.urlsplit(_url_real(link)).netloc.removeprefix("www.")})
    return out


# ---------------------------------------------------------------- Y Combinator (yc-oss)

YC_TODAS = "https://yc-oss.github.io/api/companies/all.json"


def yc_companias() -> list[dict]:
    """Directorio abierto de Y Combinator (yc-oss, se actualiza a diario desde el índice público de YC)."""
    return json.loads(http_get(YC_TODAS, timeout=90, intentos=2, aceptar="application/json"))


def ahora() -> datetime:
    return datetime.now(timezone.utc)


def hace(dias: float) -> datetime:
    return ahora() - timedelta(days=dias)
