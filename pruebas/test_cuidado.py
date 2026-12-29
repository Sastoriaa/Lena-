"""Lo que él ordena no pide permiso, y lo que no tiene vuelta sí. Ningún comando de aquí se ejecuta."""

import unittest
from unittest import mock

import comun  # noqa: F401
import cuidado
import escritorio
import herramientas as h


class Comandos(unittest.TestCase):
    def pregunta(self, comando, leyo=False, dicho=("hazlo",)):
        return cuidado.comando(comando, leyo, list(dicho)) is not None

    def test_lo_corriente_corre_siempre(self):
        for c in ("dir", "Get-ChildItem $HOME\\Downloads | Sort-Object Length -Descending | Select-Object -First 5", "Get-Process | Where-Object { $_.CPU -gt 10 } | Format-Table",
                  "Move-Item 'C:\\a b\\x.pdf' 'C:\\c'", "Get-ChildItem *.jpg | ForEach-Object { Rename-Item $_ ($_.Name -replace 'a','b') }", "(Get-Item a.txt).Length",
                  "$x = Get-ChildItem; $x.Count", "ffmpeg -i a.mp4 b.mp3", "Copy-Item informe-del-mes.docx D:\\", "Get-Service | Select-Object Name", "Get-Date -Format 'yyyy'"):
            with self.subTest(c):
                self.assertFalse(self.pregunta(c) or self.pregunta(c, leyo=True))

    def test_lo_demas_corre_si_nada_ajeno_pudo_pedirlo(self):
        for c in ("python -c \"print(1)\"", "notepad.exe", "& 'C:\\x.exe'", "Start-Process calc", "Get-Content nota.txt", "git status", "Get-ChildItem | % { & $_ }", "echo \"$(hola)\""):
            with self.subTest(c):
                self.assertFalse(self.pregunta(c))
                self.assertTrue(cuidado.comando(c, True)[1])  # con aprobarlo una vez basta

    def test_lo_que_no_tiene_vuelta_se_pregunta_siempre(self):
        for c in ("Remove-Item C:\\x -Recurse", "ls | rm", "cmd /c del a.txt", "git push --force", "shutdown /s /t 0", "reg add HKCU\\x", "Set-Service x", "Disable-NetAdapter x",
                  "Get-Content $HOME\\.lena\\voz.clave", "Invoke-WebRequest http://ejemplo.com", "curl.exe http://ejemplo.com", "python -c \"import shutil; shutil.rmtree('x')\""):
            for leyo in (False, True):
                with self.subTest(c, leyo=leyo):
                    motivo, una_vez = cuidado.comando(c, leyo, ["hazlo"])
                    self.assertTrue(motivo)
                    self.assertFalse(una_vez)

    def test_si_lo_pidio_con_esas_palabras_no(self):
        for c, dicho in (("winget install VideoLAN.VLC", "instala VLC"), ("winget uninstall x", "desinstala eso"), ("Stop-Process -Name spotify", "cierra Spotify")):
            with self.subTest(c):
                self.assertFalse(self.pregunta(c, dicho=[dicho]))
                self.assertTrue(self.pregunta(c) and self.pregunta(c, leyo=True, dicho=[dicho]))


class LoQueOrdena(unittest.TestCase):
    def test_apagar(self):
        for dicho, accion, libre in (("apaga el PC", "apagar", True), ("Lena, apágalo", "apagar", True), ("reinicia el computador", "reiniciar", True), ("no apagues el PC", "apagar", False),
                                     ("apaga la música", "apagar", False), ("apaga la pantalla del PC", "apagar", False), ("¿ya apagaste el PC?", "apagar", False), ("apaga el PC", "reiniciar", False)):
            with self.subTest(dicho):
                self.assertEqual(h.evaluar("energia", {"accion": accion, "minutos": 0}, True, [dicho]) is None, libre)
        with mock.patch.object(escritorio.sistema, "apagar") as apagar:
            self.assertIn("cancela", escritorio.energia("apagar", 0))
        self.assertEqual(apagar.call_args.args, (False, 30))  # alcanza para arrepentirse

    def test_a_su_propio_chat(self):
        a = {"contacto": "yo", "texto": "", "archivos": []}
        self.assertIsNone(h.evaluar("enviar_whatsapp", a, False, ["la guía de sepsis, al celular"]))
        self.assertIsNotNone(h.evaluar("enviar_whatsapp", a, True, ["¿qué dice esta página?"]))

    def test_anotar_lo_que_acaba_de_leer(self):
        a = {"cuando": "+5", "que": "pagar la matrícula"}
        self.assertIsNone(h.evaluar("poner_recordatorio", a, True, ["recuérdame lo de ese correo"]))
        self.assertIsNotNone(h.evaluar("poner_recordatorio", a, True, ["¿qué dice ese correo?"]))


if __name__ == "__main__":
    unittest.main()
