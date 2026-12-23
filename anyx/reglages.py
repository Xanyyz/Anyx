"""Réglages mémorisés dans %APPDATA%\\Anyx\\reglages.json."""

import ctypes
import json
import logging
import os
import uuid
from ctypes import wintypes
from dataclasses import asdict
from pathlib import Path

from .modeles import QUALITES, THEMES, Reglages

journal = logging.getLogger(__name__)

# Dossier « Images » de Windows. Il peut être redirigé (vers OneDrive par exemple) :
# on demande donc son vrai chemin à Windows au lieu de deviner %USERPROFILE%\Pictures.
_FOLDERID_PICTURES = "{33E28130-4E1E-4676-835A-98395C3BC3BB}"


def dossier_donnees() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Anyx"


def dossier_images() -> Path:
    try:
        return Path(_dossier_connu(_FOLDERID_PICTURES))
    except OSError:
        return Path.home() / "Pictures"


def _dossier_connu(folder_id: str) -> str:
    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", wintypes.BYTE * 8),
        ]

    u = uuid.UUID(folder_id)
    guid = GUID(u.time_low, u.time_mid, u.time_hi_version, (wintypes.BYTE * 8)(*u.bytes[8:]))
    chemin = ctypes.c_wchar_p()
    resultat = ctypes.windll.shell32.SHGetKnownFolderPath(
        ctypes.byref(guid), 0, None, ctypes.byref(chemin)
    )
    try:
        if resultat != 0:
            raise OSError(f"SHGetKnownFolderPath a échoué ({resultat})")
        return chemin.value or ""
    finally:
        ctypes.windll.ole32.CoTaskMemFree(chemin)


def dossier_par_defaut() -> Path:
    return dossier_images() / "Convertis"


def valeurs_de_depart() -> Reglages:
    return Reglages(dossier_sortie=str(dossier_par_defaut()))


def charger(fichier: Path | None = None) -> Reglages:
    """Lit les réglages. S'ils sont illisibles, repart avec les valeurs de départ."""
    fichier = fichier or dossier_donnees() / "reglages.json"
    reglages = valeurs_de_depart()
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return reglages
    except (OSError, ValueError) as erreur:
        journal.warning("Réglages illisibles, valeurs de départ utilisées : %s", erreur)
        return reglages
    if not isinstance(donnees, dict):
        return reglages
    if isinstance(donnees.get("dossier_sortie"), str) and donnees["dossier_sortie"]:
        reglages.dossier_sortie = donnees["dossier_sortie"]
    if donnees.get("qualite") in QUALITES:
        reglages.qualite = donnees["qualite"]
    if donnees.get("theme") in THEMES:
        reglages.theme = donnees["theme"]
    return reglages


def enregistrer(reglages: Reglages, fichier: Path | None = None) -> None:
    fichier = fichier or dossier_donnees() / "reglages.json"
    try:
        fichier.parent.mkdir(parents=True, exist_ok=True)
        temporaire = fichier.with_suffix(".tmp")
        temporaire.write_text(json.dumps(asdict(reglages), ensure_ascii=False), encoding="utf-8")
        temporaire.replace(fichier)  # écriture d'un bloc : jamais de réglages à moitié écrits
    except OSError as erreur:
        journal.warning("Réglages non enregistrés : %s", erreur)
