"""La file : ajout, ordre, progression et annulation. Un fichier après l'autre."""

import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path

from .. import formats
from ..modeles import MAX_FICHIERS, QUALITES, Annulation, ErreurConversion, Fichier
from . import analyse, chemins, outils, sortie, veille
from .controle import Controle
from .documents import convertir_document, fin_de_serie, preparer
from .images import convertir_image
from .medias import convertir_media
from .pdf import convertir_pdf

journal = logging.getLogger(__name__)

Notifier = Callable[[str, dict], None]
# (fichier, fichier temporaire, qualité, contrôle) : écrit le résultat dans le fichier temporaire
Convertisseur = Callable[[Fichier, Path, str, Controle], None]


def _image(fichier: Fichier, temporaire: Path, qualite: str, controle: Controle) -> None:
    convertir_image(fichier.chemin, temporaire, fichier.format_cible, qualite)


CONVERTISSEURS: dict[str, Convertisseur] = {
    "image": _image,
    "video": convertir_media,
    "audio": convertir_media,
    "pdf": convertir_pdf,
    "document": convertir_document,  # Word, LibreOffice ou Python, selon ce qui est installé
}
_BESOINS = {"video": ("ffmpeg", "ffprobe"), "audio": ("ffmpeg", "ffprobe")}
INTERVALLE_PROGRESSION = 0.1  # 10 envois par seconde au maximum


def type_disponible(type_nom: str) -> bool:
    if type_nom not in CONVERTISSEURS:
        return False
    return all(outils.chemin_outil(outil) for outil in _BESOINS.get(type_nom, ()))


class Moteur:
    def __init__(self, dossier_sortie: Callable[[], str], notifier: Notifier):
        self._dossier_sortie = dossier_sortie
        self._notifier = notifier
        self._verrou = threading.Lock()  # chaque appel du pont tourne dans son propre fil
        self._fichiers: dict[str, Fichier] = {}
        self._annulation = threading.Event()
        self._controle: Controle | None = None
        self._termine = False  # la dernière conversion est allée au bout : on repart à zéro
        self._fil: threading.Thread | None = None
        self._dernier_envoi = 0.0

    # --- La liste -------------------------------------------------------------

    def liste(self) -> list[dict]:
        with self._verrou:
            return [self._pour_interface(f) for f in self._fichiers.values()]

    def ajouter(self, chemins: list[str]) -> dict:
        """Ajoute des fichiers. Renvoie ceux acceptés et les refus, avec leur raison."""
        ajoutes: list[dict] = []
        refuses: list[dict] = []
        en_trop = 0
        with self._verrou:
            if self.en_cours:
                return {"ajoutes": [], "refuses": [{"code": "occupe", "nom": ""}], "en_trop": 0}
            remplace = self._termine
            if remplace:  # après « Terminé », un nouveau dépôt commence une nouvelle liste
                self._fichiers.clear()
                self._termine = False
            for brut in chemins:
                chemin = Path(brut)
                if len(self._fichiers) >= MAX_FICHIERS:
                    en_trop += 1
                    continue
                try:
                    fichier = self._creer(chemin)
                except ErreurConversion as erreur:
                    refuses.append({"code": erreur.code, "nom": chemin.name})
                    continue
                self._fichiers[fichier.id] = fichier
                ajoutes.append(self._pour_interface(fichier))
            nouveaux = [self._fichiers[f["id"]] for f in ajoutes]
        preparer(nouveaux)  # Word se prépare pendant qu'on choisit les formats
        return {"ajoutes": ajoutes, "refuses": refuses, "en_trop": en_trop, "remplace": remplace}

    def _creer(self, chemin: Path) -> Fichier:
        chemin = chemins.etendu(chemin)  # un chemin de plus de 260 caractères reste lisible
        if chemin.is_dir():
            raise ErreurConversion("dossier")
        cle = _cle(chemin)
        if any(_cle(f.chemin) == cle for f in self._fichiers.values()):
            raise ErreurConversion("doublon")
        resultat = analyse.analyser(chemin)
        if not type_disponible(resultat.type):
            raise ErreurConversion("inconnu")
        return Fichier(
            uuid.uuid4().hex, chemin, resultat.type, resultat.format_source,
            formats.cible_par_defaut(resultat.type, resultat.format_source),
            duree_us=resultat.duree_us, a_son=resultat.a_son, canaux=resultat.canaux,
        )

    def retirer(self, id_fichier: str) -> bool:
        """Retire de la liste. Le fichier reste sur le disque."""
        with self._verrou:
            if self.en_cours:
                return False
            return self._fichiers.pop(id_fichier, None) is not None

    def vider(self) -> None:
        with self._verrou:
            if not self.en_cours:
                self._fichiers.clear()
                self._termine = False

    # --- La conversion --------------------------------------------------------

    @property
    def en_cours(self) -> bool:
        return self._fil is not None and self._fil.is_alive()

    def convertir(self, demandes: list[dict], qualite: str) -> dict:
        """Vérifie toutes les demandes, puis lance la conversion dans un fil séparé."""
        if qualite not in QUALITES:
            return {"erreur": "demande_invalide"}
        with self._verrou:
            if self.en_cours:
                return {"erreur": "occupe"}
            ids = self._appliquer_demandes(demandes)
            if ids is None:
                return {"erreur": "demande_invalide"}
            for f in self._fichiers.values():
                f.etat, f.progression, f.erreur, f.sortie = "attente", 0, None, None
            self._annulation.clear()
            self._termine = False
            self._fil = threading.Thread(
                target=self._boucle, args=(ids, qualite), name="conversion", daemon=True
            )
            self._fil.start()
        return {"ok": True, "total": len(ids)}

    def _appliquer_demandes(self, demandes: list[dict]) -> list[str] | None:
        if not isinstance(demandes, list) or len(demandes) > MAX_FICHIERS:
            return None
        cibles: dict[str, str] = {}
        for demande in demandes:
            if not isinstance(demande, dict):
                return None
            fichier = self._fichiers.get(demande.get("id"))  # type: ignore[arg-type]
            cible = demande.get("cible")
            if fichier is None or cible not in self._cibles(fichier):
                return None
            cibles[fichier.id] = cible
        for id_fichier, cible in cibles.items():
            self._fichiers[id_fichier].format_cible = cible
        return list(self._fichiers)

    def annuler(self) -> None:
        """Arrêt immédiat : le programme en cours (FFmpeg) est arrêté sans attendre."""
        self._annulation.set()
        controle = self._controle
        if controle is not None:
            controle.arreter()

    def attendre(self, delai: float | None = None) -> None:
        if self._fil:
            self._fil.join(delai)

    def _boucle(self, ids: list[str], qualite: str) -> None:
        dossier = Path(self._dossier_sortie())
        with veille.empechee():
            try:
                self._parcourir(ids, dossier, qualite)
            finally:
                fin_de_serie()  # le Word caché qui a servi aux documents se ferme
        self._fin()

    def _parcourir(self, ids: list[str], dossier: Path, qualite: str) -> None:
        for id_fichier in ids:
            with self._verrou:
                fichier = self._fichiers.get(id_fichier)
            if fichier is None:
                continue
            if self._annulation.is_set():
                self._changer(fichier, "annule")
                continue
            self._traiter(fichier, dossier, qualite)

    def _traiter(self, fichier: Fichier, dossier: Path, qualite: str) -> None:
        self._changer(fichier, "en_cours")
        try:
            fichier.sortie = self._convertir_un(fichier, dossier, qualite)
            fichier.progression = 100
            self._changer(fichier, "reussi")
        except Annulation:
            self._changer(fichier, "annule")
        except ErreurConversion as erreur:
            code = _cause(fichier, dossier, erreur.code)
            journal.info("%s : %s", fichier.chemin.name, code)
            self._changer(fichier, "erreur", code)
        except Exception:  # une erreur reste isolée : on passe au fichier suivant
            journal.exception("Erreur inattendue sur %s", fichier.chemin)
            self._changer(fichier, "erreur", _cause(fichier, dossier, "inattendue"))

    def _convertir_un(self, fichier: Fichier, dossier: Path, qualite: str) -> Path:
        if not fichier.chemin.is_file():
            raise ErreurConversion("disparu")
        dossier = chemins.etendu(dossier)
        sortie.verifier_dossier(dossier)
        ext = formats.extension_sortie(fichier.format_cible)
        temporaire = sortie.chemin_temporaire(dossier, ext)
        controle = Controle(self._annulation, lambda p: self.progression(fichier, p))
        self._controle = controle
        try:
            chemins.rapatrier(fichier.chemin, controle.verifier)  # fichier OneDrive en ligne
            CONVERTISSEURS[fichier.type](fichier, temporaire, qualite, controle)
            controle.verifier()  # une image finit trop vite pour être interrompue
            if temporaire.is_dir():  # un PDF de plusieurs pages : une image par page
                if not any(temporaire.iterdir()):
                    raise ErreurConversion("conversion_impossible")
                return sortie.publier(temporaire, dossier, fichier.chemin.stem, "")
            if not temporaire.is_file() or temporaire.stat().st_size == 0:
                raise ErreurConversion("conversion_impossible")
            return sortie.publier(temporaire, dossier, fichier.chemin.stem, ext)
        except OSError as erreur:
            journal.exception("Erreur disque sur %s", fichier.chemin)
            raise sortie.traduire_erreur_disque(erreur, "conversion_impossible") from erreur
        finally:
            self._controle = None
            if temporaire.exists():
                sortie.supprimer(temporaire)

    # --- Les messages vers l'interface ----------------------------------------

    def progression(self, fichier: Fichier, pourcentage: int) -> None:
        """Appelée pendant une conversion longue. Limitée à 10 envois par seconde."""
        fichier.progression = max(0, min(99, pourcentage))
        maintenant = time.monotonic()
        if maintenant - self._dernier_envoi >= INTERVALLE_PROGRESSION:
            self._dernier_envoi = maintenant
            self._envoyer(fichier)

    def _changer(self, fichier: Fichier, etat: str, erreur: str | None = None) -> None:
        fichier.etat, fichier.erreur = etat, erreur
        self._envoyer(fichier)

    def _envoyer(self, fichier: Fichier) -> None:
        with self._verrou:
            donnees = self._pour_interface(fichier)
            total = self._progression_totale()
        self._notifier("fichier", {"fichier": donnees, "total": total})

    def _fin(self) -> None:
        with self._verrou:
            fichiers = list(self._fichiers.values())
        bilan = {
            "reussis": sum(f.etat == "reussi" for f in fichiers),
            "total": len(fichiers),
            "annule": self._annulation.is_set(),
        }
        with self._verrou:
            self._termine = not bilan["annule"]
        self._notifier("fin", bilan)

    def _progression_totale(self) -> int:
        fichiers = list(self._fichiers.values())
        if not fichiers:
            return 0
        termines = ("reussi", "erreur", "ignore", "annule")
        points = sum(100 if f.etat in termines else f.progression for f in fichiers)
        return round(points / len(fichiers))

    def _cibles(self, fichier: Fichier) -> list[str]:
        return formats.cibles_possibles(fichier.type, fichier.format_source)

    def _pour_interface(self, fichier: Fichier) -> dict:
        return fichier.pour_interface(self._cibles(fichier))


def _cause(fichier: Fichier, dossier: Path, code: str) -> str:
    """Une clé USB retirée en pleine conversion : on dit ce qui a vraiment disparu."""
    try:
        if not fichier.chemin.exists():
            return "disparu"
        if not chemins.etendu(dossier).is_dir():
            return "dossier_disparu"
    except OSError:
        return "disparu"
    return code


def _cle(chemin: Path) -> str:
    """Deux chemins vers le même fichier donnent la même clé (casse, « .. », etc.)."""
    try:
        return os.path.normcase(str(chemin.resolve()))
    except OSError:
        return os.path.normcase(os.path.abspath(chemin))
