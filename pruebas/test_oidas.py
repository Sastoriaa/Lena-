"""Lo que más oye, sacado de Google Takeout; las listas sin cuenta; y que Lena no pierda el hilo ni diga que no puede de más."""

import json
import tempfile
import time
import unittest
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import pruebas.test_asistente as base  # primero: cambia de carpeta los datos
import atajos
import avisos
import catalogo
import cerebro
import charlas
import gustos
import herramientas as h
import oidas
import reglas
from comun import Rechazada

CELDA = ('<div class="outer-cell mdl-cell"><div class="mdl-grid"><div class="header-cell"><p class="mdl-typography--title">{de}<br></p></div>'
         '<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">Has visto\xa0<a href="https://www.youtube.com/watch?v={id}">{titulo}</a><br>'
         '<a href="https://www.youtube.com/channel/UC1">{canal}</a><br>{cuando}, 9:14:02\u202fp.m. GMT-05:00<br></div>'
         '<div class="content-cell mdl-typography--caption"><b>Productos:</b><br>&emsp;YouTube<br></div></div></div>')


def celda(id_, titulo, canal, cuando="3 mar 2025", de="YouTube Music"):
    return CELDA.format(id=id_.ljust(11, "x"), titulo=titulo, canal=canal, cuando=cuando, de=de)


HTML = "<html><body>" + "".join([
    *[celda("luna", "Luna &amp; Sol", "Feid - Topic")] * 5,
    celda("lunavid", "Feid - Luna &amp; Sol (Official Video)", "FeidVEVO", "12 abr 2025"),
    *[celda("vall", "Sin Medir", "Diomedes - Topic", "1 ene 2026")] * 3,
    *[celda("japo", "Yoru", "YOASOBI - Topic", "28 dic 2026")] * 2,
    celda("video", "Cómo cocinar arroz", "Un canal", de="YouTube"),
    celda("tema", "Otra", "Feid - Topic", de="YouTube"),  # la oyó en YouTube, pero es música
]) + "</body></html>"
JSON = [{"header": "YouTube Music", "title": "Has visto Luna", "titleUrl": "https://music.youtube.com/watch?v=lunaxxxxxxx", "subtitles": [{"name": "Feid - Topic"}], "time": "2025-03-03T02:14:02.123Z"},
        {"header": "YouTube Music", "title": "Visitaste YouTube Music", "time": "2025-03-03T02:14:02.123Z"}]


class ConHistorial(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        catalogo.olvidar_listas()
        for f in (oidas.ARCHIVO, catalogo.LISTAS):
            f.unlink(missing_ok=True)
            self.addCleanup(f.unlink, missing_ok=True)
        for modulo, que, con in ((catalogo, "pasar_listas", mock.Mock()), (catalogo, "_en_nuclear", mock.Mock(return_value={})), (gustos, "anotar_cuenta", mock.Mock()),
                                 (oidas.sistema, "carpetas", lambda: {"Descargas": self.d}), (catalogo, "conectada", lambda: False),
                                 (catalogo, "_con_cuenta", mock.Mock(side_effect=AssertionError("no hace falta ninguna cuenta")))):
            parche = mock.patch.object(modulo, que, con)
            parche.start()
            self.addCleanup(parche.stop)

    def carpeta(self, texto=HTML):
        # Google parte el nombre con un espacio que no se ve igual: así viene de verdad
        f = self.d / "takeout-1/Takeout/YouTube y YouTube\xa0Music/historial de videos/historial de reproducciones.html"
        f.parent.mkdir(parents=True)
        f.write_text(texto, encoding="utf-8")
        return self.d / "takeout-1"

    def pide(self, accion, **k):
        return h.mas_escuchado(**{"accion": accion, "archivo": "", "desde": "", "hasta": "", "cuantas": 0, "artista": "", "lista": "", "grupos": [], "cada": ""} | k)


class LoQueOye(ConHistorial):
    def test_cuenta_lo_que_oyo_y_junta_el_video_con_el_disco(self):
        self.assertIn("12 reproducciones de 4 canciones, de 2025-03 a 2026-12", oidas.importar(self.carpeta()))
        n, luna = oidas.contar()[0]
        self.assertEqual((n, luna["titulo"], luna["artista"], luna["id"]), (6, "Luna & Sol", "Feid", "lunaxxxxxxx"))
        self.assertNotIn("arroz", oidas.ARCHIVO.read_text(encoding="utf-8"))  # los videos que no son música ni se guardan
        self.assertEqual(gustos.anotar_cuenta.call_args.args[0]["fecha"], str(date.today()))

    def test_de_quien_es_un_video(self):
        for titulo, canal, sale in (("Feid - Luna (Official Video)", "FeidVEVO", ("Luna", "Feid")), ("Luna [Letra]", "Feid", ("Luna", "Feid")), ("Luna - Feid", "Feid", ("Luna", "Feid")),
                                    ("Luna - Remix", "Feid - Topic", ("Luna - Remix", "Feid")), ("Luna ft. SZA", "Feid - Topic", ("Luna", "Feid"))):
            self.assertEqual(oidas._cancion(titulo, canal), sale)

    def test_lo_lee_en_zip_en_json_y_dice_si_no_esta(self):
        z = self.d / "takeout-2.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("Takeout/YouTube and YouTube Music/history/watch-history.json", json.dumps(JSON))
        self.assertIn("1 reproducciones de 1 canciones", oidas.importar(z))
        self.assertEqual(oidas.contar()[0][1]["titulo"], "Luna")
        with zipfile.ZipFile(self.d / "otro.zip", "w") as f:
            f.writestr("nada.txt", "x")
        with self.assertRaisesRegex(Rechazada, "no está el historial"):
            oidas.importar(self.d / "otro.zip")
        (self.d / "roto.zip").write_bytes(b"PK no")
        with self.assertRaisesRegex(Rechazada, "dañado"):
            oidas.importar(self.d / "roto.zip")

    def test_lo_encuentra_solo_en_descargas(self):
        with self.assertRaisesRegex(Rechazada, "takeout.google.com"):
            self.pide("artistas")
        self.carpeta()
        r = self.pide("artistas")
        self.assertIn("Feid (7)\nDiomedes (3)\nYOASOBI (2)", r)
        with mock.patch.object(oidas, "importar", side_effect=AssertionError):  # y una sola vez
            self.assertIn("Sin Medir - Diomedes (3)", self.pide("canciones", desde="2026", hasta="2026-06"))
        self.assertNotIn("Yoru", self.pide("canciones", hasta="2026-06"))
        with self.assertRaisesRegex(Rechazada, "2025-03"):
            self.pide("canciones", desde="el año pasado")

    def test_arma_la_lista_por_generos_sin_ninguna_cuenta(self):
        self.carpeta()
        r = self.pide("armar_lista", lista="Por género", cuantas=1, grupos=[{"nombre": "vallenato", "artistas": ["diomedes"]}, {"nombre": "reguetón", "artistas": ["Feid"]}, {"nombre": "rap", "artistas": ["Nadie"]}])
        self.assertIn("Nuclear", r)
        self.assertIn("2 canciones. vallenato: 1", r)
        self.assertIn("rap: 0", r)
        self.assertEqual([t[0] for t in catalogo.copiada("por genero")["temas"]], ["vallxxxxxxx", "lunaxxxxxxx"])
        with self.assertRaisesRegex(Rechazada, "Ya tiene una lista"):
            self.pide("armar_lista", lista="por genero")
        with self.assertRaisesRegex(Rechazada, "artistas"):
            self.pide("armar_lista", lista="Nada", grupos=[{"nombre": "rap", "artistas": ["Nadie"]}])

    def test_arma_la_lista_por_epocas(self):
        self.carpeta()
        r = self.pide("armar_lista", lista="Por época", cada="trimestre", cuantas=5)
        self.assertIn("2025, meses 1 a 3: 2", r)
        self.assertIn("2026, meses 10 a 12: 1", r)
        self.assertEqual(len(catalogo.copiada("por epoca")["temas"]), 4)  # la que oyó en dos épocas va una vez

    def test_su_mezcla_sale_de_ahi(self):
        self.carpeta()
        self.pide("artistas")
        with mock.patch.object(oidas, "_hace_un_año", return_value="2025-01"):
            _, _, que, temas = catalogo.lo_que_pide("", "mi_mezcla")
        self.assertEqual((que, len(temas)), ("una mezcla de lo que más oye", 4))


class ListasSinCuenta(ConHistorial):
    def setUp(self):
        super().setUp()
        parche = mock.patch.object(catalogo, "cancion", side_effect=lambda c: {"videoId": c, "title": c.title(), "artists": [{"name": "Feid"}]})
        parche.start()
        self.addCleanup(parche.stop)

    def ids(self, lista):
        return [t[0] for t in catalogo.copiada(lista)["temas"]]

    def test_crea_agrega_y_quita(self):
        self.assertIn("Nuclear", h.guardar_musica("crear_lista", ["luna", "sol"], "Fiesta"))
        h.guardar_musica("agregar_a_lista", ["mar"], "fiesta")
        self.assertIn("Quitaste", h.guardar_musica("quitar_de_lista", ["sol"], "fiesta"))
        self.assertEqual(self.ids("fiesta"), ["luna", "mar"])
        self.assertEqual(json.loads(h.mi_musica("listas")), ["Fiesta (2 canciones)"])
        with self.assertRaisesRegex(Rechazada, "No encontré esa lista. Tiene: .*Fiesta"):
            h.guardar_musica("agregar_a_lista", ["mar"], "Estudio")

    def test_la_que_armo_en_nuclear_tambien_vale(self):
        catalogo._en_nuclear.return_value = {"Del gym": "7"}
        with mock.patch.object(catalogo.NUCLEAR, "copiar_lista") as copiar:
            self.assertIn("Del gym", h.guardar_musica("agregar_a_lista", ["mar"], "del gym"))
        self.assertEqual((copiar.call_args.args[0], [t["source"]["id"] for t in copiar.call_args.args[1]]), ("Del gym", ["mar"]))
        with self.assertRaisesRegex(Rechazada, "Ya tiene una lista"):
            h.guardar_musica("crear_lista", ["mar"], "del gym")
        self.assertIn("Del gym", h.mi_musica("listas"))

    def test_los_me_gusta_quedan_en_su_pc(self):
        h.guardar_musica("me_gusta", ["luna"], "")
        h.guardar_musica("me_gusta", ["mar"], "")
        self.assertEqual(json.loads(h.mi_musica("me_gusta")), ["Mar - Feid", "Luna - Feid"])
        h.guardar_musica("quitar_me_gusta", ["mar"], "")
        self.assertEqual(json.loads(h.mi_musica("me_gusta")), ["Luna - Feid"])

    def test_nada_le_pide_entrar_a_una_cuenta(self):
        self.assertIn("mas_escuchado", h.mi_musica("me_gusta"))
        self.assertNotIn("Entrar", catalogo.SIN_CUENTA)
        for d in h.DEFINICIONES:
            if d["name"] in ("poner_musica", "mi_musica", "guardar_musica", "explorar_musica"):
                self.assertNotIn("YouTube Music", d["description"], d["name"])


class CorreoQueEspera(unittest.TestCase):
    M = {"id": "1", "sender": "noreply@google.com", "subject": "Tus datos de Google están listos para descargar", "snippet": "", "labelIds": ["UNREAD"]}

    def setUp(self):
        reglas.ARCHIVO.unlink(missing_ok=True)
        self.addCleanup(reglas.ARCHIVO.unlink, missing_ok=True)
        self.hay = []
        for que, con in (("correos", lambda: self.hay), ("con_google", lambda: True)):
            parche = mock.patch.object(reglas, que, con)
            parche.start()
            self.addCleanup(parche.stop)
        self.v = reglas.Vigia()

    def pide(self, cual="google takeout / datos de google listos", siempre=False):
        return h.regla("poner", "llega_correo", cual, "recordar", "ya llegó lo de Takeout", siempre, [])

    def test_avisa_cuando_llega_y_una_vez(self):
        self.assertIn("cuando llegue el correo de google takeout", self.pide())
        self.assertTrue(reglas.por_correo())
        self.assertEqual(self.v.mirar(0, False), [])
        self.hay = [{**self.M, "id": "0", "subject": "Alerta de seguridad de Google"}]
        self.assertEqual(self.v.mirar(0, False), [])
        self.hay.append(self.M)
        self.assertEqual([r["que"] for r in self.v.mirar(0, False)], ["ya llegó lo de Takeout"])
        self.assertEqual((self.v.mirar(0, False), reglas.por_correo()), ([], False))

    def test_el_que_ya_estaba_no_cuenta_como_nuevo(self):
        self.hay = [self.M]
        self.assertIn("ya tiene sin leer uno", self.pide(siempre=True))
        self.assertEqual(self.v.mirar(0, False, reloj=0), [])
        self.hay = [self.M, {**self.M, "id": "2"}]
        self.assertEqual(len(self.v.mirar(0, False, reloj=100)), 1)
        self.assertEqual(self.v.mirar(0, False, reloj=300), [])  # el mismo no lo avisa dos veces

    def test_las_palabras_cortas_van_enteras(self):
        self.assertTrue(reglas.es_correo("universidad / edu", {**self.M, "sender": "notas@campus.edu.co"}))
        self.assertFalse(reglas.es_correo("universidad / edu", {**self.M, "subject": "Educación financiera"}))
        self.assertTrue(reglas.es_correo("takeout", {**self.M, "sender": "googletakeout@google.com"}))

    def test_sin_gmail_lo_dice(self):
        with mock.patch.object(reglas, "con_google", lambda: False), self.assertRaisesRegex(Rechazada, "Gmail"):
            self.pide()


class QuienPiensa(unittest.TestCase):
    def test_lo_sencillo_y_lo_que_no(self):
        for t in ("para la música un momento", "súbele", "abre word", "bájale un poquito la música", "¿qué hora es?"):
            self.assertTrue(atajos.sencillo(t), t)
        for t in ("Pues haz lo de la playlist.", "Pon la que cantaba Kendrick con Rihanna", "cierra eso y luego abre Zen", "para, me refiero a mi firma, no Ferro",
                  "¿puedes crear una playlist con mis gustos?", "avísame cuando llegue el correo", "no, esa no"):
            self.assertFalse(atajos.sencillo(t) or atajos.de_pasada(t), t)
        for t in ("hola lena", "gracias", "hoy estuve todo el día en el hospital"):
            self.assertTrue(atajos.de_pasada(t), t)


class NoPierdeElHilo(base.ConClaude):
    def setUp(self):
        for f in charlas.CARPETA.glob("*.jsonl"):
            f.unlink()

    async def test_al_volver_a_abrirse_sabe_de_que_hablaban(self):
        self.preparar()
        ahora = datetime.now()
        charlas.anotar("quiero una playlist por géneros", "Cuando llegue el archivo la armo.", ["mi_musica"], ahora - timedelta(minutes=2))
        with mock.patch.object(charlas, "hace_poco", wraps=charlas.hace_poco) as mira:
            await self.charla._claude("Pues haz lo de la playlist.")
            await self.charla._claude("gracias")
        self.assertEqual(mira.call_count, 1)  # después ya lo tiene en la charla
        dicho = json.dumps(self.falso.pedidos[0]["messages"], ensure_ascii=False)
        self.assertIn("Dijo: quiero una playlist por géneros (hiciste: mi_musica) / Contestaste: Cuando llegue", dicho)
        await self.charla.cerrar()

    def test_solo_lo_reciente(self):
        ahora = datetime(2026, 12, 28, 1, 0)
        charlas.anotar("lo de ayer temprano", "sí", ahora=ahora - timedelta(hours=9))
        charlas.anotar("lo de anoche", "", ahora=ahora - timedelta(hours=2))
        charlas.anotar("lo de ahora", "claro", ahora=ahora)
        self.assertEqual(charlas.hace_poco(ahora), "23:00 Dijo: lo de anoche\n01:00 Dijo: lo de ahora / Contestaste: claro")

    async def test_lo_que_sigue_lo_contesta_el_mismo_modelo_y_cuida_el_plan(self):
        self.preparar()
        usados = []

        async def preguntar(_mensaje, modelo):
            usados.append(modelo)
            self.charla.modelo = modelo
        self.charla._preguntar, self.charla._escuchar = preguntar, mock.AsyncMock(return_value=("listo", False))
        for t in ("gracias", "arma una lista de rap", "la segunda", "para la música"):
            await self.charla._claude(t)
        P, C = cerebro.PENSAR, cerebro.COTIDIANO
        self.assertEqual(usados, [C, P, P, C])
        self.charla._cuidar_plan(mock.Mock(status="allowed_warning", utilization=0.9, resets_at=time.time() + 600, rate_limit_type="five_hour"))
        usados.clear()
        for t in ("arma una lista de rap", "explícame por qué pasa eso"):
            await self.charla._claude(t)
        self.assertEqual(usados, [C, P])

    async def test_si_se_enreda_sigue_el_grande(self):
        self.preparar()
        self.charla._usar = mock.AsyncMock()
        with mock.patch.object(h, "ejecutar", return_value="Hecho."):
            await self.charla.accion("clima", {"dia": "hoy"})
            self.charla._usar.assert_not_awaited()
            await self.charla.accion("listar_carpeta", {"ruta": "Descargas"})
        self.charla._usar.assert_awaited_with(cerebro.PENSAR)


if __name__ == "__main__":
    unittest.main()
