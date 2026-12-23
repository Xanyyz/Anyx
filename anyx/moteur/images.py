"""Conversion des images, avec Pillow."""

import warnings
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from ..modeles import ErreurConversion

QUALITE = {"basse": 60, "moyenne": 80, "haute": 92}
TAILLE_ICO = 256
TAILLES_ICO = (16, 24, 32, 48, 64, 128, 256)
_FOND_BLANC = ("JPEG", "PDF", "BMP")
# Réglages mesurés sur une photo de 12 mégapixels : bien plus rapides que ceux de Pillow
# par défaut, pour des fichiers à peine plus lourds (PNG +2 %, WebP +4 %).
COMPRESSION_PNG = 3  # au lieu de 6 : 30 % plus rapide
METHODE_WEBP = 2  # au lieu de 4 : 3 fois plus rapide


def convertir_image(source: Path, temporaire: Path, cible: str, qualite: str) -> None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(source) as image:
                _enregistrer(image, temporaire, cible, QUALITE[qualite])
    except (UnidentifiedImageError, SyntaxError, ValueError, EOFError) as erreur:
        raise ErreurConversion("abime") from erreur


def _enregistrer(image: Image.Image, temporaire: Path, cible: str, qualite: int) -> None:
    if cible == "WEBP" and getattr(image, "is_animated", False):
        # garde l'animation
        image.save(temporaire, "WEBP", save_all=True, quality=qualite, method=METHODE_WEBP)
        return
    image = ImageOps.exif_transpose(image)  # photo prise de côté
    image = _preparer(image, cible)
    image.save(temporaire, cible, **_options(image, cible, qualite))


def _options(image: Image.Image, cible: str, qualite: int) -> dict:
    if cible == "JPEG":
        return {"quality": qualite}
    if cible == "WEBP":
        return {"quality": qualite, "method": METHODE_WEBP}
    if cible == "PNG":
        return {"compress_level": COMPRESSION_PNG}
    if cible == "ICO":
        # Les tailles standard plus petites, puis la taille de l'image elle-même.
        cote = image.width
        return {"sizes": [(t, t) for t in TAILLES_ICO if t < cote] + [(cote, cote)]}
    return {}


def _preparer(image: Image.Image, cible: str) -> Image.Image:
    if cible in _FOND_BLANC:
        return _sur_fond_blanc(image)
    if cible == "ICO":
        # Centrée sur un carré transparent, sans déformation ni agrandissement.
        cote = min(TAILLE_ICO, max(image.size))
        return ImageOps.pad(image.convert("RGBA"), (cote, cote), color=(0, 0, 0, 0))
    if image.mode not in ("RGB", "RGBA"):
        image = image.convert("RGBA")
    if cible == "GIF" and image.mode == "RGB":
        # 256 couleurs : la palette rapide va 9 fois plus vite que celle choisie par défaut.
        return image.quantize(256, method=Image.Quantize.FASTOCTREE)
    return image


def _sur_fond_blanc(image: Image.Image) -> Image.Image:
    rgba = image.convert("RGBA")
    fond = Image.new("RGB", rgba.size, "white")
    fond.paste(rgba, mask=rgba.getchannel("A"))
    return fond
