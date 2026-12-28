"""La compañera de Pokémon Champions: mira la partida que él juega en Pokémon Showdown y piensa la jugada con él.

Entra a la partida como un espectador más, sin su cuenta, y apunta todo lo que se ve: vida, objetos, movimientos usados, clima, Protect
seguidos. Con eso, el equipo que él exportó y lo que suele llevar cada Pokémon, arma las cuentas. La jugada la piensa Claude; ella no toca nada.
"""

import json
import logging
import re
import threading
import time
from collections import Counter
from datetime import date

import pokemon as pk
import simulador
from comun import DATOS, Rechazada, escribir_json, leer_json

ARCHIVO = DATOS / "vgc" / "partidas.json"
SERVIDOR = "wss://sim3.psim.us/showdown/websocket"
CADA = 6              # segundos entre una pregunta y otra de si ya está jugando
SIN_JUGAR = 40 * 60   # si no juega, deja de mirar
PROTEGEN = {"protect", "detect", "endure", "spikyshield", "kingsshield", "banefulbunker", "silktrap", "burningbulwark", "obstruct", "maxguard"}
CLIMAS = {"SunnyDay": ("Sun", "sol"), "RainDance": ("Rain", "lluvia"), "Sandstorm": ("Sand", "tormenta de arena"), "Snowscape": ("Snow", "nieve"), "Snow": ("Snow", "nieve"),
          "DesolateLand": ("Harsh Sunshine", "sol abrasador"), "PrimordialSea": ("Heavy Rain", "lluvia torrencial"), "DeltaStream": ("Strong Winds", "vientos fuertes")}
CAMPOS = {"Electric Terrain": ("Electric", "campo eléctrico"), "Grassy Terrain": ("Grassy", "campo de hierba"), "Misty Terrain": ("Misty", "campo de niebla"),
          "Psychic Terrain": ("Psychic", "campo psíquico")}
LADOS = {"Reflect": ("isReflect", 5), "Light Screen": ("isLightScreen", 5), "Aurora Veil": ("isAuroraVeil", 5), "Tailwind": ("isTailwind", 4)}
RAPIDOS = {"Swift Swim": ("Rain", "Heavy Rain"), "Chlorophyll": ("Sun", "Harsh Sunshine"), "Sand Rush": ("Sand",), "Slush Rush": ("Snow",)}
ESTADOS = {"brn": "quemado", "par": "paralizado", "psn": "envenenado", "tox": "intoxicado", "slp": "dormido", "frz": "congelado"}
STAT = {"atk": "Atq", "def": "Def", "spa": "AtE", "spd": "DfE", "spe": "Vel", "accuracy": "precisión", "evasion": "evasión"}
_REGLAS = ("Regulación actual de Champions: nivel 50, dobles, se eligen 4 de 6, megaevolución y no teracristal; los puntos van de 0 a 32 por característica, 66 en total. "
           "Protegerse dos turnos seguidos sale 1 de cada 3 veces, y tres seguidos, 1 de cada 9. Parálisis: pierde el turno 1 de cada 8. Sueño: 2 o 3 turnos.")
COMO = ("Eres su compañera de equipo, no una enciclopedia: contéstale en una a tres frases, que el turno corre. Si propone una jugada, di si te gusta y por qué, con lo que "
        "puede salir mal y qué harías tú si hay algo mejor. Piensa en lo que el rival quiere hacer: sus jugadas de antes, a quién le conviene atacar, si le toca protegerse, "
        "cambiar o quemar el viento afín o el espacio raro. Usa los cálculos y las velocidades de abajo, no los de memoria, y redondea. Lo «probable» del rival son estadísticas, "
        "no certezas: si la jugada depende de eso, dilo. Los nombres de movimientos y Pokémon, como los diga él. Si está el simulador, apóyate en él: juega "
        "contra un rival que pega bien pero no planea, así que cinco puntos de diferencia no son nada, y si la idea de él sale cerca de la mejor, está bien.")


def al_cambiar(_que: str) -> None:  # el servidor lo reemplaza. «turno», «empieza», «fin», «mirando», «deja»
    pass


def _leer() -> dict:
    return {"usuario": "", "equipos": [], "partidas": []} | leer_json(ARCHIVO, {})


def _cambiar(**que) -> None:
    escribir_json(ARCHIVO, _leer() | que)


# ---------- Lo que se ve en la partida ----------


class Mon:
    """Un Pokémon de la partida, con lo que se le ha visto."""

    def __init__(self, especie: str):
        self.especie = self.preview = especie
        self.vida, self.estado, self.boosts = 100, "", Counter()
        self.movimientos: list[str] = []
        self.objeto = self.habilidad = self.naturaleza = ""
        self.perdio = ""         # el objeto que ya gastó o le quitaron
        self.efectos: dict[str, int] = {}   # Substitute, Encore… y en qué turno empezó
        self.salio = self.abierta = False   # abierta: su hoja se conoce entera
        self.protegido = 0       # turnos seguidos protegiéndose con éxito
        self.ultimo = ""         # el movimiento que usó desde que entró
        self.entro = 0
        self.evs: dict | None = None

    def es(self, especie: str) -> bool:
        a, b = pk.base(self.especie), pk.base(especie)
        return a == b or self.preview == especie or a.split("-")[0] == b.split("-")[0]

    def al_salir(self) -> None:
        self.boosts.clear()
        self.efectos.clear()
        self.protegido, self.ultimo = 0, ""
        if self.estado == "tox":
            self.efectos.clear()


class Partida:
    """Lee el registro de Showdown, línea a línea."""

    def __init__(self, sala: str = ""):
        self.sala, self.formato, self.turno, self.fin = sala, "", 0, ""
        self.nombres = {"p1": "", "p2": ""}
        self.puntos = {"p1": "", "p2": ""}
        self.equipos: dict[str, list[Mon]] = {"p1": [], "p2": []}
        self.campo: dict[str, Mon] = {}          # p1a → quién está
        self.motes: dict[str, Mon] = {}
        self.clima = self.terreno = ""
        self.desde = {}                          # efecto → cuántas veces ha pasado el final de turno desde que empezó
        self.lados: dict[str, dict[str, int]] = {"p1": {}, "p2": {}}
        self.mega = {"p1": "", "p2": ""}
        self.turnos: list[list[str]] = [[]]      # lo que pasó en cada turno, para contarlo
        self.protegio: set[str] = set()
        self.cambio = 0                          # sube con cada línea que importa

    # -- quién es quién

    def _mon(self, quien: str) -> Mon | None:
        lugar, _, mote = quien.partition(": ")
        return self.campo.get(lugar) or self.motes.get(f"{lugar[:2]}: {mote}")

    def _de(self, lado: str, especie: str) -> Mon:
        equipo = self.equipos[lado]
        m = next((x for x in equipo if x.especie == especie), None) or next((x for x in equipo if x.es(especie)), None)
        if m is None:
            m = Mon(especie)
            equipo.append(m)
        return m

    def nombre(self, quien: str) -> str:
        m = self._mon(quien)
        return f"{pk.base(m.especie) if m else quien.partition(': ')[2]} ({self._lado(quien[:2])})"

    def _lado(self, lado: str) -> str:
        return "suyo" if lado == getattr(self, "yo", "") else "rival" if getattr(self, "yo", "") else lado

    def activos(self, lado: str) -> list[Mon]:
        return [m for k in ("a", "b") if (m := self.campo.get(lado + k)) and m.vida > 0]

    # -- leer

    def leer(self, texto: str) -> None:
        for linea in texto.splitlines():
            if linea == "|upkeep":
                self._pasa_turno()
            elif linea.startswith("|") and len(p := linea[1:].split("|")) > 1:
                try:
                    self._linea(p[0], p[1:], linea)
                except (IndexError, ValueError, KeyError, AttributeError):  # una línea rara no tumba la partida
                    logging.debug("VGC: no entendí %s", linea[:120])

    def _apunta(self, texto: str) -> None:
        self.turnos[-1].append(texto)
        self.cambio += 1

    def _vida(self, m: Mon, texto: str) -> None:
        cuanto, _, estado = texto.partition(" ")
        if cuanto == "0" or estado == "fnt":
            m.vida, m.estado = 0, ""
            return
        a, _, b = cuanto.partition("/")
        m.vida = max(1, round(100 * float(a) / float(re.match(r"\d+", b or "100")[0])))
        m.estado = estado.strip()

    def _objeto_visto(self, m: Mon | None, objeto: str) -> None:
        if m and objeto:
            m.objeto = objeto

    def _origen(self, p: list[str], sujeto: str) -> None:
        """«[from] item: Life Orb» y «[of] p2a: X» delatan objetos y habilidades."""
        de = next((x[7:] for x in p if x.startswith("[from] ")), "")
        otro = next((x[5:] for x in p if x.startswith("[of] ")), "")
        clase, _, que = de.partition(": ")
        dueno = self._mon(otro) if otro else self._mon(sujeto)
        if clase == "item" and dueno and not dueno.perdio:
            self._objeto_visto(dueno, que)
        elif clase == "ability" and dueno:
            dueno.habilidad = que

    def _entra(self, p: list[str]) -> None:
        lugar, _, mote = p[0].partition(": ")
        if sale := self.campo.get(lugar):
            sale.al_salir()
        m = self._de(lugar[:2], p[1].split(",")[0])
        m.especie = p[1].split(",")[0]
        m.al_salir()
        m.salio, m.entro = True, self.turno
        self.campo[lugar] = self.motes[f"{lugar[:2]}: {mote}"] = m
        self._vida(m, p[2])

    def _linea(self, que: str, p: list[str], linea: str) -> None:
        quien = p[0]
        if que == "player" and len(p) > 1 and p[1]:
            self.nombres[quien], self.puntos[quien] = p[1], p[3] if len(p) > 3 else ""
        elif que == "tier":
            self.formato = quien
        elif que == "clearpoke":
            self.equipos = {"p1": [], "p2": []}
        elif que == "poke":
            self.equipos[quien].append(Mon(p[1].split(",")[0].replace("-*", "")))
        elif que == "teampreview":
            self.cambio += 1
        elif que == "showteam":
            self._hoja(quien, linea.split("|", 3)[3])
        elif que in ("switch", "drag"):
            antes = self.campo.get(quien[:3])
            self._entra(p)
            self._apunta(f"entra {self.nombre(quien)}" + (f" por {pk.base(antes.especie)}" if antes and antes.vida else ""))
        elif que == "replace":  # era una ilusión
            self._entra([*p[:2], f"{self.campo[quien[:3]].vida}/100"])
        elif que in ("detailschange", "-formechange"):
            self._mon(quien).especie = p[1].split(",")[0]
        elif que == "-mega":
            m = self._mon(quien)
            m.objeto, self.mega[quien[:2]] = p[2], m.preview
            m.habilidad = ""
            self._apunta(f"megaevoluciona {self.nombre(quien)}")
        elif que == "move":
            self._movimiento(quien, p)
        elif que == "cant":
            m = self._mon(quien)
            m.protegido = 0
            m.ultimo = m.ultimo or "-"  # gastó su turno: Fake Out ya no le sirve
            self._apunta(f"{self.nombre(quien)} no pudo moverse ({p[1]})")
        elif que in ("-damage", "-heal", "-sethp"):
            m = self._mon(quien)
            antes = m.vida
            self._vida(m, p[1])
            self._origen(p, quien)
            motivo = next((x[7:] for x in p if x.startswith("[from] ")), "")
            self._apunta(f"{self.nombre(quien)} {antes}→{m.vida} %" + (f" por {motivo.partition(': ')[2] or motivo}" if motivo else ""))
        elif que == "faint":
            m = self._mon(quien)
            m.vida = 0
            m.al_salir()
            self._apunta(f"cae {self.nombre(quien)}")
        elif que == "-status":
            self._mon(quien).estado = p[1]
            self._origen(p, quien)
            self._apunta(f"{self.nombre(quien)} queda {ESTADOS.get(p[1], p[1])}")
        elif que == "-curestatus":
            if m := self._mon(quien):
                m.estado = ""
        elif que == "-cureteam":
            for m in self.equipos[quien[:2]]:
                m.estado = ""
        elif que in ("-boost", "-unboost"):
            m, n = self._mon(quien), int(p[2]) * (1 if que == "-boost" else -1)
            m.boosts[p[1]] = max(-6, min(6, m.boosts[p[1]] + n))
            if n:
                self._apunta(f"{self.nombre(quien)} {n:+d} {STAT.get(p[1], p[1])}")
        elif que == "-setboost":
            self._mon(quien).boosts[p[1]] = int(p[2])
        elif que in ("-clearboost", "-clearpositiveboost", "-clearnegativeboost", "-invertboost"):
            b = self._mon(quien).boosts
            for k in b:
                b[k] = -b[k] if que == "-invertboost" else 0 if que == "-clearboost" or (b[k] > 0) == (que == "-clearpositiveboost") else b[k]
        elif que == "-clearallboost":
            for m in self.campo.values():
                m.boosts.clear()
        elif que == "-copyboost":
            self._mon(quien).boosts = Counter(self._mon(p[1]).boosts)
        elif que == "-swapboost":
            a, b = self._mon(quien), self._mon(p[1])
            for k in ([x.strip() for x in p[2].split(",")] if len(p) > 2 and not p[2].startswith("[") else STAT):
                a.boosts[k], b.boosts[k] = b.boosts[k], a.boosts[k]
        elif que == "-weather":
            if "[upkeep]" not in p:
                self.clima = "" if quien == "none" else quien
                self.desde["clima"] = 0
                self._origen(p, "")
                self._apunta(f"clima: {CLIMAS.get(quien, ('', 'normal'))[1]}")
        elif que in ("-fieldstart", "-fieldend"):
            efecto = quien.removeprefix("move: ")
            if efecto in CAMPOS:
                self.terreno = efecto if que == "-fieldstart" else ""
                efecto = "terreno"
            if que == "-fieldstart":
                self.desde[efecto] = 0
            else:
                self.desde.pop(efecto, None)
            self._origen(p, "")
            self._apunta(f"{'empieza' if que == '-fieldstart' else 'se acaba'} {quien.removeprefix('move: ')}")
        elif que in ("-sidestart", "-sideend"):
            efecto = p[1].removeprefix("move: ")
            lado = self.lados[quien[:2]]
            if que == "-sidestart":
                lado[efecto] = 0
            else:
                lado.pop(efecto, None)
            self._apunta(f"{'empieza' if que == '-sidestart' else 'se acaba'} {efecto} ({self._lado(quien[:2])})")
        elif que == "-swapsideconditions":
            self.lados = {"p1": self.lados["p2"], "p2": self.lados["p1"]}
        elif que == "-start":
            efecto = p[1].removeprefix("move: ").removeprefix("ability: ")
            self._mon(quien).efectos[efecto] = self.turno
            self._apunta(f"{self.nombre(quien)}: {efecto}")
        elif que == "-end":
            self._mon(quien).efectos.pop(p[1].removeprefix("move: ").removeprefix("ability: "), None)
        elif que == "-singleturn":
            if pk.id_(p[1].removeprefix("move: ")) in PROTEGEN:
                self.protegio.add(quien[:3])
        elif que == "-activate" and len(p) > 1:
            clase, _, efecto = p[1].partition(": ")
            if clase == "ability":
                self._mon(quien).habilidad = efecto
            elif clase == "item":
                self._objeto_visto(self._mon(quien), efecto)
        elif que == "-item":
            m = self._mon(quien)
            m.objeto, m.perdio = p[1], ""
        elif que == "-enditem":
            m = self._mon(quien)
            m.perdio, m.objeto = p[1], ""
            self._apunta(f"{self.nombre(quien)} gasta o pierde {p[1]}")
        elif que == "-ability":
            self._mon(quien).habilidad = p[1]
        elif que == "-crit":
            self._apunta("golpe crítico")
        elif que in ("-miss", "-fail"):
            self._apunta(f"{'falla' if que == '-miss' else 'no funciona'} {self.nombre(quien)}")
        elif que == "swap":
            a = quien[:3]
            b = a[:2] + ("b" if a[2] == "a" else "a")
            if a in self.campo and b in self.campo:
                self.campo[a], self.campo[b] = self.campo[b], self.campo[a]
        elif que == "turn":
            self.turno = int(quien)
            self.turnos.append([])
            self.cambio += 1
        elif que == "win":
            self.fin = quien
            self.cambio += 1
        elif que == "tie":
            self.fin = "empate"

    def _movimiento(self, quien: str, p: list[str]) -> None:
        m, cual = self._mon(quien), p[1]
        prestado = any(x.startswith("[from]") for x in p) or cual == "Struggle"  # Dancer, Copycat… no son de los suyos
        if not prestado:
            m.ultimo = cual
            if cual not in m.movimientos:
                m.movimientos.append(cual)
        a = p[2] if len(p) > 2 and ": " in p[2] and p[2] != quien else ""
        ancho = next((x[9:] for x in p if x.startswith("[spread] ")), "")
        self._apunta(f"{self.nombre(quien)} usa {cual}" + (f" sobre {self.nombre(a)}" if a and not ancho else ""))

    def _pasa_turno(self) -> None:
        for d in (self.desde, *self.lados.values()):
            for k in d:
                d[k] += 1
        for lugar, m in self.campo.items():
            m.protegido = m.protegido + 1 if lugar in self.protegio else 0
        self.protegio.clear()

    def _hoja(self, lado: str, empacado: str) -> None:
        """La hoja de equipo abierta: «Mote|Especie|Objeto|Habilidad|Mov,Mov|Naturaleza|…», separados por «]»."""
        for uno in empacado.split("]"):
            c = uno.split("|")
            if len(c) < 6:
                continue
            m = self._de(lado, pk.especie(c[1] or c[0]) or c[1] or c[0])
            m.objeto, m.habilidad = m.objeto or ("" if m.perdio else pk.nombre("items", c[2])), m.habilidad or pk.nombre("abilities", c[3])
            m.movimientos = [pk.nombre("moves", x) for x in c[4].split(",") if x]
            m.naturaleza, m.abierta = c[5], True
        self.cambio += 1

    # -- lo que suele llevar

    def conocer(self, equipo: list[dict]) -> None:
        """Le pone a los suyos lo que dice el equipo que exportó."""
        for s in equipo:
            if m := next((x for x in self.equipos[self.yo] if x.es(s["especie"])), None):
                m.movimientos, m.naturaleza, m.evs, m.abierta = list(s["movimientos"]), s["naturaleza"], s["evs"], True
                m.objeto = m.objeto or ("" if m.perdio else s["objeto"])
                m.habilidad = m.habilidad or s["habilidad"]


def _duracion(efecto: str, m: Partida) -> str:
    """Cuántos turnos le quedan, contando este. Con el objeto que lo alarga serían ocho: eso no se ve."""
    van = m.desde[efecto]
    if efecto == "clima" and m.clima in ("DesolateLand", "PrimordialSea", "DeltaStream"):
        return ""
    return f", {'le queda' if 5 - van == 1 else 'le quedan'} {5 - van}" if van < 5 else ", alargado"


# ---------- Las cuentas ----------


def _set(m: Mon, puede_mega: bool) -> dict:
    """Lo que lleva, y lo que no se ha visto, con lo más usado. `mega`: la forma en la que quedaría si megaevoluciona."""
    _, u = pk.usual(m.especie, m.objeto)
    objeto = m.objeto or ("" if m.perdio else (u.get("objetos") or [[""]])[0][0])
    mega = pk.mega(m.especie, objeto) if puede_mega else ""
    forma = mega or m.especie
    repartos = [pk.reparto(r) + (n,) for r, n in u.get("repartos", [])]
    propios = [r for r in repartos if r[0] == m.naturaleza] or repartos
    naturaleza, evs = (m.naturaleza, m.evs) if m.evs is not None else (m.naturaleza or propios[0][0], propios[0][1]) if propios else (m.naturaleza or "Serious", {})
    vistos = {pk.id_(x) for x in m.movimientos}
    probables = [] if m.abierta else [(x, n) for x, n in u.get("movimientos", []) if pk.id_(x) not in vistos and n >= 15][:max(0, 6 - len(vistos))]
    habilidad = "" if mega else m.habilidad or (u.get("habilidades") or [[""]])[0][0] if "-Mega" not in m.especie else ""
    return {"forma": forma, "objeto": objeto, "habilidad": habilidad, "naturaleza": naturaleza, "evs": evs, "movimientos": list(m.movimientos), "probables": probables,
            "objeto_visto": bool(m.objeto), "repartos": repartos, "mega": mega}


def _calc(m: Mon, s: dict, en_campo: bool = True) -> dict:
    return {"especie": s["forma"], "objeto": s["objeto"], "habilidad": s["habilidad"], "naturaleza": s["naturaleza"], "evs": s["evs"], "vida": m.vida,
            "boosts": {k: v for k, v in m.boosts.items() if v and k in pk.STATS} if en_campo else {}, "estado": m.estado}


def _lado_js(p: Partida, lado: str) -> dict:
    d = {js: True for nombre, (js, _) in LADOS.items() if nombre in p.lados[lado]}
    if any("Friend Guard" == m.habilidad for m in p.activos(lado)):
        d["isFriendGuard"] = True
    return d


def _campo_js(p: Partida, solo: bool) -> dict:
    d = {"gameType": "Singles" if solo else "Doubles"}
    if p.clima:
        d["weather"] = CLIMAS.get(p.clima, ("",))[0]
    if p.terreno:
        d["terrain"] = CAMPOS[p.terreno][0]
    return d


def velocidad(p: Partida, lado: str, m: Mon, s: dict, evs: dict | None = None, naturaleza: str = "", en_campo: bool = True) -> int:
    f = pk.ficha({"especie": s["forma"], "naturaleza": naturaleza or s["naturaleza"], "evs": s["evs"] if evs is None else evs})
    v = f.get("stats", {}).get("spe", 0)
    b = m.boosts["spe"] if en_campo else 0
    v = int(v * (2 + b) / 2 if b >= 0 else v * 2 / (2 - b))
    habilidad = s["habilidad"] or f.get("habilidad", "")
    if CLIMAS.get(p.clima, ("",))[0] in RAPIDOS.get(habilidad, ()) and p.clima or (habilidad == "Surge Surfer" and p.terreno == "Electric Terrain") \
            or (habilidad == "Unburden" and m.perdio and en_campo):
        v *= 2
    if s["objeto"] == "Choice Scarf":
        v = int(v * 1.5)
    if "Tailwind" in p.lados[lado]:
        v *= 2
    if m.estado == "par" and habilidad != "Quick Feet":
        v //= 2
    return v


def _pega(p: Partida, a: tuple[str, Mon, dict], d: tuple[str, Mon, dict], movs: list[str], en_a: bool = True, en_d: bool = True) -> list[tuple[str, dict]]:
    """Qué le hace cada movimiento, de mayor a menor. Los de estado no cuentan."""
    solo = len(p.activos(d[0])) == 1 and en_d
    pedidos = [{"a": _calc(a[1], a[2], en_a), "d": _calc(d[1], d[2], en_d), "m": x, "campo": _campo_js(p, solo), "lado_a": _lado_js(p, a[0]), "lado_d": _lado_js(p, d[0])}
               for x in movs if (f := pk.movimiento(x)) and f["clase"] != "Status"]
    r = [(x["m"], y) for x, y in zip(pedidos, pk.danos(pedidos)) if "min" in y]
    return sorted(r, key=lambda x: -x[1]["max"])


def _dice(nombre: str, r: dict, vida: int, marca: str = "") -> str:
    """«Close Combat 88–104 %, mata casi siempre». Los porcentajes son de la vida entera."""
    if r["max"] == 0:
        return f"{nombre}{marca} nada"
    mata = " ¡mata!" if r["min"] >= vida else f" mata a veces" if r["max"] >= vida else ""
    return f"{nombre}{marca} {r['min']:.0f}–{r['max']:.0f}%{mata}"


def _linea_de(p: Partida, lado: str, m: Mon, s: dict) -> str:
    """Cómo está uno: vida, objeto, habilidad, cambios y velocidad."""
    suyo = lado == p.yo
    trozos = [f"{m.especie} {m.vida}%"]
    if s["mega"]:
        trozos.append("puede megaevolucionar" if suyo or m.objeto else "quizá megaevolucione")
    if s["objeto"]:
        trozos.append(f"@{s['objeto']}" + ("" if suyo or s["objeto_visto"] else "?"))
    elif m.perdio:
        trozos.append(f"ya sin objeto ({m.perdio})")
    if m.habilidad:
        trozos.append(m.habilidad)
    if m.estado:
        trozos.append(ESTADOS.get(m.estado, m.estado))
    trozos += [f"{v:+d} {STAT[k]}" for k, v in m.boosts.items() if v and k in STAT]
    trozos += [e for e in m.efectos if not e.startswith("typechange")]
    if m in p.campo.values() and m.vida:
        v = velocidad(p, lado, m, s)
        if suyo and m.evs is not None:
            trozos.append(f"velocidad {v}")
        else:
            tope = velocidad(p, lado, m, s, {"spe": 32}, "Jolly")
            trozos.append(f"velocidad probable {v}" + (f", máxima {tope}" if tope > v else ""))
        if m.protegido:
            trozos.append(f"acaba de protegerse{f' {m.protegido} veces' if m.protegido > 1 else ''}: repetirlo le sale 1 de cada {3 ** m.protegido}")
        if m.entro == p.turno - 1 and p.turno > 1 or p.turno <= 1:
            if "Fake Out" in m.movimientos:
                trozos.append("puede usar Fake Out")
    if not suyo:
        trozos.append("movimientos: " + (", ".join(m.movimientos) or "ninguno visto") + (f"; probables: {', '.join(f'{x} {n}%' for x, n in s['probables'])}" if s["probables"] else ""))
    else:
        trozos.append("movimientos: " + ", ".join(m.movimientos or [x for x, _ in s["probables"]]))
    return "- " + ", ".join(trozos)


def _todos(s: dict) -> tuple[list[str], dict[str, str]]:
    """Los vistos y los probables juntos, y cómo se marca cada uno."""
    return [*s["movimientos"], *(x for x, _ in s["probables"])], {x: "?" for x, _ in s["probables"]}


def analizar(p: Partida) -> str:
    """Todo lo que hace falta para pensar el turno, en una sola lectura."""
    yo, el = p.yo, "p2" if p.yo == "p1" else "p1"
    sets = {id(m): _set(m, not p.mega[lado]) for lado in ("p1", "p2") for m in p.equipos[lado]}
    u = pk.uso()
    cabeza = f"{p.formato or 'Pokémon Champions'} contra {p.nombres[el]}{f' ({p.puntos[el]})' if p.puntos[el] else ''}. "
    if p.fin:
        return cabeza + ("Ganó él." if p.fin == p.nombres[yo] else "Empate." if p.fin == "empate" else "Perdió.") + "\n" + _ultimos(p, 3)
    pie = (f"\nLo marcado con «?» o «probable» sale de las estadísticas de {u['mes']} (Reg {u['regulacion']}), con el reparto de puntos más usado." if u else "\nNo pude bajar las estadísticas de uso: lo del rival que no se ha visto no lo sé.")
    if not p.turno:
        return cabeza + "Están eligiendo los cuatro.\n" + _vista_previa(p, yo, el, sets) + pie
    lineas = [cabeza + f"Turno {p.turno}."]
    campo = [f"{CLIMAS[p.clima][1]}{_duracion('clima', p)}"] if p.clima in CLIMAS else []
    campo += [f"{CAMPOS[p.terreno][1]}{_duracion('terreno', p)}"] if p.terreno else []
    campo += [f"espacio raro (el más lento va primero){_duracion('Trick Room', p)}"] if "Trick Room" in p.desde else []
    for lado, de in ((yo, "suyo"), (el, "del rival")):
        campo += [f"{k} {de}, le quedan {n}" if (n := LADOS.get(k, ('', 5))[1] - v) > 0 else f"{k} {de}" for k, v in p.lados[lado].items()]
    lineas.append("Campo: " + ("; ".join(campo) or "nada") + ".")
    mios, suyos = p.activos(yo), p.activos(el)
    banca = [m for m in p.equipos[yo] if m not in mios and m.vida and m.salio]
    sin_salir = [m for m in p.equipos[yo] if not m.salio]
    lineas += ["Suyos, en el campo:", *(_linea_de(p, yo, m, sets[id(m)]) for m in mios)]
    if banca or sin_salir:
        lineas.append("Atrás: " + ", ".join([f"{m.especie} {m.vida}%" for m in banca] + [f"{m.especie} (no ha salido{'' if len([x for x in p.equipos[yo] if x.salio]) < 4 else ', no lo trajo'})" for m in sin_salir]))
    lineas += ["Del rival, en el campo:", *(_linea_de(p, el, m, sets[id(m)]) for m in suyos)]
    atras = [m for m in p.equipos[el] if m not in suyos]
    vistos = sum(m.salio for m in p.equipos[el])
    if atras:
        lineas.append("Atrás: " + ", ".join(f"{m.especie} " + (f"{m.vida}%" if m.salio and m.vida else "cayó" if m.salio else "sin ver") for m in atras if m.salio or vistos < 4))
    orden = sorted([(velocidad(p, l, m, sets[id(m)]), m, l) for l, ms in ((yo, mios), (el, suyos)) for m in ms], key=lambda x: x[0], reverse="Trick Room" not in p.desde)
    lineas.append("Orden probable a igual prioridad: " + " > ".join(f"{pk.base(m.especie)}{'' if l == yo else ' rival'} {v}" for v, m, l in orden))
    lineas.append("Lo que pegan los suyos (en % de la vida total):")
    for a in mios:
        for d in suyos:
            r = _pega(p, (yo, a, sets[id(a)]), (el, d, sets[id(d)]), _todos(sets[id(a)])[0])
            lineas.append(f"- {pk.base(a.especie)} a {pk.base(d.especie)}: " + ("; ".join(_dice(x, y, d.vida) for x, y in r[:4]) or "nada"))
    lineas.append("Lo que pueden pegarle:")
    for a in suyos:
        movs, marca = _todos(sets[id(a)])
        for d in mios:
            r = _pega(p, (el, a, sets[id(a)]), (yo, d, sets[id(d)]), movs)
            lineas.append(f"- {pk.base(a.especie)} a {pk.base(d.especie)}: " + ("; ".join(_dice(x, y, d.vida, marca.get(x, "")) for x, y in r[:4]) or "nada"))
        if len(mios) > 0 and (cambios := banca + (sin_salir if len(mios) + len(banca) < 4 and not any(not m.vida for m in p.equipos[yo]) else [])):
            peor = [(d, _pega(p, (el, a, sets[id(a)]), (yo, d, sets[id(d)]), movs, True, False)[:1]) for d in cambios[:4]]
            lineas.append("  si cambia a: " + "; ".join(f"{pk.base(d.especie)} recibe {_dice(r[0][0], r[0][1], d.vida, marca.get(r[0][0], ''))}" for d, r in peor if r))
    lineas.append(_ultimos(p, 3))
    if costumbres := _costumbres(p, el):
        lineas.append("Costumbres del rival: " + costumbres)
    if consejo := simulador.consejo(p):
        lineas.append(consejo)
    return "\n".join(lineas) + pie


def _ultimos(p: Partida, n: int) -> str:
    hechos = [(i, t) for i, t in enumerate(p.turnos) if t][-n:]
    return "\n".join(f"{f'Turno {i}' if i else 'Al empezar'}: {'; '.join(t)}." for i, t in hechos)


def _costumbres(p: Partida, el: str) -> str:
    """Cada cuánto se protege y cambia: sirve para adivinar lo que hará."""
    protege, cambia, turnos = Counter(), 0, 0
    for t in p.turnos[1:]:
        if not t:
            continue
        turnos += 1
        for x in t:
            if m := re.match(r"(.+) \(rival\) usa (.+?)(?: sobre|$)", x):
                protege[m[1]] += pk.id_(m[2]) in PROTEGEN
            cambia += bool(re.match(r"entra .+ \(rival\) por", x))
    if turnos < 2:
        return ""
    return "; ".join([f"{k} se protegió {n} de {turnos} turnos" for k, n in protege.items() if n] + ([f"cambió {cambia} veces"] if cambia else [])) or "ni se protege ni cambia"


def _vista_previa(p: Partida, yo: str, el: str, sets: dict) -> str:
    """Los seis de cada lado y quién le gana a quién, para elegir cuatro y con cuáles salir."""
    lineas = ["Los suyos:"]
    for lado in (yo, el):
        if lado == el:
            lineas.append("Los del rival:")
        for m in p.equipos[lado]:
            s = sets[id(m)]
            movs = m.movimientos or [f"{x} {n}%" for x, n in s["probables"]]
            lineas.append(f"- {m.especie} @{s['objeto'] or 'sin objeto'}{'' if m.abierta else '?'}, velocidad {velocidad(p, lado, m, s, en_campo=False)}: {', '.join(movs)}")
    lineas.append("El mejor golpe de cada uno, suyo contra rival / rival contra suyo:")
    for a in p.equipos[yo]:
        celdas = []
        for d in p.equipos[el]:
            ida = _pega(p, (yo, a, sets[id(a)]), (el, d, sets[id(d)]), _todos(sets[id(a)])[0], False, False)[:1]
            vuelta = _pega(p, (el, d, sets[id(d)]), (yo, a, sets[id(a)]), _todos(sets[id(d)])[0], False, False)[:1]
            celdas.append(f"{pk.base(d.especie)} {ida[0][1]['max'] if ida else 0:.0f}/{vuelta[0][1]['max'] if vuelta else 0:.0f}")
        lineas.append(f"- {pk.base(a.especie)}: " + ", ".join(celdas))
    return "\n".join(lineas)


# ---------- Mirar la partida ----------


class _Mirador(threading.Thread):
    """Un espectador: pregunta si ya está jugando, entra a su partida y la va leyendo."""

    def __init__(self, usuario: str):
        super().__init__(daemon=True, name="vgc")
        self.usuario, self.seguir = usuario, True
        self.partida: Partida | None = None
        self.anterior: Partida | None = None
        self.vistas: set[str] = set()
        self.aviso = "Buscando su partida."
        self.visto = time.monotonic()

    def run(self) -> None:
        from websockets.exceptions import WebSocketException
        from websockets.sync.client import connect
        fallos = 0
        while self.seguir and time.monotonic() - self.visto < SIN_JUGAR:
            try:
                with connect(SERVIDOR, max_size=None, open_timeout=15) as c:
                    fallos = 0
                    self._mirar(c)
            except (OSError, WebSocketException, TimeoutError):
                fallos += 1
                self.aviso = "Showdown no contesta."
                time.sleep(min(30, 2 ** fallos))
            except Exception:
                logging.exception("VGC")
                break
        if mirador is self:
            dejar()

    def _mirar(self, c) -> None:
        listo, pregunto = False, 0.0
        if self.partida and not self.partida.fin:  # se había caído la conexión: el registro llega otra vez, entero
            self.vistas.discard(self.partida.sala)
        while self.seguir:
            if listo and (not self.partida or self.partida.fin) and time.monotonic() - pregunto > CADA:
                if time.monotonic() - self.visto > SIN_JUGAR:
                    return
                c.send(f"|/cmd userdetails {self.usuario}")
                pregunto = time.monotonic()
            try:
                texto = c.recv(timeout=1)
            except TimeoutError:
                continue
            if "|challstr|" in texto:
                listo = True
            elif texto.startswith("|queryresponse|userdetails|"):
                if sala := self._su_sala(json.loads(texto.split("|", 3)[3])):
                    c.send(f"|/join {sala}")
            elif texto.startswith(">battle-"):
                sala, _, resto = texto[1:].partition("\n")
                self.recibir(sala, resto)
                if self.partida and self.partida.fin and self.partida.sala == sala:
                    c.send(f"|/leave {sala}")

    def _su_sala(self, d: dict) -> str:
        salas = d.get("rooms")
        if not salas:
            self.aviso = f"El usuario {self.usuario} no aparece conectado en Showdown." if salas is False or not d.get("name") else "Está en Showdown, pero no en una partida que se vea."
            return ""
        juega = [k.lstrip("☆★ ") for k, v in salas.items() if isinstance(v, dict) and any(pk.id_(str(v.get(x, ""))) == self.usuario for x in ("p1", "p2"))]
        nuevas = [s for s in juega if s.startswith("battle-") and s not in self.vistas]
        self.aviso = "Está en Showdown, pero no en una partida que se vea."
        return max(nuevas, key=lambda s: int((re.findall(r"\d+", s.split("-")[2] if s.count("-") > 1 else "") or [0])[0]), default="")

    def recibir(self, sala: str, texto: str) -> None:
        if "|init|battle" in texto:
            self.vistas.add(sala)
            self.partida = Partida(sala)
        p = self.partida
        if not p or p.sala != sala:
            return
        turno, empezado = p.turno, bool(getattr(p, "yo", ""))
        # El lado se sabe por los nombres, que vienen al principio: así el resto ya se cuenta como «suyo» y «rival».
        for linea in re.findall(r"^\|player\|.+$", texto, re.M):
            p.leer(linea)
        if not empezado:
            p.yo = next((k for k, v in p.nombres.items() if pk.id_(v) == self.usuario), "")
            if not p.yo:
                return
        p.leer(texto)
        self.visto = time.monotonic()
        if any(p.equipos.values()) and not getattr(p, "listo", False):
            p.listo = True
            self._ponerle_equipo(p)
        elif "|showteam|" in texto:
            self._ponerle_equipo(p)
        if p.fin:
            _guardar(p)
            self.anterior = p
            al_cambiar("fin")
        elif not empezado:
            al_cambiar("empieza")
        elif p.turno != turno:
            simulador.ir_probando(p)
            al_cambiar("turno")

    def _ponerle_equipo(self, p: Partida) -> None:
        suyos = [m.preview for m in p.equipos[p.yo]]
        mejor = max(_leer()["equipos"], key=lambda e: sum(any(m.es(s["especie"]) for m in p.equipos[p.yo]) for s in e["pokemon"]), default=None)
        if mejor and sum(any(m.es(s["especie"]) for m in p.equipos[p.yo]) for s in mejor["pokemon"]) >= max(1, len(suyos) - 1):
            p.conocer(mejor["pokemon"])
            p.conoce = True
        a, el = self.anterior, "p2" if p.yo == "p1" else "p1"
        if a and a.nombres.get(a_el := "p2" if a.yo == "p1" else "p1") == p.nombres[el]:  # al mejor de tres: lo visto en la anterior sigue valiendo
            for m in p.equipos[el]:
                if (v := next((x for x in a.equipos[a_el] if x.preview == m.preview), None)) and not m.abierta:
                    m.movimientos, m.objeto, m.habilidad = list(v.movimientos), v.objeto or v.perdio, v.habilidad if "-Mega" not in v.especie else ""


mirador: _Mirador | None = None
_dado = (None, -1)  # hasta dónde se le contó ya a Claude


def en_partida() -> bool:
    return bool(mirador and (p := mirador.partida) and getattr(p, "yo", "") and not p.fin)


def ficha() -> str:
    """Lo que dice el letrero de la ventana."""
    if not mirador:
        return ""
    if en_partida():
        p = mirador.partida
        return f"VGC · turno {p.turno}" if p.turno else "VGC · eligiendo equipo"
    return "VGC · esperando partida"


_SE_DICEN = ("Protect", "Fake Out", "Tailwind", "Trick Room", "viento afín", "espacio raro", "Mega", "prioridad", "turno", "Showdown", "Terastal", "Follow Me",
             "Rage Powder", "Helping Hand", "Wide Guard", "Parting Shot", "Intimidate")


def palabras() -> list[str]:
    """Lo que el oído debe esperar mientras juega: los doce Pokémon, y los movimientos que llevan o suelen llevar."""
    if not en_partida():
        return []
    salen = list(_SE_DICEN)
    for m in (m for lado in mirador.partida.equipos.values() for m in lado):
        salen += [pk.base(m.especie).split("-")[0], *m.movimientos, *(n for n, _ in pk.usual(m.especie)[1].get("movimientos", [])[:6])]
    return list(dict.fromkeys(salen))


def contexto() -> str:
    """La partida, si cambió desde la última vez que se le contó: va con lo que él dice, y así ella no pierde un viaje pidiéndola."""
    global _dado
    if not en_partida():
        return ""
    p = mirador.partida
    if _dado == (p.sala, p.cambio):
        return ""
    primera = _dado[0] != p.sala
    _dado = (p.sala, p.cambio)
    try:
        return (f"{COMO}\n{_REGLAS}\n" if primera else "") + analizar(p) + ("" if getattr(p, "conoce", False) else "\n" + _SIN_EQUIPO)
    except Exception:
        logging.exception("VGC: el análisis")
        return "No pude sacar las cuentas de este turno."


_SIN_EQUIPO = ("Su equipo exacto no lo tienes: los movimientos y puntos de los suyos también son probables. Cuando acabe, no antes, dile que en Showdown abra su equipo, "
               "Import/Export, copie todo y te diga «guarda mi equipo».")


def al_terminar() -> str:
    """Lo que lee Claude cuando se acaba una partida, para comentarla en una frase."""
    if not mirador or not (p := mirador.partida) or not p.fin or p.turno < 2:
        return ""
    return (f"[Nadie te ha hablado: se acabó su partida de Pokémon.\n{analizar(p)}\nDile en una o dos frases cómo la viste: el turno que la decidió y, si perdió, qué probarías distinto la "
            f"próxima. Sin consuelo de cajón ni repetirle el resultado, que ya lo vio.{'' if getattr(p, 'conoce', False) else ' ' + _SIN_EQUIPO}]")


def dejar() -> None:
    global mirador
    if m := mirador:
        mirador, m.seguir = None, False
        al_cambiar("deja")


# ---------- Lo que queda guardado ----------


def _guardar(p: Partida) -> None:
    el = "p2" if p.yo == "p1" else "p1"
    d = _leer()
    if any(x["sala"] == p.sala for x in d["partidas"]):
        return
    d["partidas"].append({"sala": p.sala, "dia": str(date.today()), "formato": p.formato, "rival": p.nombres[el], "turnos": p.turno,
                          "resultado": "ganó" if p.fin == p.nombres[p.yo] else "empató" if p.fin == "empate" else "perdió",
                          "suyos": [m.preview for m in p.equipos[p.yo]], "saco": [m.preview for m in p.equipos[p.yo] if m.salio],
                          "rivales": [m.preview for m in p.equipos[el]], "sacaron": [m.preview for m in p.equipos[el] if m.salio],
                          "final": _ultimos(p, 4)[:1500]})
    d["partidas"] = d["partidas"][-400:]
    escribir_json(ARCHIVO, d)


def _historial() -> str:
    todas = _leer()["partidas"]
    if not todas:
        return "Todavía no has visto ninguna partida suya."
    gano = sum(x["resultado"] == "ganó" for x in todas)
    contra, con = {}, {}
    for x in todas:
        for tabla, quienes in ((contra, x["sacaron"]), (con, x["saco"])):
            for q in quienes:
                tabla.setdefault(q, []).append(x["resultado"] == "ganó")
    def tasa(t: dict, reves: bool) -> str:
        r = sorted(((sum(v) / len(v), len(v), k) for k, v in t.items() if len(v) >= 3), reverse=reves)[:5]
        return ", ".join(f"{k} ({round(100 * a)} % en {n})" for a, n, k in r) or "faltan partidas"
    ultimas = "\n".join(f"- {x['dia']}: {x['resultado']} contra {', '.join(x['rivales'])} en {x['turnos']} turnos; sacó {', '.join(x['saco'])}" for x in todas[-6:])
    return (f"{len(todas)} partidas, ganó {gano} ({round(100 * gano / len(todas))} %).\nLe cuesta contra: {tasa(contra, False)}\nLe va mejor con: {tasa(con, True)}\nLas últimas:\n{ultimas}\n"
            f"El final de la última:\n{todas[-1]['final']}")


# ---------- La herramienta ----------


def _uno(texto: str) -> dict:
    """«Garchomp», o con detalles entre comas: «Garchomp, Life Orb, Jolly». Lo que no diga, lo más usado, o lo de su equipo si es suyo."""
    cabeza, *resto = [x.strip() for x in texto.split(",") if x.strip()]
    quien = pk.especie(cabeza)
    if not quien:
        raise Rechazada(f"No reconozco a «{cabeza[:30]}». Escribe el nombre en inglés, como en Showdown.")
    m = Mon(quien)
    if suyo := next((s for e in reversed(_leer()["equipos"]) for s in e["pokemon"] if s["especie"] == quien), None) if any("suyo" == x.lower() for x in resto) else None:
        m.objeto, m.habilidad, m.naturaleza, m.evs, m.movimientos, m.abierta = suyo["objeto"], suyo["habilidad"], suyo["naturaleza"], suyo["evs"], suyo["movimientos"], True
    for x in resto:
        n = pk.id_(x)
        if n in NATURALEZAS:
            m.naturaleza = NATURALEZAS[n]
        elif pk.nombre("items", x) != x or pk.id_(pk.nombre("items", n)) == n and pk.nombre("items", n) != n:
            m.objeto = pk.nombre("items", x)
        elif pk.nombre("abilities", n) != n:
            m.habilidad = pk.nombre("abilities", n)
    s = _set(m, bool(m.objeto and pk.mega(quien, m.objeto)))
    return {"mon": m, "set": s}


NATURALEZAS = {n.lower(): n for n in ("Hardy Lonely Brave Adamant Naughty Bold Docile Relaxed Impish Lax Timid Hasty Serious Jolly Naive Modest Mild Quiet Bashful Rash "
                                      "Calm Gentle Sassy Careful Quirky").split()}


def vgc(accion: str, texto: str, contra: str, portapapeles=None) -> str:
    global mirador
    if accion == "mirar":
        usuario = pk.id_(texto) or _leer()["usuario"]
        if not usuario:
            raise Rechazada("No sabes su nombre de usuario en Pokémon Showdown. Pregúntaselo (que lo deletree si hace falta) y vuelve a llamar con él en texto.")
        if usuario != _leer()["usuario"]:
            _cambiar(usuario=usuario)
        if mirador and mirador.is_alive() and mirador.usuario == usuario:
            return contexto() or f"Ya la estás mirando. {'' if en_partida() else mirador.aviso}"
        dejar()
        mirador = _Mirador(usuario)
        mirador.start()
        al_cambiar("mirando")
        hasta = time.monotonic() + 12
        while time.monotonic() < hasta and not en_partida() and (mirador.aviso == "Buscando su partida." or time.monotonic() < hasta - 8):
            time.sleep(0.3)
        if en_partida():
            return contexto()
        return (f"{mirador.aviso} Te quedas mirando: cuando empiece, la lees sola y él te puede hablar sin decir tu nombre. Tiene que ser una partida pública "
                "(sin el candado de privada). " + ("" if _leer()["equipos"] else "Todavía no tienes su equipo: dile que en Showdown abra Import/Export, copie todo y te diga «guarda mi equipo»."))
    if accion == "partida":
        global _dado
        _dado = (_dado[0], -1)
        if en_partida():
            return contexto()
        if mirador:
            return f"No está en una partida que puedas ver. {mirador.aviso} Si la está jugando, mírala con ver_pantalla."
        raise Rechazada("No estás mirando ninguna partida: usa «mirar». Si juega en otra parte, mírala con ver_pantalla y usa «calcular».")
    if accion == "guardar_equipo":
        equipo = pk.leer_equipo(portapapeles() if portapapeles else texto)
        clave = sorted(x["especie"] for x in equipo)
        guardados = [e for e in _leer()["equipos"] if sorted(x["especie"] for x in e["pokemon"]) != clave]
        _cambiar(equipos=[*guardados, {"dia": str(date.today()), "pokemon": equipo}][-20:])
        if mirador and en_partida():
            mirador._ponerle_equipo(mirador.partida)
        return "Guardado su equipo: " + "; ".join(f"{x['especie']} @{x['objeto'] or 'sin objeto'} ({', '.join(x['movimientos'])})" for x in equipo)
    if accion == "ver_equipos":
        e = _leer()["equipos"]
        return "\n".join(f"{x['dia']}: " + "; ".join(f"{s['especie']} @{s['objeto']}, {s['habilidad']}, {s['naturaleza']}, {'/'.join(str(s['evs'].get(k, 0)) for k in pk.STATS)}, {', '.join(s['movimientos'])}"
                                                     for s in x["pokemon"]) for x in e) or "No tienes ninguno guardado."
    if accion == "consultar":
        quien = _uno(texto)
        forma, u = pk.usual(quien["mon"].especie, quien["mon"].objeto)
        f = pk.ficha({"especie": quien["set"]["forma"]})
        if not u:
            return f"{quien['mon'].especie}: tipos {'/'.join(f.get('tipos', []))}. Casi no se usa: no hay estadísticas suyas."
        def lista(k: str) -> str:
            return ", ".join(f"{x} {n}%" for x, n in u[k])
        return (f"{forma} en {pk.uso()['mes']}, Reg {pk.uso()['regulacion']}: lo lleva el {u['uso']} % de los equipos. Tipos {'/'.join(pk.ficha({'especie': forma}).get('tipos', []))}.\n"
                f"Movimientos: {lista('movimientos')}\nObjetos: {lista('objetos')}\nHabilidades: {lista('habilidades')}\nRepartos (PS/Atq/Def/AtE/DfE/Vel): {lista('repartos')}\n"
                f"Suele ir con: {', '.join(u['con'])}")
    if accion == "calcular":
        a, d = _uno(texto), _uno(contra)
        p = Partida()
        p.yo = "p1"
        movs = a["set"]["movimientos"] or [x for x, _ in a["set"]["probables"]]
        pedidos = [x for y in texto.split(",")[1:] if (x := pk.nombre("moves", pk.id_(y))) != pk.id_(y) and pk.movimiento(x)]
        r = _pega(p, ("p1", a["mon"], a["set"]), ("p2", d["mon"], d["set"]), pedidos or movs, False, False)
        va, vd = (velocidad(p, "p1", x["mon"], x["set"], en_campo=False) for x in (a, d))
        def de(x: dict) -> str:
            s = x["set"]
            return f"{s['forma']} @{s['objeto'] or 'sin objeto'}, {s['naturaleza']} {'/'.join(str(s['evs'].get(k, 0)) for k in pk.STATS)}"
        return (f"{de(a)} (velocidad {va}) contra {de(d)} (velocidad {vd}):\n" + ("\n".join(f"- {_dice(x, y, 100)}{f' ({y['mata']})' if y['mata'] else ''}" for x, y in r) or "No le hace daño.")
                + "\nSin clima ni campo, en dobles. Lo que él no dijo es lo más usado.")
    if accion == "historial":
        return _historial()
    dejar()
    return "Dejas de mirar sus partidas."
