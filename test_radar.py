"""Pruebas del Radar de Startups (sin red). Uso: python -m unittest -v test_radar"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import clasificar as C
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

    def test_sector_yc(self):
        self.assertEqual(R.sector_yc({"industry": "Fintech", "subindustry": "Fintech -> Payments"}), "fintech")
        self.assertEqual(R.sector_yc({"industry": "B2B", "subindustry": "B2B -> Supply Chain and Logistics"}), "logistica")
        self.assertEqual(R.sector_yc({"industry": "Consumer", "subindustry": "Consumer -> Food and Beverage"}), "agro")
        self.assertEqual(R.sector_yc({"industry": "B2B", "subindustry": "B2B -> Productivity"}), "software")


if __name__ == "__main__":
    unittest.main()
