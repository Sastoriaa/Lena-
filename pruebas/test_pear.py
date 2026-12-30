"""Pruebas de la música en Pear, con uno de mentira. No abre nada ni toca ninguna cuenta."""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import pruebas.test_asistente  # noqa: F401  (deja todos los datos en una carpeta aparte)
import catalogo
import pear
from comun import Rechazada
from nuclear import pista


class ConPear(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.llego, self.da, self.p = [], {}, pear.Pear()
        prueba = self

        class Puerta(BaseHTTPRequestHandler):
            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prueba.llego.append((self.headers["X-Lena"], d["orden"], d["datos"]))
                r = prueba.da.get(d["orden"], {"lista": True} if d["orden"] == "saludo" else None)
                self.send_response(500 if isinstance(r, Exception) else 200)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(r)} if isinstance(r, Exception) else {"da": r}).encode())

            def log_message(self, *_):
                pass

        puerta = HTTPServer(("127.0.0.1", 0), Puerta)
        threading.Thread(target=puerta.serve_forever, daemon=True).start()
        self.addCleanup(puerta.server_close)
        self.addCleanup(puerta.shutdown)
        for donde, que, con in ((pear, "SUYO", Path(carpeta.name)), (pear, "PUERTO", puerta.server_port), (pear, "PEAR", self.p), (self.p, "abierto", lambda: True)):
            parche = mock.patch.object(donde, que, con)
            parche.start()
            self.addCleanup(parche.stop)
        self.p._preparar()

    def ordenes(self):
        return [o for _, o, _ in self.llego]


class ElVolumen(ConPear):
    def test_baja_solo_la_musica_y_se_deshace(self):
        import herramientas as h
        import vuelta
        self.da["Volumen.ver"] = 60
        with mock.patch.object(h, "MUSICA", self.p), mock.patch.object(h.sistema, "volumen", side_effect=AssertionError("tocó el del PC")):
            self.assertIn("40 %", h.volumen_musica("bajar", 0))
            self.assertIn("50 %", h.volumen_musica("bajar", 10))
            self.assertIn("5 %", h.volumen_musica("bajar", 90))  # bajar no es silenciar
            self.assertIn("100 %", h.volumen_musica("subir", 90))
            self.assertIn("0 %", h.volumen_musica("poner", 0))
            vuelta.ultimo().volver()
        self.assertEqual([d["de"] for _, o, d in self.llego if o == "Volumen.poner"], [40, 50, 5, 100, 0, 60])

    def test_nunca_pide_permiso(self):
        import atajos
        import herramientas as h
        for dice in ("baja la música", "bájale un poco a la música", "baja el volumen del reproductor", "la música al 30"):
            nombre, datos = atajos.buscar(dice)
            self.assertEqual(nombre, "volumen_musica", dice)
            self.assertIsNone(h.evaluar(nombre, datos, True, [dice]))
        self.assertEqual(atajos.buscar("baja el volumen")[0], "controlar_sonido")


class LaPuerta(ConPear):
    def test_lleva_la_clave_y_la_misma_siempre(self):
        self.da["Playback.getRepeatMode"] = "off"
        self.assertEqual(self.p.pedir("Playback.getRepeatMode"), "off")
        clave = json.loads((pear.SUYO / "config.json").read_text("utf-8"))["plugins"]["lena"]["clave"]
        self.assertGreaterEqual(len(clave), 32)
        self.assertEqual({c for c, _, _ in self.llego}, {clave})
        self.p._preparar()
        self.assertEqual(json.loads((pear.SUYO / "config.json").read_text("utf-8"))["plugins"]["lena"]["clave"], clave)

    def test_respeta_lo_que_el_cambie_en_pear(self):
        f = pear.SUYO / "config.json"
        d = json.loads(f.read_text("utf-8"))
        d["options"]["alwaysOnTop"], d["plugins"]["synced-lyrics"] = True, {"enabled": True}
        f.write_text(json.dumps(d), "utf-8")
        self.p._preparar()
        d = json.loads(f.read_text("utf-8"))
        self.assertTrue(d["options"]["alwaysOnTop"] and d["plugins"]["synced-lyrics"]["enabled"])
        self.assertFalse(d["options"]["autoUpdates"])  # la oficial borraría la nuestra

    def test_un_error_de_la_pagina_se_dice_en_palabras(self):
        self.da["Queue.getQueue"] = ValueError("sin-pagina")
        with self.assertRaisesRegex(Rechazada, "Pear no pudo"):
            self.p.pedir("Queue.getQueue")
        self.assertEqual(self.p._puerta, "")  # la vuelve a tocar: puede estar recargando


class SuCuenta(ConPear):
    def test_se_entera_cuando_entra(self):
        self.da["Cuenta.hay"], entro = True, threading.Event()
        self.p.al_entrar = entro.set
        self.p._mirar_cuenta()
        self.assertTrue(entro.wait(3) and self.p.con_cuenta() and pear.Pear()._cuenta)  # y se acuerda con Pear cerrado
        self.da["Cuenta.hay"] = False
        self.p._mirar_cuenta()
        self.assertFalse(self.p.con_cuenta() or pear.Pear()._cuenta)

    def test_los_pedidos_salen_por_la_pagina(self):
        self.da["Cuenta.pedir"] = {"ok": 1}
        self.assertEqual(self.p.en_la_cuenta("browse?ctoken=ABC&type=next", {"browseId": "x", "context": {"no": "va"}}), {"ok": 1})
        self.assertEqual(self.llego[-1][1:], ("Cuenta.pedir", {"camino": "/browse", "cuerpo": {"browseId": "x", "continuation": "ABC"}}))

    def test_sin_cuenta_no_escribe_listas(self):
        self.assertFalse(self.p.guarda_listas())
        with self.assertRaises(Rechazada):
            self.p.copiar_lista("Gym", [pista("a", "A", ["X"])])

    def con_biblioteca(self, **da):
        self.p._cuenta, y = True, mock.Mock(**{f"{k}.return_value": v for k, v in da.items()})
        parche = mock.patch.object(self.p, "biblioteca", lambda: y)
        parche.start()
        self.addCleanup(parche.stop)
        return y

    def test_lista_nueva_queda_privada(self):
        y = self.con_biblioteca(get_library_playlists=[])
        self.p.copiar_lista("Gym", [pista("a", "A", ["X"]), pista("b", "B", ["X"])])
        y.create_playlist.assert_called_once_with("Gym", "", "PRIVATE", ["a", "b"])

    def test_de_una_lista_suya_solo_quita_lo_que_puso_lena(self):
        tiene = [{"videoId": v, "setVideoId": f"s{v}", "title": v} for v in "abc"]
        y = self.con_biblioteca(get_library_playlists=[{"playlistId": "P", "title": "Gym"}], get_playlist={"tracks": tiene})
        self.p.copiar_lista("Gym", [pista("a", "A", ["X"]), pista("d", "D", ["X"])], ["a", "b"])
        y.remove_playlist_items.assert_called_once_with("P", [tiene[1]])  # la «c» la agregó él
        y.add_playlist_items.assert_called_once_with("P", ["d"])

    def test_los_me_gusta_no_son_una_lista(self):
        y = self.con_biblioteca()
        self.p.copiar_lista("Me gusta", [pista("n", "N", ["X"]), pista("a", "A", ["X"])], ["a", "b"])
        self.assertEqual([tuple(c.args) for c in y.rate_song.call_args_list], [("n", "LIKE"), ("b", "INDIFFERENT")])
        y.create_playlist.assert_not_called()


class LaCola(ConPear):
    def test_pone_en_el_orden_y_no_suena_la_anterior(self):
        t = [pista("a", "A", ["X"], 100), pista("b", "B", ["X"], 100)]
        items = [{"id": f"n{n}", "track": x, "status": "success"} for n, x in enumerate(t)]
        self.da |= {"Queue.getCurrentItem": items[0], "Playback.getState": {"status": "playing", "seek": 1, "duration": 100},
                    "Queue.getQueue": {"items": items, "currentIndex": 0}, "Playback.getRepeatMode": "off"}
        with mock.patch.object(self.p, "cuidar"):
            self.assertTrue(self.p.poner(t))
        o = self.ordenes()
        self.assertLess(o.index("Queue.clearQueue"), o.index("Queue.addToQueue"))
        self.assertLess(o.index("Queue.addToQueue"), o.index("Playback.play"))
        self.assertEqual(self.p.leer()["titulo"], "A")


if __name__ == "__main__":
    unittest.main()
