"""Création de la fenêtre, glisser-déposer et messages vers l'interface."""

import json
import logging
import os
import sys
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

from . import canal
from . import reglages as stockage
from .api import Api
from .moteur import sortie
from .moteur.file_attente import Moteur

journal = logging.getLogger(__name__)

TAILLE_DEPART = (960, 680)
TAILLE_MINIMUM = (760, 600)
FOND_DEMARRAGE = "#0F1020"  # couleur « Fond » sombre, visible avant le chargement de la page


def dossier_web() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent.parent))
    return base / "anyx" / "web"


def lancer(fichiers: list[str] | None = None) -> None:
    reglages = stockage.charger()
    sortie.nettoyer(Path(reglages.dossier_sortie))
    fenetre: webview.Window | None = None

    def notifier(evenement: str, donnees: dict) -> None:
        # Toujours json.dumps() : un nom de fichier ne peut pas devenir du code.
        if fenetre is not None:
            fenetre.evaluate_js(f"window.anyx && window.anyx.recevoir({json.dumps(evenement)}, "
                                f"{json.dumps(donnees)})")

    moteur = Moteur(lambda: reglages.dossier_sortie, notifier)
    # Les fichiers du lancement sont dans la liste dès le premier affichage.
    depart = moteur.ajouter(fichiers) if fichiers else None
    api = Api(moteur, reglages, lambda debut, dossier: dialogue(fenetre, debut, dossier), depart)
    fenetre = webview.create_window(
        "Anyx",
        url=str(dossier_web() / "index.html"),
        js_api=api,
        width=TAILLE_DEPART[0],
        height=TAILLE_DEPART[1],
        min_size=TAILLE_MINIMUM,
        background_color=FOND_DEMARRAGE,
        text_select=False,
    )
    fenetre.events.closing += lambda: _fermeture(fenetre, moteur)
    # Les lancements suivants confient leurs fichiers à cette fenêtre.
    canal.ecouter(lambda chemins: notifier("ajout", moteur.ajouter(chemins)))
    debug = not getattr(sys, "frozen", False) and os.environ.get("ANYX_DEBUG") == "1"
    webview.start(lambda: _brancher_depot(fenetre, moteur, notifier), debug=debug,
                  private_mode=True)


def dialogue(fenetre: webview.Window | None, depart: str, choisir_dossier: bool):
    """Fenêtre de choix de fichiers ou de dossier."""
    if fenetre is None:
        return None
    type_dialogue = webview.FileDialog.FOLDER if choisir_dossier else webview.FileDialog.OPEN
    resultat = fenetre.create_file_dialog(
        type_dialogue, directory=depart, allow_multiple=not choisir_dossier
    )
    return list(resultat) if resultat else None


def _brancher_depot(fenetre: webview.Window, moteur: Moteur, notifier) -> None:
    """Toute la fenêtre accepte les fichiers. Le chemin complet n'est connu que côté Python."""

    def deposer(evenement: dict) -> None:
        fichiers = evenement.get("dataTransfer", {}).get("files", [])
        chemins = [f["pywebviewFullPath"] for f in fichiers if f.get("pywebviewFullPath")]
        if chemins:
            notifier("ajout", moteur.ajouter(chemins))

    def ignorer(_evenement: dict) -> None:
        pass

    document = fenetre.dom.document
    document.events.dragover += DOMEventHandler(ignorer, True, True, debounce=500)
    document.events.drop += DOMEventHandler(deposer, True, True)


def _fermeture(fenetre: webview.Window, moteur: Moteur) -> bool:
    """Pendant une conversion, demande confirmation, puis annule proprement."""
    if not moteur.en_cours:
        return True
    if not fenetre.create_confirmation_dialog(
        "Anyx", "Une conversion est en cours. L'arrêter et quitter ?"
    ):
        return False
    moteur.annuler()
    moteur.attendre(5)
    return True
