"""Accès Windows : fenêtre au premier plan, inactivité clavier/souris, instance unique."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

ERROR_ALREADY_EXISTS = 183
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _LastInput(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]


def secondes_inactif() -> int:
    """Secondes depuis la dernière action clavier ou souris."""
    li = _LastInput(ctypes.sizeof(_LastInput))
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return 0
    return ((kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) // 1000


def _nom_processus(pid: int) -> str:
    """Nom du processus sans « .exe », comme Get-Process de PowerShell (ex. EXCEL, olk)."""
    nom = ''
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h:
        try:
            tampon = ctypes.create_unicode_buffer(1024)
            taille = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, tampon, ctypes.byref(taille)):
                nom = tampon.value.rsplit('\\', 1)[-1]
        finally:
            kernel32.CloseHandle(h)
    if not nom:
        try:  # processus d'un autre niveau de droits : psutil passe par la liste des processus
            import psutil
            nom = psutil.Process(pid).name()
        except Exception:
            return '?'
    return nom[:-4] if nom.lower().endswith('.exe') else nom


def fenetre_active() -> tuple[int, int, str, str]:
    """(hwnd, pid, processus, titre) de la fenêtre au premier plan ; hwnd = 0 si aucune (écran verrouillé)."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return 0, 0, '', ''
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    n = user32.GetWindowTextLengthW(hwnd)
    tampon = ctypes.create_unicode_buffer(max(n + 1, 1))
    user32.GetWindowTextW(hwnd, tampon, len(tampon))
    return hwnd, pid.value, _nom_processus(pid.value), tampon.value


class InstanceUnique:
    """Verrou nommé (même nom que la version PowerShell : les deux ne tournent jamais ensemble)."""

    def __init__(self, nom: str):
        self.handle = kernel32.CreateMutexW(None, False, nom)
        self.deja_lancee = ctypes.get_last_error() == ERROR_ALREADY_EXISTS


class Signal:
    """Événement nommé : un second lancement demande à l'instance en place d'afficher sa fenêtre."""

    def __init__(self, nom: str):
        self.handle = kernel32.CreateEventW(None, False, False, nom)  # remise à zéro automatique

    def envoyer(self) -> None:
        kernel32.SetEvent(self.handle)

    def recu(self) -> bool:
        return kernel32.WaitForSingleObject(self.handle, 0) == 0
