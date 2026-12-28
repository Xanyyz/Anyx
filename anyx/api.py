"""Pont entre l'interface et le moteur.

Chaque méthode publique est appelable depuis JavaScript :
    const resultat = await window.pywebview.api.parcourir();
Aucune ne permet de lire, d'écrire ou de lancer un fichier choisi par l'interface :
l'interface ne manipule que des identifiants et des noms de formats.
"""

import logging
import os
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path

from . import __version__, formats
from . import reglages as stockage
from .modeles import QUALITES, THEMES, Reglages
from .moteur import documents, word
from .moteur.file_attente import Moteur

journal = logging.getLogger(__name__)

# Ouvre une fenêtre de choix : (dossier_de_depart, choisir_un_dossier) -> chemins ou None
Dialogue = Callable[[str, bool], list[str] | None]


class Api:
    def __init__(self, moteur: Moteur, reglages: Reglages, dialogue: Dialogue,
                 depart: dict | None = None):
        self._moteur = moteur  # le « _ » la cache à l'interface
        self._reglages = reglages
        self._dialogue = dialogue
        # Refus des fichiers donnés au lancement : à afficher une fois, au premier affichage.
        self._refus_depart = (
            {"ajoutes": [], "refuses": depart["refuses"], "en_trop": depart["en_trop"],
             "remplace": False}
            if depart and (depart["refuses"] or depart["en_trop"]) else None
        )

    def etat_initial(self) -> dict:
        refus, self._refus_depart = self._refus_depart, None
        return {
            "fichiers": self._moteur.liste(),
            "dossier": self._reglages.dossier_sortie,
            "qualite": self._reglages.qualite,
            "theme": self._reglages.theme,
            "module_documents": self.module_documents(),
            "libelles": {f: formats.libelle(f) for t in formats.TYPES.values() for f in t.cibles},
            "version": __version__,
            "refus_depart": refus,
        }

    def parcourir(self) -> dict:
        """Fichiers acceptés et refusés."""
        chemins = self._dialogue(str(Path.home()), False)
        if not chemins:
            return {"ajoutes": [], "refuses": [], "en_trop": 0, "remplace": False}
        return self._moteur.ajouter(chemins)

    def retirer(self, id_fichier: str) -> bool:
        return isinstance(id_fichier, str) and self._moteur.retirer(id_fichier)

    def vider(self) -> None:
        self._moteur.vider()

    def choisir_dossier(self) -> str | None:
        if self._moteur.en_cours:
            return None
        chemins = self._dialogue(self._reglages.dossier_sortie, True)
        if not chemins:
            return None
        self._reglages.dossier_sortie = chemins[0]
        stockage.enregistrer(self._reglages)
        return chemins[0]

    def convertir(self, demandes: list[dict], qualite: str) -> dict:
        """demandes : [{"id": ..., "cible": ...}]"""
        if qualite in QUALITES and qualite != self._reglages.qualite:
            self._reglages.qualite = qualite
            stockage.enregistrer(self._reglages)
        dossier = Path(self._reglages.dossier_sortie)
        if dossier == stockage.dossier_par_defaut():
            dossier.mkdir(parents=True, exist_ok=True)  # Images\Convertis est créé au besoin
        return self._moteur.convertir(demandes, qualite)

    def annuler(self) -> None:
        self._moteur.annuler()

    def ouvrir_dossier(self) -> bool:
        dossier = Path(self._reglages.dossier_sortie)
        if not dossier.is_dir():
            return False
        os.startfile(dossier)  # noqa: S606 - dossier choisi par l'utilisateur, pas par l'interface
        return True

    def ouvrir_journal(self) -> None:
        """Ouvre le dossier du journal. Un dossier fixe : l'interface ne choisit rien."""
        dossier = stockage.dossier_donnees()
        dossier.mkdir(parents=True, exist_ok=True)
        os.startfile(dossier)  # noqa: S606 - toujours le même dossier, celui d'Anyx

    def ouvrir_licences(self) -> bool:
        """Ouvre le dossier des licences, livré à côté d'Anyx.exe. Lui aussi est fixe."""
        dossier = dossier_licences()
        if not dossier.is_dir():
            return False
        os.startfile(dossier)  # noqa: S606 - toujours le même dossier, celui d'Anyx
        return True

    def module_documents(self) -> bool:
        """Word ou LibreOffice est-il installé ? Vérifié à chaque appel : il a pu arriver depuis.
        Sans l'un ni l'autre, l'interface conseille LibreOffice, gratuit."""
        return word.disponible() or documents.trouver_soffice() is not None

    def installer_module(self) -> None:
        """Ouvre la page officielle de LibreOffice dans le navigateur, jamais dans la fenêtre."""
        webbrowser.open(documents.PAGE_LIBREOFFICE)

    def enregistrer_qualite(self, qualite: str) -> None:
        if qualite in QUALITES:
            self._reglages.qualite = qualite
            stockage.enregistrer(self._reglages)

    def enregistrer_theme(self, theme: str) -> None:
        if theme in THEMES:
            self._reglages.theme = theme
            stockage.enregistrer(self._reglages)


def dossier_licences() -> Path:
    """À côté du programme une fois installé ; dans build/ pendant le développement."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / "licences"
    return Path(__file__).resolve().parents[1] / "build" / "licences"
