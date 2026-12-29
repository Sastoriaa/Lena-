"""«Cuando pase esto, haz aquello»: al abrir o cerrar un programa, al salir de un juego, al terminar una descarga, al volver o a una hora.

Lo que hay que hacer se guarda con sus palabras, y cuando toca se hace como si lo acabara de pedir.
"""

import re
import threading
import time
from datetime import datetime, timedelta

import avisos
import bordes
import idiomas
import ventanas
import vuelta
from comun import DATOS, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "reglas.json"
MAXIMO = 30
EVENTOS = {"abrir_programa": "abras {}", "cerrar_programa": "cierres {}", "empezar_juego": "empieces a jugar", "terminar_juego": "salgas del juego",
           "termina_descarga": "termine la descarga", "volver": "vuelvas al PC", "irse": "te vayas del PC", "llega_correo": "llegue el correo de {}", "hora": "sea la hora"}
SE_FUE, VOLVIO = 5 * 60, 10  # segundos sin tocar el PC para darlo por ido, y para darlo por vuelto
ENTRE_VECES = 60             # segundos: la misma no se repite antes, por si un programa abre y cierra ventanas
TARDE = timedelta(minutes=30)
EXES = {"word": "winword", "powerpoint": "powerpnt", "bloc de notas": "notepad", "block de notas": "notepad", "explorador": "explorer", "explorador de archivos": "explorer",
        "visual studio code": "code", "vs code": "code", "calculadora": "calculatorapp", "edge": "msedge", "navegador": "zen"}
correos = lambda: []      # los que tiene sin leer, según la última revisión; lo pone el servidor
con_google = lambda: True
en_curso = ""  # la que se está cumpliendo: lo que dice ya lo ordenó él
_candado = threading.RLock()


def leer() -> list[dict]:
    return leer_json(ARCHIVO, {"reglas": []})["reglas"]


def _guardar(reglas: list[dict]) -> None:
    escribir_json(ARCHIVO, {"reglas": reglas})


def cuando(r: dict) -> str:
    if r["evento"] == "hora":
        t, ahora = datetime.fromisoformat(r["proxima"]), datetime.now()
        return f"{avisos._cada(r['repetir'])}, a las {t:%H:%M}" if r["repetir"] else idiomas.cuando(t, ahora)
    return ("cada vez que " if r["siempre"] else "cuando ") + EVENTOS[r["evento"]].format(r["cual"].split("/")[0].strip() or "ese programa")


def frase(r: dict) -> str:
    return f"{cuando(r)}: {'recordarte ' if r['tipo'] == 'recordar' else ''}{r['que']}"


def regla(accion: str, evento: str, cual: str, tipo: str, que: str, siempre: bool, repetir: list[str]) -> str:
    if accion == "ver":
        return "\n".join(map(frase, leer())) or "No hay ninguna orden de estas esperando."
    if accion == "quitar":
        return _quitar(que or cual)
    que, cual, ahora = " ".join(que.split())[:300], cual.strip()[:60], datetime.now()
    if evento not in EVENTOS or not que:
        raise Rechazada("Falta qué tiene que pasar, o qué hay que hacer.")
    if evento in ("abrir_programa", "cerrar_programa") and not cual:
        raise Rechazada("Falta de qué programa.")
    if evento == "llega_correo" and not cual:
        raise Rechazada("Falta de quién o de qué es el correo.")
    if evento == "llega_correo" and not con_google():
        raise Rechazada("No tienes acceso a su Gmail ahora mismo, así que no te enterarías.")
    nueva = {"evento": evento, "cual": cual, "tipo": tipo, "que": que, "siempre": bool(siempre), "repetir": [], "proxima": ""}
    ya = [m for m in correos() if es_correo(cual, m)] if evento == "llega_correo" else []
    if evento == "llega_correo":
        nueva["vistos"] = [str(m.get("id")) for m in ya]
    if evento == "hora":
        t = avisos._momento(cual, ahora)
        nueva["repetir"] = [r for r in avisos.REPETIR if r in {normalizar(x) for x in repetir}]
        nueva["dia"] = t.day
        if nueva["repetir"]:
            nueva["siempre"] = True
            if t <= ahora or "cada_mes" not in nueva["repetir"]:
                t = avisos._siguiente(t, nueva["repetir"], ahora, t.day)
        if not ahora < t < ahora + timedelta(days=366):
            raise Rechazada(f"Esa hora ya pasó o queda muy lejos. Ahora es {ahora:%Y-%m-%d %H:%M}.")
        nueva["proxima"] = t.isoformat(timespec="seconds")
    with _candado:
        reglas = leer()
        if len(reglas) >= MAXIMO:
            raise Rechazada("Ya hay demasiadas. Pídele que quite alguna.")
        _guardar([*reglas, nueva])

    def volver() -> str:
        with _candado:
            _guardar([r for r in leer() if r != nueva])
        return "Quité esa orden."
    vuelta.anotar("dejar esa orden para después", volver)
    aviso = " Se revisa cada quince minutos mientras usa el PC." if evento == "llega_correo" else ""
    aviso += f" Ojo: ya tiene sin leer uno que coincide, de {avisos._remitente(ya[0])[1]}; díselo." if ya else ""
    return f"Quedó: {frase(nueva)}. Confírmaselo en pocas palabras.{aviso}"


def _quitar(que: str) -> str:
    buscado = {p[:5] for p in re.findall(r"\w{3,}", normalizar(que))}

    def parecido(r: dict) -> int:
        return len(buscado & {p[:5] for p in re.findall(r"\w{3,}", normalizar(frase(r)))})
    with _candado:
        reglas = leer()
        mejor = max(reglas, key=parecido, default=None)
        if not reglas or buscado and not parecido(mejor):
            raise Rechazada("No hay ninguna así. Las que hay:\n" + "\n".join(map(frase, reglas)) if reglas else "No hay ninguna orden de estas esperando.")
        if not buscado and len(reglas) > 1:
            raise Rechazada("¿Cuál de estas?\n" + "\n".join(map(frase, reglas)))
        _guardar([r for r in reglas if r != mejor])

    def volver() -> str:
        with _candado:
            _guardar([*leer(), mejor])
        return "Volví a dejar esa orden."
    vuelta.anotar("quitar esa orden", volver)
    return f"Quité esta: {frase(mejor)}."


# ---------- Vigilar ----------

def es_correo(cual: str, m: dict) -> bool:
    """`cual` trae una o varias formas de nombrarlo, separadas por /. Basta una, con todas sus palabras."""
    todo = normalizar(" ".join((*avisos._remitente(m), str(m.get("subject") or ""), str(m.get("snippet") or "")[:300])))
    formas = [re.findall(r"\w{3,}", normalizar(f)) for f in cual.split("/")]
    esta = lambda p: re.search(rf"\b{p}\b", todo) if len(p) < 5 else p in todo  # «edu» no es «educación»; «takeout» sí es «googletakeout»
    return any(f and all(map(esta, f)) for f in formas)


def es_programa(cual: str, titulo: str, exe: str) -> bool:
    """«Word» es winword.exe, y no una página que hable de Word. De un sitio sí vale el título: «cuando abra Showdown»."""
    buscado = re.sub(r"^(?:el|la|los|las|mi) ", "", normalizar(cual)).strip()
    nombre = normalizar(exe).removesuffix(".exe")
    if conocido := EXES.get(buscado):
        return nombre.startswith(conocido)
    junto = re.sub(r"\W", "", buscado)
    return len(junto) > 2 and (junto in re.sub(r"\W", "", nombre) or re.search(rf"\b{re.escape(buscado)}\b", normalizar(titulo)) is not None)


class Vigia:
    """Se le pregunta cada pocos segundos qué tocó. Si no hay ninguna regla, no mira nada."""

    def __init__(self):
        self.estaba: dict[str, bool] = {}  # de cada programa que importa, si estaba abierto
        self.falta: dict[str, int] = {}    # y cuántas veces seguidas no se vio
        self.juegos: set[int] = set()
        self.ido: bool | None = None
        self.hecho: dict[str, float] = {}

    def _cambio(self, clave: str, esta: bool) -> str:
        """«abre» o «cierra» si acaba de cambiar. Para darlo por cerrado hay que no verlo dos veces."""
        antes = self.estaba.get(clave)
        self.falta[clave] = 0 if esta else self.falta.get(clave, 0) + 1
        if antes is None or esta == antes or not esta and self.falta[clave] < 2:
            self.estaba[clave] = esta if antes is None else antes
            return ""
        self.estaba[clave] = esta
        return "abre" if esta else "cierra"

    def mirar(self, sin_tocar: float, bajo: bool, ahora: datetime | None = None, reloj: float | None = None) -> list[dict]:
        """Las que ya tocan. `bajo`: acaba de terminar una descarga. Las de una sola vez se borran aquí."""
        reglas, ahora, reloj = leer(), ahora or datetime.now(), time.monotonic() if reloj is None else reloj
        if not reglas:
            self.__init__()
            return []
        hay = {r["evento"] for r in reglas}
        abiertas = ventanas.listar() if hay & {"abrir_programa", "cerrar_programa", "empezar_juego", "terminar_juego"} else []
        paso = set()
        if hay & {"empezar_juego", "terminar_juego"}:
            self.juegos = {v for v in self.juegos if ventanas.abierta(v)} | {v for v, _, _ in abiertas if bordes.juego(v)}
            paso.add({"abre": "empezar_juego", "cierra": "terminar_juego"}.get(self._cambio("(juego)", bool(self.juegos)), ""))
        ido = sin_tocar > SE_FUE if not self.ido else sin_tocar > VOLVIO
        if self.ido is not None and ido != self.ido:
            paso.add("irse" if ido else "volver")
        self.ido = ido
        if bajo:
            paso.add("termina_descarga")
        cambios = {c: self._cambio(normalizar(c), any(es_programa(c, t, p) for _, t, p in abiertas))
                   for c in {r["cual"] for r in reglas if r["evento"] in ("abrir_programa", "cerrar_programa")}}

        def llegaron(r: dict) -> list[str]:
            return [str(m.get("id")) for m in correos() if str(m.get("id")) not in r.get("vistos", ()) and es_correo(r["cual"], m)]

        def toca(r: dict) -> bool:
            if r["evento"] == "llega_correo":
                return bool(llegaron(r))
            if r["evento"] == "hora":
                return datetime.fromisoformat(r["proxima"]) <= ahora
            if r["evento"] in ("abrir_programa", "cerrar_programa"):
                return cambios[r["cual"]] == ("abre" if r["evento"] == "abrir_programa" else "cierra")
            return r["evento"] in paso
        salen = [r for r in reglas if toca(r) and reloj - self.hecho.get(frase(r), -ENTRE_VECES) >= ENTRE_VECES]
        if salen:
            with _candado:
                quedan = []
                for r in leer():
                    if r in salen:
                        self.hecho[frase(r)] = reloj
                        if not r["siempre"]:
                            continue
                        if r["evento"] == "hora":
                            t = avisos._siguiente(datetime.fromisoformat(r["proxima"]), r["repetir"], ahora, r["dia"])
                            r = r | {"proxima": t.isoformat(timespec="seconds")}
                        if r["evento"] == "llega_correo":
                            r = r | {"vistos": [*r.get("vistos", []), *llegaron(r)][-60:]}
                    quedan.append(r)
                _guardar(quedan)
        return [r | {"tarde": r["evento"] == "hora" and ahora - datetime.fromisoformat(r["proxima"]) > TARDE} for r in salen]


def por_correo() -> bool:
    return any(r["evento"] == "llega_correo" for r in leer())


def por_descarga() -> bool:
    return any(r["evento"] == "termina_descarga" for r in leer())
