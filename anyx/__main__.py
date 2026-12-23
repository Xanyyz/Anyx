"""Lance l'application : python -m anyx"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .reglages import dossier_donnees


def configurer_journal() -> None:
    """Journal local, 1 Mo au total (deux fichiers de 512 ko). Il contient des noms de fichiers."""
    dossier = dossier_donnees()
    dossier.mkdir(parents=True, exist_ok=True)
    gestionnaire = RotatingFileHandler(
        dossier / "journal.log", maxBytes=512 * 1024, backupCount=1, encoding="utf-8"
    )
    gestionnaire.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[gestionnaire])


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--verifier":
        from .verification import verifier

        sys.exit(verifier(Path(sys.argv[2])))
    from . import demarrage

    # Les fichiers donnés au lancement, par exemple avec « Envoyer vers > Anyx ».
    fichiers = [os.path.abspath(argument) for argument in sys.argv[1:]]
    # Avant le journal : deux Anyx ne doivent jamais écrire dans le même fichier.
    if not demarrage.premiere_instance():
        if fichiers:
            from . import canal

            canal.envoyer(fichiers)
        demarrage.ramener_fenetre()
        return
    configurer_journal()
    if not demarrage.webview2_present():
        logging.getLogger(__name__).error("WebView2 absent")
        demarrage.proposer_webview2()
        return
    from .fenetre import lancer

    lancer(fichiers)


if __name__ == "__main__":
    main()
