"""Pruebas de la música en Nuclear, con uno de mentira. No suena nada ni sale nada del PC."""

import importlib.util
import json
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


def p(id_: str, titulo: str = "", quien: str = "Feid") -> dict:
    return pista(id_, titulo or id_, [quien])


class Falso:
    """La cola y las listas de Nuclear, como contesta su puerta."""

    def __init__(self):
        self.items, self.va, self.estado, self.repite, self.listas, self.n, self.malas = [], 0, "stopped", "off", {}, 0, set()

    def _nuevos(self, tracks):
        self.n += len(tracks)
        return [{"id": f"i{self.n - len(tracks) + k}", "track": t, "status": "error" if t["source"]["id"] in self.malas else "success"} for k, t in enumerate(tracks)]

    def __call__(self, _herramienta, _segundos=15, *, method, params):
        r = getattr(self, method.replace(".", "_"))(**params)
        return json.dumps(r) if r is not None else ""

    def Queue_clearQueue(self): self.items, self.va, self.estado = [], 0, "stopped"
    def Queue_addToQueue(self, tracks): self.items += self._nuevos(tracks)
    def Queue_addAt(self, tracks, index): self.items[index:index] = self._nuevos(tracks)
    def Queue_removeByIds(self, ids): self.items = [i for i in self.items if i["id"] not in ids]
    def Queue_getQueue(self): return {"items": self.items, "currentIndex": self.va}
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
    def Playback_getState(self): return {"status": self.estado, "seek": 9, "duration": 200}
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
        self.anuncio = NUCLEAR._anuncio = mock.Mock(**{"quitar.return_value": None})  # que no salga en tu panel de volumen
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
        NUCLEAR._puerta = ""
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

    def test_sin_cola_lo_dice(self):
        with self.assertRaisesRegex(Rechazada, "No hay una cola"):
            h.cola_de_musica("ver", [])


class ElControl(ConNuclear):
    def test_si_falla_suena_en_el_tocadiscos_y_no_lo_intenta_en_un_rato(self):
        self.falso.malas = {"abc"}
        pride = canciones.Cancion("PRIDE.", "Kendrick Lamar", "abc")
        with mock.patch.object(canciones, "buscar", return_value=(pride, True)), mock.patch.object(h.TOCADISCOS, "poner") as poner, \
                mock.patch.object(h.TOCADISCOS, "esperar", return_value=True), self.assertLogs(level="WARNING"):
            self.assertEqual(h.poner_musica("pride"), "Está sonando «PRIDE.», de Kendrick Lamar.")
        self.assertIn("v=abc", poner.call_args.args[0])
        self.assertEqual(self.falso.items, [])  # que no queden sonando las dos
        self.assertFalse(NUCLEAR.sirve())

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

    def test_le_dice_a_windows_que_suena(self):
        NUCLEAR._oculto = True
        self.poner("a", "b")
        dijo = self.anuncio.con_foto
        self.esperar(lambda: dijo.called)
        dijo.assert_called_once_with("https://i.ytimg.com/vi/a/hqdefault.jpg", "a", "Feid", True, 9, 200)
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
        NUCLEAR._puerta = ""
        NUCLEAR._novedad.set()
        self.esperar(lambda: self.anuncio.quitar.called)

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
