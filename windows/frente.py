"""La ventana que tiene delante, y de qué programa es."""

import ctypes

import psutil

user32 = ctypes.windll.user32


def frente() -> int:
    return user32.GetForegroundWindow()


def programa(ventana: int) -> str:
    """El ejecutable al que pertenece una ventana, como «zen.exe»."""
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(ventana, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower()
    except psutil.Error:
        return ""


def traer_al_frente(ventana: int) -> None:
    # Windows solo deja cambiar la ventana activa a quien comparte la entrada con la actual.
    mio = ctypes.windll.kernel32.GetCurrentThreadId()
    suyo = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    user32.AttachThreadInput(mio, suyo, True)
    if not user32.SetForegroundWindow(ventana):  # o a quien acaba de usar el teclado: una tecla que no existe cuenta, y no escribe nada
        user32.keybd_event(0xFF, 0, 2, 0)
        user32.SetForegroundWindow(ventana)
    user32.AttachThreadInput(mio, suyo, False)
