"""Videos con letras, cifras y figuras que se mueven, con HyperFrames: animar.py escenas|pagina|guia …

`escenas` arma uno con una plantilla. `pagina` recibe el HTML que escriba Lena siguiendo la `guia`. Todo se dibuja en este PC, con el Edge de Windows
sin ventana, y una página que intente salir a internet no se acepta.
"""

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PROGRAMAS = Path.home() / ".lena/programas"
HF = PROGRAMAS / "hyperframes/node_modules/hyperframes/dist"
GSAP = HF / "vendor/npm/gsap@3.15.0/dist/gsap.min.js"
EDGE = Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe"
SALIDA = Path.home() / "Videos/Animaciones"
MEDIDAS = {"horizontal": (1920, 1080), "vertical": (1080, 1920), "cuadrado": (1080, 1080)}
COLORES = {"oscuro": ("#14101a", "#f6eff0", "#ff4d6d"), "claro": ("#f7f3ee", "#1d1a22", "#d6336c"), "azul": ("#0b1f33", "#eef6ff", "#4dc3ff"), "verde": ("#0f241c", "#effaf3", "#5fd08a")}
SALE = re.compile(r"https?:(?!//www\.w3\.org/)|[\"'(=]\s*//\w|\b(?:fetch|sendBeacon|importScripts)\s*\(|\b(?:XMLHttpRequest|WebSocket|EventSource|RTCPeerConnection)\b|\bimport\s*\(|<(?:iframe|object|embed|base)\b|file:", re.I)

GUIA = """Una página HTML completa que es una línea de tiempo. Reglas:
- <head> con <script src="gsap.min.js"></script> (ya está en la carpeta) y los estilos. html y body miden exactamente el ancho y alto del video, sin margen y con overflow hidden.
- <body> con <div id="root" data-composition-id="main" data-start="0" data-duration="SEGUNDOS" data-width="1920" data-height="1080">. Adentro, cada elemento con id propio, class="clip", data-start y data-duration en segundos. El z-index decide qué va encima.
- Al final: const tl = gsap.timeline({paused: true}); los movimientos con tl.fromTo("#id", {desde}, {hasta, duration, ease}, segundo); y window.__timelines["main"] = tl; Nunca tl.play(), ni setTimeout, ni Math.random(), ni animaciones de CSS.
- Letras que ya están: Inter, Montserrat, Outfit, Oswald, Poppins, Playfair Display, Space Mono, Archivo Black. Solo 400, 700 y 900.
- Nada de internet: ni imágenes, ni scripts, ni letras de afuera. Las fotos de él van en `archivos` y se usan por su nombre: <img src="foto.jpg">.
- Para que se vea bien: una idea por escena, letra de 70 px o más, entradas de 0.3 a 0.6 s con ease "power3.out", salidas más cortas, y que siempre haya algo moviéndose despacio (scale de 1 a 1.04).

Ejemplo:
<!doctype html><html lang="es"><head><meta charset="utf-8"><script src="gsap.min.js"></script><style>
*{margin:0;box-sizing:border-box}html,body{width:1920px;height:1080px;overflow:hidden;background:#14101a}
#root{position:relative;width:100%;height:100%;font-family:Montserrat;color:#f6eff0}
#titulo{position:absolute;left:140px;top:400px;font-size:150px;font-weight:900}#raya{position:absolute;left:140px;top:590px;width:700px;height:12px;background:#ff4d6d;transform-origin:left}
</style></head><body><div id="root" data-composition-id="main" data-start="0" data-duration="4" data-width="1920" data-height="1080">
<h1 id="titulo" class="clip" data-start="0" data-duration="4">Hola</h1><div id="raya" class="clip" data-start="0" data-duration="4"></div></div>
<script>const tl=gsap.timeline({paused:true});tl.fromTo("#titulo",{y:60,opacity:0},{y:0,opacity:1,duration:.5,ease:"power3.out"},.2);
tl.fromTo("#raya",{scaleX:0},{scaleX:1,duration:.6,ease:"power3.inOut"},.5);window.__timelines["main"]=tl;</script></body></html>"""


def con_escenas(escenas: list[dict], formato: str, color: str) -> str:
    """Cada escena: titulo, texto, cifra (con `antes` y `despues`) o puntos."""
    ancho, alto = MEDIDAS[formato]
    fondo, letra, acento = COLORES[color]
    t, partes, mueve = 0.0, [], []
    for n, e in enumerate(escenas):
        puntos = [str(p) for p in e.get("puntos") or []][:6]
        palabras = len(f"{e.get('titulo', '')} {e.get('texto', '')} {' '.join(puntos)}".split())
        dura = float(e.get("segundos") or min(9, max(3, 1.6 + palabras * 0.33 + (1 if e.get("cifra") is not None else 0))))
        s, sin_html, dentro = f"#e{n}", lambda x: html.escape(str(x)), []
        if e.get("cifra") is not None:
            cifra = float(e["cifra"])
            decimales = min(2, len(str(e["cifra"]).split(".")[1])) if "." in str(e["cifra"]) and cifra != int(cifra) else 0
            largo = len(f"{e.get('antes', '')}{cifra:,.{decimales}f}{e.get('despues', '')}")
            grande = min((250 if formato == "horizontal" else 190) * min(ancho, alto) / 1080, (ancho - 240) / (largo * 0.66))
            dentro.append(f'<p class="cifra" style="font-size:{int(grande)}px">{sin_html(e.get("antes", ""))}<span id="c{n}">0</span>{sin_html(e.get("despues", ""))}</p>')
            mueve.append(f'{{const o={{v:0}};tl.to(o,{{v:{cifra},duration:1.4,ease:"power2.out",onUpdate:()=>{{document.getElementById("c{n}").textContent='
                         f'o.v.toLocaleString("es-CO",{{minimumFractionDigits:{decimales},maximumFractionDigits:{decimales}}})}}}},{t + 0.3:.2f});}}')
        if e.get("titulo"):
            dentro.append(f'<h1>{sin_html(e["titulo"])}</h1><i class="raya"></i>')
        if e.get("texto"):
            dentro.append(f'<p class="texto">{sin_html(e["texto"])}</p>')
        dentro += [f'<p class="punto">{sin_html(p)}</p>' for p in puntos]
        partes.append(f'<section id="e{n}" class="clip" data-start="{t:.2f}" data-duration="{dura:.2f}"><div>{"".join(dentro)}</div></section>')
        mueve.append(f'tl.fromTo("{s} div",{{scale:1}},{{scale:1.04,duration:{dura:.2f},ease:"none"}},{t:.2f});')
        for i, que in enumerate(x for x, hay in ((".cifra", e.get("cifra") is not None), ("h1", e.get("titulo")), (".texto", e.get("texto"))) if hay):
            mueve.append(f'tl.fromTo("{s} {que}",{{y:70,opacity:0}},{{y:0,opacity:1,duration:.5,ease:"power3.out"}},{t + 0.15 + i * 0.25:.2f});')
        if e.get("titulo"):
            mueve.append(f'tl.fromTo("{s} .raya",{{scaleX:0}},{{scaleX:1,duration:.6,ease:"power3.inOut"}},{t + 0.45:.2f});')
        if puntos:
            mueve.append(f'tl.fromTo("{s} .punto",{{x:-80,opacity:0}},{{x:0,opacity:1,duration:.45,ease:"power3.out",stagger:{min(0.8, (dura - 1.6) / len(puntos)):.2f}}},{t + 0.7:.2f});')
        if n < len(escenas) - 1:
            mueve.append(f'tl.to("{s}",{{opacity:0,duration:.25,ease:"power1.in"}},{t + dura - 0.27:.2f});')
        t += dura
    g = min(ancho, alto) / 1080
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><script src="gsap.min.js"></script><style>
*{{margin:0;box-sizing:border-box}}html,body{{width:{ancho}px;height:{alto}px;overflow:hidden;background:{fondo}}}
#root{{position:relative;width:100%;height:100%;font-family:Montserrat;color:{letra}}}
section{{position:absolute;inset:0;padding:{int(110 * g)}px;display:flex;align-items:center}}section div{{width:100%;transform-origin:left center}}
h1{{font-size:{int((104 if formato == 'horizontal' else 92) * g)}px;font-weight:900;line-height:1.08;text-wrap:balance}}.raya{{display:block;width:{int(260 * g)}px;height:{int(12 * g)}px;margin:{int(34 * g)}px 0;background:{acento};transform-origin:left}}
.cifra{{white-space:nowrap;font-weight:900;line-height:1;color:{acento};margin-bottom:{int(30 * g)}px;font-variant-numeric:tabular-nums}}
.texto{{font-size:{int(54 * g)}px;line-height:1.35;max-width:26em}}.punto{{font-size:{int(56 * g)}px;font-weight:700;line-height:1.25;margin:{int(26 * g)}px 0;padding-left:{int(40 * g)}px;border-left:{int(10 * g)}px solid {acento}}}
</style></head><body><div id="root" data-composition-id="main" data-start="0" data-duration="{t:.2f}" data-width="{ancho}" data-height="{alto}">
{chr(10).join(partes)}
</div><script>const tl=gsap.timeline({{paused:true}});
{chr(10).join(mueve)}
window.__timelines["main"]=tl;</script></body></html>"""


def hf(carpeta: Path, *orden: str) -> tuple[int, str]:
    entorno = os.environ | {"PATH": f"{PROGRAMAS / 'Node'};{PROGRAMAS / 'FFmpeg/bin'};{os.environ['PATH']}", "HYPERFRAMES_BROWSER_PATH": str(EDGE), "PRODUCER_RESTRICT_PAGE_NETWORK": "1"}
    entorno |= dict.fromkeys(("DO_NOT_TRACK", "HYPERFRAMES_NO_TELEMETRY", "HYPERFRAMES_NO_UPDATE_CHECK", "HYPERFRAMES_SKIP_SKILLS"), "1")
    r = subprocess.run([PROGRAMAS / "Node/node.exe", HF / "cli.js", *orden], cwd=carpeta, env=entorno, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       stdin=subprocess.DEVNULL, creationflags=0x08000000)
    return r.returncode, re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", r.stdout + r.stderr)


def hacer(nombre: str, pagina: str, archivos: list[str]) -> str:
    if m := SALE.search(pagina):
        raise SystemExit(f"Esa página intenta usar algo de afuera ({m[0].strip()[:30]}). Todo tiene que ir dentro: mira la guia.")
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", nombre).strip(" .") or "animación"
    n, base, video, carpeta = 1, nombre, SALIDA / f"{nombre}.mp4", SALIDA / "páginas" / nombre
    while carpeta.exists() or video.exists():
        n += 1
        nombre = f"{base} {n}"
        video, carpeta = SALIDA / f"{nombre}.mp4", SALIDA / "páginas" / nombre
    carpeta.mkdir(parents=True)
    (carpeta / "index.html").write_text(pagina, encoding="utf-8")
    shutil.copy(GSAP, carpeta)
    for a in archivos:
        shutil.copy(a, carpeta)
    codigo, dijo = hf(carpeta, "lint", "--json")
    errores = []
    if "{" in dijo:
        try:
            errores = [x.get("message", "")[:300] for x in json.loads(dijo[dijo.index("{"):dijo.rindex("}") + 1]).get("findings", []) if x.get("severity") == "error"]
        except (ValueError, AttributeError):
            pass
    if errores:
        shutil.rmtree(carpeta)
        raise SystemExit("La página tiene errores, corrígela y vuelve a intentar:\n- " + "\n- ".join(errores[:8]))
    codigo, dijo = hf(carpeta, "render", "-o", str(video), "--quality", "looks", "--fps", "30", "--quiet")
    if not video.exists():
        raise SystemExit(f"No se pudo dibujar: {dijo[-900:]}")
    return f"Quedó en {video} ({video.stat().st_size / 1e6:.1f} MB). Si quiere cambios, su página está en {carpeta}."


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("que", choices=("escenas", "pagina", "guia"))
    p.add_argument("--nombre", default="animación")
    p.add_argument("--contenido", default="")
    p.add_argument("--formato", choices=list(MEDIDAS), default="horizontal")
    p.add_argument("--color", choices=list(COLORES), default="oscuro")
    p.add_argument("archivos", nargs="*")
    a = p.parse_args()
    if a.que == "guia":
        return print(GUIA)
    if a.que == "pagina":
        return print(hacer(a.nombre, a.contenido, a.archivos))
    try:
        escenas = json.loads(a.contenido)
        if not isinstance(escenas, list) or not escenas or not all(isinstance(e, dict) for e in escenas):
            raise ValueError
    except ValueError:
        sys.exit('Las escenas van como una lista JSON: [{"titulo": "…", "texto": "…"}, {"cifra": 80, "despues": "%", "texto": "…"}, {"titulo": "…", "puntos": ["…", "…"]}]')
    print(hacer(a.nombre, con_escenas(escenas[:20], a.formato, a.color), a.archivos))


if __name__ == "__main__":
    main()
