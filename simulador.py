"""Prueba jugadas de Pokémon en un simulador antes de aconsejar. El motor es pokemon_engine; el programa está en `motor/`.

Solo sabe de Pokémon Champions en dobles: si algo de la partida no existe ahí, no dice nada. Lo que no se ha visto del rival se sortea según lo que la gente suele llevar, varias veces: así el consejo no depende de una sola corazonada.
"""

import logging
import random
import subprocess
import threading

import pokemon as pk
from comun import DATOS

PROGRAMA = DATOS / "programas" / "motor-pokemon" / "jugada.exe"
MUNDOS, SEGUNDOS = 8, 1.2
_CLIMA = {"SunnyDay": "sunnyday", "RainDance": "raindance", "Sandstorm": "sandstorm", "Snowscape": "snowscape", "Snow": "snowscape"}
_LADO = {"Reflect": 5, "Light Screen": 5, "Aurora Veil": 5, "Tailwind": 4, "Safeguard": 5, "Stealth Rock": 0, "Sticky Web": 0, "Spikes": 0, "Toxic Spikes": 0}
_NOMBRE = {"Floette": "Floette-Eternal"}  # la única que existe ahí
_ORDEN = ("atk", "def", "spa", "spd", "spe", "accuracy", "evasion")
_listo: dict[tuple, str] = {}
_en_eso: dict[tuple, threading.Event] = {}
_candado = threading.Lock()


def _elige(pares: list, r: random.Random) -> str:
    return r.choices([x[0] for x in pares], [x[1] for x in pares])[0] if pares else ""


def _uno(p, lado: int, m, en_campo: bool, r: random.Random) -> str:
    """Un Pokémon en una línea: lo visto, y lo demás sorteado entre lo que suele llevar."""
    _, u = pk.usual(m.especie, m.objeto)
    movs = list(m.movimientos)[:4]
    quedan = [x for x in u.get("movimientos", []) if x[0] not in movs]
    while len(movs) < 4 and quedan and not m.abierta:
        movs.append(_elige(quedan, r))
        quedan = [x for x in quedan if x[0] != movs[-1]]
    naturaleza, evs = m.naturaleza, m.evs
    if evs is None:
        repartos = [x for x in u.get("repartos", []) if not naturaleza or x[0].startswith(naturaleza + ":")] or u.get("repartos", [])
        sale, evs = pk.reparto(_elige(repartos, r)) if repartos else ("", {})
        naturaleza = naturaleza or sale
    objeto = m.objeto or ("" if m.perdio or m.abierta else _elige(u.get("objetos", []), r))
    habilidad = pk.ficha({"especie": m.especie}).get("habilidad", "") if "-Mega" in m.especie else m.habilidad or _elige(u.get("habilidades", []), r)
    datos = ["mon", str(lado), _NOMBRE.get(m.especie, m.especie), f"vida={m.vida}", f"naturaleza={naturaleza}", "puntos=" + ",".join(str(evs.get(k, 0)) for k in pk.STATS),
             f"objeto={'' if objeto == 'nothing' else objeto}", f"habilidad={habilidad}", f"movimientos={','.join(movs)}"]
    if m.perdio:
        datos.append(f"perdio={m.perdio}")
    if m.estado:
        datos.append(f"estado={m.estado}")
    if en_campo and m.vida:
        datos.append("cambios=" + ",".join(str(m.boosts[k]) for k in _ORDEN))
        efectos = []
        if "Substitute" in m.efectos and (ps := pk.ficha({"especie": m.especie, "naturaleza": naturaleza, "evs": evs}).get("stats", {}).get("hp")):
            efectos.append(f"substitute::{ps // 4 * 2}")
        if "Taunt" in m.efectos:
            efectos.append(f"taunt:{max(1, 3 - (p.turno - m.efectos['Taunt']))}")
        if "confusion" in m.efectos:
            efectos.append("confusion::2")
        if "Encore" in m.efectos and m.ultimo in movs:
            efectos.append(f"encore:{max(1, 3 - (p.turno - m.efectos['Encore']))}::{m.ultimo}")
        elif objeto.startswith("Choice ") and m.ultimo in movs:
            efectos.append(f"choicelock:::{m.ultimo}")
        if m.protegido:
            efectos.append(f"stall:2:{3 ** min(m.protegido, 6)}")
        if efectos:
            datos.append("efectos=" + ",".join(efectos))
        if not m.ultimo:
            datos.append("recien=si")
    return "\t".join(datos)


def mundo(p, r: random.Random) -> str:
    """Una versión posible de la partida, como la pide `jugada.exe`."""
    lineas = ["mundo", f"turno\t{max(1, p.turno)}"]
    queda = lambda dura, van: dura - van if dura > van else max(1, dura + 3 - van)  # si ya pasó, tenía el objeto que lo alarga
    if p.clima in _CLIMA:
        lineas.append(f"clima\t{_CLIMA[p.clima]}:{queda(5, p.desde.get('clima', 0))}")
    if p.terreno:
        lineas.append(f"terreno\t{pk.id_(p.terreno)}:{queda(5, p.desde.get('terreno', 0))}")
    if "Trick Room" in p.desde:
        lineas.append(f"raro\ttrickroom:{queda(5, p.desde['Trick Room'])}")
    for n, lado in enumerate((p.yo, "p2" if p.yo == "p1" else "p1")):
        for efecto, van in p.lados[lado].items():
            if efecto in _LADO:
                lineas.append(f"lado\t{n}\t{pk.id_(efecto)}" + (f":{queda(_LADO[efecto], van)}" if _LADO[efecto] else "::1"))
        campo = [p.campo[lado + x] for x in "ab"]
        banca = [m for m in p.equipos[lado] if m.salio and m not in campo]
        sin_ver = [m for m in p.equipos[lado] if not m.salio]
        r.shuffle(sin_ver)
        banca += sin_ver[:max(0, 4 - len(campo) - len(banca))]
        lineas += [_uno(p, n, m, m in campo, r) for m in campo + banca]
    return "\n".join(lineas)


def _se_puede(p) -> bool:
    return PROGRAMA.exists() and not p.fin and p.turno > 0 and all(lado + x in p.campo for lado in ("p1", "p2") for x in "ab")  # solo dobles, y ya empezada


def _probar(mundos: str) -> str:
    h = subprocess.run([str(PROGRAMA), str(SEGUNDOS)], input=mundos, capture_output=True, text=True, encoding="utf-8", timeout=20,
                       creationflags=0x08000000 | 0x4000)  # sin ventana, y cediéndole el paso al juego
    if h.returncode:
        logging.info("Simulador: %s", h.stderr.strip()[:200])
        return ""
    (_, _, probadas), *filas = [x.split("\t") for x in h.stdout.splitlines()]
    mias, suyas = [[x for x in filas if x[0] == de and x[3]] for de in ("yo", "rival")]
    if not mias:
        return ""
    lineas = [f"El simulador probó {int(probadas):,} jugadas desde aquí".replace(",", ".") + " (de cada 100, cuántas gana él):"]
    lineas += [f"- {j}: {gana}, usarla {uso} % de las veces" + (f"; lo que peor le va: {teme}" if teme else "") for _, gana, uso, j, teme in sorted(mias, key=lambda x: -int(x[2]))[:4]]
    if suyas:
        lineas.append("Lo que más le conviene al rival: " + "; ".join(f"{j} ({uso} %)" for _, _, uso, j, _ in suyas[:3]) + ".")
    return "\n".join(lineas)


def ir_probando(p) -> None:
    """Empieza por detrás apenas llega el turno: cuando él pregunte, ya está."""
    clave = (p.sala, p.cambio)
    if not _se_puede(p):
        return
    with _candado:
        if clave in _listo or clave in _en_eso:
            return
        fin = _en_eso[clave] = threading.Event()
    r = random.Random(p.cambio)
    try:
        mundos = "\n".join(mundo(p, r) for _ in range(MUNDOS))  # aquí y no en el hilo: la partida sigue cambiando
    except Exception:
        logging.exception("El simulador: no pude describir la partida")
        mundos = ""

    def hacer() -> None:
        dice = ""
        try:
            dice = _probar(mundos) if mundos else ""
        except Exception:
            logging.exception("El simulador")
        with _candado:
            _listo.clear()
            _listo[clave] = dice
            _en_eso.pop(clave, None)
        fin.set()
    threading.Thread(target=hacer, daemon=True, name="simulador").start()


def consejo(p, espera: float = 3.0) -> str:
    """Lo que salió para este momento de la partida, o nada."""
    ir_probando(p)
    clave = (p.sala, p.cambio)
    with _candado:
        fin = _en_eso.get(clave)
    if fin:
        fin.wait(espera)
    with _candado:
        return _listo.get(clave, "")
