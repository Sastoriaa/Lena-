"""Pruebas de lo que hace por su cuenta: aprender de sus fallos, medir lo que tarda, los encargos, las órdenes para después, retomar lo
que tenía abierto, pesar menos en los juegos y atenderlo desde el celular. Nada sale del PC: Claude y Telegram son de mentira."""

import asyncio
import json
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np

import pruebas.test_asistente as base  # deja todos los datos en una carpeta aparte
import atajos
import en_mano
import encargos
import fallos
import herramientas as h
import ligera
import ram
import mesas
import oido
import peso
import puestos
import reglas
import servidor
import telegrama
import trucos
import tiempos
import ventanas
import vuelta
from comun import Rechazada

SUYO, OTRO = 111, 222
CLAVE = "123456789:" + "a" * 35


class SinDatosDeVerdad(unittest.TestCase):
    def test_todo_va_a_la_carpeta_de_pruebas(self):
        for archivo in (fallos.ARCHIVO, tiempos.ARCHIVO, reglas.ARCHIVO, mesas.ARCHIVO, telegrama.CLAVE, telegrama.ESTADO, trucos.ARCHIVO):
            self.assertTrue(archivo.is_relative_to(base.FALSOS), archivo)


class Fallos(unittest.TestCase):
    def setUp(self):
        fallos.ARCHIVO.unlink(missing_ok=True)
        fallos._turnos.clear()
        fallos._descartes.clear()
        fallos._espera, fallos.activo = 0.0, True

    def test_se_queja_y_queda_anotado_con_lo_que_queria(self):
        fallos.pidio("pon praid", ["pon prai"])
        fallos.hizo("poner_musica", "praid")
        fallos.contesto("Puse Praid.", False)
        fallos.pidio("eso salió mal")
        self.assertIn("notado", fallos.anotar_fallo("anotar", ""))
        fallos.pidio("pon Pride de Kendrick Lamar")
        f, = fallos._leer()
        self.assertEqual((f["oyo"], f["hizo"], f["contesto"], f["queria"]), ("pon praid", ["poner_musica: praid"], "Puse Praid.", "pon Pride de Kendrick Lamar"))
        self.assertIn("quería «pon Pride", fallos.anotar_fallo("ver", ""))
        fallos.anotar_fallo("borrar", "")
        self.assertEqual(fallos.cuantos(), 0)

    def test_que_es_una_queja(self):
        for t, que in {"eso salió mal": "anotar", "No era eso.": "anotar", "me entendiste mal": "anotar", "no me oíste": "no_me_oiste", "te estaba hablando": "no_me_oiste",
                       "no, mejor pon otra": "", "hoy me fue mal": "", "¿está mal tomar café?": "", "no me escuchaste cuando te conté lo de mi tía": ""}.items():
            self.assertEqual(fallos.es_queja(t), que, t)

    def test_repetirlo_enseguida_es_que_no_salio(self):
        fallos.pidio("abre los apuntes de sepsis")
        fallos.pidio("abre los apuntes de sepsis")
        self.assertEqual([f["motivo"] for f in fallos._leer()], ["lo repitió"])
        for t in ("sube el volumen", "sube el volumen", "siguiente canción", "siguiente canción"):  # esto se repite porque quiere más
            fallos.pidio(t)
        self.assertEqual(fallos.cuantos(), 1)

    def test_no_guarda_lo_ajeno_ni_lo_privado(self):
        fallos.pidio("mándale a mi mamá que ya voy")
        fallos.hizo("enviar_whatsapp", "mamá, ya voy", "No hay ningún chat con mamá")
        fallos.contesto("algo de sus correos", True)
        f, = fallos._leer()
        self.assertEqual((f["hizo"], "error" in f, "contesto" in f), (["enviar_whatsapp"], False, False))
        fallos.hizo("mover", "x", "¿Cuál de estos dos?")  # le preguntó: no es un fallo
        self.assertEqual(fallos.cuantos(), 1)
        fallos.activo = False
        with self.assertRaises(Rechazada):
            fallos.anotar_fallo("anotar", "")
        self.assertEqual(fallos.cuantos(), 1)

    def test_por_que_no_le_hizo_caso(self):
        self.assertIn("no me llegó ninguna", fallos.anotar_fallo("no_me_oiste", ""))
        fallos.descarto(2.1, -31, 0.31)
        fallos.descarto(1.5, -30, 0.42)
        self.assertIn("0.42", fallos.anotar_fallo("no_me_oiste", ""))


class Tiempos(unittest.TestCase):
    def setUp(self):
        tiempos.ARCHIVO.unlink(missing_ok=True)
        tiempos.descartar()

    def vez(self, *cuando, callo=0.0, **datos):
        with mock.patch.object(tiempos.time, "monotonic", side_effect=[c for _, c in [("oyo", cuando[0]), *zip("pa", cuando[1:])]]):
            tiempos.empezar(callo or 0.001)
            for marca in ("piensa", "audio")[:len(cuando) - 1]:
                tiempos.marca(marca)
        tiempos.acabo()

    def test_en_que_se_va_el_tiempo(self):
        self.assertEqual(tiempos.resumen(), {})
        for _ in range(5):
            self.vez(1.5, 3.0, 3.4)
        self.assertEqual(tiempos.resumen(), {"veces": 5, "total": 3.4, "oir": 1.5, "pensar": 1.5, "voz": 0.4})

    def test_dejame_ver_no_cuenta_como_respuesta(self):
        tiempos.empezar(time.monotonic())
        tiempos.marca("audio")
        self.assertNotIn("audio", tiempos._ahora)
        tiempos.marca("piensa")
        tiempos.acabo()  # ya dijo algo: falta que suene
        self.assertTrue(tiempos._ahora)
        tiempos.marca("audio")
        self.assertFalse(tiempos._ahora)

    def test_lo_que_se_hace_callando_se_anota_aparte(self):
        tiempos.empezar(time.monotonic())
        tiempos.acabo()
        v, = json.loads(tiempos.ARCHIVO.read_text(encoding="utf-8"))["veces"]
        self.assertTrue(v["callada"])


class Reglas(unittest.TestCase):
    def setUp(self):
        reglas.ARCHIVO.unlink(missing_ok=True)
        vuelta._pasos.clear()
        self.v, self.abiertas, self.juega, self.reloj = reglas.Vigia(), [], set(), 1000.0
        for que, como in ((ventanas, {"listar": lambda: self.abiertas, "abierta": lambda v: v in [x for x, _, _ in self.abiertas]}), (reglas.bordes, {"juego": lambda v: v in self.juega})):
            p = mock.patch.multiple(que, **como)
            p.start()
            self.addCleanup(p.stop)

    def poner(self, evento, cual="", que="pon música", tipo="hacer", siempre=False, repetir=()):
        return reglas.regla("poner", evento, cual, tipo, que, siempre, list(repetir))

    def pasa(self, sin_tocar=0.0, bajo=False, ahora=None, veces=1):
        salen = []
        for _ in range(veces):
            self.reloj += 5
            salen += [r["que"] for r in self.v.mirar(sin_tocar, bajo, ahora, self.reloj)]
        return salen

    def test_al_abrir_un_programa_y_una_sola_vez(self):
        self.poner("abrir_programa", "Word")
        self.abiertas = [(1, "Cómo usar Word - Zen", "zen.exe")]
        self.assertEqual(self.pasa(veces=2), [])  # una página que habla de Word no es Word
        self.abiertas.append((2, "Tesis.docx - Word", "WINWORD.EXE"))
        self.assertEqual(self.pasa(), ["pon música"])
        self.assertEqual(reglas.leer(), [])
        self.assertEqual(self.pasa(veces=3), [])

    def test_si_ya_estaba_abierto_espera_a_la_proxima(self):
        self.abiertas = [(2, "Tesis.docx - Word", "WINWORD.EXE")]
        self.poner("abrir_programa", "word", siempre=True)
        self.assertEqual(self.pasa(veces=3), [])
        self.abiertas = []
        self.pasa(veces=3)
        self.abiertas = [(3, "Otro.docx - Word", "WINWORD.EXE")]
        self.assertEqual(self.pasa(), ["pon música"])
        self.assertEqual(len(reglas.leer()), 1)  # dijo «cada vez»

    def test_salir_del_juego_no_es_mirar_otra_ventana(self):
        self.poner("terminar_juego", que="estudia sepsis", tipo="recordar")
        self.abiertas, self.juega = [(7, "Juego", "juego.exe")], {7}
        self.pasa(veces=3)
        self.juega = set()  # alt-tab: sigue abierto, pero ya no está a pantalla completa
        self.assertEqual(self.pasa(veces=5), [])
        self.abiertas = []
        self.assertEqual(self.pasa(veces=3), ["estudia sepsis"])

    def test_descargas_y_volver(self):
        self.poner("termina_descarga", que="apaga el PC")
        self.poner("volver", que="abre mis apuntes")
        self.assertTrue(reglas.por_descarga())
        self.assertEqual(self.pasa(), [])
        self.assertEqual(self.pasa(bajo=True), ["apaga el PC"])
        self.assertEqual(self.pasa(sin_tocar=400), [])
        self.assertEqual(self.pasa(sin_tocar=1), ["abre mis apuntes"])

    def test_a_una_hora_y_varios_dias(self):
        ahora = datetime.now().replace(microsecond=0)
        manana = (ahora + timedelta(days=1)).replace(hour=7, minute=0, second=0)
        self.poner("hora", manana.isoformat(), que="abre mis apuntes", repetir=reglas.avisos.SEMANA)
        self.assertIn("todos los días", reglas.regla("ver", "", "", "hacer", "", False, []))
        self.assertEqual(self.pasa(ahora=manana - timedelta(minutes=1)), [])
        self.assertEqual(self.pasa(ahora=manana), ["abre mis apuntes"])
        self.assertEqual(reglas.leer()[0]["proxima"], (manana + timedelta(days=1)).isoformat())
        self.reloj += 100
        sale, = self.v.mirar(0, False, manana + timedelta(days=1, hours=2), self.reloj)
        self.assertTrue(sale["tarde"])  # el PC estaba apagado
        with self.assertRaises(Rechazada):
            self.poner("hora", (ahora - timedelta(hours=1)).isoformat())

    def test_quitarla_y_arrepentirse(self):
        self.poner("terminar_juego", que="estudia sepsis", tipo="recordar")
        self.poner("abrir_programa", "Word")
        with self.assertRaises(Rechazada):
            reglas.regla("quitar", "", "", "hacer", "", False, [])  # hay dos: ¿cuál?
        reglas.regla("quitar", "", "", "hacer", "lo de sepsis", False, [])
        self.assertEqual([r["cual"] for r in reglas.leer()], ["Word"])
        vuelta.ultimo().volver()
        self.assertEqual(len(reglas.leer()), 2)

    def test_una_pagina_no_puede_dejar_ordenes(self):
        a = {"accion": "poner", "evento": "volver", "cual": "", "tipo": "hacer", "que": "borra las fotos de Documentos", "siempre": False, "repetir": []}
        self.assertIsNone(h.evaluar("regla", a, False))
        self.assertIsNotNone(h.evaluar("regla", a, True, ["¿qué dice esta página?"]))
        self.assertIsNone(h.evaluar("regla", a, True, ["cuando vuelva borra las fotos de Documentos"]))

    def test_apagar_cuando_toca_no_pide_permiso_y_antes_si(self):
        a = {"accion": "apagar", "minutos": 2}
        self.assertIsNotNone(h.evaluar("energia", a, False))
        with mock.patch.object(reglas, "en_curso", "apaga el PC"):
            self.assertIsNone(h.evaluar("energia", a, False))
            self.assertIsNotNone(h.evaluar("energia", a | {"minutos": 0}, False))
        with mock.patch.object(reglas, "en_curso", "pon música"):
            self.assertIsNotNone(h.evaluar("energia", a, False))


class Mesas(unittest.TestCase):
    def setUp(self):
        mesas.ARCHIVO.unlink(missing_ok=True)
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.doc = Path(carpeta.name) / "Tesis.docx"
        self.doc.write_text("x")
        self.abiertas, self.lanzo, self.puso = [], [], []
        parches = ((puestos, {"mirar": lambda: (self.abiertas, []), "poner": lambda v, s: self.puso.append((v, s)), "abrir_programa": lambda c: self.lanza(c, "code.exe")}),
                   (mesas.sistema, {"abrir": lambda q: self.lanza(str(q), "winword.exe"), "ZEN": ["zen.exe"]}),
                   (mesas.subprocess, {"Popen": lambda o, **k: self.lanza(o, "zen.exe") if "--new-window" in o else self.lanzo.append(o)}),
                   (ventanas, {"listar": lambda: [(c["v"], "", c["programa"]) for c in self.abiertas], "minimizada": lambda v: False, "abierta": lambda v: True}),
                   (mesas, {"traer_al_frente": lambda v: None}), (mesas.time, {"sleep": lambda s: None}))
        for que, como in parches:
            p = mock.patch.multiple(que, **como)
            p.start()
            self.addCleanup(p.stop)

    def lanza(self, que, programa):
        self.lanzo.append(que)
        self.abiertas = [*self.abiertas, {"v": 100 + len(self.lanzo), "tipo": "nueva", "abre": [], "programa": programa, "sitio": []}]

    def test_guardar_y_volver_otro_dia(self):
        paginas = ["https://a.co/1", "https://a.co/2"]
        self.abiertas = [{"v": 1, "tipo": "archivo", "abre": [str(self.doc)], "sitio": [1, 0, 0, 9, 9], "programa": "winword.exe"},
                         {"v": 2, "tipo": "paginas", "abre": paginas, "sitio": [3, 0, 0, 5, 5], "programa": "zen.exe"}]
        self.assertIn("1 archivo y 2 páginas", mesas.mesa("guardar", "la tesis"))
        guardado = mesas.ARCHIVO.read_text(encoding="utf-8")
        self.assertNotIn("titulo", guardado)
        # Otro día: el documento ya está abierto, y las páginas no.
        self.abiertas = self.abiertas[:1]
        self.assertEqual(mesas.mesa("abrir", "lo de la tesis"), "Abrí lo de tesis.")
        self.assertEqual(self.lanzo, [["zen.exe", "--new-window", paginas[0]], ["zen.exe", "--new-tab", paginas[1]]])
        self.assertEqual(self.puso, [(101, [3, 0, 0, 5, 5]), (1, [1, 0, 0, 9, 9])])

    def test_lo_que_ya_no_existe_se_cuenta(self):
        self.abiertas = [{"v": 1, "tipo": "archivo", "abre": [str(self.doc)], "sitio": [1, 0, 0, 9, 9], "programa": "winword.exe"}]
        mesas.mesa("guardar", "tesis")
        self.doc.unlink()
        self.abiertas = []
        self.assertIn("Ya no existe: Tesis.docx", mesas.mesa("abrir", "tesis"))
        self.assertEqual(self.lanzo, [])
        with self.assertRaises(Rechazada):
            mesas.mesa("abrir", "la monografía")
        mesas.mesa("olvidar", "tesis")
        self.assertEqual(mesas.leer(), {})
        vuelta.ultimo().volver()
        self.assertEqual(list(mesas.leer()), ["tesis"])

    def test_no_repite_paginas_y_dice_lo_que_falto(self):
        zen = {"tipo": "paginas", "sitio": [1, 0, 0, 9, 9], "programa": "zen.exe"}
        self.abiertas = [{**zen, "v": 1, "abre": ["https://a.co/1", "https://a.co/2"]}, {**zen, "v": 2, "abre": ["https://a.co/2"]}]
        with mock.patch.object(puestos, "mirar", lambda: (self.abiertas, ["winword.exe", "zen.exe"])):
            dice = mesas.mesa("guardar", "tesis")
        self.assertEqual([c["abre"] for c in mesas.leer()["tesis"]["cosas"]], [["https://a.co/1", "https://a.co/2"]])
        self.assertIn("2 páginas. Lo que tienes en Word no entró", dice)
        self.assertIn("páginas que no pude ver", dice)

    def test_el_archivo_del_bloc_de_notas(self):
        import base64
        paquete = base64.b64encode(b"\xec\xb9\xf0\xa9" + "\0C:\\apuntes\\guía.txt\0\0".encode("utf-16-le") + b"\x14\0").decode().rstrip("=")
        self.assertEqual(puestos._del_bloc(["/SESSION:" + paquete]), ["C:\\apuntes\\guía.txt"])
        self.assertEqual(puestos._del_bloc(["/SESSION:???", "x"]), [])

    def test_por_voz(self):
        self.abiertas = [{"v": 1, "tipo": "programa", "abre": ["x.exe"], "sitio": [1, 0, 0, 9, 9], "programa": "x.exe"}]
        self.assertIsNone(atajos.buscar("abre lo de la tesis"))  # no hay nada con ese nombre: que lo piense Claude
        mesas.mesa("guardar", "tesis")
        self.assertEqual(atajos.buscar("abre lo de la tesis"), ("mesa", {"accion": "abrir", "nombre": "tesis"}))
        self.assertEqual(atajos.buscar("guarda lo que tengo abierto como rotación"), ("mesa", {"accion": "guardar", "nombre": "rotacion"}))


def _falso(pid, nombre, padre=1, ruta="", escribe=(0, 0), mb=500):
    p = mock.Mock(pid=pid, info={"name": nombre, "exe": ruta or f"C:/Programas/{nombre}", "ppid": padre})
    p.memory_full_info.return_value = mock.Mock(uss=mb * ram.MB)
    p.io_counters.side_effect = [mock.Mock(write_bytes=e) for e in escribe]
    return p


class Ram(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(self.carpeta.cleanup)
        self.hay = [_falso(10, "Ankama Launcher 2.exe"), _falso(11, "steam.exe"), _falso(12, "zen.exe")]
        self.cerrados = []
        for que in (mock.patch.object(ram, "ARCHIVO", Path(self.carpeta.name, "ram.json")), mock.patch.object(ram, "_todos", lambda: self.hay), mock.patch.object(ram, "frente", lambda: 0),
                    mock.patch.object(ram.time, "sleep"), mock.patch.object(ram, "_cerrar", lambda n, t: self.cerrados.append(n) or True)):
            que.start()
            self.addCleanup(que.stop)

    def test_cierra_solo_lanzadores_sin_usar(self):
        self.assertIn("Ankama Launcher: cerrado.", ram.memoria_ram("liberar", []))
        self.assertEqual(self.cerrados, ["Ankama Launcher", "Steam"])  # Zen no

    def test_no_cierra_lo_que_se_esta_usando(self):
        juego = _falso(20, "javaw.exe", 1, "C:/Users/x/AppData/Local/Ankama/Dofus/javaw.exe")
        self.hay[1] = _falso(11, "steam.exe", escribe=(0, 90 * ram.MB))
        self.hay += [juego, _falso(21, "wallpaper64.exe", 1, "C:/Steam/steamapps/common/wallpaper_engine/wallpaper64.exe")]
        dice = ram.memoria_ram("liberar", [])
        self.assertIn("tiene un juego abierto", dice)
        self.assertIn("está descargando", dice)
        self.assertEqual(self.cerrados, [])
        self.assertIn("no lo cerré", ram.memoria_ram("liberar", ["ankama"]))  # ni aunque lo nombre

    def test_un_hijo_desconocido_es_un_juego(self):
        self.hay.append(_falso(30, "juego.exe", 11, "D:/otra/juego.exe"))
        ram.memoria_ram("liberar", [])
        self.assertEqual(self.cerrados, ["Ankama Launcher"])

    def test_aprende_que_no_tocar(self):
        ram.memoria_ram("no_tocar", ["steam"])
        ram.memoria_ram("liberar", [])
        self.assertEqual(self.cerrados, ["Ankama Launcher"])
        self.assertIn("nada en especial", ram.memoria_ram("si_tocar", ["Steam"]))
        with self.assertRaises(ram.Rechazada):
            ram.memoria_ram("no_tocar", ["word"])

    def test_a_los_demas_se_lo_pide(self):
        with mock.patch.object(ram.ventanas, "listar", return_value=[(5, "Tesis - Word", "WINWORD.EXE"), (6, "Zen", "zen.exe")]), \
                mock.patch.object(ram.ventanas, "cerrar") as cerrar, mock.patch.object(ram.ventanas, "abierta", return_value=False):
            self.assertIn("word: cerrado.", ram.memoria_ram("liberar", ["word"]))
        cerrar.assert_called_once_with(5)

    def test_ofrece_reiniciar_zen_una_vez_al_dia(self):
        v = ram.Vigia()
        with mock.patch.object(ram, "graficos_de_zen", return_value=1200.0):
            self.assertEqual([v.mirar(t) for t in (100, 110, 161, 222)], [0, 0, 0, 1200])
            v.ofrecido()
            self.assertEqual(v.mirar(400), 0)

    def test_no_reinicia_zen_si_se_pierde_algo(self):
        for hay in ([], [(1, "x — Navegación privada de Zen", "zen.exe")], [(1, "a", "zen.exe"), (2, "b", "zen.exe")]):
            with mock.patch.object(ram.ventanas, "listar", return_value=hay), mock.patch.object(ram.ventanas, "cerrar") as cerrar, self.assertRaises(ram.Rechazada):
                ram.memoria_ram("reiniciar_zen", [])
            cerrar.assert_not_called()


class Ligera(unittest.TestCase):
    def test_solo_cuando_de_verdad_esta_jugando(self):
        o = mock.Mock(descansar=lambda: False, puede_soltar=lambda: True)
        d = ligera.Dieta(o)
        juega = [False]
        with mock.patch.object(ligera, "frente", lambda: 1), mock.patch.object(ligera.bordes, "juego", lambda v: juega[0]), \
                mock.patch.multiple(peso, soltar=mock.DEFAULT, despacio=mock.DEFAULT) as p, mock.patch.object(ligera.natural, "descansar"), \
                mock.patch.object(ligera.psutil, "virtual_memory", return_value=mock.Mock(percent=50)):
            juega[0] = True
            for t in (0, 10, 19):
                d.mirar("", 1000 + t)
            self.assertFalse(d.puesta)
            d.mirar("", 1021)
            self.assertTrue(d.puesta)
            o.aligerar.assert_called_with(True)
            p["soltar"].assert_not_called()  # hasta que suelte el oído
            o.descansar = lambda: True
            d.mirar("", 1026)
            p["soltar"].assert_called()
            juega[0], o.descansar = False, lambda: False
            for t in (0, 30):  # miró un momento otra ventana
                d.mirar("", 1100 + t)
            self.assertTrue(d.puesta)
            d.mirar("", 1161)
            self.assertFalse(d.puesta)
            o.aligerar.assert_called_with(False)

    def test_con_la_memoria_llena_suelta_lo_suyo(self):
        o = mock.Mock(descansar=lambda: False, puede_soltar=lambda: True)
        d, uso = ligera.Dieta(o), mock.Mock(percent=90)
        with mock.patch.object(ligera, "frente", lambda: 0), mock.patch.object(ligera.natural, "descansar"), mock.patch.object(ligera.psutil, "virtual_memory", return_value=uso), \
                mock.patch.multiple(peso, soltar=mock.DEFAULT, despacio=mock.DEFAULT) as p:
            d.mirar("", 1000)
            self.assertFalse(d.apretada)  # un pico no cuenta
            d.mirar("", 1031)
            o.aligerar.assert_called_once_with(True)
            p["despacio"].assert_not_called()  # el procesador solo se cede a un juego
            uso.percent = 80
            d.mirar("", 1100)
            d.mirar("", 2000)
            self.assertTrue(d.apretada)
            d.poner(True)
            d.poner(False)
            o.aligerar.assert_called_with(True)  # dejó de jugar, pero sigue llena
            uso.percent = 60
            d.mirar("", 2100)
            d.mirar("", 2401)
            o.aligerar.assert_called_with(False)

    def test_el_oido_suelta_el_modelo_y_lo_vuelve_a_cargar(self):
        o = oido.Oido(None, lambda: False, None)
        o._vad, o._modelo = None, "modelo"
        self.assertFalse(o.descansar())  # no está jugando
        o._ligero, o._usado = True, time.monotonic()
        self.assertFalse(o.descansar())  # le acaba de hablar
        o._usado -= oido.SIN_USO + 1
        self.assertTrue(o.descansar())
        self.assertTrue(o._modelo is None and o.listo())
        with mock.patch.object(oido, "Escucha", lambda *a: "otro"):
            self.assertEqual(o._con_modelo(), "otro")


class Encargos(unittest.IsolatedAsyncioTestCase):
    def test_que_paginas_puede_abrir(self):
        for url, si in {"https://www.who.int/es": True, "http://127.0.0.1:8765": False, "http://192.168.0.1/": False, "https://casa.local/x": False, "file:///C:/x": False,
                        "http://2130706433/": False, "https://www.uptodate.com/contents/x": False, "http://localhost:8765/": False, "http://[::1]/": False}.items():
            self.assertEqual(encargos.puede_abrir(url), si, url)

    def test_separa_lo_que_dice_de_lo_que_escribe(self):
        self.assertEqual(encargos.separar("RESUMEN: Hay **dos** guías.\n# Sepsis\n## Una\ntexto"), ("Hay dos guías.", "Sepsis", "# Sepsis\n## Una\ntexto"))
        self.assertEqual(encargos.separar("Listo:\n# Sepsis\nalgo"), ("", "Sepsis", "# Sepsis\nalgo"))

    def test_los_pdf_de_internet(self):
        with tempfile.TemporaryDirectory() as d:
            carpeta = Path(d) / "charla/tool-results"
            carpeta.mkdir(parents=True)
            for n in ("webfetch-12-ab.pdf", "otro.pdf", "webfetch-12-ab.txt"):
                (carpeta / n).write_bytes(b"x")
            (Path(d) / "webfetch-1-a.pdf").write_bytes(b"x")
            antes, ahora = Path(d), time.time()
            self.assertTrue(encargos.bajado(str(carpeta / "webfetch-12-ab.pdf"), antes, ahora))
            self.assertIsNone(encargos.bajado(str(carpeta / "webfetch-12-ab.pdf"), antes, ahora + 60))  # de otro día
            for malo in (carpeta / "otro.pdf", carpeta / "webfetch-12-ab.txt", Path(d) / "webfetch-1-a.pdf", carpeta / "webfetch-9-z.pdf", carpeta / "../../webfetch-1-a.pdf"):
                self.assertIsNone(encargos.bajado(str(malo), antes, 0), malo)
            self.assertIsNone(encargos.bajado(str(carpeta / "webfetch-12-ab.pdf"), None, 0))
        hojas = ["Portada", "Líquidos y lactato", "Solo lactato", "Anexos " + "x" * 39_000, "Fin " + "y" * 5_000]
        with mock.patch.object(encargos.documentos, "paginas_pdf", lambda p: (hojas, set())):
            self.assertIn("Van 4:", encargos.leer_pdf(Path("x")))
            self.assertIn("[Página 5]", encargos.leer_pdf(Path("x"), desde=5))
            busca = encargos.leer_pdf(Path("x"), "liquidos lactato")
            self.assertTrue("[Página 2]" in busca and "[Página 3]" in busca and "Portada" not in busca)
            self.assertIn("ninguna trae eso", encargos.leer_pdf(Path("x"), "dengue"))

    async def test_de_uno_en_uno_y_se_puede_cancelar(self):
        listo, sigue = [], asyncio.Event()

        async def hacer(e, cambio, cli):
            await cambio("Leyendo páginas")
            await sigue.wait()
            return "Ya.", Path("x.docx")

        async def termina(e, dice, archivo):
            listo.append((e.que, dice))
        with mock.patch.object(encargos, "hacer", hacer):
            en = encargos.Encargos(mock.AsyncMock(), termina)
            en.empezar("busca guías de sepsis")
            self.assertIn("fila", en.empezar("busca guías de dengue"))
            await asyncio.sleep(0.02)
            self.assertIn("Leyendo páginas", en.ficha())
            self.assertIn("(+1)", en.ficha())
            sigue.set()
            await asyncio.sleep(0.02)
            self.assertEqual(listo, [("busca guías de sepsis", "Ya."), ("busca guías de dengue", "Ya.")])
            sigue.clear()
            en.empezar("busca guías de asma")
            await asyncio.sleep(0.02)
            en.cancelar()
            await asyncio.sleep(0.02)
            self.assertEqual((len(listo), en.ficha()), (2, ""))
            with self.assertRaises(Rechazada):
                en.cancelar()

    async def test_lo_hace_claude_y_queda_en_word(self):
        falso = base.ClaudeFalso([("consultar_apuntes", {"consulta": "sepsis", "tema": "", "cuantos": 3})])
        self.addCleanup(falso.server_close)
        self.addCleanup(falso.shutdown)
        falso.final = "RESUMEN: Encontré la guía de 2026.\n# Guías de sepsis\n## Lo nuevo\n- Antibiótico en la primera hora.\n## Fuentes\n- Guía de prueba, 2026"
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        pasos, viejas = [], encargos.sdk.ClaudeAgentOptions

        def opciones(**k):
            return viejas(**k, env={"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{falso.server_port}", "ANTHROPIC_API_KEY": "falsa"})

        async def cambio(va):
            pasos.append(va)
        with mock.patch.object(encargos.sdk, "ClaudeAgentOptions", opciones), mock.patch.dict(h.CARPETAS, {"Documentos": Path(carpeta.name)}):
            dice, archivo = await encargos.hacer(encargos.Encargo("busca guías de sepsis y resúmelas"), cambio)
        self.assertEqual((dice, archivo.name, pasos), ("Encontré la guía de 2026.", "Guías de sepsis.docx", ["Mirando tus apuntes"]))
        with zipfile.ZipFile(archivo) as z:
            self.assertIn("primera hora", z.read("word/document.xml").decode())
        ofrecidas = {t["name"] for t in falso.pedidos[0]["tools"]}
        self.assertFalse({n for n in ofrecidas if any(x in n for x in ("ejecutar", "papelera", "whatsapp", "Bash", "Write", "Edit", "energia", "raton"))}, ofrecidas)

    async def haciendo(self, pasos, final="RESUMEN: Listo."):
        falso = base.ClaudeFalso(pasos)
        self.addCleanup(falso.server_close)
        self.addCleanup(falso.shutdown)
        falso.final = final
        viejas = encargos.sdk.ClaudeAgentOptions

        def opciones(**k):
            return viejas(**k, env={"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{falso.server_port}", "ANTHROPIC_API_KEY": "falsa"})
        e = encargos.Encargo("ordena esa carpeta")
        with mock.patch.object(encargos.sdk, "ClaudeAgentOptions", opciones):
            return e, *await encargos.hacer(e, mock.AsyncMock())

    async def test_tambien_hace_cosas_con_sus_archivos(self):
        carpeta = Path(tempfile.mkdtemp(dir=h.CASA, prefix="prueba-lena-"))
        self.addCleanup(base.shutil.rmtree, carpeta, True)
        (carpeta / "a.txt").write_text("a")
        e, dice, archivo = await self.haciendo([("mover_varios", {"archivos": [str(carpeta / "a.txt")], "carpeta": str(carpeta / "Notas")})], "RESUMEN: Moví uno.")
        self.assertEqual((e.hecho, dice, archivo), (True, "Moví uno.", None))
        self.assertTrue((carpeta / "Notas/a.txt").exists())

    async def test_lo_que_pide_permiso_no_se_hace_en_un_encargo(self):
        carpeta = Path(tempfile.mkdtemp(dir=h.CASA, prefix="prueba-lena-"))
        self.addCleanup(base.shutil.rmtree, carpeta, True)
        with self.assertRaises(Rechazada):
            await self.haciendo([("escribir_archivo", {"ruta": str(carpeta / "a.bat"), "contenido": "x"})])
        self.assertFalse((carpeta / "a.bat").exists())


class TelegramFalso(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.llegan, self.pedidos, self.n = [], [], 0
        yo = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                self.contestar(b"contenido del archivo")

            def do_POST(self):
                cuerpo = self.rfile.read(int(self.headers["content-length"]))
                orden = self.path.rsplit("/", 1)[1]
                datos = json.loads(cuerpo) if self.headers["content-type"] == "application/json" else {"crudo": cuerpo}
                if CLAVE not in self.path:
                    self.send_response(401)
                    self.end_headers()
                    return
                if orden == "getUpdates":
                    for _ in range(20):
                        if hay := [u for u in yo.llegan if u["update_id"] >= datos["offset"]]:
                            break
                        time.sleep(0.02)
                    r = hay
                else:
                    yo.pedidos.append((orden, datos))
                    r = {"username": "lena_de_prueba_bot"} if orden == "getMe" else {"file_path": "docs/x"} if orden == "getFile" else True
                self.contestar(json.dumps({"ok": True, "result": r}).encode())

            def contestar(self, datos):
                self.send_response(200)
                self.send_header("content-length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *_):
                pass
        super().__init__(("127.0.0.1", 0), Manejador)
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def manda(self, texto="", quien=SUYO, **mas):
        self.n += 1
        self.llegan.append({"update_id": self.n, "message": {"from": {"id": quien}, "chat": {"id": quien, "type": "private"}, "date": time.time(), "text": texto, **mas}})

    def toca(self, dato, quien=SUYO):
        self.n += 1
        self.llegan.append({"update_id": self.n, "callback_query": {"id": "c", "from": {"id": quien}, "data": dato, "message": {"message_id": 5}}})

    def escritos(self):
        return [d["text"] for o, d in list(self.pedidos) if o == "sendMessage"]


def espera(que, segundos=5):
    limite = time.monotonic() + segundos
    while not (r := que()) and time.monotonic() < limite:
        time.sleep(0.02)
    return r


class Telegram(unittest.TestCase):
    def setUp(self):
        self.falso = TelegramFalso()
        self.addCleanup(self.falso.server_close)
        self.addCleanup(self.falso.shutdown)
        p = mock.patch.object(telegrama, "API", f"http://127.0.0.1:{self.falso.server_port}")
        p.start()
        self.addCleanup(p.stop)
        self.llego, self.permisos = [], []
        self.t = telegrama.Telegrama(lambda *a: self.llego.append(a), lambda *a: self.permisos.append(a), lambda: None)
        self.addCleanup(self.t.desconectar)
        self.t.conectar(CLAVE)

    def vincular(self):
        self.falso.manda(self.t.codigo)
        self.assertTrue(espera(self.t.lista))
        self.assertTrue(espera(self.falso.escritos))

    def test_la_clave_queda_cifrada_y_no_sale_en_los_errores(self):
        self.assertNotIn(CLAVE.encode(), telegrama.CLAVE.read_bytes())
        self.assertNotIn(CLAVE, json.dumps(self.t.para_ajustes()) + telegrama.ESTADO.read_text(encoding="utf-8"))
        with mock.patch.object(telegrama, "API", "http://127.0.0.1:9"), self.assertRaises(OSError) as e:
            self.t.pedir("getMe")
        self.assertNotIn(CLAVE, str(e.exception))
        self.assertIsNone(e.exception.__cause__)
        with self.assertRaises(Rechazada):
            self.t.conectar("987654321:" + "b" * 35)
        self.assertEqual(self.t.para_ajustes()["bot"], "lena_de_prueba_bot")  # la que servía sigue

    def test_solo_le_hace_caso_a_quien_puso_el_codigo(self):
        self.falso.manda("apaga el PC", OTRO)
        self.falso.manda("000000" if self.t.codigo != "000000" else "111111", OTRO)
        time.sleep(0.2)
        self.assertFalse(self.t.lista())
        self.vincular()
        self.falso.manda("apaga el PC", OTRO)
        self.falso.manda("¿qué tengo mañana?")
        self.assertTrue(espera(lambda: self.llego))
        self.assertEqual(self.llego, [("¿qué tengo mañana?", None, None)])
        self.assertTrue(all(d["chat_id"] == SUYO for o, d in self.falso.pedidos if o == "sendMessage"))
        self.assertEqual(self.t.para_ajustes()["codigo"], "")

    def test_no_se_puede_adivinar_el_codigo(self):
        bueno = self.t.codigo
        for _ in range(telegrama.INTENTOS):
            self.t._vincular(OTRO, "1" if bueno == "000001" else "000001")
        self.t._vincular(OTRO, bueno)
        self.assertFalse(self.t.lista())
        self.assertNotEqual(self.t.codigo, "")

    def test_lo_viejo_no_se_hace(self):
        self.vincular()
        self.falso.manda("apaga el PC", date=time.time() - 3600)
        self.assertTrue(espera(lambda: len(self.falso.escritos()) > 1))
        self.assertIn("no lo hice", self.falso.escritos()[-1])
        self.assertEqual(self.llego, [])

    def test_archivos_y_permisos(self):
        self.vincular()
        self.falso.manda(document={"file_id": "a", "file_name": "guía.pdf", "file_size": 10})
        self.assertTrue(espera(lambda: self.llego))
        self.assertEqual(self.llego[0], ("", None, ("guía.pdf", b"contenido del archivo")))
        id_ = "a" * 32
        self.falso.toca(f"si:{id_}", OTRO)
        self.falso.toca(f"no:{id_}")
        self.assertTrue(espera(lambda: self.permisos))
        self.assertEqual(self.permisos, [(id_, False)])
        with tempfile.TemporaryDirectory() as c:
            (p := Path(c) / "apuntes.pdf").write_bytes(b"hola")
            self.assertIn("apuntes.pdf", self.t.mandar([p]))
        self.assertIn(b"hola", next(d["crudo"] for o, d in self.falso.pedidos if o == "sendDocument"))

    def test_una_nota_de_voz(self):
        import av
        import io
        salida = io.BytesIO()
        with av.open(salida, "w", format="ogg") as c:
            pista = c.add_stream("libopus", rate=48_000, layout="mono")
            onda = (np.sin(np.arange(48_000) * 0.05) * 9000).astype(np.int16)
            for i in range(0, 48_000, 960):
                cuadro = av.AudioFrame.from_ndarray(onda[None, i:i + 960], format="s16", layout="mono")
                cuadro.sample_rate, cuadro.pts = 48_000, i
                c.mux(pista.encode(cuadro))
            c.mux(pista.encode(None))
        audio = telegrama.oir(salida.getvalue())
        self.assertEqual(audio.dtype, np.float32)
        self.assertAlmostEqual(len(audio) / 16_000, 1, delta=0.1)
        with self.assertRaises(Rechazada):
            telegrama.oir(b"esto no es audio")


class EnElServidor(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for a in (reglas.ARCHIVO, tiempos.ARCHIVO, fallos.ARCHIVO):
            a.unlink(missing_ok=True)
        self.a = servidor.Asistente({"microfono": False})
        self.a.ciclo = asyncio.get_running_loop()
        self.a.avisador.en_silencio = lambda _: False  # a la hora que se pruebe
        self.salio, self.lejos = [], []

        async def enviar(m):
            self.salio.append(m)
        self.a.enviar = enviar
        self.a.telegrama.escribir = lambda texto, botones=(): self.lejos.append((texto, list(botones)))
        self.a.telegrama.pensando = lambda: None
        self.a.voz.encolar = lambda texto, *a, **k: self.salio.append({"tipo": "dijo", "texto": texto})
        self.a._esperar_hueco = mock.AsyncMock(return_value={"en_llamada": False, "presentando": False})

    def dichas(self):
        return [m["texto"] for m in self.salio if m["tipo"] == "dijo"]

    async def test_lo_del_celular_se_contesta_alla_y_no_suena_aqui(self):
        async def responder(texto, **k):
            self.assertEqual((texto, k), ("pausa la música", {"suya": True, "remoto": True}))
            self.a.charla.cortada = False
            await self.a._de_la_charla({"tipo": "permiso", "id": "a" * 32, "titulo": "Apagar", "motivo": "", "detalle": ""})
            await self.a._de_la_charla({"tipo": "texto", "texto": "Pausé la música."})
        self.a.charla.responder = responder
        await self.a._atender_de_lejos("pausa la música")
        self.assertEqual(self.lejos, [("¿Lo hago?\nApagar", [("Sí", "si:" + "a" * 32), ("No", "no:" + "a" * 32)]), ("Pausé la música.", [])])
        self.assertEqual((self.dichas(), [m["tipo"] for m in self.salio], self.a.remota), ([], ["permiso"], None))

    async def test_una_nota_de_voz_y_un_archivo_del_celular(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.addCleanup(en_mano.tomar, [], "")
        self.a.oido.listo, self.a.oido.pasar_a_texto = lambda: True, lambda audio: "Lena, abre mis apuntes"
        with mock.patch.object(telegrama, "oir", lambda b: b), mock.patch.dict(h.CARPETAS, {"Descargas": Path(carpeta.name)}):
            await asyncio.to_thread(self.a._al_llegar, "", b"nota", None)
            await asyncio.to_thread(self.a._al_llegar, "", None, ("..\\..\\foto?.jpg", b"x"))
        await asyncio.sleep(0)
        self.assertEqual(self.a.pedidos.get_nowait().texto, "abre mis apuntes")
        self.assertTrue(self.a.pedidos.empty())
        self.assertEqual([p.name for p in Path(carpeta.name).iterdir()], ["foto_.jpg"])
        self.assertIn("¿Qué hago con él?", self.lejos[-1][0])

    async def test_hablarle_no_borra_lo_que_mando_del_celular(self):
        self.a.pedidos.put_nowait(servidor.DeLejos("x"))
        self.a.pedidos.put_nowait(("otra cosa",))
        await self.a.interrumpir()
        self.assertEqual((self.a.pedidos.qsize(), self.a.pedidos.get_nowait()), (1, servidor.DeLejos("x")))

    async def test_cumplir_una_orden_y_recordar_otra(self):
        r = {"evento": "terminar_juego", "cual": "", "que": "estudia sepsis", "siempre": False, "repetir": [], "proxima": "", "tarde": False}
        await self.a._cumplir(r | {"tipo": "recordar"})
        self.assertEqual(self.dichas(), ["Me pediste recordarte esto: estudia sepsis."])
        await self.a._cumplir(r | {"tipo": "hacer", "que": "pon música"})
        self.assertEqual(self.a.pedidos.get_nowait(), servidor.Pendiente("cuando salgas del juego", "pon música"))
        await self.a._cumplir(r | {"tipo": "hacer", "evento": "hora", "proxima": "2026-12-27T07:00:00", "tarde": True})
        self.assertIn("no estaba prendido", self.dichas()[-1])
        self.assertTrue(self.a.pedidos.empty())

    async def test_cuando_termina_un_encargo(self):
        e, archivo = encargos.Encargo("busca guías de sepsis"), Path("C:/x/Guías de sepsis.docx")
        await self.a._contar_encargo(e, "Hay una de 2026.", archivo)
        self.assertEqual(self.dichas(), ["Terminé lo que me encargaste. Hay una de 2026. Di «ábrelo» y te lo muestro."])
        self.assertNotIn("Hay una de 2026", " ".join(self.a.charla.hecho))  # eso lo escribió internet: a la charla no entra solo
        mandados = []
        self.a.telegrama.lista, self.a.telegrama.mandar = lambda: True, lambda r: mandados.append(r)
        await self.a._contar_encargo(encargos.Encargo("busca guías de sepsis", True), "Hay una de 2026.", archivo)
        self.assertEqual((len(self.dichas()), mandados, len(self.lejos)), (1, [[archivo]], 1))

    async def test_dejame_ver_solo_si_tarda_y_no_ha_dicho_nada(self):
        self.a.ocupada = True
        with mock.patch.object(servidor, "DEMORA", 0.05):
            self.a.hablaron, self.a.dijo, self.a.espera_algo = time.monotonic(), "", False
            for _ in range(2):
                await self.a._de_la_charla({"tipo": "accion", "nombre": "buscar_web", "estado": "hecha"})
            await asyncio.sleep(0.12)
            self.assertEqual(self.dichas(), ["Déjame ver."])
            self.a.espera_algo = False
            await self.a._de_la_charla({"tipo": "accion", "nombre": "consultar_medicina", "estado": "en_curso"})
            self.a.dijo = "La sepsis es"
            await asyncio.sleep(0.12)
            self.assertEqual(len(self.dichas()), 1)

    async def test_ajustes(self):
        with mock.patch.object(servidor.AJUSTES.__class__, "write_text"):
            await self.a.recibir({"tipo": "ajustes", "fallos": False})
        self.assertFalse(fallos.activo)
        await self.a.mostrar_cuentas()
        self.assertEqual(self.salio[-1], {"tipo": "cuentas", "fallos": 0, "tarda": {}})
        await self.a.recibir({"tipo": "telegram", "orden": "conectar", "clave": "no es una clave"})
        estado = [m for m in self.salio if m["tipo"] == "estado"][-1]["telegram"]
        self.assertFalse(estado["conectado"])
        self.assertIn("BotFather", estado["fallo"])
        fallos.activo = True


if __name__ == "__main__":
    unittest.main()
