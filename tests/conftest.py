"""Petits fichiers de test, créés à la volée."""

from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture(autouse=True)
def sans_word(request, monkeypatch):
    """Word est essayé en premier s'il est installé : chaque test choisit donc s'il le veut.
    Sans la marque « avec_word », Word est ignoré, et LibreOffice ou Python sont testés."""
    if request.node.get_closest_marker("avec_word") is None:
        from anyx.moteur import word

        monkeypatch.setattr(word, "disponible", lambda: False)


@pytest.fixture
def images(tmp_path: Path) -> dict[str, Path]:
    dossier = tmp_path / "sources"
    dossier.mkdir()

    transparente = Image.new("RGBA", (64, 48), (0, 0, 0, 0))
    transparente.paste((255, 0, 0, 255), (10, 10, 20, 20))
    transparente.save(dossier / "transparente.png")

    # Photo prise de côté : 40 × 20 stockée, orientation EXIF 6 (à tourner de 90°)
    photo = Image.new("RGB", (40, 20), (0, 128, 255))
    exif = Image.Exif()
    exif[0x0112] = 6
    photo.save(dossier / "tournee.jpg", exif=exif)

    images_gif = [Image.new("RGB", (16, 16), (0, i * 100, 0)) for i in range(3)]
    images_gif[0].save(dossier / "anime.gif", save_all=True, append_images=images_gif[1:],
                       duration=100, loop=0)

    images_webp = [Image.new("RGB", (16, 16), (i * 80, 0, 0)) for i in range(3)]
    images_webp[0].save(dossier / "anime.webp", save_all=True, append_images=images_webp[1:],
                        duration=100)

    Image.new("RGB", (8, 8)).save(dossier / "vraiment-png.jpg", "PNG")  # extension trompeuse
    (dossier / "vide.png").write_bytes(b"")
    (dossier / "abime.png").write_bytes(b"\x89PNG\r\n\x1a\nn'importe quoi")
    (dossier / "plan.dwg").write_bytes(b"AC1027 pas pris en charge")
    return {p.name: p for p in dossier.iterdir()}


@pytest.fixture
def sortie(tmp_path: Path) -> Path:
    dossier = tmp_path / "Convertis"
    dossier.mkdir()
    return dossier
