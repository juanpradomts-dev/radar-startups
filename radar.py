"""Radar de Startups — recolecta noticias de startups, las mide y genera la página.

Uso:
  python radar.py                  corrida completa (red) + página en site/
  python radar.py --sin-red        solo regenera la página con los datos guardados
  python radar.py --sin-bing       omite las búsquedas en Bing News (más rápido)
  python radar.py --forzar-diario  vuelve a leer Y Combinator aunque ya se hizo hoy
  python radar.py --abrir          abre la página al terminar

Fuentes: feeds RSS de medios de startups (fuentes.json), Bing News RSS por startup y
búsquedas generales del ecosistema, y el directorio abierto de Y Combinator (yc-oss).
El catálogo base (startups.json) es editorial y cada ronda lleva su fuente.
Si una fuente cae, se conservan sus datos anteriores: la página nunca queda vacía.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import time
import webbrowser
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import clasificar as C
import fuentes as F
import metricas as M

RAIZ = Path(__file__).resolve().parent
DATOS = RAIZ / "datos"
SITE = RAIZ / "site"

RETENCION_VISTOS = 120      # días que se recuerda una URL ya contada
RETENCION_SENAL = 100       # días que una noticia se guarda (el dinero por sector mira 90)
RETENCION_CONTEOS = 400     # días de conteos diarios por startup
MAX_POR_STARTUP = 20
MAX_ULTIMAS = 160
CERCANIA = {"pe": 0, "la": 1, "mu": 2}
TIPOS_ECOSISTEMA = {"ronda", "fondo", "adquisicion", "premio", "alerta", "lanzamiento"}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def log(*a):
    print("[radar]", *a, flush=True)


def cargar(nombre: str, defecto):
    p = DATOS / nombre
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log(f"aviso: {nombre} ilegible ({e}); se empieza de cero")
    return defecto


def guardar(nombre: str, obj, compacto: bool = False):
    DATOS.mkdir(exist_ok=True)
    tmp = DATOS / (nombre + ".tmp")
    texto = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compacto else json.dumps(obj, ensure_ascii=False, indent=1)
    tmp.write_text(texto, encoding="utf-8")
    os.replace(tmp, DATOS / nombre)


def cargar_catalogo() -> dict:
    cat = json.loads((RAIZ / "startups.json").read_text(encoding="utf-8"))
    for s in cat["startups"]:
        s["reg"] = C.region_pais(s.get("pais", ""))
    return cat


# ---------------------------------------------------------------- recolección

def recolectar_rss(feeds: list[dict], estado_fuentes: dict) -> list[dict]:
    def uno(feed):
        try:
            if motivo := F.motivo_robots(feed["url"]):
                return feed, [], motivo
            return feed, F.leer_feed(feed), None
        except Exception as e:  # una fuente caída no detiene el radar
            return feed, [], f"{type(e).__name__}: {str(e)[:120]}"

    out = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for feed, items, error in ex.map(uno, feeds):
            ef = estado_fuentes.setdefault(feed["nombre"], {})
            ef["tipo"] = "rss"
            if error:
                ef["error"] = error
                ef["fallo"] = F.ahora().isoformat(timespec="minutes")
                log(f"  ✗ {feed['nombre']}: {error}")
            else:
                ef.pop("error", None)
                ef["ok"] = F.ahora().isoformat(timespec="minutes")
                ef["n"] = len(items)
            for it in items:
                it.update(origen="rss", nivel=feed.get("nivel", 2), region_fuente=feed.get("region"), local=feed.get("local", False),
                      especializado=feed.get("especializado", False))
            out.extend(items)
    return out


def recolectar_bing(startups: list[dict], busquedas: list[dict], estado_fuentes: dict, nivel1: list[str]) -> list[dict]:
    ef = estado_fuentes.setdefault("Bing News (búsquedas)", {"tipo": "busqueda"})
    if motivo := F.motivo_robots(F.BING + "test"):
        ef["error"] = motivo
        log(f"  ✗ Bing News: {motivo}; se omite")
        return []
    nivel1_norm = [n.lower() for n in nivel1]
    consultas = [(q, s["id"], s.get("reg") != "mu") for s in startups for q in s.get("bing", [])[:2]]
    consultas += [(b["q"], None, bool(b.get("local"))) for b in busquedas]
    out, fallos = [], 0
    for i, (q, sid, local) in enumerate(consultas):
        if i:
            time.sleep(1.0)
        try:
            items = F.bing_news(q, local=local)
        except Exception as e:
            fallos += 1
            log(f"  ✗ Bing «{q}»: {type(e).__name__}: {str(e)[:80]}")
            continue
        for it in items:
            f = (it.get("fuente") or "").lower()
            it.update(origen="bing", consulta_de=sid, region_fuente="pe" if local else None, especializado=sid is None,
                      nivel=1 if any(n in f for n in nivel1_norm) else 3)
        out.extend(items)
    if consultas and fallos == len(consultas):
        ef["error"] = "todas las búsquedas fallaron"
        ef["fallo"] = F.ahora().isoformat(timespec="minutes")
    else:
        ef.pop("error", None)
        ef["ok"] = F.ahora().isoformat(timespec="minutes")
        ef["n"] = len(out)
        ef["fallos"] = fallos
    return out


# ---------------------------------------------------------------- Y Combinator

def sector_yc(c: dict) -> str:
    """Sector del radar para una empresa de Y Combinator, según su industria."""
    sub = (c.get("subindustry") or c.get("industry") or "").lower()
    ind = (c.get("industry") or "").lower()
    if ind == "fintech":
        return "fintech"
    if ind == "healthcare":
        return "salud"
    if ind == "education":
        return "educacion"
    if any(x in sub for x in ("supply chain", "logistics", "transportation", "automotive", "drones", "aviation")):
        return "logistica"
    if any(x in sub for x in ("agriculture", "food and beverage")):
        return "agro"
    if any(x in sub for x in ("energy", "climate")):
        return "clima"
    if ind == "consumer" or "retail" in sub:
        return "comercio"
    return "software"


def resumir_yc(empresas: list[dict]) -> dict:
    """Lo que el radar usa de Y Combinator: Latinoamérica por sector y las empresas de Perú."""
    def es_latam(c):
        return "Latin America" in (c.get("regions") or [])
    latam = [c for c in empresas if es_latam(c)]
    peru = [c for c in latam if "Peru" in (c.get("regions") or [])]
    activas = [c for c in latam if c.get("status") in ("Active", "Public", "Acquired")]
    por_sector: dict[str, int] = {}
    for c in activas:
        k = sector_yc(c)
        por_sector[k] = por_sector.get(k, 0) + 1

    def lote_orden(c):
        b = c.get("batch") or ""
        anio = int(b[-4:]) if b[-4:].isdigit() else 0
        return (anio, {"Winter": 0, "Spring": 1, "Summer": 2, "Fall": 3}.get(b.split(" ")[0], 0), c.get("name", ""))

    def ficha(c):
        return {"nombre": c.get("name"), "lote": c.get("batch"), "estado": c.get("status"), "sector": sector_yc(c),
                "que_hace": (c.get("one_liner") or "")[:140], "url": c.get("url"), "pais": [r for r in c.get("regions", []) if r not in ("Latin America", "Remote", "Partly Remote", "Fully Remote", "America / Canada")][:1]}
    return {
        "latam_total": len(latam), "latam_activas": len(activas), "por_sector": por_sector,
        "peru": [ficha(c) for c in sorted(peru, key=lote_orden, reverse=True)],
        "recientes": [ficha(c) for c in sorted(activas, key=lote_orden, reverse=True)[:12]],
    }


def leer_yc(diario: dict, estado_fuentes: dict) -> bool:
    ef = estado_fuentes.setdefault("Y Combinator (yc-oss)", {"tipo": "diario"})
    try:
        diario["yc"] = resumir_yc(F.yc_companias())
        ef.pop("error", None)
        ef["ok"] = F.ahora().isoformat(timespec="minutes")
        return True
    except Exception as e:
        ef["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        log(f"  ✗ Y Combinator: {e}")
        return False


# ---------------------------------------------------------------- procesamiento

def puntaje(s: dict, ahora: datetime) -> float:
    base = {1: 3.0, 2: 2.0, 3: 1.0}.get(s.get("nivel", 3), 1.0)
    base += {"ronda": 1.5, "fondo": 1.0, "adquisicion": 1.2, "premio": 0.8, "alerta": 1.0, "lanzamiento": 0.6}.get(s.get("tipo"), 0.0)
    base += 1.0 if s.get("st") else 0.0
    base += 0.5 * min(s.get("n", 1) - 1, 4)
    base += {"pe": 1.5, "la": 0.8}.get(s.get("reg"), 0.0)  # prioridad a lo cercano
    edad = max(0.0, (ahora - datetime.fromisoformat(s["d"])).total_seconds() / 86400)
    return base * math.exp(-edad / 10)


def agregar_agrupando(lista: list[dict], s: dict) -> bool:
    """Añade s a la lista; si ya hay una nota casi igual (misma historia en otro medio), la agrupa."""
    h = C.huella(C.normalizar(s["t"]))
    for e in lista:
        if e["id"] == s["id"]:
            return False
        if C.parecidos(h, C.huella(C.normalizar(e["t"]))):
            e["n"] = e.get("n", 1) + 1
            otras = e.setdefault("otras", [])
            if s["f"] != e["f"] and s["f"] not in otras and len(otras) < 5:
                otras.append(s["f"])
            if CERCANIA.get(s.get("reg"), 2) < CERCANIA.get(e.get("reg"), 2):
                e["reg"] = s["reg"]
            if not e.get("usd") and s.get("usd"):
                e["usd"], e["conv"] = s["usd"], s.get("conv", False)
            if s.get("nivel", 3) < e.get("nivel", 3):  # gana el medio de mayor nivel
                e.pop("fuente_fecha", None)  # era de la fecha que se reemplaza
                for k in ("id", "t", "u", "f", "d", "fuente_fecha", "r", "i", "nivel", "o"):
                    if k in s:
                        e[k] = s[k]
                if s["f"] in otras:
                    otras.remove(s["f"])
            return False
    lista.append(s)
    return True


def agregar_ronda(rondas: list[dict], s: dict) -> bool:
    """Una ronda cuenta una vez aunque la publiquen varios medios: misma startup y monto parecido (±30 días),
    el mismo titular casi igual, o el mismo monto (±3 %) en 10 días cuando un medio no dice el nombre
    (si los dos nombres se conocen y son distintos, son rondas distintas). También sirve para los fondos nuevos."""
    d = datetime.fromisoformat(s["d"])
    h = C.huella(C.normalizar(s["t"]))
    for e in rondas:
        dias = abs((datetime.fromisoformat(e["d"]) - d).days)
        if dias > 30:
            continue
        ne, ns = e.get("st") or e.get("nom"), s.get("st") or s.get("nom")
        nombres_distintos = bool(ne and ns and C.normalizar(str(ne)) != C.normalizar(str(ns)))
        mismo_monto = (dias <= 10 and e.get("usd") and s.get("usd") and not nombres_distintos
                       and abs(e["usd"] - s["usd"]) <= 0.03 * max(e["usd"], s["usd"]))
        if e["id"] == s["id"] or mismo_monto or C.misma_ronda(e, s) or C.parecidos(h, C.huella(C.normalizar(e["t"]))):
            e["n"] = e.get("n", 1) + 1
            if not e.get("nom") and s.get("nom"):
                e["nom"] = s["nom"]
            if not e.get("usd") and s.get("usd"):
                e["usd"], e["conv"] = s["usd"], s.get("conv", False)
            if CERCANIA.get(s.get("reg"), 2) < CERCANIA.get(e.get("reg"), 2):
                e["reg"] = s["reg"]
            if not e.get("sec") and s.get("sec"):
                e["sec"] = s["sec"]
            return False
    rondas.append(s)
    return True


def comprobar_fechas(notas: list[dict], ahora: datetime) -> dict[str, tuple[str, str]]:
    """Fecha de cada nota de Bing según su propio artículo: {dirección: (fecha, de dónde sale)}.
    La que no alcanzó a leerse no aparece: queda guardada sin `fuente_fecha` y se revisa en la próxima corrida."""
    por_url = {s["u"]: s for s in notas}
    if not por_url:
        return {}
    log(f"comprobando en su página la fecha de {len(por_url)} notas de Bing…")
    leidas = F.fechas_de_articulos(list(por_url))
    fechas = {}
    for u, s in por_url.items():
        if u in leidas or F.fecha_en_url(u):
            bing = datetime.fromisoformat(s["d"])
            fecha, origen = F.fecha_real(bing, u, leidas.get(u))
            fechas[u] = (min(fecha, ahora).astimezone(timezone.utc).isoformat(timespec="minutes"), origen)
            if abs(fecha - bing) > timedelta(days=2):
                log(f"  ✎ {bing:%d-%m-%Y} → {fecha:%d-%m-%Y}: {s['t'][:90]}")
    n = Counter(origen for _, origen in fechas.values())
    log(f"fechas: {n['articulo']} del artículo · {n['direccion']} de la dirección · {n['sin comprobar']} sin comprobar · "
        f"{len(por_url) - len(fechas)} para la próxima corrida")
    return fechas


def procesar(items: list[dict], cat: dict, conf: dict, estado: dict, senales: dict, ahora: datetime) -> dict:
    startups = {s["id"]: s for s in cat["startups"]}
    compiladas = C.compilar_startups(cat["startups"])
    excluidos = {m.lower() for m in conf.get("medios_excluidos", [])}
    vistos_dict = estado.setdefault("vistos", {})
    vistos = set()
    for ids in vistos_dict.values():
        vistos.update(ids.split())
    conteos = estado.setdefault("conteos", {})
    huellas = estado.setdefault("huellas", {})
    por_s = senales.setdefault("por_startup", {})
    ultimas = senales.setdefault("ultimas", [])
    rondas = senales.setdefault("rondas", [])
    fondos = senales.setdefault("fondos", [])
    hoy = ahora.date().isoformat()
    nuevos_hoy = vistos_dict.get(hoy, "").split()
    stats = {"leidas": len(items), "nuevas": 0, "repetidas": 0, "excluidas": {}, "ajenas": 0, "viejas": 0, "del_catalogo": 0, "rondas": 0}
    limite = ahora - timedelta(days=RETENCION_SENAL)
    lim_iso = limite.isoformat(timespec="minutes")

    nuevas = []
    for it in items:
        fecha = it.get("fecha") or ahora
        if fecha > ahora + timedelta(hours=6):
            fecha = ahora
        if fecha < limite:
            stats["viejas"] += 1
            continue
        tn, rn = C.normalizar(it["titulo"]), C.normalizar(it.get("resumen", ""))
        motivo = C.motivo_exclusion(tn, it.get("fuente", ""), excluidos)
        if motivo:
            stats["excluidas"][motivo] = stats["excluidas"].get(motivo, 0) + 1
            continue
        st = C.startups_de(tn, rn, compiladas, it.get("consulta_de"))
        tipo = C.tipo_de(tn, rn)
        # sin startup del catálogo, solo entra lo que habla del ecosistema y es un hecho (ronda, fondo, premio…)
        if not st and not (C.es_de_startups(tn, rn, it.get("especializado", False)) and tipo in TIPOS_ECOSISTEMA):
            stats["ajenas"] += 1
            continue
        sid = C.id_senal(it["url"])
        if sid in vistos:
            stats["repetidas"] += 1
            continue
        vistos.add(sid)
        nuevos_hoy.append(sid)
        if st:
            reg = startups[st[0]]["reg"]
            # una startup peruana en una nota global sigue siendo noticia de Perú; una global en prensa peruana, no
            reg = min(reg, C.region_de(tn, rn), key=lambda r: CERCANIA[r]) if reg != "mu" else reg
            sec = startups[st[0]]["sector"]
        else:
            reg = C.region_de(tn, rn, it.get("region_fuente"), it.get("local", False))
            sec = C.sector_de(tn, rn)
        usd, conv = C.monto_usd(tn + " . " + rn[:300]) if tipo in ("ronda", "fondo", "adquisicion") else (None, False)
        s = {"id": sid, "t": it["titulo"], "u": it["url"], "f": it.get("fuente") or "", "d": fecha.astimezone(timezone.utc).isoformat(timespec="minutes"),
             "r": it.get("resumen", "")[:240], "i": it.get("imagen"), "tipo": tipo, "nivel": it.get("nivel", 3), "o": it["origen"],
             "st": st, "reg": reg, "sec": sec, "n": 1}
        if usd:
            s["usd"], s["conv"] = usd, conv
        if tipo == "ronda" and not st:
            s["nom"] = C.nombre_en_ronda(it["titulo"])
        if not s["i"]:
            s.pop("i")
        nuevas.append(s)

    # la fecha de Bing puede ser falsa: se comprueba en las notas nuevas y en las ya guardadas que aún no se revisaron
    guardadas = [(s, x) for x, lista in por_s.items() for s in lista] + [(s, None) for s in ultimas + rondas + fondos]
    origenes = {s["id"]: s["o"] for s, _ in guardadas if "o" in s}
    feeds = {f["nombre"] for f in conf.get("feeds", [])}
    for s, _ in guardadas:  # las rondas y fondos de antes del 22-dic-2026 no dicen si vinieron de Bing
        s.setdefault("o", origenes.get(s["id"], "rss" if s["f"] in feeds else "bing"))

    def cambiar_fecha(s: dict, x: str | None, fecha: str):
        """Corrige la fecha de una nota guardada; si es de una startup, su conteo diario se muda con ella."""
        antes, s["d"] = s["d"][:10], fecha
        if x and fecha[:10] != antes and conteos.get(antes, {}).get(x):
            conteos[antes][x] -= 1
            if fecha >= lim_iso:
                fila = conteos.setdefault(fecha[:10], {})
                fila[x] = fila.get(x, 0) + 1

    if not estado.get("bing_en_utc"):  # hasta el 23-dic-2026 la hora de Bing se guardaba atrasada: se corrige una sola vez
        for s, x in guardadas:
            if s["o"] == "bing" and s.get("fuente_fecha", "sin comprobar") == "sin comprobar":
                fecha = min(F.de_pacifico_a_utc(datetime.fromisoformat(s["d"])), ahora)
                cambiar_fecha(s, x, fecha.isoformat(timespec="minutes"))
        estado["bing_en_utc"] = True
    por_revisar = [(s, x) for s, x in guardadas if s["o"] == "bing" and "fuente_fecha" not in s]
    fechas = comprobar_fechas([s for s in nuevas if s["o"] == "bing"] + [s for s, _ in por_revisar], ahora)
    for s, x in por_revisar:
        if s["u"] in fechas:
            fecha, s["fuente_fecha"] = fechas[s["u"]]
            cambiar_fecha(s, x, fecha)

    for s in nuevas:
        if s["o"] == "bing" and s["u"] in fechas:
            s["d"], s["fuente_fecha"] = fechas[s["u"]]
        if s["d"] < lim_iso:
            stats["viejas"] += 1
            continue
        stats["nuevas"] += 1
        st, tipo, reg, fecha = s["st"], s["tipo"], s["reg"], datetime.fromisoformat(s["d"])
        dia = fecha.astimezone(timezone.utc).date().isoformat()
        h = C.huella(C.normalizar(s["t"]))
        cercanos = [(fecha.astimezone(timezone.utc).date() + timedelta(days=k)).isoformat() for k in range(-3, 4)]
        for x in st:
            stats["del_catalogo"] += 1
            agregar_agrupando(por_s.setdefault(x, []), dict(s))
            # la misma historia contada por varios medios en pocos días suma una sola vez
            if any(C.parecidos(h, frozenset(y.split())) for d in cercanos for y in huellas.get(d, {}).get(x, [])):
                stats["misma_historia"] = stats.get("misma_historia", 0) + 1
                continue
            huellas.setdefault(dia, {}).setdefault(x, []).append(" ".join(sorted(h)))
            fila = conteos.setdefault(dia, {})
            fila[x] = fila.get(x, 0) + 1
        if st or tipo in TIPOS_ECOSISTEMA:
            agregar_agrupando(ultimas, dict(s))
        if tipo == "ronda":
            r = {k: s[k] for k in ("id", "t", "u", "f", "d", "fuente_fecha", "o", "reg", "sec", "st", "n") if k in s}
            r.update({k: s[k] for k in ("usd", "conv", "nom") if k in s})
            r["st"] = st[0] if st else None
            if agregar_ronda(rondas, r):
                stats["rondas"] += 1
        if tipo == "fondo" and reg in ("pe", "la"):
            agregar_ronda(fondos, {k: s[k] for k in ("id", "t", "u", "f", "d", "fuente_fecha", "o", "reg", "n", "nivel", "usd") if k in s})

    vistos_dict[hoy] = " ".join(nuevos_hoy)
    # podas
    for d in [d for d in vistos_dict if d < (ahora.date() - timedelta(days=RETENCION_VISTOS)).isoformat()]:
        del vistos_dict[d]
    for d in [d for d in conteos if d < (ahora.date() - timedelta(days=RETENCION_CONTEOS)).isoformat()]:
        del conteos[d]
    for d in [d for d in huellas if d < (ahora.date() - timedelta(days=10)).isoformat()]:
        del huellas[d]
    for x in list(por_s):
        lst = sorted([s for s in por_s[x] if s["d"] >= lim_iso], key=lambda s: -puntaje(s, ahora))
        por_s[x] = lst[:MAX_POR_STARTUP]
    vigentes = sorted([s for s in ultimas if s["d"] >= (ahora - timedelta(days=45)).isoformat(timespec="minutes")], key=lambda s: s["d"], reverse=True)
    senales["ultimas"] = ([s for s in vigentes if s.get("reg") == "pe"][:60] + [s for s in vigentes if s.get("reg") == "la"][:60]
                          + [s for s in vigentes if s.get("reg", "mu") == "mu"][:MAX_ULTIMAS])
    senales["rondas"] = sorted([r for r in rondas if r["d"] >= lim_iso], key=lambda r: r["d"], reverse=True)[:600]
    senales["fondos"] = sorted([r for r in fondos if r["d"] >= lim_iso], key=lambda r: r["d"], reverse=True)[:40]
    return stats


# ---------------------------------------------------------------- página

def marca_fecha(s: dict) -> dict:
    """De dónde sale la fecha de una nota de Bing; mientras no se comprueba en su artículo, no se da por buena."""
    return {"fuente_fecha": s.get("fuente_fecha", "sin comprobar")} if s.get("o") == "bing" else {}


def limpiar_para_pagina(s: dict, con_st: bool = False) -> dict:
    o = {"t": s["t"], "u": s["u"], "f": s["f"], "d": s["d"], "tipo": s.get("tipo", "otro"), "reg": s.get("reg", "mu"), **marca_fecha(s)}
    for k in ("i", "usd", "conv"):
        if s.get(k):
            o[k] = s[k]
    if s.get("n", 1) > 1:
        o["n"] = s["n"]
        if s.get("otras"):
            o["otras"] = s["otras"][:4]
    if con_st and s.get("st"):
        o["st"] = s["st"][:3]
    return o


def presencia_peru(cat: dict, yc: dict, rondas: list[dict]) -> dict[str, int]:
    """Startups peruanas conocidas por sector, sin repetir nombres (catálogo + Y Combinator + rondas en noticias)."""
    nombres: dict[str, set] = {k: set() for k in cat["sectores"]}
    for s in cat["startups"]:
        if s["reg"] == "pe":
            nombres[s["sector"]].add(C.normalizar(s["nombre"]))
    for c in yc.get("peru", []):
        if c.get("estado") in ("Active", "Public", "Acquired") and c.get("sector") in nombres:
            nombres[c["sector"]].add(C.normalizar(c["nombre"] or ""))
    for r in rondas:
        if r.get("reg") == "pe" and r.get("sec") in nombres and (r.get("nom") or r.get("st")):
            nombre = r.get("nom") or next((s["nombre"] for s in cat["startups"] if s["id"] == r.get("st")), "")
            nombres[r["sec"]].add(C.normalizar(nombre))
    return {k: len(v - {""}) for k, v in nombres.items()}


def datos_pagina(cat: dict, estado: dict, senales: dict, diario: dict, ahora: datetime, conf: dict | None = None) -> dict:
    excluidos = {m.lower() for m in (conf or {}).get("medios_excluidos", [])}
    vale = lambda s: C.motivo_exclusion(C.normalizar(s["t"]), s.get("f", ""), excluidos) is None
    hoy = ahora.date()
    startups = cat["startups"]
    conteos = estado.get("conteos", {})
    inicio = estado.get("inicio")
    imp = M.impulso(startups, conteos, hoy, inicio)
    historial = estado.setdefault("historial", {})
    historial[hoy.isoformat()] = {s["id"]: imp[s["id"]]["impulso"] for s in startups}
    for d in [d for d in historial if d < (hoy - timedelta(days=RETENCION_CONTEOS)).isoformat()]:
        del historial[d]

    salida = []
    for s in startups:
        sid = s["id"]
        todas = sorted([x for x in senales.get("por_startup", {}).get(sid, []) if vale(x)], key=lambda x: -puntaje(x, ahora))[:8]
        usd12, n12 = M.dinero_12m(s, hoy)
        salida.append({
            **{k: s[k] for k in ("id", "nombre", "pais", "sector", "etapa", "que_hace") if k in s},
            **{k: s.get(k) for k in ("estado", "anio", "web", "carreras", "rondas", "hitos", "fuente_ficha", "reg")},
            "impulso": imp[sid]["impulso"], "nivel": M.nivel_impulso(imp[sid]["impulso"]), "componentes": imp[sid]["componentes"],
            "n7": M.conteo_dias(conteos, sid, hoy, 7), "n30": M.conteo_dias(conteos, sid, hoy, 30),
            "usd12": usd12, "rondas12": n12, "semanas": M.serie_semanal(conteos, sid, hoy, 12),
            "noticias": [limpiar_para_pagina(x) for x in sorted(todas, key=lambda x: x["d"], reverse=True)],
        })

    ultimas = []
    for reg, tope in (("pe", 40), ("la", 40), ("mu", 60)):
        ultimas += [limpiar_para_pagina(s, con_st=True) for s in senales.get("ultimas", []) if vale(s) and s.get("reg", "mu") == reg][:tope]

    rondas = [r for r in senales.get("rondas", []) if vale(r)]
    sectores = list(cat["sectores"])
    dinero = M.dinero_por_sector(rondas, sectores, hoy, 90)
    yc = diario.get("yc", {})
    corte180 = (hoy - timedelta(days=180)).isoformat()
    latam_rondas = {k: sum(1 for r in rondas if r.get("reg") == "la" and r.get("sec") == k and r["d"][:10] >= corte180) for k in sectores}
    hz = M.huecos(sectores, yc.get("por_sector", {}), latam_rondas, presencia_peru(cat, yc, rondas))
    corte90 = (hoy - timedelta(days=90)).isoformat()
    nombres = {s["id"]: s["nombre"] for s in startups}
    fuera = [{**{k: r[k] for k in ("t", "u", "f", "d", "reg") if k in r}, **{k: r[k] for k in ("usd", "conv", "nom", "sec") if r.get(k)}, **marca_fecha(r)}
             for r in rondas if not r.get("st") and r.get("reg") in ("pe", "la") and r["d"][:10] >= corte90][:16]
    rondas_cat = [{"st": r["st"], "nombre": nombres.get(r["st"], ""), "t": r["t"], "u": r["u"], "f": r["f"], "d": r["d"], "reg": r.get("reg"),
                   **({"usd": r["usd"], "conv": r.get("conv", False)} if r.get("usd") else {}), **marca_fecha(r)}
                  for r in rondas if r.get("st") and r["d"][:10] >= corte90][:12]

    ef = estado.get("fuentes", {})
    rss = {k: v for k, v in ef.items() if v.get("tipo") == "rss"}
    corte7 = (ahora - timedelta(days=7)).isoformat(timespec="minutes")
    vistas7 = {s["id"]: s.get("reg", "mu") for s in senales.get("ultimas", []) if s["d"] >= corte7}
    return {
        "generado": ahora.isoformat(timespec="minutes"),
        "catalogo": {k: cat[k] for k in ("sectores", "etapas", "carreras", "paises")} | {"regiones": C.REGIONES, "tipos": C.TIPOS, "revisado": cat.get("revisado")},
        "startups": salida,
        "ultimas": ultimas,
        "dinero": dinero,
        "huecos": hz,
        "inversionistas": M.inversionistas_peru(startups, hoy.year - 4)[:12],
        "fondos": [limpiar_para_pagina(f) for f in senales.get("fondos", []) if vale(f) and f["d"][:10] >= corte90][:8],
        "fuera": fuera,
        "rondas_catalogo": rondas_cat,
        "yc": yc,
        "cambios": M.cambios(historial, hoy),
        "estado": {
            "fuentes_total": len(rss), "fuentes_ok": sum(1 for v in rss.values() if not v.get("error")),
            "caidas": sorted(k for k, v in ef.items() if v.get("error")),
            "noticias_7d": len(vistas7), "pe_7d": sum(1 for r in vistas7.values() if r == "pe"), "la_7d": sum(1 for r in vistas7.values() if r == "la"),
            "rondas_90d": sum(1 for r in rondas if r["d"][:10] >= corte90 and r.get("reg") in ("pe", "la")),
            "historia_dias": M.dias_de_historia(inicio, hoy), "inicio": inicio, "yc": diario.get("fecha_yc"),
        },
    }


def construir_pagina(datos: dict) -> Path:
    plantilla = (RAIZ / "plantilla.html").read_text(encoding="utf-8")
    js = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = plantilla.replace("/*__DATOS__*/null", js)
    SITE.mkdir(exist_ok=True)
    (SITE / "index.html").write_text(html, encoding="utf-8")
    (SITE / "datos.json").write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    marca = RAIZ / "marca"
    if marca.exists():
        for f in marca.iterdir():
            if f.suffix.lower() in (".svg", ".png", ".ico", ".webmanifest"):
                shutil.copy2(f, SITE / f.name)
    (SITE / ".nojekyll").write_text("", encoding="utf-8")
    return SITE / "index.html"


# ---------------------------------------------------------------- main

def main(argv=None):
    ap = argparse.ArgumentParser(description="Radar de Startups")
    ap.add_argument("--sin-red", action="store_true")
    ap.add_argument("--sin-bing", action="store_true")
    ap.add_argument("--forzar-diario", action="store_true")
    ap.add_argument("--abrir", action="store_true")
    a = ap.parse_args(argv)

    t0 = time.time()
    cat = cargar_catalogo()
    conf = json.loads((RAIZ / "fuentes.json").read_text(encoding="utf-8"))
    estado = cargar("estado.json", {})
    senales = cargar("senales.json", {})
    diario = cargar("diario.json", {})
    ahora = F.ahora()

    if not a.sin_red:
        estado.setdefault("inicio", ahora.date().isoformat())
        ef = estado.setdefault("fuentes", {})
        log(f"leyendo {len(conf['feeds'])} feeds…")
        items = recolectar_rss(conf["feeds"], ef)
        if not a.sin_bing:
            log(f"buscando {len(cat['startups'])} startups y {len(conf.get('busquedas', []))} temas en Bing News…")
            items += recolectar_bing(cat["startups"], conf.get("busquedas", []), ef, conf.get("medios_nivel1", []))
        stats = procesar(items, cat, conf, estado, senales, ahora)
        log(f"noticias: {stats['leidas']} leídas · {stats['nuevas']} nuevas · {stats['del_catalogo']} de startups del catálogo · "
            f"{stats['rondas']} rondas nuevas · {stats['repetidas']} ya vistas · {stats['ajenas']} ajenas · {stats['viejas']} viejas · "
            f"excluidas {sum(stats['excluidas'].values())} {stats['excluidas']}")
        hoy = ahora.date().isoformat()
        if a.forzar_diario or diario.get("fecha_yc") != hoy:
            log("medición diaria: Y Combinator…")
            if leer_yc(diario, ef):
                diario["fecha_yc"] = hoy
            guardar("diario.json", diario, compacto=True)
        estado["ultima_corrida"] = ahora.isoformat(timespec="minutes")
        estado["ultimas_stats"] = stats

    datos = datos_pagina(cat, estado, senales, diario, ahora, conf)
    guardar("estado.json", estado, compacto=True)
    guardar("senales.json", senales, compacto=True)
    pagina = construir_pagina(datos)
    e = datos["estado"]
    log(f"página: {pagina} · {e['noticias_7d']} noticias en 7 días · {e['rondas_90d']} rondas en Perú y Latinoamérica (90 días) · "
        f"{e['fuentes_ok']}/{e['fuentes_total']} feeds ok · {time.time() - t0:.0f} s")
    if a.abrir:
        webbrowser.open(pagina.as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
