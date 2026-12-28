"""«Buenos días» y «buenas noches»: qué trae el día y cómo cierra, en un solo vistazo. Los datos salen de aquí; ella los cuenta a su manera."""

import json
import time
from datetime import date, datetime, timedelta

import agenda
import avisos
import clima
import dinero
import idiomas
import repaso
from comun import Rechazada


def google() -> tuple[list, list, bool]:  # el servidor lo reemplaza: (eventos, correos, si ya los revisó)
    return [], [], False


def siempre() -> list[str]:  # y este: de quién avisar siempre
    return []


def _clave(dia: date) -> str:
    return f"buenos_dias|{dia}"


def toca(ahora: datetime) -> bool:
    """Si es la primera vez hoy que le da los buenos días."""
    return 4 <= ahora.hour < 13 and _clave(ahora.date()) not in avisos._leer()["dados"]


def _eventos(eventos: list[dict], dia: date) -> list[str]:
    salida = []
    for e in eventos:
        t = avisos._comienzo(e)
        if t is None or avisos._rechazado(e) or (t.date() if isinstance(t, datetime) else t) != dia:
            continue
        que = avisos._limpio(e.get("summary")) or "un evento sin título"
        lugar = avisos._limpio(e.get("location"), 50)
        salida.append((f"a {idiomas.hora(t)}: " if isinstance(t, datetime) else "todo el día: ") + que + (f", en {lugar}" if lugar else ""))
    return salida


def resumen_del_dia() -> str:
    ahora = datetime.now()
    hoy, manana = ahora.date(), ahora.date() + timedelta(days=1)
    eventos, correos, revisado = google()
    d = avisos._leer()
    r: dict = {"hoy_es": idiomas.fecha(ahora), "calendario_de_hoy": _eventos(eventos, hoy) or "nada", "mañana": _eventos(eventos, manana) or "nada"}
    importan = [m for h in correos for m in (h.get("messages") or [])[-1:] if avisos.importa(m, siempre())]
    r["correos_sin_leer_de_personas"] = [{"de": avisos._remitente(m)[1], "asunto": avisos._limpio(m.get("subject"), 100)}
                                         for m in importan if not avisos._es_codigo(m)][:6] or "ninguno"
    if not revisado:
        r["calendario_de_hoy"] = r["mañana"] = r["correos_sin_leer_de_personas"] = "aún no lo has revisado: míralo tú con las herramientas de Google"
    r["recordatorios_de_hoy"] = [f"a {idiomas.hora(t)}: {x['que']}" for x in sorted(d["recordatorios"], key=lambda x: x["cuando"])
                                 if (t := datetime.fromisoformat(x["cuando"])).date() == hoy] or "ninguno"
    if suyo := [agenda._linea(b) for b in agenda.plan(hoy) if b["de"] == "horario"]:
        r["su_horario_de_hoy"] = suyo
    if lista := [agenda._dice(t, hoy) for t in agenda.abiertas() if t["para"] and t["para"] <= str(manana)][:8]:
        r["tareas_que_ya_tocan"] = lista
    if toca := repaso.pendientes(hoy):
        r["para_repasar"] = f"{len(toca)} preguntas que falló otro día, de {', '.join(dict.fromkeys(p['tema'] for p in toca[:4]))}: ofrécele repasarlas"
    try:
        r["clima"] = clima.consultar(donde) if (donde := clima.suya()) else "No sabes su ciudad. Al final, pregúntale de qué ciudad quiere el clima."
    except Rechazada as e:
        r["clima"] = str(e)
    # Ya se lo cuenta aquí: que no se lo vuelva a avisar en un minuto.
    for clave in [_clave(hoy), agenda.clave_tareas(hoy, "manana"), *(f"correo|{m.get('id')}" for m in importan),
                  *(f"evento|{e.get('id')}|{t.isoformat()}|{(t - hoy).days}" for e in eventos if isinstance(t := avisos._comienzo(e), date) and not isinstance(t, datetime))]:
        avisos.anotar_dado(clave, ahora)
    return json.dumps(r, ensure_ascii=False)


# ---------- Al irse a dormir ----------


_cerro = -1e9  # cuándo le contó cómo cierra el día


def cerrando() -> bool:
    """Se está despidiendo: si dice que sí a apagar el PC, no hay que pedirle además que pulse un botón."""
    return time.monotonic() - _cerro < 15 * 60


def _noche(ahora: datetime) -> date:
    """La fecha del día que termina: a la una de la mañana todavía es el de ayer."""
    return (ahora - timedelta(hours=5)).date()


def se_va_a_dormir(ahora: datetime) -> bool:
    """Si es hora de dormir y todavía no cerraron el día."""
    return (ahora.hour >= 20 or ahora.hour < 4) and f"buenas_noches|{_noche(ahora)}" not in avisos._leer()["dados"]


def cierre_del_dia() -> str:
    ahora = datetime.now()
    hoy = _noche(ahora)
    manana, d = hoy + timedelta(days=1), agenda._leer()
    con_hora = [b for b in agenda.plan(manana)]
    r: dict = {"hizo_hoy": [t["que"] for t in d["tareas"] if t["hecha"] == str(hoy)] or "no marcó tareas",
               "le_quedó_pendiente": [t["que"] for t in agenda.abiertas(d) if t["para"] and t["para"] <= str(hoy)][:8] or "nada",
               "mañana_es": idiomas.fecha(datetime.combine(manana, datetime.min.time())), "mañana_con_hora": [agenda._linea(b) for b in con_hora] or "nada",
               "tareas_para_mañana": [t["que"] for t in agenda.abiertas(d) if t["para"] == str(manana)][:8] or "ninguna"}
    if primera := next((b for b in con_hora if b["desde"]), None):
        r["lo_primero_de_mañana"] = f"{primera['que']}, a {idiomas.hora(datetime.strptime(primera['desde'], '%H:%M'))}"
    if dinero.lleva_cuentas(hoy) and not dinero.anoto(hoy):
        r["gastos"] = "Hoy no anotó ninguno: pregúntale de paso si hubo alguno."
    try:
        if donde := clima.suya():
            r["clima"] = clima.consultar(donde)
    except Rechazada:
        pass
    global _cerro
    _cerro = time.monotonic()
    for clave in (f"buenas_noches|{hoy}", agenda.clave_tareas(hoy, "tarde")):
        avisos.anotar_dado(clave, ahora)
    return json.dumps(r, ensure_ascii=False)
