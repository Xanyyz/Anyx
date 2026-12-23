"""« Envoyer vers > Anyx » quand Anyx est déjà ouvert : le second lancement passe ses fichiers
au premier, puis s'arrête.

Le passage se fait par un tube nommé, local à l'ordinateur. Pour s'y connecter, il faut une clé
tirée au hasard à chaque ouverture d'Anyx et rangée dans le dossier de l'utilisateur : un autre
compte Windows ne peut donc rien y envoyer. Les messages sont du JSON, jamais du pickle, et ne
contiennent que des chemins, qui passent ensuite par les mêmes vérifications qu'un dépôt.
"""

import ctypes
import hashlib
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import AuthenticationError, Client, Listener
from pathlib import Path

from .reglages import dossier_donnees

journal = logging.getLogger(__name__)

MAX_CHEMINS = 1000
TAILLE_MAX = 1024 * 1024  # 1 Mo de chemins, bien au-delà de ce qu'accepte une ligne de commande
LONGUEUR_MAX = 32767  # chemin Windows le plus long possible


def adresse() -> str:
    """Un tube par utilisateur et par session Windows, comme le verrou « une seule fenêtre »."""
    session = ctypes.c_ulong()
    ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    utilisateur = os.environ.get("USERNAME", "")
    empreinte = hashlib.sha256(f"{utilisateur}|{session.value}".encode()).hexdigest()[:16]
    return rf"\\.\pipe\Anyx-{empreinte}"


def fichier_cle() -> Path:
    return dossier_donnees() / "canal.cle"


def chemins_valides(message: bytes) -> list[str]:
    """Une liste de chemins, ou rien du tout si le message n'a pas la forme attendue."""
    try:
        chemins = json.loads(message.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return []
    if not isinstance(chemins, list) or len(chemins) > MAX_CHEMINS:
        return []
    if not all(isinstance(c, str) and 0 < len(c) <= LONGUEUR_MAX for c in chemins):
        return []
    return chemins


def ecouter(recevoir: Callable[[list[str]], None]) -> bool:
    """Dans le premier Anyx : reçoit les fichiers des lancements suivants, en arrière-plan."""
    cle = secrets.token_bytes(32)
    try:
        fichier_cle().parent.mkdir(parents=True, exist_ok=True)
        fichier_cle().write_bytes(cle)
        ecoute = Listener(adresse(), family="AF_PIPE", authkey=cle)
    except OSError:
        journal.exception("Canal indisponible : « Envoyer vers » n'ajoutera rien à cette fenêtre")
        return False

    def boucle() -> None:
        while True:
            try:
                with ecoute.accept() as connexion:
                    chemins = chemins_valides(connexion.recv_bytes(TAILLE_MAX))
            except (OSError, EOFError, AuthenticationError):
                journal.warning("Message refusé sur le canal", exc_info=True)
                continue
            if chemins:
                try:
                    recevoir(chemins)
                except Exception:
                    journal.exception("Fichiers reçus non ajoutés")

    threading.Thread(target=boucle, name="anyx-canal", daemon=True).start()
    return True


def envoyer(chemins: list[str], delai: float = 5.0) -> bool:
    """Dans un second Anyx : confie les fichiers au premier, qui s'ouvre peut-être encore."""
    message = json.dumps(chemins[:MAX_CHEMINS]).encode("utf-8")
    fin = time.monotonic() + delai
    while True:
        try:
            cle = fichier_cle().read_bytes()
            with Client(adresse(), family="AF_PIPE", authkey=cle) as connexion:
                connexion.send_bytes(message)
            return True
        except (OSError, EOFError, AuthenticationError):
            # Pas encore de tube, ou encore la clé de la fois précédente : on réessaie.
            if time.monotonic() >= fin:
                return False
            time.sleep(0.2)
