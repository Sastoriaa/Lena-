"""Pasa los movimientos de Mixamo (.fbx) al esqueleto de Lena, con el estilo de Lena.

    python movimientos.py <carpeta con los .fbx> [nombre...]

De la persona grabada sale el ritmo; las proporciones del gesto las pone RECETAS: cuánto se mueve el tronco, qué tan
pegados van los codos, qué brazos se usan. Deja en web/personaje/movimientos/<nombre>.json el giro de cada hueso,
cuadro a cuadro, medido desde los brazos en cruz: así sirve para cualquier VRM aunque sus proporciones sean otras.
"""
import json
import re
import struct
import sys
import zlib
from pathlib import Path

import numpy as np

HOMBRO, MUNECA = 0.3, 0.75  # lo más que suben el hombro y dobla la muñeca, en radianes
TIC = 46186158000  # así cuenta FBX un segundo
DESTINO = Path(__file__).parent / "web" / "personaje" / "movimientos"

# Archivo de Mixamo, trozo que sirve (segundos) y estilo:
#   torso, cabeza   cuánto del movimiento original conservan
#   brazos          cuáles vienen de la grabación; los demás los pone la postura de Lena
#   codos           lo que se abren hacia los lados (1 = como la persona); alto: hasta dónde sube el brazo (1 = vertical)
#   sacude          cuánto conserva el brazo de los vaivenes rápidos; abre: cuánto lo aparta de la cara cuando está arriba
#   ritmo           velocidad; suave: segundos en que se liman los tirones
AMBOS = ("left", "right")
NORMAL = {"torso": 0.6, "cabeza": 0.55, "brazos": AMBOS, "codos": 0.75, "alto": 0.6, "sacude": 1, "abre": 0, "ritmo": 0.9, "suave": 0.06, "cuadros": 30}
RECETAS = {
    "estirarse": ("Arm Stretching", 0, 7.6, {"torso": 0.9, "cabeza": 0.9, "codos": 1, "ritmo": 1, "suave": 0}),
    "cuello": ("Neck Stretching", 0, 3.2, {"brazos": (), "cabeza": 0.8, "ritmo": 0.75}),
    "bostezo": ("Yawn", 2.7, 6.2, {"brazos": (), "torso": 0.55, "cabeza": 0.45}),
    "mirar": ("Look Around", 0, 7.2, {"brazos": (), "torso": 0.4, "cabeza": 0.7, "suave": 0.12}),
    "saludo": ("Waving", 0, 3.1, {"brazos": ("right",), "codos": 1, "sacude": 0.45, "abre": 0.45}),
    "risa": ("Laughing", 0.9, 6, {"brazos": (), "torso": 0.28, "cabeza": 0.25, "ritmo": 1}),
    "aplauso": ("Sitting Clap", 0, 3.3, {"torso": 0.5, "cabeza": 0.5, "ritmo": 1, "suave": 0.03}),
    "hablar1": ("Talking", 0, 5.9, {}),
    "hablar2": ("Talking(1)", 0, 8, {}),
    "hablar3": ("Talking(2)", 0, 5.2, {}),
    "hablar4": ("Standing Arguing", 1, 6.8, {}),
    "sentarse": ("Stand To Sit", 0, 2.2, {"brazos": (), "torso": 0.6, "cabeza": 0.6, "ritmo": 1.2}),
    "pararse": ("Sit To Stand", 0, 2.3, {"brazos": (), "torso": 0.6, "cabeza": 0.6, "ritmo": 1.2}),
    # Una mujer escuchando en una reunión: es lo que mueve a Lena cuando «no hace nada».
    "aire": ("Having A Meeting, Female", 0, 46.6, {"brazos": (), "torso": 0.5, "cabeza": 0.45, "ritmo": 0.9, "suave": 0.15, "cuadros": 10}),
}

# Hueso del personaje: (hueso de Mixamo, de quién cuelga).
HUESOS = {
    "hips": ("Hips", None), "spine": ("Spine", "hips"), "chest": ("Spine1", "spine"), "upperChest": ("Spine2", "chest"),
    "neck": ("Neck", "upperChest"), "head": ("Head", "neck"),
}
for lado, L in (("left", "Left"), ("right", "Right")):
    HUESOS |= {
        f"{lado}Shoulder": (f"{L}Shoulder", "upperChest"), f"{lado}UpperArm": (f"{L}Arm", f"{lado}Shoulder"),
        f"{lado}LowerArm": (f"{L}ForeArm", f"{lado}UpperArm"), f"{lado}Hand": (f"{L}Hand", f"{lado}LowerArm"),
        f"{lado}UpperLeg": (f"{L}UpLeg", "hips"), f"{lado}LowerLeg": (f"{L}Leg", f"{lado}UpperLeg"),
        f"{lado}Foot": (f"{L}Foot", f"{lado}LowerLeg"), f"{lado}Toes": (f"{L}ToeBase", f"{lado}Foot"),
    }
    for dedo, D in (("Thumb", "Thumb"), ("Index", "Index"), ("Middle", "Middle"), ("Ring", "Ring"), ("Little", "Pinky")):
        padre = f"{lado}Hand"
        for i, parte in enumerate(("Metacarpal", "Proximal", "Distal") if dedo == "Thumb" else ("Proximal", "Intermediate", "Distal")):
            HUESOS[f"{lado}{dedo}{parte}"] = (f"{L}Hand{D}{i + 1}", padre)
            padre = f"{lado}{dedo}{parte}"


class Nodo:
    def __init__(self, nombre, datos, hijos):
        self.nombre, self.datos, self.hijos = nombre, datos, hijos

    def todos(self, nombre):
        return [h for h in self.hijos if h.nombre == nombre]

    def uno(self, nombre):
        return next((h for h in self.hijos if h.nombre == nombre), None)


def leer_fbx(ruta):
    b = Path(ruta).read_bytes()
    if not b.startswith(b"Kaydara FBX Binary"):
        raise SystemExit("No es un FBX binario: en Mixamo elige «FBX Binary (.fbx)».")
    cabeza = "<QQQ" if struct.unpack_from("<I", b, 23)[0] >= 7500 else "<III"
    ancho = struct.calcsize(cabeza)
    sueltos = {b"Y": "<h", b"C": "<?", b"I": "<i", b"F": "<f", b"D": "<d", b"L": "<q"}
    listas = {b"f": "<f4", b"d": "<f8", b"l": "<i8", b"i": "<i4", b"b": "<i1"}

    def nodo(p):
        fin, cuantos, _ = struct.unpack_from(cabeza, b, p)
        p += ancho
        n = b[p]
        nombre = b[p + 1:p + 1 + n].decode()
        p += 1 + n
        if not fin:
            return None, p
        datos = []
        for _ in range(cuantos):
            tipo, p = b[p:p + 1], p + 1
            if tipo in sueltos:
                datos.append(struct.unpack_from(sueltos[tipo], b, p)[0])
                p += struct.calcsize(sueltos[tipo])
            elif tipo in listas:
                _, comprimido, bytes_ = struct.unpack_from("<III", b, p)
                p += 12
                crudo = zlib.decompress(b[p:p + bytes_]) if comprimido else b[p:p + bytes_]
                datos.append(np.frombuffer(crudo, listas[tipo]))
                p += bytes_
            else:  # texto o bytes
                largo = struct.unpack_from("<I", b, p)[0]
                p += 4
                datos.append(b[p:p + largo])
                p += largo
        hijos = []
        while p < fin:
            hijo, p = nodo(p)
            if hijo is None:
                break
            hijos.append(hijo)
        return Nodo(nombre, datos, hijos), fin

    raiz, p = [], 27
    while p < len(b):
        n, p = nodo(p)
        if n is None:
            break
        raiz.append(n)
    return Nodo("", [], raiz)


# Cuaterniones [x, y, z, w]
def por(a, b):
    a, b = np.broadcast_arrays(np.asarray(a, float), np.asarray(b, float))
    (ax, ay, az, aw), (bx, by, bz, bw) = np.moveaxis(a, -1, 0), np.moveaxis(b, -1, 0)
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], -1)


def inv(q):
    return np.asarray(q, float) * [-1, -1, -1, 1]


def rotar(q, v):
    v = np.asarray(v, float)
    return por(por(q, np.concatenate([v, np.zeros((*v.shape[:-1], 1))], -1)), inv(q))[..., :3]


def euler(grados):  # orden XYZ de FBX: primero X, luego Y, luego Z
    r = np.radians(np.asarray(grados, float)) / 2
    s, c, o = np.sin(r), np.cos(r), np.zeros(np.shape(r)[:-1])
    x, y, z = (np.stack([s[..., i] if i == j else o for j in range(3)] + [c[..., i]], -1) for i in range(3))
    return por(z, por(y, x))


class Esqueleto:
    def __init__(self, ruta):
        fbx = leer_fbx(ruta)
        objetos, uniones = fbx.uno("Objects"), fbx.uno("Connections").todos("C")
        limpio = lambda n: n.datos[1].split(b"\0")[0].decode().split(":")[-1].removeprefix("mixamorig")
        self.modelos, self.padre, nombre = {}, {}, {}
        for m in objetos.todos("Model"):
            p = {q.datos[0].decode(): q.datos[4:] for q in m.uno("Properties70").hijos}
            nombre[m.datos[0]] = limpio(m)
            self.modelos[limpio(m)] = {
                "t": np.array(p.get("Lcl Translation", [0, 0, 0]), float), "r": np.array(p.get("Lcl Rotation", [0, 0, 0]), float),
                "pre": euler(p.get("PreRotation", [0, 0, 0])), "post": inv(euler(p.get("PostRotation", [0, 0, 0]))),
                "orden": p.get("RotationOrder", [0])[0], "mueve": {},
            }
        curvas = {c.datos[0]: (c.uno("KeyTime").datos[0], c.uno("KeyValueFloat").datos[0]) for c in objetos.todos("AnimationCurve")}
        nodos = {n.datos[0]: {} for n in objetos.todos("AnimationCurveNode")}
        for u in uniones:
            if u.datos[1] in curvas and u.datos[2] in nodos:
                nodos[u.datos[2]]["XYZ".index(u.datos[3].decode()[-1])] = curvas[u.datos[1]]
        for u in uniones:
            hijo, de = u.datos[1:3]
            if hijo in nombre and de in nombre:
                self.padre[nombre[hijo]] = nombre[de]
            elif hijo in nodos and de in nombre and nodos[hijo]:
                self.modelos[nombre[de]]["mueve"][u.datos[3].decode()] = nodos[hijo]

    def valores(self, hueso, cual, tiempos):
        m = self.modelos[hueso]
        fijo = m["r" if cual == "Lcl Rotation" else "t"]
        if tiempos is None:
            return fijo[None]
        c = m["mueve"].get(cual, {})
        eje = lambda k: np.interp(tiempos, c[k][0] / TIC, np.degrees(np.unwrap(np.radians(c[k][1]))) if "Rot" in cual else c[k][1])
        return np.stack([eje(k) if k in c else np.full(len(tiempos), fijo[k]) for k in range(3)], -1)

    def mundo(self, hueso, tiempos=None):
        """Giro y posición de un hueso; sin tiempos, con los brazos en cruz."""
        if hueso not in self.modelos:
            return np.array([[0, 0, 0, 1.0]]), np.zeros((1, 3))
        m = self.modelos[hueso]
        q, p = self.mundo(self.padre.get(hueso), tiempos)
        propio = por(por(m["pre"], euler(self.valores(hueso, "Lcl Rotation", tiempos))), m["post"])
        return por(q, propio), p + rotar(q, self.valores(hueso, "Lcl Translation", tiempos))


def doblar(q, tope):
    """Acerca un giro al reposo cuando pasa de `tope` radianes, sin frenarlo en seco."""
    q = q * np.where(q[:, 3:] < 0, -1, 1)
    seno = np.linalg.norm(q[:, :3], axis=-1, keepdims=True)
    angulo = 2 * np.arctan2(seno, q[:, 3:])
    nuevo = tope * np.tanh(angulo / tope) / 2
    return np.concatenate([q[:, :3] / np.maximum(seno, 1e-9) * np.sin(nuevo), np.cos(nuevo)], -1)


def potencia(q, cuanto):
    """El mismo giro, más corto."""
    q = q * np.where(q[:, 3:] < 0, -1, 1)
    seno = np.linalg.norm(q[:, :3], axis=-1, keepdims=True)
    medio = np.arctan2(seno, q[:, 3:]) * cuanto
    return np.concatenate([q[:, :3] / np.maximum(seno, 1e-9) * np.sin(medio), np.cos(medio)], -1)


def limar(v, cuadros):
    if cuadros <= 0:
        return v
    n = int(np.ceil(cuadros * 3))
    peso = np.exp(-0.5 * (np.arange(-n, n + 1) / cuadros) ** 2)
    ancho = np.pad(v, ((n, n), (0, 0)), mode="edge")
    return np.stack([np.convolve(ancho[:, k], peso / peso.sum(), "valid") for k in range(v.shape[1])], -1)


def recoger(q, lado, codos, alto):
    """Pega el codo al cuerpo y le pone techo al brazo, sin cambiar hacia dónde gira la mano."""
    s = 1 if lado == "left" else -1
    d = rotar(q, [s, 0, 0])
    n = d.copy()
    n[:, 0] = np.where(d[:, 0] * s > 0, d[:, 0] * codos, d[:, 0])
    n[:, 1] = np.where(d[:, 1] > 0, alto * np.tanh(d[:, 1] / alto), d[:, 1])
    falta = np.sqrt(np.maximum(0, 1 - n[:, 1] ** 2)) / np.maximum(1e-6, np.hypot(n[:, 0], n[:, 2]))
    n[:, 0] *= falta
    n[:, 2] *= falta
    vuelta = np.concatenate([np.cross(d, n), 1 + np.sum(d * n, -1, keepdims=True)], -1)
    return por(vuelta / np.linalg.norm(vuelta, axis=-1, keepdims=True), q)


def convertir(ruta, desde, hasta, r):
    e = Esqueleto(ruta)
    raros = [h for h in e.modelos if e.modelos[h]["orden"]]
    if raros:
        raise SystemExit(f"Orden de giro distinto en {raros}")
    cuadros = r["cuadros"]
    tiempos = np.linspace(desde, hasta, round((hasta - desde) / r["ritmo"] * cuadros) + 1)
    cambio = {}  # cuánto giró cada hueso, visto desde fuera, respecto a los brazos en cruz
    for h, (de, _) in HUESOS.items():
        if de in e.modelos:
            cambio[h] = por(e.mundo(de, tiempos)[0], inv(e.mundo(de)[0]))
    # Un personaje de anime tiene la cabeza grande y el cuello corto: con el hombro igual de arriba, se taparía la cara.
    # Y con la muñeca tan doblada, el guante atraviesa la manga.
    for lado in ("left", "right"):
        torso, hombro, codo, mano = "upperChest", f"{lado}Shoulder", f"{lado}LowerArm", f"{lado}Hand"
        muneca = doblar(por(inv(cambio[codo]), cambio[mano]), MUNECA)
        dedos = {h: por(inv(cambio[mano]), cambio[h]) for h in cambio if h.startswith(lado) and HUESOS[h][0].startswith(f"{lado.title()}Hand") and h != mano}
        cambio[hombro] = por(cambio[torso], doblar(por(inv(cambio[torso]), cambio[hombro]), HOMBRO))  # el brazo sigue apuntando igual
        cambio[mano] = por(cambio[codo], muneca)
        for h, q in dedos.items():
            cambio[h] = por(cambio[mano], q)
    giros = {}
    for h, (_, padre) in HUESOS.items():
        brazo = next((lado for lado in AMBOS if h.startswith(lado)), None)
        if h not in cambio or re.search("Leg|Foot|Toes", h) or brazo and brazo not in r["brazos"]:
            continue  # las piernas las resuelve el personaje, para que no se le despeguen los pies del suelo
        q = por(inv(cambio[padre]), cambio[h]) if padre else cambio[h]
        for i in range(1, len(q)):  # que dos cuadros seguidos nunca tomen el camino largo
            if q[i] @ q[i - 1] < 0:
                q[i] *= -1
        q = limar(q, r["suave"] * cuadros)
        if brazo:
            lento = limar(q, 0.35 * cuadros)
            q = lento + (q - lento) * r["sacude"]
        q /= np.linalg.norm(q, axis=-1, keepdims=True)
        if h.endswith("UpperArm"):
            q = recoger(q, brazo, r["codos"], r["alto"])
            s = 1 if brazo == "left" else -1
            subido = np.clip((rotar(q, [s, 0, 0])[:, 1:2] + 0.85) / 0.6, 0, 1)  # colgando, nada; de medio lado, entero
            medio = s * r["abre"] * subido / 2
            q = por(np.concatenate([np.zeros_like(medio), np.sin(medio), np.zeros_like(medio), np.cos(medio)], -1), q)
        elif not brazo:  # el tronco se cuenta desde el primer cuadro: se suma a la postura de Lena en vez de imponer otra
            medio = q.sum(0) if cuadros < 30 else q[0]
            q = potencia(por(inv(medio / np.linalg.norm(medio)), q), r["cabeza"] if h in ("neck", "head") else r["torso"])
        giros[h] = q
    quieta, cadera = e.mundo("Hips")[1], e.mundo("Hips", tiempos)[1]
    alto = quieta[0, 1] - min(e.mundo(f"{L}ToeBase")[1][0, 1] for L in ("Left", "Right"))
    baja = (cadera[:, 1] - quieta[0, 1]) / alto
    cadera = limar((cadera - (cadera.mean(0) if cuadros < 30 else cadera[0])) / alto * r["torso"], r["suave"] * cuadros)
    return giros, cadera, baja


if __name__ == "__main__":
    carpeta, *cuales = sys.argv[1:]
    DESTINO.mkdir(exist_ok=True)
    redondo = lambda v: np.round(v, 4).ravel().tolist()
    for nombre in cuales or RECETAS:
        archivo, desde, hasta, estilo = RECETAS[nombre]
        r = NORMAL | estilo
        giros, cadera, baja = convertir(Path(carpeta) / f"{archivo}.fbx", desde, hasta, r)
        datos = {"porSegundo": r["cuadros"], "cuadros": len(cadera), "huesos": {h: redondo(q) for h, q in giros.items()}}
        if nombre in ("sentarse", "pararse"):  # de 0, de pie, a 1, sentada
            hondo = baja.max() - baja  # sin rebotes: siempre hacia abajo al sentarse, siempre hacia arriba al pararse
            hondo = np.maximum.accumulate(hondo) if nombre == "sentarse" else np.maximum.accumulate(hondo[::-1])[::-1]
            datos["baja"] = redondo((hondo - hondo.min()) / np.ptp(hondo))
        else:
            datos["cadera"] = redondo(cadera)
        salida = DESTINO / f"{nombre}.json"
        salida.write_text(json.dumps(datos, separators=(",", ":")), encoding="utf-8")
        print(f"{nombre:10} {len(giros):2} huesos {len(cadera) / r['cuadros']:5.1f} s {salida.stat().st_size // 1024:4} KB")
