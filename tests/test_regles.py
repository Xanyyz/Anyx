"""Règles : formats proposés, noms libres, réglages illisibles."""

from pathlib import Path

import pytest

from anyx import formats, reglages
from anyx.moteur import sortie


def test_le_format_d_origine_n_est_jamais_propose():
    for type_fichier in formats.TYPES.values():
        for source in type_fichier.sources:
            cibles = formats.cibles_possibles(type_fichier.nom, source)
            assert source not in cibles
            assert 3 <= len(cibles) <= 8  # la roue a de 3 à 8 parts


def test_ordre_de_la_roue_pour_une_photo():
    assert formats.cibles_possibles("image", "JPEG") == [
        "PNG", "WEBP", "GIF", "BMP", "TIFF", "ICO", "PDF"
    ]


@pytest.mark.parametrize(
    ("type_nom", "source", "attendu"),
    [
        ("image", "JPEG", "PNG"), ("image", "PNG", "JPEG"),
        ("video", "MOV", "MP4"), ("video", "MP4", "WEBM"),
        ("audio", "WAV", "MP3"), ("audio", "MP3", "WAV"),
        ("document", "DOCX", "PDF"), ("pdf", "PDF", "PNG"),
    ],
)
def test_format_preselectionne(type_nom, source, attendu):
    assert formats.cible_par_defaut(type_nom, source) == attendu


def test_extension_et_libelle():
    assert formats.extension_sortie("JPEG") == "jpg"
    assert formats.extension_sortie("WEBP") == "webp"
    assert formats.libelle("WEBP") == "WebP"


def test_nom_libre(tmp_path: Path):
    assert sortie.nom_libre(tmp_path, "photo", "png").name == "photo.png"
    (tmp_path / "photo.png").touch()
    (tmp_path / "photo (1).png").touch()
    assert sortie.nom_libre(tmp_path, "photo", "png").name == "photo (2).png"


def test_publier_ne_remplace_jamais(tmp_path: Path):
    (tmp_path / "photo.png").write_bytes(b"ancien")
    temporaire = tmp_path / ".anyx-temp-x.png"
    temporaire.write_bytes(b"nouveau")
    final = sortie.publier(temporaire, tmp_path, "photo", "png")
    assert final.name == "photo (1).png"
    assert (tmp_path / "photo.png").read_bytes() == b"ancien"


def test_nettoyer_ne_supprime_que_nos_fichiers(tmp_path: Path):
    (tmp_path / ".anyx-temp-abc.png").touch()
    (tmp_path / "a-garder.png").touch()
    sortie.nettoyer(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["a-garder.png"]


def test_reglages_illisibles(tmp_path: Path):
    fichier = tmp_path / "reglages.json"
    fichier.write_text("{ pas du json", encoding="utf-8")
    lus = reglages.charger(fichier)
    assert lus.qualite == "moyenne" and lus.theme == "sombre"


def test_reglages_valeurs_invalides_ignorees(tmp_path: Path):
    fichier = tmp_path / "reglages.json"
    fichier.write_text('{"qualite": "ultra", "theme": "clair", "dossier_sortie": 3}', "utf-8")
    lus = reglages.charger(fichier)
    assert (lus.qualite, lus.theme) == ("moyenne", "clair")
    assert lus.dossier_sortie.endswith("Convertis")


def test_reglages_aller_retour(tmp_path: Path):
    fichier = tmp_path / "Anyx" / "reglages.json"
    depart = reglages.valeurs_de_depart()
    depart.theme, depart.qualite = "clair", "haute"
    reglages.enregistrer(depart, fichier)
    assert reglages.charger(fichier) == depart


def test_dossier_images_trouve_par_windows():
    assert reglages.dossier_images().is_dir()
