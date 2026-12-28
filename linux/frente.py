"""La ventana que tiene delante, y de qué programa es."""

import time
from pathlib import Path

import hyprland

CONSOLAS = {"kitty", "alacritty", "foot", "footclient", "ghostty", "wezterm", "wezterm-gui", "konsole", "gnome-terminal", "terminal",
            "kgx", "console", "ptyxis", "st", "xterm", "urxvt", "tilix", "terminator", "rio", "warp", "yakuake", "qterminal",
            "xfce4-terminal", "cosmic-term", "contour", "guake"}


def frente() -> int:
    return int((hyprland.leer("activewindow") or {}).get("address", "0"), 16)


def _proceso(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/comm").read_text(encoding="utf-8").strip().lower()
    except OSError:
        return ""


def programa(ventana: int) -> str:
    """Como «zen» o «dolphin». Una consola lo dice siempre, aunque le hayan puesto otro nombre a su ventana."""
    c = hyprland.cliente(ventana)
    if not c:
        return ""
    proceso = _proceso(c["pid"])
    return next((n for n in CONSOLAS if proceso and proceso == n[:15]), "") or hyprland.nombre_de(c) or proceso


def traer_al_frente(ventana: int) -> None:
    c = hyprland.cliente(ventana)
    if c and c["workspace"]["name"].startswith("special:minimizadas"):
        espacio = next((m["activeWorkspace"]["name"] for m in hyprland.monitores() if m["focused"]), "1")
        hyprland.hacer(f"hl.dsp.window.move({{ workspace = {hyprland.texto(espacio)}, {hyprland.cual(ventana)} }})")
    hyprland.hacer(f"hl.dsp.focus({{ {hyprland.cual(ventana)} }})")
    limite = time.monotonic() + 0.6
    while frente() != ventana and time.monotonic() < limite:
        time.sleep(0.02)
