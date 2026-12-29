"""Lo que han hablado, por día, para cuando pregunte «¿de qué hablamos el martes?».

Queda en el PC, un archivo por día. No guarda lo que dijo una visita, ni lo que ella leyó de un correo, un archivo o la
pantalla, ni claves, ni lo que suene a un paciente suyo.
"""

import json
import re
import threading
from datetime import date, datetime, timedelta

import idiomas
import sentido
from comun import DATOS, DIAS, Rechazada, normalizar
from memoria import SECRETOS

CARPETA = DATOS / "charlas"
DURAN = 365                       # días
LARGO, MAX_RESPUESTA = 600, 9000  # letras de cada intervención, y de todo lo que se le entrega a Claude
guardar = True                    # el servidor lo cambia según Ajustes
_PACIENTE = re.compile(r"\b(?:mis?|nuestr[oa]s?) pacientes?\b|\b(?:el|la|una?|est[ea]) paciente (?:de la|del|que)\b|historias? clinicas?|\bcama \d")
_candado = threading.Lock()


def _dias() -> list[date]:
    return sorted(date.fromisoformat(f.stem) for f in CARPETA.glob("????-??-??.jsonl")) if CARPETA.exists() else []


def _del_dia(dia: date) -> list[dict]:
    try:
        lineas = (CARPETA / f"{dia}.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    salida = []
    for linea in lineas:
        try:
            salida.append(json.loads(linea))
        except ValueError:  # se apagó el PC a media línea
            continue
    return salida


def anotar(dijo: str, contesto: str, hizo: list[str] = (), ahora: datetime | None = None) -> None:
    """Una intervención suya y lo que ella le contestó. `contesto` va vacío si era algo privado."""
    dijo, contesto = " ".join(dijo.split())[:LARGO], " ".join(contesto.split())[:LARGO]
    todo = normalizar(f"{dijo} {contesto}")
    if not guardar or not dijo or SECRETOS.search(todo) or _PACIENTE.search(todo):
        return
    ahora = ahora or datetime.now()
    linea = {"hora": f"{ahora:%H:%M}", "dijo": dijo, "contesto": contesto} | ({"hizo": list(dict.fromkeys(hizo))} if hizo else {})
    with _candado:
        CARPETA.mkdir(parents=True, exist_ok=True)
        nuevo = not (archivo := CARPETA / f"{ahora.date()}.jsonl").exists()
        with archivo.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")
        if nuevo:
            for viejo in _dias():
                if (ahora.date() - viejo).days > DURAN:
                    (CARPETA / f"{viejo}.jsonl").unlink(missing_ok=True)


def _fecha(texto: str, si_no: date) -> date:
    if not texto.strip():
        return si_no
    try:
        return date.fromisoformat(texto.strip()[:10])
    except ValueError:
        raise Rechazada("Da las fechas así: 2026-12-24.") from None


def _raices(texto: str) -> set[str]:
    return {p[:5] for p in re.findall(r"\w{4,}|\d+", normalizar(texto))}


def _escrita(dia: date, charla: list[dict]) -> str:
    lineas = [f"[{DIAS[dia.weekday()]} {dia}]"]
    for c in charla:
        hizo = f" (hiciste: {', '.join(c['hizo'])})" if c.get("hizo") else ""
        lineas.append(f"{c['hora']} Dijo: {c['dijo']}{hizo}" + (f"\n      Contestaste: {c['contesto']}" if c["contesto"] else ""))
    return "\n".join(lineas)


def _para_comparar(c: dict) -> str:
    return f"{c['dijo']} {c['contesto']}"


def textos() -> list[str]:
    return [_para_comparar(c) for dia in _dias() for c in _del_dia(dia)]


def _parecidas(dias: list[date], tema: str) -> list[tuple[date, list[dict]]]:
    """Las tres intervenciones que más se acercan al tema aunque no lo nombren, cada una con su vecindad."""
    todas = [(dia, n) for dia in dias for n in range(len(_del_dia(dia)))]
    cerca = sentido.cercania("charlas", [_para_comparar(c) for dia in dias for c in _del_dia(dia)], tema)
    if cerca is None:
        return []
    tocan: dict[date, set[int]] = {}
    for i in (-cerca).argsort()[:3].tolist():
        dia, n = todas[i]
        tocan.setdefault(dia, set()).update({n - 1, n, n + 1})
    return [(dia, [c for n, c in enumerate(_del_dia(dia)) if n in tocan[dia]]) for dia in sorted(tocan)]


def recordar_charlas(desde: str, hasta: str, tema: str) -> str:
    hoy, dias = date.today(), _dias()
    if not dias:
        return "Todavía no hay charlas guardadas." if guardar else "No estás guardando las charlas: está apagado en Ajustes."
    a = _fecha(desde, dias[0])
    b = _fecha(hasta, hoy if not desde.strip() else a)
    buscadas, elegidos = _raices(tema), []
    for dia in (d for d in dias if min(a, b) <= d <= max(a, b)):
        charla = _del_dia(dia)
        if buscadas:  # lo que lo nombra, con lo de antes y lo de después para que se entienda
            tocan = {n for n, c in enumerate(charla) if len(buscadas & _raices(c["dijo"] + " " + c["contesto"])) * 2 >= len(buscadas)}
            charla = [c for n, c in enumerate(charla) if tocan & {n - 1, n, n + 1}]
        if charla:
            elegidos.append((dia, charla))
    aviso = ""
    if not elegidos and buscadas and (elegidos := _parecidas([d for d in dias if min(a, b) <= d <= max(a, b)], tema)):
        aviso = "[Nada lo nombra con esas palabras. Esto es lo más parecido que hay; si no es de eso, di que no lo recuerdas]\n\n"
    if not elegidos:
        cerca = sorted(dias, key=lambda d: abs((d - a).days))[:3]
        return (f"No hay nada guardado de eso. Las charlas se guardan desde el {idiomas.fecha(datetime(*dias[0].timetuple()[:3]))}; "
                f"los días más cercanos con charla son {', '.join(map(str, sorted(cerca)))}.")
    partes, largo = [], 0
    for dia, charla in reversed(elegidos):  # si no cabe todo, lo más reciente
        parte = _escrita(dia, charla)
        if largo + len(parte) > MAX_RESPUESTA:
            if not partes:
                partes.append(f"[{dia}: solo cabe el final de ese día]\n…{parte[-MAX_RESPUESTA:]}")
            else:
                partes.append(f"[Hay más, desde el {elegidos[0][0]}. Pide menos días, o un tema]")
            break
        partes.append(parte)
        largo += len(parte)
    return aviso + "\n\n".join(reversed(partes))


def hace_poco(ahora: datetime | None = None, horas: int = 6, cuantas: int = 12, letras: int = 3500) -> str:
    """Lo último que hablaron, para seguir el hilo aunque el programa se haya cerrado y abierto."""
    ahora, salen, largo = ahora or datetime.now(), [], 0
    if not guardar:
        return ""
    for dia in (ahora.date(), ahora.date() - timedelta(days=1)):
        for c in reversed(_del_dia(dia)):
            if ahora - datetime.fromisoformat(f"{dia} {c['hora']}") > timedelta(hours=horas) or len(salen) == cuantas:
                return "\n".join(reversed(salen))
            linea = f"{c['hora']} Dijo: {c['dijo'][:400]}" + (f" (hiciste: {', '.join(c['hizo'][:8])})" if c.get("hizo") else "") + (f" / Contestaste: {c['contesto'][:300]}" if c["contesto"] else "")
            if (largo := largo + len(linea)) > letras:
                return "\n".join(reversed(salen))
            salen.append(linea)
    return "\n".join(reversed(salen))


def olvidar_charlas(desde: str, hasta: str) -> str:
    """Borra días enteros. Sin fechas, todo."""
    dias = _dias()
    if not dias:
        return "No había charlas guardadas."
    a = _fecha(desde, dias[0])
    b = _fecha(hasta, date.today() if not desde.strip() else a)
    with _candado:
        borrados = [d for d in dias if min(a, b) <= d <= max(a, b)]
        for d in borrados:
            (CARPETA / f"{d}.jsonl").unlink(missing_ok=True)
    sentido.olvidar("charlas", textos())
    if not borrados:
        raise Rechazada("De esos días no hay nada guardado.")
    return f"Borraste lo que hablaron {'el ' + str(borrados[0]) if len(borrados) == 1 else f'en {len(borrados)} días'}."
