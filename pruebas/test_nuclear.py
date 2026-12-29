"""Pruebas de la música en Nuclear, con uno de mentira. No suena nada ni sale nada del PC."""

import importlib.util
import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import pruebas.test_asistente  # noqa: F401  (deja todos los datos en una carpeta aparte)
import canciones
import catalogo
import gustos
import herramientas as h
import nuclear
from comun import Rechazada
from nuclear import NUCLEAR, pista

NODE = shutil.which("node") or next((str(x) for x in Path.home().glob(".lena/programas/Node/node.exe")), None)

def p(id_: str, titulo: str = "", quien: str = "Feid") -> dict:
    return pista(id_, titulo or id_, [quien])


class Falso:
    """La cola y las listas de Nuclear, como contesta su puerta."""

    def __init__(self):
        self.items, self.va, self.estado, self.repite, self.listas, self.n, self.malas = [], 0, "stopped", "off", {}, 0, set()
        self.lentas, self.asi, self.segundo = set(), None, 9  # `asi`: el orden con el aleatorio puesto

    def _nuevos(self, tracks):
        self.n += len(tracks)
        como = lambda id_: "error" if id_ in self.malas else "loading" if id_ in self.lentas else "success"
        return [{"id": f"i{self.n - len(tracks) + k}", "track": t, "status": como(t["source"]["id"])} for k, t in enumerate(tracks)]

    def __call__(self, _herramienta, _segundos=15, *, method, params):
        r = getattr(self, method.replace(".", "_"))(**params)
        return json.dumps(r) if r is not None else ""

    def Queue_clearQueue(self): self.items, self.va, self.estado = [], 0, "stopped"
    def Queue_addToQueue(self, tracks): self.items += self._nuevos(tracks)

    def Queue_addAt(self, tracks, index):
        self.va += len(tracks) * (index <= self.va and bool(self.items))
        self.items[index:index] = self._nuevos(tracks)

    def Queue_removeByIds(self, ids):
        self.va -= sum(i["id"] in ids for i in self.items[:self.va])
        self.items = [i for i in self.items if i["id"] not in ids]

    def Queue_addNext(self, tracks): self.Queue_addAt(tracks, self.va + 1)
    def Queue_goToId(self, id): self.va = [i["id"] for i in self.items].index(id)
    def Queue_getQueue(self): return {"items": self.items, "currentIndex": self.va} | ({"playOrder": {"itemIds": self.asi, "currentIndex": self.asi.index(self.items[self.va]["id"])}} if self.asi else {})
    def Queue_getCurrentItem(self): return self.items[self.va] if self.items else None
    def Queue_goToIndex(self, index): self.va = index
    def Queue_goToNext(self): self.va = min(self.va + 1, len(self.items) - 1)
    def Queue_goToPrevious(self): self.va = max(self.va - 1, 0)
    def Playback_setShuffleEnabled(self, enabled): pass
    def Playback_setRepeatMode(self, mode): self.repite = mode
    def Playback_getRepeatMode(self): return self.repite
    def Playback_play(self): self.estado = "playing" if self.items and self.items[self.va]["status"] == "success" else "stopped"
    def Playback_pause(self): self.estado = "paused"
    def Playback_seekTo(self, seconds): self.segundo = seconds
    def Playback_getState(self): return {"status": self.estado, "seek": self.segundo, "duration": 200}
    def Playlists_getIndex(self): return [{"id": k, "name": k} for k in self.listas]
    def Playlists_createPlaylist(self, name): self.listas[name] = []; return name
    def Playlists_getPlaylist(self, id): return {"items": self.listas[id]}
    def Playlists_addTracks(self, playlistId, tracks): self.listas[playlistId] += self._nuevos(tracks)
    def Playlists_removeTracks(self, playlistId, itemIds): self.listas[playlistId] = [i for i in self.listas[playlistId] if i["id"] not in itemIds]


class ConNuclear(unittest.TestCase):
    def setUp(self):
        self.falso, self.parecidas = Falso(), []
        NUCLEAR.__init__()
        NUCLEAR.parecidas = lambda de: self.parecidas
        self.anuncio = NUCLEAR._anuncio = mock.Mock(**{"quitar.return_value": None, "tiene.return_value": True})  # que no salga en tu panel de volumen
        self.addCleanup(NUCLEAR.__init__)
        self.addCleanup(lambda: setattr(NUCLEAR, "parecidas", catalogo.parecidas))

        def abrir(*_, **__):
            NUCLEAR._puerta = "abierta"
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        for donde, que, con in ((NUCLEAR, "preguntar", self.falso), (NUCLEAR, "abrir", abrir), (NUCLEAR, "_oir_teclas", mock.Mock()), (NUCLEAR, "_escondidos", lambda: [1]),
                                (NUCLEAR, "abierto", lambda: True), (nuclear, "se_puede", lambda: True), (h, "_multimedia", mock.Mock(return_value=False)),
                                (catalogo, "LISTAS", Path(carpeta.name) / "mis_listas.json")):
            parche = mock.patch.object(donde, que, con)
            parche.start()
            self.addCleanup(parche.stop)
        self.addCleanup(self.terminar)

    def terminar(self):
        """Que lo que dejó andando no le toque nada a la prueba siguiente."""
        NUCLEAR._puerta, NUCLEAR._oculto = "", False
        NUCLEAR._novedad.set()
        for hilo in threading.enumerate():
            if hilo.name in ("la cola", "lo que suena"):
                hilo.join(5)

    def ids(self) -> list[str]:
        return [i["track"]["source"]["id"] for i in self.falso.items]

    def poner(self, *ids):
        """Sin el hilo que alarga la cola: cada prueba lo llama cuando toca."""
        with mock.patch.object(NUCLEAR, "cuidar"):
            NUCLEAR.poner([p(i) for i in ids])
            time.sleep(0.05)

    def esperar(self, listo):
        limite = time.monotonic() + 3
        while not listo() and time.monotonic() < limite:
            time.sleep(0.01)
        self.assertTrue(listo())


class LaCola(ConNuclear):
    def test_sigue_con_parecidas_cuando_se_va_a_acabar(self):
        self.poner("a")
        self.parecidas = [p("a"), p("b"), p("c")]
        NUCLEAR.cuidar()
        self.assertEqual(self.ids(), ["a", "b", "c"])  # sin repetir la que suena
        self.parecidas = [p("d")]
        NUCLEAR.cuidar()
        self.assertEqual(self.ids(), ["a", "b", "c"])  # ya la miró
        self.poner("a")
        self.falso.repite = "one"
        NUCLEAR.cuidar()
        self.assertEqual(self.ids(), ["a"])  # la está repitiendo: no hace falta

    def test_si_no_encuentra_parecidas_no_insiste_cada_rato(self):
        self.poner("a")
        NUCLEAR.parecidas = mock.Mock(side_effect=Rechazada("sin internet"))
        NUCLEAR.cuidar()
        NUCLEAR.cuidar()
        self.assertEqual(NUCLEAR.parecidas.call_count, 1)
        NUCLEAR._otra_vez = 0
        NUCLEAR.cuidar()
        self.assertEqual(NUCLEAR.parecidas.call_count, 2)

    def test_lo_que_pide_va_antes_que_lo_que_agrego_ella(self):
        self.poner("a")
        self.parecidas = [p("x"), p("y")]
        NUCLEAR.cuidar()
        buscar = lambda q, la_que_sea: (canciones.Cancion(q, "Feid", q), True)
        with mock.patch.object(canciones, "buscar", buscar):
            self.assertIn("En la cola: «luna», de Feid", h.cola_de_musica("agregar", ["luna"]))
            h.cola_de_musica("agregar", ["sol"])
            h.cola_de_musica("poner_a_continuacion", ["ya"])
        self.assertEqual(self.ids(), ["a", "ya", "luna", "sol", "x", "y"])
        h.deshacer()
        self.assertEqual(self.ids(), ["a", "luna", "sol", "x", "y"])
        self.assertIn("1. «luna», de Feid", h.cola_de_musica("ver", []))
        h.cola_de_musica("quitar", ["2", "luna"])
        self.assertEqual(self.ids(), ["a", "x", "y"])
        h.cola_de_musica("saltar_a", ["y"])
        self.assertEqual(self.falso.va, 2)
        for mala in (["7"], ["nada que ver"]):
            with self.assertRaises(Rechazada):
                h.cola_de_musica("quitar", mala)

    def test_la_que_no_suena_se_salta(self):
        self.falso.malas = {"b"}
        self.poner("a", "b", "c", "d", "e")
        self.falso.va, self.falso.estado = 1, "stopped"
        with self.assertLogs(level="WARNING"):
            NUCLEAR.cuidar()
        self.assertEqual((self.falso.va, self.falso.estado), (2, "playing"))

    def test_si_fallan_varias_seguidas_descansa_y_no_se_come_la_cola(self):
        self.poner("a", *"bcdefghi")
        self.falso.items[1:] = [i | {"status": "error"} for i in self.falso.items[1:]]
        self.falso.va, self.falso.estado = 1, "stopped"
        with self.assertLogs(level="WARNING"):
            for _ in range(8):
                NUCLEAR.cuidar()
        self.assertEqual(self.falso.va, 1 + nuclear.OTRAS)

    def test_la_que_nunca_termina_de_cargar_se_salta(self):
        self.poner(*"abcde")
        self.falso.items[1]["status"], self.falso.va, self.falso.estado = "loading", 1, "stopped"
        NUCLEAR.cuidar()
        self.assertEqual(self.falso.va, 1)  # apenas empezó
        NUCLEAR._carga = "b", NUCLEAR._carga[1] - nuclear.CARGANDO - 1
        with self.assertLogs(level="WARNING"):
            NUCLEAR.cuidar()
        self.assertEqual((self.falso.va, self.falso.estado), (2, "playing"))

    def test_con_el_aleatorio_mira_lo_que_de_verdad_sigue(self):
        self.poner(*"abcd")
        self.falso.asi, self.falso.va = ["i3", "i2", "i0", "i1"], 0  # va por la «a», que en ese orden es la tercera: solo sigue la «b»
        self.assertEqual([i["track"]["title"] for i in NUCLEAR.orden()[0]], ["d", "c", "a", "b"])
        dice = h.cola_de_musica("ver", [])
        self.assertIn("Siguen 1:\n1. «b»", dice)
        self.parecidas = [p("z")]
        self.falso.asi = None
        self.falso.va = 3
        h.controlar_sonido("siguiente")  # en la última, primero le busca parecidas
        self.assertEqual((self.ids()[-1], self.falso.va), ("z", 4))

    def test_sin_cola_dice_como_poner_una_lista_revuelta(self):
        for accion in ("ver", "revolver"):
            with self.assertRaisesRegex(Rechazada, "No hay una cola.*poner_musica"):
                h.cola_de_musica(accion, [])


class ElControl(ConNuclear):
    PRIDE = canciones.Cancion("PRIDE.", "Kendrick Lamar", "abc")

    def test_si_falla_lo_dice_y_nunca_abre_youtube_music(self):
        self.falso.malas = {"abc"}
        with mock.patch.object(canciones, "buscar", return_value=(self.PRIDE, True)), mock.patch.object(h.TOCADISCOS, "poner") as poner, self.assertLogs(level="WARNING"):
            with self.assertRaisesRegex(Rechazada, "No puse otra"):
                h.poner_musica("pride")
            poner.assert_not_called()
            self.assertEqual(self.falso.items, [])
            self.falso.malas = set()
            self.assertEqual(h.poner_musica("pride"), "Está sonando «PRIDE.», de Kendrick Lamar.")  # y la próxima lo intenta de una
        with mock.patch.object(canciones, "buscar", return_value=(self.PRIDE, True)), mock.patch.object(nuclear, "se_puede", lambda: False), \
                mock.patch.object(h.TOCADISCOS, "poner") as poner, mock.patch.object(h.TOCADISCOS, "esperar", return_value=True):
            h.poner_musica("pride")
        self.assertIn("v=abc", poner.call_args.args[0])  # en un PC sin Nuclear, sí

    def test_si_se_demora_no_la_quita_y_suena_sola(self):
        self.falso.lentas = {"abc"}
        with mock.patch.object(canciones, "buscar", return_value=(self.PRIDE, True)), mock.patch.object(nuclear, "SONANDO", 0.3), mock.patch.object(h.TOCADISCOS, "poner") as poner:
            self.assertIn("suena sola en un momento", h.poner_musica("pride"))
        poner.assert_not_called()
        self.assertEqual(self.ids(), ["abc"])

    def test_de_una_lista_prueba_la_que_sigue(self):
        self.falso.malas = {"a", "b"}
        with self.assertLogs(level="WARNING"):
            self.assertTrue(NUCLEAR.poner([p(x) for x in "abcde"]))
        self.assertEqual((self.falso.va, self.falso.estado), (2, "playing"))

    def test_si_lo_abrio_otro_lo_encuentra_y_lo_cuida(self):
        """Como cuando Lena lo maneja con usar_programa: antes no salía en el widget ni saltaba la que fallaba."""
        self.falso.Queue_addToQueue([p(x) for x in "abcd"])
        self.falso.Playback_play()
        self.assertEqual(NUCLEAR._puerta, "")

        def tocar():
            NUCLEAR._puerta = "abierta"
            return True
        with mock.patch.object(NUCLEAR, "_tocar_la_puerta", side_effect=tocar):
            NUCLEAR.cuidar()
        self.esperar(lambda: self.anuncio.con_foto.called)
        self.assertTrue(NUCLEAR.ultimo)
        NUCLEAR._puerta = ""
        self.assertEqual(h.controlar_sonido("siguiente"), "Hecho.")
        self.assertEqual(self.falso.va, 1)

    def test_si_pidio_una_sola_y_no_se_puede_lo_dice_y_no_pone_otra(self):
        self.parecidas = [p("x"), p("y")]
        self.falso.lentas.add("a")
        with mock.patch.object(nuclear, "SONANDO", 0.3), mock.patch.object(NUCLEAR, "al_fallar") as fallar:
            self.assertFalse(NUCLEAR.poner([p("a")]))
            self.falso.items[0]["status"] = "error"
            self.esperar(lambda: NUCLEAR.cuidar() or fallar.called)  # al ponerla ya quedó una pendiente de la cola
        self.assertIn("«a»", fallar.call_args.args[0])
        self.assertEqual((self.falso.items, NUCLEAR.ultimo), ([], False))

    def test_le_dice_a_nuclear_cuanto_dura_si_ya_se_sabe(self):
        catalogo.escribir_json(catalogo.LISTAS, {"fecha": "", "listas": [{"nombre": "Gym", "id": "", "temas": [["a", "a", ["Feid"], 200, ""]], "pasados": []}]})
        with mock.patch.dict(catalogo._duran, {"b": 180}, clear=True), mock.patch.object(NUCLEAR, "completar", catalogo.completar), \
                mock.patch("canciones.duraciones", return_value={"c": 90}):
            NUCLEAR.poner([p(x) for x in "abcd"])
        self.assertEqual([i["track"].get("durationMs") for i in self.falso.items], [200000, 180000, 90000, None])

    @unittest.skipUnless(NODE, "falta Node")
    def test_si_youtube_no_la_da_solo_sirve_la_misma_grabacion(self):
        r = subprocess.run([NODE, str(Path(__file__).with_name("complemento.js"))], capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:])

    def test_al_abrir_lena_sigue_con_lo_que_quedo_sonando(self):
        def tocar():
            NUCLEAR._puerta = "abierta"
            return True

        def cerrar():
            self.falso.Queue_clearQueue()
            NUCLEAR._puerta = ""
        with mock.patch.object(NUCLEAR, "_tocar_la_puerta", side_effect=tocar), mock.patch.object(NUCLEAR, "cerrar", side_effect=cerrar) as cerro:
            self.falso.Queue_addToQueue([p(x) for x in "abcd"])
            self.falso.va, self.falso.segundo = 2, 77
            self.falso.Playback_play()
            NUCLEAR.retomar()
            self.assertEqual((cerro.call_count, len(self.falso.items), self.falso.va, self.falso.segundo, self.falso.estado), (1, 4, 2, 77, "playing"))
            self.assertTrue(NUCLEAR.ultimo)
            self.falso.Playback_pause()  # en pausa no arranca sola
            NUCLEAR.retomar()
            self.assertEqual((cerro.call_count, self.falso.items), (2, []))

    def test_al_seguir_usa_la_cola_que_guardo_nuclear(self):
        """Meter las canciones otra vez le borra el sonido que YouTube ya le había dado, y si en ese momento las niega se queda callado."""
        def tocar():
            NUCLEAR._puerta = "abierta"
            return True
        with mock.patch.object(NUCLEAR, "_tocar_la_puerta", side_effect=tocar), mock.patch.object(NUCLEAR, "cerrar"), mock.patch.object(NUCLEAR, "poner") as poner:
            self.falso.Queue_addToQueue([p(x) for x in "abcdef"])
            self.falso.va, self.falso.segundo = 1, 77
            self.falso.Playback_play()
            NUCLEAR.retomar()
        poner.assert_not_called()
        self.assertEqual((self.falso.va, self.falso.segundo, self.falso.estado), (1, 77, "playing"))

    def test_si_youtube_niega_varias_de_una_lista_no_se_pierde(self):
        self.falso.malas = set("abcdef")
        with self.assertLogs(level="WARNING"), mock.patch.object(NUCLEAR, "cuidar"):
            self.assertFalse(NUCLEAR.poner([p(x) for x in "abcdefgh"]))
        self.assertEqual((len(self.falso.items), self.falso.va, NUCLEAR.ultimo, NUCLEAR.descansa()), (8, nuclear.OTRAS, True, True))
        NUCLEAR.cuidar()
        self.assertEqual(self.falso.va, nuclear.OTRAS)  # descansando
        for espera in nuclear.DESCANSOS[1:] + nuclear.DESCANSOS[-1:]:  # cada vez espera más, con una sola, y su lista no se gasta
            NUCLEAR._no_antes = 0
            with self.assertLogs(level="WARNING"):
                NUCLEAR.cuidar()
                self.assertEqual((self.falso.va, self.ids()), (0, list("abcdefgh")))
                NUCLEAR.cuidar()
            self.assertAlmostEqual(NUCLEAR._no_antes - time.monotonic(), espera, delta=2)
        NUCLEAR._no_antes, self.falso.malas = 0, set()
        NUCLEAR.cuidar()
        NUCLEAR.cuidar()
        self.assertEqual((self.falso.va, self.falso.estado, NUCLEAR.descansa(), NUCLEAR._descansos, self.ids()), (0, "playing", False, 0, list("abcdefgh")))

    def test_si_youtube_niega_siguen_las_que_tiene_en_archivo(self):
        NUCLEAR.en_archivo = lambda t: t["source"]["id"] in "cf"
        self.falso.malas = set("abdeg")
        with self.assertLogs(level="WARNING"), mock.patch.object(NUCLEAR, "cuidar"):
            self.assertTrue(NUCLEAR.poner([p(x) for x in "abcdefg"]))
        self.assertEqual((self.ids(), self.falso.va, self.falso.estado), (list("cabdefg"), 0, "playing"))  # la que falló queda enseguida
        with self.assertLogs(level="WARNING"):
            self.falso.Queue_goToNext()
            NUCLEAR.cuidar()
            self.assertEqual((self.ids(), self.falso.va, self.falso.estado), (list("cafbdeg"), 2, "playing"))  # a esa no se le insiste más
            self.falso.Queue_goToNext()
            for _ in range(4):
                NUCLEAR.cuidar()
        self.assertTrue(NUCLEAR.descansa())
        self.assertEqual(sorted(self.ids()), list("abcdefg"))

    def test_si_la_lista_se_queda_callada_lo_cuenta_una_vez(self):
        self.poner("a", *"bcdefghi")
        self.falso.items[1:] = [i | {"status": "error"} for i in self.falso.items[1:]]
        self.falso.va, self.falso.estado = 1, "stopped"
        with self.assertLogs(level="WARNING"), mock.patch.object(NUCLEAR, "al_fallar") as fallar:
            for _ in range(10):
                NUCLEAR.cuidar()
                NUCLEAR._no_antes = 0
            self.esperar(lambda: fallar.called)
        fallar.assert_called_once_with("")

    def test_pausa_y_pasa_la_suya_y_no_la_de_otro(self):
        self.poner("a", "b", "c", "d")
        h.controlar_sonido("siguiente")
        self.assertEqual(self.falso.va, 1)
        h.controlar_sonido("pausar")
        self.assertEqual(self.falso.estado, "paused")
        h._multimedia.assert_not_called()
        h._multimedia.return_value = True
        h.controlar_sonido("pausar")  # la suya ya está en pausa: es para lo otro que suena
        h._multimedia.assert_called_once_with("pausar")
        h.controlar_sonido("reanudar")  # y «sigue» también
        self.assertEqual((h._multimedia.call_args.args[0], self.falso.estado), ("reanudar", "paused"))

    def test_se_cierra_por_callado_y_sigue_por_donde_iba(self):
        self.poner("a", "b", "c", "d")
        self.falso.va = 2
        h.controlar_sonido("pausar")
        NUCLEAR.callado -= nuclear.QUIETO + 1

        def cerrar():
            NUCLEAR._puerta, self.falso.items, self.falso.estado = "", [], "stopped"
        with mock.patch.object(NUCLEAR, "cerrar", side_effect=cerrar) as cerro:
            NUCLEAR.cuidar()
            cerro.assert_called_once()
        with mock.patch.object(NUCLEAR, "cuidar"):
            h.controlar_sonido("reanudar")
        self.assertEqual((self.ids(), self.falso.va, self.falso.estado, self.falso.segundo), (["a", "b", "c", "d"], 2, "playing", 9))

    def test_de_una_cola_larga_guarda_lo_que_falta(self):
        self.poner(*(f"c{n}" for n in range(180)))
        self.falso.va = 150
        va = NUCLEAR._como_va()
        self.assertEqual((va["va"], va["temas"][va["va"]]["title"], len(va["temas"])), (20, "c150", 50))

    def test_le_dice_a_windows_que_suena(self):
        NUCLEAR._oculto = True
        self.poner("a", "b")
        dijo = self.anuncio.con_foto
        self.esperar(lambda: dijo.called)
        dijo.assert_called_once_with("https://i.ytimg.com/vi/a/hqdefault.jpg", "a", "Feid", True, 9, 200, NUCLEAR._novedad.set)
        NUCLEAR.ultimo = False
        NUCLEAR._del_anuncio("pausar")  # como si oprimiera el botón del widget
        self.esperar(lambda: dijo.call_count == 2)
        self.assertEqual((self.falso.estado, dijo.call_args.args[3]), ("paused", False))
        NUCLEAR._del_anuncio("reanudar")
        NUCLEAR._del_anuncio("siguiente")
        self.esperar(lambda: dijo.call_args.args[1] == "b")
        NUCLEAR._mover(42)
        self.assertEqual(self.falso.segundo, 42)
        self.anuncio.quitar.assert_not_called()
        NUCLEAR._oculto = False
        NUCLEAR._novedad.set()
        self.esperar(lambda: self.anuncio.quitar.called)

    def test_al_pasar_de_cancion_el_widget_no_se_pausa_ni_se_borra(self):
        NUCLEAR._oculto = True
        self.poner("a", "b")
        dijo = self.anuncio.con_foto
        self.esperar(lambda: dijo.called)
        self.falso.items[1]["status"], self.falso.items[1]["track"]["durationMs"] = "loading", 95000
        h.controlar_sonido("siguiente")
        self.falso.estado = "stopped"
        self.esperar(lambda: dijo.call_args.args[1] == "b")
        self.assertEqual(dijo.call_args.args[3:6], (True, 0, 95))  # ya va en la nueva, desde cero, y con lo que dura ella y no la anterior
        contesta, NUCLEAR.preguntar = NUCLEAR.preguntar, mock.Mock(side_effect=Rechazada("ocupado"))
        NUCLEAR._novedad.set()
        self.esperar(lambda: NUCLEAR.preguntar.called)
        NUCLEAR.preguntar = contesta
        NUCLEAR._novedad.set()
        time.sleep(0.05)
        self.anuncio.quitar.assert_not_called()  # por una vez que no conteste no se quita

    def test_si_esta_a_la_vista_se_anuncia_solo(self):
        self.poner("a")
        time.sleep(0.05)
        self.anuncio.con_foto.assert_not_called()

    def test_sabe_que_suena(self):
        self.assertIsNone(NUCLEAR.leer())
        NUCLEAR.poner([p("a", "Luna")])
        self.assertEqual(json.loads(h.mi_musica("sonando")), {"titulo": "Luna", "artista": "Feid"})
        self.assertIn("«Luna», de Feid", h.reconocer_cancion())
        self.assertEqual(NUCLEAR.leer()["duracion"], 200)


class SusListas(ConNuclear):
    TEMA = {"videoId": "v1", "title": "Luna", "artists": [{"name": "Feid"}], "length": "3:35",
            "thumbnail": [{"url": "https://ancha", "width": 400, "height": 225}, {"url": "https://cuadrada", "width": 60, "height": 60}]}

    def setUp(self):
        super().setUp()
        self.y = mock.MagicMock()
        self.y.get_liked_songs.return_value = {"tracks": [self.TEMA, {"title": "sin video"}]}
        self.y.get_library_playlists.return_value = [{"title": "Estudio 📚", "playlistId": "PL1"}]
        self.y.get_playlist.return_value = {"tracks": [{**self.TEMA, "videoId": f"e{n}"} for n in range(3)]}
        self.y.rate_song = mock.Mock()
        for que, con in (("_con_cuenta", lambda: self.y), ("conectada", lambda: True)):
            parche = mock.patch.object(catalogo, que, con)
            parche.start()
            self.addCleanup(parche.stop)
        with mock.patch.object(catalogo.time, "sleep"):
            catalogo.copiar_listas()

    def en_nuclear(self, lista):
        return [i["track"]["source"]["id"] for i in self.falso.listas[lista]]

    def test_la_cancion_llega_completa(self):
        t = catalogo.como_pista(self.TEMA)
        self.assertEqual((t["durationMs"], t["artwork"]["items"][0]["url"], t["source"]["id"]), (215000, "https://cuadrada", "v1"))
        self.assertEqual(catalogo.pista(*catalogo._resumida(t)), t)

    def test_suenan_de_la_copia_sin_pedirle_nada_a_la_cuenta(self):
        with mock.patch.object(catalogo, "_con_cuenta", side_effect=AssertionError):
            self.assertEqual(catalogo.lo_que_pide("", "mis_me_gusta")[:3], ("https://music.youtube.com/watch?v=v1&list=LM", "Luna", "las canciones que le gustan"))
            _, _, que, temas = catalogo.lo_que_pide("estudio", "lista")
        self.assertEqual((que, sorted(t["source"]["id"] for t in temas)), ("la lista «Estudio 📚»", ["e0", "e1", "e2"]))

    def test_quedan_en_nuclear_y_no_borra_lo_que_el_agrego_ahi(self):
        self.assertEqual((self.en_nuclear("Me gusta"), self.en_nuclear("Estudio 📚")), (["v1"], ["e0", "e1", "e2"]))
        self.falso.Playlists_addTracks("Estudio 📚", [p("suya")])
        self.y.get_playlist.return_value = {"tracks": [{**self.TEMA, "videoId": "e1"}, {**self.TEMA, "videoId": "e9"}]}
        with mock.patch.object(catalogo.time, "sleep"):
            catalogo.copiar_listas()
        self.assertEqual(self.en_nuclear("Estudio 📚"), ["e1", "suya", "e9"])

    def test_el_me_gusta_es_a_la_que_suena_y_queda_en_la_copia(self):
        self.poner("esta", "b", "c", "d")
        with mock.patch.object(catalogo, "cancion", side_effect=AssertionError):  # no la busca: podría ser otra versión
            h.guardar_musica("me_gusta", [], "")
        self.y.rate_song.assert_not_called()  # queda en su PC: la cuenta no hace falta
        self.assertEqual([t[0] for t in catalogo.copiada("", "LM")["temas"]], ["esta", "v1"])
        self.esperar(lambda: self.en_nuclear("Me gusta") == ["v1", "esta"])

    def test_guarda_la_cola_como_lista_y_despues_la_pone(self):
        self.poner("a", "b", "c", "d")
        self.assertIn("4 canciones", h.cola_de_musica("guardar_como_lista", ["Para el gym"]))
        self.esperar(lambda: self.falso.listas.get("Para el gym"))
        with self.assertRaisesRegex(Rechazada, "Ya tiene una lista"):
            h.cola_de_musica("guardar_como_lista", ["para el gym"])
        self.assertIn("Para el gym", h.poner_musica("para el gym", "lista"))
        self.assertEqual(sorted(self.ids()[:4]), ["a", "b", "c", "d"])
        catalogo.olvidar_listas()  # al salir de su cuenta, la que hizo con Lena se queda
        self.assertEqual([x["nombre"] for x in catalogo._copia()["listas"]], ["Para el gym"])

    def test_lo_que_cambio_con_lena_sigue_ahi_al_volver_a_copiar_la_cuenta(self):
        catalogo.cambiar_copia("LM", "Me gusta", [p("x")], antes=True)
        catalogo.cambiar_copia("PL1", "Estudio 📚", [p("e1")], quitar=True)
        with mock.patch.object(catalogo.time, "sleep"):
            catalogo.copiar_listas()
        self.assertEqual([t[0] for t in catalogo.copiada("", "LM")["temas"]], ["v1", "x"])
        self.assertEqual([t[0] for t in catalogo.copiada("estudio")["temas"]], ["e0", "e2"])


    def test_pone_una_lista_que_armo_el_mismo_en_nuclear(self):
        self.falso.listas["Para entrenar"] = self.falso._nuevos([p("x"), p("y")])
        with mock.patch.object(catalogo, "_abierto", side_effect=AssertionError("no hacía falta buscarla")):
            self.assertIn("la lista «Para entrenar»", h.poner_musica("para entrenar", "lista"))
        self.assertEqual(sorted(self.ids()), ["x", "y"])


class LaCaratula(unittest.TestCase):
    def test_sale_de_una_vez_y_si_se_demora_avisa(self):
        import anuncio
        a, soltar, aviso = anuncio.Anuncio(mock.Mock(), mock.Mock()), threading.Event(), threading.Event()

        def bajar(cual, donde):
            if cual == "lenta":
                soltar.wait(3)
            return donde
        with mock.patch.object(a, "poner") as poner, mock.patch.object(anuncio, "bajar", side_effect=bajar), mock.patch.object(anuncio, "ESPERA", 0.1):
            a.con_foto("una", "Luna", "Feid", True, 0, 95)
            self.assertEqual(poner.call_count, 1)  # nombre y foto juntos
            self.assertIsNotNone(poner.call_args.kwargs["foto"])
            a.con_foto("lenta", "Sol", "Feid", True, 0, 95, aviso.set)
            self.assertIsNone(poner.call_args.kwargs["foto"])
            self.assertFalse(a.tiene("lenta"))
            soltar.set()
            self.assertTrue(aviso.wait(3))
            self.assertTrue(a.tiene("lenta"))


class LaPuerta(unittest.TestCase):
    def test_habla_con_ella(self):
        recibidas = []

        class Puerta(BaseHTTPRequestHandler):
            def log_message(self, *_): pass

            def do_POST(self):
                m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                recibidas.append((m["method"], self.headers.get("Mcp-Session-Id")))
                r = {"serverInfo": {"name": "nuclear"}} if m["method"] == "initialize" else {"content": [{"type": "text", "text": '{"va": 1}'}]}
                self.send_response(200)
                self.send_header("Mcp-Session-Id", "s1")
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                if "id" in m:
                    self.wfile.write(f"data:\n\ndata: {json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': r})}\n\n".encode())

        s = HTTPServer(("127.0.0.1", 0), Puerta)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        n = nuclear.Nuclear()
        proceso = mock.Mock(net_connections=lambda _: [mock.Mock(laddr=mock.Mock(port=s.server_port), status="LISTEN")])
        with mock.patch.object(nuclear, "PUERTOS", [s.server_port]), mock.patch.object(n, "_procesos", lambda: [proceso]):
            self.assertEqual(n.pedir("Queue.getQueue"), {"va": 1})
        self.assertEqual(recibidas, [("initialize", None), ("notifications/initialized", "s1"), ("tools/call", "s1")])
        with mock.patch.object(n, "_procesos", lambda: []):
            n._puerta = ""
            with self.assertRaisesRegex(Rechazada, "no está abierto"):
                n.pedir("Queue.getQueue")

    def test_prepara_sus_archivos_sin_pisar_lo_de_el(self):
        with tempfile.TemporaryDirectory() as c:
            suyo, puestos = Path(c) / "suyo", Path(c) / "complementos"
            (puestos / "youtube/0.1.3").mkdir(parents=True)
            (puestos / "youtube/0.1.3/package.json").write_text('{"name": "youtube", "version": "0.1.3"}', encoding="utf-8")
            suyo.mkdir()
            (suyo / "settings.json").write_text('{"core.theme.dark": false, "core.integrations.jam.enabled": true}', encoding="utf-8")
            with mock.patch.object(nuclear, "SUYO", suyo), mock.patch.object(nuclear, "COMPLEMENTOS", puestos):
                NUCLEAR._preparar()
            a = json.loads((suyo / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual((a["core.theme.dark"], a["core.integrations.jam.enabled"], a["core.integrations.mcp.enabled"]), (False, False, True))
            plugins = json.loads((suyo / "plugins.json").read_text(encoding="utf-8"))
            self.assertEqual({k: v["installationMethod"] for k, v in plugins.items()}, {"plugins.nuclear-plugin-lena": "dev", "plugins.youtube": "store"})
            self.assertTrue(all((Path(v["path"]) / "package.json").is_file() for v in plugins.values()))
            self.assertEqual(json.loads((suyo / "active-providers.json").read_text(encoding="utf-8"))["active"]["streaming"], "lena")

    def test_lo_demas_no_abre_programas_y_borrar_pide_permiso(self):
        donde = Path(nuclear.__file__).with_name("conectados") / "nuclear/resto.py"
        spec = importlib.util.spec_from_file_location("resto", donde)
        resto = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(resto)
        with mock.patch.object(resto.NUCLEAR, "abrir"), mock.patch.object(resto.NUCLEAR, "pedir", return_value={"track": {"title": "x", "streamCandidates": ["https://…ip=1.2.3.4"]}}):
            self.assertEqual(resto.main("mirar", "Queue.getCurrentItem"), '{"track": {"title": "x"}}')
            for accion, metodo in (("mirar", "Views.open"), ("cambiar", "Windows.open"), ("mirar", "Playlists.deletePlaylist"), ("cambiar", "History.clear")):
                with self.assertRaises(resto.Rechazada, msg=metodo):
                    resto.main(accion, metodo)
        d = json.loads(donde.parents[1].joinpath("nuclear.json").read_text(encoding="utf-8"))
        self.assertNotIn("borrar", d["libres"])


class ElDisco(unittest.TestCase):
    def test_repite_la_busqueda_sin_el_de(self):
        amnesiac, ok = ({"title": t, "artists": [{"name": "Radiohead"}], "playlistId": t} for t in ("Amnesiac", "OK Computer"))
        with mock.patch.object(catalogo, "_buscar", side_effect=lambda q, tipo, n=10: [amnesiac] if " de " in q else [amnesiac, ok]) as buscar:
            self.assertEqual(catalogo._la_que_pidio("ok computer de radiohead", "albums"), ok)
            self.assertEqual(buscar.call_count, 2)
            self.assertEqual(catalogo._la_que_pidio("amnesiac", "albums"), amnesiac)
            self.assertEqual(buscar.call_count, 3)


if __name__ == "__main__":
    unittest.main()
