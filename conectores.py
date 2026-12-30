"""Los programas de otros que Lena sabe usar.

Cada uno es un archivo en `~/.lena/conectados/`: se agrega o se quita sin tocar ni reiniciar a Lena. Hay de dos tipos:

- «mcp»: el programa trae conexión para asistentes y él mismo dice qué sabe hacer. Queda abierto mientras se usa.
- «ordenes»: se maneja escribiéndole órdenes, y sus acciones están descritas en el archivo.

    {"nombre": "Filee", "para": "pasar un archivo a otro formato", "tipo": "ordenes", "comando": ["{aqui}/filee.exe"],
     "acciones": {"convertir": {"dice": "…", "orden": ["convert", "{archivo}", ["--to", "{formato}"]],
                                "datos": {"archivo": {"tipo": "archivo", "dice": "…"}, "formato": {"dice": "…"}}}},
     "libres": ["convertir"]}

En el comando, {aqui} es su carpeta (`conectados/<nombre>`), {programas} es `~/.lena/programas`, {lena} la del programa de Lena y {python} el suyo. Con `suelto` se abre y no se le espera.
`necesita` son archivos que deben existir para que aparezca, y `sobra_con`, los que hacen que ya no.
Uno que trabaje mucho rato por detrás puede dejar un recado al terminar, y Lena lo cuenta: `~/.lena/recados/<nombre>.json`, con `texto`, `contexto` y `archivo`.
`cada` es algo que se hace solo cada tantas horas, como una copia: {"horas": 24, "accion": "hacer"}; con "quieto": 5, solo si lleva cinco minutos sin tocar el PC. `al_abrir` es una acción para cuando Lena se abre.
`frases` son las órdenes que se hacen al instante, sin gastar el plan de Claude, porque no hay nada que pensar:

    "frases": [{"oye": "(?:abre|muestra) (?:el )?(?P<cual>tablero|menu)", "accion": "panel", "datos": {"como": "abrir"}}]

`oye` tiene que ser la frase entera, en minúsculas y sin tildes ni signos, y lo que nombre entre paréntesis llena ese dato. `cambia` traduce lo dicho a lo
que recibe el programa, `por` multiplica un número (minutos a segundos), y con `abierto` solo vale si ese programa está corriendo. Si la acción no se nota
sola, su `queda` se ve un momento en pantalla. Cuando algo falla, lo resuelve Claude.
Con `repite`, el guion dice en su primer renglón, como un objeto JSON, con qué datos se haría lo mismo otro día: {"cual": "button «Guardar»"}, porque «e12» ya
será otro. Así se puede aprender como truco. `mira` son las acciones que solo miran, y no hace falta repetir (si falta, son las de `leen`).
Lo que no esté en `libres` pide permiso: que el programa diga que algo es inofensivo no basta, eso se revisa al agregarlo.
Si la acción trae `basta_con`, no se pregunta cuando lo pidió con esas palabras (una expresión regular), y con `nombro`, si además dijo esos datos.
Aun siendo libre, una acción puede preguntar: `pulsa` nombra el dato con lo que dice el botón que va a oprimir (el de pagar o borrar se pregunta), y `lo_dijo`
los datos que, después de leer algo ajeno, tienen que venir de esa persona. En los «mcp», `pregunta_con` son palabras que siempre se preguntan, como «overwrite».
"""

import asyncio
import concurrent.futures
import contextlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

import vuelta
from comun import CASA, DATOS, LINUX, Imagen, Rechazada, correr, escribir_json, leer_json, normalizar

CARPETA = DATOS / "conectados"
RECADOS = DATOS / "recados"  # lo que un programa dejó dicho al terminar algo largo
HORARIOS = DATOS / "horarios.json"  # cuándo le toca otra vez a lo que se hace solo
QUIETO = 180  # segundos sin usarse para cerrarlo
ABRIR, USAR = 40, 120  # cuánto se le espera
LARGO = 20_000
COPIA = 300_000_000  # más grande que esto no se copia antes de que un programa lo toque
TIPOS = ("texto", "numero", "si_o_no", "opcion", "archivo", "carpeta", "ruta", "destino", "archivos")  # «ruta»: archivo o carpeta
NUMEROS = {n: k for k, n in enumerate("cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho "
                                      "diecinueve veinte".split())} | {"un": 1, "una": 1, "veinticinco": 25, "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60}
_NOMBRE = re.compile(r"[a-z0-9][a-z0-9_-]{0,40}")


# ---------- La lista ----------

def lista() -> dict[str, dict]:
    """Los que están encendidos. Se lee cada vez: así uno nuevo sirve de una."""
    hay = {}
    for archivo in sorted(CARPETA.glob("*.json")):
        try:
            d = json.loads(archivo.read_text(encoding="utf-8"))
            if not _NOMBRE.fullmatch(archivo.stem) or d.get("tipo") not in ("mcp", "ordenes") or not d["comando"] or not d["nombre"]:
                raise ValueError("le falta algo")
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as e:
            logging.warning("No sirve la conexión %s: %s", archivo.name, e)
            continue
        if d.get("encendido", True) and all(Path(_aqui(archivo.stem, x)).exists() for x in d.get("necesita", ())) and not any(Path(_aqui(archivo.stem, x)).exists() for x in d.get("sobra_con", ())):
            hay[archivo.stem] = d
    return hay


def resumen() -> str:
    """Una línea por programa, para que sepa cuáles tiene."""
    return "\n".join(f"- {clave}: {d.get('para') or d['nombre']}" for clave, d in lista().items())


_frases: tuple[tuple, list] = ((), [])


def _las_frases() -> list[tuple[re.Pattern, str, dict]]:
    """De los archivos, y solo si cambiaron: se consultan con cada cosa que oye."""
    global _frases
    try:
        huella = tuple((x.name, x.stat().st_mtime_ns) for x in os.scandir(CARPETA) if x.name.endswith(".json"))
    except OSError:
        return []
    if huella != _frases[0]:
        hay = []
        for clave, d in lista().items():
            for f in d.get("frases", ()):
                try:
                    hay.append((re.compile(f["oye"]), clave, f))
                except (re.error, KeyError, TypeError) as e:
                    logging.warning("No sirve una frase de %s: %s", clave, e)
        _frases = huella, hay
    return _frases[1]


def _corriendo(exe: str) -> bool:
    return any((p.info["name"] or "").lower() == exe.lower() for p in psutil.process_iter(["name"]))


def _numero(texto: str) -> int | None:
    return int(texto) if texto.isdigit() else NUMEROS.get(texto)


def frase(texto: str) -> tuple[str, dict] | None:
    """La orden, si lo que dijo es una de las frases de algún programa. Llega sin tildes ni signos."""
    for patron, clave, f in _las_frases():
        if not (m := patron.fullmatch(texto)) or f.get("abierto") and not _corriendo(f["abierto"]):
            continue
        datos = dict(f.get("datos", {}))
        for nombre, dicho in m.groupdict().items():
            if dicho is None:
                continue
            valor = f.get("cambia", {}).get(dicho, dicho)
            if nombre in f.get("por", {}) or nombre in f.get("numeros", ()):
                if (n := _numero(valor)) is None:
                    return None
                valor = n * f.get("por", {}).get(nombre, 1)
            datos[nombre] = valor
        return "usar_programa", {"programa": clave, "accion": f["accion"], "datos": json.dumps(datos, ensure_ascii=False)}
    return None


def queda(programa: str, accion: str) -> str:
    """Lo que se ve en pantalla al hacerlo, si no se nota solo."""
    try:
        return str(_cual(programa)[1]["acciones"][accion].get("queda", ""))
    except (Rechazada, KeyError):
        return ""


def _cual(programa: str) -> tuple[str, dict]:
    hay, buscado = lista(), normalizar(programa)
    for clave, d in hay.items():
        if buscado in (clave, normalizar(d["nombre"])):
            return clave, d
    raise Rechazada(f"No tengo conectado «{programa}». Tengo: {', '.join(hay) or 'ninguno todavía'}.")


def _aqui(clave: str, texto: str) -> str:
    for marca, cual in (("{aqui}", CARPETA / clave), ("{casa}", CASA), ("{programas}", DATOS / "programas"), ("{lena}", Path(__file__).parent),
                         ("{python}", sys.executable.replace("pythonw", "python"))):
        texto = texto.replace(marca, str(cual))
    return os.path.expandvars(texto)


def _comando(clave: str, d: dict) -> list[str]:
    orden = [_aqui(clave, x) for x in d["comando"]]
    if not Path(orden[0]).is_file():
        raise Rechazada(f"{d['nombre']} está en la lista, pero no lo encuentro en el PC.")
    return orden


def _entorno(clave: str, d: dict) -> dict[str, str]:
    return {k: _aqui(clave, str(v)) for k, v in d.get("entorno", {}).items()}


def programas(programa: str) -> str:
    """Sin nombre, cuáles hay; con nombre, qué sabe hacer y qué datos pide."""
    if not programa.strip():
        return resumen() or "Todavía no hay ningún programa conectado."
    clave, d = _cual(programa)
    vetadas = set(d.get("prohibidas", ()))
    if d["tipo"] == "ordenes":
        acciones = {n: (a.get("dice", ""), _describir(a.get("datos", {}))) for n, a in d["acciones"].items()}
    else:
        acciones = {n: (t.description or "", _esquema(t.input_schema)) for n, t in _abierto(clave, d).acciones.items()}
    partes = [f"{d['nombre']}: {d.get('para', '')}"] + ([d["consejo"]] if d.get("consejo") else [])
    partes += [f"- {n}: {' '.join(dice.split())[:600]}\n  datos: {datos}" for n, (dice, datos) in acciones.items() if n not in vetadas]
    return "\n".join(partes)[:LARGO]


def _describir(datos: dict) -> str:
    return "; ".join(f"{k} ({', '.join(filter(None, (x.get('tipo', 'texto'), '/'.join(map(str, x.get('entre', ()))), 'opcional' if x.get('opcional') else '')))})"
                     f"{': ' + x['dice'] if x.get('dice') else ''}" for k, x in datos.items()) or "ninguno"


def _esquema(e: dict) -> str:
    return json.dumps({"properties": (e or {}).get("properties", {}), "required": (e or {}).get("required", [])}, ensure_ascii=False)[:3000]


# ---------- Lo que se hace solo ----------

_abrio: set[str] = set()
_haciendo = threading.Lock()


def a_su_hora(ahora: float | None = None, sin_tocar: float = 0) -> None:
    """Cumple `al_abrir` una vez y `cada` cuando le toca. Si una falla, se prueba más tarde. `sin_tocar`: segundos que lleva quieto el PC."""
    if not _haciendo.acquire(blocking=False):  # todavía va con la anterior
        return
    try:
        ahora, horarios = ahora or time.time(), leer_json(HORARIOS, {})
        for clave, d in lista().items():
            if d.get("al_abrir") and clave not in _abrio:
                _abrio.add(clave)
                _solo(clave, d, d["al_abrir"])
            if (c := d.get("cada")) and ahora >= horarios.get(clave, 0) and sin_tocar >= 60 * c.get("quieto", 0):
                horarios[clave] = ahora + 3600 * (c["horas"] if _solo(clave, d, c["accion"]) else min(c["horas"], 1))
                escribir_json(HORARIOS, horarios)
    finally:
        _haciendo.release()


def recados() -> list[dict]:
    """Lo que dejaron dicho los programas conectados. Cada uno se cuenta una vez."""
    salida = []
    for p in sorted(RECADOS.glob("*.json")):
        d = leer_json(p, {})
        p.unlink(missing_ok=True)
        if p.stem in lista():
            salida.append({k: str(d.get(k) or "")[:500] for k in ("texto", "contexto", "archivo")} | {"privado": es_privado(p.stem)})
    return [r for r in salida if r["texto"]]


def _solo(clave: str, d: dict, accion: str) -> bool:
    try:
        if d["tipo"] != "ordenes" or not {accion, "*"} & set(d.get("libres", ())):
            raise Rechazada("no es una acción libre")
        _con_ordenes(clave, d, accion, {})
        return True
    except (Rechazada, OSError) as e:
        logging.info("%s no hizo solo «%s»: %s", d["nombre"], accion, str(e)[:200])
        return False


# ---------- Permisos ----------

def permiso(programa: str, accion: str, datos: str, leyo_contenido: bool, dicho: list[str] = ()) -> dict | None:
    """None si puede hacerse sin preguntar; si no, lo que se le muestra para aprobar."""
    clave, d = _cual(programa)
    if accion in d.get("prohibidas", ()):
        raise Rechazada("Esa acción está apagada en ese programa.")
    valores = leer_datos(datos)
    if d["tipo"] == "ordenes":
        a = _accion(d, accion)
        _llenar(a, valores)  # de una vez, para no pedirle permiso para algo que no va a salir
    else:
        _revisar_rutas(d, valores)
    libres = d.get("libres", ()) if not leyo_contenido else d.get("libres_siempre", d.get("libres", ()))
    if (accion in libres or "*" in libres) and not _duda(d, accion, valores, leyo_contenido, dicho):
        return None
    a = d["acciones"][accion] if d["tipo"] == "ordenes" else {}
    if a.get("basta_con") and ordeno(a["basta_con"], dicho) and all(nombro(str(valores.get(x, "")), dicho) for x in a.get("nombro", ())):
        return None
    detalle = "\n".join(f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in valores.items())
    return {"titulo": f"Usar {d['nombre']}", "motivo": accion.replace("_", " "), "detalle": detalle[:4000] or "Sin más datos"}


def _duda(d: dict, accion: str, valores: dict, leyo_contenido: bool, dicho: list[str]) -> bool:
    """`pulsa`: el botón que va a oprimir, que puede ser el de pagar. `lo_dijo`: lo que, después de leer algo ajeno, tiene que venir de esa persona."""
    a = d["acciones"][accion] if d["tipo"] == "ordenes" else {}
    return bool(_menciona(valores, d.get("pregunta_con", ())) or a.get("pulsa") and delicado(str(valores.get(a["pulsa"], "")), dicho)
                or leyo_contenido and any(not de_fiar(str(valores[x]), dicho) for x in a.get("lo_dijo", ()) if valores.get(x)))


def _menciona(valor, palabras) -> bool:
    if isinstance(valor, dict):
        return any(k in palabras and v not in (False, None, "") or _menciona(v, palabras) for k, v in valor.items())
    return any(_menciona(v, palabras) for v in valor) if isinstance(valor, list) else isinstance(valor, str) and valor.split("=")[0] in palabras


def trae_ajeno(programa: str, accion: str = "") -> bool:
    """Si lo que devuelve lo escribió alguien más: una página, un documento. Las de `ayuda` solo dicen cómo se usa."""
    try:
        d = _cual(programa)[1]
        return bool(d.get("ajeno", True)) and accion not in d.get("ayuda", ())
    except Rechazada:
        return True


def solo_mira(programa: str, accion: str) -> bool:
    """Si esa acción es para enterarse de algo y no hay que darla otra vez para repetir lo que se hizo."""
    try:
        d = _cual(programa)[1]
    except Rechazada:
        return False
    return accion in d.get("mira", d.get("leen", ()))


def usa_internet(programa: str) -> bool:
    """Si lo que se le pasa puede salir del PC."""
    try:
        return bool(_cual(programa)[1].get("internet", True))
    except Rechazada:
        return True


def es_privado(programa: str) -> bool:
    try:
        return bool(_cual(programa)[1].get("privado", True))
    except Rechazada:
        return True


def leer_datos(datos) -> dict:
    if isinstance(datos, str):
        try:
            datos = json.loads(datos or "{}")
        except ValueError:
            raise Rechazada('Los datos van como un objeto JSON, por ejemplo {"archivo": "…"}.') from None
    if not isinstance(datos, dict):
        raise Rechazada("Los datos van como un objeto JSON.")
    return datos


def _ruta(texto: str, existe: bool | None = None) -> Path:
    from herramientas import ruta_permitida  # ella carga este módulo
    p = ruta_permitida(texto)
    if existe and not p.exists():
        raise Rechazada(f"No existe: {p}")
    return p


_SE_SALE = re.compile(r"(?:^|[\\/])\.\.(?:[\\/]|$)")
_ES_RUTA = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/(?!/)|~[\\/]|file:)")


def _revisar_rutas(d: dict, valor) -> None:
    """Un programa MCP recibe lo que Claude le mande: ninguna ruta puede salirse de las carpetas de esa persona."""
    if isinstance(valor, dict):
        for v in valor.values():
            _revisar_rutas(d, v)
    elif isinstance(valor, list):
        for v in valor:
            _revisar_rutas(d, v)
    elif isinstance(valor, str) and _SE_SALE.search(valor) and "://" not in valor:
        raise Rechazada("Usa la ruta completa, sin «..».")
    elif isinstance(valor, str) and "\n" not in valor and _ES_RUTA.match(valor):
        if valor.startswith("file:") or valor.startswith("\\\\"):
            raise Rechazada("Esa ruta no la puede abrir. Usa la de una carpeta de este PC.")
        if not d.get("rutas_libres"):  # los que usan / para otra cosa, como un trozo de una dirección
            _ruta(valor)


def _rutas(valor) -> list[Path]:
    """Los archivos que se le nombran a un programa MCP."""
    if isinstance(valor, (dict, list)):
        return [p for v in (valor.values() if isinstance(valor, dict) else valor) for p in _rutas(v)]
    return [Path(valor)] if isinstance(valor, str) and "\n" not in valor and "://" not in valor and _ES_RUTA.match(valor) else []


# ---------- Los que se manejan con órdenes ----------

def _accion(d: dict, accion: str) -> dict:
    if accion not in d.get("acciones", {}):
        raise Rechazada(f"{d['nombre']} no tiene la acción «{accion}». Tiene: {', '.join(d.get('acciones', {}))}.")
    return d["acciones"][accion]


def _valor(nombre: str, x: dict, v) -> str | list[str]:
    tipo = x.get("tipo", "texto")
    if tipo == "archivos":
        if not isinstance(v, list) or not v:
            raise Rechazada(f"«{nombre}» es una lista de archivos.")
        return [str(_ruta(str(r), True)) for r in v]
    if tipo in ("archivo", "carpeta", "ruta", "destino"):
        p = _ruta(str(v), tipo != "destino")
        if tipo == "destino" and p.exists() and not (x.get("carpeta") and p.is_dir()):  # sin preguntar, nunca se reemplaza nada
            raise Rechazada(f"Ya existe {p}: usa otro nombre.")
        if tipo == "archivo" and not p.is_file() or tipo == "carpeta" and not p.is_dir():
            raise Rechazada(f"«{nombre}» debe ser {'un archivo' if tipo == 'archivo' else 'una carpeta'}.")
        return str(p)
    if tipo == "si_o_no":
        return "si" if v in (True, "true", "si", "sí") else ""
    if tipo == "numero":
        try:
            n = float(v)
        except (TypeError, ValueError):
            raise Rechazada(f"«{nombre}» es un número.") from None
        return str(int(n)) if n == int(n) else str(n)
    texto = str(v)
    if tipo == "opcion" and texto not in map(str, x.get("entre", ())):
        raise Rechazada(f"«{nombre}» puede ser: {', '.join(map(str, x.get('entre', ())))}.")
    if texto.startswith("-") and not x.get("con_guion"):  # el programa lo tomaría como una orden suya
        raise Rechazada(f"«{nombre}» no puede empezar con un guion.")
    return texto


def _llenar(a: dict, valores: dict) -> list[str]:
    """La orden con los datos en su sitio. Un grupo entre corchetes se salta si le falta un dato."""
    datos = a.get("datos", {})
    if sobran := set(valores) - set(datos):
        raise Rechazada(f"Esa acción no recibe: {', '.join(sorted(sobran))}. Recibe: {', '.join(datos) or 'nada'}.")
    listos = {}
    for nombre, x in datos.items():
        v = valores.get(nombre, x.get("si_falta"))
        if v is None or v == "" or v == []:
            if not x.get("opcional") and "si_falta" not in x:
                raise Rechazada(f"Falta «{nombre}»: {x.get('dice', '')}")
            continue
        listos[nombre] = _valor(nombre, x, v)

    def poner(trozos: list) -> list[str] | None:
        orden = []
        for t in trozos:
            if isinstance(t, list):
                orden += poner(t) or []
                continue
            usa = re.findall(r"\{(\w+)\}", t)
            if any(not listos.get(n) for n in usa):
                return None
            if usa and t == f"{{{usa[0]}}}" and isinstance(listos[usa[0]], list):
                orden += listos[usa[0]]
            elif not (usa and t == f"{{{usa[0]}}}" and datos[usa[0]].get("tipo") == "si_o_no"):  # solo decide si va su grupo
                orden.append(re.sub(r"\{(\w+)\}", lambda m: str(listos[m[1]]), t))
        return orden

    if (orden := poner(a["orden"])) is None:
        raise Rechazada("Falta un dato para esa acción.")
    return orden


def _con_ordenes(clave: str, d: dict, accion: str, valores: dict) -> str:
    a = _accion(d, accion)
    orden = _comando(clave, d) + _llenar(a, valores)
    if a.get("suelto"):
        subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=CASA, close_fds=True, start_new_session=LINUX,
                         env={k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")} | _entorno(clave, d))
        return a.get("queda", "Se está abriendo.")
    codigo, salida = correr(orden, int(a.get("segundos", d.get("segundos", USAR))), **_entorno(clave, d))
    if codigo not in a.get("bien", [0]):
        raise Rechazada(f"{d['nombre']} no pudo. Dijo: {salida[-1500:] or f'nada, solo el código {codigo}'}")
    if a.get("repite"):  # lo dice el guion en su primer renglón, antes de nada que venga de una ventana o de una página
        primero, _, salida = salida.partition("\n")
        try:
            _hilo.repite = {str(k): str(v) for k, v in json.loads(primero).items()}
        except (ValueError, AttributeError):
            _hilo.repite, salida = {"cual": ""}, f"{primero}\n{salida}"
    return salida or "Hecho."


# ---------- Los que traen conexión ----------

_bucle: asyncio.AbstractEventLoop | None = None
_abiertos: dict[str, "_Abierto"] = {}
_candado = threading.Lock()


def _en_el_bucle() -> asyncio.AbstractEventLoop:
    global _bucle
    if _bucle is None or _bucle.is_closed():
        _bucle = asyncio.new_event_loop()
        threading.Thread(target=_bucle.run_forever, name="conectores", daemon=True).start()
    return _bucle


class _Abierto:
    """Un programa andando. Todo lo suyo pasa en una sola tarea, que es como lo pide la librería."""

    def __init__(self, clave: str, d: dict):
        self.clave, self.nombre, self.firma = clave, d["nombre"], json.dumps(d, sort_keys=True)
        self.comando, self.entorno = _comando(clave, d), _entorno(clave, d)
        self.quieto = float(d.get("quieto", QUIETO))
        self.acciones: dict = {}
        self.en_uso = 0
        self.listo: concurrent.futures.Future = concurrent.futures.Future()
        self.cola: asyncio.Queue = asyncio.Queue()
        self.fin = threading.Event()
        self.tarea = asyncio.run_coroutine_threadsafe(self._vivir(), _en_el_bucle())

    async def _vivir(self) -> None:
        from mcp import ClientSession, StdioServerParameters, types
        from mcp.client.stdio import stdio_client
        from mcp.shared.exceptions import ConnectionClosedError, MCPError, RequestTimeoutError
        pedido = None
        try:
            donde = CARPETA / self.clave
            donde.mkdir(parents=True, exist_ok=True)
            como = StdioServerParameters(command=self.comando[0], args=self.comando[1:], env=self.entorno, cwd=donde)
            with (donde / "ultimo.log").open("w", encoding="utf-8", errors="replace") as quejas:
                async with stdio_client(como, errlog=quejas) as (lee, escribe), ClientSession(lee, escribe) as sesion:
                    await sesion.initialize()
                    pagina = await sesion.list_tools()
                    hay = list(pagina.tools)
                    while pagina.next_cursor and len(hay) < 2000:
                        pagina = await sesion.list_tools(params=types.PaginatedRequestParams(cursor=pagina.next_cursor))
                        hay += pagina.tools
                    self.acciones = {t.name: t for t in hay}
                    self.listo.set_result(None)
                    while True:
                        try:
                            pedido = await asyncio.wait_for(self.cola.get(), self.quieto)
                        except TimeoutError:
                            if self.en_uso:
                                continue
                            return
                        accion, valores, segundos, futuro = pedido
                        if futuro.set_running_or_notify_cancel():
                            try:
                                futuro.set_result(await sesion.call_tool(accion, valores, read_timeout_seconds=segundos))
                            except (ConnectionClosedError, RequestTimeoutError):
                                raise
                            except MCPError as e:  # no le gustó ese pedido, pero sigue andando
                                futuro.set_exception(Rechazada(f"{self.nombre} no pudo: {_causa(e)}"))
                        pedido = None
        except asyncio.CancelledError:
            pass
        except BaseException as e:  # se cerró, no contestó o nunca abrió: quien espera se entera y la próxima vez se abre otro
            logging.info("%s se cerró: %s", self.nombre, _causa(e))
            self._avisar(pedido, _causa(e))
        finally:
            self._avisar(pedido, "se cerró")
            while not self.cola.empty():
                self._avisar(self.cola.get_nowait(), "se cerró")
            with _candado:
                if _abiertos.get(self.clave) is self:
                    del _abiertos[self.clave]
            self.fin.set()

    def _avisar(self, pedido, que: str) -> None:
        for f in (self.listo, pedido and pedido[3]):
            if f and not f.done():
                with contextlib.suppress(concurrent.futures.InvalidStateError):
                    f.set_exception(Rechazada(f"{self.nombre} no terminó: {que}."))

    def usar(self, accion: str, valores: dict, segundos: float):
        futuro: concurrent.futures.Future = concurrent.futures.Future()
        self.en_uso += 1
        try:
            _en_el_bucle().call_soon_threadsafe(self.cola.put_nowait, (accion, valores, segundos, futuro))
            return futuro.result(segundos + 10)
        except concurrent.futures.TimeoutError:
            self.cerrar()
            raise Rechazada(f"{self.nombre} tardó más de {segundos:.0f} segundos y lo cerré.") from None
        finally:
            self.en_uso -= 1

    def cerrar(self) -> None:
        self.tarea.cancel()


def _causa(e: BaseException) -> str:
    while isinstance(e, BaseExceptionGroup):  # la librería los envuelve
        e = e.exceptions[0]
    texto = " ".join(str(e).split())[:300]
    return "tardó demasiado" if "imed out" in texto or isinstance(e, TimeoutError) or "Timeout" in type(e).__name__ else \
        "el programa se cerró solo" if "losed" in texto or isinstance(e, (BrokenPipeError, ConnectionError)) else texto or type(e).__name__


def _abierto(clave: str, d: dict) -> _Abierto:
    with _candado:
        a = _abiertos.get(clave)
        if a and (a.fin.is_set() or a.firma != json.dumps(d, sort_keys=True)):  # le cambiaron la configuración
            a.cerrar()
            a = None
        if not a:
            a = _abiertos[clave] = _Abierto(clave, d)
    try:
        a.listo.result(float(d.get("abrir", ABRIR)))
    except concurrent.futures.TimeoutError:
        a.cerrar()
        raise Rechazada(f"{d['nombre']} no terminó de abrir.") from None
    return a


def _con_mcp(clave: str, d: dict, accion: str, valores: dict) -> str | Imagen:
    a = _abierto(clave, d)
    if accion not in a.acciones:
        raise Rechazada(f"{d['nombre']} no tiene la acción «{accion}». Tiene: {', '.join(list(a.acciones)[:60])}.")
    faltan = [x for x in (a.acciones[accion].input_schema or {}).get("required", []) if x not in valores]
    if faltan:
        raise Rechazada(f"Le falta: {', '.join(faltan)}. Pide esto: {_esquema(a.acciones[accion].input_schema)}")
    r = a.usar(accion, valores, float(d.get("segundos", USAR)))
    textos, imagen = [], None
    for c in getattr(r, "content", None) or []:
        if c.type == "text":
            textos.append(c.text)
        elif c.type == "image" and not imagen:
            imagen = c
        elif c.type == "resource" and getattr(c.resource, "text", None):
            textos.append(c.resource.text)
        elif c.type == "resource_link":
            textos.append(str(c.uri))
    if not textos and getattr(r, "structured_content", None):
        textos.append(json.dumps(r.structured_content, ensure_ascii=False))
    texto = "\n".join(textos)
    if getattr(r, "is_error", False):
        raise Rechazada(f"{d['nombre']} no pudo. Dijo: {texto[:1500] or 'nada'}")
    return Imagen(_corto(texto) or "Esto es lo que se ve.", imagen.data, imagen.mime_type) if imagen else texto or "Hecho."


# ---------- Usarlos ----------

def _corto(texto: str) -> str:
    return texto if len(texto) <= LARGO else texto[:LARGO] + "\n[Sigue, pero es muy largo: pide solo una parte]"


# Estas cuatro las pone `herramientas`, que es quien guarda las versiones y sabe qué se pregunta.

def delicado(boton: str, dicho: list[str]) -> str | None:
    raise NotImplementedError


def de_fiar(dato: str, dicho: list[str]) -> bool:
    raise NotImplementedError


def ordeno(que: str, dicho: list[str]) -> bool:
    raise NotImplementedError


def nombro(dato: str, dicho: list[str]) -> bool:
    raise NotImplementedError


def respaldar(p: Path) -> Path:
    raise NotImplementedError


def anterior(p: Path):
    raise NotImplementedError


_hilo = threading.local()


def para_repetir() -> dict | None:
    """Los datos con los que lo último de este hilo se podría repetir otro día, si no son los mismos: «e12» ya será otro botón."""
    repite, _hilo.repite = getattr(_hilo, "repite", None), None
    return repite


def usar_programa(programa: str, accion: str, datos: str) -> str | Imagen:
    clave, d = _cual(programa)
    if accion in d.get("prohibidas", ()):
        raise Rechazada("Esa acción está apagada en ese programa.")
    valores, empezo = leer_datos(datos), time.monotonic()
    solo_lee = accion in d.get("leen", ())
    if d["tipo"] == "ordenes":
        r = _con_ordenes(clave, d, accion, valores)
        habia, antes = [], {}
        rutas = [_ruta(str(valores[k])) for k, x in d["acciones"][accion].get("datos", {}).items() if x.get("tipo") == "destino" and valores.get(k)]
    else:
        _revisar_rutas(d, valores)
        rutas = [] if solo_lee else [p for p in dict.fromkeys(_rutas(valores)) if not p.is_dir()]
        habia = [p for p in rutas if p.is_file()]
        antes = {p: (vuelta.huella(p), respaldar(p)) for p in habia if p.stat().st_size <= COPIA}  # por si lo cambia: así se puede deshacer
        try:
            r = _con_mcp(clave, d, accion, valores)
        finally:
            for p, (h, copia) in list(antes.items()):
                if vuelta.huella(p) == h:
                    copia.unlink(missing_ok=True)
                    del antes[p]
    logging.info("%s, %s: %.1f s", clave, accion, time.monotonic() - empezo)
    if not solo_lee:
        nuevos = [p for p in rutas if p not in habia and p.is_file()]
        volver = [*([vuelta.creado(*nuevos)] if nuevos else []), *(anterior(p) for p in antes)]
        vuelta.anotar(f"lo que hice con {d['nombre']}", (lambda: " ".join(v() for v in volver)) if volver else None)
    return r if isinstance(r, Imagen) else _corto(r)


def cortar() -> None:
    """Interrumpieron a Lena: se cierran los que estén trabajando, y los demás siguen abiertos."""
    with _candado:
        ocupados = [a for a in _abiertos.values() if a.en_uso or not a.listo.done()]
    for a in ocupados:
        a.cerrar()


def cerrar() -> None:
    with _candado:
        todos = list(_abiertos.values())
    for a in todos:
        a.cerrar()
    limite = time.monotonic() + 5
    for a in todos:
        a.fin.wait(max(0.0, limite - time.monotonic()))
