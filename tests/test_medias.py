"""Vidéo et audio : chaque conversion du tableau, relue avec ffprobe."""

import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from anyx import formats
from anyx.modeles import ErreurConversion
from anyx.moteur import analyse, outils
from anyx.moteur.file_attente import Moteur

FFMPEG = outils.chemin_outil("ffmpeg")
pytestmark = pytest.mark.skipif(FFMPEG is None, reason="FFmpeg introuvable")

IMAGE = ["-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=1"]
SON = ["-f", "lavfi", "-i", "sine=frequency=440:duration=1"]

# Un petit fichier de chaque format accepté, encodé comme on en trouve d'habitude.
SOURCES_VIDEO = {
    "clip.mp4": [*IMAGE, *SON, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"],
    "clip.mkv": [*IMAGE, *SON, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"],
    "clip.mov": [*IMAGE, *SON, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"],
    "clip.avi": [*IMAGE, *SON, "-c:v", "mpeg4", "-c:a", "libmp3lame"],
    "clip.webm": [*IMAGE, *SON, "-c:v", "libvpx-vp9", "-c:a", "libopus"],
}
SOURCES_AUDIO = {
    "son.mp3": [*SON, "-c:a", "libmp3lame"],
    "son.wav": [*SON, "-c:a", "pcm_s16le"],
    "son.flac": [*SON, "-c:a", "flac"],
    "son.aac": [*SON, "-c:a", "aac"],
    "son.ogg": [*SON, "-c:a", "libvorbis"],
    "son.m4a": [*SON, "-c:a", "aac"],
}
AUTRES = {
    # Dimensions impaires : H.264 échoue sans le filtre qui les rend paires.
    "impaire.mov": ["-f", "lavfi", "-i", "testsrc=size=63x47:rate=10:duration=1", *SON,
                    "-c:v", "mpeg4", "-c:a", "aac"],
    "muette.mp4": [*IMAGE, "-c:v", "libx264", "-pix_fmt", "yuv420p"],
    "mono.wav": [*SON, "-ac", "1", "-c:a", "pcm_s16le"],
    "surround.flac": ["-f", "lavfi", "-i", "sine=duration=1", "-af",
                      "pan=5.1|c0=c0|c1=c0|c2=c0|c3=c0|c4=c0|c5=c0", "-c:a", "flac"],
    "deux-pistes.mkv": [*IMAGE, *SON, "-f", "lavfi", "-i", "sine=frequency=880:duration=1",
                        "-map", "0", "-map", "1", "-map", "2", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac"],
    "video-nommee.jpg": [*IMAGE, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mp4"],
    "longue.mp4": ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=30", *SON[:-1],
                   "sine=frequency=440:duration=30", "-c:v", "libx264", "-preset", "ultrafast",
                   "-pix_fmt", "yuv420p", "-c:a", "aac"],
}


def ffmpeg(*arguments: str) -> None:
    subprocess.run([str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y", *arguments],
                   check=True, creationflags=outils.SANS_FENETRE)


@pytest.fixture(scope="session")
def medias(tmp_path_factory) -> dict[str, Path]:
    dossier = tmp_path_factory.mktemp("medias")
    for nom, arguments in {**SOURCES_VIDEO, **SOURCES_AUDIO, **AUTRES}.items():
        ffmpeg(*arguments, str(dossier / nom))
    # MP3 avec une pochette d'album : un flux « vidéo » qui n'en est pas un.
    ffmpeg("-i", str(dossier / "son.mp3"), "-f", "lavfi", "-i", "color=red:size=32x32:d=1",
           "-map", "0:a", "-map", "1:v", "-frames:v", "1", "-c:a", "copy", "-c:v", "mjpeg",
           "-disposition:v", "attached_pic", str(dossier / "pochette.mp3"))
    tronquee = dossier / "abimee.mp4"
    tronquee.write_bytes((dossier / "clip.mp4").read_bytes()[:600])
    return {p.name: p for p in dossier.iterdir()}


def sonder(chemin: Path) -> dict:
    sortie = subprocess.run(
        [str(outils.chemin_outil("ffprobe")), "-v", "error", "-of", "json", "-show_format",
         "-show_streams", str(chemin)],
        capture_output=True, check=True, creationflags=outils.SANS_FENETRE,
    )
    return json.loads(sortie.stdout)


class Attente:
    def __init__(self):
        self.recues: list[tuple[str, dict]] = []
        self.fin = threading.Event()

    def __call__(self, evenement, donnees):
        self.recues.append((evenement, donnees))
        if evenement == "fin":
            self.fin.set()


def convertir(chemins: list[Path], sortie: Path, cible: str, qualite: str = "moyenne"):
    attente = Attente()
    moteur = Moteur(lambda: str(sortie), attente)
    ajout = moteur.ajouter([str(c) for c in chemins])
    assert not ajout["refuses"], ajout["refuses"]
    demandes = [{"id": f["id"], "cible": cible} for f in ajout["ajoutes"]]
    assert moteur.convertir(demandes, qualite).get("ok")
    assert attente.fin.wait(120)
    return moteur, attente


# --- Analyse ---------------------------------------------------------------------


@pytest.mark.parametrize("nom", [*SOURCES_VIDEO, *SOURCES_AUDIO])
def test_chaque_format_accepte_est_reconnu(medias, nom):
    resultat = analyse.analyser(medias[nom])
    attendu = formats.EXTENSIONS[nom.rsplit(".", 1)[1]]
    assert resultat.format_source == attendu
    assert resultat.type == ("video" if nom in SOURCES_VIDEO else "audio")
    assert resultat.a_son
    assert 0.9e6 < resultat.duree_us < 1.2e6


def test_une_pochette_n_est_pas_une_video(medias):
    assert analyse.analyser(medias["pochette.mp3"]).type == "audio"


def test_video_muette(medias):
    resultat = analyse.analyser(medias["muette.mp4"])
    assert resultat.type == "video" and not resultat.a_son


def test_extension_trompeuse(medias):
    resultat = analyse.analyser(medias["video-nommee.jpg"])
    assert (resultat.type, resultat.format_source) == ("video", "MP4")


def test_media_abime(medias):
    with pytest.raises(ErreurConversion) as erreur:
        analyse.analyser(medias["abimee.mp4"])
    assert erreur.value.code == "abime"


def test_canaux(medias):
    assert analyse.analyser(medias["mono.wav"]).canaux == 1
    assert analyse.analyser(medias["surround.flac"]).canaux == 6


# --- Chaque conversion du tableau --------------------------------------------------


def _cas(sources: dict, type_nom: str):
    for nom in sources:
        source = formats.EXTENSIONS[nom.rsplit(".", 1)[1]]
        for cible in formats.cibles_possibles(type_nom, source):
            yield nom, cible


@pytest.mark.parametrize(("nom", "cible"), [*_cas(SOURCES_VIDEO, "video"),
                                            *_cas(SOURCES_AUDIO, "audio")])
def test_chaque_conversion(medias, tmp_path, nom, cible):
    moteur, _ = convertir([medias[nom]], tmp_path, cible)
    fichier = moteur.liste()[0]
    assert fichier["etat"] == "reussi", fichier["erreur"]
    resultat = tmp_path / fichier["sortie"]
    assert resultat.suffix == "." + formats.extension_sortie(cible)
    infos = sonder(resultat)
    types = [f["codec_type"] for f in infos["streams"]]
    if cible in ("MP3", "WAV", "FLAC", "AAC", "OGG", "M4A"):
        assert types == ["audio"]
    elif cible == "GIF":
        assert types == ["video"]
    else:
        assert types == ["video", "audio"]
    assert float(infos["format"].get("duration", 1)) > 0.5


def test_dimensions_impaires_vers_mp4(medias, tmp_path):
    moteur, _ = convertir([medias["impaire.mov"]], tmp_path, "MP4")
    video = sonder(tmp_path / moteur.liste()[0]["sortie"])["streams"][0]
    assert (video["width"], video["height"]) == (62, 46)


def test_gif_limite_a_12_images_par_seconde(medias, tmp_path):
    moteur, _ = convertir([medias["longue.mp4"]], tmp_path, "GIF")
    video = sonder(tmp_path / moteur.liste()[0]["sortie"])["streams"][0]
    assert video["width"] <= 640
    assert video["r_frame_rate"] in ("12/1", "12/1.0")


def test_une_seule_piste_de_son_gardee(medias, tmp_path):
    moteur, _ = convertir([medias["deux-pistes.mkv"]], tmp_path, "MP4")
    types = [f["codec_type"] for f in sonder(tmp_path / moteur.liste()[0]["sortie"])["streams"]]
    assert types == ["video", "audio"]


def test_mono_vers_ogg_et_surround_vers_mp3(medias, tmp_path):
    moteur, _ = convertir([medias["mono.wav"]], tmp_path, "OGG", "haute")
    assert moteur.liste()[0]["etat"] == "reussi"
    moteur, _ = convertir([medias["surround.flac"]], tmp_path, "MP3", "haute")
    assert sonder(tmp_path / moteur.liste()[0]["sortie"])["streams"][0]["channels"] == 2


def test_video_muette_vers_mp3(medias, tmp_path):
    moteur, _ = convertir([medias["muette.mp4"]], tmp_path, "MP3")
    assert moteur.liste()[0]["erreur"] == "sans_son"
    assert list(tmp_path.iterdir()) == []


def test_video_muette_vers_webm(medias, tmp_path):
    moteur, _ = convertir([medias["muette.mp4"]], tmp_path, "WEBM")
    assert moteur.liste()[0]["etat"] == "reussi"


def test_la_qualite_change_le_poids(medias, tmp_path):
    poids = {}
    for qualite in ("basse", "haute"):
        dossier = tmp_path / qualite
        dossier.mkdir()
        moteur, _ = convertir([medias["son.wav"]], dossier, "MP3", qualite)
        poids[qualite] = (dossier / moteur.liste()[0]["sortie"]).stat().st_size
    assert poids["basse"] < poids["haute"]


# --- File, progression, annulation -----------------------------------------------


def test_types_melanges_et_erreur_isolee(medias, images, tmp_path):
    abimee = tmp_path / "plus-tard-abimee.mp4"
    abimee.write_bytes(medias["clip.mp4"].read_bytes())
    sortie = tmp_path / "sortie"
    sortie.mkdir()
    attente = Attente()
    moteur = Moteur(lambda: str(sortie), attente)
    chemins = [medias["clip.mov"], medias["son.flac"], abimee, images["transparente.png"],
               medias["clip.webm"], medias["son.ogg"], images["tournee.jpg"],
               medias["son.m4a"], medias["clip.avi"], images["anime.gif"]]
    avant = {c: hashlib.sha256(c.read_bytes()).hexdigest() for c in chemins}
    ajout = moteur.ajouter([str(c) for c in chemins])
    assert len(ajout["ajoutes"]) == 10
    abimee.write_bytes(abimee.read_bytes()[:600])  # abîmée après l'ajout
    avant[abimee] = hashlib.sha256(abimee.read_bytes()).hexdigest()
    demandes = [{"id": f["id"], "cible": f["cible"]} for f in ajout["ajoutes"]]
    assert moteur.convertir(demandes, "moyenne")["ok"]
    assert attente.fin.wait(120)
    bilan = next(d for e, d in attente.recues if e == "fin")
    assert bilan["reussis"] == 9
    assert {c: hashlib.sha256(c.read_bytes()).hexdigest() for c in chemins} == avant
    assert not list(sortie.glob(".anyx-temp-*"))


def test_progression_envoyee_et_limitee(medias, tmp_path):
    _, attente = convertir([medias["longue.mp4"]], tmp_path, "MKV")
    valeurs = [d["fichier"]["progression"] for e, d in attente.recues
               if e == "fichier" and d["fichier"]["etat"] == "en_cours"]
    intermediaires = [v for v in valeurs if 0 < v < 100]
    assert intermediaires, valeurs
    assert intermediaires == sorted(intermediaires)
    assert max(valeurs) <= 99  # 100 % seulement une fois le fichier vérifié et renommé


def test_annulation_arrete_ffmpeg_vite(medias, tmp_path):
    attente = Attente()
    moteur = Moteur(lambda: str(tmp_path), attente)
    ajout = moteur.ajouter([str(medias["longue.mp4"]), str(medias["clip.mov"])])
    demandes = [{"id": f["id"], "cible": "WEBM"} for f in ajout["ajoutes"]]
    moteur.convertir(demandes, "haute")
    assert _attendre(lambda: moteur.liste()[0]["etat"] == "en_cours")
    time.sleep(0.5)
    debut = time.monotonic()
    moteur.annuler()
    assert attente.fin.wait(10)
    assert time.monotonic() - debut < 2  # cible : moins de 2 secondes
    assert [f["etat"] for f in moteur.liste()] == ["annule", "annule"]
    assert list(tmp_path.iterdir()) == []  # aucun fichier incomplet


def _attendre(condition, delai: float = 10) -> bool:
    fin = time.monotonic() + delai
    while time.monotonic() < fin:
        if condition():
            return True
        time.sleep(0.02)
    return False
