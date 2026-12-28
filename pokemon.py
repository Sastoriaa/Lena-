"""Las cuentas de Pokémon Champions: daños, velocidades y qué suele llevar cada quien.

Los daños los saca la calculadora de Smogon (`calculadora/`, licencia MIT), dentro del motor de JavaScript de Qt. Lo que suele
llevar cada Pokémon sale de las estadísticas públicas de Smogon, que se bajan una vez al mes.
"""

import atexit
import json
import queue
import re
import threading
import urllib.request
from concurrent.futures import Future
from datetime import date
from functools import lru_cache
from pathlib import Path

from comun import DATOS, Rechazada, escribir_json, leer_json

CALCULADORA = Path(__file__).resolve().parent / "calculadora"
USO = DATOS / "vgc" / "uso.json"
STATS = ("hp", "atk", "def", "spa", "spd", "spe")
ESTADISTICAS = "https://www.smogon.com/stats/"
PUNTOS, TOTAL = 32, 66  # los que se pueden poner en una característica, y en todas
_JS = """
if (!Object.fromEntries) Object.fromEntries = function (e) { var o = {}; Array.from(e).forEach(function (x) { o[x[0]] = x[1]; }); return o; };
var window = this;
"""
_AYUDA = """
var G = calc.Generations.get(0), G9 = calc.Generations.get(9);
function id(t) { return ("" + (t || "")).toLowerCase().replace(/[^a-z0-9]+/g, ""); }
function especie(n) {
  for (var partes = ("" + n).split("-"); partes.length; partes.pop()) { var s = G.species.get(id(partes.join(""))); if (s) return s; }
}
// Cada regulación trae Pokémon que la calculadora todavía no tiene en Champions: esos salen de Escarlata y Púrpura.
function nueva(n) {
  for (var partes = ("" + n).split("-"); partes.length; partes.pop()) { var s = G9.species.get(id(partes.join(""))); if (s) return s; }
}
function buscar(clase, n) { var x = n && (G[clase].get(id(n)) || G9[clase].get(id(n))); return x ? x.name : undefined; }
function golpe(n, quien) {
  var o = {ability: quien.ability, item: quien.item};
  if (!G.moves.get(id(n))) o.overrides = G9.moves.get(id(n));
  return new calc.Move(G, buscar("moves", n), o);
}
function poke(p) {
  var s = especie(p.especie), traida = s ? undefined : nueva(p.especie);
  s = s || traida;
  if (!s) throw new Error("No existe " + p.especie);
  var x = new calc.Pokemon(G, s.name, {level: 50, item: buscar("items", p.objeto), ability: buscar("abilities", p.habilidad) || (s.abilities || {})[0],
    nature: p.naturaleza || "Serious", evs: p.evs || {}, boosts: p.boosts || {}, status: p.estado || "", teraType: undefined, alliesFainted: p.caidos || 0, abilityOn: true,
    overrides: traida});
  if (p.vida !== undefined) x.originalCurHP = Math.max(1, Math.ceil(x.maxHP(true) * p.vida / 100));
  return x;
}
function lote(texto) {
  return JSON.stringify(JSON.parse(texto).map(function (x) {
    try {
      var a = poke(x.a), d = poke(x.d), m = golpe(x.m, a);
      var f = new calc.Field(Object.assign({gameType: "Doubles"}, x.campo, {attackerSide: x.lado_a || {}, defenderSide: x.lado_d || {}}));
      var r = calc.calculate(G, a, d, m, f), rango = r.range(), k = "";
      try { k = r.kochance(false).text; } catch (e) {}
      return {min: Math.floor(rango[0] * 1000 / d.maxHP()) / 10, max: Math.floor(rango[1] * 1000 / d.maxHP()) / 10, mata: k};
    } catch (e) { return {error: "" + e}; }
  }));
}
function ficha(texto) {
  var p = JSON.parse(texto);
  try { var x = poke(p); return JSON.stringify({nombre: x.name, tipos: x.types, stats: x.rawStats, habilidad: x.ability}); } catch (e) { return JSON.stringify({error: "" + e}); }
}
function movimiento(n) {
  var m = G.moves.get(id(n)) || G9.moves.get(id(n));
  return JSON.stringify(m ? {nombre: m.name, clase: m.category || "Status", prioridad: m.priority || 0, tipo: m.type, poder: m.basePower, a: m.target || ""} : null);
}
function nombre(clase, n) { return buscar(clase, n) || ""; }
function especieDe(n) { var s = G.species.get(id(n)) || G9.species.get(id(n)); return s && id(s.name) === id(n) ? s.name : ""; }
"""

# El motor solo se puede usar, y cerrar, desde el hilo que lo creó.
_cola: queue.Queue = queue.Queue()
_hilo: threading.Thread | None = None
_motor = None
_empieza = threading.Lock()
# Las cuentas no dicen la prioridad de lo que no hace daño.
PRIORIDAD = {"helpinghand": 5, "protect": 4, "detect": 4, "endure": 4, "spikyshield": 4, "kingsshield": 4, "banefulbunker": 4, "silktrap": 4, "burningbulwark": 4,
             "obstruct": 4, "wideguard": 3, "quickguard": 3, "craftyshield": 3, "followme": 2, "ragepowder": 2, "allyswitch": 2, "babydolleyes": 1,
             "roar": -6, "whirlwind": -6, "teleport": -6, "trickroom": -7}


def id_(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", texto.lower())


def _trabajar() -> None:
    global _motor
    while (pedido := _cola.get()) is not None:
        hacer, futuro = pedido
        try:
            futuro.set_result(hacer())
        except BaseException as e:
            futuro.set_exception(e)
    if _motor is not None:  # si lo cierra otro hilo, o Python al final, se cae el programa
        import shiboken6
        motor, _motor = _motor, None
        shiboken6.delete(motor)


def _cerrar() -> None:
    if _hilo and _hilo.is_alive():
        _cola.put(None)
        _hilo.join(3)


atexit.register(_cerrar)


def _preparar():
    global _motor
    if _motor is None:
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtQml import QJSEngine
        _preparar.app = QCoreApplication.instance() or QCoreApplication([])  # sin una, el motor se cae
        motor = QJSEngine()
        for codigo in (_JS, *((CALCULADORA / n).read_text(encoding="utf-8") for n in ("datos.js", "calculadora.js")), _AYUDA):
            r = motor.evaluate(codigo)
            if r.isError():
                raise Rechazada(f"La calculadora de daños no cargó: {r.toString()}")
        _motor = motor
    return _motor


def _js(funcion: str, *argumentos: str) -> str:
    def correr() -> str:
        motor = _preparar()
        r = motor.globalObject().property(funcion).call([motor.toScriptValue(a) for a in argumentos])
        if r.isError():
            raise Rechazada(f"La calculadora falló: {r.toString()}")
        return r.toString()
    global _hilo
    with _empieza:
        if _hilo is None:
            _hilo = threading.Thread(target=_trabajar, daemon=True, name="calculadora")
            _hilo.start()
    futuro = Future()
    _cola.put((correr, futuro))
    return futuro.result(30)


def danos(pedidos: list[dict]) -> list[dict]:
    """Muchos de una vez. Cada uno: a, d (atacante y defensor), m (movimiento), campo, lado_a y lado_d. Devuelve porcentajes de la vida total."""
    return json.loads(_js("lote", json.dumps(pedidos))) if pedidos else []


@lru_cache(4000)
def _ficha(texto: str) -> str:
    return _js("ficha", texto)


def ficha(p: dict) -> dict:
    """Tipos y características a nivel 50."""
    return json.loads(_ficha(json.dumps({k: p[k] for k in ("especie", "objeto", "habilidad", "naturaleza", "evs") if p.get(k)}, sort_keys=True)))


@lru_cache(2000)
def movimiento(nombre: str) -> dict | None:
    m = json.loads(_js("movimiento", nombre))
    return m and m | {"prioridad": PRIORIDAD.get(id_(nombre), m["prioridad"])}


@lru_cache(4000)
def nombre(clase: str, texto: str) -> str:
    """El nombre completo de un objeto, habilidad o movimiento («items», «abilities», «moves») que viene pegado."""
    return _js("nombre", clase, texto) or texto


@lru_cache(1000)
def especie(texto: str) -> str:
    """El nombre exacto, o vacío si no existe."""
    return _js("especieDe", texto)


def base(nombre_: str) -> str:
    return re.sub(r"-Mega(?:-[XYZ])?$", "", nombre_)


def mega(especie_: str, objeto: str) -> str:
    """En qué se convierte con ese objeto, o vacío."""
    m = re.fullmatch(r".{3,}ite(?: ?([XYZ]))?", objeto or "")
    if not m or "-Mega" in especie_ or id_(objeto)[:4] != id_(especie_)[:4]:  # Eviolite no es una megapiedra
        return ""
    return especie(f"{especie_.removesuffix('-Eternal')}-Mega" + (f"-{m[1]}" if m[1] else ""))


# ---------- Qué suele llevar cada uno ----------


def _bajar(url: str) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
        return r.read(40_000_000)


def _el_ultimo() -> tuple[str, str]:
    """El mes y el archivo más nuevos de VGC en Champions: primero la regulación vigente y, de ella, la clasificatoria normal."""
    meses = sorted(set(re.findall(r'href="(\d{4}-\d\d)/"', _bajar(ESTADISTICAS).decode())), reverse=True)
    for mes in meses[:3]:
        hay = re.findall(r'href="(gen9championsvgc(\d{4}reg[a-z]+?)(bo3)?-1500\.json)"', _bajar(f"{ESTADISTICAS}{mes}/chaos/").decode())
        if hay:
            return mes, max(hay, key=lambda x: (x[1], not x[2]))[0]
    raise Rechazada("Smogon no tiene estadísticas de Champions.")


def _reducir(crudo: dict, mes: str) -> dict:
    """De megas de detalle a lo que hace falta en una partida."""
    def de(tabla: dict, total: float, n: int, clase: str = "") -> list:
        mejores = sorted(((k, v) for k, v in tabla.items() if k), key=lambda x: -x[1])[:n]
        return [[nombre(clase, k) if clase else k, round(100 * v / total)] for k, v in mejores if v / total >= 0.02]
    salida = {}
    for especie_, d in crudo["data"].items():
        total = sum(d["Abilities"].values())
        if d["usage"] < 0.0005 or total <= 0:
            continue
        salida[especie_] = {"uso": round(100 * d["usage"], 1), "movimientos": de(d["Moves"], total, 10, "moves"), "objetos": de(d["Items"], total, 5, "items"),
                            "habilidades": de(d["Abilities"], total, 3, "abilities"), "repartos": de(d["Spreads"], total, 4) or
                            [[max(d["Spreads"], key=d["Spreads"].get), 1]] if d["Spreads"] else [],
                            "con": [k for k, _ in de(d["Teammates"], total, 6)]}
    formato = crudo["info"]["metagame"]
    return {"mes": mes, "formato": formato, "regulacion": (re.search(r"reg([a-z]+?)(?:bo3)?$", formato) or ["", ""])[1].upper(),
            "partidas": crudo["info"]["number of battles"], "revisado": str(date.today()), "pokemon": salida}


def actualizar_uso() -> bool:
    """Baja las del último mes si hay unas más nuevas que las guardadas."""
    mes, archivo = _el_ultimo()
    guardado = leer_json(USO, {})
    if guardado.get("mes") == mes and guardado.get("formato") == archivo.rpartition("-")[0]:
        escribir_json(USO, guardado | {"revisado": str(date.today())})
        return False
    escribir_json(USO, _reducir(json.loads(_bajar(f"{ESTADISTICAS}{mes}/chaos/{archivo}")), mes))
    _uso.cache_clear()
    return True


@lru_cache(1)
def _uso(_cuando: float) -> dict:
    return leer_json(USO, {})


_actualizando = threading.Lock()


def uso() -> dict:
    """Las guardadas. Si llevan días sin revisarse, busca unas nuevas: la primera vez espera, y después lo hace por detrás."""
    d = _uso(USO.stat().st_mtime if USO.exists() else 0)

    def buscar() -> None:
        if _actualizando.acquire(blocking=False):
            try:
                actualizar_uso()
            except (OSError, ValueError, KeyError, Rechazada):
                pass
            finally:
                _actualizando.release()
    if not d:
        buscar()
        return _uso(USO.stat().st_mtime if USO.exists() else 0)
    if (date.today() - date.fromisoformat(d["revisado"])).days >= 3:
        threading.Thread(target=buscar, daemon=True).start()
    return d


def usual(especie_: str, objeto: str = "") -> tuple[str, dict]:
    """(forma, datos) de lo que suele llevar. Las estadísticas separan a Charizard de sus megas: manda el objeto, y si no se sabe, lo más usado."""
    todos, b = uso().get("pokemon", {}), base(especie_)
    if objeto and (m := mega(b, objeto)) in todos:
        return m, todos[m]
    if "-Mega" in especie_ and especie_ in todos:
        return especie_, todos[especie_]
    formas = [n for n in todos if n == b or (re.fullmatch(re.escape(b.removesuffix("-Eternal")) + r"-Mega(?:-[XYZ])?", n) and not objeto)]
    if not formas and "-" in b:
        return usual(b.rpartition("-")[0], objeto)
    mejor = max(formas, key=lambda n: todos[n]["uso"], default="")
    return (mejor, todos[mejor]) if mejor else ("", {})


def reparto(texto: str) -> tuple[str, dict[str, int]]:
    """«Adamant:2/32/0/0/0/32» → naturaleza y puntos."""
    naturaleza, _, numeros = texto.partition(":")
    return naturaleza, {k: int(n) for k, n in zip(STATS, numeros.split("/")) if n.isdigit() and int(n)}


def leer_equipo(texto: str) -> list[dict]:
    """El texto que da «Export» en Showdown."""
    equipo = []
    for bloque in re.split(r"\n\s*\n", texto.replace("\r", "").strip()):
        lineas = [x.strip() for x in bloque.splitlines() if x.strip() and not x.startswith("===")]
        movs = [m for x in lineas if x.startswith("-") and movimiento(m := nombre("moves", re.sub(r"\[.*", "", x[1:]).strip()))]
        if not lineas or not movs:
            continue
        cabeza, _, objeto = lineas[0].partition(" @ ")
        cabeza = re.sub(r"\s*\((?:M|F|N)\)\s*$", "", cabeza)
        m = re.search(r"\(([^()]+)\)\s*$", cabeza)
        quien = especie((m[1] if m else cabeza).strip()) or especie(cabeza.strip())
        if not quien:
            raise Rechazada(f"No reconozco a «{cabeza.strip()[:30]}» en Champions.")
        campo = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in lineas[1:] if ":" in x)}
        evs = {id_(k): int(n) for n, k in re.findall(r"(\d+) (HP|Atk|Def|SpA|SpD|Spe)\b", campo.get("evs", "") or campo.get("sps", ""))}
        if any(n > PUNTOS for n in evs.values()):  # un equipo de Escarlata y Púrpura, con 252
            evs = {k: min(PUNTOS, (n + 4) // 8) for k, n in evs.items()}
        naturaleza = next((n[1] for x in lineas if (n := re.fullmatch(r"(\w+) Nature", x))), "Serious")
        equipo.append({"especie": quien, "objeto": nombre("items", objeto.strip()) if objeto.strip() else "", "habilidad": nombre("abilities", campo.get("ability", "")) if campo.get("ability") else "",
                       "naturaleza": naturaleza, "evs": evs, "movimientos": movs[:4]})
    if not 1 <= len(equipo) <= 6:
        raise Rechazada("Eso no parece un equipo de Showdown. En su equipo: Import/Export, copiar todo, y pedírmelo otra vez.")
    return equipo
