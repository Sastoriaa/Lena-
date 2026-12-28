"""Los botones, enlaces y campos de una ventana, con su nombre, como los da Windows (UI Automation)."""

import ctypes
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes

from comun import Rechazada
from cosas import PULSABLES, Cosa

user32, ole32, oleaut32 = ctypes.WinDLL("user32"), ctypes.WinDLL("ole32"), ctypes.WinDLL("oleaut32")
ole32.CoCreateInstance.argtypes = ctypes.c_char_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_char_p, ctypes.c_void_p
oleaut32.SysFreeString.argtypes = ctypes.c_void_p,

NOMBRE, TIPO, MARCO, ACTIVO, OCULTO, ESTADO = 30005, 30003, 30001, 30010, 30022, 30096


class _Com:
    """Un objeto COM. Los métodos se llaman por su lugar en la tabla, que Windows no cambia nunca."""

    def __init__(self, puntero: ctypes.c_void_p):
        self.puntero = puntero

    def __call__(self, lugar: int, *argumentos) -> int:
        tabla = ctypes.cast(self.puntero, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *map(type, argumentos))(tabla[lugar])(self.puntero, *argumentos)

    def dame(self, lugar: int, *argumentos, tipo=ctypes.c_void_p):
        salida = tipo()
        if self(lugar, *argumentos, ctypes.pointer(salida)) < 0:
            return None
        if tipo is ctypes.c_void_p:
            return _Com(salida) if salida.value else None
        return salida if tipo is wintypes.RECT else salida.value

    def texto(self, lugar: int, *argumentos) -> str:
        cadena = ctypes.c_void_p()
        if self(lugar, *argumentos, ctypes.pointer(cadena)) < 0 or not cadena.value:
            return ""
        try:
            return ctypes.wstring_at(cadena.value)
        finally:
            oleaut32.SysFreeString(cadena)

    def __del__(self):
        if self.puntero.value:
            self(2)


# Un hilo aparte y siempre el mismo: así no le cambia el modo de COM a los del audio.
def _otro_hilo() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(1, "botones", lambda: ole32.CoInitializeEx(None, 0))


_hilo = _otro_hilo()


def _uia() -> _Com:
    puntero = ctypes.c_void_p()
    if ole32.CoCreateInstance(uuid.UUID("ff48dba4-60ef-4201-aa87-54103eef594e").bytes_le, None, 1,
                              uuid.UUID("30cbe57d-d9d0-452a-ab13-7ac5ac4825ee").bytes_le, ctypes.byref(puntero)) < 0:
        raise Rechazada("Windows no deja ver los botones. Señala el punto en una captura.")
    return _Com(puntero)


def _clase(ventana: int) -> str:
    texto = ctypes.create_unicode_buffer(100)
    user32.GetClassNameW(ventana, texto, 100)
    return texto.value


class _Dato(ctypes.Structure):
    _fields_ = [("tipo", ctypes.c_ushort), ("_", ctypes.c_ushort * 3), ("valor", ctypes.c_longlong), ("mas", ctypes.c_longlong)]


def _es_marco(padres: _Com, c: _Com) -> bool:
    """Si es una página dentro de otra, como un video incrustado o un anuncio."""
    for _ in range(80):
        if not (c := padres.dame(3, c.puntero)):
            return False
        if c.dame(21, tipo=ctypes.c_int) == DOCUMENTO:
            return True
    return False


def _de_otra_pestana(uia: _Com, ventana: int, paginas: dict[int, _Com]) -> dict[int, bool]:
    """Zen también da las páginas de las otras pestañas ya cargadas, marcadas como invisibles. De cada una, si es de esas."""
    padres = uia.dame(14)

    def invisible(c: _Com) -> bool:
        dato = _Dato()
        return c(10, ctypes.c_int(ESTADO), ctypes.pointer(dato)) >= 0 and bool(dato.valor & 0x8000)

    son = {i: invisible(c) for i, c in paginas.items()}
    son = {i: otra for i, otra in son.items() if not otra or not _es_marco(padres, paginas[i])}  # un marco escondido no esconde lo que le sigue
    if all(son.values()):  # con la ventana tapada podrían salir todas así: queda la que da nombre a la ventana
        titulo = ctypes.create_unicode_buffer(1000)
        user32.GetWindowTextW(ventana, titulo, 1000)
        nombres = {i: " ".join(paginas[i].texto(55).split())[:300] for i in son}
        son = {i: len(son) > 1 and not (n and " ".join(titulo.value.split()).startswith(n)) for i, n in nombres.items()}
    return son


def _elementos(ventana: int, tapada: bool = False):
    """Lo que tiene nombre y se ve en la ventana, con su elemento de Windows.

    `tapada`: puede tener otra encima. Los navegadores dicen entonces que nada suyo se ve, así que se toma todo,
    menos lo de las otras pestañas.
    """
    uia = _uia()
    raiz, pedido, visibles = uia.dame(6, wintypes.HWND(ventana)), uia.dame(20), uia.dame(18)
    if not (raiz and pedido and visibles):
        return
    for dato in (NOMBRE, TIPO, MARCO, ACTIVO, OCULTO):
        pedido(3, ctypes.c_int(dato))
    lista = raiz.dame(8, ctypes.c_int(4), visibles.puntero, pedido.puntero)
    todos = [lista.dame(4, ctypes.c_int(i)) for i in range(lista.dame(3, tipo=ctypes.c_int) or 0 if lista else 0)]
    otras, ajena = {}, False
    if tapada and _clase(ventana) == "MozillaWindowClass":
        otras = _de_otra_pestana(uia, ventana, {i: c for i, c in enumerate(todos) if c and c.dame(53, tipo=ctypes.c_int) == DOCUMENTO})
    for i, c in enumerate(todos):
        ajena = otras.get(i, ajena)  # después de cada página viene lo que tiene dentro
        if ajena or not c or c.dame(70, tipo=wintypes.BOOL) and not tapada or not c.dame(60, tipo=wintypes.BOOL):
            continue
        r = c.dame(75, tipo=wintypes.RECT)
        if r and (tapada or r.right > r.left and r.bottom > r.top) and (nombre := c.texto(55).strip()):
            yield Cosa(nombre[:200], c.dame(53, tipo=ctypes.c_int), (r.left + r.right) // 2, (r.top + r.bottom) // 2), c


def _cosas(ventana: int, tapada: bool) -> list[Cosa]:
    return [cosa for cosa, _ in _elementos(ventana, tapada)]


def _paginas(ventana: int) -> list[int]:
    """Programas como WhatsApp son una página web dentro de otra ventana. Leídos desde fuera, todo sale repetido cientos de veces."""
    hijas: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def mirar(v, _):
        if _clase(v).startswith(("Chrome_WidgetWin", "ReunionWindowingCaption")):
            hijas.append(v)
        return True

    if _clase(ventana).startswith("WinUIDesktop"):
        user32.EnumChildWindows(ventana, mirar, 0)
    return hijas if any(_clase(v).startswith("Chrome") for v in hijas) else [ventana]


def cosas(ventana: int, tapada: bool = False) -> list[Cosa]:
    """Todo lo que tiene nombre y se ve en la ventana. `tapada`: también lo que quedó debajo de otra."""
    return [c for v in _paginas(ventana) for c in _hilo.submit(_cosas, v, tapada).result()]


# Lo que sabe hacer cada cosa, sin mouse: (número, identificador).
_TEXTO = 10014, "32eba289-3583-42c9-9c59-3b6d9a1e9b6a"
_VALOR = 10002, "a94cd8b1-0844-4cd6-9d2d-640537ab39e9"
_PULSAR = 10000, "fb377fbe-8ea6-46d5-9c73-6499642d3059"
_MARCAR = 10015, "94cf8058-9b8d-4ab9-8bfd-4cd0a33c8c70"
_ESCOGER = 10010, "a8efa66a-0fda-421a-9194-38021f3578ea"
_DESPLEGAR = 10005, "619be086-1f4e-4ee4-bafa-210128738730"
PESTANA, DOCUMENTO = 50019, 50030
PLAZO = 5
_SE_APAGO = 0x80040200  # le dio, abrió un cuadro, y ese cuadro no deja usar la ventana: así lo cuenta Windows


def _sabe(c: _Com, patron: tuple[int, str]) -> _Com | None:
    return c.dame(14, ctypes.c_int(patron[0]), ctypes.c_char_p(uuid.UUID(patron[1]).bytes_le))


def _hacer(ventana: int, cosa: Cosa, tapada: bool, dando: threading.Event) -> bool:
    cual = min((((e.x - cosa.x) ** 2 + (e.y - cosa.y) ** 2, i, c) for i, (e, c) in enumerate(_elementos(ventana, tapada))
                if (e.nombre, e.tipo) == (cosa.nombre, cosa.tipo)), default=None)
    if not cual:
        return False
    for patron in (_ESCOGER, _PULSAR) if cosa.tipo in (PESTANA, 50007, 50013) else (_PULSAR, _MARCAR, _DESPLEGAR):
        if p := _sabe(cual[2], patron):
            dando.set()
            if (salio := p(3)) >= 0 or salio & 0xFFFFFFFF == _SE_APAGO:
                return True
    return False


# Lo demás (un campo, un texto, una imagen) dice que se dejó pulsar y a menudo no pasa nada: a eso se le da con el mouse.
_SIN_MOUSE = {50000, 50002, 50003, 50005, 50007, 50011, 50013, PESTANA, 50031}


def pulsar(ventana: int, cosa: Cosa, tapada: bool = False) -> bool:
    """Le da al botón sin mover el mouse, aunque la ventana esté detrás. Falso si ese no se deja."""
    global _hilo
    if cosa.tipo not in _SIN_MOUSE:
        return False
    for v in _paginas(ventana):
        dando, tarea = threading.Event(), _hilo.submit(lambda v=v: _hacer(v, cosa, tapada, dando))
        try:
            if tarea.result(PLAZO):
                return True
        except TimeoutError:
            # Abrió un cuadro, y el programa no contesta hasta que lo cierren: ese hilo se queda esperando, y se sigue con otro.
            _hilo.shutdown(wait=False)
            _hilo = _otro_hilo()
            return dando.is_set()
    return False


# ---------- Lo seleccionado, y la página abierta ----------

def _marcado(ventana: int, enfocada: bool) -> str:
    def leer(c: _Com) -> str:
        texto = _sabe(c, _TEXTO)
        trozos = texto.dame(5) if texto else None
        cuantos = trozos.dame(3, tipo=ctypes.c_int) or 0 if trozos else 0
        return "\n".join(t.texto(12, ctypes.c_int(20_000)) for i in range(cuantos) if (t := trozos.dame(4, ctypes.c_int(i)))).strip()

    if enfocada:
        uia = _uia()
        c, padres = uia.dame(8), uia.dame(14)
        for _ in range(8):
            if not c:
                break
            if hay := leer(c):
                return hay
            c = padres.dame(3, c.puntero)
    return next((hay for cosa, c in _elementos(ventana, True) if cosa.tipo in (50004, DOCUMENTO) and (hay := leer(c))), "")


def marcado(ventana: int, enfocada: bool = True) -> str:
    """El texto que tiene seleccionado ahí. `enfocada`: es la ventana que está usando."""
    return next((t for v in _paginas(ventana) if (t := _hilo.submit(_marcado, v, enfocada).result())), "")


def _por_parrafos(texto: _Com, plazo: float = 4) -> str:
    """De una vez, los navegadores dan el texto sin los saltos: el título queda pegado al primer párrafo."""
    todo = texto.dame(7)
    entero = todo.texto(12, ctypes.c_int(400_000)).strip() if todo else ""
    paso = texto.dame(7) if entero else None
    if not paso or paso(15, ctypes.c_int(1), todo.puntero, ctypes.c_int(0)) < 0:  # encogido al comienzo
        return entero
    partes, limite = [], time.monotonic() + plazo
    paso(6, ctypes.c_int(4))
    while time.monotonic() < limite:
        partes.append(paso.texto(12, ctypes.c_int(20_000)).strip())
        if not paso.dame(13, ctypes.c_int(4), ctypes.c_int(1), tipo=ctypes.c_int):
            break
    separado = "\n".join(p for x in partes if (p := x.replace("\ufffc", " ").strip()))  # ahí hay una imagen o un botón
    return separado if len(separado) >= 0.9 * len(entero) else entero


def _pagina_web(ventana: int) -> tuple[str, str, str]:
    mejor = ("", "", "")
    for cosa, c in _elementos(ventana, True):
        if cosa.tipo == DOCUMENTO and (texto := _sabe(c, _TEXTO)):
            valor = _sabe(c, _VALOR)
            hallada = cosa.nombre, valor.texto(4) if valor else "", _por_parrafos(texto)
            mejor = max(mejor, hallada, key=lambda m: (m[1].startswith("http"), len(m[2])))
    return mejor


def pagina_web(ventana: int) -> tuple[str, str, str]:
    """(título, dirección, texto) de la página que se está viendo en un navegador, entera."""
    return _hilo.submit(_pagina_web, ventana).result()


def _direcciones(ventana: int) -> list[str]:
    uia = _uia()
    raiz, solo = uia.dame(6, wintypes.HWND(ventana)), uia.dame(23, ctypes.c_int(TIPO), _Dato(tipo=3, valor=DOCUMENTO))
    lista = raiz.dame(6, ctypes.c_int(4), solo.puntero) if raiz and solo else None
    todas, padres = [lista.dame(4, ctypes.c_int(i)) for i in range(lista.dame(3, tipo=ctypes.c_int) or 0 if lista else 0)], uia.dame(14)
    paginas = {i: c for i, c in enumerate(todas) if c and not _es_marco(padres, c)}
    otras = _de_otra_pestana(uia, ventana, paginas)
    halladas = [(otras.get(i, True), valor.texto(4)) for i, c in paginas.items() if (valor := _sabe(c, _VALOR))]
    return list(dict.fromkeys(d for _, d in sorted(halladas, key=lambda x: x[0]) if d))


def direcciones(ventana: int) -> list[str]:
    """Las páginas que tiene cargadas un navegador, primero la que se ve. Las pestañas dormidas no se pueden saber."""
    return _hilo.submit(_direcciones, ventana).result()


def _pestanas(ventana: int) -> list[tuple[str, bool]]:
    return [(cosa.nombre, bool((p := _sabe(c, _ESCOGER)) and p.dame(6, tipo=wintypes.BOOL)))
            for cosa, c in _elementos(ventana, True) if cosa.tipo == PESTANA]


def pestanas(ventana: int) -> list[tuple[str, bool]]:
    """Las pestañas de una ventana y cuál se está viendo."""
    return _hilo.submit(_pestanas, ventana).result()


def ir_a_pestana(ventana: int, nombre: str) -> bool:
    """Sin mover el mouse ni traer la ventana."""
    cosa = next((c for c in cosas(ventana, True) if c.tipo == PESTANA and c.nombre == nombre), None)
    return bool(cosa) and pulsar(ventana, cosa, True)


# ---------- Lo escrito en un campo ----------

def _escrito(ventana: int, campo: str, tapada: bool) -> str | None:
    for cosa, c in _elementos(ventana, tapada):
        if cosa.tipo == 50004 and cosa.nombre.startswith(campo):
            texto = _sabe(c, _TEXTO)
            todo = texto.dame(7) if texto else None
            return todo.texto(12, ctypes.c_int(5000)) if todo else None
    return None


def escrito(ventana: int, campo: str, tapada: bool = False) -> str | None:
    """Lo que hay en el campo que se llama así; None si no se puede leer."""
    leidos = (_hilo.submit(_escrito, v, campo, tapada).result() for v in _paginas(ventana))
    return next((t for t in leidos if t is not None), None)


def _leer_punto(x: int, y: int) -> str:
    uia = _uia()
    c, padres, primero = uia.dame(7, wintypes.POINT(x, y)), uia.dame(14), ""
    for _ in range(5):
        if not c:
            break
        nombre = c.texto(23).strip()[:200]
        if nombre and c.dame(21, tipo=ctypes.c_int) in PULSABLES:
            return nombre
        primero = primero or nombre
        c = padres.dame(3, c.puntero)
    return primero


def nombre_en(x: int, y: int) -> str:
    """Cómo se llama lo que hay en ese punto. Un ícono suelto toma el nombre del botón que lo contiene."""
    return _hilo.submit(_leer_punto, x, y).result()
