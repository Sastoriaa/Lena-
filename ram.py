"""La memoria del PC: en qué se va, cerrar los lanzadores que quedaron abiertos sin usarse, y reiniciar Zen cuando se infla.

Solo cierra por su cuenta los programas de LANZADORES, que no guardan trabajo de nadie, y nunca con un juego abierto o a media descarga.
A los demás, si él los nombra, les pide cerrarse como con la X: así pueden preguntar si guardan.
"""

import json
import logging
import os
import subprocess
import threading
import time
from collections import defaultdict
from datetime import date

import psutil

import detras
import sistema
import ventanas
from comun import CASA, DATOS, LINUX, Rechazada, frente, normalizar, programa

ARCHIVO = DATOS / "ram.json"
MB = 2**20
LLENA, BAJA = 85, 75      # % de uso desde el que ella suelta lo suyo, y en el que lo vuelve a tener a mano
INFLADO = 1000            # MB de Zen solo en gráficos: recién abierto usa unos 200
PESA = 80                 # con menos MB no vale la pena cerrarlo
ESCRIBE = MB              # bytes por segundo: por encima está descargando o actualizando

# nombre: (sus procesos, pedazos de la ruta de los juegos que abre)
LANZADORES = {
    "Ankama Launcher": ({"ankama launcher 2", "ankama launcher"}, ("/ankama/", "/wakfu/", "/dofus")),
    "Steam": ({"steam", "steamwebhelper"}, ("/steamapps/common/",)),
    "Riot Client": ({"riot client", "riotclientservices", "riotclientux", "riotclientuxrender", "riotclientcrashhandler"}, ("/riot games/",)),
    "Epic Games": ({"epicgameslauncher", "epicwebhelper"}, ("/epic games/",)),
    "CurseForge": ({"curseforge"}, ("/curseforge/minecraft/",)),
    "EA": ({"eadesktop", "ealauncher", "eabackgroundservice"}, ("/ea games/",)),
    "Ubisoft Connect": ({"upc", "ubisoftconnect", "uplaywebcore"}, ("/ubisoft game launcher/games/",)),
    "GOG Galaxy": ({"galaxyclient", "galaxyclient helper"}, ("/gog galaxy/games/",)),
    "Battle.net": ({"battle.net", "battle.net helper"}, ()),
    "Ollama": ({"ollama", "ollama app"}, ()),
}
_NO_SON_JUEGOS = ("/wallpaper_engine/", "/lossless scaling/", "/riot client/", "/steamworks shared/", "/launcher/")
_ACOMPANAN = {"conhost", "crashpad_handler", "steamservice", "gameoverlayui", "gameoverlayui64", "steamerrorreporter", "steamerrorreporter64"}
_NOMBRES = {"zen": "Zen", "claude": "la app de Claude", "msmpeng": "el antivirus", "msedgewebview2": "WhatsApp y otras ventanas de Windows",
            "whatsapp.root": "WhatsApp", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint", "discord": "Discord", "obs64": "OBS",
            "nuclear-music-player": "Nuclear", "pear": "Pear", "norbanner": "Norbanner", "wallpaper64": "Wallpaper Engine", "wallpaper32": "Wallpaper Engine", "webwallpaper64": "Wallpaper Engine",
            "webwallpaper32": "Wallpaper Engine", "javaw": "un juego hecho en Java"}
_candado = threading.Lock()


def _leer() -> dict:
    vacio = {"no_tocar": [], "ofrecido": ""}
    try:
        return vacio | json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return vacio


def _guardar(**cambios) -> None:
    with _candado:
        nuevo = ARCHIVO.with_suffix(".nuevo")
        nuevo.write_text(json.dumps(_leer() | cambios, ensure_ascii=False, indent=1), encoding="utf-8")
        nuevo.replace(ARCHIVO)


def _proceso(p: psutil.Process) -> str:
    return (p.info["name"] or "").lower().removesuffix(".exe")


def _peso(p: psutil.Process) -> float:
    """Lo que solo usa él, como en el Administrador de tareas: sin contar dos veces lo que comparte."""
    try:
        return p.memory_full_info().uss / MB
    except psutil.AccessDenied:
        return p.memory_info().rss / MB


def _todos() -> list[psutil.Process]:
    return list(psutil.process_iter(["name", "exe", "ppid"]))


def _mios(todos: list[psutil.Process]) -> set[int]:
    mios = {os.getpid()}
    for _ in range(4):
        mios |= {p.pid for p in todos if p.info["ppid"] in mios}
    return mios


def _lanzador(proceso: str) -> str:
    return next((n for n, (suyos, _) in LANZADORES.items() if proceso in suyos), "")


def _del_sistema(p: psutil.Process) -> bool:
    ruta = (p.info["exe"] or "").replace("\\", "/").lower()
    return not ruta or _proceso(p) in ("memcompression", "registry") or ruta.startswith(("c:/windows/", "/usr/lib/systemd"))


def _repartir() -> dict[str, float]:
    todos, suma = _todos(), defaultdict(float)
    mios = _mios(todos)
    for p in todos:
        n = _proceso(p)
        if p.pid not in mios and n not in _NOMBRES and _del_sistema(p):
            continue  # lo de Windows sale de restar: así no falta nada
        try:
            suma["tú misma, Lena" if p.pid in mios else _lanzador(n) or _NOMBRES.get(n) or n] += _peso(p)
        except psutil.Error:
            pass
    return suma


def _en_uso(nombre: str, todos: list[psutil.Process]) -> str:
    """Por qué no conviene cerrar ese lanzador ahora. Vacío si está abierto sin usarse."""
    procesos, rutas = LANZADORES[nombre]
    suyos = [p for p in todos if _proceso(p) in procesos]
    pids = {p.pid for p in suyos}
    for p in todos:
        ruta = (p.info["exe"] or "").replace("\\", "/").lower()
        if p.pid in pids or any(x in ruta for x in _NO_SON_JUEGOS):
            continue
        if any(r in ruta for r in rutas) or p.info["ppid"] in pids and _proceso(p) not in _ACOMPANAN and not _del_sistema(p):
            return "tiene un juego abierto"
    if (delante := frente()) and programa(delante).lower().removesuffix(".exe") in procesos:
        return "lo tienes delante"

    def escrito() -> int:
        total = 0
        for p in suyos:
            try:
                total += p.io_counters().write_bytes
            except psutil.Error:
                pass
        return total
    antes = escrito()
    time.sleep(1.5)
    return "está descargando algo" if escrito() - antes > ESCRIBE * 1.5 else ""


def _cerrar(nombre: str, todos: list[psutil.Process]) -> bool:
    suyos = [p for p in todos if _proceso(p) in LANZADORES[nombre][0]]
    steam = next((p.info["exe"] for p in suyos if _proceso(p) == "steam" and p.info["exe"]), "")
    if steam:
        subprocess.Popen([steam, "-shutdown"], start_new_session=LINUX)  # se despide bien de su servidor
        _, quedan = psutil.wait_procs(suyos, timeout=15)
        return not quedan  # si aún está guardando algo, no se le fuerza
    for p in suyos:  # con la X se esconden junto al reloj y siguen gastando lo mismo
        try:
            p.terminate()
        except psutil.Error:
            pass
    return not psutil.wait_procs(suyos, timeout=6)[1]


def _cual(dicho: str) -> str:
    """El lanzador que nombró, o vacío."""
    b = normalizar(dicho)
    return next((n for n in LANZADORES if b and (b in normalizar(n) or normalizar(n) in b)), "")


def _pedir_cerrar(dicho: str) -> str:
    b = normalizar(dicho)
    suyas = [v for v, titulo, prog in ventanas.listar()
             if b and (b in normalizar(prog) or b in normalizar(_NOMBRES.get(prog.lower().removesuffix(".exe"), "")))]
    if not suyas:
        return f"{dicho}: no tiene ninguna ventana abierta."
    for v in suyas:
        ventanas.cerrar(v)
    limite = time.monotonic() + 5
    while any(ventanas.abierta(v) for v in suyas) and time.monotonic() < limite:
        time.sleep(0.2)
    return f"{dicho}: sigue abierto, quizá pregunta si guardas algo." if any(ventanas.abierta(v) for v in suyas) else f"{dicho}: cerrado."


def _ver() -> str:
    m, suma = psutil.virtual_memory(), _repartir()
    grandes = sorted(((n, x) for n, x in suma.items() if x >= 100), key=lambda x: -x[1])[:8]
    todos, dejar = _todos(), _leer()["no_tocar"]
    sobran = [n for n in LANZADORES if suma.get(n, 0) >= PESA and n not in dejar and not _en_uso(n, todos)]
    return json.dumps({
        "en_uso": f"{m.percent:.0f}% de {m.total / 2**30:.0f} GB", "disponible": f"{m.available / 2**30:.1f} GB",
        "gastan_mas": {n: f"{x / 1024:.1f} GB" for n, x in grandes},
        "Windows, la gráfica y lo demás": f"{max(0.0, m.used / MB - sum(suma.values())) / 1024:.1f} GB",
        "abiertos_sin_usarse_que_puedes_cerrar": sobran, "pidio_no_tocar": dejar,
    }, ensure_ascii=False)


def _liberar(programas: list[str]) -> str:
    antes, dejar, dice = psutil.virtual_memory().available, _leer()["no_tocar"], []
    todos = _todos()
    pedidos = [(p, _cual(p)) for p in programas]
    dice += [_pedir_cerrar(p) for p, n in pedidos if not n]
    abiertos = {_lanzador(_proceso(p)) for p in todos} - {""}
    for n in dict.fromkeys(n for _, n in pedidos if n) if programas else LANZADORES:
        if n not in abiertos:
            if programas:
                dice.append(f"{n}: no está abierto.")
            continue
        if not programas and (n in dejar or sum(_peso_o_nada(p) for p in todos if _lanzador(_proceso(p)) == n) < PESA):
            continue
        if motivo := _en_uso(n, todos):
            dice.append(f"{n}: no lo cerré, {motivo}.")
        else:
            dice.append(f"{n}: cerrado." if _cerrar(n, todos) else f"{n}: no se terminó de cerrar.")
    time.sleep(1)
    m = psutil.virtual_memory()
    if not any(d.endswith(": cerrado.") for d in dice):
        return " ".join(["No cerré nada: no hay lanzadores abiertos sin usarse." if not dice else "No se liberó nada.", *dice, f"La memoria va en {m.percent:.0f}%.",
                         "Si quiere más, mira qué gasta con «ver» y dile qué podría cerrar él."])
    return " ".join([*dice, f"Quedaron libres {max(0, m.available - antes) / 2**30:.1f} GB más; la memoria va en {m.percent:.0f}%."])


def _peso_o_nada(p: psutil.Process) -> float:
    try:
        return _peso(p)
    except psutil.Error:
        return 0.0


# ---------- Zen ----------

def _zen(que: str) -> list[psutil.Process]:
    """`que`: «gpu», lo que dibuja, o «principal». Sin el Zen escondido de ella."""
    salida = []
    for p in psutil.process_iter(["name", "exe", "ppid"]):
        if _proceso(p) not in ("zen", "zen-bin"):
            continue
        try:
            orden = p.cmdline()
        except psutil.Error:
            continue
        if que == "gpu" and "-contentproc" in orden and orden[-1] == "gpu" or \
                que == "principal" and "-contentproc" not in orden and not any("headless" in x or x in ("-profile", "--profile") for x in orden):
            salida.append(p)
    return salida


def graficos_de_zen() -> float:
    pesos = [0.0]
    for p in _zen("gpu"):
        try:
            pesos.append(p.memory_info().rss / MB)
        except psutil.Error:
            pass
    return max(pesos)


class Vigia:
    """Mira cada minuto si Zen se infló. Lo ofrece una vez al día, y cuando no lo está usando."""

    def __init__(self):
        self._otra, self._seguidas = 0.0, 0

    def mirar(self, ahora: float | None = None) -> float:
        ahora = time.monotonic() if ahora is None else ahora
        if ahora < self._otra or _leer()["ofrecido"] == str(date.today()):
            return 0.0
        self._otra = ahora + 60
        gasta = graficos_de_zen()
        self._seguidas = self._seguidas + 1 if gasta >= INFLADO else 0
        delante = frente()
        return gasta if self._seguidas >= 3 and not (delante and programa(delante).lower().startswith("zen")) else 0.0

    @staticmethod
    def ofrecido() -> None:
        _guardar(ofrecido=str(date.today()))


def _reiniciar_zen() -> str:
    suyas = [(v, t) for v, t, prog in ventanas.listar() if prog.lower().removesuffix(".exe") in ("zen", "zen-bin")]
    if not suyas:
        raise Rechazada("Zen no está abierto.")
    if any(x in normalizar(t) for _, t in suyas for x in ("navegacion privada", "private browsing")):
        raise Rechazada("Zen tiene una ventana privada, y esas pestañas no vuelven. Que la cierre primero.")
    if len(suyas) > 1:
        raise Rechazada("Zen tiene varias ventanas y al volver podría faltar alguna. Que lo reinicie a mano, o deje una sola.")
    if any(time.time() - f.stat().st_mtime < 120 for f in (CASA / "Downloads").glob("*.part")):
        raise Rechazada("Zen está descargando algo. Cuando termine lo reinicio.")
    if not sistema.ZEN:
        raise Rechazada("No encontré Zen para volver a abrirlo.")
    procesos, antes = _zen("principal"), graficos_de_zen()
    ventanas.cerrar(suyas[0][0])
    if psutil.wait_procs(procesos, timeout=25)[1]:
        raise Rechazada("Zen no se cerró: quizá está preguntando algo. No lo forcé.")
    detras.sin_tapar(lambda: subprocess.Popen(sistema.ZEN, start_new_session=LINUX))
    logging.info("Reinicié Zen: gastaba %.0f MB en gráficos", antes)
    return "Reinicié Zen, y vuelve con sus pestañas."


def memoria_ram(accion: str, programas: list[str]) -> str:
    if accion == "ver":
        return _ver()
    if accion == "liberar":
        return _liberar(programas)
    if accion == "reiniciar_zen":
        return _reiniciar_zen()
    if not programas:
        raise Rechazada("Falta decir cuál programa.")
    cuales = [_cual(p) for p in programas]
    if not all(cuales):
        raise Rechazada("Ese nunca lo cierro sola, solo si me lo pide. Los que cierro al liberar memoria son: " + ", ".join(LANZADORES) + ".")
    dejar = _leer()["no_tocar"]
    dejar = [*dict.fromkeys([*dejar, *cuales])] if accion == "no_tocar" else [n for n in dejar if n not in cuales]
    _guardar(no_tocar=dejar)
    return f"Anotado. Al liberar memoria no toco: {', '.join(dejar) or 'nada en especial'}."
