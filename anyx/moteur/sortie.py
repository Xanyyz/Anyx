"""Noms libres, fichiers temporaires et vérification du dossier de sortie."""

import errno
import logging
import shutil
import time
import uuid
from pathlib import Path

from ..modeles import ErreurConversion
from . import chemins

journal = logging.getLogger(__name__)

# Seuls les fichiers qui commencent ainsi sont supprimés au démarrage : ce sont les nôtres.
PREFIXE_TEMPORAIRE = ".anyx-temp-"
_DISQUE_PLEIN_WINDOWS = (39, 112)  # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL


def nom_libre(dossier: Path, base: str, ext: str) -> Path:
    """Premier nom qui n'existe pas encore. Sans extension, c'est un nom de dossier."""
    suite = f".{ext}" if ext else ""
    chemin, n = dossier / f"{base}{suite}", 0
    while chemin.exists():
        n += 1
        chemin = dossier / f"{base} ({n}){suite}"
    return chemin


def dossier_temporaire(dossier: Path) -> Path:
    chemin = dossier / f"{PREFIXE_TEMPORAIRE}{uuid.uuid4().hex}"
    chemin.mkdir()
    return chemin


def chemin_temporaire(dossier: Path, ext: str) -> Path:
    return dossier / f"{PREFIXE_TEMPORAIRE}{uuid.uuid4().hex}.{ext}"


def verifier_dossier(dossier: Path) -> None:
    """Vérifie que le dossier existe et accepte l'écriture, en y créant un fichier d'essai."""
    if not dossier.is_dir():
        raise ErreurConversion("dossier_disparu")
    essai = chemin_temporaire(dossier, "essai")
    try:
        essai.write_bytes(b"")
    except OSError as erreur:
        raise traduire_erreur_disque(erreur, "dossier_protege") from erreur
    supprimer(essai)


def publier(temporaire: Path, dossier: Path, base: str, ext: str) -> Path:
    """Renomme le fichier (ou dossier) temporaire avec un nom libre. Ne remplace jamais rien."""
    for _ in range(100):
        final = nom_libre(dossier, base, ext)
        try:
            temporaire.rename(final)  # sous Windows, échoue si le nom est déjà pris
            return final
        except FileExistsError:
            continue  # un autre programme a pris ce nom entre-temps : on cherche le suivant
    raise ErreurConversion("conversion_impossible")


def supprimer(chemin: Path, essais: int = 10) -> None:
    """Windows refuse de supprimer un fichier encore ouvert : on réessaie quelques fois."""
    if not chemin.name.startswith(PREFIXE_TEMPORAIRE):
        raise ValueError(f"Anyx ne supprime que ses fichiers temporaires : {chemin}")
    for essai in range(essais):
        try:
            if chemin.is_dir():
                shutil.rmtree(chemin)
            else:
                chemin.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.05 * (essai + 1))
    journal.warning("Fichier temporaire non supprimé : %s", chemin)


def nettoyer(dossier: Path) -> None:
    """Supprime les fichiers temporaires oubliés par Anyx, et seulement ceux-là."""
    if not dossier.is_dir():
        return
    for chemin in dossier.glob(f"{PREFIXE_TEMPORAIRE}*"):
        supprimer(chemin, essais=2)


def traduire_erreur_disque(erreur: OSError, code_par_defaut: str) -> ErreurConversion:
    if erreur.errno == errno.ENOSPC or getattr(erreur, "winerror", None) in _DISQUE_PLEIN_WINDOWS:
        return ErreurConversion("disque_plein")
    if chemins.chemin_trop_long(erreur):
        return ErreurConversion("chemin_trop_long")
    if chemins.erreur_du_nuage(erreur):
        return ErreurConversion("en_ligne")
    if isinstance(erreur, PermissionError):
        return ErreurConversion("dossier_protege")
    return ErreurConversion(code_par_defaut)
