"""Maneja Norbanner, la barra y el escritorio que reemplazan a los de Windows.

    norbanner.py estado | panel <cual> <como> | cerrar | ir <n> | editar <si> | modo <cual> | colores <cual> | fondo <imagen>
    norbanner.py ajustes [palabra] | ajustar <clave> <valor> | poner <tipo> [--estilo x] [--lugar x] [--texto x] | quitar <tipo> | deshacer
    norbanner.py abrir | reiniciar | salir | version [lena | oficial]

Las órdenes van por el mismo mensaje de Windows que usa `norbanner shell …`, y los ajustes por su `shell.json`, con su candado: los toma en vivo.
"""

import ctypes
import json
import msvcrt
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from ctypes import wintypes
from pathlib import Path

CARPETA = Path(os.environ["APPDATA"]) / "Norbanner"
ARCHIVO, PROGRAMA = CARPETA / "shell.json", Path(os.environ["LOCALAPPDATA"]) / "Programs/Norbanner/norbanner.exe"
ANTES = Path.home() / ".lena/norbanner.json"  # cómo estaba antes de cada cambio, para volver
CUANTOS = 20
# El que trae a Lena, hecho con `norbanner/construir.py`, y el oficial que había, para poder volver.
CON_LENA, OFICIAL = Path.home() / ".lena/norbanner/norbanner.exe", Path.home() / ".lena/norbanner/oficial/norbanner.exe"
COPYDATA, ES_ORDEN = 0x4A, 0x4D55454C

PANELES = {"menu": "launcher", "tablero": "dashboard", "control": "session", "wifi": "wifi", "bluetooth": "bluetooth", "bateria": "battery", "notificaciones": "notifications"}
COMO = {"abrir": "open", "cerrar": "close", "cambiar": "toggle"}
VARIANTES = {"suave": "tonalSpot", "vivo": "vibrant", "expresivo": "expressive", "neutro": "neutral", "blanco y negro": "monochrome", "fiel": "fidelity",
             "contenido": "content", "arcoiris": "rainbow", "frutas": "fruitSalad"}
LUGARES = {"arriba izquierda": (.05, .06), "arriba": (.4, .06), "arriba derecha": (.7, .06), "izquierda": (.05, .4), "centro": (.38, .38),
           "derecha": (.7, .4), "abajo izquierda": (.05, .7), "abajo": (.4, .7)}  # abajo a la derecha está Lena
# Tipo: estilos (el primero es el de siempre) y tamaño.
WIDGETS = {"reloj": ("clock", "digital analog stacked flip neon words rings dots orbit gradient lcd outline huge liquid", (340, 160)),
           "musica": ("music", "crystal wave vinyl poster pill spectrum record front drip", (380, 180)), "letra": ("lyrics", "beautiful karaoke pop wave neon typewriter lines", (520, 320)),
           "calendario": ("calendar", "month", (280, 280)), "notas": ("notes", "paper list sticky terminal", (260, 220)), "sistema": ("system", "rings bars", (330, 150)),
           "claude": ("claude", "summary chart", (330, 180)), "texto": ("text", "plain duotone neon outline liquid", (420, 120)),
           "visualizador": ("visualizer", "bars wave circle fluid minimal pulse mouth", (380, 160)), "mascota": ("mascot", "shirt jacket", (320, 320))}
MEDIDAS = {"analog": (240, 240), "stacked": (220, 300), "words": (300, 290), "orbit": (260, 260), "huge": (680, 300), "liquid": (460, 220), "vinyl": (480, 200), "poster": (260, 380),
           "pill": (360, 84), "record": (480, 200), "front": (260, 380), "drip": (300, 540), "sticky": (240, 240), "circle": (240, 240), "pulse": (240, 240), "mouth": (400, 340)}

LADOS = ("left", "right", "top", "bottom")
SI = (True, False)
COLORES = {"rojo": "#ff3b3b", "naranja": "#ff8a1f", "amarillo": "#ffd21f", "verde": "#2ee66b", "turquesa": "#1fe0c4", "celeste": "#4cc9ff", "azul": "#2f6bff",
           "morado": "#9b4dff", "violeta": "#9b4dff", "lila": "#c39bff", "fucsia": "#ff2fd0", "rosado": "#ff7ac0", "rosa": "#ff7ac0", "blanco": "#ffffff"}
# Lo que se puede cambiar: qué es, y qué valores acepta (una lista, o el menor y el mayor).
AJUSTES = {
    "theme.mode": ("modo oscuro, claro o el de Windows", ("dark", "light", "system")), "theme.source": ("de dónde salen los colores: el fondo, Windows o uno propio", ("wallpaper", "accent", "custom")),
    "theme.sourceColor": ("el color propio, #rrggbb", "color"), "theme.variant": ("estilo de los colores", tuple(VARIANTES.values())), "theme.liquidGlass": ("todo de vidrio líquido", SI),
    "theme.glassTint": ("cuánto color tiene el vidrio", [0, 1]), "theme.glassFrame": ("cómo se ve el vidrio del marco", ("soft", "clear", "pane")), "theme.frameTransparency": ("transparencia de la barra y el marco", [0, 1]),
    "appearance.transparency.enabled": ("paneles transparentes", SI), "appearance.transparency.base": ("opacidad de los paneles", [0, 1]), "appearance.animScale": ("duración de las animaciones; 0 las quita", [0, 5]),
    "appearance.startupAnimation": ("animación al arrancar", SI), "appearance.shutdownAnimation": ("animación al apagar", SI), "appearance.neonFrame": ("luz de neón alrededor, que late con la música", SI),
    "appearance.neonColor": ("color del neón, encendido aun sin música; vacío sigue la canción", "color"), "appearance.neonIntensity": ("brillo del neón", [.2, 2]), "appearance.neonSpeed": ("velocidad del neón", [.25, 4]),
    "appearance.performance": ("max: gasta menos; balanced; visual: se ve mejor", ("max", "balanced", "visual")), "appearance.font.size.scale": ("tamaño de la letra", [.25, 4]), "appearance.rounding.scale": ("redondeo", [.25, 4]),
    "border.thickness": ("grosor del marco", [2, 60]), "border.rounding": ("redondeo del marco", [0, 80]),
    "bar.side": ("en qué lado va la barra", LADOS), "bar.style": ("estilo de la barra; los otros van sin marco", ("frame", "islands", "glass", "float", "dock")), "bar.centered": ("barra con todo en el centro", SI),
    "bar.persistent": ("barra siempre a la vista; si no, sale al acercar el mouse", SI), "bar.scale": ("tamaño de la barra", [.5, 2]), "bar.iconSize": ("tamaño de sus íconos", ("small", "medium", "large")),
    "bar.defaultTitle": ("lo que dice cuando no hay ventanas", "texto"), "bar.clock.showDate": ("fecha en el reloj", SI), "bar.clock.showSeconds": ("segundos en el reloj", SI),
    "dashboard.showOnHover": ("el tablero sale al acercar el mouse", SI), "dashboard.side": ("de qué lado sale el tablero", LADOS), "dashboard.lyrics": ("letra de la canción arriba; la busca en internet", SI),
    "dashboard.lyricsAnimation": ("cómo se mueve la letra", ("sweep", "word", "line", "fade")), "dashboard.mediaStyle": ("cómo se ve la canción", ("front", "classic")), "dashboard.performanceStyle": ("medidores del PC", ("rings", "tiles", "caelestia")),
    "launcher.side": ("de qué lado sale el menú", LADOS), "launcher.showOnHover": ("el menú sale al acercar el mouse", SI), "launcher.hotkey": ("tecla del menú", ("super", "alt+space", "ctrl+space", "none")),
    "launcher.winNumbers": ("qué hacen Windows y un número", ("apps", "desktops")), "launcher.galleryStyle": ("galería de fondos", ("cinematic", "minimal", "neon")),
    "osd.enabled": ("sus controles de volumen y brillo", SI), "osd.position": ("dónde salen", ("top", "center", "bottom")), "session.confirmPower": ("preguntar antes de apagar", SI),
    "services.useTwelveHourClock": ("reloj de 12 horas", SI), "general.replaceTaskbar": ("esconder la barra de Windows", SI), "general.reserveSpace": ("que las ventanas maximizadas no tapen el marco", SI),
    "general.language": ("idioma", ("system", "es", "en", "fr", "pt", "zh", "hi", "ar", "bn")),
    "desktop.enabled": ("su propio escritorio", SI), "desktop.icons": ("íconos en el escritorio", SI), "desktop.iconSize": ("tamaño de esos íconos", ("small", "medium", "large")),
    "desktop.musicWallpaper": ("fondo que se mueve con la música", SI)}

user32 = ctypes.WinDLL("user32")
user32.FindWindowW.restype, user32.FindWindowW.argtypes = wintypes.HWND, (wintypes.LPCWSTR, wintypes.LPCWSTR)


class _Paquete(ctypes.Structure):
    _fields_ = [("marca", ctypes.c_size_t), ("largo", wintypes.DWORD), ("datos", ctypes.c_char_p)]


user32.SendMessageTimeoutW.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, ctypes.POINTER(_Paquete), wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)


def llano(t: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c)).split())


def prendido() -> int | None:
    return user32.FindWindowW("NorbannerShellControl", None)


def mandar(orden: str) -> None:
    if not (ventana := prendido()):
        sys.exit("Norbanner no está abierto. Se abre con «abrir».")
    datos, dijo = orden.encode(), ctypes.c_size_t()
    if not user32.SendMessageTimeoutW(ventana, COPYDATA, 0, _Paquete(ES_ORDEN, len(datos), datos), 2, 2000, ctypes.byref(dijo)):
        sys.exit("Norbanner no respondió. Si sigue así, usa «reiniciar».")
    if not dijo.value:
        sys.exit("Esta versión de Norbanner no sabe hacer eso.")


# ---------- Sus ajustes ----------

def leer() -> dict:
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except FileNotFoundError:
        sys.exit("Norbanner no ha guardado ajustes todavía: hay que abrirlo una vez.")
    except ValueError:
        sys.exit("Su archivo de ajustes está dañado; no lo toco.")


def guardar(cambiar, anotar: bool = True) -> dict:
    """Con su candado, para no pisar lo que él mismo esté guardando. `cambiar` recibe los ajustes y los modifica."""
    with open(ARCHIVO.with_name("shell.json.lock"), "a+b") as candado:
        candado.seek(0)
        for _ in range(100):
            try:
                msvcrt.locking(candado.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                time.sleep(0.02)
        else:
            sys.exit("Norbanner está guardando sus ajustes. Intenta otra vez.")
        try:
            d = leer()
            antes = json.dumps(d)
            cambiar(d)
            if json.dumps(d) == antes:
                return d
            if anotar:
                viejos = historia()
                ANTES.parent.mkdir(parents=True, exist_ok=True)
                ANTES.write_text(json.dumps([*viejos, json.loads(antes)][-CUANTOS:], ensure_ascii=False), encoding="utf-8")
            nuevo = ARCHIVO.with_name("shell.json.lena")
            nuevo.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            nuevo.replace(ARCHIVO)
        finally:
            candado.seek(0)
            msvcrt.locking(candado.fileno(), msvcrt.LK_UNLCK, 1)
    if prendido():
        mandar("reload")
    return d


def historia() -> list[dict]:
    try:
        return list(json.loads(ANTES.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return []


def tomar(d: dict, clave: str):
    for parte in clave.split("."):
        d = d.get(parte, {}) if isinstance(d, dict) else {}
    return None if d == {} else d


def poner_en(d: dict, clave: str, valor) -> None:
    *camino, ultima = clave.split(".")
    for parte in camino:
        d = d.setdefault(parte, {})
    d[ultima] = valor


def valido(clave: str, valor: str):
    if clave not in AJUSTES:
        parecidas = [k for k in AJUSTES if llano(clave.split(".")[-1]) in k.lower()]
        sys.exit(f"No conozco ese ajuste. {'¿Será ' + ' o '.join(parecidas) + '?' if parecidas else 'Míralos con «ajustes».'}")
    que, acepta = AJUSTES[clave]
    dicho = llano(valor)
    if acepta == SI:
        if dicho in ("si", "true", "prender", "prendido", "activar", "1"):
            return True
        if dicho in ("no", "false", "apagar", "apagado", "quitar", "0"):
            return False
        sys.exit(f"«{que}» solo puede ser sí o no.")
    if acepta == "texto":
        return valor.strip()[:60]
    if acepta == "color":
        if dicho in ("", "vacio", "ninguno"):
            return ""
        dicho = COLORES.get(dicho, dicho)
        if not re.fullmatch(r"#?[0-9a-f]{6}", dicho):
            sys.exit(f"El color va como #rrggbb, o uno de estos: {', '.join(COLORES)}.")
        return "#" + dicho.lstrip("#")
    if isinstance(acepta, list):
        try:
            numero = float(valor.replace(",", ".").rstrip("% "))
        except ValueError:
            sys.exit(f"«{que}» es un número entre {acepta[0]} y {acepta[1]}.")
        if not acepta[0] <= numero <= acepta[1]:
            sys.exit(f"«{que}» va de {acepta[0]} a {acepta[1]}.")
        return numero
    cual = next((v for v in acepta if v.lower() == dicho), None)
    if cual is None:
        sys.exit(f"«{que}» puede ser: {', '.join(acepta)}.")
    return cual


# ---------- Lo que se le pide ----------

def estado() -> str:
    d = leer()
    puestos = [f"{w.get('kind')} {w.get('style', '')}".strip() for w in d.get("desktop", {}).get("widgets", [])]
    return json.dumps({"abierto": bool(prendido()), "modo": tomar(d, "theme.mode"), "colores": tomar(d, "theme.variant"), "salen_de": tomar(d, "theme.source"),
                       "barra": f"{tomar(d, 'bar.side')}, {tomar(d, 'bar.style')}{'' if tomar(d, 'bar.persistent') else ', escondida'}", "neon": tomar(d, "appearance.neonFrame"),
                       "rendimiento": tomar(d, "appearance.performance"), "widgets": puestos}, ensure_ascii=False)


def ajustes(palabra: str = "") -> str:
    d, busca = leer(), llano(palabra)
    hay = [f"{k} = {json.dumps(tomar(d, k), ensure_ascii=False)}: {que} ({'sí o no' if v == SI else ', '.join(v) if isinstance(v, tuple) else f'{v[0]} a {v[1]}' if isinstance(v, list) else v})"
           for k, (que, v) in AJUSTES.items() if busca in llano(f"{k} {que}")]
    return "\n".join(hay) or "No hay ninguno con esa palabra. Sin palabra, salen todos."


def ajustar(clave: str, valor: str) -> str:
    nuevo = valido(clave, valor)

    def cambiar(d):
        poner_en(d, clave, nuevo)
        if clave == "theme.sourceColor":  # si no, no se vería
            poner_en(d, "theme.source", "custom")
        if clave == "appearance.neonColor" and nuevo:
            poner_en(d, "appearance.neonFrame", True)
    guardar(cambiar)
    return f"Listo: {AJUSTES[clave][0]}, en {json.dumps(nuevo, ensure_ascii=False)}."


def colores(cual: str) -> str:
    dicho = COLORES.get(llano(cual), llano(cual))
    if re.fullmatch(r"#?[0-9a-f]{6}", dicho):
        return ajustar("theme.sourceColor", dicho)
    if dicho in ("fondo", "del fondo", "los del fondo"):
        return ajustar("theme.source", "wallpaper")
    if dicho not in VARIANTES:
        sys.exit(f"Puede ser un color #rrggbb, «fondo», o un estilo: {', '.join(VARIANTES)}.")
    return ajustar("theme.variant", VARIANTES[dicho])


def fondo(imagen: str) -> str:
    p = Path(imagen)
    if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".bmp", ".webp"):
        sys.exit("El fondo tiene que ser una imagen.")
    mandar(f"wallpaper set {p}")
    return "Listo, cambié el fondo."


def tipo(cual: str) -> str:
    if llano(cual) not in WIDGETS:
        sys.exit(f"Puede ser: {', '.join(WIDGETS)}.")
    return llano(cual)


def poner(cual: str, estilo: str, lugar: str, texto: str) -> str:
    clase, estilos, medida = WIDGETS[tipo(cual)]
    estilo = llano(estilo) or estilos.split()[0]
    if estilo not in estilos.split():
        sys.exit(f"Ese estilo no existe. Hay: {estilos}.")
    if clase == "text" and not texto.strip():
        sys.exit("Falta qué debe decir.")
    x, y = LUGARES.get(llano(lugar), (None, None))
    ancho, alto = MEDIDAS.get(estilo, medida)
    if clase == "text":
        renglones = texto.strip().splitlines()
        ancho, alto = min(900, max(300, 17 * max(map(len, renglones)))), max(80, 46 * len(renglones))

    def cambiar(d):
        lista = d.setdefault("desktop", {}).setdefault("widgets", [])
        igual = next((w for w in lista if w.get("kind") == clase and (clase != "text" or w.get("text") == texto.strip())), None)
        w = igual if igual is not None else {"kind": clase}
        w |= {"style": estilo, "width": float(ancho), "height": float(alto)} | ({"text": texto.strip()[:600]} if clase == "text" else {})
        if x is not None or igual is None:
            w |= {"x": x if x is not None else .4, "y": y if y is not None else .06}
        if igual is None:
            lista.append(w)
    guardar(cambiar)
    return f"Listo, puse {cual} en el escritorio."


def quitar(cual: str) -> str:
    clase, habia = WIDGETS[tipo(cual)][0], [0]

    def cambiar(d):
        lista = d.get("desktop", {}).get("widgets", [])
        habia[0] = len(lista)
        lista[:] = [w for w in lista if w.get("kind") != clase]
        habia[0] -= len(lista)
    guardar(cambiar)
    return f"Listo, quité {cual} del escritorio." if habia[0] else f"No había {cual} en el escritorio."


def deshacer() -> str:
    viejos = historia()
    if not viejos:
        sys.exit("No le he cambiado nada a Norbanner.")

    def cambiar(d):
        # Lo que él haya movido después (íconos, programas fijos) no se toca.
        for clave in AJUSTES:
            if (v := tomar(viejos[-1], clave)) is not None:
                poner_en(d, clave, v)
        d.setdefault("desktop", {})["widgets"] = viejos[-1].get("desktop", {}).get("widgets", [])
    guardar(cambiar, anotar=False)
    ANTES.write_text(json.dumps(viejos[:-1], ensure_ascii=False), encoding="utf-8")
    return "Listo, quedó como estaba."


def abrir() -> str:
    if prendido():
        return "Ya estaba abierto."
    subprocess.Popen(["explorer.exe", str(PROGRAMA)])  # así no se cierra con Lena
    return "Abriendo Norbanner."


def quien(exe: Path) -> tuple[bool, tuple[int, ...]]:
    """Si es el que trae a Lena, y de qué versión salió."""
    import win32api
    v, (idioma, letras) = win32api.GetFileVersionInfo(str(exe), "\\"), win32api.GetFileVersionInfo(str(exe), "\\VarFileInfo\\Translation")[0]
    nombre = win32api.GetFileVersionInfo(str(exe), f"\\StringFileInfo\\{idioma:04x}{letras:04x}\\FileDescription") or ""
    return "Lena" in nombre, (v["FileVersionMS"] >> 16, v["FileVersionMS"] & 0xFFFF, v["FileVersionLS"] >> 16)


def esperar(listo, segundos: float) -> bool:
    limite = time.monotonic() + segundos
    while not listo():
        if time.monotonic() > limite:
            return False
        time.sleep(0.2)
    return True


def suelto() -> bool:
    """Si ya nadie lo tiene abierto: mientras corre, Windows no deja escribirlo."""
    try:
        with open(PROGRAMA, "r+b"):
            return True
    except OSError:
        return False


def cambiar_por(exe: Path) -> bool:
    """Cierra Norbanner, pone el otro en su lugar y lo abre si estaba abierto. Si el nuevo no abre, deja el que había."""
    estaba, antes, nuevo = bool(prendido()), PROGRAMA.with_name("norbanner.antes"), PROGRAMA.with_name("norbanner.nuevo")
    shutil.copy2(exe, nuevo)
    shutil.copy2(PROGRAMA, antes)
    if estaba:
        mandar("quit")
    if not esperar(suelto, 20):
        sys.exit("Norbanner no se cerró, así que no cambié nada. Intenta otra vez.")
    nuevo.replace(PROGRAMA)
    if estaba:
        abrir()
        if not esperar(prendido, 15):
            esperar(suelto, 5)
            antes.replace(PROGRAMA)
            abrir()
            return False
    antes.unlink()
    return True


def version(cual: str = "") -> str:
    mio, de = quien(PROGRAMA)
    if cual not in ("lena", "oficial"):
        return f"Está puesto {'el que trae a Lena' if mio else 'el oficial'}, de la versión {'.'.join(map(str, de))}."
    otro = CON_LENA if cual == "lena" else OFICIAL
    if not otro.exists():
        sys.exit("Todavía no está hecho: se construye con norbanner/construir.py." if cual == "lena" else "No tengo guardado el oficial. Se baja de su página, y al instalarlo queda en lugar del mío.")
    if mio == (cual == "lena") and (not mio or PROGRAMA.read_bytes() == otro.read_bytes()):
        return "Ya estaba puesto."
    if cual == "lena" and not mio:
        if de > (salio := quien(CON_LENA)[1]):
            sys.exit(f"El oficial que tiene es más nuevo ({'.'.join(map(str, de))}) que el mío ({'.'.join(map(str, salio))}): hay que rehacer el mío primero.")
        OFICIAL.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROGRAMA, OFICIAL)
    if not cambiar_por(otro):
        sys.exit("Ese no abrió, así que dejé el que había.")
    return "Listo, quedó puesto el que me trae a mí." if cual == "lena" else "Listo, volvió el oficial."


def main(orden: str, *datos: str) -> str:
    hace = {"estado": estado, "ajustes": ajustes, "ajustar": ajustar, "colores": colores, "fondo": fondo, "quitar": quitar, "deshacer": deshacer, "abrir": abrir, "version": version}
    if orden in hace:
        return hace[orden](*datos)
    if orden == "poner":
        extra = dict(zip(datos[1::2], datos[2::2]))
        return poner(datos[0], extra.get("--estilo", ""), extra.get("--lugar", ""), extra.get("--texto", ""))
    if orden == "modo":
        return ajustar("theme.mode", {"oscuro": "dark", "claro": "light", "el de windows": "system"}.get(llano(datos[0]), datos[0]))
    if orden == "reiniciar":
        subprocess.Popen([str(PROGRAMA), "--recover"], creationflags=0x8)
        return "Reiniciando Norbanner."
    if orden == "panel":
        mandar(f"{PANELES[datos[0]]} {COMO[datos[1]]}" if datos[0] != "mezclador" else "osd mixer")
    else:
        mandar({"cerrar": "drawers close", "ir": f"workspace {datos[0] if datos else 1}", "editar": f"desktop edit {'on' if 'si' in datos else 'off'}", "salir": "quit"}[orden])
    return "Listo."


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(main(*sys.argv[1:]))
