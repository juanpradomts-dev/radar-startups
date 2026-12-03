"""Métricas del Radar de Startups: impulso (0-100), dinero por sector, pistas de huecos e inversionistas.

Sin red. Todo se calcula con los datos que deja radar.py; así se puede probar.
"""
from __future__ import annotations

import math
import re
import statistics
from datetime import date, timedelta

PESOS_IMPULSO = {"noticias": 0.40, "aceleracion": 0.30, "dinero": 0.30}
HISTORIA_ACELERACION = 35   # días de medición antes de comparar semanas


def percentiles(valores: dict[str, float | None]) -> dict[str, float | None]:
    """Rango percentil 0..1 de cada valor entre los no nulos (empates = promedio)."""
    vals = sorted(v for v in valores.values() if v is not None)
    n = len(vals)
    out = {}
    for k, v in valores.items():
        if v is None or n == 0:
            out[k] = None
        elif n == 1:
            out[k] = 0.5
        else:
            menores = sum(1 for x in vals if x < v)
            iguales = sum(1 for x in vals if x == v)
            out[k] = (menores + (iguales - 1) / 2) / (n - 1)
    return out


def conteo_dias(conteos: dict[str, dict[str, int]], sid: str, hoy: date, dias: int, desde: int = 0) -> int:
    """Noticias de la startup entre hoy-desde-dias (excl.) y hoy-desde (incl.)."""
    return sum(conteos.get((hoy - timedelta(days=i)).isoformat(), {}).get(sid, 0) for i in range(desde, desde + dias))


def serie_semanal(conteos, sid: str, hoy: date, semanas: int = 12) -> list[int]:
    return [conteo_dias(conteos, sid, hoy, 7, desde=7 * s) for s in range(semanas - 1, -1, -1)]


def dias_de_historia(inicio: str | None, hoy: date) -> int:
    if not inicio:
        return 0
    return max(0, (hoy - date.fromisoformat(inicio)).days)


def dinero_12m(startup: dict, hoy: date) -> tuple[int, int]:
    """(dólares revelados, rondas) del catálogo en los últimos 12 meses. Las fechas son AAAA-MM."""
    corte = (hoy - timedelta(days=365)).strftime("%Y-%m")
    usd = n = 0
    for r in startup.get("rondas", []):
        if (r.get("fecha") or "") >= corte:
            n += 1
            usd += r.get("monto_usd") or 0
    return usd, n


def impulso(startups: list[dict], conteos: dict, hoy: date, inicio: str | None = None) -> dict[str, dict]:
    """Impulso relativo 0-100 de cada startup + componentes (percentiles 0-100).

    40 % noticias en 30 días + 30 % aceleración (7 días frente a las 4 semanas previas; se activa
    con 35 días de medición) + 30 % dinero levantado en 12 meses según el catálogo
    (una ronda sin monto revelado suma algo: existe, aunque no se sepa cuánto).
    Los percentiles se calculan dentro de cada región (Perú, Latinoamérica, mundo).
    """
    historia = dias_de_historia(inicio, hoy)
    crudo = {"noticias": {}, "aceleracion": {}, "dinero": {}}
    for s in startups:
        sid = s["id"]
        crudo["noticias"][sid] = math.log1p(conteo_dias(conteos, sid, hoy, 30)) if conteos else None
        if historia >= HISTORIA_ACELERACION:
            n7 = conteo_dias(conteos, sid, hoy, 7)
            base = conteo_dias(conteos, sid, hoy, 28, desde=7) / 4
            crudo["aceleracion"][sid] = math.log((n7 + 1) / (base + 1))
        else:
            crudo["aceleracion"][sid] = None
        usd, n = dinero_12m(s, hoy)
        crudo["dinero"][sid] = math.log1p(usd / 1e5) + (0.5 if n else 0.0)
    # cada startup se compara con las de su misma región: así un gigante mundial no aplasta a una peruana
    pct: dict[str, dict] = {k: {} for k in crudo}
    grupos: dict[str, list[str]] = {}
    for s in startups:
        grupos.setdefault(s.get("reg", "mu"), []).append(s["id"])
    for ids in grupos.values():
        for k, v in crudo.items():
            pct[k].update(percentiles({i: v[i] for i in ids}))
    out = {}
    for s in startups:
        sid = s["id"]
        num = den = 0.0
        for k, w in PESOS_IMPULSO.items():
            v = pct[k][sid]
            if v is not None:
                num += w * v
                den += w
        out[sid] = {"impulso": round(100 * num / den) if den else None,
                    "componentes": {k: (None if pct[k][sid] is None else round(100 * pct[k][sid])) for k in PESOS_IMPULSO}}
    return out


def nivel_impulso(valor: int | None) -> str:
    if valor is None:
        return "sin datos"
    return "alto" if valor >= 70 else ("medio" if valor >= 40 else "bajo")


# ---------------------------------------------------------------- dinero por sector

def dinero_por_sector(rondas: list[dict], sectores: list[str], hoy: date, dias: int = 90) -> dict:
    """Rondas de noticias (ya sin duplicados) de los últimos `dias`, por sector y región (pe / la).

    Devuelve {sector: {"pe": [n, usd], "la": [n, usd]}} y totales. Solo cuenta lo que nombra un monto
    para el dinero; las rondas sin monto suman al conteo.
    """
    corte = (hoy - timedelta(days=dias)).isoformat()
    out = {k: {"pe": [0, 0], "la": [0, 0]} for k in sectores}
    sin_sector = {"pe": 0, "la": 0}
    for r in rondas:
        if r.get("d", "")[:10] < corte or r.get("reg") not in ("pe", "la"):
            continue
        sec = r.get("sec")
        if sec not in out:
            sin_sector[r["reg"]] += 1
            continue
        fila = out[sec][r["reg"]]
        fila[0] += 1
        fila[1] += r.get("usd") or 0
    return {"sectores": out, "sin_sector": sin_sector, "dias": dias}


# ---------------------------------------------------------------- pistas de huecos

def huecos(sectores: list[str], latam_yc: dict[str, int], latam_rondas: dict[str, int], peru: dict[str, int]) -> dict:
    """Pistas de huecos en Perú: sectores donde Latinoamérica se mueve mucho y Perú poco.

    - Peso en Latinoamérica = % del sector entre las startups activas de Latinoamérica en Y Combinator,
      promediado con su % entre las rondas de Latinoamérica en noticias (si hay 10 o más).
    - Presencia en Perú = startups peruanas conocidas del sector (catálogo + Y Combinator + rondas en noticias, sin repetir).
    - Es pista de hueco si está entre los 4 sectores de mayor peso en Latinoamérica, ese peso es de 5 % o más
      y su presencia en Perú es igual o menor que la mediana de los 8 sectores.
    """
    tot_yc = sum(latam_yc.get(k, 0) for k in sectores)
    tot_r = sum(latam_rondas.get(k, 0) for k in sectores)
    peso = {}
    for k in sectores:
        partes = []
        if tot_yc:
            partes.append(latam_yc.get(k, 0) / tot_yc)
        if tot_r >= 10:
            partes.append(latam_rondas.get(k, 0) / tot_r)
        peso[k] = sum(partes) / len(partes) if partes else 0.0
    mediana_pe = statistics.median([peru.get(k, 0) for k in sectores]) if sectores else 0
    top = sorted(sectores, key=lambda k: -peso[k])[:4]
    return {k: {"peso_latam": round(100 * peso[k], 1), "peru": peru.get(k, 0), "yc_latam": latam_yc.get(k, 0),
                "rondas_latam": latam_rondas.get(k, 0), "hueco": k in top and peso[k] >= 0.05 and peru.get(k, 0) <= mediana_pe}
            for k in sectores} | {"_regla": {"mediana_peru": mediana_pe, "usa_rondas": tot_r >= 10}}


# ---------------------------------------------------------------- inversionistas

_GENERICO = re.compile(r"^(inversionistas? )?([aá]ngel(es)?|angel investors?|business angels|inversionistas? (privados|individuales)|otros|varios|family offices?)( inversionistas?)?$", re.I)


def inversionistas_peru(startups: list[dict], desde_anio: int) -> list[dict]:
    """Quién invierte en startups peruanas según las rondas del catálogo desde `desde_anio`."""
    cuenta: dict[str, dict] = {}
    for s in startups:
        if s.get("reg") != "pe":
            continue
        for r in s.get("rondas", []):
            if int((r.get("fecha") or "0")[:4] or 0) < desde_anio:
                continue
            for inv in r.get("inversionistas") or []:
                # "Kunan (líder)" y "Kunan" son el mismo inversionista
                nombre = re.sub(r"\s*\((l[ií]der|lead|co-?l[ií]der)\)\s*$", "", inv.strip(), flags=re.I)
                if not nombre or _GENERICO.match(nombre):
                    continue
                clave = nombre.lower()
                e = cuenta.setdefault(clave, {"nombre": nombre, "n": 0, "startups": []})
                if s["nombre"] not in e["startups"]:
                    e["startups"].append(s["nombre"])
                    e["n"] += 1
    return sorted(cuenta.values(), key=lambda e: (-e["n"], e["nombre"].lower()))


# ---------------------------------------------------------------- cambios en 7 días

def cambios(historial: dict[str, dict[str, int | None]], hoy: date, dias: int = 7) -> dict:
    """Quién sube y quién baja de impulso frente a hace ~7 días (8 puntos o más)."""
    clave_hoy = hoy.isoformat()
    vacio = {"dias": 0, "sube": [], "baja": []}
    if clave_hoy not in historial:
        return vacio
    anteriores = sorted(d for d in historial if date.fromisoformat(d) <= hoy - timedelta(days=dias - 1))
    if not anteriores:
        return vacio
    ref = anteriores[-1]
    a, b = historial[ref], historial[clave_hoy]
    delta = sorted((v - a[k], k) for k, v in b.items() if v is not None and a.get(k) is not None)
    return {"dias": (hoy - date.fromisoformat(ref)).days,
            "sube": [{"id": k, "delta": d} for d, k in reversed(delta) if d >= 8][:5],
            "baja": [{"id": k, "delta": d} for d, k in delta if d <= -8][:5]}
