"""Lo que Linux hace por Lena: programas, carpetas, papelera, portapapeles, volumen, música, energía y claves."""

import configparser
import contextlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import hyprland
from comun import Rechazada, correr, normalizar, programa

NOMBRE = "Linux"
CONSOLA = "bash"
EXPLORADOR = {"dolphin", "nautilus", "thunar", "nemo", "caja", "pcmanfm", "pcmanfm-qt", "files", "cosmic-files"}
CASA = Path.home()


def lanzar(*orden: str | Path) -> None:
    """Lo abre y lo suelta: sigue abierto aunque ella se cierre."""
    try:
        subprocess.Popen([str(o) for o in orden], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise Rechazada(f"Falta instalar {orden[0]}.") from e


# ---------- Programas, carpetas y archivos ----------

# Vacío si no está instalado: entonces se usa el navegador predeterminado.
ZEN = [r for n in ("zen-browser", "zen", "zen-twilight") if (r := shutil.which(n))][:1] or \
    [str(p) for d in (Path("/var/lib/flatpak"), CASA / ".local/share/flatpak") if (p := d / "exports/bin/app.zen_browser.zen").exists()][:1]


def carpetas() -> dict[str, Path]:
    nombres = {"Escritorio": ("DESKTOP", "Desktop"), "Documentos": ("DOCUMENTS", "Documents"), "Descargas": ("DOWNLOAD", "Downloads"),
               "Imágenes": ("PICTURES", "Pictures"), "Música": ("MUSIC", "Music"), "Videos": ("VIDEOS", "Videos")}
    ajustes = Path(os.environ.get("XDG_CONFIG_HOME") or CASA / ".config", "user-dirs.dirs")
    texto = ajustes.read_text(encoding="utf-8") if ajustes.is_file() else ""  # el idioma del sistema cambia los nombres
    dichas = dict(re.findall(r'^XDG_(\w+)_DIR="(.*)"', texto, re.M))
    return {n: Path(dichas.get(clave, f"$HOME/{siempre}").replace("$HOME", str(CASA))) for n, (clave, siempre) in nombres.items()}


def aplicaciones() -> dict[str, str]:
    """{nombre: cómo abrirla}"""
    raices = [os.environ.get("XDG_DATA_HOME") or CASA / ".local/share", CASA / ".local/share/flatpak/exports/share",
              *(os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"), "/var/lib/flatpak/exports/share"]
    halladas, vistas = {}, set()
    for raiz in raices:
        for p in sorted(Path(raiz, "applications").rglob("*.desktop")):
            if p.name in vistas:  # la de la persona tapa a la del sistema
                continue
            vistas.add(p.name)
            ficha = configparser.ConfigParser(interpolation=None, strict=False, delimiters="=", comment_prefixes="#")
            ficha.optionxform = str
            try:
                ficha.read_string(p.read_text(encoding="utf-8", errors="replace"))
                f = ficha["Desktop Entry"]
            except (OSError, KeyError, configparser.Error):
                continue
            if f.get("Type", "Application") == "Application" and "true" not in (f.get("NoDisplay"), f.get("Hidden")):
                if nombre := f.get("Name[es_CO]") or f.get("Name[es]") or f.get("Name"):
                    halladas.setdefault(nombre, str(p))
    return halladas


def abrir_app(cual: str) -> None:
    lanzar("gio", "launch", cual)


def con_que(_p: Path, con: str = "") -> str:
    """El programa que pidió, si pidió alguno. Aquí el sistema siempre sabe con cuál abrir lo demás."""
    if not con:
        return ""
    buscado, hay = normalizar(con), aplicaciones()
    if cual := min((n for n in hay if buscado in normalizar(n)), key=len, default=""):
        return cual
    raise Rechazada(f"No encontré un programa llamado «{con}».")


def abrir(que: str | Path, con: str = "") -> None:
    """Un archivo, una carpeta o una dirección. Sin `con`, con el programa de siempre."""
    if con:
        lanzar("gio", "launch", aplicaciones()[con_que(Path(que), con)], que)
    else:
        lanzar("xdg-open", que)


def bajado(p: Path) -> bool:
    """Si vino de internet, y pudo escribirlo cualquiera. Los navegadores le dejan una marca."""
    with contextlib.suppress(OSError):
        if "user.xdg.origin.url" in os.listxattr(p):
            return True
    return p.is_relative_to(carpetas().get("Descargas", p))


def a_la_papelera(p: Path) -> None:
    correr(["gio", "trash", "--", str(p)])


def de_la_papelera(p: Path) -> bool:
    """La devuelve a su sitio. Al lado de cada cosa queda una ficha con dónde estaba y cuándo se borró."""
    from urllib.parse import unquote

    raiz, halladas = Path(os.environ.get("XDG_DATA_HOME") or CASA / ".local/share", "Trash"), []
    for ficha in (raiz / "info").glob("*.trashinfo"):
        with contextlib.suppress(OSError):
            datos = dict(re.findall(r"^(Path|DeletionDate)=(.*)$", ficha.read_text(encoding="utf-8", errors="replace"), re.M))
            if unquote(datos.get("Path", "")) == str(p):
                halladas.append((datos.get("DeletionDate", ""), ficha))
    for _, ficha in sorted(halladas, reverse=True):
        guardada = raiz / "files" / ficha.name.removesuffix(".trashinfo")
        if guardada.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(guardada, p)
            ficha.unlink(missing_ok=True)
            return True
    return False


def ejecutar(comando: str) -> tuple[int, str]:
    return correr(["bash", "-c", comando])


def extraer(p: Path, carpeta: Path) -> bool:
    return correr(["bsdtar", "-xf", str(p), "-C", str(carpeta)], 600)[0] == 0


def oficina_a_pdf(p: Path, tipo: str, salida: Path) -> bool:
    if not (oficina := shutil.which("soffice") or shutil.which("libreoffice")):
        raise Rechazada("Falta instalar LibreOffice para pasarlo a PDF.")
    with tempfile.TemporaryDirectory() as d:  # con ajustes aparte, para que no estorbe si ya está abierto
        correr([oficina, f"-env:UserInstallation={Path(d, 'ajustes').as_uri()}", "--headless", "--convert-to", "pdf", "--outdir", d, str(p)], 120)
        hecho = Path(d, p.stem + ".pdf")
        if hecho.is_file():
            shutil.move(hecho, salida)
        return salida.is_file()


# ---------- Portapapeles ----------

_TIPOS = "text/uri-list", "text/plain;charset=utf-8", "text/plain", "image/png"


def _pegar(tipo: str) -> bytes:
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        r = subprocess.run(["wl-paste", "--no-newline", "--type", tipo], capture_output=True, timeout=5)
        return r.stdout if not r.returncode else b""
    return b""


def _tipos() -> list[str]:
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        return subprocess.run(["wl-paste", "--list-types"], capture_output=True, timeout=5, text=True).stdout.split("\n")
    return []


def _copiar(datos: bytes, tipo: str = "") -> None:
    orden = ["wl-copy", *(["--type", tipo] if tipo else [])] if datos else ["wl-copy", "--clear"]
    try:  # se queda sirviendo lo copiado: si heredara la salida, esto no terminaría nunca
        r = subprocess.run(orden, input=datos, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except FileNotFoundError as e:
        raise Rechazada("Falta instalar wl-clipboard para usar el portapapeles.") from e
    if r.returncode:
        raise Rechazada("El escritorio no dejó usar el portapapeles.")


@contextlib.contextmanager
def _prestado():
    """Al salir, el portapapeles queda como estaba."""
    hay = _tipos()
    tipo = next((t for t in _TIPOS if t in hay), "")
    antes = _pegar(tipo) if tipo else b""
    try:
        yield
    finally:
        _copiar(antes, tipo)


def _lista(rutas: list[Path]) -> bytes:
    return "".join(p.absolute().as_uri() + "\r\n" for p in rutas).encode()


def copiado() -> str:
    return _pegar("text").decode("utf-8", "replace")


def copiar(texto: str) -> None:
    _copiar(texto.encode())


@contextlib.contextmanager
def en_el_portapapeles(rutas: list[Path]):
    """Los deja como si los hubiera copiado, y al final devuelve lo que tenía."""
    with _prestado():
        _copiar(_lista(rutas), "text/uri-list")
        yield


def lo_que_copie(pulsar) -> str:
    """El texto que se copia con `pulsar`. Lo que tenía copiado queda como estaba."""
    with _prestado():
        _copiar(b"")
        pulsar()
        limite = time.monotonic() + 1.2
        while time.monotonic() < limite:
            time.sleep(0.1)
            if texto := copiado().strip():
                return texto
    return ""


def _rutas(lista: bytes) -> list[Path]:
    from urllib.parse import unquote, urlsplit
    partes = (urlsplit(u) for u in lista.decode("utf-8", "replace").splitlines() if u.startswith("file:"))
    return [Path(unquote(u.path)) for u in partes]


def seleccion(ventana: int) -> list[Path]:
    """Lo que tiene marcado en esa ventana de archivos: se copia, se mira y se devuelve el portapapeles a como estaba."""
    if not ventana or programa(ventana) not in EXPLORADOR:
        return []
    with _prestado():
        _copiar(b"")
        hyprland.hacer(f'hl.dsp.send_shortcut({{ mods = "CTRL", key = "C", {hyprland.cual(ventana)} }})')
        limite = time.monotonic() + 1.2
        while time.monotonic() < limite:
            time.sleep(0.1)
            if "text/uri-list" in _tipos():
                return _rutas(_pegar("text/uri-list"))
    return []


# ---------- Sonido y música ----------

_PARLANTES = "@DEFAULT_AUDIO_SINK@"


def volumen(porcentaje: int | None = None) -> int:
    """Lo pone, si se da, y dice en cuánto está."""
    if porcentaje is not None:
        correr(["wpctl", "set-mute", _PARLANTES, "0"], 5)
        correr(["wpctl", "set-volume", _PARLANTES, f"{porcentaje}%"], 5)
    hallado = re.search(r"Volume: ([\d.]+)", correr(["wpctl", "get-volume", _PARLANTES], 5)[1])
    if not hallado:
        raise Rechazada("No pude cambiar el volumen.")
    return round(float(hallado[1]) * 100)


def mover_volumen(accion: str) -> None:
    """Diez puntos, o silenciar y volver."""
    if accion == "silenciar":
        codigo, _ = correr(["wpctl", "set-mute", _PARLANTES, "toggle"], 5)
    else:
        codigo, _ = correr(["wpctl", "set-volume", "-l", "1", _PARLANTES, "10%" + ("+" if accion == "subir_volumen" else "-")], 5)
    if codigo:
        raise Rechazada("No pude cambiar el volumen.")


def multimedia(orden: str) -> bool:
    if not shutil.which("playerctl"):
        raise Rechazada("Falta instalar playerctl para controlar la música.")
    if orden.endswith("_video"):  # a diferencia de una canción, no es de ningún disco
        antes, hacer = ("Playing", "pause") if orden == "pausar_video" else ("Paused", "play")
        lineas = [x.split("\t") for x in correr(["playerctl", "-a", "metadata", "--format", "{{status}}\t{{playerInstance}}\t{{album}}"], 5)[1].splitlines()]
        if cuales := [x[1] for x in lineas if x[0] == antes and not "".join(x[2:]).strip()]:
            return not any(correr(["playerctl", "-p", c, hacer], 5)[0] for c in (cuales if hacer == "pause" else cuales[:1]))
        orden = "pausar" if hacer == "pause" else "reanudar"
    codigo, _ = correr(["playerctl", *{"pausar": ["-a", "pause"], "reanudar": ["play"], "siguiente": ["next"], "anterior": ["previous"]}[orden]], 5)
    return orden == "pausar" or not codigo


# ---------- Configuración y energía ----------

# Hyprland no trae un panel único: se abre el primero que esté instalado.
CONFIGURACION = {
    "inicio": ["systemsettings"], "bluetooth": ["blueman-manager", "systemsettings kcm_bluetooth", "overskride"],
    "wifi_y_red": ["nm-connection-editor", "systemsettings kcm_networkmanagement"], "pantalla": ["nwg-displays", "systemsettings kcm_kscreen"],
    "sonido": ["pavucontrol", "pwvucontrol", "systemsettings kcm_pulseaudio"], "notificaciones": ["systemsettings kcm_notifications"],
    "aplicaciones": ["octopi", "pamac-manager", "plasma-discover"], "fondo_y_colores": ["waypaper", "systemsettings kcm_wallpaper"],
    "actualizaciones": ["octopi", "pamac-manager", "plasma-discover"], "almacenamiento": ["filelight", "baobab"],
    "energia": ["systemsettings kcm_powerdevilprofilesconfig"], "microfono": ["pavucontrol --tab=4", "systemsettings kcm_pulseaudio"],
}
_APAGADO = "lena-apagado"


def configurar(seccion: str) -> str:
    for orden in CONFIGURACION[seccion]:
        if shutil.which(orden.split()[0]):
            lanzar(*orden.split())
            return "Abrí la configuración."
    raise Rechazada(f"No hay instalado ningún programa para configurar {seccion.replace('_', ' ')}.")


def _bloqueado() -> bool:
    return bool((hyprland.leer("locked") or {}).get("locked"))


def bloquear() -> None:
    correr(["loginctl", "lock-session"], 5)
    limite = time.monotonic() + 1.5
    while hyprland.hay() and not _bloqueado():
        if time.monotonic() > limite:
            if not shutil.which("hyprlock"):
                raise Rechazada("No hay instalada una pantalla de bloqueo.")
            return lanzar("hyprlock")
        time.sleep(0.1)


def suspender() -> None:
    lanzar("systemctl", "suspend")


def apagar(reiniciar: bool, segundos: int) -> None:
    cancelar_apagado()
    codigo, salida = correr(["systemd-run", "--user", "--collect", f"--unit={_APAGADO}", f"--on-active={segundos}s",
                             "systemctl", "reboot" if reiniciar else "poweroff"], 10)
    if codigo:
        raise Rechazada(f"Linux no lo permitió: {salida}")


def cancelar_apagado() -> bool:
    return correr(["systemctl", "--user", "stop", f"{_APAGADO}.timer"], 10)[0] == 0


# ---------- Claves ----------

def guardar_secreto(ruta: Path, secreto: str) -> None:
    """Solo lo puede leer esta cuenta de Linux. A diferencia de Windows, no queda cifrado."""
    with contextlib.suppress(FileNotFoundError):
        ruta.unlink()
    with os.fdopen(os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(secreto)


def leer_secreto(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")
