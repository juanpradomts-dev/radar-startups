"""Pruebas del Radar de Startups (sin red). Uso: python -m unittest -v test_radar"""
import gzip
import http.server
import io
import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import clasificar as C
import fuentes as F
import metricas as M
import radar as R

RAIZ = Path(__file__).resolve().parent


def n(t):
    return C.normalizar(t)


class Catalogo(unittest.TestCase):
    def setUp(self):
        self.cat = json.loads((RAIZ / "startups.json").read_text(encoding="utf-8"))

    def test_campos_validos(self):
        ids = set()
        for s in self.cat["startups"]:
            self.assertNotIn(s["id"], ids, s["id"])
            ids.add(s["id"])
            self.assertIn(s["sector"], self.cat["sectores"], s["id"])
            self.assertIn(s["etapa"], self.cat["etapas"], s["id"])
            self.assertIn(s["pais"], self.cat["paises"], s["id"])
            self.assertLessEqual(len(s["que_hace"]), 140, s["id"])
            for c in s.get("carreras", []):
                self.assertIn(c, self.cat["carreras"], s["id"])

    def test_cada_ronda_tiene_fuente(self):
        for s in self.cat["startups"]:
            for r in s.get("rondas", []) + s.get("hitos", []):
                self.assertTrue(str(r.get("fuente", "")).startswith("http"), s["id"])
                self.assertRegex(r.get("fecha", ""), r"^\d{4}(-\d{2})?$", s["id"])

    def test_claves_compilan(self):
        for s in self.cat["startups"]:
            for c in s.get("claves", []) + s.get("contexto", []):
                re.compile(c)

    def test_ambiguas_tienen_contexto(self):
        for s in self.cat["startups"]:
            if s.get("ambiguo"):
                self.assertTrue(s.get("contexto"), s["id"])

    def test_peru_es_la_mayoria_de_la_region_cercana(self):
        pe = sum(1 for s in self.cat["startups"] if s["pais"] == "PE")
        self.assertGreaterEqual(pe, 25)


class Startups(unittest.TestCase):
    def setUp(self):
        self.comp = C.compilar_startups([
            {"id": "kambista", "nombre": "Kambista", "claves": ["\\bkambista\\b"]},
            {"id": "manzana-verde", "nombre": "Manzana Verde", "claves": ["\\bmanzana verde\\b"], "ambiguo": True,
             "contexto": ["startups?", "foodtech", "franquicias?"]},
        ])

    def test_nombre_en_titulo(self):
        self.assertEqual(C.startups_de(n("Kambista abre oficina en Bogotá"), "", self.comp), ["kambista"])

    def test_resumen_solo_si_viene_de_su_busqueda(self):
        self.assertEqual(C.startups_de(n("Fintech peruana crece"), n("Kambista anuncia..."), self.comp), [])
        self.assertEqual(C.startups_de(n("Fintech peruana crece"), n("Kambista anuncia..."), self.comp, "kambista"), ["kambista"])

    def test_nombre_ambiguo_necesita_contexto(self):
        self.assertEqual(C.startups_de(n("¿Es más saludable la manzana verde o la roja?"), "", self.comp), [])
        self.assertEqual(C.startups_de(n("La foodtech Manzana Verde abre franquicias"), "", self.comp), ["manzana-verde"])


class Tipos(unittest.TestCase):
    CASOS = [
        ("Startup peruana Equip levanta US$1.4 millones para escalar su software", "ronda"),
        ("Agent.Shop raises $2M to expand internationally", "ronda"),
        ("Fintech brasileira capta R$ 30 milhões em rodada liderada pela Kaszek", "ronda"),
        ("Kaszek, VC de LatAm, levanta US$650M para etapa temprana", "fondo"),
        ("Latin America's Largest VC Firm Kaszek Raises $650M, Focusing on Early-Stage AI Startups", "fondo"),
        ("Europe's Planet A looks beyond climate tech with new $215M fund", "fondo"),
        ("Accel-backed Foo raises $10M seed", "ronda"),
        ("Nubank adquiere startup mexicana de pagos", "adquisicion"),
        ("Startup X lays off 30% of staff", "alerta"),
        ("Rappi llega a Paraguay", "lanzamiento"),
        ("Startups peruanas, seleccionadas por Y Combinator", "premio"),
        ("Ando: la app peruana que busca premiar las caminatas de los usuarios", "otro"),
        ("LatAm Startup Funding Jumps 26% In Q3 As VCs Begin Rediscovering The Region", "otro"),
    ]

    def test_tipos(self):
        for t, esperado in self.CASOS:
            self.assertEqual(C.tipo_de(n(t), ""), esperado, t)


class Montos(unittest.TestCase):
    def test_montos(self):
        casos = [
            ("levanta US$1.4 millones", 1_400_000, False),
            ("levanta US$ 1,4 millones", 1_400_000, False),
            ("raises $2M", 2_000_000, False),
            ("closes $100 million series c", 100_000_000, False),
            ("cierra ronda de US$ 650.000", 650_000, False),
            ("zipline raises $1.5bn", 1_500_000_000, False),
            ("recauda S/ 5 millones", round(5e6 / 3.7), True),
            ("capta R$ 30 milhoes", round(30e6 / 5.4), True),
            ("12 millones de dolares", 12_000_000, False),
        ]
        for texto, valor, conv in casos:
            self.assertEqual(C.monto_usd(n(texto)), (valor, conv), texto)

    def test_no_son_montos(self):
        for texto in ("crece 25% en 2026", "su app tiene 3 millones de usuarios", "cuesta $49 al mes", "gana $ 3 millones de pesos al mes"):
            self.assertEqual(C.monto_usd(n(texto)), (None, False), texto)


class Region(unittest.TestCase):
    def test_nacionalidad_manda(self):
        self.assertEqual(C.region_de(n("Startup chilena Talana levanta US$ 8 millones y alista ingreso a Perú"), ""), "la")
        self.assertEqual(C.region_de(n("La fintech peruana Kambista recauda S/ 5 millones"), ""), "pe")

    def test_lugar(self):
        self.assertEqual(C.region_de(n("Startup de Arequipa gana concurso"), ""), "pe")
        self.assertEqual(C.region_de(n("Mexico's Kapital closes $100 million"), ""), "la")
        self.assertEqual(C.region_de(n("Aikido quadruples its valuation"), ""), "mu")

    def test_medio_especializado(self):
        self.assertEqual(C.region_de(n("IKKB raises $3M in seed round"), "", "la", True), "la")
        self.assertEqual(C.region_de(n("IKKB raises $3M in seed round"), "", "la", False), "mu")

    def test_region_por_pais(self):
        self.assertEqual([C.region_pais(p) for p in ("PE", "MX", "US")], ["pe", "la", "mu"])


class Otros(unittest.TestCase):
    def test_sector(self):
        self.assertEqual(C.sector_de(n("Fintech de pagos con IA levanta US$2M"), ""), "fintech")
        self.assertEqual(C.sector_de(n("Healthtech de telemedicina"), ""), "salud")
        self.assertIsNone(C.sector_de(n("Startup levanta ronda"), ""))

    def test_nombre_en_ronda(self):
        self.assertEqual(C.nombre_en_ronda("Startup peruana Equip levanta US$1.4 millones"), "Equip")
        self.assertEqual(C.nombre_en_ronda("Agent.Shop raises $2M to expand internationally"), "Agent.Shop")
        self.assertEqual(C.nombre_en_ronda("La fintech paisa Plenti levanta US$3 millones"), "Plenti")

    def test_ecosistema(self):
        self.assertTrue(C.es_de_startups(n("Startup peruana Tumi Robotics triplica ventas"), ""))
        self.assertFalse(C.es_de_startups(n("Primeira rodada do leilão de baterias soma R$ 14,9 bilhões"), ""))
        self.assertTrue(C.es_de_startups(n("IKKB raises $3M"), "", especializado=True))
        self.assertFalse(C.es_de_startups(n("IKKB raises $3M"), "", especializado=False))

    def test_calidad(self):
        self.assertIsNotNone(C.motivo_exclusion(n("Shopify stock is still under pressure: Is it a buy?"), "Invezz", set()))
        self.assertIsNotNone(C.motivo_exclusion(n("Duolingo is attracting investor attention"), "Zacks Investment Research", {"zacks"}))
        self.assertIsNone(C.motivo_exclusion(n("Kambista levanta ronda semilla"), "Gestión", set()))


class Metricas(unittest.TestCase):
    HOY = date(2026, 12, 3)

    def test_impulso_por_region(self):
        sts = [{"id": "a", "reg": "pe", "rondas": []}, {"id": "b", "reg": "pe", "rondas": [{"fecha": "2026-06", "monto_usd": 2e6}]},
               {"id": "gigante", "reg": "mu", "rondas": [{"fecha": "2026-06", "monto_usd": 5e9}]}]
        conteos = {self.HOY.isoformat(): {"gigante": 50, "b": 2}}
        imp = M.impulso(sts, conteos, self.HOY, "2026-12-01")
        self.assertEqual(imp["b"]["impulso"], 100)      # la mejor de Perú llega a 100 aunque el gigante tenga más
        self.assertEqual(imp["a"]["impulso"], 0)
        self.assertIsNone(imp["a"]["componentes"]["aceleracion"])  # sin 35 días de medición

    def test_dinero_12m(self):
        s = {"rondas": [{"fecha": "2026-05", "monto_usd": 1e6}, {"fecha": "2026-01", "monto_usd": None}, {"fecha": "2024-01", "monto_usd": 9e6}]}
        self.assertEqual(M.dinero_12m(s, self.HOY), (1e6, 2))

    def test_dinero_por_sector(self):
        rondas = [{"d": "2026-11-20T00:00+00:00", "reg": "pe", "sec": "fintech", "usd": 1e6},
                  {"d": "2026-11-20T00:00+00:00", "reg": "la", "sec": "fintech"},
                  {"d": "2026-11-20T00:00+00:00", "reg": "mu", "sec": "fintech", "usd": 9e9},
                  {"d": "2026-01-01T00:00+00:00", "reg": "pe", "sec": "salud", "usd": 1e6}]
        d = M.dinero_por_sector(rondas, ["fintech", "salud"], self.HOY, 90)
        self.assertEqual(d["sectores"]["fintech"], {"pe": [1, 1e6], "la": [1, 0]})
        self.assertEqual(d["sectores"]["salud"], {"pe": [0, 0], "la": [0, 0]})

    def test_huecos(self):
        secs = ["a", "b", "c", "d", "e", "f", "g", "h"]
        yc = {"a": 50, "b": 30, "c": 10, "d": 6, "e": 1, "f": 1, "g": 1, "h": 1}
        peru = {"a": 9, "b": 1, "c": 5, "d": 2, "e": 3, "f": 3, "g": 3, "h": 3}
        hz = M.huecos(secs, yc, {}, peru)
        self.assertTrue(hz["b"]["hueco"])          # mucho en la región, poco en Perú
        self.assertFalse(hz["a"]["hueco"])         # mucho en la región y mucho en Perú
        self.assertFalse(hz["e"]["hueco"])         # poco en la región

    def test_inversionistas(self):
        sts = [{"nombre": "X", "reg": "pe", "rondas": [{"fecha": "2025-01", "inversionistas": ["Salkantay Ventures (líder)", "ángeles"]}]},
               {"nombre": "Y", "reg": "pe", "rondas": [{"fecha": "2024-03", "inversionistas": ["Salkantay Ventures"]}]},
               {"nombre": "Z", "reg": "la", "rondas": [{"fecha": "2025-01", "inversionistas": ["Kaszek"]}]}]
        inv = M.inversionistas_peru(sts, 2022)
        self.assertEqual([(i["nombre"], i["n"]) for i in inv], [("Salkantay Ventures", 2)])


class Dedupe(unittest.TestCase):
    def test_misma_ronda_sin_nombre(self):
        lst = []
        a = {"id": "1", "t": "trii raises $9M Series A to expand across Latin America", "d": "2026-12-01T10:00+00:00", "reg": "la", "usd": 9_000_000}
        b = {"id": "2", "t": "L4 lidera rodada de R$ 50M na plataforma de investimentos trii", "d": "2026-12-02T10:00+00:00", "reg": "pe", "usd": 9_259_259}
        self.assertTrue(R.agregar_ronda(lst, a))
        self.assertFalse(R.agregar_ronda(lst, b))
        self.assertEqual(lst[0]["n"], 2)

    def test_rondas_distintas(self):
        lst = []
        R.agregar_ronda(lst, {"id": "1", "t": "Avra raises $6M seed", "d": "2026-12-01T10:00+00:00", "reg": "la", "usd": 6e6, "nom": "Avra"})
        R.agregar_ronda(lst, {"id": "2", "t": "Khal raises $1.8M seed round", "d": "2026-12-01T10:00+00:00", "reg": "la", "usd": 1.8e6, "nom": "Khal"})
        self.assertEqual(len(lst), 2)

    def test_mismo_monto_con_nombres_distintos(self):
        lst = []
        R.agregar_ronda(lst, {"id": "1", "t": "Fly Media raises $10M to expand in the US", "d": "2026-12-01T10:00+00:00", "reg": "la", "usd": 1e7, "nom": "Fly Media"})
        R.agregar_ronda(lst, {"id": "2", "t": "JusToken raises $10M in Series A round", "d": "2026-12-02T10:00+00:00", "reg": "la", "usd": 1e7, "nom": "JusToken"})
        self.assertEqual(len(lst), 2)


class Robots(unittest.TestCase):
    """Norma RFC 9309: sin robots.txt (4xx) se puede leer; si el servidor falla (5xx) o no responde, no."""

    def permitido(self, robots, url="https://medio.pe/economia/nota"):
        """Qué decide el radar cuando robots.txt trae eso (bytes) o falla así (excepción)."""
        with mock.patch.dict(F._ROBOTS, clear=True), mock.patch.object(F, "http_get", side_effect=[robots]):
            return F.permitido(url)

    def error(self, codigo):
        e = urllib.error.HTTPError("https://medio.pe/robots.txt", codigo, "", {}, io.BytesIO())
        self.addCleanup(e.close)
        return e

    def test_error_del_servidor_no_deja_leer(self):
        for codigo in (500, 502, 503, 504):
            self.assertFalse(self.permitido(self.error(codigo)), codigo)

    def test_sin_respuesta_no_deja_leer(self):
        for fallo in (urllib.error.URLError("no conecta"), TimeoutError("tardó demasiado"), ConnectionResetError("se cortó")):
            self.assertFalse(self.permitido(fallo), fallo)

    def test_sin_robots_se_puede_leer(self):
        for codigo in (401, 403, 404, 410):
            self.assertTrue(self.permitido(self.error(codigo)), codigo)

    def test_se_cumplen_las_reglas_del_sitio(self):
        reglas = b"User-agent: *\nDisallow: /privado/"
        self.assertTrue(self.permitido(reglas))
        self.assertFalse(self.permitido(reglas, "https://medio.pe/privado/nota"))

    def test_marca_invisible_al_inicio(self):
        """hindustantimes.com empieza su robots.txt con la marca BOM; sin quitarla se perdía su primera regla."""
        self.assertFalse(self.permitido(b"\xef\xbb\xbfUser-agent: *\nDisallow: /privado/", "https://medio.pe/privado/nota"))

    def test_el_registro_dice_que_fallo_robots(self):
        """Una fuente que se omite porque su robots.txt falla no debe figurar como prohibida: es otra causa."""
        def http_get(url, **kw):
            if url.endswith("/robots.txt"):
                raise self.error(503)
            return b"<rss><channel></channel></rss>"
        estado = {}
        with mock.patch.dict(F._ROBOTS, clear=True), mock.patch.object(F, "http_get", http_get), mock.patch.object(R, "log"):
            R.recolectar_rss([{"nombre": "Medio", "url": "https://medio.pe/feed"}], estado)
        self.assertIn("503", estado["Medio"].get("error", ""))


class Fechas(unittest.TestCase):
    """La fecha sale del propio artículo: Bing a veces la cambia."""

    @staticmethod
    def iso(d):
        return d and d.astimezone(timezone.utc).isoformat(timespec="minutes")

    def test_fecha_en_la_direccion(self):
        for direccion, dia in (
            ("https://www.animenewsnetwork.com/press-release/2023-05-18/crunchyroll-and-duolingo-partner-to-immerse-fans-and-learners-into-the-world-of-anime/.198196", "2023-05-18"),
            ("https://9to5mac.com/2026/12/17/chatgpt-apple-watch-dots-mac-menu-bar/", "2026-12-17"),
            ("https://medio.pe/economia/2026/1/5", "2026-01-05"),
            ("https://medio.pe/nota-2026-12-10.html", "2026-12-10"),
            ("https://medio.pe/2026/12/10-startups-peruanas/", None),   # «10 startups», no el día 10
            ("https://medio.pe/2026/12/kambista-crece/", None),         # falta el día
            ("https://medio.pe/2026/13/45/nota", None),                 # no existe
            ("https://medio.pe/nota/120-2026-12-1045", None),           # parte de un número
            ("https://medio.pe/nota?desde=2026-12-10", None),           # filtro, no la fecha de la nota
        ):
            d = F.fecha_en_url(direccion)
            self.assertEqual(d and d.date().isoformat(), dia, direccion)

    def test_fecha_que_declara_la_pagina(self):
        for html, fecha in (
            ('<meta property="article:published_time" content="2026-12-10T08:30:00-05:00">', "2026-12-10T13:30+00:00"),
            ("<meta content='2026-12-10T13:30:00Z' property='article:published_time'/>", "2026-12-10T13:30+00:00"),
            ('<meta itemprop="datePublished" content="2026-12-10T13:30:00Z">', "2026-12-10T13:30+00:00"),
            ('<time itemprop="datePublished" datetime="2026-12-10T13:30:00Z">hoy</time>', "2026-12-10T13:30+00:00"),
            ('{"@type": "NewsArticle", "dateModified": "2026-12-20T00:00:00Z", "datePublished" : "2026-12-10T13:30:00Z"}', "2026-12-10T13:30+00:00"),
            ('<meta property="article:published_time" content="ayer">{"datePublished":"2026-12-10T13:30:00Z"}', "2026-12-10T13:30+00:00"),
            ('<meta property="article:modified_time" content="2026-12-20T00:00:00Z">{"dateModified":"2026-12-20"}', None),
            ('{"datePublished":"1970-01-01T00:00:00Z"}', None),         # valor de relleno
            ("<p>Publicado el 10 de diciembre de 2026</p>", None),
            ("", None),
        ):
            self.assertEqual(self.iso(F.fecha_en_html(html)), fecha, html)

    def test_sin_hora_cae_el_mismo_dia_en_lima(self):
        """Andina declara la medianoche UTC, que en Lima es el día anterior: sin hora real se usa el mediodía."""
        lima = timezone(timedelta(hours=-5))
        for d in (F.fecha_en_html('{"datePublished":"2026-12-10T00:00:00Z"}'), F.fecha_en_html('{"datePublished":"2026-12-10"}'),
                  F.fecha_en_url("https://medio.pe/2026/12/10/nota")):
            self.assertEqual((d.astimezone(lima).date(), d.astimezone(timezone.utc).date()), (date(2026, 12, 10),) * 2)

    def test_que_fecha_manda(self):
        dia = lambda n: datetime(2026, 11, 17, 16, tzinfo=timezone.utc) + timedelta(days=n)
        sin_fecha, con_fecha = "https://medio.pe/nota", "https://medio.pe/2026/11/10/nota"
        for caso, direccion, articulo, esperado in (
            ("la del artículo", con_fecha, dia(-900), (dia(-900), "articulo")),
            ("sin la del artículo, la de la dirección", con_fecha, None, (datetime(2026, 11, 10, 12, tzinfo=timezone.utc), "direccion")),
            ("sin ninguna, la de Bing con su marca", sin_fecha, None, (dia(0), "sin comprobar")),
            ("el medio volvió a fechar una nota que Bing ya había visto", sin_fecha, dia(8), (dia(0), "sin comprobar")),
            ("la volvió a fechar, pero la dirección conserva el día", con_fecha, dia(8), (datetime(2026, 11, 10, 12, tzinfo=timezone.utc), "direccion")),
            ("unas horas después de Bing es normal", sin_fecha, dia(0.4), (dia(0.4), "articulo")),
        ):
            self.assertEqual(F.fecha_real(dia(0), direccion, articulo), esperado, caso)

    def test_la_hora_de_bing_es_la_del_pacifico(self):
        """8 h de atraso, o 7 h en el horario de verano de EE. UU. (del segundo domingo de marzo al primero de noviembre)."""
        for bing, real in (
            ("2026-12-19T17:05", "2026-12-20T01:05"), ("2026-10-20T10:00", "2026-10-20T17:00"),
            ("2026-11-01T01:59", "2026-11-01T08:59"), ("2026-11-01T02:00", "2026-11-01T10:00"),
            ("2027-03-14T01:59", "2027-03-14T09:59"), ("2027-03-14T03:00", "2027-03-14T10:00"),
            ("2027-11-07T01:59", "2027-11-07T08:59"), ("2027-11-07T02:00", "2027-11-07T10:00"),
        ):
            self.assertEqual(self.iso(F.de_pacifico_a_utc(datetime.fromisoformat(bing + "+00:00"))), real + "+00:00", bing)

    def test_bing_news_entrega_la_hora_corregida(self):
        nota = "<item><title>Yape crece</title><link>https://medio.pe/{}</link>{}</item>"
        rss = "<rss><channel>" + "".join(nota.format(i, fecha) for i, fecha in enumerate((
            "<pubDate>Sat, 19 Dec 2026 17:05:00 GMT</pubDate>",
            "<pubDate>Sun, 20 Dec 2026 23:00:00 GMT</pubDate>",         # corregida, caería en el futuro
            ""))) + "</channel></rss>"
        with mock.patch.object(F, "http_get", return_value=rss.encode()), \
                mock.patch.object(F, "ahora", return_value=datetime(2026, 12, 21, 3, tzinfo=timezone.utc)):
            self.assertEqual([self.iso(n["fecha"]) for n in F.bing_news("yape")],
                             ["2026-12-20T01:05+00:00", "2026-12-21T03:00+00:00", None])


class LecturaDeArticulos(unittest.TestCase):
    """Visitas a las páginas de los medios, contra un servidor local de verdad (sin internet)."""

    HTML = b'<meta property="article:published_time" content="2026-12-10T13:30:00Z">'
    FECHA = datetime(2026, 12, 10, 13, 30, tzinfo=timezone.utc)

    def setUp(self):
        prueba, candado = self, threading.Lock()
        self.paginas = {}                               # ruta: (código, cabeceras, cuerpo, segundos que tarda)
        self.pedidos, self.a_la_vez, self.maximo = [], 0, 0

        class Medio(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                with candado:
                    prueba.pedidos.append((self.path, time.monotonic()))
                    prueba.a_la_vez += 1
                    prueba.maximo = max(prueba.maximo, prueba.a_la_vez)
                pagina = prueba.paginas.get(self.path, (404,))
                codigo, cabeceras, cuerpo, tarda = pagina + (404, {}, b"", 0.02)[len(pagina):]
                time.sleep(tarda)
                with candado:
                    prueba.a_la_vez -= 1
                try:
                    self.send_response(codigo)
                    for k, v in cabeceras.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(cuerpo)
                except ConnectionError:                 # el radar cortó la lectura
                    pass

            def log_message(self, *a):
                pass

        servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Medio)
        threading.Thread(target=servidor.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        self.base = f"http://127.0.0.1:{servidor.server_port}"
        for parche in (mock.patch.dict(F._ROBOTS, clear=True), mock.patch.object(F, "PAUSA_ARTICULOS", 0)):
            parche.start()
            self.addCleanup(parche.stop)

    def rutas(self):
        return [ruta for ruta, _ in self.pedidos if ruta != "/robots.txt"]

    def test_fecha_de_cada_pagina(self):
        self.paginas = {"/con": (200, {}, self.HTML), "/sin": (200, {}, b"<p>hola</p>")}
        fechas = F.fechas_de_articulos([self.base + "/con", self.base + "/sin", self.base + "/con"])
        self.assertEqual(fechas, {self.base + "/con": self.FECHA, self.base + "/sin": None})
        self.assertEqual(self.rutas(), ["/con", "/sin"])  # la repetida no se pide dos veces

    def test_una_peticion_a_la_vez_y_con_pausa(self):
        self.paginas = {f"/{i}": (200, {}, self.HTML) for i in range(4)}
        with mock.patch.object(F, "PAUSA_ARTICULOS", 0.1):
            F.fechas_de_articulos([f"{self.base}/{i}" for i in range(4)])
        self.assertEqual((len(self.rutas()), self.maximo), (4, 1))
        horas = [h for ruta, h in self.pedidos if ruta != "/robots.txt"]
        self.assertGreaterEqual(min(b - a for a, b in zip(horas, horas[1:])), 0.1)

    def test_los_subdominios_son_el_mismo_dominio(self):
        self.assertEqual(F.dominio("https://www.gestion.pe/a"), F.dominio("https://m.gestion.pe/b"))
        self.assertNotEqual(F.dominio("https://www.forbes.com.mx/a"), F.dominio("https://www.milenio.com.mx/b"))

    def test_respeta_robots(self):
        self.paginas = {"/robots.txt": (200, {}, b"User-agent: *\nDisallow: /privado/"), "/privado/nota": (200, {}, self.HTML)}
        self.assertEqual(F.fechas_de_articulos([self.base + "/privado/nota"]), {self.base + "/privado/nota": None})
        self.assertEqual(self.rutas(), [])

    def test_si_robots_falla_no_lee_el_articulo(self):
        self.paginas = {"/robots.txt": (503,), "/nota": (200, {}, self.HTML)}
        self.assertEqual(F.fechas_de_articulos([self.base + "/nota"]), {self.base + "/nota": None})
        self.assertEqual(self.rutas(), [])

    def test_redirecciones(self):
        """Se siguen dentro del mismo dominio y si robots.txt lo permite: otro dominio puede estar atendiendo otra petición."""
        otro = self.base.replace("127.0.0.1", "localhost")
        self.paginas = {"/robots.txt": (200, {}, b"User-agent: *\nDisallow: /privado/"), "/nueva": (200, {}, self.HTML),
                        "/privado/nota": (200, {}, self.HTML), "/a": (301, {"Location": "/nueva"}),
                        "/b": (301, {"Location": otro + "/nueva"}), "/c": (301, {"Location": "/privado/nota"})}
        for ruta, fecha, pedidas in (("/a", self.FECHA, ["/a", "/nueva"]), ("/b", None, ["/b"]), ("/c", None, ["/c"])):
            self.pedidos.clear()
            self.assertEqual(F.fechas_de_articulos([self.base + ruta]), {self.base + ruta: fecha}, ruta)
            self.assertEqual(self.rutas(), pedidas)

    def test_pagina_comprimida_sin_pedirlo(self):
        self.paginas = {"/nota": (200, {"Content-Encoding": "gzip"}, gzip.compress(self.HTML))}
        self.assertEqual(F.fechas_de_articulos([self.base + "/nota"]), {self.base + "/nota": self.FECHA})

    def test_no_baja_una_pagina_enorme(self):
        self.paginas = {"/nota": (200, {}, self.HTML + b"x" * 50_000)}
        with mock.patch.object(F, "MAXIMO_PAGINA", 1000):
            self.assertEqual(len(F.leer_articulo(self.base + "/nota")), 1000)

    def test_no_insiste_con_un_sitio_que_falla(self):
        """Si un medio bloquea o falla, esta corrida no le pide más; las otras notas quedan para la siguiente."""
        self.paginas = {"/1": (403,), "/2": (200, {}, self.HTML)}
        self.assertEqual(F.fechas_de_articulos([self.base + "/1", self.base + "/2"]), {self.base + "/1": None})
        self.assertEqual(self.rutas(), ["/1"])

    def test_el_tiempo_total_tiene_tope(self):
        self.paginas = {"/lenta": (200, {}, self.HTML, 2.5), "/otra": (200, {}, self.HTML)}
        t0 = time.monotonic()
        self.assertEqual(F.fechas_de_articulos([self.base + "/lenta", self.base + "/otra"], segundos=0.4), {})
        self.assertLess(time.monotonic() - t0, 1.5)


class FechasDeBing(unittest.TestCase):
    """Desde lo que entrega Bing hasta la página: una nota vieja no puede pasar por reciente."""

    AHORA = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    # caso real: nota del 18-may-2023 que Bing entregó con fecha del 17-nov-2026
    ANIME = {"id": "d0ed1ce7a246", "t": "Crunchyroll and Duolingo Partner to Immerse Fans and Learners Into the World of Anime",
             "u": "https://www.animenewsnetwork.com/press-release/2023-05-18/crunchyroll-and-duolingo-partner-to-immerse-fans-and-learners-into-the-world-of-anime/.198196",
             "f": "Anime News Network", "d": "2026-11-17T16:00+00:00", "r": "", "tipo": "otro", "nivel": 3, "o": "bing", "st": ["duolingo"],
             "reg": "mu", "sec": "educacion", "n": 1}

    def setUp(self):
        self.cat = R.cargar_catalogo()
        self.conf = json.loads((RAIZ / "fuentes.json").read_text(encoding="utf-8"))
        self.estado, self.senales = {"inicio": "2026-12-01"}, {}
        self.declaran = {}    # dirección: fecha que dice su página (None = no la dice). Si falta, no alcanzó el tiempo de leerla
        self.visitadas = []

    def correr(self, *items, ahora=AHORA):
        def visitar(urls):
            self.visitadas += urls
            return {u: self.declaran[u] for u in urls if u in self.declaran}
        with mock.patch.object(F, "fechas_de_articulos", visitar), mock.patch.object(R, "log"):
            return R.procesar(list(items), self.cat, self.conf, self.estado, self.senales, ahora)

    def nota(self, titulo, url, fecha, **otros):
        return {"titulo": titulo, "url": url, "fecha": datetime.fromisoformat(fecha), "resumen": "", "fuente": "Medio", "origen": "bing", "nivel": 3} | otros

    def pagina(self):
        return R.datos_pagina(self.cat, self.estado, self.senales, {"yc": R.resumir_yc([])}, self.AHORA, self.conf)

    def dias_contados(self, startup):
        return {d: fila[startup] for d, fila in self.estado["conteos"].items() if fila.get(startup)}

    def test_la_nota_de_2023_no_entra_como_reciente(self):
        anime = self.nota(self.ANIME["t"], self.ANIME["u"], self.ANIME["d"], fuente=self.ANIME["f"], consulta_de="duolingo")
        self.declaran[anime["url"]] = None                     # su página no dice la fecha: solo la dirección la revela
        stats = self.correr(anime)
        self.assertEqual((stats["nuevas"], stats["viejas"]), (0, 1))
        self.assertEqual((self.senales["por_startup"].get("duolingo", []), self.senales["ultimas"]), ([], []))
        self.assertEqual(self.dias_contados("duolingo"), {})
        self.visitadas.clear()
        self.correr(anime)
        self.assertEqual(self.visitadas, [])                   # ya se sabe que es vieja: no se vuelve a visitar

    def test_la_nota_de_2023_ya_guardada_sale(self):
        otra = self.ANIME | {"id": "otra", "t": "Duolingo lanza un curso de ajedrez", "u": "https://medio.pe/ajedrez", "d": "2026-11-18T10:00+00:00"}
        self.declaran[otra["u"]] = datetime(2026, 11, 18, 18, tzinfo=timezone.utc)
        self.senales = {"por_startup": {"duolingo": [dict(self.ANIME), dict(otra)]}, "ultimas": [dict(self.ANIME), dict(otra)]}
        self.estado["conteos"] = {"2026-11-17": {"duolingo": 3, "waymo": 1}, "2026-11-18": {"duolingo": 1}}
        self.correr()
        self.assertEqual([s["id"] for s in self.senales["por_startup"]["duolingo"]], ["otra"])
        self.assertEqual([s["id"] for s in self.senales["ultimas"]], ["otra"])
        self.assertEqual(self.dias_contados("duolingo"), {"2026-11-17": 2, "2026-11-18": 1})
        self.assertEqual(self.dias_contados("waymo"), {"2026-11-17": 1})
        self.assertNotIn("Crunchyroll", json.dumps(self.pagina()))

    def test_manda_la_fecha_del_articulo(self):
        nota = self.nota("Duolingo lanza un curso de ajedrez", "https://medio.pe/ajedrez", "2026-12-01T16:00+00:00")
        self.declaran[nota["url"]] = datetime(2026, 11, 20, 22, 30, tzinfo=timezone(timedelta(hours=-5)))
        self.correr(nota)
        s = self.senales["por_startup"]["duolingo"][0]
        self.assertEqual((s["d"], s["fuente_fecha"]), ("2026-11-21T03:30+00:00", "articulo"))
        self.assertEqual(self.dias_contados("duolingo"), {"2026-11-21": 1})

    def test_sin_fecha_propia_queda_la_de_bing_marcada(self):
        catalogo = self.nota("Kavak levanta US$ 300 millones en una ronda", "https://medio.pe/kavak", "2026-12-01T16:00+00:00")
        fuera = self.nota("Startup peruana Foo levanta US$ 1 millón", "https://medio.pe/foo", "2026-12-02T16:00+00:00")
        self.declaran = {catalogo["url"]: None, fuera["url"]: None}
        self.correr(catalogo, fuera)
        self.assertEqual({s["u"]: (s["d"], s["fuente_fecha"]) for s in self.senales["ultimas"]},
                         {catalogo["url"]: ("2026-12-01T16:00+00:00", "sin comprobar"), fuera["url"]: ("2026-12-02T16:00+00:00", "sin comprobar")})
        datos = self.pagina()
        for lista in ("ultimas", "fuera", "rondas_catalogo"):
            self.assertTrue(datos[lista], lista)
            self.assertEqual({s.get("fuente_fecha") for s in datos[lista]}, {"sin comprobar"}, lista)

    def test_las_notas_de_los_feeds_no_se_visitan(self):
        """La fecha de un RSS la pone el propio medio."""
        self.correr(self.nota("Duolingo lanza un curso de ajedrez", "https://medio.pe/ajedrez", "2026-12-01T16:00+00:00", origen="rss"))
        self.assertEqual(self.visitadas, [])
        self.assertNotIn("fuente_fecha", self.senales["ultimas"][0])
        self.assertNotIn("fuente_fecha", self.pagina()["ultimas"][0])

    def test_si_no_alcanza_el_tiempo_se_revisa_en_la_siguiente(self):
        nota = self.nota("Duolingo lanza un curso de ajedrez", "https://medio.pe/ajedrez", "2026-12-01T16:00+00:00")
        self.correr(nota)
        self.assertEqual(self.pagina()["ultimas"][0]["fuente_fecha"], "sin comprobar")   # mientras tanto, la página no la da por buena
        self.declaran[nota["url"]] = datetime(2026, 11, 20, 16, tzinfo=timezone.utc)
        self.correr(nota)
        self.assertEqual([(s["d"], s["fuente_fecha"]) for s in self.senales["ultimas"]], [("2026-11-20T16:00+00:00", "articulo")])
        self.assertEqual(self.dias_contados("duolingo"), {"2026-11-20": 1})
        self.visitadas.clear()
        self.correr(nota)
        self.assertEqual(self.visitadas, [])                   # una vez comprobada, no se vuelve a visitar

    def test_rondas_y_fondos_guardados_antes(self):
        """Se guardaban sin decir si venían de Bing: se sabe por su copia en las noticias o por el nombre del medio."""
        base = {"d": "2026-11-28T16:00+00:00", "reg": "la", "sec": "fintech", "n": 1}
        vieja = "https://medio.mx/2026/02/18/"
        self.senales = {
            "ultimas": [self.ANIME | {"id": "3", "t": "Ualá levanta otra ronda", "u": vieja + "c", "f": "Gestión", "st": []}],
            "rondas": [base | {"id": "1", "t": "Foo levanta US$ 1 millón", "u": vieja + "a", "f": "Un medio de Bing"},
                       base | {"id": "2", "t": "Bar capta US$ 7 millones", "u": vieja + "b", "f": "Gestión"},
                       base | {"id": "3", "t": "Ualá levanta otra ronda", "u": vieja + "c", "f": "Gestión"}],
            "fondos": [base | {"id": "4", "t": "Nuevo fondo para startups", "u": vieja + "d", "f": "Un medio de Bing"}]}
        self.correr()
        self.assertEqual([r["id"] for r in self.senales["rondas"]], ["2"])               # la que llegó por el RSS de Gestión
        self.assertEqual((self.senales["fondos"], self.senales["ultimas"]), ([], []))

    def test_la_marca_sigue_a_la_nota_que_gana(self):
        """Si la misma historia llega de un medio de mayor nivel, su fecha reemplaza a la anterior, y la marca también."""
        titulo = "Kavak levanta US$ 300 millones en una ronda"
        de_bing = self.nota(titulo, "https://medio.pe/kavak", "2026-12-01T16:00+00:00")
        self.declaran[de_bing["url"]] = None
        self.correr(de_bing)
        self.correr(self.nota(titulo, "https://gestion.pe/kavak", "2026-12-02T10:00+00:00", origen="rss", nivel=1, fuente="Gestión"))
        s = self.senales["por_startup"]["kavak"][0]
        self.assertEqual((s["f"], s["d"], s["o"], s.get("fuente_fecha")), ("Gestión", "2026-12-02T10:00+00:00", "rss", None))

    def test_no_queda_en_el_futuro(self):
        """Con solo el día se guarda el mediodía, que a primera hora todavía no llega."""
        madrugada = self.AHORA.replace(hour=4)
        self.correr(self.nota("Duolingo lanza un curso de ajedrez", "https://medio.pe/2026/12/03/ajedrez", "2026-12-02T20:00+00:00"), ahora=madrugada)
        self.assertEqual([(s["d"], s["fuente_fecha"]) for s in self.senales["ultimas"]], [("2026-12-03T04:00+00:00", "direccion")])

    def test_la_hora_de_las_guardadas_se_corrige_una_sola_vez(self):
        """Hasta el 23-dic-2026 se guardaba la hora de Bing tal cual, 8 h atrasada. Las fechas que no son de Bing ya estaban bien."""
        casos = (  # caso, origen, qué respalda la fecha, guardada, corregida
            ("nadie más dice la fecha", "bing", "sin comprobar", "2026-11-28T17:05", "2026-11-29T01:05"),
            ("no alcanzó el tiempo de leer su artículo", "bing", None, "2026-11-28T17:05", "2026-11-29T01:05"),
            ("corregida, caería en el futuro", "bing", "sin comprobar", "2026-12-03T06:00", "2026-12-03T12:00"),
            ("la dice el artículo", "bing", "articulo", "2026-11-28T17:05", "2026-11-28T17:05"),
            ("la dice la dirección", "bing", "direccion", "2026-11-28T17:05", "2026-11-28T17:05"),
            ("la dice el medio en su RSS", "rss", None, "2026-11-28T17:05", "2026-11-28T17:05"),
        )
        notas = [self.ANIME | {"id": caso, "u": f"https://medio.pe/{i}", "o": origen, "d": antes + "+00:00"} | ({"fuente_fecha": marca} if marca else {})
                 for i, (caso, origen, marca, antes, _) in enumerate(casos)]
        copia = lambda: [dict(s) for s in notas]
        self.senales = {"por_startup": {"duolingo": copia()}, "ultimas": copia(), "rondas": copia(), "fondos": copia()}
        self.estado["conteos"] = {"2026-11-28": {"duolingo": 5}, "2026-12-03": {"duolingo": 1}}
        for corrida in (1, 2):
            self.correr()
            for nombre, lista in (("por_startup", self.senales["por_startup"]["duolingo"]), *((k, self.senales[k]) for k in ("ultimas", "rondas", "fondos"))):
                self.assertEqual({s["id"]: s["d"] for s in lista}, {caso: despues + "+00:00" for caso, *_, despues in casos}, f"{nombre}, corrida {corrida}")
                self.assertEqual({s["id"]: s.get("fuente_fecha") for s in lista}, {caso: marca for caso, _, marca, *_ in casos})
            self.assertEqual(self.dias_contados("duolingo"), {"2026-11-28": 3, "2026-11-29": 2, "2026-12-03": 1})


class Pagina(unittest.TestCase):
    """Genera la página con datos sintéticos en una carpeta temporal y revisa su JavaScript."""

    def test_pagina_completa(self):
        cat = R.cargar_catalogo()
        ahora = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
        sid = cat["startups"][0]["id"]
        items = [
            {"titulo": cat["startups"][0]["nombre"] + " levanta US$ 3 millones en ronda semilla", "url": "https://ejemplo.pe/a",
             "fecha": ahora - timedelta(hours=3), "resumen": "", "fuente": "Gestión", "origen": "rss", "nivel": 1},
            {"titulo": "Startup peruana Foo levanta US$ 1 millón", "url": "https://ejemplo.pe/b", "fecha": ahora - timedelta(days=2),
             "resumen": "", "fuente": "Andina", "origen": "rss", "nivel": 2},
        ]
        conf = json.loads((RAIZ / "fuentes.json").read_text(encoding="utf-8"))
        estado, senales = {"inicio": "2026-12-01"}, {}
        stats = R.procesar(items, cat, conf, estado, senales, ahora)
        self.assertEqual(stats["nuevas"], 2)
        self.assertEqual(stats["rondas"], 2)
        datos = R.datos_pagina(cat, estado, senales, {"yc": R.resumir_yc([])}, ahora, conf)
        st = next(s for s in datos["startups"] if s["id"] == sid)
        self.assertEqual(st["n30"], 1)
        self.assertEqual(datos["fuera"][0].get("nom"), "Foo")
        tmp = Path(tempfile.mkdtemp())
        try:
            plantilla = (RAIZ / "plantilla.html").read_text(encoding="utf-8")
            self.assertIn("/*__DATOS__*/null", plantilla)
            html = plantilla.replace("/*__DATOS__*/null", json.dumps(datos, ensure_ascii=False).replace("</", "<\\/"))
            js = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
            (tmp / "p.js").write_text(js, encoding="utf-8")
            node = shutil.which("node")
            if node:
                r = subprocess.run([node, "--check", str(tmp / "p.js")], capture_output=True, text=True, encoding="utf-8", errors="replace")
                self.assertEqual(r.returncode, 0, r.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_buscador_y_region(self):
        """El buscador reconoce cada sector por el nombre que se ve en el radar, y elegir una región sí filtra."""
        html = (RAIZ / "plantilla.html").read_text(encoding="utf-8")
        # filter(coincide) le pasa el índice como segundo dato y eso anula el filtro por región
        self.assertNotIn(".filter(coincide)", html)
        node = shutil.which("node")
        if not node:
            self.skipTest("hace falta node")
        partes = [re.search(p, html, re.S | re.M).group(0) for p in (r"^const norm = .*?;$", r"^const pais = .*?;$", r"^function coincide\(.*?^}")]
        js = ("const CAT = " + json.dumps(R.cargar_catalogo(), ensure_ascii=False) + ";\n"
              'const F = {reg: "", carrera: "", sector: "", q: "", guardados: false}, guardados = new Set();\n' + "\n".join(partes) + """
const sinHallar = Object.entries(CAT.sectores).map(([sector, v]) => [sector, v.corto || v.nombre]).filter(([sector, visto]) => {
  F.q = visto;
  return !coincide({id: "x", nombre: "x", que_hace: "", pais: "PE", sector, rondas: []});
});
console.log(JSON.stringify(sinHallar));""")
        r = subprocess.run([node, "-"], input=js, capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [])

    def test_sector_yc(self):
        self.assertEqual(R.sector_yc({"industry": "Fintech", "subindustry": "Fintech -> Payments"}), "fintech")
        self.assertEqual(R.sector_yc({"industry": "B2B", "subindustry": "B2B -> Supply Chain and Logistics"}), "logistica")
        self.assertEqual(R.sector_yc({"industry": "Consumer", "subindustry": "Consumer -> Food and Beverage"}), "agro")
        self.assertEqual(R.sector_yc({"industry": "B2B", "subindustry": "B2B -> Productivity"}), "software")


if __name__ == "__main__":
    unittest.main()
