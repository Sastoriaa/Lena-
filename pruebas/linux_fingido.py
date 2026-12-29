"""La mitad de Linux, probada contra un Hyprland, un Wayland y unos programas de mentira.

Sirve para saber que cada orden sale bien escrita y que Lena entiende lo que le contestan. No reemplaza probarla en un Linux de
verdad. La corre test_asistente.py en un proceso aparte, porque aquí el sistema dice ser Linux.
"""

import asyncio  # noqa: F401  (estas librerías miran el sistema al cargarse, así que van antes de fingir)
import contextlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import claude_agent_sdk  # noqa: F401
import numpy as np
import psutil  # noqa: F401
import sounddevice  # noqa: F401
import uvicorn  # noqa: F401
from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage, QRegion

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.platform = "linux"
os.environ.update(HYPRLAND_INSTANCE_SIGNATURE="prueba", XDG_RUNTIME_DIR="/run/user/1000")

import comun
import asiento
import bordes
import botones
import cosas
import cuerpo
import escritorio
import frente
import herramientas as h
import hyprland
import mano
import mensajes
import navegador
import notificaciones
import parlantes
import puestos
import raton
import sistema
import sonando
import ventanas
import wayland

YO = os.getpid()


# ---------- Un Hyprland de mentira ----------

class Hyprland:
    def __init__(self):
        self.ventanas: dict[int, dict] = {}
        self.cursor, self.activa, self.capas = [10, 10], 0, []
        self.teclas: list[tuple] = []
        self.props: list[tuple] = []
        self.evaluado: list[str] = []
        self.bloqueado = False

    def abrir(self, id_: int, clase: str, titulo: str, x=0, y=0, ancho=800, alto=600, **mas) -> int:
        self.ventanas[id_] = {
            "address": hex(id_), "mapped": True, "hidden": False, "at": [x, y], "size": [ancho, alto], "workspace": {"name": "1"},
            "floating": False, "class": clase, "title": titulo, "initialClass": clase, "pid": 100 + id_, "pinned": False, "fullscreen": 0,
            "allowedOverFullscreen": False, "focusHistoryID": len(self.ventanas), "contentType": "none"} | mas
        self.enfocar(id_)
        hyprland._guardado = 0.0, []
        return id_

    def enfocar(self, id_: int) -> None:
        self.activa = id_
        orden = sorted(self.ventanas, key=lambda i: (i != id_, self.ventanas[i]["focusHistoryID"]))
        for n, i in enumerate(orden):
            self.ventanas[i]["focusHistoryID"] = n

    def pedir(self, orden: str) -> str:
        if orden.startswith("[[BATCH]]"):  # como lo separa Hyprland: «;» sueltos, y «\\;» es parte de la orden
            partes = [re.sub(r"\\(.)", r"\1", p) for p in re.findall(r"((?:\\.|[^;\\])+)(?:;|$)", orden[9:])]
            return "\n\n\n".join(self.pedir(p.strip()) for p in partes)
        if orden.startswith("eval "):
            self.evaluado.append(orden[5:])
            return "ok"
        if orden.startswith("dispatch "):
            return self.hacer(orden[9:])
        return json.dumps({
            "j/clients": lambda: list(self.ventanas.values()), "j/activewindow": lambda: self.ventanas.get(self.activa, {}),
            "j/cursorpos": lambda: dict(zip("xy", self.cursor)), "j/locked": lambda: {"locked": self.bloqueado},
            "j/layers": lambda: {"DP-1": {"levels": {"0": [], "1": [], "2": self.capas, "3": []}}},
            "j/monitors": lambda: [{"width": 2880, "height": 1620, "scale": 1.5, "transform": 0, "x": 0, "y": 0, "focused": True,
                                    "activeWorkspace": {"name": "1"}, "specialWorkspace": {"name": ""}}],
        }[orden]())

    def hacer(self, lua: str) -> str:
        m = re.fullmatch(r"hl\.dsp\.([\w.]+)\(\{ (.*) \}\)", lua, re.S)
        assert m, f"mal escrita: {lua}"
        a = {k: json.loads(v) for k, v in re.findall(r'(\w+) = ("(?:\\.|[^"\\])*"|[-\w.]+)', m[2])}
        assert re.sub(r'\w+ = (?:"(?:\\.|[^"\\])*"|[-\w.]+)(?:, )?', "", m[2]) == "", f"sobra algo: {lua}"
        id_ = int(a["window"].removeprefix("address:"), 16) if "window" in a else self.activa
        if "window" in a and id_ not in self.ventanas:
            return "window not found"
        v = self.ventanas.get(id_)
        match m[1]:
            case "cursor.move":
                self.cursor = [a["x"], a["y"]]
            case "focus":
                self.enfocar(id_)
            case "window.close":
                del self.ventanas[id_]
            case "window.move" if "workspace" in a:
                v["workspace"] = {"name": a["workspace"]}
                if a.get("follow") is False and id_ == self.activa:
                    self.activa = 0
            case "window.move":
                v["at"] = [a["x"], a["y"]]
            case "window.float":
                v["floating"] = a["action"] == "set"
            case "window.resize":
                v["size"] = [a["x"], a["y"]]
            case "window.fullscreen":
                v["fullscreen"] = int(a["action"] == "set")
            case "window.set_prop":
                assert isinstance(a["value"], str)
                self.props.append((id_, a["prop"], a["value"]))
            case "send_shortcut":
                self.teclas.append((a["mods"], a["key"], id_))
            case otra:
                raise AssertionError(f"orden desconocida: {otra}")
        return "ok"


class Programas:
    """`subprocess` de mentira: cada programa es una función que recibe la orden y su entrada, y devuelve (código, salida)."""
    PIPE, DEVNULL, STDOUT, TimeoutExpired = subprocess.PIPE, subprocess.DEVNULL, subprocess.STDOUT, subprocess.TimeoutExpired

    def __init__(self, **programas):
        self.programas, self.pedidos = {k.replace("_", "-"): v for k, v in programas.items()}, []

    def _hacer(self, orden, entrada=None):
        orden = [str(o) for o in orden]
        self.pedidos.append(orden)
        if orden[0] not in self.programas:
            raise FileNotFoundError(orden[0])
        codigo, salida = self.programas[orden[0]](orden[1:], entrada)
        return codigo, salida.encode() if isinstance(salida, str) else salida

    def run(self, orden, input=None, text=False, **_):
        codigo, salida = self._hacer(orden, input)
        return subprocess.CompletedProcess(orden, codigo, salida.decode() if text else salida, "" if text else b"")

    def Popen(self, orden, **_):
        codigo, salida = self._hacer(orden)
        return mock.Mock(returncode=codigo, communicate=lambda timeout=None: (salida, None), poll=lambda: None)

    def which(self, nombre):
        return nombre if nombre in self.programas else None


def bien(*_):
    return 0, ""


class Caso(unittest.TestCase):
    def setUp(self):
        self.hl = Hyprland()
        self.cambiar(hyprland, "pedir", self.hl.pedir)
        self.cambiar(hyprland, "_guardado", (0.0, []))
        hyprland.atravesadas.clear()
        self.cambiar(frente, "_proceso", lambda pid: {105: "kitty"}.get(pid, ""))
        self.cambiar(botones, "cosas", lambda v: [])
        self.instalar()

    def cambiar(self, objeto, nombre, valor):
        p = mock.patch.object(objeto, nombre, valor)
        p.start()
        self.addCleanup(p.stop)

    def instalar(self, **programas) -> Programas:
        p = Programas(**programas)
        for m in (comun, sistema, ventanas, mano, parlantes, navegador, cuerpo):
            self.cambiar(m, "subprocess", p)
        for m in (sistema, ventanas, mano, sonando):
            self.cambiar(m, "shutil", types.SimpleNamespace(which=p.which, move=shutil.move))
        return p


class Ventanas(Caso):
    def test_las_ve_las_mueve_y_las_cierra(self):
        self.hl.abrir(1, "zen", 'Correo "raro"; con \\ cosas — Zen')
        self.hl.abrir(2, "org.kde.dolphin", "Descargas")
        self.hl.abrir(9, "lena", "Lena", pid=YO)
        vistas = json.loads(h.ventanas_abiertas())
        self.assertEqual([(v["programa"], v["activa"], v["minimizada"]) for v in vistas], [("dolphin", False, False), ("zen", False, False)])
        self.assertEqual(escritorio.del_usuario(), 2)  # le estaba hablando a Lena
        h.controlar_ventana("minimizar", "dolphin")
        self.assertTrue(ventanas.minimizada(2))
        self.assertEqual(escritorio.del_usuario(), 1)
        h.controlar_ventana("traer_al_frente", "descargas")
        self.assertEqual((self.hl.activa, self.hl.ventanas[2]["workspace"]["name"]), (2, "1"))
        h.controlar_ventana("maximizar", "zen")
        self.assertEqual(self.hl.ventanas[1]["fullscreen"], 1)
        h.controlar_ventana("cerrar", "zen")
        self.assertNotIn(1, self.hl.ventanas)
        self.hl.abrir(3, "zen", "Zen")
        h.controlar_ventana("mostrar_escritorio", "")
        self.assertTrue(ventanas.minimizada(2) and ventanas.minimizada(3) and not ventanas.minimizada(9))

    def test_que_hay_debajo(self):
        self.hl.abrir(1, "zen", "Zen", 0, 0, 1900, 1000)
        self.hl.abrir(2, "kitty", "~", 100, 100, 300, 300, floating=True)
        self.hl.abrir(9, "lena", "Lena", 1400, 200, 440, 760, floating=True, pinned=True, pid=YO)
        self.hl.enfocar(1)
        self.hl.capas = [{"x": 0, "y": 0, "w": 1920, "h": 30, "namespace": "barra"}, {"x": 0, "y": 0, "w": 1920, "h": 1080, "namespace": "marco"}]
        for punto, espera in (((150, 150), 2), ((900, 500), 1), ((1500, 500), 9), ((500, 10), -1), ((1910, 1050), 0)):
            self.assertEqual(hyprland.debajo(*punto), espera, punto)
        hyprland.atravesadas.add(9)
        self.assertEqual(hyprland.debajo(1500, 500), 1)
        self.assertEqual([m.ventana for m in bordes.abiertas({9})], [2, 1])

    def test_reconoce_juegos_y_pantalla_completa(self):
        for n, (clase, mas, juego, manda) in enumerate((("steam_app_730", {}, True, True), ("league.exe", {}, True, True),
                                                       ("zen", {"fullscreen": 2}, False, True), ("zen", {"fullscreen": 1}, False, False),
                                                       ("x", {"contentType": "game"}, True, True)), 1):
            v = self.hl.abrir(n, clase, "t", **mas)
            self.assertEqual((bordes.juego(v), bordes.manda(v)), (juego, manda), clase)
        self.assertFalse(bordes.manda(0))

    def test_ver_la_pantalla(self):
        self.hl.abrir(1, "zen", "Zen", 100, 50, 900, 700)
        self.hl.abrir(9, "lena", "Lena", pid=YO, floating=True, pinned=True)
        self.hl.enfocar(1)
        momentos = []

        def grim(orden, _):
            momentos.append([v for *_, v in self.hl.props])
            ancho, alto = map(int, orden[3].split(" ")[1].split("x"))
            QImage(ancho, alto, QImage.Format_RGB32).save(orden[4])
            return 0, ""
        p = self.instalar(grim=grim)
        h.ver_pantalla("ventana_activa")
        self.assertEqual(p.pedidos[0][:5], ["grim", "-s", "1", "-g", "100,50 900x700"])
        self.assertEqual((momentos, [v for *_, v in self.hl.props]), ([["0", "0"]], ["0", "0", "1", "1"]))  # sin ella, y vuelve
        self.assertEqual((escritorio.ultima_vista.x, escritorio.ultima_vista.y), (100, 50))
        h.ver_pantalla("pantalla_completa")
        self.assertEqual(p.pedidos[1][4], "0,0 1920x1080")

    def test_sabe_si_esta_en_llamada(self):
        yo = {"application.process.id": str(YO), "application.process.binary": "python3"}
        zen, cava = {"application.process.id": "7", "application.process.binary": "zen"}, {"application.process.id": "8", "application.process.binary": "otro"}
        for salidas, espera in (([], False), ([(yo, 1)], False), ([(yo, 1), (zen, 1)], True), ([(cava, 2)], False)):
            self.instalar(pactl=lambda o, _, s=salidas: (0, json.dumps(
                [{"index": 1, "name": "micro"}, {"index": 2, "name": "parlantes.monitor"}] if o[-1] == "sources" else
                [{"corked": False, "source": n, "properties": d} for d, n in s])))
            ventanas._llamada = -10.0, False
            self.assertIs(ventanas.en_llamada(), espera, salidas)


class LoQueTeniaAbierto(Caso):
    def test_lo_guarda_y_lo_deja_en_su_sitio(self):
        ordenes = {101: ["/usr/bin/code"], 102: ["/usr/bin/okular", "/tmp"], 103: ["/usr/bin/zen"], 104: ["/usr/bin/zen"]}
        self.cambiar(puestos.psutil, "Process", lambda pid: mock.Mock(cmdline=lambda: ordenes[pid]))
        self.cambiar(botones, "pagina_web", lambda v: ("", "https://a.co/1", ""))
        self.cambiar(puestos.Path, "exists", lambda p: True)
        self.cambiar(puestos.Path, "is_dir", lambda p: False)
        self.hl.abrir(1, "code", "Proyecto", 10, 20, 700, 500, floating=True)
        self.hl.abrir(2, "org.kde.okular", "Guía.pdf")
        self.hl.abrir(3, "zen", "Mi página")
        self.hl.abrir(4, "zen", "Cuenta - Zen Private Browsing")
        hay, dudas = puestos.mirar()
        self.assertEqual([(c["tipo"], c["abre"]) for c in hay], [("paginas", ["https://a.co/1"]), ("archivo", ["/tmp"]), ("programa", ["/usr/bin/code"])])
        self.assertEqual(dudas, [])
        self.hl.ventanas[1] |= {"at": [0, 0], "size": [5, 5], "floating": False, "workspace": {"name": "3"}}
        puestos.poner(1, hay[-1]["sitio"])
        v = self.hl.ventanas[1]
        self.assertEqual((v["at"], v["size"], v["floating"], v["workspace"]["name"]), ([10, 20], [700, 500], True, "1"))


class Mano(Caso):
    def test_no_escribe_en_una_consola(self):
        p = self.instalar(wtype=bien)
        self.hl.abrir(5, "flotante", "~")  # una consola con otro nombre
        with self.assertRaisesRegex(h.Rechazada, "comando"):
            h.escribir_texto("borrar todo", True)
        with self.assertRaisesRegex(h.Rechazada, "consola"):
            h.atajo_teclado("pegar")
        self.assertEqual((p.pedidos, self.hl.teclas), ([], []))

    def test_escribe_y_envia(self):
        dicho = []
        p = self.instalar(wtype=lambda o, entrada: (dicho.append(entrada.decode()), (0, ""))[1])
        self.hl.abrir(1, "zen", "Chat")
        h.escribir_texto("-k Return ¿ya vienes?", True)
        self.assertEqual((p.pedidos, dicho, self.hl.teclas), ([["wtype", "-"]], ["-k Return ¿ya vienes?"], [("", "Return", 1)]))
        h.atajo_teclado("copiar")
        self.assertEqual(self.hl.teclas[-1], ("CTRL", "C", 1))
        self.hl.capas = [{"x": 600, "y": 300, "w": 500, "h": 400, "namespace": "rofi"}]
        with self.assertRaisesRegex(h.Rechazada, "lanzador"):
            h.escribir_texto("reboot", True)
        self.assertEqual(len(self.hl.teclas), 2)

    def test_mouse(self):
        """Encuentra el botón por su nombre, va hasta él, le da, y no le da a los suyos ni en los juegos."""
        self.hl.abrir(1, "zen", "Zen", 100, 100)
        hecho = []
        mouse = mock.Mock(IZQUIERDO=272, DERECHO=273, boton=lambda *a: hecho.append((*self.hl.cursor, *a)), rueda=lambda n: hecho.append(n))
        self.cambiar(mano, "_mouse", mouse)
        self.cambiar(raton, "cosas", lambda v, tapada=False: [cosas.Cosa("Guardar", 50000, 400, 300)])
        self.cambiar(raton, "_nombre_en", lambda x, y: "Guardar")
        self.cambiar(raton, "_activar", lambda *_: False)  # ese botón no se deja pulsar sin el mouse
        a = {"accion": "clic", "donde": "guardar", "x": -1, "y": -1, "hasta_x": -1, "hasta_y": -1}
        self.assertIsNone(h.evaluar("usar_raton", a, True, ["dale a guardar"]))
        self.assertEqual(h.ejecutar("usar_raton", a), "Listo, en «Guardar».")
        self.assertEqual(hecho, [(400, 300, 272, True), (400, 300, 272, False)])
        h.ejecutar("usar_raton", a | {"accion": "rueda_abajo", "donde": ""})
        self.assertEqual(hecho[2:], [1] * 5)
        self.hl.abrir(2, "steam_app_730", "Juego")
        with self.assertRaisesRegex(h.Rechazada, "juegos"):
            h.ejecutar("usar_raton", a)


class SinEstorbar(Caso):
    def test_ve_las_ventanas_y_los_avisos(self):
        self.hl.abrir(1, "zen", "Zen", 0, 0)
        self.hl.capas = [{"address": "0xa", "x": 1500, "y": 20, "w": 400, "h": 90, "namespace": "swaync-notification-window"},
                         {"address": "0xb", "x": 0, "y": 0, "w": 1920, "h": 30, "namespace": "waybar"}]
        hay = bordes.a_la_vista(set())
        self.assertEqual((set(hay), hay["0xa"].izquierda, hay["0xa"].abajo), ({1, "0xa"}, 1500, 110))

    def test_lo_marcado_se_lee_sin_copiarlo(self):
        p = self.instalar(wl_paste=lambda o, _: (0, "La lluvia llegó\n"))
        self.cambiar(botones, "subprocess", p)
        self.assertEqual(botones.marcado(1), "La lluvia llegó")
        self.assertIn("--primary", p.pedidos[0])

    def test_pausa_el_video_y_no_la_cancion(self):
        p = self.instalar(playerctl=lambda o, _: (0, "Playing\tspotify\tGNX\nPlaying\tfirefox.a1\t\n" if "metadata" in o else ""))
        self.assertTrue(sistema.multimedia("pausar_video"))
        self.assertEqual(p.pedidos[1:], [["playerctl", "-p", "firefox.a1", "pause"]])


class Wayland(unittest.TestCase):
    """Un servidor que descifra cada mensaje con lo que dice el protocolo."""
    ORDENES = {"wl_display": {0: ("sync", "n"), 1: ("get_registry", "n")}, "wl_registry": {0: ("bind", "usun")},
               "zwlr_virtual_pointer_manager_v1": {0: ("create", "on")},
               "zwlr_virtual_pointer_v1": {2: ("button", "uuu"), 4: ("frame", ""), 5: ("axis_source", "u"), 7: ("axis_discrete", "uufi")},
               "ext_idle_notifier_v1": {1: ("idle", "nuo"), 2: ("input_idle", "nuo")}}
    NACE = {"sync": "wl_callback", "get_registry": "wl_registry", "create": "zwlr_virtual_pointer_v1", "idle": "aviso", "input_idle": "aviso"}

    def servir(self, enchufe):
        self.oido, objetos, sobra = [], {1: "wl_display"}, b""

        def avisar(objeto, cual, datos=b""):
            enchufe.sendall(struct.pack("=II", objeto, (8 + len(datos)) << 16 | cual) + datos)

        def letras(t):
            b = t.encode() + b"\0"
            return struct.pack("=I", len(b)) + b + b"\0" * (-len(b) % 4)
        with contextlib.suppress(OSError):
            while llego := enchufe.recv(4096):
                sobra += llego
                while len(sobra) >= 8 and len(sobra) >= (largo := struct.unpack("=I", sobra[4:8])[0] >> 16):
                    objeto, resto = struct.unpack("=II", sobra[:8])
                    datos, sobra, valores = sobra[8:largo], sobra[largo:], []
                    nombre, firma = self.ORDENES[objetos[objeto]][resto & 0xFFFF]
                    for f in firma:
                        if f == "s":
                            n = struct.unpack("=I", datos[:4])[0]
                            valores.append(datos[4:3 + n].decode())
                            datos = datos[4 + n + -n % 4:]
                        else:
                            valores.append(struct.unpack("=i" if f in "fi" else "=I", datos[:4])[0])
                            datos = datos[4:]
                    assert not datos, f"sobran datos en {nombre}"
                    if "n" in firma:
                        assert valores[firma.index("n")] == len(objetos) + 1, "los números tienen que ir seguidos"
                        objetos[valores[firma.index("n")]] = self.NACE.get(nombre) or valores[1]
                    self.oido.append((nombre, valores))
                    if nombre == "get_registry":
                        for i, (interfaz, version) in enumerate((("wl_seat", 9), ("zwlr_virtual_pointer_manager_v1", 2), ("ext_idle_notifier_v1", 2)), 1):
                            avisar(valores[0], 0, struct.pack("=I", i) + letras(interfaz) + struct.pack("=I", version))
                    elif nombre == "sync":
                        avisar(valores[0], 0, struct.pack("=I", 1))
                        avisar(1, 1, struct.pack("=I", valores[0]))
                    elif nombre == "input_idle":
                        self.avisar_quietud = lambda si, o=valores[0]: avisar(o, 0 if si else 1)

    def setUp(self):
        aqui, alla = socket.socketpair()
        self.addCleanup(aqui.close)
        self.addCleanup(alla.close)
        threading.Thread(target=self.servir, args=(alla,), daemon=True).start()
        falso = mock.Mock(wraps=aqui)
        falso.connect = lambda ruta: self.assertEqual(ruta, "/run/user/1000/wayland-0")
        p = mock.patch.object(wayland, "socket", mock.Mock(AF_UNIX=1, socket=lambda *a: falso))
        p.start()
        self.addCleanup(p.stop)

    def test_pulsa_y_rueda(self):
        m = wayland.Mouse()
        m.boton(m.IZQUIERDO, True)
        m.rueda(-1)
        dicho = [(n, v[1:] if n in ("button", "axis_discrete") else v) for n, v in self.oido if n not in ("sync", "get_registry", "bind")]
        self.assertEqual(dicho[1:], [("button", [272, 1]), ("frame", []), ("axis_source", [0]), ("axis_discrete", [0, -3840, -1]), ("frame", [])])

    def test_sabe_si_lo_dejaron_quieto(self):
        q = wayland.Quietud()
        for _ in range(100):
            if hasattr(self, "avisar_quietud"):
                break
            time.sleep(0.02)
        self.assertEqual(q.segundos(), 0)
        self.avisar_quietud(True)
        time.sleep(0.2)
        self.assertAlmostEqual(q.segundos(), 1.2, delta=0.3)
        self.avisar_quietud(False)
        time.sleep(0.1)
        self.assertEqual(q.segundos(), 0)


# ---------- Un AT-SPI de mentira ----------

class Objeto:
    def __init__(self, papel, nombre="", caja=(0, 0, 0, 0), *hijos, estados=("SHOWING", "SENSITIVE"), texto=None, pid=0):
        self.papel, self.nombre, self.caja, self.hijos, self.estados = papel, nombre, caja, list(hijos), set(estados)
        self.texto, self.pid, self.padre, self.hecho = texto, pid, None, 0
        for x in hijos:
            x.padre = self

    get_child_count = lambda s: len(s.hijos)
    get_child_at_index = lambda s, i: s.hijos[i]
    get_name = lambda s: s.nombre
    get_role_name = lambda s: s.papel
    get_process_id = lambda s: s.pid
    get_parent = lambda s: s.padre
    get_state_set = lambda s: types.SimpleNamespace(contains=lambda e: e in s.estados)
    get_component_iface = get_action_iface = lambda s: s
    get_text_iface = lambda s: s if s.texto is not None else None
    get_editable_text_iface = lambda s: s if "EDITABLE" in s.estados else None
    get_character_count = lambda s: len(s.texto)
    get_text = lambda s, a, b: s.texto[a:b]

    def get_extents(self, _):
        return types.SimpleNamespace(**dict(zip(("x", "y", "width", "height"), self.caja)))

    def get_accessible_at_point(self, x, y, _):
        return next((o for o in self.hijos if o.caja[0] <= x < o.caja[0] + o.caja[2] and o.caja[1] <= y < o.caja[1] + o.caja[3]), None)

    def do_action(self, _):
        self.hecho += 1
        for otra in self.padre.hijos:
            otra.estados.discard("SELECTED")
        self.estados.add("SELECTED")
        return True

    def set_text_contents(self, t):
        self.texto = t
        return True


class Botones(Caso):
    def setUp(self):
        super().setUp()
        mock.patch.stopall()
        super().setUp()
        E = ("SHOWING", "SENSITIVE")
        self.musica = Objeto("page tab", "PRIDE. - Kendrick Lamar | YouTube Music", (200, 0, 150, 30))
        self.otra = Objeto("page tab", "Correo", (0, 0, 150, 30), estados=(*E, "SELECTED"))
        self.barra = Objeto("entry", "Buscar o escribir dirección", (100, 35, 500, 25), estados=(*E, "EDITABLE", "FOCUSED"), texto="")
        self.marco = Objeto(
            "frame", "Correo — Zen", (0, 0, 820, 620), Objeto("page tab list", "", (0, 0, 800, 30), self.otra, self.musica), self.barra,
            Objeto("document web", "Correo", (0, 60, 800, 540),
                   Objeto("push button", "Enviar", (10, 100, 80, 30), Objeto("image", "", (12, 102, 20, 20))),
                   Objeto("push button", "Escondido", (10, 200, 80, 30), estados=("SENSITIVE",)),
                   Objeto("entry", "Escribir un mensaje", (10, 300, 400, 60), Objeto("paragraph", "", (10, 300, 400, 20), texto="hola"),
                          estados=(*E, "EDITABLE"), texto="\ufffc\n")))
        escritorio_ = Objeto("desktop", "", (0, 0, 0, 0), Objeto("application", "otro", pid=5), Objeto("application", "zen", (0,) * 4, self.marco, pid=101))
        tipos = types.SimpleNamespace(**{n: n for n in ("SHOWING", "SENSITIVE", "EDITABLE", "SELECTED", "FOCUSED")})
        self.cambiar(botones, "_atspi", lambda: types.SimpleNamespace(
            get_desktop=lambda _: escritorio_, StateType=tipos, CoordType=types.SimpleNamespace(WINDOW=1)))
        self.hl.abrir(1, "zen", "Correo — Zen", 500, 200)

    def cambiar(self, objeto, nombre, valor):
        if (objeto, nombre) != (botones, "cosas"):
            super().cambiar(objeto, nombre, valor)

    def test_nombres_y_lugares(self):
        vistas = {c.nombre: c for c in botones.cosas(1)}
        self.assertNotIn("Escondido", vistas)
        self.assertEqual(vistas["Enviar"], cosas.Cosa("Enviar", 50000, 500 - 10 + 50, 200 - 10 + 115))  # descuenta la sombra
        self.assertEqual(botones.escrito(1, "Escribir"), "hola\n")
        self.assertIsNone(botones.escrito(1, "Nada"))
        self.assertEqual(botones.nombre_en(500 - 10 + 20, 200 - 10 + 110), "Enviar")  # sobre el ícono, dentro del botón

    def test_whatsapp_es_la_pagina(self):
        import detras
        self.cambiar(sistema, "ZEN", ["zen"])
        self.musica.nombre = "(2) WhatsApp"
        self.hl.abrir(2, "org.kde.dolphin", "WhatsApp")
        self.assertFalse(navegador.es_whatsapp(2))
        navegador.abrir_whatsapp()
        self.assertEqual((self.hl.activa, self.musica.hecho), (1, 1))
        self.hl.ventanas[1]["title"] = "(2) WhatsApp — Zen"
        hyprland._guardado = 0.0, []
        self.assertTrue(detras.corriendo())


class Sistema(Caso):
    def test_portapapeles_y_archivos(self):
        copiado = {"text/plain;charset=utf-8": b"lo mio"}

        def copiar(orden, datos):
            copiado.clear()
            if "--clear" not in orden:
                copiado[orden[1] if orden else "text/plain;charset=utf-8"] = datos
            return 0, ""

        def pegar(orden, _):
            if orden == ["--list-types"]:
                return 0, "\n".join(copiado)
            tipo = orden[-1]
            hallado = next((v for k, v in copiado.items() if k == tipo or tipo == "text" and k.startswith("text/")), None)
            return (0, hallado) if hallado is not None else (1, "")
        self.instalar(wl_copy=copiar, wl_paste=pegar)
        self.assertEqual(h.leer_portapapeles(), "lo mio")
        raro = Path("C:/Usuarios/año nuevo/fo#to 1.png" if os.name == "nt" else "/home/x/año nuevo/fo#to 1.png")
        with sistema.en_el_portapapeles([raro]):
            self.assertEqual(copiado, {"text/uri-list": (raro.as_uri() + "\r\n").encode()})
        self.assertEqual(list(copiado.values()), [b"lo mio"])
        self.assertEqual(sistema._rutas(b"file:///home/x/a%C3%B1o%20nuevo/fo%23to.png\r\n"), [Path("/home/x/año nuevo/fo#to.png")])

        self.hl.abrir(1, "org.kde.dolphin", "Descargas")
        self.hl.abrir(2, "zen", "Zen")
        real = self.hl.hacer
        self.hl.hacer = lambda lua: (copiado.update({"text/uri-list": b"file:///tmp/a.txt\r\n"}) if '"C"' in lua else None, real(lua))[1]
        self.assertEqual(sistema.seleccion(1), [Path("/tmp/a.txt")])
        self.assertEqual((self.hl.teclas, list(copiado.values())), ([("CTRL", "C", 1)], [b"lo mio"]))
        self.assertEqual(sistema.seleccion(2), [])  # en un navegador no copia nada
        self.assertEqual(len(self.hl.teclas), 1)

    def test_programas(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, XDG_DATA_HOME=d, XDG_DATA_DIRS=d + "/nada", XDG_CONFIG_HOME=d):
            carpeta = Path(d, "applications")
            carpeta.mkdir()
            for n, texto in (("zen", "Name=Zen Browser\nExec=zen %u\n[Desktop Action nueva]\nName=Ventana nueva"), ("oculto", "Name=Oculto\nNoDisplay=true"),
                             ("ajustes", "Name=Settings\nName[es]=Ajustes 100%\nType=Application"), ("roto", "sin sentido")):
                (carpeta / f"{n}.desktop").write_text(f"[Desktop Entry]\n{texto}\n", encoding="utf-8")
            self.assertEqual(set(sistema.aplicaciones()), {"Zen Browser", "Ajustes 100%"})
            Path(d, "user-dirs.dirs").write_text('# x\nXDG_DOWNLOAD_DIR="$HOME/Descargas"\nXDG_DESKTOP_DIR="/otro/Escritorio"\n', encoding="utf-8")
            c = sistema.carpetas()
            self.assertEqual((c["Descargas"], c["Escritorio"], c["Música"]), (Path.home() / "Descargas", Path("/otro/Escritorio"), Path.home() / "Music"))
            p = self.instalar(gio=bien)
            self.cambiar(h, "_apps", None)
            h.abrir_aplicacion("zen")
            self.assertEqual(p.pedidos, [["gio", "launch", str(carpeta / "zen.desktop")]])
            nota = Path(d, "nota.pdf")
            self.assertEqual((sistema.con_que(nota), sistema.con_que(nota, "zen")), ("", "Zen Browser"))
            with self.assertRaises(h.Rechazada):
                sistema.con_que(nota, "photoshop")
            sistema.abrir(nota, "Zen Browser")
            self.assertEqual(p.pedidos[-1], ["gio", "launch", str(carpeta / "zen.desktop"), str(nota)])

    def test_sonido_y_musica(self):
        p = self.instalar(wpctl=lambda o, _: (0, "Volume: 0.35" if o[0] == "get-volume" else ""),
                          playerctl=lambda o, _: (0, "Paused\tPRIDE.\nPlaying\tPRIDE.\n") if "metadata" in o else (int(o[0] == "next"), ""))
        self.assertEqual(h.ajustar_volumen(35), "El volumen quedó al 35 %.")
        h.controlar_sonido("subir_volumen")
        self.assertEqual(p.pedidos[-1], ["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", "10%+"])
        self.assertTrue(sistema.multimedia("pausar"))
        with self.assertRaises(h.Rechazada):
            h.controlar_sonido("siguiente")

    def test_que_cancion_suena(self):
        filas = ("Paused\tVieja\tAlguien\t1\t", "Playing\tNota de voz\t\t\t", "Playing\tLuna\tFeid\t200000000\thttps://lh3.googleusercontent.com/x")
        self.instalar(playerctl=lambda o, _: (0, "\n".join(filas) + "\n"))
        self.assertEqual(sonando.Lector().leer(), {"titulo": "Luna", "artista": "Feid", "cuadrada": True, "duracion": 200})
        self.instalar(playerctl=lambda o, _: (0, "Playing\tUn video\tCanal\t9000000\thttps://i.ytimg.com/vi/x/hq.jpg\n"))
        self.assertFalse(sonando.Lector().leer()["cuadrada"])

    def test_energia(self):
        p = self.instalar(systemctl=lambda o, _: (5, ""), systemd_run=bien, loginctl=lambda *_: (setattr(self.hl, "bloqueado", True), (0, ""))[1])
        h.energia("apagar", 30)
        self.assertEqual(p.pedidos[-1], ["systemd-run", "--user", "--collect", "--unit=lena-apagado", "--on-active=1800s", "systemctl", "poweroff"])
        with self.assertRaisesRegex(h.Rechazada, "No había"):
            h.energia("cancelar_apagado", 0)
        h.energia("bloquear", 0)

    def test_clave(self):
        with tempfile.TemporaryDirectory() as d:
            ruta = Path(d, "x.clave")
            for clave in ("primera", "otra más corta"):
                sistema.guardar_secreto(ruta, clave)
                self.assertEqual(sistema.leer_secreto(ruta), clave)
            if os.name == "posix":
                self.assertEqual(ruta.stat().st_mode & 0o777, 0o600)

    def test_notificaciones(self):
        def linea(*datos):
            return json.dumps({"type": "method_call", "payload": {"type": "susssasa{sv}i", "data": [*datos, [], {}, -1]}}) + "\n"
        falso = mock.Mock(stdout=["ruido\n", linea("Zen", 0, "", "Ana", "Nos vemos"), linea("Zen", 0, "", "Outlook", "De: Decanatura"),
                                  linea("outlook", 0, "", "Horario", "")], poll=lambda: None)
        with mock.patch.object(notificaciones.subprocess, "Popen", return_value=falso):
            lector = notificaciones.Lector()
            lector.leer()
            time.sleep(0.1)
            oidas = lector.leer()
        self.assertEqual([n["textos"] for n in oidas], [["Outlook", "De: Decanatura"], ["Horario"]])
        self.assertEqual(len({n["id"] for n in oidas}), 2)
        lector.cerrar()

    def test_oye_lo_que_suena(self):
        suena, datos = [[{"index": 4, "corked": False, "mute": False}]], np.full(600, 0.5, np.float32).tobytes()
        self.instalar(pactl=lambda o, _: (0, "parlantes" if o[0] == "get-default-sink" else json.dumps(suena[0])), wpctl=lambda *_: (0, "Volume: 0.5"))
        s = parlantes.Salida()
        self.assertEqual((s.nivel(), s.cambio()), (1.0, False))
        lee, escribe = os.pipe()
        os.write(escribe, datos[:1001])
        with mock.patch.object(parlantes, "subprocess", mock.Mock(Popen=mock.Mock(return_value=mock.Mock(stdout=mock.Mock(fileno=lambda: lee))))) as falso:
            s.escuchar()
            self.assertIn("parlantes.monitor", falso.Popen.call_args.args[0])
        with mock.patch.object(parlantes.os, "read", side_effect=[datos[:1001], BlockingIOError, datos[1001:], BlockingIOError]):
            self.assertEqual((len(s.leer()), len(s.leer()), s.nivel()), (250, 350, 0.5))
        s.cerrar()
        os.close(escribe)
        os.close(lee)
        suena[0] = [{"index": 4, "corked": True, "mute": False}]
        self.assertEqual(parlantes.Salida().nivel(), 0.0)


class Cuerpo(Caso):
    def ventana(self):
        """Una ventana de Qt de mentira, que aparece en Hyprland al mostrarse."""
        v, hl = mock.Mock(), self.hl
        v.visible, v.nacidas = False, 90

        def poner(si):
            if si and not v.visible:
                v.nacidas += 1
                antes = hl.activa
                hl.abrir(v.nacidas, "lena", "Lena", 700, 100, 440, 760, floating=True, pinned=True, pid=YO)
                hl.enfocar(antes)
            elif not si:
                hl.ventanas.pop(v.nacidas, None)
            v.visible = si
            hyprland._guardado = 0.0, []
        v.setVisible.side_effect = poner
        v.show.side_effect, v.hide.side_effect = lambda: poner(True), lambda: poner(False)
        v.isVisible.side_effect = lambda: v.visible
        v.windowTitle.return_value, v.pos.return_value, v.width.return_value = "Lena", QPoint(1464, 320), 440
        return v

    def test_va_a_su_sitio_se_aparta_de_los_juegos_y_vuelve(self):
        self.cambiar(cuerpo, "Raya", mock.Mock())
        v = self.ventana()
        c = cuerpo.Cuerpo(v)
        self.assertEqual((c.yo, c.visible()), (0, False))
        self.hl.abrir(1, "zen", "Zen")
        v.show()
        self.assertEqual((c.sitio(), c.yo), (QPoint(1464, 320), 91))
        c.mover(QPoint(-30, 200))
        self.assertEqual(self.hl.ventanas[91]["at"], [-30, 200])
        c.atravesar(True)
        self.assertEqual(hyprland.atravesadas, {91})
        self.assertEqual(v.windowHandle().setMask.call_args.args[0], cuerpo.NADA)
        c.apartar(True)
        self.assertEqual((v.visible, c.visible(), c.sitio()), (False, True, QPoint(-30, 200)))
        c.apartar(False)
        self.assertEqual((c.yo, c.sitio(), hyprland.atravesadas), (92, QPoint(-30, 200), {92}))  # otra ventana, el mismo sitio
        c.atravesar(False)
        self.assertEqual((v.windowHandle().setMask.call_args.args[0], hyprland.atravesadas), (QRegion(), set()))
        c.mostrar(False)
        c.apartar(True)
        c.apartar(False)
        self.assertFalse(c.visible())  # si la escondió él, no vuelve sola
        c.mostrar(True)
        c.activar()
        self.assertEqual(self.hl.activa, 93)

    def test_ilumina_el_borde(self):
        raya = mock.Mock()
        self.cambiar(cuerpo, "Raya", lambda _: raya)
        v = self.ventana()
        c = cuerpo.Cuerpo(v)
        v.show()
        c.mover(QPoint(1000, 100))
        c.marcar(asiento.Marco(1, 1200, 600, 1300, 900))
        raya.setGeometry.assert_called_with(200, 498, 100, 4)
        c.marcar(None)
        raya.setVisible.assert_called_with(False)

    def test_prepara_el_escritorio(self):
        p = self.instalar(busctl=bien)
        self.assertEqual(cuerpo.preparar(), ["-platform", "wayland"])
        self.assertIn('name = "lena"', self.hl.evaluado[0])
        self.assertEqual(p.pedidos[0][-1], "true")
        with mock.patch.dict(os.environ):
            del os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
            self.assertEqual(cuerpo.preparar(), ["-platform", "xcb"])
            self.assertEqual((frente.frente(), ventanas.listar(), bordes.abiertas(set())), (0, [], []))
            with self.assertRaisesRegex(h.Rechazada, "Hyprland"):
                h.ver_pantalla("pantalla_completa")


if __name__ == "__main__":
    unittest.main()
