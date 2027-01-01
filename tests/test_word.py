"""Microsoft Word, s'il est installé : PDF exacts, et un seul Word caché par série."""

import re
import time

import pytest

from anyx.moteur import documents, word
from tests.test_cas_limites import lancer
from tests.test_documents_python import creer_odt
from tests.test_polices import creer_docx_aptos

avec_word = [pytest.mark.avec_word,
             pytest.mark.skipif(not word.disponible(), reason="Word non installé")]


def polices_pdf(chemin):
    contenu = chemin.read_bytes()
    return {n.split(b"+")[-1].decode() for n in re.findall(rb"/BaseFont\s*/([^\s/>\]]+)", contenu)}


def words_d_anyx(attente: float = 6) -> list[int]:
    """Les Word lancés pour un programme, comme celui d'Anyx, après une petite attente."""
    fin = time.monotonic() + attente
    while (restants := word.words_automatises()) and time.monotonic() < fin:
        time.sleep(1)
    return restants


@pytest.fixture
def sortie_dossier(tmp_path):
    dossier = tmp_path / "Convertis"
    dossier.mkdir()
    return dossier


@pytest.mark.parametrize("marque", avec_word)
def test_word_ignore_par_defaut_dans_les_tests(marque):
    pass  # vérifie seulement que la marque est reconnue


def test_sans_word_dans_le_registre(monkeypatch):
    monkeypatch.undo()  # la fixture « sans_word » remplace disponible() : on teste la vraie

    def absent(*_args):
        raise OSError

    monkeypatch.setattr(word.winreg, "OpenKey", absent)
    assert not word.disponible()


@pytest.mark.avec_word
@pytest.mark.skipif(not word.disponible(), reason="Word non installé")
def test_une_serie_de_documents_par_word(tmp_path, sortie_dossier):
    sources = [creer_docx_aptos(tmp_path / "cours.docx"), creer_docx_aptos(tmp_path / "td.docx"),
               creer_odt(tmp_path / "rapport.odt")]
    debut = time.monotonic()
    _moteur, _ajout, bilan = lancer(sources, sortie_dossier,
                                    {s.name: "PDF" for s in sources})
    duree = time.monotonic() - debut
    assert bilan["reussis"] == 3
    pdf = (sortie_dossier / "cours.pdf").read_bytes()
    assert b"Microsoft" in pdf and b"Word" in pdf  # écrit par Word, pas par LibreOffice
    noms = polices_pdf(sortie_dossier / "cours.pdf")
    assert any(n.startswith("Aptos") for n in noms), noms  # Word nomme le gras « Aptos,Bold »
    assert not any("Liberation" in n or "Bodoni" in n for n in noms), noms
    assert b"/Author" not in pdf  # pas le nom de l'auteur du document
    assert duree < 60, duree  # un seul Word pour les trois
    assert words_d_anyx() == []  # fermé à la fin de la série


@pytest.mark.avec_word
@pytest.mark.skipif(not word.disponible(), reason="Word non installé")
def test_document_que_word_refuse_passe_par_python(tmp_path, sortie_dossier, monkeypatch):
    monkeypatch.setattr(documents, "trouver_soffice", lambda: None)
    abime = tmp_path / "abime.docx"
    source = creer_docx_aptos(tmp_path / "cours.docx")
    contenu = bytearray(source.read_bytes())
    contenu[len(contenu) // 2: len(contenu) // 2 + 40] = b"\x00" * 40  # archive abîmée au milieu
    abime.write_bytes(bytes(contenu))
    _moteur, _ajout, bilan = lancer([abime], sortie_dossier, {"abime.docx": "PDF"})
    assert bilan["total"] == 1  # aucune fenêtre bloquante : la série va au bout
    assert words_d_anyx() == []


@pytest.mark.avec_word
@pytest.mark.skipif(not word.disponible(), reason="Word non installé")
def test_annuler_arrete_le_word_d_anyx(tmp_path, sortie_dossier):
    from anyx.moteur.file_attente import Moteur
    from tests.test_moteur import Notifications

    notes = Notifications()
    moteur = Moteur(lambda: str(sortie_dossier), notes)
    moteur.ajouter([str(creer_docx_aptos(tmp_path / "cours.docx"))])
    moteur.convertir([{"id": f["id"], "cible": "PDF"} for f in moteur.liste()], "moyenne")
    time.sleep(2)  # Word est en train de s'ouvrir
    debut = time.monotonic()
    moteur.annuler()
    assert notes.fin.wait(10)
    assert time.monotonic() - debut < 5  # sans attendre la fin du document
    assert words_d_anyx(10) == []
    assert not list(sortie_dossier.iterdir())  # rien de publié, aucun fichier temporaire


def test_arreter_word_refuse_un_autre_programme():
    import os

    assert not word.arreter_word(os.getpid(), 0)  # Python n'est pas WINWORD.EXE


def test_docx_protege_par_mot_de_passe_message_clair(tmp_path):
    from anyx.moteur.file_attente import Moteur

    protege = tmp_path / "secret.docx"
    # Les premiers octets d'un fichier chiffré par Word
    protege.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
    moteur = Moteur(lambda: str(tmp_path), lambda *_: None)
    assert moteur.ajouter([str(protege)])["refuses"] == [
        {"code": "document_protege", "nom": "secret.docx"}]


@pytest.mark.avec_word
@pytest.mark.skipif(not word.disponible(), reason="Word non installé")
def test_word_prepare_des_l_ajout_puis_conversion_rapide(tmp_path, sortie_dossier):
    from anyx.moteur.file_attente import Moteur
    from tests.test_moteur import Notifications

    notes = Notifications()
    moteur = Moteur(lambda: str(sortie_dossier), notes)
    moteur.ajouter([str(creer_docx_aptos(tmp_path / "cours.docx"))])  # Word se prépare
    assert word._preparation is not None
    word._preparation.join(60)
    assert word._session is not None and word._session.vivante()
    debut = time.monotonic()
    moteur.convertir([{"id": f["id"], "cible": "PDF"} for f in moteur.liste()], "moyenne")
    assert notes.fin.wait(60)
    assert time.monotonic() - debut < 8  # au lieu d'une vingtaine de secondes
    assert (sortie_dossier / "cours.pdf").stat().st_size > 0
    assert words_d_anyx() == []  # fermé à la fin de la série


@pytest.mark.avec_word
@pytest.mark.skipif(not word.disponible(), reason="Word non installé")
def test_word_prepare_mais_inutilise_se_ferme(monkeypatch):
    monkeypatch.setattr(word, "DELAI_INACTIF", 1)
    word.prechauffer()
    word._preparation.join(60)
    assert words_d_anyx(attente=0) != []  # prêt
    assert words_d_anyx(attente=20) == []  # puis fermé, personne ne s'en est servi


def test_pas_de_preparation_pour_un_autre_format(tmp_path, monkeypatch):
    from anyx.moteur import documents
    from anyx.moteur.file_attente import Moteur

    appels: list[str] = []
    monkeypatch.setattr(documents.word, "prechauffer", lambda: appels.append("word"))
    moteur = Moteur(lambda: str(tmp_path), lambda *_: None)
    (tmp_path / "note.txt").write_text("bonjour", encoding="utf-8")
    moteur.ajouter([str(tmp_path / "note.txt")])  # un TXT : Word ne sert à rien
    assert appels == []
    moteur.ajouter([str(creer_docx_aptos(tmp_path / "cours.docx"))])
    assert appels == ["word"]
