"""Lo que tiene que hacer y en qué se le va el día: tareas, horario y el plan de cada fecha."""

import json
import re
import threading
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher

import avisos
import idiomas
import vuelta
from comun import DATOS, DIAS, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "agenda.json"
VACIA = {"n": 0, "tareas": [], "horario": []}
SEMANA = tuple(normalizar(d) for d in DIAS)
ANTES = 10                   # minutos antes de empezar algo del horario
MANANA, TARDE = 9, 18        # a qué hora le recuerda las tareas de hoy, y lo que le falta
MAX_TAREAS, MAX_BLOQUES = 200, 150
_candado = threading.Lock()


def eventos() -> list[dict]:  # el servidor lo reemplaza: los de Google Calendar que ya trajo, de hoy y los dos días siguientes
    return []


def al_cambiar() -> None:  # y este: que la ventana muestre lo nuevo
    pass


def al_mostrar(dia: date) -> None:  # y este: abre el panel
    pass


def _leer() -> dict:
    return leer_json(ARCHIVO, VACIA)


def _guardar(d: dict) -> None:
    escribir_json(ARCHIVO, d)
    al_cambiar()


def _fecha(texto: str) -> date | None:
    t = normalizar(texto)
    if not t:
        return None
    if t in ("ayer", "hoy", "manana"):
        return date.today() + timedelta(days=("ayer", "hoy", "manana").index(t) - 1)
    try:
        return date.fromisoformat(t[:10])
    except ValueError:
        raise Rechazada("No entendí la fecha. Escríbela como 2026-12-28.") from None


def _hora(texto: str) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d\d)", texto.strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        raise Rechazada("Las horas van como 18:30.")
    return f"{int(m[1]):02d}:{m[2]}"


def _cual(que: str, entre: list[dict]) -> dict:
    """La que más se parece a lo que dijo."""
    buscado = normalizar(que)
    palabras = {p[:5] for p in re.findall(r"\w{4,}", buscado)}

    def parecido(otra: str) -> float:
        if buscado and buscado in otra:
            return 1.0
        comunes = len(palabras & {p[:5] for p in re.findall(r"\w{4,}", otra)}) / len(palabras) if palabras else 0
        letras = SequenceMatcher(None, buscado, otra).ratio()
        return max(comunes + letras / 10, letras if letras > 0.75 else 0)
    mejor = max(((parecido(normalizar(x["que"])), -i) for i, x in enumerate(entre)), default=(0, 0))
    if mejor[0] < 0.5:
        raise Rechazada(f"No encontré «{que}». Hay: {'; '.join(x['que'] for x in entre[:15]) or 'nada'}.")
    return entre[-mejor[1]]


def _devolver(que: str, antes: dict) -> None:
    def volver() -> str:
        with _candado:
            _guardar(antes)
        return "Dejé tu agenda como estaba."
    vuelta.anotar(que, volver)


# ---------- Tareas ----------


def abiertas(d: dict | None = None) -> list[dict]:
    """Primero las atrasadas y las de fecha más cercana; al final, las que no tienen."""
    return sorted((t for t in (d or _leer())["tareas"] if not t["hecha"]), key=lambda t: (not t["para"], t["para"], t["n"]))


def _dice(t: dict, hoy: date) -> str:
    if not t["para"]:
        return t["que"]
    dias = (date.fromisoformat(t["para"]) - hoy).days
    cuando = {0: "para hoy", 1: "para mañana"}.get(dias) or (f"atrasada, era para el {t['para']}" if dias < 0
                                                             else f"para el {idiomas.fecha(datetime.fromisoformat(t['para']))}")
    return f"{t['que']} ({cuando})"


def tareas(accion: str, cuales: list[str], para: str) -> str:
    hoy = date.today()
    if accion == "ver":
        lista = abiertas()
        return "\n".join(_dice(t, hoy) for t in lista) or "No tiene tareas pendientes."
    if not cuales:
        raise Rechazada("Falta decir qué tarea.")
    dia = _fecha(para)
    with _candado:
        d = _leer()
        antes = json.loads(json.dumps(d))
        if accion == "agregar":
            if len(abiertas(d)) + len(cuales) > MAX_TAREAS:
                raise Rechazada("Ya hay demasiadas tareas pendientes. Pídele que quite algunas.")
            nuevas = [q for q in (avisos._limpio(c, 150) for c in cuales) if q]
            for que in nuevas:
                d["n"] += 1
                d["tareas"].append({"n": d["n"], "que": que, "para": str(dia or ""), "hecha": ""})
            # Las hechas se guardan un mes, para «¿qué hice esta semana?».
            viejo = str(hoy - timedelta(days=30))
            d["tareas"] = [t for t in d["tareas"] if not t["hecha"] or t["hecha"] > viejo]
            dice = f"Anotado: {'; '.join(nuevas)}" + (f", para {idiomas.fecha(datetime.combine(dia, datetime.min.time()))}." if dia else ".")
        else:
            tocadas = [_cual(c, abiertas(d)) for c in cuales]
            for t in tocadas:
                if accion == "hecha":
                    t["hecha"] = str(hoy)
                elif accion == "quitar":
                    d["tareas"] = [x for x in d["tareas"] if x is not t]
                else:
                    t["para"] = str(dia or "")
            dice = {"hecha": "Hecho", "quitar": "Quité", "cambiar_fecha": "Cambié la fecha de"}[accion] + ": " + "; ".join(t["que"] for t in tocadas) + "."
            if accion == "hecha":
                dice += f" Le quedan {len(abiertas(d))}." if abiertas(d) else " Era la última: no le queda ninguna."
        _guardar(d)
    _devolver("cambiar sus tareas", antes)
    return dice


def marcar(n: int, hecha: bool) -> None:
    """Desde la lista de la ventana."""
    with _candado:
        d = _leer()
        for t in d["tareas"]:
            if t["n"] == n:
                t["hecha"] = str(date.today()) if hecha else ""
        _guardar(d)


# ---------- Horario ----------


def _es_de(b: dict, dia: date) -> bool:
    return b["fecha"] == str(dia) or dia.weekday() in b["dias"] and str(dia) not in b["salvo"]


def _del_calendario(dia: date) -> list[dict]:
    salida = []
    for e in eventos():
        t = avisos._comienzo(e)
        if t is None or avisos._rechazado(e) or (t.date() if isinstance(t, datetime) else t) != dia:
            continue
        fin = avisos._comienzo({"start": e.get("end")})
        salida.append({"que": avisos._limpio(e.get("summary")) or "Evento sin título", "desde": f"{t:%H:%M}" if isinstance(t, datetime) else "",
                       "hasta": f"{fin:%H:%M}" if isinstance(fin, datetime) else "", "de": "calendario"})
    return salida


def plan(dia: date) -> list[dict]:
    """Todo lo que tiene hora ese día: su horario, su calendario y sus recordatorios."""
    suyo = [{k: b[k] for k in ("que", "desde", "hasta")} | {"de": "horario"} for b in _leer()["horario"] if _es_de(b, dia)]
    ya = {(normalizar(b["que"]), b["desde"]) for b in suyo}
    suyo += [e for e in _del_calendario(dia) if (normalizar(e["que"]), e["desde"]) not in ya]
    suyo += [{"que": r["que"], "desde": h, "hasta": "", "de": "recordatorio"} for r, h in avisos.del_dia(dia)]
    return sorted(suyo, key=lambda b: b["desde"])


def _minutos(hora: str) -> int:
    return int(hora[:2]) * 60 + int(hora[3:])


def _se_cruzan(a: dict, b: dict) -> bool:
    if not (a["desde"] and b["desde"] and a["hasta"] and b["hasta"]):
        return False
    (x, y), (u, v) = ((_minutos(c["desde"]), _minutos(c["hasta"])) for c in (a, b))
    y, v = y + 1440 * (y <= x), v + 1440 * (v <= u)  # si pasa de la medianoche
    return x < v and u < y


def _linea(b: dict) -> str:
    hora = f"{b['desde']}–{b['hasta']}" if b["hasta"] else b["desde"] or "todo el día"
    return f"{hora} {b['que']}" + ("" if b["de"] == "horario" else f" ({b['de']})")


def _poner(d: dict, bloques: list[dict], dias: list[str], dia: date | None) -> str:
    if len(d["horario"]) + len(bloques) > MAX_BLOQUES:
        raise Rechazada("Ya hay demasiadas cosas en el horario. Pídele que quite algunas.")
    numeros = [SEMANA.index(normalizar(x)) for x in dias if normalizar(x) in SEMANA]
    dia = None if numeros else dia or date.today()
    hoy = date.today()
    prueba = dia or next(hoy + timedelta(days=i) for i in range(7) if (hoy + timedelta(days=i)).weekday() in numeros)
    choques, puestos = [], []
    for b in bloques:
        que = avisos._limpio(b["que"], 100)
        if not que:
            raise Rechazada("Falta qué va en el horario.")
        nuevo = {"que": que, "desde": _hora(b["desde"]), "hasta": _hora(b["hasta"]) if b["hasta"].strip() else ""}
        choques += [f"{que} se cruza con {otro['que']} ({otro['desde']}–{otro['hasta']})" for otro in plan(prueba) + puestos if _se_cruzan(nuevo, otro)]
        puestos.append(nuevo)
        d["n"] += 1
        d["horario"].append(nuevo | {"n": d["n"], "dias": numeros, "fecha": "" if numeros else str(dia), "salvo": []})
    d["horario"] = [b for b in d["horario"] if b["dias"] or b["fecha"] >= str(hoy - timedelta(days=30))]
    cuando = "cada " + ", ".join(DIAS[n] for n in numeros) if numeros else idiomas.fecha(datetime.combine(dia, datetime.min.time()))
    return f"Quedó en su horario, {cuando}: " + "; ".join(_linea(b | {"de": "horario"}) for b in puestos) + "." \
        + (f" Ojo, díselo: {'; '.join(choques)}." if choques else "")


def _quitar(d: dict, bloques: list[dict], dias: list[str], dia: date | None) -> str:
    quitados = []
    for b in bloques:
        elegibles = [x for x in d["horario"] if (not dia or _es_de(x, dia)) and (not dias or set(x["dias"]) & {SEMANA.index(normalizar(y)) for y in dias})]
        x = _cual(b["que"], elegibles)
        if dia and x["dias"]:  # solo esa vez: los demás días sigue igual
            x["salvo"] = [*x["salvo"][-30:], str(dia)]
            quitados.append(f"{x['que']}, solo el {dia}")
        else:
            d["horario"].remove(x)
            quitados.append(x["que"])
    return "Quité del horario: " + "; ".join(quitados) + "."


def horario(accion: str, bloques: list[dict], dias: list[str], fecha: str) -> str:
    dia = _fecha(fecha)
    if accion == "ver":
        hoy = date.today()
        if dia or not dias:
            return f"{idiomas.fecha(datetime.combine(dia or hoy, datetime.min.time()))}:\n" + ("\n".join(map(_linea, plan(dia or hoy))) or "Nada con hora.")
        cuales = [hoy + timedelta(days=i) for i in range(7) if SEMANA[(hoy + timedelta(days=i)).weekday()] in map(normalizar, dias)]
        return "\n\n".join(f"{DIAS[c.weekday()]}:\n" + ("\n".join(map(_linea, plan(c))) or "libre") for c in cuales)
    if accion == "mostrar":
        al_mostrar(dia or date.today())
        return "Ya lo ve en tu ventana."
    if not bloques:
        raise Rechazada("Falta decir qué va en el horario y a qué hora.")
    with _candado:
        d = _leer()
        antes = json.loads(json.dumps(d))
        dice = (_poner if accion == "poner" else _quitar)(d, bloques, dias, dia)
        _guardar(d)
    _devolver("cambiar su horario", antes)
    return dice


def quitar_bloque(n: int, dia: date) -> None:
    """Desde la ventana. Si es de cada semana, solo ese día: una equis no puede borrar la clase de todo el semestre."""
    with _candado:
        d = _leer()
        antes = json.loads(json.dumps(d))
        for b in [b for b in d["horario"] if b["n"] == n]:
            if b["dias"]:
                b["salvo"] = [*b["salvo"][-30:], str(dia)]
            else:
                d["horario"].remove(b)
        _guardar(d)
    _devolver("quitar eso del horario", antes)


# ---------- Lo que avisa sola ----------


def _y(cosas: list[str], idioma: str = "es") -> str:
    cosas = [idiomas.cita(c) for c in cosas] if idioma == "en" else cosas
    if len(cosas) > 4:
        cosas = [*cosas[:3], f"{len(cosas) - 3} more" if idioma == "en" else f"{len(cosas) - 3} más"]
    return cosas[0] if len(cosas) == 1 else ", ".join(cosas[:-1]) + (" and " if idioma == "en" else " y ") + cosas[-1]


def clave_tareas(dia: date, parte: str) -> str:
    return f"tareas|{dia}|{parte}"


def por_avisar(ahora: datetime, idioma: str = "es") -> list[avisos.Aviso]:
    d, hoy, en, salida = _leer(), ahora.date(), idioma == "en", []
    for b in d["horario"]:
        if not _es_de(b, hoy):
            continue
        t = datetime.combine(hoy, datetime.strptime(b["desde"], "%H:%M").time())
        falta = (t - ahora).total_seconds() / 60
        if -2 < falta <= ANTES:
            if en:
                texto = f"In {round(falta)} minutes: {idiomas.cita(b['que'])}." if falta >= 1.5 else f"It's time: {idiomas.cita(b['que'])}."
            else:
                texto = f"En {round(falta)} minutos te toca: {b['que']}." if falta >= 1.5 else f"Ya te toca: {b['que']}."
            salida.append(avisos.Aviso(f"horario|{b['n']}|{hoy}", texto, f"le avisó de su horario: {b['que']}, a las {b['desde']}", tipo="hora"))
    para = {dia: [t["que"] for t in abiertas(d) if t["para"] and (t["para"] <= str(dia) if dia == hoy else t["para"] == str(dia))]
            for dia in (hoy, hoy + timedelta(days=1))}
    de_hoy, de_manana = para.values()
    if MANANA <= ahora.hour < TARDE and de_hoy:
        texto = f"On your list for today: {_y(de_hoy, idioma)}." if en else f"Para hoy tienes pendiente: {_y(de_hoy)}."
        salida.append(avisos.Aviso(clave_tareas(hoy, "manana"), texto, "le recordó sus tareas de hoy"))
    if ahora.hour >= TARDE and (de_hoy or de_manana):
        if en:
            partes = ([f"still left for today: {_y(de_hoy, idioma)}"] if de_hoy else []) + ([f"for tomorrow: {_y(de_manana, idioma)}"] if de_manana else [])
        else:
            partes = ([f"te falta para hoy: {_y(de_hoy)}"] if de_hoy else []) + ([f"para mañana tienes: {_y(de_manana)}"] if de_manana else [])
        texto = ". ".join(p[0].upper() + p[1:] for p in partes) + "."
        salida.append(avisos.Aviso(clave_tareas(hoy, "tarde"), texto, "le recordó lo que le falta de hoy y lo de mañana"))
    return salida


def para_la_ventana(dia: date) -> dict:
    """Lo que muestra el panel «Mi día»."""
    d, hoy = _leer(), date.today()
    suyos = {(b["que"], b["desde"]): b for b in d["horario"] if _es_de(b, dia)}
    bloques = [b | {"n": suyos[b["que"], b["desde"]]["n"] if b["de"] == "horario" else 0} for b in plan(dia)]
    lista = [{"n": t["n"], "que": t["que"], "hecha": bool(t["hecha"]), "atrasada": bool(t["para"]) and t["para"] < str(hoy) and not t["hecha"],
              "para": "" if not t["para"] else "Para hoy" if t["para"] == str(hoy) else "Para mañana" if t["para"] == str(hoy + timedelta(days=1))
              else idiomas.fecha(datetime.fromisoformat(t["para"]))}
             for t in [*abiertas(d), *(t for t in d["tareas"] if t["hecha"] == str(hoy))]]
    return {"dia": str(dia), "titulo": ("Hoy, " if dia == hoy else "Mañana, " if dia == hoy + timedelta(days=1) else "")
            + idiomas.fecha(datetime.combine(dia, datetime.min.time())), "bloques": bloques, "tareas": lista}
