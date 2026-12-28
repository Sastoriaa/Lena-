"""Los botones, enlaces y campos de una ventana, con su nombre, como los da Linux (AT-SPI, el que usan los lectores de pantalla)."""

import contextlib
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

import hyprland
from comun import Rechazada
from cosas import PULSABLES, Cosa

# Sus nombres de cada tipo, y el número que les pone Windows, que es el que entiende el resto del programa.
TIPOS = {
    "push button": 50000, "button": 50000, "toggle button": 50000, "check box": 50002, "switch": 50002, "combo box": 50003,
    "entry": 50004, "password text": 50004, "spin button": 50004, "editbar": 50004, "autocomplete": 50004, "link": 50005,
    "list item": 50007, "option": 50007, "menu item": 50011, "check menu item": 50011, "radio menu item": 50011, "menu": 50011,
    "radio button": 50013, "page tab": 50019, "tree item": 50024, "push button menu": 50031, "table cell": 50029,
    "table row": 50029, "heading": 50020, "label": 50020, "static": 50020, "text": 50020, "paragraph": 50020, "section": 50020,
    "image": 50020, "icon": 50020, "slider": 50020, "tool bar": 50020,
}
TOPE, PLAZO = 4000, 6.0  # cuántas cosas mira y por cuánto tiempo: cada pregunta va y vuelve al otro programa

# Un hilo aparte y siempre el mismo: esta librería no admite que la usen varios a la vez.
_hilo = ThreadPoolExecutor(1, "botones")


def _atspi():
    try:
        import gi
        gi.require_version("Atspi", "2.0")
        from gi.repository import Atspi
    except (ImportError, ValueError) as e:
        raise Rechazada("Falta python-gobject o at-spi2-core para ver los botones. Señala el punto en una captura.") from e
    Atspi.init()
    Atspi.set_timeout(800, 3000)
    return Atspi


def _hijos(o) -> list:
    return [h for i in range(o.get_child_count()) if (h := o.get_child_at_index(i))]


def _marco(A, c: dict):
    """La ventana de Hyprland, vista por AT-SPI."""
    candidatos = []
    for programa in _hijos(A.get_desktop(0)):
        try:
            suyo = programa.get_process_id() == c["pid"]
            candidatos += [(m.get_name() == c["title"], suyo, m) for m in _hijos(programa)]
        except Exception:  # un programa colgado no impide ver los demás
            continue
    # En una caja aislada, como las de Flatpak, el número de proceso es otro: ahí vale el título.
    validos = [k for k in candidatos if k[0] or k[1]]
    return max(validos, key=lambda k: (k[1], k[0]))[2] if validos else None


def _caja(A, o) -> tuple[int, int, int, int]:
    r = o.get_component_iface().get_extents(A.CoordType.WINDOW)
    return r.x, r.y, r.width, r.height


def _esquina(A, marco, c: dict) -> tuple[int, int]:
    """Lo que hay que sumar. Algunos programas cuentan desde la sombra de su ventana, que es más grande que ella."""
    _, _, ancho, alto = _caja(A, marco)
    return c["at"][0] - max(0, ancho - c["size"][0]) // 2, c["at"][1] - max(0, alto - c["size"][1]) // 2


def _es_campo(A, o, papel: str) -> bool:
    return papel != "terminal" and o.get_state_set().contains(A.StateType.EDITABLE) and papel not in ("document web", "document frame")


def _elementos(ventana: int):
    """Lo que tiene nombre y se ve en la ventana, en orden, con su objeto."""
    A, c = _atspi(), hyprland.cliente(ventana)
    marco = c and _marco(A, c)
    if not marco:
        return
    mas_x, mas_y = _esquina(A, marco, c)
    (izquierda, arriba), (ancho, alto) = c["at"], c["size"]
    pila, vistos, limite = [marco], 0, time.monotonic() + PLAZO
    while pila and vistos < TOPE and time.monotonic() < limite:
        o = pila.pop()
        vistos += 1
        try:
            if o is not marco and not o.get_state_set().contains(A.StateType.SHOWING):
                continue
            pila += reversed(_hijos(o))
            nombre, papel = (o.get_name() or "").strip(), o.get_role_name()
            tipo = 50004 if _es_campo(A, o, papel) else TIPOS.get(papel)
            if o is marco or not nombre or not tipo or not o.get_state_set().contains(A.StateType.SENSITIVE):
                continue
            x, y, w, h = _caja(A, o)
        except Exception:  # desapareció mientras se miraba
            continue
        x, y = x + mas_x + w // 2, y + mas_y + h // 2
        if w > 0 and h > 0 and izquierda <= x < izquierda + ancho and arriba <= y < arriba + alto:
            yield Cosa(nombre[:200], tipo, x, y), o


def cosas(ventana: int, tapada: bool = False) -> list[Cosa]:
    """Todo lo que tiene nombre y se ve en la ventana."""
    return _hilo.submit(lambda: [cosa for cosa, _ in _elementos(ventana)]).result()


def _texto(o) -> str:
    """Lo escrito, con lo de los párrafos que lleva dentro."""
    t = o.get_text_iface()
    todo = t.get_text(0, t.get_character_count()) if t else ""
    hijos = iter(_hijos(o))
    return "".join((_texto(h) if (h := next(hijos, None)) else "") if letra == "\ufffc" else letra for letra in todo)


def _escrito(ventana: int, campo: str) -> str | None:
    return next((_texto(o)[:5000] for cosa, o in _elementos(ventana) if cosa.tipo == 50004 and cosa.nombre.startswith(campo)), None)


def escrito(ventana: int, campo: str, tapada: bool = False) -> str | None:
    """Lo que hay en el campo que se llama así; None si no se puede leer."""
    return _hilo.submit(_escrito, ventana, campo).result()


_SIN_MOUSE = {50000, 50002, 50003, 50005, 50007, 50011, 50013, 50019, 50031}


def pulsar(ventana: int, cosa: Cosa, tapada: bool = False) -> bool:
    """Le da al botón sin mover el mouse, aunque la ventana esté detrás. Falso si ese no se deja."""
    def hacer() -> bool:
        o = next((o for e, o in _elementos(ventana) if (e.nombre, e.tipo) == (cosa.nombre, cosa.tipo) and abs(e.x - cosa.x) + abs(e.y - cosa.y) < 12), None)
        accion = o and o.get_action_iface()
        return bool(accion and accion.get_n_actions() and accion.do_action(0))
    return cosa.tipo in _SIN_MOUSE and _hilo.submit(hacer).result()


def marcado(ventana: int, enfocada: bool = True) -> str:
    """El texto que tiene seleccionado: en Linux, lo último que se marca queda siempre a mano, sin copiarlo."""
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        r = subprocess.run(["wl-paste", "--primary", "--no-newline", "--type", "text"], capture_output=True, timeout=5)
        return r.stdout.decode("utf-8", "replace").strip()[:20_000] if not r.returncode else ""
    return ""


def pagina_web(ventana: int) -> tuple[str, str, str]:
    """(título, dirección, texto) de la página que se está viendo en un navegador, entera."""
    def leer():
        A, c = _atspi(), hyprland.cliente(ventana)
        pila, vistos = [m] if c and (m := _marco(A, c)) else [], 0
        while pila and vistos < TOPE:
            o = pila.pop()
            vistos += 1
            if o.get_role_name() == "document web" and o.get_state_set().contains(A.StateType.SHOWING):
                d = o.get_document_iface()
                return o.get_name() or "", (d.get_document_attribute_value("DocURL") or "") if d else "", _texto(o)[:400_000].strip()
            pila += reversed(_hijos(o))
        return "", "", ""
    return _hilo.submit(leer).result()


def _leer_punto(x: int, y: int) -> str:
    c = hyprland.cliente(hyprland.debajo(x, y))
    if not c:
        return ""
    A = _atspi()
    if not (o := _marco(A, c)):
        return ""
    mas_x, mas_y = _esquina(A, o, c)
    for _ in range(40):  # algunos programas solo dicen el siguiente nivel, y hay que ir bajando
        dentro = (comp := o.get_component_iface()) and comp.get_accessible_at_point(x - mas_x, y - mas_y, A.CoordType.WINDOW)
        if not dentro or dentro == o:
            break
        o = dentro
    primero = ""
    for _ in range(5):
        if not o:
            break
        nombre = (o.get_name() or "").strip()[:200]
        if nombre and TIPOS.get(o.get_role_name()) in PULSABLES:
            return nombre
        primero = primero or nombre
        o = o.get_parent()
    return primero


def nombre_en(x: int, y: int) -> str:
    """Cómo se llama lo que hay en ese punto. Un ícono suelto toma el nombre del botón que lo contiene."""
    def leer() -> str:
        try:
            return _leer_punto(x, y)
        except Rechazada:
            raise
        except Exception:  # el programa no contestó: se sigue sin nombre
            return ""
    return _hilo.submit(leer).result()


# ---------- Pestañas del navegador ----------

def pestanas(ventana: int) -> list[tuple[str, bool]]:
    """Las pestañas de una ventana y cuál se está viendo."""
    def leer():
        A = _atspi()
        return [(cosa.nombre, o.get_state_set().contains(A.StateType.SELECTED)) for cosa, o in _elementos(ventana) if cosa.tipo == 50019]
    return _hilo.submit(leer).result()


def ir_a_pestana(ventana: int, nombre: str) -> bool:
    """Sin mover el mouse ni traer la ventana."""
    def ir() -> bool:
        o = next((o for cosa, o in _elementos(ventana) if cosa.tipo == 50019 and cosa.nombre == nombre), None)
        accion = o and o.get_action_iface()
        return bool(accion and accion.do_action(0))
    return _hilo.submit(ir).result()
