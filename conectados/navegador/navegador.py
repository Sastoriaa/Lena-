"""Un Zen aparte para Lena, sin ventana y con su propia sesión: no toca el de esa persona ni ve sus cuentas.

    navegador.py abrir <url> | mirar | leer | pulsar <cuál> <nombre> | escribir <cuál> <texto> [--enviar] | elegir <cuál> <opción>
                 | tecla <cuál> | mover <hacia> | atras | entrar <url> | cerrar

Cuál es el número que sale al mirar (e12) o, para repetir otro día, su tipo y su nombre: button «Buscar».
Lo maneja agent-browser. Para que use una cuenta, esa persona entra con «entrar», que abre la ventana: Lena no escribe contraseñas ni tarjetas.
"""

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit

import psutil

sys.path.append(str(Path(__file__).parent.parent))
import por_nombre  # noqa: E402

LENA = Path.home() / ".lena"
MANEJA, PERFIL, PUERTO, LARGO = LENA / "programas/agent-browser/agent-browser.exe", LENA / "navegador", 9337, 14_000
ZEN = Path(os.environ.get("ProgramFiles", ""), "Zen Browser", "zen.exe")
SIN_VENTANA, QUIETO, ESPERA = 0x08000000, 600, 10
RENGLON = re.compile(r'\s*- ([\w-]+)(?: "((?:[^"\\]|\\.)*)")?.*?\bref=(e\d+)[\],]')
AJUSTES = {
    "browser.startup.page": 0, "browser.sessionstore.resume_from_crash": False, "browser.aboutwelcome.enabled": False, "browser.shell.checkDefaultBrowser": False,
    "zen.welcome-screen.seen": True, "app.update.auto": False, "dom.ipc.processCount": 2, "dom.ipc.processPrelaunch.enabled": False, "signon.rememberSignons": False,
    "browser.contentblocking.category": "strict", "datareporting.policy.dataSubmissionEnabled": False, "toolkit.telemetry.reportingpolicy.firstRun": False, "media.volume_scale": "0.0",
}
TECLAS = {"escape": "Escape", "tab": "Tab", "arriba": "ArrowUp", "abajo": "ArrowDown"}
SECRETO = re.compile(r"contrase|password|passcode|\bpin\b|tarjeta|card number|cvv|cvc|codigo de seguridad|security code|numero de cuenta|routing|iban")


def llano(t: str) -> str:
    return " ".join("".join(c for c in unicodedata.normalize("NFD", t.lower()) if not unicodedata.combining(c)).split())


def suyos() -> list[psutil.Process]:
    return [p for p in psutil.process_iter(["name", "cmdline"]) if (p.info["name"] or "").lower() == "zen.exe" and str(PERFIL) in (p.info["cmdline"] or [])]


def pedir(*orden: str, segundos: int = 45) -> str:
    limpio = {k: v for k, v in os.environ.items() if not k.startswith(("AGENT_BROWSER", "ANTHROPIC"))}
    # Lo que contesta va a un archivo: el ayudante que deja andando hereda la salida, y con un tubo se le esperaría para siempre.
    salida = PERFIL / f"respuesta-{os.getpid()}.txt"
    try:
        with salida.open("wb") as f:
            r = subprocess.run([MANEJA, "--cdp", f"ws://127.0.0.1:{PUERTO}", *orden], stdin=subprocess.DEVNULL, stdout=f, stderr=f, timeout=segundos, creationflags=SIN_VENTANA,
                               env=limpio | {"AGENT_BROWSER_SESSION": "lena", "AGENT_BROWSER_IDLE_TIMEOUT": "10m"})
        dijo = salida.read_text(encoding="utf-8", errors="replace").strip()
    except subprocess.TimeoutExpired:
        sys.exit("La página no respondió.")
    finally:
        salida.unlink(missing_ok=True)
    if r.returncode:
        sys.exit(dijo[-600:] or "No se pudo.")
    return dijo


def lanzar(*mas: str) -> None:
    PERFIL.mkdir(parents=True, exist_ok=True)
    (PERFIL / "user.js").write_text("".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in AJUSTES.items()), encoding="utf-8")
    subprocess.Popen([ZEN, "--profile", str(PERFIL), "--no-remote", *mas], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def cerrar() -> None:
    for p in suyos():
        p.terminate()
    psutil.wait_procs(suyos(), 8)


def vigilar() -> None:
    """Lo cierra cuando lleva un rato sin usarse, que ocupa memoria."""
    while suyos():
        time.sleep(20)
        if time.time() - (PERFIL / "uso").stat().st_mtime > QUIETO:
            return cerrar()


def preparar() -> None:
    PERFIL.mkdir(parents=True, exist_ok=True)
    (PERFIL / "uso").touch()
    hay = suyos()
    if any("--headless" not in p.info["cmdline"] for p in hay):
        sys.exit("Está abierta la ventana para entrar a una cuenta. Que termine ahí y la cierre.")
    if hay:
        return
    lanzar("--headless", "--remote-debugging-port", str(PUERTO), "about:blank")
    for _ in range(60):
        time.sleep(0.25)
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", PUERTO)) == 0:
                subprocess.Popen([sys.executable, __file__, "--vigilar"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=SIN_VENTANA, close_fds=True)
                return
    sys.exit("Zen no terminó de abrir.")


def pega(url: str) -> str:
    """Por qué no se puede entrar ahí, o nada."""
    sitio = urlsplit(url).hostname or ""
    if urlsplit(url).scheme not in ("http", "https") or "." not in sitio and ":" not in sitio or sitio.endswith((".local", ".localhost", ".internal")):
        return "Solo abre páginas de internet."
    try:
        fuera = all(ipaddress.ip_address(x[4][0].split("%")[0]).is_global for x in socket.getaddrinfo(sitio, None))
    except (OSError, UnicodeError):
        return "Esa página no existe, o no hay internet."
    return "" if fuera else "Eso es de la red de la casa o de este PC, y ahí no entra."


def direccion(url: str) -> str:
    url = url if "://" in url else "https://" + url
    if por := pega(url):
        sys.exit(por)
    return url


def en_internet() -> str:
    """Dónde quedó. Un enlace también podría llevarlo a la red de la casa: si pasa, se sale sin leer nada."""
    donde = pedir("get", "url")
    if not donde.startswith("about:") and "red de la casa" in (por := pega(donde)):
        pedir("open", "about:blank")
        sys.exit(por)
    return donde


def mirar() -> str:
    donde = en_internet()
    texto = pedir("snapshot", "-c")
    return f"{donde}\n{texto[:LARGO]}" + ("\n[Sigue: usa leer, o mover abajo]" if len(texto) > LARGO else "")


def senalado(cual: str, nombre: str = "") -> tuple[str, str, str, str]:
    """(número, tipo, nombre, su renglón) de lo que señaló. `nombre`: por si la página cambió sus botones entre tanto y el número ya no existe. Por su nombre, le da tiempo a la página de mostrarlo. En el primer renglón deja dicho cómo señalarlo otro día."""
    limite = time.time() + ESPERA
    while True:
        hay = {m[3]: (m[1], (m[2] or "").replace('\\"', '"'), x.strip()) for x in pedir("snapshot").splitlines() if (m := RENGLON.match(x))}
        cosas = [(ref, *c[:2]) for ref, c in hay.items()]
        try:
            ref = por_nombre.numero(cual) or por_nombre.hallar(cosas, cual)
            break
        except LookupError as e:
            if time.time() > limite:
                sys.exit(f"{e} Mira cómo está la página.")
            time.sleep(1)
    if ref not in hay and len(iguales := [r for r, _, n in cosas if n and llano(n) == llano(nombre)]) == 1:
        ref = iguales[0]
    if ref not in hay:
        sys.exit("Eso ya no está en la página: mira otra vez.")
    print(json.dumps({"cual": por_nombre.decir(cosas, ref)}, ensure_ascii=False))
    return ref, *hay[ref]


def main() -> None:
    orden, *resto = sys.argv[1:]
    if orden == "--vigilar":
        return vigilar()
    if orden == "cerrar":
        cerrar()
        return print("Cerrado.")
    if orden == "entrar":
        url = direccion(resto[0])
        cerrar()
        lanzar(url)
        return print("Se abrió la ventana: que entre ahí con su cuenta y la cierre al terminar. Desde entonces ya puedes usarla.")
    preparar()
    if orden == "abrir":
        pedir("open", direccion(resto[0]))
    elif orden == "leer":
        en_internet()
        return print(pedir("get", "text", "body")[:30_000])
    elif orden == "pulsar":
        ref, tipo, nombre, _ = senalado(*resto[:2])
        nombre = nombre or "sin nombre"
        if llano(resto[1]) != llano(nombre):  # completo: de lo que diga depende que se pregunte
            sys.exit(f"Ese no es «{resto[1]}»: es {tipo} «{nombre}».")
        pedir("click", "@" + ref)
        time.sleep(1)
    elif orden == "escribir":
        ref, *_, asi = senalado(resto[0])
        if SECRETO.search(llano(asi)):
            sys.exit("Las contraseñas, los códigos y los datos de pago los escribe esa persona: usa entrar para que lo haga en la ventana.")
        pedir("fill", "@" + ref, resto[1])
        if "--enviar" in resto:
            pedir("press", "Enter")
            time.sleep(1)
    elif orden == "elegir":
        pedir("select", "@" + senalado(resto[0])[0], resto[1])
    elif orden == "tecla":
        pedir("press", TECLAS[resto[0]])
    elif orden == "mover":
        pedir("scroll", {"abajo": "down", "arriba": "up"}[resto[0]], "700")
    elif orden == "atras":
        pedir("back")
    print(mirar())


if __name__ == "__main__":
    main()
