"""Les cas limites (fichiers abîmés, chemins longs, OneDrive, disque plein...)."""

import errno
import hashlib
import json
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from anyx import __main__ as principal
from anyx import demarrage
from anyx.moteur import chemins, documents, file_attente, outils, sortie, veille
from anyx.moteur.file_attente import Moteur
from tests.test_documents_python import creer_docx, creer_html, creer_odt, creer_txt
from tests.test_medias import IMAGE, SON, ffmpeg
from tests.test_moteur import Notifications
from tests.test_pdf_documents import pdf_texte

FFMPEG = outils.chemin_outil("ffmpeg")
avec_ffmpeg = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg introuvable")


def empreinte(chemin: Path) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


def lancer(chemins_sources: list[Path], dossier: Path, cibles: dict[str, str] | None = None,
           delai: float = 180) -> tuple[Moteur, dict, dict]:
    """Ajoute, convertit et attend la fin. Renvoie le moteur, l'ajout et le bilan."""
    notes = Notifications()
    moteur = Moteur(lambda: str(dossier), notes)
    ajout = moteur.ajouter([str(c) for c in chemins_sources])
    demandes = [{"id": f["id"], "cible": (cibles or {}).get(f["nom"], f["cible"])}
                for f in moteur.liste()]
    assert moteur.convertir(demandes, "moyenne")["ok"]
    assert notes.fin.wait(delai), "la conversion ne s'est pas terminée"
    bilan = next(d for e, d in notes.recues if e == "fin")
    return moteur, ajout, bilan


def etats(moteur: Moteur) -> dict[str, tuple[str, str | None]]:
    return {f["nom"]: (f["etat"], f["erreur"]) for f in moteur.liste()}


def sonder(chemin: Path) -> list[str]:
    ffprobe = outils.chemin_outil("ffprobe")
    resultat = subprocess.run(
        [str(ffprobe), "-v", "error", "-show_entries", "stream=codec_type", "-of", "json",
         str(chemin)], capture_output=True, text=True, check=True,
        creationflags=outils.SANS_FENETRE)
    return [s["codec_type"] for s in json.loads(resultat.stdout)["streams"]]


@pytest.fixture
def sortie_dossier(tmp_path: Path) -> Path:
    dossier = tmp_path / "Convertis"
    dossier.mkdir()
    return dossier


# --- Noms et chemins -------------------------------------------------------------------


@avec_ffmpeg
def test_nom_avec_accents_espaces_et_emoji(tmp_path, sortie_dossier):
    sources = tmp_path / "Mes fichiers d'été 🌞"
    sources.mkdir()
    Image.new("RGB", (32, 32), "orange").save(sources / "Été à la plage 🌞.jpg")
    ffmpeg(*SON, str(sources / "Chanson n°1 🎵.wav"))
    pdf_texte(sources / "Contrat signé ✍.pdf", ["Bonjour"])
    creer_docx(sources / "Rapport final ★.docx")
    moteur, ajout, bilan = lancer(sorted(sources.iterdir()), sortie_dossier)
    assert ajout["refuses"] == [] and bilan["reussis"] == 4
    noms = sorted(p.name for p in sortie_dossier.iterdir())
    assert noms == ["Chanson n°1 🎵.mp3", "Contrat signé ✍.png", "Rapport final ★.pdf",
                    "Été à la plage 🌞.png"]


def _dossier_profond(base: Path, longueur: int = 300) -> Path:
    profond = base
    while len(str(profond)) < longueur:
        profond = profond / ("un dossier très profond " + "x" * 25)
    os.makedirs(chemins.etendu(profond))
    return profond


@avec_ffmpeg
def test_chemin_de_plus_de_260_caracteres(tmp_path):
    sources = _dossier_profond(tmp_path / "sources")
    dossier = _dossier_profond(tmp_path / "sortie")
    long = chemins.etendu(sources)
    Image.new("RGB", (32, 32), "red").save(long / "photo.jpg")
    ffmpeg(*SON, str(long / "son.wav"))
    pdf_texte(long / "contrat.pdf", ["Bonjour"])
    creer_docx(long / "rapport.docx")
    # L'interface donne le chemin tel quel, sans préfixe.
    moteur, ajout, bilan = lancer([sources / n for n in ("photo.jpg", "son.wav", "contrat.pdf",
                                                         "rapport.docx")], dossier)
    assert len(str(sources / "rapport.docx")) > 260
    assert ajout["refuses"] == [] and bilan["reussis"] == 4, etats(moteur)
    produits = sorted(os.listdir(chemins.etendu(dossier)))
    assert produits == ["contrat.png", "photo.png", "rapport.pdf", "son.mp3"]


def test_chemin_etendu_seulement_quand_il_le_faut():
    court = Path("C:/Users/moi/photo.jpg")
    assert chemins.etendu(court) == court
    long = Path("C:\\" + "d\\" * 120 + "photo.jpg")
    assert str(chemins.etendu(long)).startswith("\\\\?\\C:\\")
    reseau = Path("\\\\serveur\\partage\\" + "d\\" * 120 + "photo.jpg")
    assert str(chemins.etendu(reseau)).startswith("\\\\?\\UNC\\serveur\\partage\\")
    assert chemins.etendu(chemins.etendu(long)) == chemins.etendu(long)


def test_chemin_trop_long_message_clair():
    erreur = OSError(errno.EINVAL, "nom trop long", None, 206)
    assert sortie.traduire_erreur_disque(erreur, "conversion_impossible").code == \
        "chemin_trop_long"


def test_extension_trompeuse_le_contenu_decide(tmp_path, sortie_dossier):
    faux = tmp_path / "photo.jpg"
    Image.new("RGB", (8, 8), "blue").save(faux, "PNG")
    moteur, ajout, bilan = lancer([faux], sortie_dossier)
    assert ajout["ajoutes"][0]["source"] == "PNG"
    assert ajout["ajoutes"][0]["cible"] != "PNG"  # le format réel n'est jamais proposé


def test_fichier_vide_refuse_comme_abime(tmp_path):
    vide = tmp_path / "vide.docx"
    vide.write_bytes(b"")
    moteur = Moteur(lambda: str(tmp_path), Notifications())
    assert moteur.ajouter([str(vide)])["refuses"] == [{"code": "abime", "nom": "vide.docx"}]


# --- OneDrive ----------------------------------------------------------------------


def test_onedrive_le_fichier_est_telecharge_avant_la_conversion(tmp_path, sortie_dossier,
                                                                   monkeypatch):
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (16, 16), "green").save(photo)
    lus: list[Path] = []
    vrai_rapatrier = chemins.rapatrier
    monkeypatch.setattr(chemins, "dans_le_nuage", lambda chemin: chemin.name == "photo.jpg")

    def rapatrier(chemin, verifier):
        lus.append(chemin)
        vrai_rapatrier(chemin, verifier)

    monkeypatch.setattr(chemins, "rapatrier", rapatrier)
    moteur, ajout, bilan = lancer([photo], sortie_dossier)
    assert lus == [photo] and bilan["reussis"] == 1


def test_onedrive_sans_connexion_message_clair(tmp_path, sortie_dossier, monkeypatch):
    photo = tmp_path / "photo.jpg"
    Image.new("RGB", (16, 16), "green").save(photo)
    vrai_open = Path.open

    def open_hors_ligne(self, *args, **kwargs):
        if self.name == "photo.jpg":
            raise OSError(errno.EIO, "réseau absent", str(self), 380)
        return vrai_open(self, *args, **kwargs)

    # À l'ajout : Windows ne peut pas télécharger le fichier.
    monkeypatch.setattr(Path, "open", open_hors_ligne)
    moteur = Moteur(lambda: str(sortie_dossier), Notifications())
    assert moteur.ajouter([str(photo)])["refuses"] == [{"code": "en_ligne", "nom": "photo.jpg"}]

    # Pendant la conversion : le fichier était là à l'ajout, la connexion a lâché ensuite.
    monkeypatch.setattr(Path, "open", vrai_open)
    notes = Notifications()
    moteur = Moteur(lambda: str(sortie_dossier), notes)
    moteur.ajouter([str(photo)])
    monkeypatch.setattr(Path, "open", open_hors_ligne)
    monkeypatch.setattr(chemins, "dans_le_nuage", lambda chemin: True)
    moteur.convertir([{"id": f["id"], "cible": "PNG"} for f in moteur.liste()], "moyenne")
    assert notes.bilan()["reussis"] == 0
    assert etats(moteur)["photo.jpg"] == ("erreur", "en_ligne")
    assert list(sortie_dossier.iterdir()) == []


# --- Doublons et noms pris --------------------------------------------------------------


def test_meme_nom_dans_deux_dossiers(tmp_path, sortie_dossier):
    for dossier, couleur in (("a", "red"), ("b", "blue")):
        (tmp_path / dossier).mkdir()
        Image.new("RGB", (8, 8), couleur).save(tmp_path / dossier / "photo.png")
    moteur, ajout, bilan = lancer([tmp_path / "a" / "photo.png", tmp_path / "b" / "photo.png"],
                                  sortie_dossier, {"photo.png": "JPEG"})
    assert len(ajout["ajoutes"]) == 2 and bilan["reussis"] == 2
    assert sorted(p.name for p in sortie_dossier.iterdir()) == ["photo (1).jpg", "photo.jpg"]


def test_meme_fichier_depose_deux_fois(tmp_path):
    photo = tmp_path / "photo.png"
    Image.new("RGB", (8, 8)).save(photo)
    moteur = Moteur(lambda: str(tmp_path), Notifications())
    moteur.ajouter([str(photo)])
    assert moteur.ajouter([str(tmp_path / "." / "PHOTO.png")])["refuses"] == [
        {"code": "doublon", "nom": "PHOTO.png"}]


# --- Images ------------------------------------------------------------------------


def test_photo_prise_de_cote_remise_droite(images, sortie_dossier):
    lancer([images["tournee.jpg"]], sortie_dossier)
    with Image.open(sortie_dossier / "tournee.png") as resultat:
        assert resultat.size == (20, 40)


def test_webp_anime_seule_la_premiere_image(images, sortie_dossier):
    lancer([images["anime.webp"]], sortie_dossier, {"anime.webp": "PNG"})
    with Image.open(sortie_dossier / "anime.png") as resultat:
        assert getattr(resultat, "n_frames", 1) == 1
        assert resultat.convert("RGB").getpixel((8, 8)) == (0, 0, 0)  # la première image


def test_image_gigantesque_refusee(tmp_path):
    geante = tmp_path / "panorama.png"
    Image.new("1", (12_000, 9_000)).save(geante)  # 108 mégapixels, mais un petit fichier
    moteur = Moteur(lambda: str(tmp_path), Notifications())
    assert moteur.ajouter([str(geante)])["refuses"] == [
        {"code": "image_trop_grande", "nom": "panorama.png"}]


# --- Vidéo ------------------------------------------------------------------------


@avec_ffmpeg
def test_plusieurs_pistes_et_sous_titres(tmp_path, sortie_dossier):
    sous_titres = tmp_path / "sous-titres.srt"
    sous_titres.write_text("1\n00:00:00,000 --> 00:00:01,000\nBonjour\n", encoding="utf-8")
    film = tmp_path / "film.mkv"
    ffmpeg(*IMAGE, "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=10:duration=1", *SON,
           "-f", "lavfi", "-i", "sine=frequency=880:duration=1", "-i", str(sous_titres),
           "-map", "0", "-map", "1", "-map", "2", "-map", "3", "-map", "4",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-c:s", "srt", str(film))
    assert sonder(film) == ["video", "video", "audio", "audio", "subtitle"]
    lancer([film], sortie_dossier, {"film.mkv": "MP4"})
    assert sonder(sortie_dossier / "film.mp4") == ["video", "audio"]


# --- Coupures en pleine conversion ------------------------------------------------------


def _source_retiree(fichier, temporaire, qualite, controle):
    """Comme une clé USB arrachée : la source disparaît et la lecture échoue."""
    fichier.chemin.unlink()
    raise OSError(errno.EIO, "périphérique absent")


def test_cle_usb_retiree_erreur_sur_ce_fichier_seulement(tmp_path, sortie_dossier,
                                                          monkeypatch):
    usb = tmp_path / "usb"
    usb.mkdir()
    Image.new("RGB", (8, 8)).save(usb / "a.png")
    Image.new("RGB", (8, 8)).save(tmp_path / "b.png")
    vrai = file_attente.CONVERTISSEURS["image"]

    def convertir(fichier, temporaire, qualite, controle):
        if fichier.chemin.parent == usb:
            _source_retiree(fichier, temporaire, qualite, controle)
        vrai(fichier, temporaire, qualite, controle)

    monkeypatch.setitem(file_attente.CONVERTISSEURS, "image", convertir)
    moteur, ajout, bilan = lancer([usb / "a.png", tmp_path / "b.png"], sortie_dossier)
    assert etats(moteur) == {"a.png": ("erreur", "disparu"), "b.png": ("reussi", None)}
    assert [p.name for p in sortie_dossier.iterdir()] == ["b.jpg"]


def test_cle_usb_de_sortie_retiree(tmp_path, monkeypatch):
    dossier = tmp_path / "usb" / "Convertis"
    dossier.mkdir(parents=True)
    for nom in ("a.png", "b.png"):
        Image.new("RGB", (8, 8)).save(tmp_path / nom)

    def convertir(fichier, temporaire, qualite, controle):
        shutil.rmtree(tmp_path / "usb")
        raise OSError(errno.EIO, "périphérique absent")

    monkeypatch.setitem(file_attente.CONVERTISSEURS, "image", convertir)
    moteur, ajout, bilan = lancer([tmp_path / "a.png", tmp_path / "b.png"], dossier)
    assert etats(moteur) == {"a.png": ("erreur", "dossier_disparu"),
                             "b.png": ("erreur", "dossier_disparu")}


def test_mise_en_veille_empechee_pendant_la_conversion(images, sortie_dossier, monkeypatch):
    reglages: list[int] = []
    monkeypatch.setattr(veille, "_regler", lambda drapeaux: reglages.append(drapeaux) or True)
    lancer([images["transparente.png"]], sortie_dossier)
    assert reglages == [0x80000001, 0x80000000]  # empêchée, puis rendue à Windows


# --- Démarrage ---------------------------------------------------------------------


def test_webview2_absent_propose_la_page_de_microsoft(monkeypatch):
    appels: list[str] = []
    monkeypatch.setattr(demarrage, "premiere_instance", lambda: True)
    monkeypatch.setattr(demarrage, "webview2_present", lambda: False)
    monkeypatch.setattr(demarrage, "proposer_webview2", lambda: appels.append("proposé"))
    monkeypatch.setattr(principal, "configurer_journal", lambda: None)
    principal.main()  # ne doit pas ouvrir de fenêtre
    assert appels == ["proposé"]
    assert demarrage.PAGE_WEBVIEW2.startswith("https://developer.microsoft.com/")


def test_webview2_lu_dans_le_registre(monkeypatch):
    def absent(*_args):
        raise OSError("clé absente")

    monkeypatch.setattr(demarrage.winreg, "OpenKey", absent)
    assert demarrage.webview2_present() is False


def test_deuxieme_lancement_ramene_la_premiere_fenetre(monkeypatch):
    appels: list[str] = []
    monkeypatch.setattr("sys.argv", ["Anyx.exe"])
    monkeypatch.setattr(demarrage, "premiere_instance", lambda: False)
    monkeypatch.setattr(demarrage, "ramener_fenetre", lambda: appels.append("ramenée"))
    monkeypatch.setattr(principal, "configurer_journal", lambda: appels.append("journal"))
    principal.main()
    assert appels == ["ramenée"]  # pas de deuxième fenêtre, ni d'écriture dans le journal


# --- Critères de la version 1 -------------------------------------------------------------


@avec_ffmpeg
def test_dix_fichiers_melanges_hors_ligne_originaux_intacts(tmp_path, sortie_dossier,
                                                            monkeypatch):
    sources = tmp_path / "sources"
    sources.mkdir()
    Image.new("RGB", (64, 48), "orange").save(sources / "photo.jpg")
    Image.new("RGBA", (32, 32), (0, 0, 255, 128)).save(sources / "logo.png")
    ffmpeg(*SON, str(sources / "son.wav"))
    ffmpeg(*IMAGE, *SON, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
           str(sources / "clip.mp4"))
    pdf_texte(sources / "contrat.pdf", ["Page un", "Page deux"])
    creer_docx(sources / "rapport.docx")
    creer_odt(sources / "notes.odt")
    creer_html(sources / "page.html")
    creer_txt(sources / "liste.txt")
    (sources / "abime.mp3").write_bytes(b"ID3" + b"\x00" * 200)  # abîmé : refusé à l'ajout
    avant = {p.name: empreinte(p) for p in sources.iterdir()}
    (sortie_dossier / "photo.png").write_bytes(b"deja la")  # un fichier existant du même nom

    def interdit(*_args, **_kwargs):
        raise AssertionError("Anyx a voulu se connecter à Internet")

    monkeypatch.setattr(socket.socket, "connect", interdit)
    monkeypatch.setattr(socket, "create_connection", interdit)
    moteur, ajout, bilan = lancer(sorted(sources.iterdir()), sortie_dossier)

    assert [r["code"] for r in ajout["refuses"]] == ["abime"]
    assert bilan == {"reussis": 9, "total": 9, "annule": False}, etats(moteur)
    assert {p.name: empreinte(p) for p in sources.iterdir()} == avant
    assert (sortie_dossier / "photo.png").read_bytes() == b"deja la"
    assert (sortie_dossier / "photo (1).png").is_file()
    assert not [p for p in sortie_dossier.iterdir() if p.name.startswith(".anyx-temp-")]
    with pdfium.PdfDocument(sortie_dossier / "rapport.pdf") as pdf:
        assert "Rapport" in pdf[0].get_textpage().get_text_range()


# --- Sécurité du pont ----------------------------------------------------------------


def test_le_pont_n_expose_que_des_fonctions_precises():
    import inspect

    from anyx.api import Api

    publiques = {nom: inspect.signature(f) for nom, f in inspect.getmembers(Api, inspect.isfunction)
                 if not nom.startswith("_")}
    assert set(publiques) == {
        "etat_initial", "parcourir", "retirer", "vider", "choisir_dossier", "convertir",
        "annuler", "ouvrir_dossier", "ouvrir_journal", "ouvrir_licences", "module_documents",
        "installer_module",
        "enregistrer_qualite", "enregistrer_theme",
    }
    # Aucune ne reçoit de chemin : les fichiers viennent du dépôt ou des fenêtres de Windows.
    parametres = {p for s in publiques.values() for p in s.parameters if p != "self"}
    assert parametres <= {"id_fichier", "demandes", "qualite", "theme"}, parametres


# --- LibreOffice arrêté net -------------------------------------------------------------


@pytest.mark.skipif(documents.trouver_soffice() is None, reason="LibreOffice non installé")
def test_apres_annulation_libreoffice_repart_sans_attendre(tmp_path, monkeypatch):
    import time

    profil = tmp_path / "profil"
    monkeypatch.setattr(documents, "profil", lambda: profil)

    def interdit(*_args):
        raise AssertionError("LibreOffice aurait dû répondre, sans passer par Python")

    monkeypatch.setattr(documents, "convertir_avec_python", interdit)
    rapport = creer_docx(tmp_path / "rapport.docx")
    premiere, seconde = tmp_path / "premiere", tmp_path / "seconde"
    premiere.mkdir()
    seconde.mkdir()

    notes = Notifications()
    moteur = Moteur(lambda: str(premiere), notes)
    moteur.ajouter([str(rapport)])
    moteur.convertir([{"id": f["id"], "cible": "PDF"} for f in moteur.liste()], "moyenne")
    fin = time.monotonic() + 60
    while not (profil / ".lock").exists() and time.monotonic() < fin:
        time.sleep(0.05)
    moteur.annuler()  # LibreOffice est arrêté net et laisse un verrou dans son profil
    assert notes.fin.wait(10)
    assert (profil / ".lock").exists()  # le suivant doit quand même démarrer

    debut = time.monotonic()
    moteur, ajout, bilan = lancer([rapport], seconde, {"rapport.docx": "PDF"})
    assert bilan["reussis"] == 1, etats(moteur)
    assert time.monotonic() - debut < 60


def test_vers_txt_toujours_avec_python(tmp_path, monkeypatch):
    """LibreOffice 26.8 reste bloqué sur un DOCX avec tableau vers TXT : on ne l'appelle pas."""
    monkeypatch.setattr(documents, "trouver_soffice", lambda: Path("C:/LibreOffice/soffice.exe"))

    def interdit(*_args):
        raise AssertionError("LibreOffice ne doit pas servir pour un TXT")

    monkeypatch.setattr(documents, "_par_libreoffice", interdit)
    sortie_txt = tmp_path / "sortie"
    sortie_txt.mkdir()
    moteur, ajout, bilan = lancer([creer_docx(tmp_path / "rapport.docx")], sortie_txt,
                                  {"rapport.docx": "TXT"})
    assert bilan["reussis"] == 1
    assert "Gâteau" in (sortie_txt / "rapport.txt").read_text(encoding="utf-8-sig")
