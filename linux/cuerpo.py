"""La ventana de Lena en Linux. En Wayland un programa no puede moverse ni ponerse encima solo: se le pide a Hyprland.

En otro escritorio arranca en modo compatible: se la puede arrastrar, pero no se sienta en las ventanas ni se aparta sola.
"""

import logging
import subprocess
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QRegion
from PySide6.QtWidgets import QApplication, QWidget

import hyprland
from asiento import Marco
from comun import Rechazada

REGLAS = Path(__file__).with_name("reglas.lua")
NADA = QRegion(-20, -20, 1, 1)  # un punto fuera de ella: así ningún clic le toca


def preparar() -> list[str]:
    """Antes de crear la aplicación: lo que haya que decirle a Qt."""
    # Que los demás programas digan cómo se llaman sus botones: de fábrica, muchos no lo hacen.
    try:
        subprocess.run(["busctl", "--user", "set-property", "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Status", "IsEnabled", "b", "true"],
                       capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired) as e:
        logging.warning("No pude activar los nombres de los botones: %s", e)
    if not hyprland.hay():
        return ["-platform", "xcb"]
    try:
        if (dijo := hyprland.pedir("eval " + REGLAS.read_text(encoding="utf-8")).strip()) != "ok":
            logging.warning("Hyprland no aceptó las reglas de su ventana: %s", dijo)
    except OSError as e:
        logging.warning("Hyprland no contestó: %s", e)
    return ["-platform", "wayland"]  # así, y no con una variable, que la heredarían los programas que ella abre


class Raya(QWidget):
    """Ilumina el borde donde se va a sentar si la sueltan ahí. Va dentro de su ventana, que en ese momento lo está tocando."""

    def __init__(self, ventana: QWidget):
        super().__init__(ventana)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setStyleSheet("background: #ff4d6d")
        self.hide()


class Cuerpo:
    def __init__(self, ventana: QWidget):
        self.ventana = ventana
        self.raya = Raya(ventana)
        self.apartada = False      # escondida mientras hay un juego delante
        self._sitio = ventana.pos()
        self._puesta = 0           # la ventana de Hyprland a la que ya se le dijo dónde ir
        self._pasan = False
        ventana.setWindowFlag(Qt.WindowStaysOnTopHint)
        ventana.setFixedSize(ventana.size())  # Hyprland deja flotando lo que no cambia de tamaño

    @property
    def yo(self) -> int:
        """Su ventana en Hyprland, que es otra cada vez que se esconde y vuelve. 0 si no está."""
        c = next((c for c in hyprland.clientes() if hyprland.es_mia(c) and c["title"] == self.ventana.windowTitle()), None)
        if not c:
            return 0
        if c["id"] != self._puesta:  # acaba de aparecer, donde Hyprland quiso
            self._puesta = c["id"]
            hyprland.atravesadas.clear()
            self._enmascarar(c["id"])
            self._llevar(c["id"], self._sitio)
        return c["id"]

    def propias(self) -> set[int]:
        return {c["id"] for c in hyprland.clientes() if hyprland.es_mia(c)}

    def escala(self) -> float:
        return 1.0  # Hyprland ya da las medidas del escritorio

    def visible(self) -> bool:
        return self.ventana.isVisible() or self.apartada

    def mostrar(self, si: bool) -> None:
        self.apartada = False
        self.ventana.setVisible(si)

    def cursor(self) -> QPoint:
        return QPoint(*hyprland.cursor()) if hyprland.hay() else QCursor.pos()

    def apretado(self) -> bool:
        return bool(QApplication.mouseButtons() & Qt.LeftButton)

    def sitio(self) -> QPoint:
        if not hyprland.hay():
            return self.ventana.pos()
        if (yo := self.yo) and (c := hyprland.cliente(yo)):
            self._sitio = QPoint(*c["at"])  # también la pudo mover él, con los atajos de Hyprland
        return self._sitio

    def _llevar(self, yo: int, a: QPoint) -> None:
        try:
            hyprland.hacer(f"hl.dsp.window.move({{ x = {a.x()}, y = {a.y()}, {hyprland.cual(yo)} }})")
        except Rechazada as e:
            logging.warning("No me pude mover: %s", e)

    def mover(self, a: QPoint) -> None:
        self._sitio = QPoint(a)
        if not hyprland.hay():
            self.ventana.move(a)
        elif yo := self.yo:
            self._llevar(yo, a)

    def rodear(self, x: float, y: float) -> None:
        pass  # en Wayland no se puede dibujar en cualquier parte: aquí solo lo apunta con la mano

    def marcar(self, borde: Marco | None) -> None:
        if borde:
            aqui, ancho = self.sitio(), self.ventana.width()
            izquierda, derecha = max(0, round(borde.izquierda) - aqui.x()), min(ancho, round(borde.derecha) - aqui.x())
            self.raya.setGeometry(izquierda, round(borde.arriba) - aqui.y() - 2, max(0, derecha - izquierda), 4)
        self.raya.setVisible(borde is not None)

    def apartar(self, si: bool) -> None:
        """Hyprland dibuja las ventanas fijas incluso sobre un juego, así que mientras tanto se esconde."""
        if si and self.ventana.isVisible():
            self.apartada = True
            self.ventana.hide()
        elif not si and self.apartada:
            self.apartada = False
            self.ventana.show()

    def atravesar(self, si: bool) -> None:
        self._pasan = si
        if yo := self.yo:
            self._enmascarar(yo)

    def _enmascarar(self, yo: int) -> None:
        manija = self.ventana.windowHandle()
        manija.setMask(QRegion())  # al volver a aparecer hay que repetirlo, y Qt no repite lo que ya cree puesto
        if self._pasan:
            manija.setMask(NADA)
        (hyprland.atravesadas.add if self._pasan else hyprland.atravesadas.discard)(yo)

    def activar(self) -> None:
        if yo := self.yo:
            hyprland.hacer(f"hl.dsp.focus({{ {hyprland.cual(yo)} }})")
        else:
            self.ventana.activateWindow()
