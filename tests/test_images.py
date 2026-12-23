"""Chaque conversion d'image, relue avec Pillow."""

from pathlib import Path

import pypdfium2 as pdfium
import pytest
from PIL import Image

from anyx import formats
from anyx.moteur.images import convertir_image

CIBLES = formats.TYPES["image"].cibles


def convertir(source: Path, dossier: Path, cible: str, qualite: str = "moyenne") -> Path:
    resultat = dossier / f"resultat.{formats.extension_sortie(cible)}"
    convertir_image(source, resultat, cible, qualite)
    return resultat


@pytest.mark.parametrize("cible", CIBLES)
@pytest.mark.parametrize("nom", ["transparente.png", "tournee.jpg", "anime.gif", "anime.webp"])
def test_toutes_les_cibles(images, sortie, nom, cible):
    resultat = convertir(images[nom], sortie, cible)
    if cible == "PDF":
        assert len(pdfium.PdfDocument(resultat)) == 1  # une image donne un PDF d'une page
        return
    with Image.open(resultat) as relue:
        relue.load()
        assert relue.format == cible


def test_transparence_vers_jpeg_donne_un_fond_blanc(images, sortie):
    with Image.open(convertir(images["transparente.png"], sortie, "JPEG")) as relue:
        r, v, b = relue.convert("RGB").getpixel((63, 47))  # loin du carré rouge
        assert min(r, v, b) > 245


def test_transparence_gardee_vers_webp(images, sortie):
    with Image.open(convertir(images["transparente.png"], sortie, "WEBP")) as relue:
        assert relue.convert("RGBA").getpixel((0, 0))[3] == 0


def test_photo_remise_dans_le_bon_sens(images, sortie):
    with Image.open(convertir(images["tournee.jpg"], sortie, "PNG")) as relue:
        assert relue.size == (20, 40)


def test_gif_anime_garde_son_animation_vers_webp(images, sortie):
    with Image.open(convertir(images["anime.gif"], sortie, "WEBP")) as relue:
        assert relue.is_animated and relue.n_frames == 3


def test_gif_anime_vers_png_garde_la_premiere_image(images, sortie):
    with Image.open(convertir(images["anime.gif"], sortie, "PNG")) as relue:
        assert not getattr(relue, "is_animated", False)


def test_ico_carre_sans_agrandir(images, sortie):
    with Image.open(convertir(images["transparente.png"], sortie, "ICO")) as relue:
        assert relue.size == (64, 64)  # 64 × 48 centrée sur un carré, pas agrandie à 256


def test_ico_limite_a_256(sortie, tmp_path):
    grande = tmp_path / "grande.png"
    Image.new("RGB", (600, 300), "red").save(grande)
    with Image.open(convertir(grande, sortie, "ICO")) as relue:
        assert relue.size == (256, 256)


def test_la_qualite_change_le_poids(sortie, tmp_path):
    photo = tmp_path / "bruit.png"
    Image.effect_noise((256, 256), 64).convert("RGB").save(photo)
    poids = {}
    for qualite in ("basse", "haute"):
        resultat = sortie / f"{qualite}.jpg"
        convertir_image(photo, resultat, "JPEG", qualite)
        poids[qualite] = resultat.stat().st_size
    assert poids["basse"] < poids["haute"]
