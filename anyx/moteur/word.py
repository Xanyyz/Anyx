"""Microsoft Word, s'il est installé : des PDF identiques à ceux que Word ferait lui-même.

Un seul Word caché sert toute une série de documents, car le lancer coûte plusieurs secondes.
Il est même préparé dès qu'un document arrive dans la liste, pendant que la personne choisit
ses formats : la conversion est alors presque immédiate. Il est fermé à la fin de la
conversion, ou après 5 minutes sans conversion. Ce n'est jamais le Word où la personne travaille :
Windows en lance toujours un à part pour un programme. Word ouvre chaque document en lecture
seule, sans macros, sans question à l'écran. S'il échoue ou ne répond plus, Anyx arrête son
Word à lui, et le document passe par LibreOffice ou par Python.
"""

import atexit
import ctypes
import json
import logging
import os
import queue
import subprocess
import threading
import time
import winreg
from ctypes import wintypes
from pathlib import Path

from ..modeles import Annulation, ErreurConversion
from . import outils
from .controle import Controle

journal = logging.getLogger(__name__)

SCRIPT = Path(__file__).with_name("word.ps1")
DELAI_DEMARRAGE = 60  # secondes pour que Word s'ouvre
DELAI_DOCUMENT = 120  # secondes par document
DELAI_FERMETURE = 15
DELAI_INACTIF = 300  # un Word préparé mais inutilisé se ferme au bout de 5 minutes

_verrou = threading.Lock()
_session: "_Session | None" = None
_en_panne = False  # Word n'a pas démarré : on ne réessaie pas pendant cette série
_minuteur: threading.Timer | None = None
_preparation: threading.Thread | None = None
_abandon = threading.Event()  # fermer() interrompt une préparation en cours


class _Interruption:
    """Comme un Controle : une préparation s'arrête dès que fermer() est appelée."""

    def verifier(self) -> None:
        if _abandon.is_set():
            raise Annulation


def _prendre_verrou(controle: Controle | None) -> None:
    """Attend le verrou, qu'une préparation en cours peut garder quelques secondes."""
    while not _verrou.acquire(timeout=0.1):
        if controle is not None:
            controle.verifier()


def powershell() -> Path:
    racine = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    return racine / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"


def disponible() -> bool:
    """Word est-il installé ? Il s'inscrit auprès de Windows sous le nom Word.Application."""
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"):
            pass
    except OSError:
        return False
    return powershell().is_file() and SCRIPT.is_file()


def prechauffer() -> None:
    """Prépare Word en arrière-plan, sans attendre. Sans effet s'il est déjà prêt ou absent."""
    global _preparation
    if not disponible() or _en_panne or (_session is not None and _session.vivante()):
        return
    if _preparation is not None and _preparation.is_alive():
        return
    _preparation = threading.Thread(target=_preparer, name="anyx-word-preparation", daemon=True)
    _preparation.start()


def _preparer() -> None:
    global _session, _en_panne
    with _verrou:
        if _en_panne or (_session is not None and _session.vivante()) or _abandon.is_set():
            return
        try:
            session = _Session.demarrer(_Interruption())
        except Annulation:
            return  # fermée pendant qu'elle s'ouvrait : demarrer() a déjà arrêté Word
        if session is None:
            _en_panne = True
            return
        _session = session
        essai = _fichier_echauffement()
        try:
            reponse = session.demander({"echauffement": True, "cible": str(essai)},
                                       _Interruption())
        except Annulation:
            session.tuer()
            _session = None
            return
        finally:
            essai.unlink(missing_ok=True)
        if reponse is None:
            session.tuer()
            _session = None
            return
        _relancer_minuteur()
    journal.info("Word est prêt")


def _fichier_echauffement() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    dossier = Path(base) / "Anyx"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier / f"word-echauffement-{os.getpid()}.pdf"


def _relancer_minuteur() -> None:
    global _minuteur
    if _minuteur is not None:
        _minuteur.cancel()
    _minuteur = threading.Timer(DELAI_INACTIF, fermer)
    _minuteur.daemon = True
    _minuteur.start()


def convertir_pdf(source: Path, cible: Path, ecran: bool, controle: Controle) -> None:
    """Écrit le PDF de source dans cible. ErreurConversion("conversion_impossible") sinon."""
    global _session, _en_panne
    _prendre_verrou(controle)
    try:
        if _minuteur is not None:
            _minuteur.cancel()  # Word sert : il ne se fermera qu'à la fin de la série
        if _en_panne:
            raise ErreurConversion("conversion_impossible")
        if _session is None or not _session.vivante():
            _session = _Session.demarrer(controle)
            if _session is None:
                _en_panne = True
                raise ErreurConversion("conversion_impossible")
        session = _session
        try:
            reponse = session.demander(
                {"source": str(source), "cible": str(cible), "ecran": ecran}, controle)
        except Annulation:
            session.tuer()
            _session = None
            raise
        if reponse is None:  # Word ne répond plus : on l'arrête, le suivant en relancera un
            journal.warning("Word n'a pas répondu pour %s", source.name)
            session.tuer()
            _session = None
            raise ErreurConversion("conversion_impossible")
        if reponse != "ok":
            journal.warning("Word n'a pas converti %s : %s", source.name, reponse[:500])
            raise ErreurConversion("conversion_impossible")
    finally:
        _verrou.release()


def fermer() -> None:
    """Fin de la série, ou Word inutilisé : il se ferme. Il pourra de nouveau servir ensuite."""
    global _session, _en_panne
    _abandon.set()  # une préparation en cours s'arrête tout de suite et rend le verrou
    with _verrou:
        _abandon.clear()
        if _minuteur is not None:
            _minuteur.cancel()
        session, _session, _en_panne = _session, None, False
    if session is not None:
        session.fermer()


class _Session:
    def __init__(self, processus: subprocess.Popen):
        self.processus = processus
        self.lancement = time.time()
        self.pid_word = 0
        self._lignes: queue.Queue[str | None] = queue.Queue()
        threading.Thread(target=self._lire, name="anyx-word", daemon=True).start()

    @classmethod
    def demarrer(cls, controle: Controle | None) -> "_Session | None":
        commande = [str(powershell()), "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                    "Bypass", "-File", str(SCRIPT)]
        try:
            processus = subprocess.Popen(
                commande, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, creationflags=outils.SANS_FENETRE)
        except OSError:
            journal.exception("PowerShell introuvable : pas de Word")
            return None
        session = cls(processus)
        try:
            reponse = session._attendre(DELAI_DEMARRAGE, controle)
        except Annulation:
            session.tuer()
            raise
        if reponse is None or not reponse.startswith("pret "):
            journal.warning("Word n'a pas démarré : %s", (reponse or "aucune réponse")[:500])
            session.tuer()
            return None
        session.pid_word = int(reponse.split()[1]) if reponse.split()[1].isdigit() else 0
        return session

    def vivante(self) -> bool:
        return self.processus.poll() is None

    def demander(self, demande: dict, controle: Controle | None) -> str | None:
        """Une ligne de JSON en ASCII : les accents des chemins ne dépendent d'aucun encodage."""
        try:
            self.processus.stdin.write(json.dumps(demande).encode("ascii") + b"\n")
            self.processus.stdin.flush()
        except OSError:
            return None
        return self._attendre(DELAI_DOCUMENT, controle)

    def _lire(self) -> None:
        for ligne in self.processus.stdout:
            self._lignes.put(ligne.decode("utf-8", "replace").strip())
        self._lignes.put(None)  # PowerShell s'est arrêté

    def _attendre(self, delai: float, controle: Controle | None) -> str | None:
        fin = time.monotonic() + delai
        while time.monotonic() < fin:
            if controle is not None:
                controle.verifier()  # « Annuler » : Word est arrêté sans finir le document
            try:
                return self._lignes.get(timeout=0.1)
            except queue.Empty:
                continue
        return None

    def fermer(self) -> None:
        try:
            self.processus.stdin.close()  # le script ferme son Word et s'arrête
            self.processus.wait(DELAI_FERMETURE)
        except (OSError, subprocess.TimeoutExpired):
            self.tuer()

    def tuer(self) -> None:
        outils.arreter(self.processus)
        if self.pid_word:
            arreter_word(self.pid_word, self.lancement)
        else:  # arrêté pendant que Word s'ouvrait : son numéro n'est pas encore connu
            threading.Thread(target=_chercher_et_arreter, args=(self.lancement,),
                             name="anyx-word-arret", daemon=True).start()


def _chercher_et_arreter(lance_apres: float, essais: int = 4) -> None:
    """Le Word ouvert pour Anyx porte « /Automation » et a démarré après la demande d'Anyx.
    Windows peut encore être en train de le lancer : on regarde plusieurs fois."""
    for _ in range(essais):
        for pid in words_automatises():
            if arreter_word(pid, lance_apres):
                journal.info("Word arrêté pendant son ouverture")
                return
        time.sleep(1)


def words_automatises() -> list[int]:
    commande = [str(powershell()), "-NoProfile", "-NonInteractive", "-Command",
                "Get-CimInstance Win32_Process -Filter \"Name='WINWORD.EXE'\" | "
                "Where-Object CommandLine -match '/Automation' | ForEach-Object ProcessId"]
    try:
        resultat = subprocess.run(commande, capture_output=True, text=True, timeout=30,
                                  creationflags=outils.SANS_FENETRE, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [int(n) for n in resultat.stdout.split() if n.isdigit()]


# --- Arrêter le Word d'Anyx, et seulement lui ------------------------------------------

_DROITS = 0x1000 | 0x0001  # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
_kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def arreter_word(pid: int, lance_apres: float) -> bool:
    """Arrête ce processus s'il s'agit bien de WINWORD.EXE, démarré après lance_apres."""
    processus = _kernel32.OpenProcess(_DROITS, False, pid)
    if not processus:
        return False  # déjà fermé
    try:
        taille = wintypes.DWORD(1024)
        nom = ctypes.create_unicode_buffer(taille.value)
        if not _kernel32.QueryFullProcessImageNameW(processus, 0, nom, ctypes.byref(taille)):
            return False
        if os.path.basename(nom.value).lower() != "winword.exe":
            return False  # le numéro a déjà été réutilisé par un autre programme
        temps = [wintypes.FILETIME() for _ in range(4)]
        if not _kernel32.GetProcessTimes(processus, *(ctypes.byref(t) for t in temps)):
            return False
        creation = ((temps[0].dwHighDateTime << 32) | temps[0].dwLowDateTime) / 1e7 - 11644473600
        if creation < lance_apres - 1:
            return False  # un Word plus ancien : celui de la personne, on n'y touche pas
        return bool(_kernel32.TerminateProcess(processus, 1))
    finally:
        _kernel32.CloseHandle(processus)


atexit.register(fermer)  # Anyx se ferme : son Word aussi
