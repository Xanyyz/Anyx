"""Chemins Windows délicats : chemins de plus de 260 caractères et fichiers OneDrive."""

import ctypes
import os
from collections.abc import Callable
from pathlib import Path

from ..modeles import ErreurConversion

# Au-delà, on écrit le chemin avec le préfixe \\?\ : Windows accepte alors jusqu'à
# 32 767 caractères, même si les chemins longs ne sont pas activés sur le PC.
# On garde de la marge pour les noms temporaires ajoutés au dossier de sortie.
LONGUEUR_SURE = 200
PREFIXE_LONG = "\\\\?\\"

# Un fichier OneDrive « disponible en ligne uniquement » porte l'un de ces attributs.
_HORS_LIGNE = 0x1000  # FILE_ATTRIBUTE_OFFLINE
_RAPPEL_A_L_OUVERTURE = 0x40000  # FILE_ATTRIBUTE_RECALL_ON_OPEN
_RAPPEL_A_LA_LECTURE = 0x400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
_ATTRIBUTS_NUAGE = _HORS_LIGNE | _RAPPEL_A_L_OUVERTURE | _RAPPEL_A_LA_LECTURE
_ATTRIBUTS_INVALIDES = 0xFFFFFFFF

# Erreurs Windows des fichiers cloud (ERROR_CLOUD_FILE_…), sauf 376 « pas un fichier cloud ».
_ERREURS_NUAGE = frozenset(range(358, 435)) - {376}
_NOM_TROP_LONG = 206  # ERROR_FILENAME_EXCED_RANGE

TAILLE_BLOC = 1024 * 1024


def etendu(chemin: Path) -> Path:
    """Le même chemin, lisible par Windows même au-delà de 260 caractères."""
    texte = str(chemin)
    if texte.startswith(PREFIXE_LONG) or len(texte) < LONGUEUR_SURE:
        return chemin
    texte = os.path.abspath(texte)
    if texte.startswith("\\\\"):  # dossier réseau : \\serveur\partage devient \\?\UNC\…
        return Path(f"{PREFIXE_LONG}UNC\\{texte[2:]}")
    return Path(PREFIXE_LONG + texte)


def est_etendu(chemin: Path) -> bool:
    return str(chemin).startswith(PREFIXE_LONG)


def dans_le_nuage(chemin: Path) -> bool:
    """Vrai pour un fichier OneDrive qui n'est pas encore sur le PC."""
    attributs = ctypes.windll.kernel32.GetFileAttributesW(str(chemin))
    return attributs != _ATTRIBUTS_INVALIDES and bool(attributs & _ATTRIBUTS_NUAGE)


def erreur_du_nuage(erreur: OSError) -> bool:
    return getattr(erreur, "winerror", None) in _ERREURS_NUAGE


def chemin_trop_long(erreur: OSError) -> bool:
    return getattr(erreur, "winerror", None) == _NOM_TROP_LONG or erreur.errno == 36


def rapatrier(chemin: Path, verifier: Callable[[], None]) -> None:
    """Fait télécharger un fichier OneDrive par Windows avant de le convertir.

    Lire le fichier suffit : Windows le télécharge et la lecture attend la fin.
    Sans cela, FFmpeg échouerait sans dire pourquoi.
    """
    if not dans_le_nuage(chemin):
        return
    try:
        with chemin.open("rb") as fichier:
            while fichier.read(TAILLE_BLOC):
                verifier()  # « Annuler » reste possible pendant le téléchargement
    except OSError as erreur:
        raise ErreurConversion("en_ligne") from erreur
