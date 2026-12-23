"""Avant d'ouvrir la fenêtre : une seule instance d'Anyx, et WebView2 bien présent."""

import ctypes
import os
import sys
import time
import webbrowser
import winreg
from ctypes import wintypes

TITRE = "Anyx"
NOM_VERROU = "Local\\Anyx-une-seule-fenetre"
PAGE_WEBVIEW2 = "https://developer.microsoft.com/fr-fr/microsoft-edge/webview2/"
MESSAGE_WEBVIEW2 = (
    "Anyx a besoin de Microsoft Edge WebView2 pour s'afficher, et il n'est pas installé "
    "sur cet ordinateur.\n\nOuvrir la page officielle de Microsoft pour le télécharger ?"
)
_VERSION_VIDE = "0.0.0.0"  # noqa: S104 (une version, pas une adresse réseau)
_CLE_WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_DEJA_PRIS = 183  # ERROR_ALREADY_EXISTS
_RESTAURER = 9  # SW_RESTORE
_OUI = 6  # IDYES
_OUI_NON_ATTENTION = 0x4 | 0x30  # MB_YESNO | MB_ICONWARNING
_LIRE_INFOS_PROCESSUS = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_RAPPEL = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_RAPPEL, wintypes.LPARAM]
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]

_verrou = None  # reste ouvert jusqu'à la fin du programme : c'est lui qui marque « déjà lancé »


def premiere_instance() -> bool:
    """Vrai si aucun autre Anyx ne tourne pour cet utilisateur."""
    global _verrou
    _verrou = _kernel32.CreateMutexW(None, False, NOM_VERROU)
    return ctypes.get_last_error() != _DEJA_PRIS


def ramener_fenetre(delai: float = 5.0) -> bool:
    """Remet au premier plan la fenêtre du premier Anyx, qui s'ouvre peut-être encore."""
    fin = time.monotonic() + delai
    while True:
        fenetre = _fenetre_anyx()
        if fenetre:
            if _user32.IsIconic(fenetre):
                _user32.ShowWindow(fenetre, _RESTAURER)
            _user32.SetForegroundWindow(fenetre)
            return True
        if time.monotonic() >= fin:
            return False
        time.sleep(0.2)


def _fenetre_anyx() -> int | None:
    """La fenêtre « Anyx » d'un programme comme celui-ci, pas un dossier Explorateur nommé Anyx."""
    programme = os.path.normcase(os.path.basename(sys.executable))
    moi = os.getpid()
    trouvees: list[int] = []

    def visiter(fenetre, _parametre):
        titre = ctypes.create_unicode_buffer(64)
        _user32.GetWindowTextW(fenetre, titre, 64)
        if titre.value == TITRE and _user32.IsWindowVisible(fenetre):
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(fenetre, ctypes.byref(pid))
            if pid.value != moi and _nom_du_programme(pid.value) == programme:
                trouvees.append(fenetre)
        return True

    _user32.EnumWindows(_RAPPEL(visiter), 0)
    return trouvees[0] if trouvees else None


def _nom_du_programme(pid: int) -> str:
    processus = _kernel32.OpenProcess(_LIRE_INFOS_PROCESSUS, False, pid)
    if not processus:
        return ""
    try:
        taille = wintypes.DWORD(1024)
        chemin = ctypes.create_unicode_buffer(taille.value)
        if not _kernel32.QueryFullProcessImageNameW(processus, 0, chemin, ctypes.byref(taille)):
            return ""
        return os.path.normcase(os.path.basename(chemin.value))
    finally:
        _kernel32.CloseHandle(processus)


def webview2_present() -> bool:
    """Microsoft note sa version de WebView2 dans le registre, pour tout le PC ou un utilisateur."""
    emplacements = (
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + _CLE_WEBVIEW2),
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + _CLE_WEBVIEW2),
        (winreg.HKEY_CURRENT_USER, "Software\\" + _CLE_WEBVIEW2),
    )
    for racine, cle in emplacements:
        try:
            with winreg.OpenKey(racine, cle) as ouverte:
                version, _type = winreg.QueryValueEx(ouverte, "pv")
        except OSError:
            continue
        if version and version != _VERSION_VIDE:
            return True
    return False


def proposer_webview2() -> None:
    if _user32.MessageBoxW(None, MESSAGE_WEBVIEW2, TITRE, _OUI_NON_ATTENTION) == _OUI:
        webbrowser.open(PAGE_WEBVIEW2)
