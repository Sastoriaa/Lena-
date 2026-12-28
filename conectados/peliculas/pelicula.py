"""Pone películas y series del PC en mpv y lo maneja por su canal local, y les busca subtítulos: pelicula.py <acción> [dato] [dato].

Los subtítulos los busca subliminal en sitios públicos: a ellos les llega el nombre del archivo y una huella, nunca el video. Después ffsubsync los
cuadra con lo que se habla.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROGRAMAS = Path.home() / ".lena/programas"
MPV, FFSUBSYNC, SUBLIMINAL = PROGRAMAS / "mpv/mpv.exe", PROGRAMAS / "ffsubsync/ffsubsync.exe", PROGRAMAS / "subliminal/Scripts/subliminal.exe"
CANAL = r"\\.\pipe\lena-mpv"
VIDEOS = {".mkv", ".mp4", ".avi", ".mov", ".webm", ".m4v", ".ts", ".wmv", ".mpg", ".mpeg"}
MAS = []  # las pruebas lo ponen sin pantalla ni sonido
_OCULTO = {"stdin": subprocess.DEVNULL, "creationflags": 0x08000000}


def pedir(*orden, si_cerrado=True):
    """Lo que contesta mpv. Sin él abierto, avisa y sale, o devuelve nada."""
    try:
        with open(CANAL, "r+b", buffering=0) as c:
            c.write(json.dumps({"command": orden, "request_id": 7}).encode() + b"\n")
            resto = b""
            while True:
                trozo = c.read(4096)
                if not trozo:
                    return None
                *lineas, resto = (resto + trozo).split(b"\n")
                for x in lineas:
                    r = json.loads(x)
                    if r.get("request_id") == 7:
                        return r.get("data") if r["error"] == "success" else None
    except OSError:
        if si_cerrado:
            raise SystemExit("No hay ninguna película puesta.") from None
        return None


def reloj(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def estado() -> str:
    nombre = pedir("get_property", "media-title")
    va, dura = pedir("get_property", "time-pos") or 0, pedir("get_property", "duration") or 0
    pistas = pedir("get_property", "track-list") or []
    deja = lambda t: ", ".join(f"{x['id']} {x.get('lang') or '?'}{' ' + x['title'] if x.get('title') else ''}{' (puesto)' if x['selected'] else ''}" for x in pistas if x["type"] == t) or "ninguno"
    return (f"{'En pausa' if pedir('get_property', 'pause') else 'Puesta'}: {nombre}, va en {reloj(va)} de {reloj(dura)}, volumen {pedir('get_property', 'volume'):.0f}. "
            f"Audio: {deja('audio')}. Subtítulos: {deja('sub')}.")


def poner(donde: str, completa: str) -> str:
    p = Path(donde)
    if p.is_dir() and not any(x.suffix.lower() in VIDEOS for x in p.iterdir()):
        raise SystemExit("En esa carpeta no hay videos.")
    if pedir("get_property", "pid", si_cerrado=False):
        pedir("loadfile", str(p))
        pedir("set_property", "pause", False)
    else:
        orden = [MPV, f"--input-ipc-server={CANAL}", "--no-terminal", "--ytdl=no", "--save-position-on-quit", f"--watch-later-dir={Path.home() / '.lena/peliculas'}", "--sub-auto=fuzzy", "--slang=es,spa,es-419,en", "--keep-open=yes",
                 *(["--fullscreen"] if completa == "si" else []), *MAS, "--", str(p)]
        subprocess.Popen(orden, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    for _ in range(40):
        time.sleep(0.25)
        if pedir("get_property", "duration", si_cerrado=False):
            return estado()
    raise SystemExit("mpv no pudo abrir ese archivo.")


def cuadrar(video: str, sub: str) -> str:
    """Corre el subtítulo hasta que coincida con las voces. Si no queda claro, lo deja como estaba."""
    s = Path(sub)
    with tempfile.TemporaryDirectory() as t:
        nuevo = Path(t) / f"listo{s.suffix}"
        r = subprocess.run([FFSUBSYNC, video, "-i", s, "-o", nuevo, "--ffmpeg-path", PROGRAMAS / "FFmpeg/bin", "--skip-sync-on-low-quality"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", **_OCULTO)
        if r.returncode or not nuevo.exists():
            return "No pude cuadrarlo con el audio, así que lo dejé como vino."
        antes = s.with_name(f"{s.stem}.original{s.suffix}")
        if nuevo.read_bytes() == s.read_bytes():
            return "Ya estaba cuadrado con el audio."
        if not antes.exists():
            s.replace(antes)
        s.write_bytes(nuevo.read_bytes())
    pedir("sub-reload", si_cerrado=False)
    return "Lo cuadré con el audio."


def subtitulos(video: str, idioma: str) -> str:
    v = Path(video)
    antes = {x: x.stat().st_mtime for x in v.parent.glob("*.srt")}
    r = subprocess.run([SUBLIMINAL, "--cache-dir", PROGRAMAS / "subliminal/cache", "download", "-l", idioma, "-F", "srt", v], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=os.environ | {"PYTHONUTF8": "1"}, **_OCULTO)
    nuevos = [x for x in v.parent.glob("*.srt") if antes.get(x) != x.stat().st_mtime and x.stem.startswith(v.stem)]
    if not nuevos:
        hay = "ya tiene" in r.stdout or "skipped" in r.stdout.lower() and "0 video" not in r.stdout
        raise SystemExit("Ese video ya trae subtítulos en ese idioma." if hay and any(v.parent.glob(f"{v.stem}*.srt")) else
                         "No encontré subtítulos para ese archivo. Ayuda que se llame como la película, con el año: «Título (2024).mkv».")
    dice = cuadrar(video, str(nuevos[0]))
    if pedir("get_property", "path", si_cerrado=False) == str(v):
        pedir("sub-add", str(nuevos[0]), "select")
    return f"Quedaron en {nuevos[0].name}, al lado del video. {dice}"


def main(que: str, *d: str) -> str:
    if que == "poner":
        return poner(*d)
    if que == "subtitulos":
        return subtitulos(*d)
    if que == "cuadrar":
        return cuadrar(*d)
    if que == "estado":
        return estado()
    pedir("get_property", "pid")
    orden = {"pausar": ("set_property", "pause", True), "seguir": ("set_property", "pause", False), "siguiente": ("playlist-next",), "anterior": ("playlist-prev",),
             "cerrar": ("quit-watch-later",), "ver_subtitulos": ("set_property", "sub-visibility", d == ("si",)), "pantalla_completa": ("set_property", "fullscreen", d == ("si",)),
             "otro_audio": ("cycle", "audio"), "otros_subtitulos": ("cycle", "sub")}
    if que == "adelantar":
        pedir("seek", float(d[0]), "relative")
    elif que == "ir_al_minuto":
        pedir("seek", float(d[0]) * 60, "absolute")
    elif que == "volumen":
        pedir("set_property", "volume", max(0, min(130, float(d[0]))))
    else:
        pedir(*orden[que])
    if que == "cerrar":
        return "Cerrada. La próxima vez sigue donde iba."
    time.sleep(0.4)
    return estado()


if __name__ == "__main__":
    print(main(*sys.argv[1:]))
