"""En qué se le va el tiempo en el PC, con ActivityWatch: actividad.py <acción> [dato]. Todo queda en este PC, en su propia base de datos.

Anota qué programa y qué ventana tiene delante, y si está o no en el PC. No guarda lo que escribe ni lo que ve, ni el título de las ventanas privadas.
"""

import contextlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import psutil

CARPETA = Path.home() / ".lena/programas/ActivityWatch"
SUYO = Path(os.environ["LOCALAPPDATA"]) / "activitywatch"
APAGADA = Path.home() / ".lena/actividad.json"
PUERTO, PERFIL = 5600, []
PROGRAMAS = {"aw-tauri.exe", "aw-watcher-afk.exe", "aw-watcher-window.exe"}
AJUSTES = """port = {puerto}

[autostart]
enabled = false
minimized = true
modules = ["aw-watcher-afk", "aw-watcher-window"]

[updates]
check = false
auto_download = false
"""
VENTANAS = """[aw-watcher-window]
exclude_titles = ["(?i)navegaci[oó]n privada|private browsing|inprivate|inc[oó]gnito", "(?i)contrase[nñ]a|password|bitwarden|keepass"]
"""


def pedir(ruta: str, datos=None):
    r = urllib.request.Request(f"http://127.0.0.1:{PUERTO}/api/0/{ruta}", None if datos is None else json.dumps(datos).encode(), {"Content-Type": "application/json", "Host": f"localhost:{PUERTO}"})
    with urllib.request.urlopen(r, timeout=30) as x:
        return json.load(x)


def prendida() -> bool:
    with contextlib.suppress(OSError, ValueError):
        return "version" in pedir("info")
    return False


def prender(sola: bool = False) -> str:
    if sola and APAGADA.exists():
        return "Está apagada porque lo pidió."
    APAGADA.unlink(missing_ok=True)
    if prendida():
        return "Ya estaba anotando."
    for archivo, texto in ((SUYO / "aw-tauri/config.toml", AJUSTES.format(puerto=PUERTO)), (SUYO / "activitywatch/aw-watcher-window/aw-watcher-window.toml", VENTANAS)):
        if not archivo.exists():
            archivo.parent.mkdir(parents=True, exist_ok=True)
            archivo.write_text(texto, encoding="utf-8")
    subprocess.Popen([CARPETA / "aw-tauri.exe", "--daemon", *PERFIL], cwd=CARPETA, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, creationflags=0x08000000)
    for _ in range(40):
        time.sleep(0.5)
        if prendida():
            return "Anotando desde ahora."
    raise SystemExit("ActivityWatch no arrancó.")


def apagar() -> str:
    APAGADA.write_text(json.dumps({"apagada": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")
    hay = [p for p in psutil.process_iter(["name", "exe"]) if p.info["name"] in PROGRAMAS and str(CARPETA) in (p.info["exe"] or "")]
    for p in hay:
        with contextlib.suppress(psutil.Error):
            p.kill()
    return "Dejó de anotar, y no vuelve a hacerlo hasta que lo pida. Lo de antes sigue guardado."


def periodo(cuando: str) -> tuple[datetime, datetime, str]:
    hoy = date.today()
    c = cuando.strip().lower()
    if c == "semana":
        a, b, dice = hoy - timedelta(days=6), hoy, "Los últimos siete días"
    elif c == "mes":
        a, b, dice = hoy - timedelta(days=29), hoy, "Los últimos treinta días"
    else:
        try:
            a = b = hoy if c == "hoy" else hoy - timedelta(days=1) if c == "ayer" else date.fromisoformat(c)
        except ValueError:
            raise SystemExit("Dime hoy, ayer, semana, mes o una fecha como 2026-12-28.") from None
        dice = {hoy: "Hoy", hoy - timedelta(days=1): "Ayer"}.get(a, str(a))
    inicio = datetime.combine(a, datetime.min.time()).astimezone()
    return inicio, (datetime.combine(b, datetime.min.time()) + timedelta(days=1)).astimezone(), dice


def usado(a: datetime, b: datetime) -> list[tuple[str, str, float]]:
    """(programa, ventana, segundos) de cuando de verdad estaba en el PC."""
    if not prendida():
        raise SystemExit("No está anotando. Se prende con «prender»." if APAGADA.exists() else "ActivityWatch no está abierto; pídeme que lo prenda.")
    q = ['afk = flood(query_bucket(find_bucket("aw-watcher-afk_")));', 'w = flood(query_bucket(find_bucket("aw-watcher-window_")));',
         'w = filter_period_intersect(w, filter_keyvals(afk, "status", ["not-afk"]));', 'RETURN = sort_by_duration(merge_events_by_keys(w, ["app", "title"]));']
    try:
        r = pedir("query/", {"timeperiods": [f"{a.isoformat()}/{b.isoformat()}"], "query": q})[0]
    except OSError:
        raise SystemExit("Todavía no hay nada anotado; acaba de empezar.") from None
    return [(e["data"].get("app", "?").removesuffix(".exe"), " ".join(e["data"].get("title", "").split()), e["duration"]) for e in r]


def tiempo(s: float) -> str:
    m = round(s / 60)
    return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min" if m else "menos de un minuto"


def resumen(cuando: str) -> str:
    a, b, dice = periodo(cuando)
    todo = usado(a, b)
    if not todo:
        return f"{dice}: no hay nada anotado."
    por_programa, por_ventana = defaultdict(float), defaultdict(list)
    for app, titulo, s in todo:
        por_programa[app] += s
        por_ventana[app].append((titulo, s))
    lineas = [f"{dice}: {tiempo(sum(por_programa.values()))} en el PC."]
    for app, s in sorted(por_programa.items(), key=lambda x: -x[1])[:12]:
        if s < 60:
            break
        ventanas = [f"{t[:70]} ({tiempo(x)})" for t, x in por_ventana[app][:4] if x > 120 and t]
        lineas.append(f"- {app}: {tiempo(s)}" + (f" — {'; '.join(ventanas)}" if ventanas else ""))
    return "\n".join(lineas)


def cuanto(texto: str, cuando: str) -> str:
    a, b, dice = periodo(cuando)
    partes, dias, t = [p for p in texto.lower().split(",") if p.strip()], [], a
    while t < min(b, datetime.now().astimezone()):
        s = sum(x for app, titulo, x in usado(t, t + timedelta(days=1)) if any(p.strip() in f"{app} {titulo}".lower() for p in partes))
        dias.append((t.date(), s))
        t += timedelta(days=1)
    total = sum(s for _, s in dias)
    if total < 30:
        return f"{dice}: nada anotado con «{texto}»."
    return f"{dice}, con «{texto}»: {tiempo(total)}." + (" Por día: " + ", ".join(f"{d:%d/%m} {tiempo(s)}" for d, s in dias if s >= 60) + "." if len(dias) > 1 else "")


if __name__ == "__main__":
    que, resto = sys.argv[1], sys.argv[2:]
    print({"prender": prender, "prender_sola": lambda: prender(True), "apagar": apagar, "resumen": resumen, "cuanto": cuanto}[que](*resto))
