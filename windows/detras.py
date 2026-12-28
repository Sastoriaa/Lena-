"""Trabajar sin que se note: por detrás de las demás ventanas, sin mover el mouse ni usar el teclado.

`sin_tapar` abre algo y lo deja debajo de lo que está usando. Lo demás es para manejar WhatsApp.

WhatsApp es una página dentro de una ventana. Los clics y las letras se le entregan directamente a esa página, así que da igual
qué tenga delante su dueño. Si estaba guardado junto al reloj, se muestra debajo de todo y al terminar se vuelve a guardar.
"""

import contextlib
import ctypes
import os
import threading
import time
from ctypes import wintypes

import psutil

import botones
import ventanas
from comun import Rechazada, frente, programa, traer_al_frente
from cosas import Cosa

user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
user32.FindWindowExW.argtypes = wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR
user32.FindWindowExW.restype = wintypes.HWND
user32.PostMessageW.argtypes = wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
user32.SendMessageTimeoutW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
                                       ctypes.c_void_p)
user32.SetWindowPos.argtypes = wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT
_ENUMERAR = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

FOCO, SIN_FOCO, TECLA, SUELTA, LETRA, MOVER, CLIC, SUELTA_CLIC = 0x07, 0x08, 0x100, 0x101, 0x102, 0x200, 0x201, 0x202
MAYUS, CTRL, BORRAR, ESCAPE = 0x10, 0x11, 0x08, 0x1B
ESCONDER, SIN_ACTIVAR, MINIMIZAR = 0, 4, 7  # ninguna de las tres cambia la ventana que está delante
DEBAJO, NI_MOVER_NI_ACTIVAR, MOSTRAR = 1, 0x01 | 0x02 | 0x10, 0x40
RUEDA, SIN_ESPERAR = 0x20A, 0x4000
POR_DETRAS = True
ESPERA = 15


def _clase(v: int) -> str:
    texto = ctypes.create_unicode_buffer(100)
    user32.GetClassNameW(v, texto, 100)
    return texto.value


def _de_quien(v: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(v, ctypes.byref(pid))
    return pid.value


def _todas() -> list[int]:
    """También las escondidas."""
    halladas: list[int] = []
    user32.EnumWindows(_ENUMERAR(lambda v, _: halladas.append(v) or True), 0)
    return halladas


def _ventana() -> int:
    return next((v for v in _todas() if _clase(v) == "WinUIDesktopWin32WindowClass" and programa(v).startswith("whatsapp")), 0)


def _pagina(v: int) -> tuple[int, int]:
    """(marco, página) del navegador que lleva dentro: al marco se le da el foco, y a la página, los clics y las letras."""
    with contextlib.suppress(psutil.Error):
        suyos = {p.pid for p in psutil.Process(_de_quien(v)).children(recursive=True)}
        for marco in _todas():
            if _clase(marco) == "Chrome_WidgetWin_1" and _de_quien(marco) in suyos \
                    and (pagina := user32.FindWindowExW(marco, None, "Chrome_RenderWidgetHostHWND", None)):
                return marco, pagina
    return 0, 0


_FIN, _INTRO = 0x23, 0x0D
_CUADROS = ("Edit", "RichEdit", "RICHEDIT", "_WwG")  # los campos de los programas de siempre, como el Bloc de notas


def _escoger(cuadros: list[tuple[tuple[int, int, int, int], int]], campo: Cosa | None) -> int:
    """El campo que se nombró. Si no se nombró ninguno, el que claramente es para escribir: el único, o uno mucho más grande que los demás."""
    if campo:
        cuadros = [c for c in cuadros if c[0][0] <= campo.x < c[0][2] and c[0][1] <= campo.y < c[0][3]]
    porte = sorted(((r[2] - r[0]) * (r[3] - r[1]), v) for r, v in cuadros)
    return porte[-1][1] if porte and (campo or len(porte) == 1 or porte[-1][0] >= 4 * porte[-2][0]) else 0


def _cuadro(ventana: int, campo: Cosa | None) -> int:
    """El campo de texto de un programa que no es una página."""
    hijos: list[tuple[tuple[int, int, int, int], int]] = []

    @_ENUMERAR
    def mirar(v, _):
        if _clase(v).startswith(_CUADROS) and user32.IsWindowVisible(v):
            r = wintypes.RECT()
            user32.GetWindowRect(v, ctypes.byref(r))
            hijos.append(((r.left, r.top, r.right, r.bottom), v))
        return True
    user32.EnumChildWindows(ventana, mirar, 0)
    return _escoger(hijos, campo)


def _cuantas(cuadro: int) -> int:
    letras = ctypes.c_size_t()
    user32.SendMessageTimeoutW(cuadro, 0x0E, 0, 0, 2, 3000, ctypes.byref(letras))
    return letras.value


def escribir_en(ventana: int, texto: str, enviar: bool, campo: Cosa | None) -> bool:
    """Escribe en una ventana que está detrás, sin traerla. Falso si ese programa no se deja, y entonces no escribió nada."""
    pagina = user32.FindWindowExW(ventana, None, "Chrome_RenderWidgetHostHWND", None)
    if pagina and campo:  # Discord, Teams y los demás que por dentro son una página
        w = Ventana(ventana, (ventana, pagina))
        try:
            w.enfocar()
            w.pulsar(campo)
            time.sleep(0.15)
            w._tecla(_FIN, CTRL)
            w.escribir(texto)
            limite, junto = time.monotonic() + 3, "".join(texto.split())
            while junto not in "".join((botones.escrito(ventana, campo.nombre, True) or "").split()):
                if time.monotonic() > limite:
                    raise Rechazada("Intenté escribirlo por detrás y no quedó. Trae esa ventana al frente y escríbelo ahí.")
                time.sleep(0.15)
            if enviar:
                w._tecla(_INTRO)
        finally:
            w.soltar()
        return True
    if not enviar and (cuadro := _cuadro(ventana, campo)):
        antes, letras = _cuantas(cuadro), ctypes.create_unicode_buffer(texto)
        user32.SendMessageTimeoutW(cuadro, 0xC2, 1, ctypes.addressof(letras), 2, 3000, None)  # donde quedó el cursor
        return _cuantas(cuadro) != antes
    return False


class Ventana:
    def __init__(self, ventana: int, hallada: tuple[int, int] = (0, 0)):
        self.ventana = ventana
        limite = time.monotonic() + ESPERA
        while not hallada[1] and not (hallada := _pagina(ventana))[1]:
            if time.monotonic() > limite:
                raise Rechazada("WhatsApp no terminó de abrirse. No envié nada.")
            time.sleep(0.2)
        self.marco, self.pagina = hallada

    def cosas(self) -> list[Cosa]:
        return botones.cosas(self.ventana)

    def escrito(self, campo: str) -> str | None:
        return botones.escrito(self.ventana, campo)

    def pulsar(self, c: Cosa) -> None:
        """Un clic dentro de la página. El mouse no se mueve."""
        punto = wintypes.POINT(c.x, c.y)
        user32.ScreenToClient(self.pagina, ctypes.byref(punto))
        donde = (punto.y & 0xFFFF) << 16 | (punto.x & 0xFFFF)
        for mensaje, boton in ((MOVER, 0), (CLIC, 1), (SUELTA_CLIC, 0)):
            user32.PostMessageW(self.pagina, mensaje, boton, donde)
            time.sleep(0.03)

    def rueda(self, c: Cosa, pasos: int) -> None:
        """Baja (negativo) o sube por la lista donde está esa cosa."""
        giro = max(-32000, min(32000, 120 * pasos)) & 0xFFFF
        user32.PostMessageW(self.pagina, RUEDA, giro << 16, (c.y & 0xFFFF) << 16 | (c.x & 0xFFFF))

    def delante(self) -> bool:
        return frente() == self.ventana

    def _avisar(self, v: int, mensaje: int, dato: int = 0, detalle: int = 0) -> None:
        user32.SendMessageTimeoutW(v, mensaje, dato, detalle, 2, 2000, None)  # si está colgado, no se queda esperándolo

    def enfocar(self) -> None:
        """La página cree que la están usando, que es lo que necesita para recibir letras."""
        self._avisar(self.marco, FOCO)
        time.sleep(0.05)

    def soltar(self) -> None:
        if frente() != self.ventana:  # si no, seguiría marcando como leído lo que llegue
            self._avisar(self.marco, SIN_FOCO)

    def escribir(self, texto: str) -> None:
        self.enfocar()
        datos = texto.encode("utf-16-le")
        for i in range(0, len(datos), 2):
            user32.PostMessageW(self.pagina, LETRA, int.from_bytes(datos[i:i + 2], "little"), 1)

    def _tecla(self, cual: int, con: int = 0) -> None:
        """Con Control, por ejemplo, el estado de la tecla cambia solo para esa ventana: el teclado de verdad no se entera."""
        self.enfocar()
        otro, yo = user32.GetWindowThreadProcessId(self.pagina, None), kernel32.GetCurrentThreadId()
        if con and not user32.AttachThreadInput(yo, otro, True):
            raise Rechazada("WhatsApp no me dejó escribir. No envié nada.")
        lugar = 1 | user32.MapVirtualKeyW(cual, 0) << 16
        teclas = (ctypes.c_ubyte * 256)()
        try:
            if con:
                user32.GetKeyboardState(teclas)
                antes, teclas[con] = teclas[con], 0x80
                user32.SetKeyboardState(teclas)
            self._avisar(self.pagina, TECLA, cual, lugar)
            self._avisar(self.pagina, SUELTA, cual, lugar | 0xC0000000)
        finally:
            if con:
                teclas[con] = antes
                user32.SetKeyboardState(teclas)
                user32.AttachThreadInput(yo, otro, False)

    def vaciar(self) -> None:
        self._tecla(ord("A"), CTRL)
        time.sleep(0.1)
        self._tecla(BORRAR)

    def pegar(self) -> None:
        self._tecla(ord("V"), CTRL)

    def escape(self) -> None:
        self._tecla(ESCAPE)

    def mostrar(self) -> None:
        """Cuando hace falta que la persona haga algo ahí."""
        traer_al_frente(self.ventana)


# ---------- Abrir algo sin taparle lo que usa ----------

_aparecio = [0]  # la ventana de lo último que se abrió así
_PARA_CAMBIAR = (0x01, 0x12, 0x5B, 0x5C)  # el clic, Alt y la tecla de Windows: con eso cambia uno de ventana
# Lo que Windows pone delante por su cuenta: el menú de inicio, el cambio de ventanas, la barra de tareas.
_DE_WINDOWS = ("Shell_", "Windows.UI.Core", "XamlExplorerHost", "MultitaskingView", "ForegroundStaging", "TaskSwitcher", "TopLevelWindowForOverflow",
               "Progman", "WorkerW", "#32768", "NorbannerShell", "NorbannerMenu")


def aparecida() -> int:
    return _aparecio[0]


def sin_tapar(lanzar, segundos: float = 5, rato: float = ESPERA) -> int:
    """Lo abre y le devuelve el frente a la que estaba en cuanto se le pone delante, que Windows no deja evitarlo.

    Da la ventana nueva, o 0 si tarda más de `segundos`: sigue pendiente de ella hasta que pase `rato`.
    """
    global _aparecio
    antes, habia, hallada, lista = frente(), {v for v, _, _ in ventanas.listar()}, [0], threading.Event()
    _aparecio = hallada

    def cuidar() -> None:
        suya, ahora = antes, time.monotonic()
        limite, mirar, tocado = ahora + rato, ahora + 0.5, 0.0
        while (ahora := time.monotonic()) < limite:
            v, nueva = frente(), 0
            if any(user32.GetAsyncKeyState(k) & 0x8000 for k in _PARA_CAMBIAR):
                tocado = max(tocado, ahora)
            elif v and v != suya and _clase(v).startswith(_DE_WINDOWS):
                tocado = ahora + 3  # en el menú de inicio: lo que se abra lo pidió ahí
            if v and v != suya and _clase(v) and not ventanas.propia(v) and not _clase(v).startswith(_DE_WINDOWS):
                if ahora - tocado < 0.7:  # se pasó a otra por su cuenta
                    suya = v
                    if v == hallada[0]:
                        break
                else:  # Zen lo intenta cuatro veces en medio segundo: hay que ser más rápido que él
                    user32.SetWindowPos(v, DEBAJO, 0, 0, 0, 0, NI_MOVER_NI_ACTIVAR | SIN_ESPERAR)
                    if suya:
                        traer_al_frente(suya)
                    nueva = v if user32.IsWindowVisible(v) else 0
            elif not hallada[0] and ahora > mirar:  # otros se abren sin ponerse delante
                nueva, mirar = next((v for v, _, _ in ventanas.listar() if v not in habia), 0), ahora + 0.5
            if nueva and not hallada[0]:
                hallada[0], limite = nueva, ahora + min(rato, 2.5)
                lista.set()
            time.sleep(0.004)
        lista.set()

    threading.Thread(target=cuidar, daemon=True, name="sin tapar").start()
    lanzar()
    lista.wait(segundos)
    return hallada[0]


# ---------- WhatsApp ----------

def corriendo() -> bool:
    return bool(_ventana())


def _lanzar() -> int:
    """La primera vez del día se pone delante un instante: Windows lo hace con todo lo que se abre. Se devuelve enseguida la que había."""
    import raton

    raton.fuera_de_juegos()  # eso sacaría del juego
    antes, limite = frente(), time.monotonic() + ESPERA
    try:
        os.startfile("whatsapp://")
    except OSError as e:
        raise Rechazada("WhatsApp no está instalado en este PC.") from e
    while not ((v := _ventana()) and user32.IsWindowVisible(v)):
        if time.monotonic() > limite:
            raise Rechazada("WhatsApp no se abrió. No envié nada.")
        time.sleep(0.03)
    limite = time.monotonic() + 2.5  # a veces se pone delante después de aparecer
    while antes and time.monotonic() < limite:
        if frente() == v:
            traer_al_frente(antes)
            break
        time.sleep(0.03)
    return v


@contextlib.contextmanager
def abierta():
    """WhatsApp listo para usarse, y al terminar, como estaba."""
    v, como = _ventana(), None
    if not v:
        v, como = _lanzar(), MINIMIZAR
    elif not user32.IsWindowVisible(v):
        como = ESCONDER
    elif user32.IsIconic(v):
        como = MINIMIZAR
        user32.ShowWindow(v, SIN_ACTIVAR)
    if como is not None:
        user32.SetWindowPos(v, DEBAJO, 0, 0, 0, 0, NI_MOVER_NI_ACTIVAR | MOSTRAR)
    w = None
    try:
        w = Ventana(v)
        yield w
    finally:
        if w:
            w.soltar()
        if como is not None and frente() != v:  # si entretanto se puso a usarlo, se queda
            user32.ShowWindow(v, como)
