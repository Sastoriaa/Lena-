"""La ventana transparente donde vive la asistente, encima de las demás salvo de los juegos."""

import contextlib
import faulthandler
import json
import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")  # antes de cargar numpy: por cada núcleo aparta memoria que aquí no usa

from PySide6.QtCore import QLockFile, QMimeData, QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QIcon, QImage
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from comun import LINUX, frente  # primero: elige la carpeta de este sistema
import asiento
import bordes
import conectores
import cuerpo
import escritorio
import raton
from herramientas import BASE, DATOS, IMAGENES
from servidor import ORIGEN, PUERTO, Asistente, crear_servidor
from reproductor import MUSICA
from tocadiscos import TOCADISCOS

ANCHO, ALTO = 440, 760
CLICS, DESCANSO = 3, 600  # cuántos clics por el mismo sitio la hacen mudarse, y cada cuántos segundos como mucho
CORONILLA = 150  # a qué altura de su ventana le queda la cabeza cuando está sentada


class Puente(QObject):
    orden = Signal(str)  # lleva las órdenes del hilo del servidor al de la ventana


class Pagina(QWebEnginePage):
    def acceptNavigationRequest(self, url, _tipo, _principal):
        return url.toString().startswith(ORIGEN + "/")

    def javaScriptConsoleMessage(self, _nivel, mensaje, linea, origen):
        logging.info("interfaz: %s (%s:%s)", mensaje, origen.rsplit("/", 1)[-1], linea)


def lo_soltado(dato: QMimeData) -> tuple[list[Path], str]:
    """Archivos, o el texto o el enlace. Una imagen suelta se guarda primero."""
    if rutas := [Path(u.toLocalFile()) for u in dato.urls() if u.isLocalFile()]:
        return rutas, ""
    texto = dato.text().strip()
    enlaces = [u.toString() for u in dato.urls()]
    if texto and texto not in enlaces:
        return [], texto
    if dato.hasImage() and not (imagen := QImage(dato.imageData())).isNull():
        foto = escritorio.foto_nueva(IMAGENES, "Imagen")
        if imagen.save(str(foto)):
            return [foto], ""
    return [], texto or " ".join(enlaces)


class Ventana(QWebEngineView):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setContextMenuPolicy(Qt.NoContextMenu)
        self.setWindowTitle("Lena")
        pagina = Pagina(self)
        pagina.setBackgroundColor(Qt.transparent)
        pagina.settings().setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
        self.setPage(pagina)
        pagina.renderProcessTerminated.connect(self.revivir)
        pantalla = QApplication.primaryScreen().availableGeometry()
        alto = min(ALTO, pantalla.height())
        self.setGeometry(pantalla.right() - ANCHO - 16, pantalla.bottom() - alto + 1, ANCHO, alto)
        self.area = pantalla  # lo que dejan libre las barras
        self.cuerpo = cuerpo.Cuerpo(self)
        self.casa = self.pos()  # a donde vuelve si se queda sin ventana en que sentarse
        self.asiento = 0.0  # a qué altura de esta ventana queda sentada; lo dice la página
        self.borde: asiento.Marco | None = None  # sobre cuál caería si la sueltan ahora
        self.sentada: int | None = None  # la ventana en que está sentada
        self.lado = 0.0  # y a qué distancia de su esquina izquierda
        self.agarre: QPoint | None = None
        self.atraviesa = False
        self.tapada = False  # hay otra ventana encima de donde está sentada
        self.delante = 0  # la ventana que está usando
        self.libre = False  # se hizo a un lado: los clics siguen de largo
        self.apretaba = False
        self.pasaron: list[float] = []  # los clics que dio a través de ella
        self.se_corrio = -DESCANSO
        self.al_frente = 0, False  # la ventana que tenía el usuario delante la última vez, y si es un juego
        self.vueltas = self.tics = 0
        self.habia: set[int] = set()  # las ventanas y los avisos que había a la vista
        self.avisar = lambda texto, titulo: None
        self.al_recibir = lambda rutas, texto: None  # lo que le sueltan encima
        self.reloj = QTimer(self, interval=40)
        self.reloj.timeout.connect(self.seguir_cursor)
        self.reloj.start()

    def seguir_cursor(self) -> None:
        if not self.cuerpo.visible():
            return
        self.colocar()
        if not self.isVisible() or self.al_frente[1] and self.agarre is None:  # hay un juego delante, o un video a pantalla completa
            return
        if raton.en_uso.is_set():  # los clics que da ella la atraviesan, aunque la página no conteste
            self.dejar_pasar(False)
        self.tics = (self.tics + 1) % 12
        if not self.tics:  # unas dos veces por segundo
            self.mirar_lo_nuevo()
            self.acomodar(self.libre_de_barras())
        antes, cursor = self.cuerpo.sitio().x(), self.cuerpo.cursor()
        if self.agarre is not None:
            if self.cuerpo.apretado():
                self.cuerpo.mover(cursor - self.agarre)
                self.borde = self.buscar_borde()
                self.cuerpo.marcar(self.borde)
            else:
                self.soltar()
        elif self.sentada:
            self.seguir_ventana()
        ahora = self.cuerpo.sitio()
        p = cursor - ahora
        lugar = "aire" if self.agarre is not None else "ventana" if self.sentada and not self.tapada else ""
        encima = "true" if bordes.bajo_el_cursor() == self.cuerpo.yo else "false"
        apretado = self.cuerpo.apretado()
        if self.libre and apretado and not self.apretaba:
            self.contar_clic()
        self.apretaba = apretado
        estorba = self.agarre is None and self.delante not in (0, self.cuerpo.yo) and bordes.debajo(self.delante, cursor.x(), cursor.y(), self.cuerpo.escala())
        # La página mira hacia el cursor y dice si debajo hay algo suyo.
        # Va como texto porque Qt entrega vacías las listas.
        self.page().runJavaScript(f"JSON.stringify(window.cursor ? cursor({p.x()},{p.y()},{escritorio.sin_tocar():.1f},'{lugar}',{encima},"
                                  f"{ahora.x() - antes if lugar == 'aire' else 0},{json.dumps(estorba)},{json.dumps(apretado)}) : [false, 0])",
                                  self.atender_pagina)

    def revivir(self, motivo, codigo: int) -> None:
        """Lo que la dibuja se cayó, casi siempre por la memoria o la gráfica: sin esto quedaría invisible hasta reiniciarla."""
        logging.warning("Se me cayó el dibujo (%s, %s): lo vuelvo a cargar", motivo.name, codigo)
        self.al_frente = 0, False
        QTimer.singleShot(1500, self.reload)

    def atender_pagina(self, respuesta) -> None:
        if not respuesta:  # la página se está recargando
            return
        hay_algo, self.asiento, *libre = json.loads(respuesta)
        self.libre = libre == [True]
        if self.agarre is None:
            self.dejar_pasar(hay_algo and not raton.en_uso.is_set())

    def contar_clic(self) -> None:
        """Si sigue haciendo clics donde está ella, se va al otro lado."""
        ahora = time.monotonic()
        self.pasaron = [t for t in self.pasaron if ahora - t < 60] + [ahora]
        if len(self.pasaron) >= CLICS and ahora - self.se_corrio > DESCANSO and not self.sentada and not raton.en_uso.is_set():
            self.pasaron, self.se_corrio = [], ahora
            self.mudarse("ir_al_otro_lado")

    # ---------- Lo que le sueltan encima ----------

    def _aceptar(self, e) -> None:
        # Nunca «mover»: el Explorador borraría el original.
        e.setDropAction(Qt.CopyAction if e.possibleActions() & Qt.CopyAction else Qt.LinkAction)
        e.accept()

    def dragEnterEvent(self, e) -> None:
        self._aceptar(e)
        self.page().runJavaScript("window.recibir && recibir()")

    def dragMoveEvent(self, e) -> None:
        self._aceptar(e)

    def dragLeaveEvent(self, e) -> None:
        pass  # si no, se entera la página

    def dropEvent(self, e) -> None:
        self._aceptar(e)
        rutas, texto = lo_soltado(e.mimeData())
        if rutas or texto:
            self.al_recibir(rutas, texto)

    # ---------- Sentarse en otra ventana ----------

    def techo(self) -> float:
        """Más arriba de aquí la cabeza se le saldría de la pantalla."""
        return self.screen().geometry().top() + self.asiento - CORONILLA

    def otras(self) -> list[asiento.Marco]:
        return bordes.abiertas(self.cuerpo.propias(), self.cuerpo.escala())

    def buscar_borde(self) -> asiento.Marco | None:
        if not self.asiento:
            return None
        aqui = self.cuerpo.sitio()
        return asiento.elegir(self.otras(), aqui.x() + self.width() / 2, aqui.y() + self.asiento, self.techo())

    def soltar(self) -> None:
        self.agarre = None
        self.cuerpo.marcar(None)
        self.sentada = None
        if self.borde:
            self.sentada, self.lado = self.borde.ventana, self.cuerpo.sitio().x() - self.borde.izquierda
            self.tapada, self.vueltas = False, 0
            self.seguir_ventana()
        else:
            self.casa = self.cuerpo.sitio()
        self.borde = None

    def seguir_ventana(self) -> None:
        m = bordes.marco(self.sentada, self.cuerpo.escala())
        if m is None or m.arriba < self.techo() or m.derecha - m.izquierda < 2 * asiento.ORILLA:
            self.sentada = None  # la cerraron, la minimizaron o ya no cabe
            self.cuerpo.mover(self.casa)
            return
        medio = self.width() / 2
        x = min(max(m.izquierda + self.lado, m.izquierda + asiento.ORILLA - medio), m.derecha - asiento.ORILLA - medio)
        self.vueltas = (self.vueltas + 1) % 10
        if self.vueltas == 1:  # mirarlas todas cuesta más: unas dos veces por segundo
            self.tapada = asiento.tapado(self.otras(), self.sentada, x + medio)
        # Si le abren algo encima se va a su sitio, y vuelve a sentarse cuando se despeja.
        sitio = self.casa if self.tapada else QPoint(round(x), round(m.arriba - self.asiento))
        if sitio != self.cuerpo.sitio():
            self.cuerpo.mover(sitio)

    def colocar(self) -> None:
        """Encima de todo, menos de un juego o de algo a pantalla completa: ahí se va detrás."""
        delante = self.delante = frente()
        if not delante or delante == self.cuerpo.yo:
            return
        manda = bordes.manda(delante)  # se mira siempre: un video puede llenar la pantalla sin cambiar de ventana
        if (delante, manda) == self.al_frente:
            return
        if manda != self.al_frente[1]:
            self.page().runJavaScript(f"window.oculta && oculta({'true' if manda else 'false'})")
        self.al_frente = delante, manda
        self.cuerpo.apartar(manda)

    def libre_de_barras(self) -> QRect:
        if LINUX:
            return self.screen().availableGeometry()
        izquierda, arriba, derecha, abajo = (round(x) for x in bordes.util(self.cuerpo.yo, self.cuerpo.escala()))  # Qt a veces se queda con lo de antes
        return QRect(izquierda, arriba, derecha - izquierda, abajo - arriba)

    def acomodar(self, area: QRect) -> None:
        """Otra barra reservó su espacio, o lo soltó: el sitio de ella se corre lo mismo."""
        antes, self.area = self.area, area
        if area == antes or self.agarre is not None:
            return
        x, y, ancho, alto = self.casa.x(), self.casa.y(), self.width(), self.height()
        if not antes.contains(QPoint(x + ancho // 2, y + alto // 2)):  # está en otra pantalla
            return
        x += area.right() - antes.right() if x + ancho / 2 > antes.center().x() else area.left() - antes.left()
        if abs(y + alto - 1 - antes.bottom()) <= 24:  # estaba parada en el borde de abajo
            y += area.bottom() - antes.bottom()
        casa = QPoint(x, y)
        if casa != self.casa:
            estaba, self.casa = self.cuerpo.sitio() == self.casa, casa
            if estaba:
                self.cuerpo.mover(casa)

    def mudarse(self, a_donde: str) -> None:
        if a_donde in ("esconderse", "aparecer"):
            self.cuerpo.mostrar(a_donde == "aparecer")
            if a_donde == "aparecer":  # «ponte por encima»: por si alguna ventana la tapó
                self.al_frente = 0, False
                self.colocar()
            return
        pantalla = self.libre_de_barras()
        izquierda, derecha = pantalla.left() + 16, pantalla.right() - self.width() - 16
        en_la_izquierda = self.cuerpo.sitio().x() + self.width() / 2 < pantalla.center().x()
        x = {"ir_a_la_izquierda": izquierda, "ir_a_la_derecha": derecha}.get(a_donde, derecha if en_la_izquierda else izquierda)
        self.sentada = None
        self.casa = QPoint(x, pantalla.bottom() - self.height() + 1)
        self.cuerpo.mover(self.casa)

    def _desde_aqui(self, x: float, y: float) -> str:
        aqui = self.cuerpo.sitio()
        return f"{x - aqui.x():.0f},{y - aqui.y():.0f}"

    def senalar(self, x: int, y: int) -> None:
        """Le muestra dónde está algo, en puntos de la pantalla."""
        x, y = x / self.cuerpo.escala(), y / self.cuerpo.escala()
        self.cuerpo.rodear(x, y)
        self.page().runJavaScript(f"window.senala && senala({self._desde_aqui(x, y)})")

    def mirar_lo_nuevo(self) -> None:
        """Si aparece una ventana o un aviso, se le van los ojos hacia allá. Solo mira dónde salió, no qué dice."""
        if self.al_frente[1]:  # en un juego no se la ve, y no hay por qué quitarle fuerza
            self.habia = set()
            return
        hay = bordes.a_la_vista(self.cuerpo.propias(), self.cuerpo.escala())
        nuevas = [m for v, m in hay.items() if v not in self.habia]
        if nuevas and self.habia:
            m = nuevas[0]
            self.page().runJavaScript(f"window.mira && mira({self._desde_aqui((m.izquierda + m.derecha) / 2, (m.arriba + m.abajo) / 2)})")
        self.habia = set(hay)

    def traer(self) -> None:
        self.cuerpo.mostrar(True)
        self.cuerpo.apartar(False)
        self.cuerpo.activar()

    def dejar_pasar(self, hay_algo) -> None:
        """Los clics en las zonas transparentes llegan a lo que haya detrás."""
        if self.atraviesa == (not hay_algo):
            return
        self.atraviesa = not hay_algo
        self.cuerpo.atravesar(self.atraviesa)

    def obedecer(self, orden: str) -> None:
        if orden == "ocultar" or orden.startswith("sitio:"):
            logging.info("Ventana: %s", orden)
        if orden == "arrastrar":
            self.agarre = self.cuerpo.cursor() - self.cuerpo.sitio()
        elif orden == "ocultar":
            self.cuerpo.mostrar(False)
        elif orden.startswith("sitio:"):
            self.mudarse(orden.removeprefix("sitio:"))
        elif orden.startswith("senalar:"):
            self.senalar(*map(int, orden.removeprefix("senalar:").split(",")))
        elif orden.startswith("avisar:"):
            self.avisar(orden.removeprefix("avisar:"), "Necesito tu permiso")
        elif orden.startswith("aviso:"):
            self.avisar(orden.removeprefix("aviso:"), self.windowTitle())
        elif orden == "teclado":
            self.cuerpo.activar()
        elif orden == "traer":
            self.traer()


def traer_la_abierta() -> None:
    """Abrirla otra vez trae al frente a la que ya está. Si apenas está arrancando, la espera."""
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect
    for _ in range(40):
        with contextlib.suppress(OSError, WebSocketException):
            with connect(ORIGEN.replace("http", "ws", 1) + "/canal", origin=ORIGEN) as canal:
                canal.send(json.dumps({"tipo": "ventana", "orden": "traer"}))
            return
        time.sleep(0.5)


def main() -> None:
    una_sola = QLockFile(str(DATOS / "lena.lock"))
    una_sola.setStaleLockTime(0)  # vale mientras viva quien lo puso, aunque lleve días
    if not una_sola.tryLock(100):
        traer_la_abierta()
        return
    logging.basicConfig(filename=DATOS / "lena.log", filemode="w", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    # Sin consola, una caída no dejaría rastro.
    sys.stderr = open(DATOS / "caidas.log", "w", encoding="utf-8", buffering=1)
    faulthandler.enable(sys.stderr)
    app = QApplication([*sys.argv, *cuerpo.preparar()])
    app.setDesktopFileName("lena")  # en Linux, el nombre con que la reconoce el escritorio
    app.setQuitOnLastWindowClosed(False)
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", PUERTO)) == 0:
            QMessageBox.information(None, "Lena", f"No puedo abrirme: otro programa está usando mi puerto, el {PUERTO}.")
            return

    asistente = Asistente()
    asistente.recien_prendido = "--al-prender" in sys.argv
    puente = Puente()
    asistente.a_ventana = lambda orden: puente.orden.emit(str(orden))
    servidor = crear_servidor(asistente)
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()

    ventana = Ventana()
    puente.orden.connect(ventana.obedecer)
    ventana.al_recibir = asistente.tomar
    raton.al_senalar = lambda x, y: puente.orden.emit(f"senalar:{x},{y}")
    ventana.loadFinished.connect(lambda ok: ok or QTimer.singleShot(400, ventana.reload))

    def cargar() -> None:
        if servidor.started:
            ventana.load(QUrl(ORIGEN + "/"))
            ventana.show()
        else:
            QTimer.singleShot(100, cargar)
    cargar()

    bandeja = QSystemTrayIcon(QIcon(str(BASE / "web/lena.ico")), toolTip=asistente.ajustes["nombre"])
    menu = QMenu()
    alternar = QAction("Traer al frente", menu)
    alternar.triggered.connect(ventana.traer)
    ocultar = QAction("Ocultar", menu)
    ocultar.triggered.connect(lambda: ventana.cuerpo.mostrar(False))
    salir = QAction("Salir", menu)
    salir.triggered.connect(lambda: (logging.info("Cerrada desde el menú"), app.quit()))
    menu.addActions([alternar, ocultar, salir])
    bandeja.setContextMenu(menu)
    bandeja.activated.connect(
        lambda motivo: motivo == QSystemTrayIcon.ActivationReason.Trigger and alternar.trigger())
    bandeja.messageClicked.connect(ventana.traer)
    ventana.avisar = lambda texto, titulo: ventana.isActiveWindow() or bandeja.showMessage(
        titulo, texto, bandeja.icon(), 20_000)
    bandeja.show()

    asistente.barra.abrir()

    app.exec()
    logging.info("Cerrando")
    asistente.barra.cerrar()
    conectores.cerrar()
    TOCADISCOS.cerrar()  # sin ella, no quedaría dónde pararlos
    MUSICA.cerrar()
    servidor.should_exit = True
    hilo.join(6)


if __name__ == "__main__":
    main()
