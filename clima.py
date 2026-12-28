"""El clima de hoy y mañana, con Open-Meteo: gratis y sin cuenta. Solo recibe la ciudad, y nada que diga quién pregunta."""

import json
import urllib.parse
import urllib.request

from comun import DATOS, Rechazada

ARCHIVO = DATOS / "ciudad.json"
_CIELO = {0: "despejado", 1: "casi despejado", 2: "algo nublado", 3: "nublado", 45: "con niebla", 48: "con niebla", 51: "con llovizna",
          53: "con llovizna", 55: "con llovizna", 61: "con lluvia suave", 63: "con lluvia", 65: "con lluvia fuerte", 71: "con nieve", 73: "con nieve",
          75: "con nieve fuerte", 80: "con aguaceros", 81: "con aguaceros", 82: "con aguaceros fuertes", 95: "con tormenta", 96: "con tormenta y granizo",
          99: "con tormenta y granizo"}
NO_SE = "No sabes en qué ciudad vive. Pregúntaselo, y después llama a clima con ella y es_la_suya en verdadero."


def _pedir(sitio: str, **datos) -> dict:
    pedido = urllib.request.Request(f"https://{sitio}?{urllib.parse.urlencode(datos)}", headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(pedido, timeout=8) as r:
            return json.load(r)
    except (OSError, ValueError):
        raise Rechazada("El servicio del clima no contestó.") from None


def ubicar(ciudad: str) -> dict:
    hallada = next(iter(_pedir("geocoding-api.open-meteo.com/v1/search", name=ciudad.strip()[:60], count=1, language="es").get("results") or []), None)
    if not hallada:
        raise Rechazada(f"No encontré la ciudad «{ciudad}».")
    lugar = ", ".join(dict.fromkeys(filter(None, (hallada["name"], hallada.get("admin1"), hallada.get("country")))))
    return {"nombre": lugar, "latitud": round(hallada["latitude"], 2), "longitud": round(hallada["longitude"], 2)}  # el centro de la ciudad, no una casa


def suya() -> dict | None:
    try:
        return json.loads(ARCHIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _hora(n: int) -> str:
    return f"las {n % 12 or 12} de la {'mañana' if n < 12 else 'tarde' if n < 19 else 'noche'}".replace("las 1 ", "la 1 ")


def consultar(donde: dict) -> dict:
    r = _pedir("api.open-meteo.com/v1/forecast", latitude=donde["latitud"], longitude=donde["longitud"], timezone="auto", forecast_days=2,
               current="temperature_2m,apparent_temperature,weather_code", hourly="precipitation_probability",
               daily="temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code")
    try:
        ahora, dias, lluvia = r["current"], r["daily"], [p or 0 for p in r["hourly"]["precipitation_probability"]]
        hora = int(ahora["time"][11:13])
        salida = {"ciudad": donde["nombre"], "ahora": {"grados": round(ahora["temperature_2m"]), "se_siente_de": round(ahora["apparent_temperature"]),
                                                       "cielo": _CIELO.get(ahora["weather_code"], "variable")}}
        for n, dia in enumerate(("hoy", "mañana")):
            horas = lluvia[hora:24] if n == 0 else lluvia[24:48]
            tope = max(horas, default=0)
            salida[dia] = {"maxima": round(dias["temperature_2m_max"][n]), "minima": round(dias["temperature_2m_min"][n]),
                           "cielo": _CIELO.get(dias["weather_code"][n], "variable"),
                           "lluvia": f"{tope} % de probabilidad, sobre todo hacia {_hora((hora if n == 0 else 0) + horas.index(tope))}" if tope >= 30 else "poco probable"}
        return salida
    except (KeyError, IndexError, TypeError, ValueError):
        raise Rechazada("El servicio del clima contestó algo que no entiendo.") from None


def clima(ciudad: str, es_la_suya: bool) -> str:
    donde = ubicar(ciudad) if ciudad.strip() else suya()
    if not donde:
        raise Rechazada(NO_SE)
    if ciudad.strip() and es_la_suya:
        ARCHIVO.write_text(json.dumps(donde, ensure_ascii=False), encoding="utf-8")
    return json.dumps(consultar(donde), ensure_ascii=False)
