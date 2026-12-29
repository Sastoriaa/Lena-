"""Maneja un programa abierto desde atrás, con agent-desktop: sin mover el mouse, sin teclado y sin traerlo al frente.

    ventanas.py abiertas | ver <programa> [--todo] | pulsar <cuál> <nombre> | escribir <cuál> <texto> | elegir <cuál> <opción> | marcar <cuál> | desmarcar <cuál>

Cuál es el número que sale al ver (e12) o, para repetir otro día, su tipo y su nombre con el programa: button «Guardar» --en notepad.
"""

import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
import por_nombre  # noqa: E402

DATOS = Path.home() / ".lena"
MANEJA, VISTO, LARGO = DATOS / "programas/agent-desktop/agent-desktop.exe", DATOS / "programas/agent-desktop/visto.json", 14_000
ESPERA = 10  # segundos para que aparezca lo que se señala por su nombre: el programa puede estar abriendo
# Donde un botón o una línea escrita puede hacer cualquier cosa en el PC, o darle permisos a otro: ahí no entra.
VEDADOS = re.compile(r"windowsterminal|openconsole|conhost|cmd|powershell|pwsh|bash|mintty|wezterm|alacritty|regedit|mmc|taskmgr|taskschd|consent|credentialui|securityhealth|"
                     r"claude|code|cursor|keepass|bitwarden|1password|protonpass|python|gpedit|msconfig")
# Los juegos con antitrampas pueden sancionar la cuenta por esto, estén delante o no.
JUEGOS = re.compile(r"steamapps[\\/]common|epic games|riot games|battle\.net|ubisoft|genshin|hoyoplay|xboxgames|\\games\\|\\juegos\\")
SECRETO = re.compile(r"contrase|password|passcode|\bpin\b|tarjeta|card number|cvv|cvc|codigo de seguridad|security code|numero de cuenta|\biban\b")
LEE = ("name", "value", "states")


def llano(t: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c)).split())


def pedir(*orden: str) -> dict | list:
    try:
        r = subprocess.run([MANEJA, *orden], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40, creationflags=0x08000000)
        d = json.loads(r.stdout)
    except subprocess.TimeoutExpired:
        sys.exit("Ese programa no respondió.")
    except ValueError:
        sys.exit(r.stderr[-400:] or "No se pudo.")
    if not d.get("ok"):
        e = d.get("error", {})
        sys.exit(f"No se pudo: {e.get('code', '')} {str(e.get('message', ''))[:300]}")
    return d["data"]


def ventanas() -> list[dict]:
    import psutil
    hay = []
    for v in pedir("list-windows"):
        try:
            ruta = psutil.Process(v["pid"]).exe()
        except psutil.Error:
            continue  # es de administrador: tampoco se podría manejar
        propio = Path(ruta).is_relative_to(DATOS) and not Path(ruta).is_relative_to(DATOS / "programas")  # la ventana de Lena
        if not propio and not VEDADOS.match(Path(ruta).stem.lower()) and not JUEGOS.search(ruta.lower()):
            hay.append(v)
    return hay


def renglones(nodo: dict, hondo: int = 0) -> list[str]:
    ref = nodo.get("ref_id", "").rsplit(":", 1)[-1]
    dice = [f"«{nodo[k]}»" if k == "name" else f"{'=' if k == 'value' else ''}{', '.join(nodo[k]) if isinstance(nodo[k], list) else nodo[k]}" for k in LEE if nodo.get(k)]
    propio = [f"{'  ' * hondo}{nodo.get('role', '')} {' '.join(dice)}{f' [{ref}]' if ref else ''}"] if dice else []
    return propio + [x for h in nodo.get("children", ()) for x in renglones(h, hondo + bool(propio))]


def ver(programa: str, todo: bool = False) -> str:
    busca = llano(programa)
    suyas = [v for v in ventanas() if busca in llano(v["app_name"]) or busca in llano(v["title"])]
    if not suyas:
        sys.exit("No hay una ventana de ese programa que se pueda manejar así. Mira cuáles hay con abiertas.")
    v = suyas[0]
    if v.get("minimized"):
        sys.exit("Está minimizada, y así no muestra sus botones: hay que restaurarla primero.")
    d = pedir("snapshot", "--window-id", v["id"], "--compact", "--max-depth", "30", "--timeout-ms", "8000", *([] if todo else ["--interactive-only"]))
    nodos = {}

    def anotar(n: dict) -> None:
        if n.get("ref_id"):
            nodos[n["ref_id"].rsplit(":", 1)[-1]] = {"ref": n["ref_id"], "rol": n.get("role", ""), "nombre": n.get("name", "")}
        for h in n.get("children", ()):
            anotar(h)
    anotar(d["tree"])
    VISTO.write_text(json.dumps({"ventana": v["id"], "titulo": v["title"], "programa": v["app_name"], "cuando": time.time(), "nodos": nodos}, ensure_ascii=False), encoding="utf-8")
    texto = "\n".join(renglones(d["tree"]))
    return f"{v['app_name']}: {v['title']}\n{texto[:LARGO]}" + ("\n[Hay más]" if len(texto) > LARGO else "")


def lo_visto(cual: str) -> tuple[dict, str]:
    ref = por_nombre.numero(cual)
    try:
        d = json.loads(VISTO.read_text(encoding="utf-8"))
        d["nodos"][ref]
    except (OSError, ValueError, KeyError):
        sys.exit("Eso no está en lo último que viste: mira otra vez con ver.")
    if time.time() - d["cuando"] > 300 or d["ventana"] not in {v["id"] for v in ventanas()}:
        sys.exit("Eso ya cambió: mira otra vez con ver.")
    return d, ref


def cosas(d: dict) -> list[tuple[str, str, str]]:
    return [(ref, n["rol"], n["nombre"]) for ref, n in d["nodos"].items()]


def por_su_nombre(cual: str, programa: str) -> tuple[dict, str]:
    """Mira el programa otra vez y lo busca, hasta que aparezca."""
    limite = time.time() + ESPERA
    while True:
        try:
            ver(programa)
            d = json.loads(VISTO.read_text(encoding="utf-8"))
            return d, por_nombre.hallar(cosas(d), cual)
        except (LookupError, SystemExit) as e:
            if time.time() > limite:
                sys.exit(str(e))
            time.sleep(1)


def main() -> None:
    orden, *resto = sys.argv[1:]
    if orden == "abiertas":
        return print("\n".join(f"{v['app_name']}: {v['title']}" for v in ventanas()) or "No hay ventanas que se puedan manejar así.")
    if orden == "ver":
        return print(ver(resto[0], "--todo" in resto))
    en = resto.pop() if len(resto) > 2 and resto[-2] == "--en" else ""
    d, ref = por_su_nombre(resto[0], en) if en and not por_nombre.numero(resto[0]) else lo_visto(resto[0])
    nodo = d["nodos"][ref]
    # En el primer renglón, cómo señalarlo otro día.
    print(json.dumps({"cual": por_nombre.decir(cosas(d), ref), "en": d["programa"]}, ensure_ascii=False))
    if orden == "pulsar":
        nombre = nodo["nombre"] or "sin nombre"
        if llano(resto[1]) != llano(nombre):  # completo: de lo que diga depende que se pregunte
            sys.exit(f"Ese no es «{resto[1]}»: es «{nombre}».")
        pedir("click", nodo["ref"])
    elif orden == "escribir":
        if SECRETO.search(llano(nodo["nombre"])) or "password" in nodo["rol"]:
            sys.exit("Las contraseñas, los códigos y los datos de pago los escribe esa persona.")
        pedir("set-value", nodo["ref"], "--", resto[1])
    elif orden == "elegir":
        pedir("select", nodo["ref"], "--", resto[1])
    else:
        pedir({"marcar": "check", "desmarcar": "uncheck"}[orden], nodo["ref"])
    time.sleep(0.6)
    print("Hecho. Así quedó:\n" + ver(d["programa"]))


if __name__ == "__main__":
    main()
