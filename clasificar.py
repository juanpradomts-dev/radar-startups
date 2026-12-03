"""Clasificación local de noticias de startups (sin IA, sin red).

Calidad, a qué startup del catálogo pertenece, tipo de noticia (ronda, fondo,
adquisición, premio, alerta, lanzamiento), monto en dólares, sector, región y
duplicados. Todo trabaja sobre texto en minúsculas y sin tildes.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

# ---------------------------------------------------------------- normalización

def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes, comillas y guiones tipográficos unificados."""
    if not texto:
        return ""
    t = unicodedata.normalize("NFKD", texto)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = (t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
           .replace("–", "-").replace("—", "-").replace(" ", " "))
    return re.sub(r"\s+", " ", t).strip().lower()


_TAG = re.compile(r"<[^>]+>")
_TAG_BLOQUE = re.compile(r"</?(p|br|div|li|ul|ol|h[1-6]|tr|td|th|table|figure|figcaption|blockquote|section|article|img)\b[^>]*>", re.I)
_ENT = {"&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'", "&apos;": "'", "&nbsp;": " ",
        "&#8217;": "'", "&#8216;": "'", "&#8220;": '"', "&#8221;": '"', "&#8211;": "-", "&#8212;": "-",
        "&hellip;": "...", "&#8230;": "..."}


def limpiar_html(texto: str, maximo: int = 320) -> str:
    """Quita etiquetas y entidades comunes; recorta en frontera de palabra."""
    if not texto:
        return ""
    t = _TAG_BLOQUE.sub(" ", texto)
    t = _TAG.sub("", t)
    for k, v in _ENT.items():
        t = t.replace(k, v)
    t = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))) if int(m.group(1)) < 0x110000 else " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s*(The post .{0,200} appeared first on .{0,80}\.?|La entrada .{0,200} se public[oó] primero en .{0,80}\.?|O post .{0,200} apareceu primeiro em .{0,80}\.?)$", "", t)
    if len(t) > maximo:
        t = t[:maximo].rsplit(" ", 1)[0].rstrip(",.;:") + "…"
    return t


# ---------------------------------------------------------------- URL e identidad

_PARAMS_BASURA = re.compile(r"^(utm_|fbclid|gclid|mc_|ref$|ref_src|cmpid|ocid|taid|rss|source$|guccounter)", re.I)


def url_canonica(url: str) -> str:
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False) if not _PARAMS_BASURA.match(k)]
    host = p.netloc.lower().removeprefix("www.")
    ruta = p.path.rstrip("/") or "/"
    return urlunsplit(("https", host, ruta, urlencode(q), ""))


def id_senal(url: str) -> str:
    return hashlib.sha1(url_canonica(url).encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- calidad

_RUIDO_TITULO = [
    (re.compile(r"\bmarket (size|share|report|forecast|research|analysis|outlook|growth|trends?)\b|\bcagr\b|\bkey players\b|\bindustry analysis\b"), "informe de mercado (spam)"),
    (re.compile(r"\bstocks? (to buy|price|rall\w+|soar\w*|jump\w*|fall\w*|plung\w+|surg\w+|slid\w+|tumbl\w+)\b|\bshares (rise|rose|fall|fell|jump\w*|soar\w*|plung\w+|drop\w*|surg\w+|tumbl\w+|slid\w+|gain\w*|climb\w*)\b|\bprice target\b|\b(buy|sell|hold) rating\b|\bdividends?\b|\b(nasdaq|nyse):|\bearnings (call|report|beat|miss)\b|\bq[1-4] (results|earnings)\b|\btipo de cambio hoy\b|\bprecio del dolar\b"
                r"|\bstocks?\b|\bbetter buy\b|\bis it a buy\b|\bclass action\b|\battracting investor attention\b|\binc\.? class [ab]\b|\bacciones? de\b"), "bolsa y finanzas personales"),
    (re.compile(r"\b(best|top) .{0,40}deals?\b|\d+% off\b|\bdiscount code\b|\bcoupons?\b|\bblack friday\b|\bcyber monday\b|\bofertas?\b|\bdescuentos?\b|\bcyber (days|wow)\b"), "ofertas"),
    (re.compile(r"\bhoroscop\w*\b|\bquiz\b|\bpodcast\b|\bweek in review\b|\bthis week in\b|\blive updates?\b|^watch:|^video:"), "entretenimiento o boletín"),
    (re.compile(r"^(the download|the batch|this week)\b|\bweekly (roundup|recap)\b|\bmorning brief\b"), "entretenimiento o boletín"),
    (re.compile(r"\b(names?|named|appoints?|appointed|hires?|hired) [^.]{0,40}\bas (new )?(ceo|cfo|cto|coo|chief|president)\b|\bsteps down\b|\bnuevo (ceo|gerente|director)\b|\bdesigna\w* nuevos? (ceo|gerentes?)\b"), "nombramiento"),
]


def motivo_exclusion(titulo_norm: str, fuente: str, excluidos: set[str]) -> str | None:
    """None si la noticia pasa; si no, el motivo en español."""
    if not titulo_norm or len(titulo_norm) < 18:
        return "título vacío o muy corto"
    f = (fuente or "").strip().lower()
    if f and (f in excluidos or any(f.startswith(x + " ") for x in excluidos)):
        return "medio de bolsa o notas de prensa pagadas"
    for patron, motivo in _RUIDO_TITULO:
        if patron.search(titulo_norm):
            return motivo
    return None


# ---------------------------------------------------------------- startups del catálogo

_BORDE_I = r"(?<![a-z0-9])"
_BORDE_D = r"(?![a-z0-9])"


def compilar_startups(startups: list[dict]) -> list[dict]:
    """Patrones compilados de cada startup: claves (nombre) y contexto (si el nombre es ambiguo)."""
    out = []
    for s in startups:
        claves = s.get("claves") or [re.escape(normalizar(s["nombre"]))]
        out.append({
            "id": s["id"],
            "claves": [re.compile(_BORDE_I + "(?:" + c + ")" + _BORDE_D) for c in claves],
            "contexto": [re.compile(_BORDE_I + "(?:" + c + ")" + _BORDE_D) for c in s.get("contexto", [])],
            "ambiguo": bool(s.get("ambiguo")),
        })
    return out


_CONTEXTO_STARTUP = re.compile(
    r"\b(startups?|start-ups?|emprendimientos?|emprendedor\w*|empreendedor\w*|fintechs?|healthtechs?|edtechs?|agtechs?|agritech|proptech|"
    r"insurtech|legaltech|foodtech|climatech|climate tech|scale-?ups?|unicorni\w+|unicorns?|venture|vc|capital de riesgo|capital semilla|"
    r"aceleradora|incubadora|accelerator|y combinator|seed round|pre-?seed|ronda semilla|rodada seed|serie [a-e]|series [a-e]|"
    r"founders?|fundador\w*|cofundador\w*|co-?founders?|launch hn)\b|\(yc [a-z]\d{2}\)")


def startups_de(titulo_norm: str, resumen_norm: str, compiladas: list[dict], consulta_de: str | None = None) -> list[str]:
    """Startups del catálogo que nombra una noticia.

    - El nombre debe estar en el título; en el resumen solo cuenta si la noticia viene
      de la búsqueda de esa misma startup.
    - Si el nombre es ambiguo (palabra común o compartido con otra empresa), además
      debe aparecer alguna palabra de su contexto (en el título o el resumen).
    """
    texto = titulo_norm + " \n " + resumen_norm
    res = []
    for c in compiladas:
        en_titulo = any(p.search(titulo_norm) for p in c["claves"])
        en_resumen = consulta_de == c["id"] and any(p.search(resumen_norm) for p in c["claves"])
        if not (en_titulo or en_resumen):
            continue
        if c["ambiguo"] and not any(p.search(texto) for p in c["contexto"]):
            continue
        res.append(c["id"])
    return res


def es_de_startups(titulo_norm: str, resumen_norm: str, especializado: bool = False) -> bool:
    """La noticia habla del mundo startup (aunque no nombre una startup del catálogo).

    Basta una palabra de startups en el título, o en el resumen si el título cuenta un hecho
    (ronda, fondo, compra…). En un medio especializado en startups basta el hecho en el título.
    """
    if _CONTEXTO_STARTUP.search(titulo_norm):
        return True
    evento = bool(_EVENTO.search(titulo_norm))
    return evento and (especializado or bool(_CONTEXTO_STARTUP.search(resumen_norm[:300])))


# ---------------------------------------------------------------- tipo de noticia

TIPOS = {
    "ronda": "Ronda de inversión",
    "fondo": "Fondo nuevo",
    "adquisicion": "Adquisición",
    "premio": "Premio o aceleradora",
    "alerta": "Cierre o despidos",
    "lanzamiento": "Lanzamiento o expansión",
    "otro": "Noticia",
}
TIPOS_ORDEN = ["ronda", "fondo", "adquisicion", "premio", "alerta", "lanzamiento", "otro"]

_PATRON_TIPO = [
    ("fondo", re.compile(
        r"\b(new|nuevo|novo|primer|first|second|segundo|third|tercer)? ?(vc |venture |de capital de riesgo |de venture capital )?(funds?|fondos?|fundos?)\b(?=[^.;:]{0,60}\b(\$|us\$|usd|million|billion|millones|milhoes|close\w*|cierra|launch\w*|lanza\w*|raise\w*|levanta\w*))"
        r"|\b(closes?|closed|cierra|launch\w*|lanza\w*|raises?|levanta\w*)\b[^.;:]{0,40}\b(funds?|fondos?|fundos?)\b(?![^.;:]{0,12}\b(startups? de|para startups))"
        r"|(\$|us\$|usd ?|r\$ ?)\d+(\.\d+)? ?(m|mn|million|millones|milhoes|bn|billion|b)\b ?([a-z-]+ ){0,2}(funds?|fondos?|fundos?)\b")),
    ("ronda", re.compile(
        r"\b(rais(e|es|ed|ing)|secur(e|es|ed|ing)|clos(e|es|ed|ing)|land(s|ed)?|bags?|nabs?|snags?)\b(?=[^.;:]{0,60}(\$|€|£|usd|us\$|r\$|million|billion|\bm\b|funding|round|seed|series|pre-seed|investment))"
        r"|\b(funding|financing round|series [a-e]\b|seed round|pre-?seed|ronda|rodada|levant(a|o|aron|ara)|recaud(a|o|aron)|capt(a|ou|am)|consigue|obtiene|cierra (una )?ronda|"
        r"recebe (aporte|investimento)|aporte de|inversion de|investimento de|financiamiento de|capital semilla)\b")),
    ("adquisicion", re.compile(r"\b(acquir(e|es|ed|ing)|acquisition|buys|bought|merg(e|es|er|ed)|adquier\w+|adquisicion|adquirid\w+|compra (a|la|el)|compro|fusion|fusiona\w*|adquire|adquiriu|compra da)\b")),
    ("premio", re.compile(r"\b(wins?|won|winners?|award\w*|prize|selected|selecciona\w*|ganador\w*|gana|premios?|premiad[oa]s?|accelerator|aceleradora|incubadora|y combinator|\(yc [wsfx]\d{2}\)|batch|cohorte?|demo ?day|startup peru|proinnovate|concurso|reconocimiento)\b")),
    ("alerta", re.compile(r"\b(layoffs?|lays? off|laid off|shut(s|ting)? down|shutters?|bankrupt\w*|insolven\w+|cierra operaciones|cierre de operaciones|despid\w+|quiebra|liquidacion|demissoes|encerra|recorta personal|winds? down)\b")),
    ("lanzamiento", re.compile(r"\b(launch\w*|unveil\w*|introduc\w+|rolls? out|expand\w*|expansion|enters?|debut\w*|opens?|lanza\w*|presenta\w*|estrena\w*|llega a|aterriza\w*|expande\w*|expansion|desembarca\w*|alianza|partners? with|chega)\b")),
]


_VC = re.compile(r"^(?:[\w'-]+ ){0,6}?(kaszek|monashees|valor capital|qed investors|softbank|andreessen|a16z|sequoia|accel|tiger global|"
                 r"general atlantic|500 global|magma partners|patria|vox capital|canary|astella|bossanova|dalus capital|kunan|"
                 r"utec ventures|wayra|salkantay|angel ventures|nxtp|ilv|atlantico|maya capital|antler|y combinator)(?![\w-])"
                 r"(?:[^.;:]{0,30}?)\b(levanta\w*|raises?|raised|closes?|closed|cierra|lanza\w*|launch\w*|anuncia\w*|capta\w*)\b")


def tipo_de(titulo_norm: str, resumen_norm: str) -> str:
    t = _tipo_base(titulo_norm, resumen_norm)
    # "Kaszek levanta US$650M": quien levanta es un fondo de capital de riesgo, no una startup
    if t == "ronda" and _VC.search(titulo_norm):
        return "fondo"
    # "LatAm startup funding jumps 26% in Q3": es un informe del mercado, no una ronda
    if t in ("ronda", "fondo") and _INFORME.search(titulo_norm):
        return "otro"
    return t


_INFORME = re.compile(r"\b(q[1-4]|quarter\w*|trimestr\w+|semestr\w+|reports?|informes?|reportes?|ranking|estudio|"
                      r"funding (jumps|falls|rises|drops|totals?|hits|up|down|grows|grew|fell|rose)|inversion (cae|crece|sube|baja))\b")


def _tipo_base(titulo_norm: str, resumen_norm: str) -> str:
    """Tipo de noticia. Gana el verbo que aparece primero en el título ("X levanta US$5M para lanzar Y" = ronda);
    si el título no dice nada, se mira el resumen."""
    for texto in (titulo_norm, resumen_norm[:300]):
        mejor = None
        for orden, (tipo, patron) in enumerate(_PATRON_TIPO):
            m = patron.search(texto)
            if m and (mejor is None or (m.start(), orden) < mejor[:2]):
                mejor = (m.start(), orden, tipo)
        if mejor:
            return mejor[2]
    return "otro"


_EVENTO = re.compile("|".join(p.pattern for _, p in _PATRON_TIPO[:5]))

# ---------------------------------------------------------------- monto

# tipo de cambio fijo y aproximado: el monto es orientativo y la página dice «aprox.» si hubo conversión
A_USD = {"usd": 1.0, "pen": 1 / 3.7, "brl": 1 / 5.4, "eur": 1.08, "gbp": 1.27}
_MONEDA = r"(?P<mon>us\$|u\$s|usd|r\$|s/\.?|€|eur|£|gbp|\$)"
_NUM = r"(?P<num>\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)"
_ESCALA = r"(?P<esc>mil millones|millones|millon|milhoes|milhao|million|mn|mm|billion|bn|bi|mil|k|m|b)"
_PATRON_MONTO = [
    re.compile(_MONEDA + r" ?" + _NUM + r" ?" + _ESCALA + r"?(?![a-z0-9])"),
    re.compile(_NUM + r" ?" + _ESCALA + r" (?:de )?(?P<mon>dolares|usd|us\$|soles|euros|reais|libras)(?![a-z])"),
]
_MONEDA_COD = {"us$": "usd", "u$s": "usd", "usd": "usd", "$": "usd", "dolares": "usd", "r$": "brl", "reais": "brl",
               "s/": "pen", "s/.": "pen", "soles": "pen", "€": "eur", "eur": "eur", "euros": "eur", "£": "gbp", "gbp": "gbp", "libras": "gbp"}
_ESCALA_VAL = {"mil millones": 1e9, "billion": 1e9, "bn": 1e9, "bi": 1e9, "b": 1e9, "millones": 1e6, "millon": 1e6, "milhoes": 1e6,
               "milhao": 1e6, "million": 1e6, "mn": 1e6, "mm": 1e6, "m": 1e6, "mil": 1e3, "k": 1e3}


def _numero(txt: str, con_escala: bool) -> float:
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", txt) and not con_escala:
        return float(re.sub(r"[.,]", "", txt))
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", txt):
        # "1.500 millones" o "1,500 million": separador de miles
        return float(re.sub(r"[.,]", "", txt))
    return float(txt.replace(",", "."))


def monto_usd(texto_norm: str) -> tuple[float | None, bool]:
    """(monto en dólares, convertido) del primer monto que aparece; (None, False) si no hay.

    Solo se acepta un monto con escala (millones, M, k…) o con 6 cifras o más: así no se
    confunden años, porcentajes ni precios sueltos. "$" se lee como dólar, salvo que el
    texto hable de pesos.
    """
    mejor = None
    for patron in _PATRON_MONTO:
        for m in patron.finditer(texto_norm):
            if mejor is None or m.start() < mejor.start():
                mejor = m
                break
    if mejor is None:
        return None, False
    mon = _MONEDA_COD.get(mejor.group("mon").rstrip(" "), "usd")
    if mon == "usd" and mejor.group("mon") == "$" and re.search(r"\bpesos\b", texto_norm[mejor.start():mejor.end() + 30]):
        return None, False
    esc = mejor.group("esc")
    try:
        valor = _numero(mejor.group("num"), bool(esc))
    except ValueError:
        return None, False
    if esc:
        valor *= _ESCALA_VAL.get(esc, 1)
    if valor < 50_000 or valor > 50e9:
        return None, False
    return round(valor * A_USD[mon]), mon != "usd"


# ---------------------------------------------------------------- sector (para noticias que no son del catálogo)

SECTORES_CLAVES = {
    "fintech": r"fintech|pagos?|payments?|pagamentos?|banco digital|neobank\w*|digital bank|credito|credit|lending|prestamos?|tarjetas?|cards?|wallet|billetera|remesas?|remittances?|crypto\w*|cripto\w*|stablecoins?|seguros?|insurtech|insurance|inversiones|investing|contabilidad|accounting|cambio de divisas|forex",
    "salud": r"healthtech|health|salud|saude|medic\w+|clinic\w*|hospital\w*|pacientes?|patients?|telemedicin\w+|bienestar|wellness|mental|farma\w*|pharma\w*|diagnost\w+|biotech|biotecnologia",
    "educacion": r"edtech|educacion|educacao|education|learning|aprendizaje|cursos?|courses?|estudiantes?|students?|escuelas?|schools?|universidad\w*|tutor\w*|idiomas?",
    "logistica": r"logistic\w*|logistica|delivery|entregas?|envios?|shipping|freight|fletes?|transporte|transport\w*|movilidad|mobility|mobilidade|last[- ]mile|ultima milla|supply chain|cadena de suministro|flotas?|fleet|camiones|trucks?|vehiculos?|vehicles?|autos?\b|rides?|taxi",
    "agro": r"agtech|agritech|agro\w*|agricultur\w+|agricola|farm\w*|cultivos?|crops?|alimentos?|food|foodtech|comida|restaurantes?|acuicultura|aquaculture|pesca|ganad\w+",
    "comercio": r"e-?commerce|comercio|retail|marketplace|tiendas?|stores?|shopping|compras|consumo|consumer|moda|fashion|belleza|beauty|turismo|tourism|travel|viajes?|hoteles?|ventas online|social commerce|d2c",
    "clima": r"climatech|climate|clima\w*|energ\w+|solar|renovable\w*|renewable\w*|carbon\w*|emisiones|emissions|baterias?|batter\w+|hidrogeno|hydrogen|reciclaj\w+|recycl\w+|residuos|waste|agua|water|sostenib\w+|sustainab\w+|electric vehicles?|ev charging",
    "software": r"saas|software|ia\b|ai\b|inteligencia artificial|artificial intelligence|machine learning|agents?|agentes?|llm|datos|data|cloud|nube|ciberseguridad|cybersecurity|security|rr\.? ?hh|recursos humanos|hr tech|recruit\w*|legaltech|legal|proptech|inmobiliari\w+|real estate|construction|construccion|b2b|automatiza\w+|automation|developer\w*|api",
}
_SECTOR_RE = {k: re.compile(_BORDE_I + "(?:" + v + ")" + _BORDE_D) for k, v in SECTORES_CLAVES.items()}
# primero los sectores más específicos: "app de pagos con IA" es fintech, no software
_ORDEN_SECTOR = ["fintech", "salud", "educacion", "agro", "clima", "logistica", "comercio", "software"]


def sector_de(titulo_norm: str, resumen_norm: str) -> str | None:
    """Sector probable de una noticia (por palabras clave). None si no se puede decir."""
    for texto in (titulo_norm, resumen_norm[:300]):
        puntos = {k: len(_SECTOR_RE[k].findall(texto)) for k in _ORDEN_SECTOR}
        mx = max(puntos.values())
        if mx:
            return next(k for k in _ORDEN_SECTOR if puntos[k] == mx)
    return None


# ---------------------------------------------------------------- nombre de la startup en una ronda (fuera del radar)

_VERBO_RONDA = r"(raises|raised|secures|secured|closes|closed|lands|landed|bags|nabs|snags|levanta|levanto|recauda|recaudo|obtiene|obtuvo|consigue|consiguio|cierra|cerro|capta|captou|recebe|recibe|anuncia)"
_NOMBRE_ANTES = re.compile(r"(?:^|[,:;]\s|\b(?:fintech|healthtech|edtech|agtech|startup|scaleup|plataforma|app|empresa|la|el)\s)"
                           r"(?P<n>[A-Z0-9][\w.&'+-]*(?:\s(?:[A-Z0-9][\w.&'+-]*|de|del|y)){0,3}?)\s(?:\([^)]{0,30}\)\s)?" + _VERBO_RONDA + r"\b", re.I)
_NO_NOMBRE = {"startup", "startups", "la", "el", "the", "fintech", "empresa", "peruvian", "peruana", "chilena", "mexicana", "colombiana",
              "brasileña", "brasilena", "argentina", "uruguaya", "latam", "latin american", "app", "plataforma", "it", "this", "a"}


def nombre_en_ronda(titulo: str) -> str | None:
    """Nombre probable de la startup en un titular de ronda: la palabra con mayúscula antes del verbo
    ("La fintech peruana Kambista levanta…" → "Kambista"). None si no es claro."""
    for m in _NOMBRE_ANTES.finditer(titulo):
        n = m.group("n").strip(" ,.'\"")
        palabras = n.split()
        # se queda con el tramo final que empieza con mayúscula ("startup peruana Equip" → "Equip")
        while palabras and (palabras[0].lower() in _NO_NOMBRE or not palabras[0][:1].isupper() and not palabras[0][:1].isdigit()):
            palabras = palabras[1:]
        n = " ".join(palabras)
        if n and n.lower() not in _NO_NOMBRE and len(n) <= 40:
            return n
    return None


# ---------------------------------------------------------------- duplicados

_VACIAS = set("""a an the of to in on for and or with from by at as is are was were be its it this that new how why what
says said will can could may into over after about up out more than not no your you our their his her they we
el la los las de del y o en con por para un una unos unas que se su sus es al lo como mas do da dos das um uma""".split())


def huella(titulo_norm: str) -> frozenset:
    palabras = re.findall(r"[a-z0-9]+", titulo_norm)
    return frozenset(w for w in palabras if w not in _VACIAS and len(w) > 2)


def parecidos(a: frozenset, b: frozenset, umbral: float = 0.6) -> bool:
    if not a or not b:
        return False
    inter = len(a & b)
    if inter < 3:
        return False
    if inter / len(a | b) >= umbral:
        return True
    return inter >= 5 and inter / min(len(a), len(b)) >= 0.6


def misma_ronda(a: dict, b: dict) -> bool:
    """Dos noticias de ronda cuentan la misma historia: misma startup (o nombre) y montos casi iguales."""
    na, nb = a.get("st") or a.get("nom"), b.get("st") or b.get("nom")
    if not na or not nb or normalizar(str(na)) != normalizar(str(nb)):
        return False
    ma, mb = a.get("usd"), b.get("usd")
    if ma and mb:
        return abs(ma - mb) <= 0.15 * max(ma, mb)
    return True


# ---------------------------------------------------------------- región (Perú → Latinoamérica → mundo)

REGIONES = {"pe": "Perú", "la": "Latinoamérica", "mu": "Mundo"}
PAISES_LATAM = {"AR", "BO", "BR", "CL", "CO", "CR", "CU", "DO", "EC", "GT", "HN", "MX", "NI", "PA", "PR", "PY", "SV", "UY", "VE"}


def region_pais(pais: str) -> str:
    p = (pais or "").upper()
    return "pe" if p == "PE" else ("la" if p in PAISES_LATAM else "mu")


_PERU = re.compile(
    r"\b(peru|peruan[oa]s?|lima|limen[oa]s?|callao|arequipa|cusco|cuzco|trujillo|piura|chiclayo|iquitos|huancayo|tacna|puno|"
    r"cajamarca|ayacucho|indecopi|sunat|concytec|proinnovate|startup peru|produce|pucp|unmsm|utec|ulima|upc|ucsur|"
    r"yape|plin|interbank|bcp|credicorp|intercorp|soles|s/ ?\d[\d.,]*|mypes?|kunan|utec ventures|wayra peru|pecap)\b")
_LATAM = re.compile(
    r"\b(latinoamerica\w*|latam|america latina|latin america\w*|sudamerica\w*|south america\w*|centroamerica\w*|"
    r"mexic\w+|colombi\w+|chile\w*|argentin\w+|brasil\w*|brazil\w*|brasileir\w+|ecuador\w*|bolivi\w+|uruguay\w*|paraguay\w*|venezol\w+|"
    r"costa rica|panama|guatemal\w+|hondur\w+|el salvador|nicaragu\w+|dominican\w*|puerto rico|"
    r"bogota|santiago de chile|buenos aires|sao paulo|ciudad de mexico|cdmx|monterrey|medellin|quito|montevideo|"
    r"mercado ?libre|nubank|rappi|kaszek|monashees|lavca|r\$ ?\d)\b")


_NACIONALIDAD = re.compile(
    r"\b(startups?|start-ups?|fintechs?|healthtechs?|edtechs?|agtechs?|insurtechs?|proptechs?|scale-?ups?|empresas?|emprendimientos?|unicornios?|plataformas?)\s"
    r"(peruan[oa]s?|chilen[oa]s?|mexican[oa]s?|colombian[oa]s?|argentin[oa]s?|brasilen[oa]s?|brasileir[oa]s?|uruguay[oa]s?|ecuatorian[oa]s?|"
    r"bolivian[oa]s?|paraguay[oa]s?|venezolan[oa]s?|costarricenses?|panamen[oa]s?|guatemaltec[oa]s?|dominican[oa]s?)\b")


def region_de(titulo_norm: str, resumen_norm: str, region_fuente: str | None = None, local_por_defecto: bool = False) -> str:
    """'pe', 'la' o 'mu'. Manda lo que dice la noticia; la fuente decide solo si la noticia no nombra ningún lugar
    y viene de un medio especializado de la región (LatamList, LAVCA…)."""
    texto = titulo_norm + " " + resumen_norm[:400]
    # "startup chilena X ... llega a Perú" es de Latinoamérica: manda la nacionalidad explícita del titular
    nac = _NACIONALIDAD.search(titulo_norm)
    if nac:
        return "pe" if nac.group(2).startswith("peruan") else "la"
    if _PERU.search(texto):
        return "pe"
    if _LATAM.search(texto):
        return "la"
    if local_por_defecto and region_fuente in ("pe", "la"):
        return region_fuente
    return "mu"
