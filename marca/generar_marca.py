"""Genera og.png (vista previa al compartir, 1200x630) e icono-180.png con un navegador sin ventana.

    python marca/generar_marca.py
Requiere Edge o Chrome (Windows) o chromium en PATH. Paleta UCSUR: naranja #F56200, azul #1D428A.
"""
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CANDIDATOS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    shutil.which("chromium") or "", shutil.which("google-chrome") or "",
]

# (ángulo, radio relativo, región, tamaño): puntos de ejemplo, no datos reales
PUNTOS = [(20, .30, "pe", 9), (35, .62, "la", 7), (70, .85, "mu", 8), (110, .45, "pe", 7), (150, .7, "la", 9), (160, .25, "pe", 6),
          (200, .55, "pe", 8), (230, .88, "mu", 7), (250, .35, "pe", 7), (290, .68, "la", 6), (320, .4, "pe", 9), (340, .9, "la", 7)]
COLOR = {"pe": "#F56200", "la": "#1D428A", "mu": "#8C9AB3"}


def radar_svg(tam: int) -> str:
    c, r = tam / 2, tam / 2 * .92
    k = tam / 420
    anillos = "".join(f'<circle cx="{c}" cy="{c}" r="{r * f:.1f}" fill="{col}" stroke="#C9D5EA" stroke-width="{1.4 * k:.1f}"/>'
                      for f, col in [(1, "#F6F9FD"), (.8, "#EEF3FB"), (.63, "#E6EDF9"), (.43, "#DCE6F7")])
    rayos = "".join(f'<line x1="{c}" y1="{c}" x2="{c + r * math.sin(math.radians(a)):.1f}" y2="{c - r * math.cos(math.radians(a)):.1f}" stroke="#fff" stroke-width="{4 * k:.1f}"/>'
                    for a in range(0, 360, 45))
    pts = "".join(f'<circle cx="{c + rr * r * math.sin(math.radians(a)):.1f}" cy="{c - rr * r * math.cos(math.radians(a)):.1f}" r="{s * k * 1.3:.1f}" fill="{COLOR[g]}" stroke="#fff" stroke-width="{2.4 * k:.1f}"/>'
                  for a, rr, g, s in PUNTOS)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" style="flex:none" width="{tam}" height="{tam}" viewBox="0 0 {tam} {tam}">'
            f'{anillos}{rayos}<circle cx="{c}" cy="{c}" r="{r * .09:.1f}" fill="#fff" stroke="#C9D5EA"/>{pts}</svg>')


def html_og() -> str:
    return f'''<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Montserrat:wght@700;800&family=Source+Sans+3:wght@400;600&display=swap" rel="stylesheet">
<style>html,body{{margin:0;width:1200px;height:630px;overflow:hidden}}
body{{background:#1D428A;font-family:"Source Sans 3",sans-serif;color:#fff;display:flex;align-items:center;gap:40px;padding:0 60px;box-sizing:border-box}}
h1{{font-family:Montserrat,sans-serif;font-weight:800;font-size:72px;line-height:1.02;margin:0 0 20px;letter-spacing:-.02em}}
h1 span{{color:#F56200}}
p{{font-size:29px;line-height:1.35;color:#D6E0F2;margin:0 0 28px;max-width:540px}}
.chips span{{display:inline-block;font-size:22px;font-weight:600;border-radius:99px;padding:8px 18px;margin:0 8px 10px 0;background:rgba(255,255,255,.12)}}
.chips b{{display:inline-block;width:12px;height:12px;border-radius:50%;margin-right:9px;vertical-align:1px}}
.r{{background:#fff;border-radius:50%;padding:14px;flex:none}}</style></head>
<body><div><h1>Radar de <span>Startups</span></h1>
<p>Qué startups se mueven en Perú y Latinoamérica, dónde entra el dinero y qué huecos quedan. Se actualiza solo.</p>
<div class="chips"><span><b style="background:#F56200"></b>Perú</span><span><b style="background:#8FB0EE"></b>Latinoamérica</span><span><b style="background:#C3CCDB"></b>Mundo</span></div></div>
<div class="r">{radar_svg(440)}</div></body></html>'''


def html_icono() -> str:
    return f'''<!doctype html><html><head><meta charset="utf-8"><style>html,body{{margin:0;width:180px;height:180px;overflow:hidden;background:#1D428A;display:grid;place-items:center}}
.r{{background:#fff;border-radius:50%;padding:6px;display:grid}}</style></head><body><div class="r">{radar_svg(150)}</div></body></html>'''


def capturar(html: str, salida: Path, ancho: int, alto: int):
    nav = next((c for c in CANDIDATOS if c and Path(c).exists()), None)
    if not nav:
        raise SystemExit("No encontré Edge, Chrome ni chromium")
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "p.html"
        f.write_text(html, encoding="utf-8")
        subprocess.run([nav, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/perfil",
                        f"--window-size={ancho},{alto}", "--virtual-time-budget=4000", f"--screenshot={salida}", f.as_uri()],
                       check=True, capture_output=True, timeout=90)
    print(salida)


if __name__ == "__main__":
    capturar(html_og(), AQUI / "og.png", 1200, 630)
    capturar(html_icono(), AQUI / "icono-180.png", 180, 180)
