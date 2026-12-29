"""Las canciones que tiene en su carpeta. Con archivos de mentira en una carpeta aparte: la suya no se mira."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from starlette.testclient import TestClient

import pruebas.test_asistente  # noqa: F401  (deja todos los datos en una carpeta aparte)
import en_archivo
import herramientas as h
import servidor
from nuclear import pista


def tono(ruta: Path, segundos: float = 2.0, **dice) -> Path:
    """Un pitido con sus datos, en el formato que diga el nombre."""
    import av
    import numpy as np

    como = {".mp3": ("mp3", "libmp3lame", 44100, "s16p"), ".m4a": ("mp4", "aac", 44100, "fltp"), ".flac": ("flac", "flac", 44100, "s16")}[ruta.suffix]
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with av.open(str(ruta), "w", format=como[0]) as c:
        c.metadata.update(dice)
        s = c.add_stream(como[1], rate=como[2])
        s.layout, s.codec_context.format = "mono", como[3]
        onda = (np.sin(np.arange(int(como[2] * segundos)) * 0.05) * 8000).astype("int16")
        llega, da = av.AudioFrame.from_ndarray(onda[None], format="s16", layout="mono"), av.AudioResampler(format=como[3], layout="mono", rate=como[2], frame_size=s.codec_context.frame_size or 1024)
        llega.sample_rate = como[2]
        for trozo in (*da.resample(llega), *da.resample(None)):
            for paquete in s.encode(trozo):
                c.mux(paquete)
        for paquete in s.encode(None):
            c.mux(paquete)
    hace = time.time() - 60
    os.utime(ruta, (hace, hace))
    return ruta


class ConCarpeta(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory()
        self.addCleanup(carpeta.cleanup)
        self.donde = Path(carpeta.name) / "Música"
        for que, con in (("CARPETA", self.donde), ("GUARDADO", Path(carpeta.name) / "en_archivo.json"), ("_hay", {}), ("_mirada", -999.0), ("_dichas", {}), ("_vistas", {})):
            parche = mock.patch.object(en_archivo, que, con)
            parche.start()
            self.addCleanup(parche.stop)


class EnArchivo(ConCarpeta):
    def hay(self, *archivos):
        """(nombre, título, artista, segundos): como si ya los hubiera leído."""
        en_archivo._hay = {str(n): {"ruta": str(self.donde / a[0]), "sello": "x", "titulo": a[1], "artista": a[2], "album": a[4] if len(a) > 4 else "", "segundos": a[3]} for n, a in enumerate(archivos)}
        en_archivo._dichas = {k: set(en_archivo._fila(f"{a['titulo']} {Path(a['ruta']).stem}")) for k, a in en_archivo._hay.items()}
        en_archivo._vistas.clear()
        en_archivo._mirada = time.monotonic()

    def test_la_encuentra_aunque_el_nombre_venga_de_cualquier_forma(self):
        for archivo, titulo, quien, segundos in (
                (("01 - PRIDE..mp3", "PRIDE.", "Kendrick Lamar", 275), "PRIDE.", "Kendrick Lamar", 275),
                (("Kendrick Lamar - PRIDE. (Official Audio).mp3", "", "", 275), "PRIDE.", "Kendrick Lamar", 275),
                (("Kendrick Lamar - HUMBLE. [tvTRZJ-4EyI].m4a", "", "", 184), "HUMBLE. (Official Video)", "KendrickLamarVEVO", 177),
                (("Radiohead - Creep (320 kbps).mp3", "", "", 238), "Creep", "Radiohead", 239),
                (("radiohead_creep.mp3", "", "", 238), "Creep", "Radiohead", 239),
                (("paginademusica.com - Feid - Normal.mp3", "", "", 172), "Normal", "Feid", 172),
                (("a.mp3", "Come Together - Remastered 2009", "The Beatles", 259), "Come Together", "The Beatles", 259),
                (("a.mp3", "All The Stars (with SZA)", "Kendrick Lamar, SZA", 232), "All The Stars", "Kendrick Lamar", 232),
                (("Creep.mp3", "", "", 238), "Creep", "Radiohead", 239),  # no dice de quién, pero dura lo mismo
                (("a.mp3", "Video", "India.Arie", 249), "Video", "India.Arie", 249)):
            with self.subTest(archivo[0], titulo=titulo):
                self.hay(("otra cosa.mp3", "Otra cosa", "Otro", 200), archivo)
                self.assertEqual(en_archivo.cual(titulo, [quien], segundos), "1")

    def test_no_pone_otra_version_ni_la_de_otro(self):
        for archivo, titulo in (
                (("Radiohead - Creep (Live).mp3", "", "", 239), "Creep"), (("Creep.mp3", "Creep", "Ana", 239), "Creep"), (("Creep (Radiohead cover).mp3", "", "", 239), "Creep"),
                (("Creep.mp3", "Creep", "Radiohead", 239, "Live in Praha"), "Creep"), (("Radiohead - Creep.mp3", "", "", 275), "Creep"), (("Creep.mp3", "", "", 260), "Creep"),
                (("Radiohead - Creepy.mp3", "", "", 239), "Creep"), (("Radiohead - Creep.mp3", "", "", 239), "Creep (Acoustic)"), (("Radiohead - Creep.mp3", "", "", 0), "Creep")):
            with self.subTest(archivo[0], titulo=titulo):
                self.hay(archivo)
                self.assertEqual(en_archivo.cual(titulo, ["Radiohead"], 239), "")

    def test_por_el_id_y_la_que_mas_se_parece(self):
        self.hay(("cualquier nombre [aaaaaaaaaaa].mp3", "", "", 100), ("Radiohead - Creep.mp3", "", "", 235), ("Radiohead - Creep (1).mp3", "", "", 239))
        self.assertEqual(en_archivo.cual("Creep", ["Radiohead"], 239, "aaaaaaaaaaa"), "0")
        self.assertEqual(en_archivo.cual("Creep", ["Radiohead"], 239, "bbbbbbbbbbb"), "2")

    def test_lee_la_carpeta_de_verdad(self):
        tono(self.donde / "Rock/uno.mp3", title="Creep", artist="Radiohead", album="Pablo Honey")
        tono(self.donde / "Feid - Normal.flac")
        (self.donde / "roto.mp3").write_bytes(b"nada" * 99)
        os.utime(self.donde / "roto.mp3", (1, 1))
        (self.donde / "foto.jpg").write_bytes(b"x")
        with self.assertLogs(level="WARNING"):
            hay = en_archivo.mirar(ya=True)
        self.assertEqual(len(hay), 3)
        self.assertTrue(en_archivo.tiene(pista("a", "Creep", ["Radiohead"], 2)))
        self.assertTrue(en_archivo.tiene(pista("b", "Normal", ["Feid"], 2)))
        self.assertFalse(en_archivo.tiene(pista("c", "roto", ["Nadie"], 2)))
        with mock.patch.object(en_archivo, "_leer") as leer:  # lo que ya leyó no lo vuelve a abrir
            en_archivo._hay = {}
            en_archivo.mirar(ya=True)
        leer.assert_not_called()
        dice = en_archivo.resumen([("Gym", [pista("a", "Creep", ["Radiohead"], 2), pista("z", "HUMBLE.", ["Kendrick Lamar"], 177)]), ("Otra", [pista("z", "HUMBLE.", ["Kendrick Lamar"], 177)])])
        self.assertIn("tiene 2 canciones", dice)
        self.assertIn("Otros 1 archivos no se pudieron leer", dice)
        self.assertIn("«Gym»: tiene 1 de 2. Le faltan: «HUMBLE.», de Kendrick Lamar", dice)
        self.assertNotIn("Otra", dice)
        with mock.patch.object(h.catalogo, "con_pistas", return_value=[]):
            self.assertIn("2 canciones", h.mi_musica("archivos"))

    def test_mil_canciones_no_la_hacen_esperar(self):
        self.hay(*((f"Artista {n % 90} - Tema número {n}.mp3", "", "", 180 + n % 60) for n in range(3000)))
        antes = time.perf_counter()
        for n in range(150):
            self.assertEqual(en_archivo.cual(f"Tema número {n * 7}", [f"Artista {n * 7 % 90}"], 180 + n * 7 % 60), str(n * 7))
        self.assertLess(time.perf_counter() - antes, 3)


class PorLaPuerta(ConCarpeta):
    """Como lo pide el complemento de Nuclear."""

    def setUp(self):
        super().setUp()
        self.web = TestClient(servidor.crear_app(mock.Mock()), base_url=servidor.ORIGEN)

    def test_da_el_archivo_y_solo_el_de_la_carpeta(self):
        p = tono(self.donde / "Radiohead - Creep.mp3")
        pide = {"titulo": "Creep", "quien": ["Radiohead", "Otro"], "ms": "2000", "id": "aaaaaaaaaaa"}
        r = self.web.get("/mi-musica", params=pide).json()
        self.assertAlmostEqual(r["ms"], 2000, delta=100)
        entero = self.web.get(f"/mi-musica/{r['clave']}")
        self.assertEqual((entero.status_code, entero.headers["content-type"], entero.content), (200, "audio/mpeg", p.read_bytes()))
        trozo = self.web.get(f"/mi-musica/{r['clave']}", headers={"range": "bytes=100-199"})  # para adelantar la canción
        self.assertEqual((trozo.status_code, trozo.content), (206, p.read_bytes()[100:200]))
        self.assertEqual(self.web.get("/mi-musica", params=pide | {"titulo": "Otra", "ms": "x"}).json(), {})
        for ruta in ("/mi-musica/nada", "/mi-musica/..%2Fsecreto", "/mi-musica/%2e%2e"):
            self.assertNotEqual(self.web.get(ruta).status_code, 200, ruta)

    def test_una_pagina_no_puede_ver_que_tiene(self):
        tono(self.donde / "Radiohead - Creep.mp3")
        for cabeza in ({"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-origin"}, {"origin": "https://otra.com"}):
            self.assertEqual(self.web.get("/mi-musica", params={"titulo": "Creep", "quien": "Radiohead"}, headers=cabeza).status_code, 403)


if __name__ == "__main__":
    unittest.main()
