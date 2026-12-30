"""La ventana de Lena en Windows: moverla, ponerla encima o detrás, y dejar pasar los clics."""

import ctypes

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter, QPen
from PySide6.QtWidgets import QWidget

import bordes
from asiento import Marco

user32 = ctypes.windll.user32
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = ctypes.c_void_p, ctypes.c_int
user32.SetWindowLongPtrW.argtypes = ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t
user32.SetWindowPos.argtypes = ctypes.c_void_p, ctypes.c_ssize_t, *[ctypes.c_int] * 4, ctypes.c_uint
ENCIMA, DETRAS = -1, 1
GWL_EXSTYLE, WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOPMOST = -20, 0x80000, 0x20, 0x8


def preparar() -> list[str]:
    """Antes de crear la aplicación: lo que haya que decirle a Qt."""
    return []


class Raya(QWidget):
    """Ilumina el borde donde se va a sentar si la sueltan ahí."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet("background: #ff4d6d")

    def marcar(self, borde: Marco | None) -> None:
        if borde:
            self.setGeometry(round(borde.izquierda), round(borde.arriba) - 2, round(borde.derecha - borde.izquierda), 4)
        self.setVisible(borde is not None)


class Aro(QWidget):
    """Encierra en un círculo lo que está señalando, unos segundos. Los clics lo atraviesan."""
    RADIO, DURA = 34, 5000

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTransparentForInput |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(2 * self.RADIO, 2 * self.RADIO)
        self.fin = QTimer(self, singleShot=True, interval=self.DURA)
        self.fin.timeout.connect(self.hide)

    def rodear(self, x: float, y: float) -> None:
        self.move(round(x) - self.RADIO, round(y) - self.RADIO)
        self.show()
        self.raise_()
        self.fin.start()

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for color, grueso in (("#ffffff", 7), ("#ff4d6d", 4)):  # el borde blanco se ve sobre cualquier fondo
            p.setPen(QPen(QColor(color), grueso))
            p.drawEllipse(5, 5, self.width() - 10, self.height() - 10)


class Cuerpo:
    def __init__(self, ventana: QWidget):
        self.ventana = ventana
        self.raya, self.aro = Raya(), Aro()

    @property
    def yo(self) -> int:
        return int(self.ventana.winId())

    def propias(self) -> set[int]:
        return {self.yo, int(self.raya.winId()), int(self.aro.winId())}

    def escala(self) -> float:
        return self.ventana.devicePixelRatioF()

    def visible(self) -> bool:
        return self.ventana.isVisible()

    def mostrar(self, si: bool) -> None:
        self.ventana.setVisible(si)

    def cursor(self) -> QPoint:
        return QCursor.pos()

    def apretado(self) -> bool:
        return bool(user32.GetAsyncKeyState(1) & 0x8000)

    def sitio(self) -> QPoint:
        return self.ventana.pos()

    def mover(self, a: QPoint) -> None:
        self.ventana.move(a)

    def marcar(self, borde: Marco | None) -> None:
        self.raya.marcar(borde)

    def rodear(self, x: float, y: float) -> None:
        self.aro.rodear(x, y)

    def apartar(self, si: bool) -> None:
        """Detrás de todo, o encima, sin moverla, redimensionarla ni activarla.

        Encima quiere decir justo debajo de la barra de Norbanner: sus paneles salen con solo acercar el mouse, y ella no debe taparlos.
        """
        if si or not user32.GetWindowLongPtrW(self.yo, GWL_EXSTYLE) & WS_EX_TOPMOST:
            user32.SetWindowPos(self.yo, DETRAS if si else ENCIMA, 0, 0, 0, 0, 0x13)
        if not si:
            user32.SetWindowPos(self.yo, bordes.capa() or ENCIMA, 0, 0, 0, 0, 0x13)

    def atravesar(self, si: bool) -> None:
        estilo = user32.GetWindowLongPtrW(self.yo, GWL_EXSTYLE) | WS_EX_LAYERED
        user32.SetWindowLongPtrW(self.yo, GWL_EXSTYLE, estilo | WS_EX_TRANSPARENT if si else estilo & ~WS_EX_TRANSPARENT)

    def activar(self) -> None:
        self.ventana.activateWindow()
