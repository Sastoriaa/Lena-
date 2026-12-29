"""Ventanas, pantalla, portapapeles, dictado, volumen y energía."""

import json
import os
import re
import tempfile
import time
from difflib import SequenceMatcher
from pathlib import Path
from typing import NamedTuple

import documentos
import mano
import sistema
import ventanas
import vuelta
from comun import Imagen, Rechazada, frente, normalizar, traer_al_frente
from sistema import CONFIGURACION  # noqa: F401
from trabajos import libre
from ventanas import MOSTRAR, sin_tocar  # noqa: F401

# ---------- Ventanas ----------


def elegir(nombre: str) -> tuple[int, str, str]:
    abiertas = ventanas.listar()
    buscado = normalizar(nombre)
    if not buscado:
        activa = frente()
        elegida = next((v for v in abiertas if v[0] == activa), None)
        if not elegida:
            raise Rechazada("No hay ninguna ventana activa.")
        return elegida

    def parecido(v) -> float:
        titulo, exe = normalizar(v[1]), v[2].removesuffix(".exe")
        if re.search(rf"\b{re.escape(buscado)}\b", f"{exe} {titulo}"):
            return 1
        return max([SequenceMatcher(None, buscado, x).ratio() for x in (exe, *re.findall(r"\w+", titulo))])

    mejor = max(abiertas, key=parecido, default=None)
    if not mejor or parecido(mejor) < 0.8:
        raise Rechazada(f"No hay ninguna ventana abierta que coincida con «{nombre}».")
    return mejor


def del_usuario() -> int:
    """La ventana que está usando. Si acaba de hablarle o escribirle a Lena, la que tenía antes."""
    ventana = frente()
    if ventana and not ventanas.propia(ventana):
        return ventana
    otra = next((v for v, _, _ in ventanas.listar() if not ventanas.minimizada(v)), 0)
    if not otra:
        raise Rechazada("No hay ninguna ventana abierta.")
    return otra


def ventanas_abiertas() -> str:
    activa = frente()
    return json.dumps([{"titulo": t, "programa": p, "activa": v == activa, "minimizada": ventanas.minimizada(v)}
                       for v, t, p in ventanas.listar()], ensure_ascii=False)


def situacion() -> dict:
    """Si hay alguien frente al PC, y si está en algo donde una voz estorbaría."""
    return {"sin_tocar": sin_tocar(), "en_llamada": ventanas.en_llamada(), "presentando": ventanas.presentando()}


def _como_estaban(antes: list[tuple[int, str]], delante: int):
    """`antes`: cada ventana y cómo estaba, de delante hacia atrás."""
    def volver() -> str:
        abiertas = [(v, como) for v, como in antes if ventanas.abierta(v)]
        if not abiertas:
            raise Rechazada("Esa ventana ya no está abierta.")
        for v, como in reversed(abiertas):
            ventanas.mostrar(v, como)
        if ventanas.abierta(delante) and not ventanas.propia(delante) and not ventanas.minimizada(delante):
            time.sleep(0.2)
            traer_al_frente(delante)
        return ""
    return volver


def al_frente(ventana: int) -> None:
    if ventanas.minimizada(ventana):
        ventanas.mostrar(ventana, "restaurar")
    traer_al_frente(ventana)


def _como_esta(ventana: int) -> str:
    return "minimizar" if ventanas.minimizada(ventana) else "maximizar" if ventanas.maximizada(ventana) else "restaurar"


def controlar_ventana(accion: str, nombre: str) -> str:
    if accion == "mostrar_lo_abierto":
        import aparte
        return aparte.mostrar()
    if accion == "mostrar_escritorio":
        antes, delante = [(v, _como_esta(v)) for v, _, _ in ventanas.listar() if not ventanas.minimizada(v)], frente()
        hecho = ventanas.despejar()
        if antes:
            vuelta.anotar("minimizar todo", _como_estaban(antes, delante))
        return hecho
    ventana, titulo, _ = elegir(nombre)
    vuelta.anotar(f"cerrar «{titulo}»" if accion == "cerrar" else "mover esa ventana",
                  None if accion == "cerrar" else _como_estaban([(ventana, _como_esta(ventana))], frente()))
    if accion == "cerrar":
        ventanas.cerrar(ventana)
        limite = time.monotonic() + 4
        while ventanas.abierta(ventana):
            if time.monotonic() > limite:
                raise Rechazada(f"«{titulo}» sigue abierta; quizá pregunta si guardar los cambios.")
            time.sleep(0.1)
        return f"Cerré «{titulo}»."
    if accion == "traer_al_frente":
        al_frente(ventana)
    else:
        ventanas.mostrar(ventana, accion)
    return f"Hecho con «{titulo}»."


# ---------- Pantalla ----------


class Vista(NamedTuple):
    """La última captura: sobre ella se señala dónde hacer clic."""
    x: int
    y: int
    escala: float  # píxeles de la pantalla por cada uno de la imagen
    ancho: int
    alto: int
    cuando: float


ultima_vista: Vista | None = None


def _fotografiar(zona: str, foto: str) -> tuple[str, int, int, int, int]:
    """Guarda la captura ahí y dice de qué es y qué parte de la pantalla abarca."""
    x, y, ancho, alto = ventanas.pantalla()
    texto = "Toda la pantalla."
    if zona == "ventana_activa":
        titulo, izquierda, arriba, suyo, suya = ventanas.caja(del_usuario())
        derecha, abajo = min(izquierda + suyo, x + ancho), min(arriba + suya, y + alto)
        x, y = max(izquierda, x), max(arriba, y)
        ancho, alto = derecha - x, abajo - y
        texto = f"La ventana «{titulo}»."
    if ancho <= 0 or alto <= 0:
        raise Rechazada("Esa ventana no se ve ahora mismo.")
    ventanas.fotografiar(x, y, ancho, alto, foto)
    return texto, x, y, ancho, alto


def foto_nueva(carpeta: Path, que: str) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    return libre(carpeta / time.strftime(f"{que} %Y-%m-%d %H.%M.%S.png"))


def guardar_captura(zona: str, carpeta: Path) -> Path:
    foto = foto_nueva(carpeta, "Captura")
    _fotografiar(zona, str(foto))
    return foto


def ver_pantalla(zona: str) -> Imagen:
    global ultima_vista
    descriptor, foto = tempfile.mkstemp(".png")
    os.close(descriptor)
    try:
        texto, x, y, ancho, alto = _fotografiar(zona, foto)
        escala = max(1, max(ancho, alto) / documentos.LADO)
        ultima_vista = Vista(x, y, escala, round(ancho / escala), round(alto / escala), time.monotonic())
        return documentos.imagen(foto, f"{texto} La imagen mide {ultima_vista.ancho} × {ultima_vista.alto}: x, y del mouse van sobre ella.")
    finally:
        Path(foto).unlink(missing_ok=True)


# ---------- Portapapeles y dictado ----------

def leer_portapapeles() -> str:
    return sistema.copiado()[:40_000] or "No hay texto copiado."


def copiar_texto(texto: str) -> str:
    if len(texto) > 30_000:
        raise Rechazada("Es demasiado texto para copiarlo de una vez.")
    sistema.copiar(texto)
    return "Quedó copiado, listo para pegar."


_DE_MENSAJE = re.compile(r"mensaje|message|escrib|type|respon|reply|redact|coment")


def _escribir_detras(ventana: int, titulo: str, exe: str, texto: str, enviar: bool, campo: str) -> str:
    import bordes  # estos usan este módulo
    import detras
    import raton
    from mensajes import CUENTALO
    if bordes.juego(ventana):
        raise Rechazada("En los juegos no uso el mouse ni el teclado: el antitrampas podría sancionar la cuenta.")
    if exe in mano.CONSOLAS:
        raise Rechazada("En una consola no escribo por detrás.")
    if exe.startswith("whatsapp"):
        raise Rechazada("Para WhatsApp está enviar_whatsapp.")
    if ventanas.minimizada(ventana):
        raise Rechazada("Esa ventana está minimizada. Restáurala con controlar_ventana primero.")
    campos = [c for c in raton.cosas(ventana, True) if c.tipo == raton.CAMPO]
    de_mensaje = [c for c in campos if _DE_MENSAJE.search(normalizar(c.nombre))]
    if campo:
        cual = raton.elegir(campos, campo)
    elif len(campos) == 1 or len(de_mensaje) == 1:
        cual = (de_mensaje or campos)[0]
    else:
        cual = None
    if not detras.escribir_en(ventana, re.sub(r"\s+", " ", texto), enviar, cual):
        if campos and not cual:
            raise Rechazada(f"Hay varios campos: {' | '.join(c.nombre[:40] for c in campos[:12])}. Di cuál en campo.")
        raise Rechazada("En ese programa no se puede escribir por detrás. Tráelo al frente con controlar_ventana y escribe ahí.")
    return f"Lo escribí{' y lo envié' if enviar else ''} en «{titulo}», sin traer la ventana." + CUENTALO


def escribir_texto(texto: str, enviar: bool, ventana: str = "", campo: str = "") -> str:
    """Teclea donde esté el cursor, o en otra ventana sin traerla. Solo pulsa Intro si se pide enviar."""
    if ventana.strip() and (otra := elegir(ventana))[0] != del_usuario():
        return _escribir_detras(*otra, texto, enviar, campo.strip())
    ventana, titulo, exe = elegir("")  # falla si no hay una ventana del usuario delante
    if enviar and exe in mano.SIN_INTRO:
        raise Rechazada("Ahí no pulso Intro, porque ejecutaría un comando.")
    mano.escribir(re.sub(r"\s+", " ", texto))
    if enviar:
        time.sleep(0.3)  # que el programa termine de recibir las letras
        if frente() != ventana:
            raise Rechazada("Lo escribí, pero cambió la ventana y no lo envié.")
        mano.intro()
        return f"Lo escribí y lo envié en «{titulo}»."
    return f"Lo escribí en «{titulo}»."


# ---------- Sistema ----------

def ajustar_volumen(porcentaje: int) -> str:
    antes = sistema.volumen()
    ahora = sistema.volumen(min(100, max(0, int(porcentaje))))
    vuelta.anotar("cambiar el volumen", lambda: sistema.volumen(antes) and "")
    return f"El volumen quedó al {ahora} %."


def abrir_configuracion(seccion: str) -> str:
    return sistema.configurar(seccion)


def energia(accion: str, minutos: int) -> str:
    segundos = max(0, int(minutos)) * 60
    if accion == "bloquear":
        sistema.bloquear()
        return "Bloqueé el PC."
    if accion == "suspender":
        sistema.suspender()
        return "El PC se está suspendiendo."
    if accion == "cancelar_apagado":
        if not sistema.cancelar_apagado():
            raise Rechazada("No había ningún apagado programado.")
        return "Cancelé el apagado."
    sistema.apagar(accion == "reiniciar", max(segundos, 30))
    vuelta.anotar(f"{accion} el PC", lambda: energia("cancelar_apagado", 0))
    return f"El PC va a {accion} en {minutos} minutos." if segundos else f"El PC va a {accion} en 30 segundos. Dile que si no era eso, diga «cancela»."
