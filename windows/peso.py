"""Pedirle a Windows que un programa ocupe menos y vaya después de los demás."""

import contextlib
import ctypes
from ctypes import wintypes

import psutil

kernel32 = ctypes.WinDLL("kernel32")
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = wintypes.DWORD, wintypes.BOOL, wintypes.DWORD
kernel32.K32EmptyWorkingSet.argtypes = kernel32.CloseHandle.argtypes = wintypes.HANDLE,


def soltar(pid: int) -> None:
    """Devuelve la memoria que no está usando ahora mismo. Lo que vuelva a necesitar, Windows se lo trae."""
    if proceso := kernel32.OpenProcess(0x0100 | 0x0400, False, pid):
        kernel32.K32EmptyWorkingSet(proceso)
        kernel32.CloseHandle(proceso)


def despacio(pid: int, si: bool) -> None:
    """Que el juego vaya primero cuando el procesador no alcance para los dos."""
    with contextlib.suppress(psutil.Error):
        psutil.Process(pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS if si else psutil.NORMAL_PRIORITY_CLASS)
