"""Saca de Z-Anatomy un atlas ligero para el visor de Lena. Se corre una sola vez, dentro de Blender y sin ventana:

    blender -b --disable-autoexec Startup.blend -P exportar.py -- TA2.csv <carpeta de salida>

Deja un archivo por sistema con las formas, y `indice.json` con los nombres en español, inglés y latín. Los modelos son de Z-Anatomy
y BodyParts3D, con licencia CC BY-SA: el visor los nombra.
"""

import json
import re
import sys
from pathlib import Path

import bpy
import numpy as np

nombres_csv, salida = map(Path, sys.argv[sys.argv.index("--") + 1:])
salida.mkdir(parents=True, exist_ok=True)
SISTEMAS = {"1": "huesos", "3": "articulaciones", "4": "musculos", "5": "vasos", "6": "linfatico", "7": "nervios", "8": "visceras"}
_ROTULO = re.compile(r"\.(?:j|i|g|t|s|ol|or|el|er|[oe]\d+[lr])$")


def pelado(nombre: str) -> str:
    return re.sub(r"\.\d{3}$", "", re.sub(r"\.[lr](?=$|\.)", "", nombre)).strip("() ").lower()


def sistema(o):
    return next((c.name[0] for c in o.users_collection if c.name[:1] in SISTEMAS and c.name[1:2] == ":"), "")


traducidos = {}
with nombres_csv.open(encoding="utf-8-sig", errors="replace") as f:
    for linea in f:
        partes = linea.strip().strip('"').split(";")
        if len(partes) >= 5:
            traducidos.setdefault(partes[1].strip().lower(), (partes[4].strip(), partes[2].strip()))

sirven = [o for o in bpy.data.objects if o.type in ("MESH", "CURVE") and not _ROTULO.search(o.name) and sistema(o)]
for o in sirven:
    for m in list(o.modifiers):
        if m.type in ("SUBSURF", "SOLIDIFY", "NODES", "WIREFRAME", "DECIMATE"):
            o.modifiers.remove(m)
    if o.type == "CURVE":
        o.data.resolution_u, o.data.bevel_resolution = 3, 1
        o.data.render_resolution_u = 0
# Una escena solo con ellos: así Blender no calcula lo demás.
aparte = bpy.data.scenes.new("Lena")
for o in sirven:
    aparte.collection.objects.link(o)
    o.hide_viewport = False
capa = aparte.view_layers[0]
with bpy.context.temp_override(scene=aparte, view_layer=capa):
    capa.update()
    escena = capa.depsgraph
    escena.update()
    fichas, archivos = [], {s: (salida / f"{n}.bin").open("wb") for s, n in SISTEMAS.items()}
    for o in sorted(sirven, key=lambda o: o.name):
        listo = o.evaluated_get(escena)
        try:
            malla = listo.to_mesh()
        except RuntimeError:
            continue
        if not malla or not malla.polygons:
            continue
        malla.calc_loop_triangles()
        puntos = np.empty(len(malla.vertices) * 3, np.float32)
        malla.vertices.foreach_get("co", puntos)
        caras = np.empty(len(malla.loop_triangles) * 3, np.int32)
        malla.loop_triangles.foreach_get("vertices", caras)
        matriz = np.array(o.matrix_world, np.float32)
        puntos = puntos.reshape(-1, 3) @ matriz[:3, :3].T + matriz[:3, 3]
        if np.linalg.det(matriz[:3, :3]) < 0:  # reflejado: las caras quedarían al revés
            caras = caras.reshape(-1, 3)[:, ::-1].ravel()
        listo.to_mesh_clear()
        puntos = np.stack([puntos[:, 0], puntos[:, 2], -puntos[:, 1]], 1)  # Blender mide la altura en Z, y el visor en Y
        desde, hasta = puntos.min(0), puntos.max(0)
        ancho = np.maximum(hasta - desde, 1e-6)
        s, f = sistema(o), archivos[sistema(o)]
        donde = f.tell()
        f.write(((puntos - desde) / ancho * 65535).round().astype("<u2").tobytes())
        f.write(b"\0" * (-f.tell() % 4))
        f.write(caras.astype("<u4" if len(puntos) > 65535 else "<u2").tobytes())
        f.write(b"\0" * (-f.tell() % 4))
        es, latin = traducidos.get(pelado(o.name), ("", ""))
        lado = {"l": "izq", "r": "der"}.get((re.search(r"\.([lr])(?:$|\.)", o.name) or [None, ""])[1], "")
        fichas.append({"id": o.name, "es": es, "en": re.sub(r"\.[lr]$", "", o.name).strip("() "), "la": latin, "lado": lado, "de": SISTEMAS[s], "en_archivo": donde,
                       "puntos": len(puntos), "caras": len(caras), "caja": [*map(lambda x: round(float(x), 5), (*desde, *hasta))],
                       "vena": bool(re.search(r"\bveins?\b|\bvena|venous|portal", o.name, re.I)) and s == "5"})
for f in archivos.values():
    f.close()
(salida / "indice.json").write_text(json.dumps(fichas, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print("ATLAS", len(fichas), "sin español", sum(not x["es"] for x in fichas), {n: round((salida / f"{n}.bin").stat().st_size / 2**20, 1) for n in SISTEMAS.values()})
