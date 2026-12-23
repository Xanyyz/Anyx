"""Trouve le type réel d'un fichier. L'extension seule ne suffit pas."""

import json
import logging
import subprocess
import warnings
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from .. import formats
from ..modeles import LIMITE_PIXELS, Analyse, ErreurConversion
from . import chemins, documents, outils, pdf

journal = logging.getLogger(__name__)

Image.MAX_IMAGE_PIXELS = LIMITE_PIXELS
DELAI_FFPROBE = 20  # secondes

# Nom donné par Pillow -> format d'Anyx. MPO : JPEG multi-images des téléphones.
_FORMATS_PILLOW = {
    "PNG": "PNG", "JPEG": "JPEG", "MPO": "JPEG", "WEBP": "WEBP", "GIF": "GIF",
    "BMP": "BMP", "DIB": "BMP", "TIFF": "TIFF", "ICO": "ICO",
}  # fmt: skip

# Conteneur annoncé par ffprobe (format_name) -> format d'Anyx, quand il n'y a pas d'ambiguïté.
_CONTENEURS = {"avi": "AVI", "mp3": "MP3", "wav": "WAV", "flac": "FLAC", "aac": "AAC",
               "ogg": "OGG"}


def analyser(chemin: Path) -> Analyse:
    """Renvoie le type et le format réels, ou lève ErreurConversion."""
    _verifier_lisible(chemin)
    debut, est_pdf = _debut(chemin), chemin.suffix.lower() == ".pdf"
    # La signature est au début ; un vrai .pdf la place parfois un peu plus loin.
    if debut.startswith(b"%PDF-") or (est_pdf and b"%PDF-" in debut):
        pdf.verifier(chemin)  # refuse tout de suite un PDF protégé ou abîmé
        return Analyse("pdf", "PDF")

    image = _analyser_image(chemin)
    if image:
        return Analyse("image", image)

    format_extension = formats.EXTENSIONS.get(chemin.suffix.lower().lstrip("."))
    type_extension = formats.type_du_format(format_extension) if format_extension else None
    if type_extension in ("image", "video", "audio"):
        # Une image illisible par Pillow peut être une vidéo mal nommée : ffprobe tranche.
        return _analyser_media(chemin, format_extension or "")
    if type_extension == "document":
        return Analyse("document", documents.analyser(chemin, format_extension or ""))
    raise ErreurConversion("inconnu")


def _verifier_lisible(chemin: Path) -> None:
    try:
        taille = chemin.stat().st_size
    except FileNotFoundError as erreur:
        raise ErreurConversion("disparu") from erreur
    except OSError as erreur:
        raise _illisible(chemin, erreur) from erreur
    if taille == 0:
        raise ErreurConversion("abime")


def _debut(chemin: Path) -> bytes:
    try:
        with chemin.open("rb") as fichier:
            return fichier.read(1024)
    except OSError as erreur:
        raise _illisible(chemin, erreur) from erreur


def _illisible(chemin: Path, erreur: OSError) -> ErreurConversion:
    """Lire un fichier OneDrive le fait télécharger par Windows ; sans Internet, c'est l'échec."""
    if chemins.erreur_du_nuage(erreur) or chemins.dans_le_nuage(chemin):
        return ErreurConversion("en_ligne")
    if chemins.chemin_trop_long(erreur):
        return ErreurConversion("chemin_trop_long")
    return ErreurConversion("abime")


def _analyser_image(chemin: Path) -> str | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(chemin) as image:
                largeur, hauteur = image.size
                format_pillow = image.format or ""
    except Image.DecompressionBombError as erreur:
        raise ErreurConversion("image_trop_grande") from erreur
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return None
    if largeur * hauteur > LIMITE_PIXELS:
        raise ErreurConversion("image_trop_grande")
    if format_pillow not in _FORMATS_PILLOW:
        raise ErreurConversion("inconnu")  # une image, mais d'un format non pris en charge
    return _FORMATS_PILLOW[format_pillow]


# --- Vidéo et audio, avec ffprobe ---------------------------------------------------


def _analyser_media(chemin: Path, format_extension: str) -> Analyse:
    infos = sonder(chemin)
    flux = infos.get("streams", [])
    # Une pochette d'album est un flux « vidéo » marqué attached_pic : ce n'est pas une vidéo.
    videos = [f for f in flux if f.get("codec_type") == "video"
              and not f.get("disposition", {}).get("attached_pic")]
    sons = [f for f in flux if f.get("codec_type") == "audio"]
    if not videos and not sons:
        raise ErreurConversion("abime")

    type_nom = "video" if videos else "audio"
    conteneur = infos.get("format", {}).get("format_name", "")
    source = format_du_conteneur(conteneur, format_extension, bool(videos))
    if source is None or source not in formats.TYPES[type_nom].sources:
        if formats.type_du_format(format_extension) == "image":
            raise ErreurConversion("abime")  # une image abîmée, pas une vidéo
        raise ErreurConversion("inconnu")

    return Analyse(
        type_nom,
        source,
        duree_us=_duree_us(infos),
        a_son=bool(sons),
        canaux=int(sons[0].get("channels") or 0) if sons else 0,
    )


def sonder(chemin: Path) -> dict:
    ffprobe = outils.chemin_outil("ffprobe")
    if ffprobe is None:
        raise ErreurConversion("outil_absent")
    commande = [
        str(ffprobe), "-v", "error", "-of", "json",
        "-show_entries",
        "format=format_name,duration:stream=codec_type,channels:stream_disposition=attached_pic",
        str(chemin),
    ]
    try:
        resultat = subprocess.run(
            commande, capture_output=True, timeout=DELAI_FFPROBE,
            creationflags=outils.SANS_FENETRE, check=False,
        )
    except subprocess.TimeoutExpired as erreur:
        raise ErreurConversion("abime") from erreur
    if resultat.returncode != 0:
        journal.info("ffprobe refuse %s : %s", chemin.name, resultat.stderr[-500:])
        raise ErreurConversion("abime")
    try:
        return json.loads(resultat.stdout or b"{}")
    except ValueError as erreur:
        raise ErreurConversion("abime") from erreur


def format_du_conteneur(conteneur: str, format_extension: str, video: bool) -> str | None:
    """Le conteneur réel décide. L'extension ne sert qu'à départager les cousins (MP4 et MOV)."""
    noms = set(conteneur.split(","))
    if noms & {"mov", "mp4"}:
        if not video:
            return "M4A"
        return format_extension if format_extension in ("MP4", "MOV") else "MP4"
    if "matroska" in noms:
        if not video:
            return None
        return format_extension if format_extension in ("MKV", "WEBM") else "MKV"
    for nom in noms:
        if nom in _CONTENEURS:
            return _CONTENEURS[nom]
    return None


def _duree_us(infos: dict) -> int | None:
    try:
        duree = float(infos.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        return None
    return round(duree * 1_000_000) if duree > 0 else None
