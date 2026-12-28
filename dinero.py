"""En qué se le va la plata: anota gastos y los suma por mes. Todo se queda en el PC."""

import json
import threading
from datetime import date, datetime, timedelta

import agenda
import avisos
import vuelta
from comun import DATOS, MESES, Rechazada, escribir_json, leer_json, normalizar

ARCHIVO = DATOS / "gastos.json"
VACIO = {"n": 0, "gastos": [], "presupuesto": 0}
CATEGORIAS = ("comida", "mercado", "transporte", "estudio", "salud", "casa", "salidas", "ropa", "tecnología", "juegos", "suscripciones",
              "deporte", "regalos", "otros")
_candado = threading.Lock()


def pesos(n: int) -> str:
    return "$" + f"{n:,}".replace(",", ".")


def _mes(dia: date) -> str:
    return f"{dia:%Y-%m}"


def _anterior(mes: str) -> str:
    return _mes(date.fromisoformat(mes + "-01") - timedelta(days=1))


def _nombre(mes: str) -> str:
    return f"{MESES[int(mes[5:]) - 1]} de {mes[:4]}"


def _por_categoria(gastos: list[dict]) -> dict[str, int]:
    suma: dict[str, int] = {}
    for g in gastos:
        suma[g["categoria"]] = suma.get(g["categoria"], 0) + g["valor"]
    return dict(sorted(suma.items(), key=lambda x: -x[1]))


def resumen(periodo: str = "", hoy: date | None = None) -> dict:
    """De un mes («2026-12») o de un día («2026-12-26»); vacío, este mes."""
    hoy, d = hoy or date.today(), leer_json(ARCHIVO, VACIO)
    periodo = periodo or _mes(hoy)
    suyos = [g for g in d["gastos"] if g["dia"].startswith(periodo)]
    r: dict = {"periodo": periodo if len(periodo) > 7 else _nombre(periodo), "total": sum(g["valor"] for g in suyos), "por_categoria": _por_categoria(suyos),
               "ultimos": [{"dia": g["dia"], "en_que": g["en_que"], "valor": pesos(g["valor"])} for g in suyos[-8:]]}
    if len(periodo) == 7:
        antes = _anterior(periodo)
        hasta = f"{antes}-{hoy.day:02d}" if periodo == _mes(hoy) else f"{antes}-31"  # a esta altura del mes pasado, para que se pueda comparar
        r["mes_anterior"] = sum(g["valor"] for g in d["gastos"] if antes <= g["dia"] <= hasta)
        if d["presupuesto"]:
            r["presupuesto"], r["le_queda"] = d["presupuesto"], d["presupuesto"] - r["total"]
    return r


def _contado(r: dict) -> str:
    """El resumen, con la plata ya escrita para decirla."""
    bonito = r | {k: pesos(r[k]) for k in ("total", "mes_anterior", "presupuesto") if k in r} | {"por_categoria": {c: pesos(v) for c, v in r["por_categoria"].items()}}
    if "le_queda" in r:
        bonito["le_queda"] = pesos(r["le_queda"]) if r["le_queda"] >= 0 else f"se pasó por {pesos(-r['le_queda'])}"
    if "mes_anterior" in bonito:
        bonito["mes_anterior_a_esta_altura"] = bonito.pop("mes_anterior")
    return json.dumps(bonito, ensure_ascii=False)


def gastos(accion: str, valor: int, en_que: str, categoria: str, fecha: str) -> str:
    hoy = date.today()
    if accion == "ver":
        periodo = fecha.strip() if len(fecha.strip()) == 7 else str(agenda._fecha(fecha) or "")
        r = resumen(periodo)
        return _contado(r) if r["total"] else f"No hay gastos anotados en {r['periodo']}."
    with _candado:
        d = leer_json(ARCHIVO, VACIO)
        antes = json.loads(json.dumps(d))
        if accion == "presupuesto":
            d["presupuesto"] = max(0, valor)
            dice = f"El presupuesto del mes quedó en {pesos(valor)}." if valor > 0 else "Quité el presupuesto."
        elif accion == "anotar":
            dia = agenda._fecha(fecha) or hoy
            if not 0 < valor < 1_000_000_000:
                raise Rechazada("Falta cuánto gastó, en pesos.")
            if dia > hoy:
                raise Rechazada("Eso todavía no pasa: un gasto es de hoy o de antes.")
            d["n"] += 1
            d["gastos"].append({"n": d["n"], "dia": str(dia), "valor": valor, "en_que": avisos._limpio(en_que, 80) or categoria,
                                "categoria": categoria if categoria in CATEGORIAS else "otros"})
            d["gastos"].sort(key=lambda g: (g["dia"], g["n"]))
            total = sum(g["valor"] for g in d["gastos"] if g["dia"].startswith(_mes(dia)))
            dice = f"Anotado: {pesos(valor)} en {en_que or categoria}. Va en {pesos(total)} este mes."
            if d["presupuesto"] and _mes(dia) == _mes(hoy) and total > d["presupuesto"] * 0.8:
                dice += f" Díselo: {'ya se pasó de' if total > d['presupuesto'] else 'le queda poco de'} su presupuesto de {pesos(d['presupuesto'])}."
        else:
            # El último que coincida: casi siempre corrige lo que acaba de decir.
            buscado = normalizar(en_que)
            g = next((g for g in sorted(d["gastos"], key=lambda g: -g["n"])
                      if (not buscado or buscado in normalizar(f"{g['en_que']} {g['categoria']}")) and (valor <= 0 or g["valor"] == valor)), None)
            if not g:
                raise Rechazada("No encontré ese gasto.")
            d["gastos"].remove(g)
            dice = f"Quité {pesos(g['valor'])} de {g['en_que']}, del {g['dia']}."
        escribir_json(ARCHIVO, d)
    agenda.al_cambiar()

    def volver() -> str:
        with _candado:
            escribir_json(ARCHIVO, antes)
        agenda.al_cambiar()
        return "Dejé los gastos como estaban."
    vuelta.anotar("cambiar sus gastos", volver)
    return dice


def lleva_cuentas(hoy: date) -> bool:
    """Si viene anotando lo que gasta: a quien no lo hace, no se le pregunta."""
    return any(g["dia"] >= str(hoy - timedelta(days=10)) for g in leer_json(ARCHIVO, VACIO)["gastos"])


def anoto(dia: date) -> bool:
    return any(g["dia"] == str(dia) for g in leer_json(ARCHIVO, VACIO)["gastos"])


def por_avisar(ahora: datetime, idioma: str = "es") -> list[avisos.Aviso]:
    """Los primeros días del mes, cómo cerró el anterior. Sin decir cifras en voz alta: puede haber alguien al lado."""
    if ahora.day > 5 or ahora.hour < 9:
        return []
    mes = _anterior(_mes(ahora.date()))
    r = resumen(mes, ahora.date())
    if not r["total"]:
        return []
    en_que = next(iter(r["por_categoria"]))
    texto = f"I've added up your spending for last month. Most of it went to {avisos.idiomas.cita(en_que)}. Ask me if you want the numbers." if idioma == "en" \
        else f"Ya sumé tus gastos de {MESES[int(mes[5:]) - 1]}. En lo que más se te fue es en {en_que}. Si quieres las cuentas, pregúntame."
    return [avisos.Aviso(f"gastos|{mes}", texto, f"le ofreció las cuentas de {mes}; están en gastos, con «ver» y fecha {mes}",
                         f"Total de {_nombre(mes)}: {pesos(r['total'])}")]


def para_la_ventana(dia: date) -> dict:
    """El mes de ese día, para el panel."""
    r = resumen(_mes(dia))
    mayor = max(r["por_categoria"].values(), default=1)
    return {"mes": r["periodo"], "total": pesos(r["total"]) if r["total"] else "", "presupuesto": pesos(r["presupuesto"]) if "presupuesto" in r else "",
            "se_paso": r.get("le_queda", 0) < 0, "categorias": [{"nombre": c, "valor": pesos(v), "parte": round(100 * v / mayor)}
                                                                for c, v in list(r["por_categoria"].items())[:6]]}
