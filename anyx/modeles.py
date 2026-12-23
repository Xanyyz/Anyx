"""Données partagées par le pont et le moteur."""

from dataclasses import dataclass
from pathlib import Path

QUALITES = ("basse", "moyenne", "haute")
THEMES = ("sombre", "clair")
MAX_FICHIERS = 10
# Au-delà, une image est refusée pour ne pas saturer la mémoire (100 mégapixels).
LIMITE_PIXELS = 100_000_000


class ErreurConversion(Exception):
    """Erreur prévue. Le code est traduit en message par l'interface (textes.js)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Annulation(Exception):
    """La conversion a été arrêtée par l'utilisateur."""


@dataclass(frozen=True)
class Analyse:
    """Ce que le contenu réel du fichier a révélé."""

    type: str
    format_source: str
    duree_us: int | None = None  # durée en microsecondes, si connue (vidéo et audio)
    a_son: bool = False
    canaux: int = 0  # canaux du premier son


@dataclass
class Fichier:
    id: str  # identifiant unique
    chemin: Path
    type: str  # image, video, audio, document ou pdf
    format_source: str
    format_cible: str
    etat: str = "pret"  # pret, attente, en_cours, reussi, erreur, ignore, annule
    progression: int = 0  # 0 à 100
    erreur: str | None = None  # code traduit en message par l'interface
    sortie: Path | None = None  # fichier créé, une fois réussi
    duree_us: int | None = None
    a_son: bool = False
    canaux: int = 0

    def pour_interface(self, cibles: list[str]) -> dict:
        """Ce que l'interface reçoit. Seulement des types simples, pour json.dumps()."""
        return {
            "id": self.id,
            "nom": self.chemin.name,
            "type": self.type,
            "source": self.format_source,
            "cible": self.format_cible,
            "cibles": cibles,
            "etat": self.etat,
            "progression": self.progression,
            "erreur": self.erreur,
            "sortie": self.sortie.name if self.sortie else None,
        }


@dataclass
class Reglages:
    dossier_sortie: str
    qualite: str = "moyenne"
    theme: str = "sombre"
