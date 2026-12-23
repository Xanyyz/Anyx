"""Conversion des vidéos et des sons, avec FFmpeg."""

import collections
import logging
import subprocess
import threading
from pathlib import Path

from ..modeles import ErreurConversion, Fichier
from . import outils
from .controle import Controle

journal = logging.getLogger(__name__)

# Valeurs de départ, à ajuster en comparant le poids et le rendu.
CRF_H264 = {"basse": 28, "moyenne": 23, "haute": 18}
CRF_VP9 = {"basse": 38, "moyenne": 32, "haute": 24}
QV_MPEG4 = {"basse": 8, "moyenne": 5, "haute": 3}
DEBIT_AUDIO = {"basse": "128k", "moyenne": "192k", "haute": "320k"}
DEBIT_AUDIO_VIDEO = {"basse": "128k", "moyenne": "160k", "haute": "192k"}
QA_VORBIS = {"basse": 3, "moyenne": 6, "haute": 9}

# Conteneur FFmpeg de chaque format : le fichier temporaire ne suffit pas à le deviner.
MUXEURS = {
    "MP4": "mp4", "MOV": "mov", "MKV": "matroska", "WEBM": "webm", "AVI": "avi", "GIF": "gif",
    "MP3": "mp3", "WAV": "wav", "FLAC": "flac", "AAC": "adts", "M4A": "ipod", "OGG": "ogg",
}  # fmt: skip

VIDEOS = ("MP4", "MOV", "MKV", "WEBM", "AVI")
LARGEUR_PAIRE = "scale=trunc(iw/2)*2:trunc(ih/2)*2"  # H.264 échoue si une dimension est impaire
# GIF : 640 pixels de large et 12 images par seconde au maximum, avec une palette calculée.
FILTRE_GIF = (
    "fps=12,scale='min(640,iw)':-2:flags=lanczos,"
    "split[a][b];[a]palettegen[p];[b][p]paletteuse"
)
_ERREURS_DISQUE = ("No space left on device", "There is not enough space")


def options(fichier: Fichier, qualite: str) -> list[str]:
    """Options FFmpeg pour convertir ce fichier vers son format cible."""
    cible = fichier.format_cible
    if fichier.type == "video" and cible in VIDEOS:
        choix = ["-map", "0:v:0", "-map", "0:a:0?", "-sn", "-dn"]  # première vidéo, premier son
        return choix + _video(cible, qualite, fichier.canaux) + ["-f", MUXEURS[cible]]
    if cible == "GIF":
        return ["-map", "0:v:0", "-an", "-sn", "-dn", "-vf", FILTRE_GIF,
                "-loop", "0", "-f", "gif"]
    # Vers un son : seul le premier son est gardé, sans pochette ni sous-titres.
    return ["-map", "0:a:0", "-vn", "-sn", "-dn", *_audio(cible, qualite, fichier.canaux),
            "-f", MUXEURS[cible]]


def _video(cible: str, qualite: str, canaux: int) -> list[str]:
    debit = DEBIT_AUDIO_VIDEO[qualite]
    image = ["-vf", LARGEUR_PAIRE, "-pix_fmt", "yuv420p"]
    if cible in ("MP4", "MOV", "MKV"):
        rapide = ["-movflags", "+faststart"] if cible != "MKV" else []
        return ["-c:v", "libx264", "-preset", "medium", "-crf", str(CRF_H264[qualite]), *image,
                "-c:a", "aac", "-b:a", debit, *rapide]
    if cible == "WEBM":
        return ["-c:v", "libvpx-vp9", "-crf", str(CRF_VP9[qualite]), "-b:v", "0", "-row-mt", "1",
                *image, "-c:a", "libopus", "-b:a", debit]
    # AVI
    return ["-c:v", "mpeg4", "-q:v", str(QV_MPEG4[qualite]), *image,
            "-c:a", "libmp3lame", "-b:a", debit, *_stereo_max(canaux)]


def _audio(cible: str, qualite: str, canaux: int) -> list[str]:
    if cible == "MP3":
        return ["-c:a", "libmp3lame", "-b:a", DEBIT_AUDIO[qualite], *_stereo_max(canaux)]
    if cible in ("AAC", "M4A"):
        return ["-c:a", "aac", "-b:a", DEBIT_AUDIO[qualite]]
    if cible == "OGG":
        return ["-c:a", "libvorbis", "-q:a", str(QA_VORBIS[qualite])]  # jamais -b:a 320k en mono
    if cible == "WAV":
        return ["-c:a", "pcm_s16le"]
    if cible == "FLAC":
        return ["-c:a", "flac"]
    raise ErreurConversion("demande_invalide")


def _stereo_max(canaux: int) -> list[str]:
    return ["-ac", "2"] if canaux > 2 else []  # le MP3 ne sait pas garder plus de 2 canaux


def convertir_media(fichier: Fichier, temporaire: Path, qualite: str, controle: Controle) -> None:
    if fichier.type == "video" and fichier.format_cible in ("MP3", "WAV") and not fichier.a_son:
        raise ErreurConversion("sans_son")
    ffmpeg = outils.chemin_outil("ffmpeg")
    if ffmpeg is None:
        raise ErreurConversion("outil_absent")
    # Une liste d'arguments, sans shell : un nom de fichier étrange
    # ne peut donc pas devenir une commande.
    commande = [
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
        "-i", str(fichier.chemin), *options(fichier, qualite),
        "-progress", "pipe:1", "-nostats", str(temporaire),
    ]
    _executer(commande, fichier, controle)


def _executer(commande: list[str], fichier: Fichier, controle: Controle) -> None:
    processus = controle.lancer(
        commande, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    erreurs: collections.deque[str] = collections.deque(maxlen=40)
    lecteur = threading.Thread(target=erreurs.extend, args=(processus.stderr,), daemon=True)
    lecteur.start()  # lu à part : un flot d'erreurs ne peut pas bloquer FFmpeg
    try:
        for ligne in processus.stdout:  # type: ignore[union-attr]
            cle, _, valeur = ligne.strip().partition("=")
            if cle == "out_time_us" and valeur.isdigit() and fichier.duree_us:
                controle.progression(round(int(valeur) / fichier.duree_us * 100))
        code = processus.wait()
    finally:
        controle.liberer(processus)
        lecteur.join(2)
    controle.verifier()
    if code != 0:
        _echec(fichier, code, "".join(erreurs))


def _echec(fichier: Fichier, code: int, erreurs: str) -> None:
    journal.warning("FFmpeg a échoué sur %s (code %s) : %s", fichier.chemin.name, code,
                    erreurs.strip()[-1500:])
    if any(texte in erreurs for texte in _ERREURS_DISQUE):
        raise ErreurConversion("disque_plein")
    raise ErreurConversion("conversion_impossible")

