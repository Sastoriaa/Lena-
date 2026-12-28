"""Convierte un libro o documento en audio, un archivo por capítulo, con la voz del PC: audiolibro.py <carpeta de Lena> <acción> [archivo] [voz]

Trabaja por detrás y con la prioridad más baja. Cada capítulo listo queda guardado: si se apaga el PC, `empezar` otra vez sigue donde iba.
"""

import contextlib
import os
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

LENA = Path(sys.argv[1])
sys.path[:0] = [str(LENA), str(LENA / "windows")]

import numpy as np
import psutil

import comun
import natural
import voz_alta

FFMPEG = comun.DATOS / "programas/FFmpeg/bin/ffmpeg.exe"
SALIDA = Path.home() / "Music/Audiolibros"
ESTADO = comun.DATOS / "audiolibro.json"
VOCES = {"femenina 1": "F1", "femenina 2": "F2", "femenina 3": "F3", "la de lena": "F4", "femenina 5": "F5"}
PASOS = 10
_HZ = 44_100


def nombre_de(texto: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", " ".join(texto.split())).strip(" .")[:80] or "libro"


def en_marcha() -> dict | None:
    d = comun.leer_json(ESTADO, {})
    try:
        return d if d.get("pid") and psutil.Process(d["pid"]).create_time() == d["nacio"] else None
    except psutil.Error:
        return None


def anotar(d: dict) -> None:
    with contextlib.suppress(OSError):  # justo lo estaban leyendo; la próxima vez queda
        comun.escribir_json(ESTADO, d)


def capitulos(libro: voz_alta.Libro) -> list[tuple[str, list[str]]]:
    """Con lo de antes del primero aparte, y si el libro no los trae, en partes de una media hora."""
    cortes = [(c, i) for c, i in libro.capitulos]
    if not cortes or cortes[0][1] > 120:
        cortes.insert(0, ("Inicio" if cortes else "Parte 1", 0))
    if len(cortes) == 1:
        cortes = [(f"Parte {n + 1}", i) for n, i in enumerate(p for k, p in enumerate(_cada(libro, 4500)))]
    fines = [i for _, i in cortes[1:]] + [len(libro.palabras)]
    salida = []
    for (titulo, desde), hasta in zip(cortes, fines):
        inicios = [i for i in libro.parrafos if desde <= i < hasta] or [desde]
        salida.append((titulo, [" ".join(libro.palabras[a:b]) for a, b in zip(inicios, [*inicios[1:], hasta])]))
    return salida


def _cada(libro: voz_alta.Libro, palabras: int) -> list[int]:
    cortes = [0]
    for i in libro.parrafos:
        if i - cortes[-1] >= palabras:
            cortes.append(i)
    return cortes


def frases(parrafo: str) -> list[str]:
    """Pedazos de hasta 280 letras, cortados donde respira."""
    salida = []
    for f in re.split(r"(?<=[.!?…»”])\s+", parrafo):
        while len(f) > 280:
            corte = max(f.rfind(x, 60, 280) for x in ("; ", ": ", ", ", " —", " "))
            corte = corte if corte > 0 else 280
            salida.append(f[:corte + 1].strip())
            f = f[corte + 1:].strip()
        if salida and len(salida[-1]) + len(f) < 160:
            salida[-1] += " " + f
        elif re.search(r"\w", f):
            salida.append(f)
    return [x for x in salida if re.search(r"\w", x)]


def decir(texto: str, voz: str, idioma: str) -> np.ndarray:
    motor = natural._motor()
    audio, _ = motor.synthesize(texto, voice_style=motor.get_voice_style(voice_name=voz), lang=idioma, total_steps=PASOS, speed=1.0)
    return np.asarray(audio, np.float32).squeeze()


def grabar(archivo: Path, titulo: str, parrafos: list[str], voz: str, idioma: str, van, etiquetas: dict) -> None:
    motor, wav = natural._motor(), archivo.with_suffix(".wav.parte")
    calla = lambda s: bytes(2 * int(motor.sample_rate * s))
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(motor.sample_rate)
        w.writeframes(calla(0.6))
        for n, p in enumerate(parrafos):
            for f in frases(p):
                w.writeframes((np.clip(decir(f, voz, idioma), -1, 1) * 32767).astype("<i2").tobytes() + calla(0.22))
            w.writeframes(calla(1.0 if n == 0 and p.startswith(titulo[:20]) else 0.4))
            van(len(p.split()))
    parte = archivo.with_name(archivo.stem + ".parte.mp3")
    orden = [FFMPEG, "-v", "error", "-y", "-f", "wav", "-i", wav, "-af", "loudnorm=I=-18:TP=-2:LRA=11", "-ar", str(_HZ), "-c:a", "libmp3lame", "-q:a", "5", "-id3v2_version", "3"]
    for k, v in etiquetas.items():
        orden += ["-metadata", f"{k}={v}"]
    r = subprocess.run([*orden, parte], capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, creationflags=0x08000000)
    wav.unlink()
    if r.returncode:
        raise RuntimeError(r.stderr[-300:])
    parte.replace(archivo)


def recado(texto: str, contexto: str, archivo: Path | None = None) -> None:
    carpeta = comun.DATOS / "recados"
    carpeta.mkdir(exist_ok=True)
    comun.escribir_json(carpeta / "audiolibros.json", {"texto": texto, "contexto": contexto, "archivo": str(archivo or "")})


def trabajar(origen: Path, voz: str) -> None:
    yo = psutil.Process()
    yo.nice(psutil.IDLE_PRIORITY_CLASS)
    d = {"pid": yo.pid, "nacio": yo.create_time(), "archivo": str(origen), "voz": voz, "titulo": origen.stem, "listos": 0, "de": 0, "hechas": 0, "palabras": 0, "desde": time.time()}
    anotar(d)
    try:
        libro = voz_alta.abrir(origen)
        partes, idioma = capitulos(libro), voz_alta.idioma(libro.palabras)
        carpeta = SALIDA / nombre_de(libro.titulo or origen.stem)
        carpeta.mkdir(parents=True, exist_ok=True)
        d |= {"titulo": libro.titulo or origen.stem, "de": len(partes), "palabras": len(libro.palabras), "carpeta": str(carpeta)}
        nuevas = 0

        def van(cuantas: int) -> None:
            nonlocal nuevas
            nuevas += cuantas
            anotar(d | {"hechas": d["hechas"] + cuantas, "nuevas": nuevas})
            d["hechas"] += cuantas

        for n, (titulo, parrafos) in enumerate(partes, 1):
            archivo = carpeta / f"{n:0{len(str(len(partes)))}d} {nombre_de(titulo)}.mp3"
            if archivo.exists():
                d["hechas"] += sum(len(p.split()) for p in parrafos)
            else:
                grabar(archivo, titulo, parrafos, voz, idioma, van,
                       {"title": titulo, "album": d["titulo"], "artist": libro.autor or "Leído por Lena", "track": f"{n}/{len(partes)}", "genre": "Audiobook"})
            d["listos"] = n
            anotar(d | {"nuevas": nuevas})
        anotar(d | {"pid": 0, "termino": time.time()})
        recado("Ya quedó el audiolibro que me pediste. Está en tu carpeta de Música.", f"terminó de grabar un audiolibro y lo dejó en {carpeta}", carpeta)
    except Exception as e:
        anotar(d | {"pid": 0, "error": str(e)[:300]})
        recado(f"No pude terminar el audiolibro. {e if isinstance(e, comun.Rechazada) else 'Falló a mitad de camino, pero lo que ya estaba quedó guardado.'}", "no pudo terminar un audiolibro")


def horas(minutos: float) -> str:
    return "un minuto" if minutos < 1.5 else f"unos {round(minutos)} minutos" if minutos < 90 else f"unas {minutos / 60:.0f} horas"


def como_va() -> str:
    d, va = comun.leer_json(ESTADO, {}), en_marcha()
    if not d:
        return "No hay ningún audiolibro en camino."
    if not va:
        return f"No está grabando. El último fue «{d['titulo']}»: " + ("quedó completo" if d.get("termino") else f"va en {d['listos']} de {d['de']} capítulos, y si lo vuelve a empezar sigue ahí") \
            + (f". Está en {d['carpeta']}" if d.get("carpeta") else "") + (f". Falló por: {d['error']}" if d.get("error") else "") + "."
    falta = ""
    if va.get("nuevas", 0) > 200:
        falta = f" Le faltan {horas((va['palabras'] - va['hechas']) * (time.time() - va['desde']) / va['nuevas'] / 60)}."
    return f"Grabando «{va['titulo']}»: {va['listos']} de {va['de'] or '…'} capítulos listos, {100 * va['hechas'] // max(1, va['palabras'])} %.{falta} Lo listo ya se puede oír en {va.get('carpeta', SALIDA)}."


def empezar(archivo: str, voz: str) -> str:
    if va := en_marcha():
        raise SystemExit(f"Ya estoy grabando «{va['titulo']}». Primero hay que terminarlo o pararlo.")
    if not natural.disponibles():
        raise SystemExit("Falta la voz del PC, Supertonic.")
    libro = voz_alta.abrir(Path(archivo))  # aquí, para decir de una vez si no se puede leer
    partes = capitulos(libro)
    subprocess.Popen([sys.executable, "-X", "utf8", __file__, str(LENA), "trabajar", archivo, voz], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=0x08000000 | 0x00000200, close_fds=True)
    audio = len(libro.palabras) / 150
    return f"Empecé a grabar «{libro.titulo or Path(archivo).stem}»: {len(partes)} {'capítulo' if len(partes) == 1 else 'capítulos'}, {horas(audio)} de audio. Tarda {horas(audio * 0.45)}, por detrás, y aviso cuando termine."


def parar() -> str:
    if not (va := en_marcha()):
        return "No había ninguno grabándose."
    p = psutil.Process(va["pid"])
    for x in [*p.children(recursive=True), p]:
        x.kill()
    p.wait(5)
    if va.get("carpeta"):
        for resto in Path(va["carpeta"]).glob("*.parte*"):
            resto.unlink(missing_ok=True)
    return f"Paré «{va['titulo']}». Quedaron {va['listos']} de {va['de']} capítulos; si lo pide otra vez, sigue desde ahí."


if __name__ == "__main__":
    que, resto = sys.argv[2], sys.argv[3:]
    try:
        if que == "trabajar":
            trabajar(Path(resto[0]), resto[1])
        else:
            print(empezar(resto[0], VOCES[resto[1]]) if que == "empezar" else parar() if que == "parar" else como_va())
    except comun.Rechazada as e:
        sys.exit(str(e))
