"""WhatsApp en Linux: la página, en Zen.

Todo se le pide a la ventana por su nombre, sin traerla al frente ni tocar el mouse.
"""

import subprocess

import botones
import hyprland
from comun import Rechazada, programa, traer_al_frente
from sistema import ZEN

WHATSAPP = "WhatsApp"


def es_zen(ventana: int) -> bool:
    return programa(ventana).startswith("zen")


def _donde(nombre: str) -> tuple[int, str, str] | None:
    """(ventana, su pestaña, la que se estaba viendo). Las que ya la están mostrando van primero."""
    suyas = [c for c in hyprland.clientes() if es_zen(c["id"])]
    for c in sorted(suyas, key=lambda c: nombre not in c["title"]):
        try:
            todas = botones.pestanas(c["id"])
        except Rechazada:
            todas = []
        actual = next((n for n, vista in todas if vista), "")
        if nombre in actual or not todas and nombre in c["title"]:
            return c["id"], actual, actual
        if pestana := next((n for n, _ in todas if nombre in n), ""):
            return c["id"], pestana, actual
    return None


# ---------- WhatsApp ----------

def es_whatsapp(ventana: int) -> bool:
    c = hyprland.cliente(ventana)
    return bool(c and WHATSAPP in c["title"] and (es_zen(ventana) or "whatsapp" in c["class"].lower()))


def abrir_whatsapp() -> None:
    """En Linux no hay aplicación: es la página, en Zen."""
    if hallada := _donde(WHATSAPP):
        ventana, pestana, actual = hallada
        if pestana != actual:
            botones.ir_a_pestana(ventana, pestana)
        traer_al_frente(ventana)
    elif ZEN:
        subprocess.Popen([*ZEN, "https://web.whatsapp.com/"], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        raise Rechazada("Falta instalar Zen para abrir WhatsApp.")
