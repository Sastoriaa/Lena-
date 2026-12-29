"""Con qué programa se abre cada archivo.

Cuando se instala uno nuevo que también sabe abrirlo, Windows deja de decidir y saca «¿Con qué aplicación…?». Aquí se escoge por él:
el que su dueño haya elegido, y si no ha elegido, el de siempre para ese tipo.
"""

import contextlib
import ctypes
import uuid
import winreg
from ctypes import wintypes
from pathlib import Path

from comun import Rechazada, normalizar

ole32, shell32, shlwapi = ctypes.WinDLL("ole32"), ctypes.WinDLL("shell32"), ctypes.WinDLL("shlwapi")
_P = ctypes.POINTER(ctypes.c_void_p)
ole32.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
shell32.SHAssocEnumHandlers.argtypes = wintypes.LPCWSTR, ctypes.c_int, _P
shell32.SHCreateItemFromParsingName.argtypes = wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_char_p, _P

DE_SIEMPRE = {exe: set(tipos.split()) for exe, tipos in {
    "winword.exe": ".doc .docx .docm .dot .dotx .odt .rtf",
    "excel.exe": ".xls .xlsx .xlsm .xlsb .ods .csv .tsv",
    "powerpnt.exe": ".ppt .pptx .pptm .pps .ppsx .odp",
    "notepad.exe": ".txt .md .json .log .srt .vtt .xml .yaml .yml .ini .toml .tex .bib",
    "zen.exe": ".pdf .html .htm .svg",
}.items()}
DE_LENA = "genoffice.exe"  # lo usa ella por dentro: se anotó para todo, y no es donde él trabaja


def _guid(texto: str) -> bytes:
    return uuid.UUID(texto).bytes_le


def _metodo(objeto: ctypes.c_void_p, lugar: int, *tipos):
    tabla = ctypes.cast(objeto, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return lambda *valores: ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *tipos)(tabla[lugar])(objeto, *valores)


def _texto(objeto: ctypes.c_void_p, lugar: int) -> str:
    p = ctypes.c_void_p()
    if _metodo(objeto, lugar, _P)(ctypes.byref(p)) or not p.value:
        return ""
    try:
        return ctypes.wstring_at(p.value)
    finally:
        ole32.CoTaskMemFree(p)


@contextlib.contextmanager
def _programas(tipo: str):
    """[(nombre, ejecutable, si es de los recomendados, el programa)]: los mismos de la ventana «Abrir con»."""
    listo, lista, hallados = ole32.CoInitializeEx(None, 2) >= 0, ctypes.c_void_p(), []
    try:
        if not shell32.SHAssocEnumHandlers(tipo, 0, ctypes.byref(lista)):
            while True:
                uno, cuantos = ctypes.c_void_p(), wintypes.ULONG()
                if _metodo(lista, 3, wintypes.ULONG, _P, ctypes.POINTER(wintypes.ULONG))(1, ctypes.byref(uno), ctypes.byref(cuantos)) or not cuantos.value:
                    break
                hallados.append((_texto(uno, 4), _texto(uno, 3).rsplit("\\", 1)[-1].lower(), _metodo(uno, 6)() == 0, uno))
        yield hallados
    finally:
        for *_, uno in hallados:
            _metodo(uno, 2)()
        if lista:
            _metodo(lista, 2)()
        if listo:
            ole32.CoUninitialize()


def _dato(tipo: str, cual: int) -> str:
    texto, largo = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
    return "" if shlwapi.AssocQueryStringW(0, cual, tipo, "open", texto, ctypes.byref(largo)) else texto.value


def _elegido(tipo: str) -> tuple[str, str]:
    """(ejecutable, nombre) del que su dueño escogió para siempre, si todavía está instalado."""
    for clave in (r"UserChoiceLatest\ProgId", "UserChoice"):
        with contextlib.suppress(OSError), \
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{tipo}\{clave}") as k:
            winreg.QueryValueEx(k, "ProgId")
            exe = _dato(tipo, 2).rsplit("\\", 1)[-1].lower()
            return ("", "") if exe == "openwith.exe" else (exe, _dato(tipo, 4))
    return "", ""


def escoger(tipo: str, hallados: list, con: str, elegido: tuple[str, str] = ("", "")) -> str:
    """El nombre del que toca, o nada si solo Windows sabe cuál es. `con`: el que pidió, si pidió alguno."""
    if con:
        buscado = normalizar(con).removeprefix("microsoft ")
        for sirve in (lambda n, e: n == buscado or e == f"{buscado}.exe", lambda n, e: buscado in n or n in buscado):
            for nombre, exe, *_ in hallados:
                if sirve(normalizar(nombre), exe):
                    return nombre
        raise Rechazada(f"«{con}» no se ofrece para abrir {tipo}. Los que sí: {', '.join(n for n, *_ in hallados)}.")
    if any(elegido):  # aun así Windows vuelve a preguntar cuando aparece otro
        return next((n for n, exe, *_ in hallados if exe == elegido[0] or n == elegido[1]), "")
    for nombre, exe, *_ in hallados:
        if tipo in DE_SIEMPRE.get(exe, ()):
            return nombre
    buenos = sorted((exe == DE_LENA, i, nombre) for i, (nombre, exe, bueno, _) in enumerate(hallados) if bueno)
    if not buenos:
        raise Rechazada(f"En este PC no hay un programa para abrir archivos {tipo or 'sin extensión'}. Si alguno de estos sirve, dilo en `con`: "
                        f"{', '.join(n for n, *_ in hallados)}.")
    return buenos[0][2]


def con_que(p: Path, con: str = "") -> str:
    """El programa con que hay que abrirlo, o nada si solo Windows sabe cuál es."""
    tipo = p.suffix.lower()
    with _programas(tipo or ".") as hallados:
        return escoger(tipo, hallados, con, _elegido(tipo))


def abrir_con(p: Path, nombre: str) -> None:
    with _programas(p.suffix.lower() or ".") as hallados:
        programa = next(uno for n, _, _, uno in hallados if n == nombre)
        item, datos = ctypes.c_void_p(), ctypes.c_void_p()
        try:
            if shell32.SHCreateItemFromParsingName(str(p), None, _guid("43826d1e-e718-42ee-bc55-a1e261c37bfe"), ctypes.byref(item)) \
                    or _metodo(item, 3, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, _P)(
                        None, _guid("b8c0bd9f-ed24-455c-83e6-d5390c4fe8c4"), _guid("0000010e-0000-0000-c000-000000000046"), ctypes.byref(datos)) \
                    or _metodo(programa, 8, ctypes.c_void_p)(datos):
                raise Rechazada(f"{nombre} no quiso abrir {p.name}.")
        finally:
            for x in (datos, item):
                if x:
                    _metodo(x, 2)()
