"""« Envoyer vers > Anyx » : fichiers donnés au lancement, et passés au premier Anyx ouvert."""

import json
import threading
import uuid

import pytest
from PIL import Image

from anyx import __main__ as principal
from anyx import canal, demarrage
from anyx.api import Api
from anyx.modeles import Reglages
from anyx.moteur.file_attente import Moteur


@pytest.fixture
def tube(tmp_path, monkeypatch):
    """Un tube et une clé rien qu'au test : jamais ceux d'un Anyx ouvert sur ce PC."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "donnees"))
    nom = rf"\\.\pipe\Anyx-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(canal, "adresse", lambda: nom)
    return nom


def test_les_fichiers_passent_au_premier_anyx(tube):
    recus: list[list[str]] = []
    arrive = threading.Event()
    assert canal.ecouter(lambda chemins: (recus.append(chemins), arrive.set()))
    assert canal.envoyer([r"C:\Photos\été 2026.jpg", r"C:\Musique\concert.mp3"])
    assert arrive.wait(5)
    assert recus == [[r"C:\Photos\été 2026.jpg", r"C:\Musique\concert.mp3"]]


def test_sans_la_bonne_cle_rien_n_arrive(tube, tmp_path):
    recus: list[list[str]] = []
    assert canal.ecouter(recus.append)
    canal.fichier_cle().write_bytes(b"pas la bonne cle")  # un intrus qui ne connaît pas la clé
    assert not canal.envoyer([r"C:\intrus.exe"], delai=0.5)
    assert recus == []


def test_aucun_anyx_ouvert_l_envoi_abandonne_vite(tube):
    assert not canal.envoyer([r"C:\photo.jpg"], delai=0.3)


@pytest.mark.parametrize("message", [
    b"pas du json", b'{"chemin": "C:\\\\a"}', b'[1, 2]', b'[""]', "[\"é\"]".encode("latin-1"),
    json.dumps(["C:\\a"] * (canal.MAX_CHEMINS + 1)).encode(),
])
def test_message_mal_forme_ignore(message):
    assert canal.chemins_valides(message) == []


def test_second_lancement_confie_ses_fichiers(monkeypatch, tmp_path):
    appels: list = []
    monkeypatch.setattr("sys.argv", ["Anyx.exe", str(tmp_path / "photo.png")])
    monkeypatch.setattr(demarrage, "premiere_instance", lambda: False)
    monkeypatch.setattr(demarrage, "ramener_fenetre", lambda: appels.append("ramenée"))
    monkeypatch.setattr(canal, "envoyer", lambda chemins: appels.append(chemins))
    monkeypatch.setattr(principal, "configurer_journal", lambda: appels.append("journal"))
    principal.main()
    assert appels == [[str(tmp_path / "photo.png")], "ramenée"]


def test_fichiers_du_lancement_dans_la_liste_et_refus_dits_une_fois(tmp_path):
    Image.new("RGB", (8, 8)).save(tmp_path / "photo.png")
    (tmp_path / "plan.dwg").write_bytes(b"AC1027")
    moteur = Moteur(lambda: str(tmp_path), lambda *_: None)
    depart = moteur.ajouter([str(tmp_path / "photo.png"), str(tmp_path / "plan.dwg")])
    api = Api(moteur, Reglages(dossier_sortie=str(tmp_path)), lambda *_: None, depart)

    initial = api.etat_initial()
    assert [f["nom"] for f in initial["fichiers"]] == ["photo.png"]
    assert initial["refus_depart"]["refuses"] == [{"code": "inconnu", "nom": "plan.dwg"}]
    assert initial["refus_depart"]["ajoutes"] == []  # déjà dans « fichiers » : pas en double
    assert api.etat_initial()["refus_depart"] is None  # une page rechargée ne le redit pas
