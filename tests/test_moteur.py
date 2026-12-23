"""La file : ajout, refus, conversion, erreurs isolées, originaux intacts."""

import hashlib
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from anyx.moteur import file_attente
from anyx.moteur.file_attente import Moteur


class Notifications:
    def __init__(self):
        self.recues: list[tuple[str, dict]] = []
        self.fin = threading.Event()

    def __call__(self, evenement: str, donnees: dict) -> None:
        self.recues.append((evenement, donnees))
        if evenement == "fin":
            self.fin.set()

    def bilan(self) -> dict:
        assert self.fin.wait(10), "la conversion ne s'est pas terminée"
        return next(d for e, d in self.recues if e == "fin")


@pytest.fixture
def notifications() -> Notifications:
    return Notifications()


@pytest.fixture
def moteur(sortie: Path, notifications: Notifications) -> Moteur:
    return Moteur(lambda: str(sortie), notifications)


def empreinte(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def tout_convertir(moteur: Moteur, cible: str | None = None) -> dict:
    demandes = [{"id": f["id"], "cible": cible or f["cible"]} for f in moteur.liste()]
    return moteur.convertir(demandes, "moyenne")


def test_refus_avec_leur_raison(moteur, images, tmp_path):
    resultat = moteur.ajouter([
        str(images["transparente.png"]), str(images["transparente.png"]),
        str(images["vide.png"]), str(images["abime.png"]), str(images["plan.dwg"]),
        str(tmp_path), str(tmp_path / "disparu.png"),
    ])
    assert len(resultat["ajoutes"]) == 1
    assert [r["code"] for r in resultat["refuses"]] == [
        "doublon", "abime", "abime", "inconnu", "dossier", "disparu"
    ]


def test_doublon_meme_avec_une_autre_casse(moteur, images):
    chemin = images["transparente.png"]
    moteur.ajouter([str(chemin)])
    resultat = moteur.ajouter([str(chemin).upper()])
    assert resultat["refuses"][0]["code"] == "doublon"


def test_dix_fichiers_maximum(moteur, tmp_path):
    chemins = []
    for i in range(12):
        chemin = tmp_path / f"image{i}.png"
        Image.new("RGB", (4, 4)).save(chemin)
        chemins.append(str(chemin))
    resultat = moteur.ajouter(chemins)
    assert len(resultat["ajoutes"]) == 10
    assert resultat["en_trop"] == 2


def test_le_contenu_reel_decide(moteur, images):
    fichier = moteur.ajouter([str(images["vraiment-png.jpg"])])["ajoutes"][0]
    assert fichier["source"] == "PNG"
    assert fichier["cible"] == "JPEG"


def test_retirer_ne_touche_pas_au_disque(moteur, images):
    fichier = moteur.ajouter([str(images["transparente.png"])])["ajoutes"][0]
    assert moteur.retirer(fichier["id"])
    assert moteur.liste() == []
    assert images["transparente.png"].exists()


def test_demandes_invalides_refusees(moteur, images):
    fichier = moteur.ajouter([str(images["transparente.png"])])["ajoutes"][0]
    assert moteur.convertir([{"id": "inconnu", "cible": "PNG"}], "moyenne")["erreur"]
    assert moteur.convertir([{"id": fichier["id"], "cible": "PNG"}], "moyenne")["erreur"]
    assert moteur.convertir([{"id": fichier["id"], "cible": "EXE"}], "moyenne")["erreur"]
    assert moteur.convertir([{"id": fichier["id"], "cible": "JPEG"}], "ultra")["erreur"]


def test_conversion_complete(moteur, notifications, images, sortie):
    noms = ["transparente.png", "tournee.jpg", "anime.gif"]
    avant = {n: empreinte(images[n]) for n in noms}
    moteur.ajouter([str(images[n]) for n in noms])
    assert tout_convertir(moteur)["ok"]
    bilan = notifications.bilan()
    assert bilan == {"reussis": 3, "total": 3, "annule": False}
    assert sorted(p.name for p in sortie.iterdir()) == ["anime.png", "tournee.png",
                                                       "transparente.jpg"]
    assert {n: empreinte(images[n]) for n in noms} == avant  # originaux identiques


def test_rien_n_est_ecrase(moteur, notifications, images, sortie):
    (sortie / "transparente.jpg").write_bytes(b"deja la")
    moteur.ajouter([str(images["transparente.png"])])
    tout_convertir(moteur)
    notifications.bilan()
    assert (sortie / "transparente.jpg").read_bytes() == b"deja la"
    assert (sortie / "transparente (1).jpg").exists()


def test_une_erreur_reste_isolee(moteur, notifications, images, sortie, tmp_path):
    fragile = tmp_path / "fragile.png"
    Image.new("RGB", (4, 4)).save(fragile)
    moteur.ajouter([str(fragile), str(images["transparente.png"])])
    fragile.write_bytes(b"\x89PNG\r\n\x1a\nabime apres coup")
    tout_convertir(moteur)
    bilan = notifications.bilan()
    assert bilan["reussis"] == 1
    etats = {f["nom"]: (f["etat"], f["erreur"]) for f in moteur.liste()}
    assert etats["fragile.png"] == ("erreur", "abime")
    assert etats["transparente.png"][0] == "reussi"
    assert not list(sortie.glob(".anyx-temp-*"))


def test_fichier_disparu_avant_conversion(moteur, notifications, tmp_path):
    chemin = tmp_path / "bientot-parti.png"
    Image.new("RGB", (4, 4)).save(chemin)
    moteur.ajouter([str(chemin)])
    chemin.unlink()
    tout_convertir(moteur)
    notifications.bilan()
    assert moteur.liste()[0]["erreur"] == "disparu"


def test_dossier_de_sortie_disparu(images, notifications, tmp_path):
    moteur = Moteur(lambda: str(tmp_path / "nulle-part"), notifications)
    moteur.ajouter([str(images["transparente.png"])])
    tout_convertir(moteur)
    notifications.bilan()
    assert moteur.liste()[0]["erreur"] == "dossier_disparu"


def test_annulation_ne_laisse_rien_d_incomplet(moteur, notifications, sortie, tmp_path,
                                               monkeypatch):
    def lente(fichier, temporaire, qualite, controle):
        temporaire.write_bytes(b"incomplet")
        time.sleep(0.3)

    monkeypatch.setitem(file_attente.CONVERTISSEURS, "image", lente)
    chemins = []
    for i in range(3):
        chemin = tmp_path / f"img{i}.png"
        Image.new("RGB", (4, 4)).save(chemin)
        chemins.append(str(chemin))
    moteur.ajouter(chemins)
    tout_convertir(moteur)
    time.sleep(0.1)
    moteur.annuler()
    bilan = notifications.bilan()
    assert bilan["annule"] and bilan["reussis"] == 0
    assert list(sortie.iterdir()) == []
    assert {f["etat"] for f in moteur.liste()} == {"annule"}


def test_liste_figee_pendant_la_conversion(moteur, notifications, images, monkeypatch):
    monkeypatch.setitem(file_attente.CONVERTISSEURS, "image",
                        lambda f, t, q, c: (time.sleep(0.2), t.write_bytes(b"x")))
    fichier = moteur.ajouter([str(images["transparente.png"])])["ajoutes"][0]
    tout_convertir(moteur)
    assert not moteur.retirer(fichier["id"])
    assert moteur.ajouter([str(images["tournee.jpg"])])["refuses"][0]["code"] == "occupe"
    assert moteur.convertir([], "moyenne")["erreur"] == "occupe"
    notifications.bilan()


def test_nouveau_depot_apres_termine_repart_de_zero(moteur, notifications, images):
    moteur.ajouter([str(images["transparente.png"])])
    tout_convertir(moteur)
    notifications.bilan()
    resultat = moteur.ajouter([str(images["tournee.jpg"])])
    assert resultat["remplace"]
    assert [f["nom"] for f in moteur.liste()] == ["tournee.jpg"]


def test_apres_annulation_la_liste_est_gardee(moteur, notifications, images, tmp_path,
                                              monkeypatch):
    monkeypatch.setitem(file_attente.CONVERTISSEURS, "image",
                        lambda f, t, q, c: (time.sleep(0.3), t.write_bytes(b"x")))
    moteur.ajouter([str(images["transparente.png"])])
    tout_convertir(moteur)
    moteur.annuler()
    notifications.bilan()
    resultat = moteur.ajouter([str(images["tournee.jpg"])])
    assert not resultat["remplace"]
    assert len(moteur.liste()) == 2
