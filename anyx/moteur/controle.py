"""Ce qu'une conversion reçoit pour envoyer sa progression et être annulée."""

import subprocess
import threading
from collections.abc import Callable

from ..modeles import Annulation
from . import outils


class Controle:
    def __init__(self, annulation: threading.Event, progression: Callable[[int], None]):
        self._annulation = annulation
        self._progression = progression
        self._verrou = threading.Lock()
        self._processus: subprocess.Popen | None = None

    @property
    def annule(self) -> bool:
        return self._annulation.is_set()

    def verifier(self) -> None:
        if self.annule:
            raise Annulation

    def progression(self, pourcentage: int) -> None:
        self._progression(pourcentage)

    def lancer(self, commande: list[str], **options) -> subprocess.Popen:
        """Lance un programme sans fenêtre et le garde pour pouvoir l'arrêter."""
        self.verifier()
        processus = subprocess.Popen(commande, creationflags=outils.SANS_FENETRE, **options)
        with self._verrou:
            self._processus = processus
        if self.annule:  # annulé pendant le lancement
            outils.arreter(processus)
        return processus

    def liberer(self, processus: subprocess.Popen) -> None:
        with self._verrou:
            if self._processus is processus:
                self._processus = None

    def arreter(self) -> None:
        """Appelé par « Annuler », depuis un autre fil."""
        with self._verrou:
            processus = self._processus
        if processus is not None:
            outils.arreter(processus)
