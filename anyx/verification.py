"""Autotest du programme installé : Anyx.exe --verifier rapport.json

Crée de petits fichiers dans un dossier temporaire, les convertit vers chaque format proposé,
puis écrit un rapport. Sert à vérifier qu'il ne manque rien au programme, sur n'importe quel PC.
Ne touche à aucun fichier de l'utilisateur.
"""

import json
import platform
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from PIL import Image

from . import __version__
from .moteur import documents, outils
from .moteur.doc_ecriture import ecrire_docx, ecrire_html, ecrire_odt, ecrire_pdf, ecrire_txt
from .moteur.doc_modele import Morceau, Paragraphe, Puce, Tableau, Titre
from .moteur.file_attente import Moteur

BLOCS = [
    Titre(1, [Morceau("Vérification d'Anyx")]),
    Paragraphe([Morceau("Les élèves ont "), Morceau("réussi", gras=True), Morceau(".")]),
    Puce([Morceau("Première idée")]),
    Tableau([[[Morceau("Ville")], [Morceau("Note")]], [[Morceau("Lyon")], [Morceau("18")]]]),
]


def creer_sources(dossier: Path) -> list[Path]:
    sources = []
    image = Image.new("RGBA", (64, 48), (0, 0, 0, 0))
    image.paste((79, 124, 255, 255), (8, 8, 40, 40))
    image.save(dossier / "image.png")
    sources.append(dossier / "image.png")
    titre = "Vérification"
    ecritures = {"document.docx": lambda c: ecrire_docx(BLOCS, c),
                 "document.odt": lambda c: ecrire_odt(BLOCS, c),
                 "document.html": lambda c: ecrire_html(BLOCS, c, titre),
                 "document.txt": lambda c: ecrire_txt(BLOCS, c),
                 "document.pdf": lambda c: ecrire_pdf(BLOCS, c, titre)}
    for nom, ecrire in ecritures.items():
        ecrire(dossier / nom)
        sources.append(dossier / nom)
    ffmpeg = outils.chemin_outil("ffmpeg")
    if ffmpeg:
        for nom, arguments in (
            ("video.mp4", ["-f", "lavfi", "-i", "testsrc=size=64x48:rate=10:duration=1",
                           "-f", "lavfi", "-i", "sine=duration=1", "-c:v", "libx264",
                           "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]),
            ("son.wav", ["-f", "lavfi", "-i", "sine=duration=1"]),
        ):
            subprocess.run([str(ffmpeg), "-v", "error", "-y", *arguments, str(dossier / nom)],
                           check=True, creationflags=outils.SANS_FENETRE, timeout=60)
            sources.append(dossier / nom)
    return sources


def convertir_tout(sources: list[Path], sortie: Path, qualite: str = "basse") -> list[dict]:
    """Chaque source vers chacun des formats que la roue lui propose."""
    resultats = []
    fin = threading.Event()
    moteur = Moteur(lambda: str(sortie), lambda e, _d: fin.set() if e == "fin" else None)
    for source in sources:
        ajout = moteur.ajouter([str(source)])
        if not ajout["ajoutes"]:
            resultats.append({"source": source.name, "cible": None, "ok": False,
                              "erreur": ajout["refuses"][0]["code"]})
            continue
        for cible in ajout["ajoutes"][0]["cibles"]:
            moteur.vider()
            fichier = moteur.ajouter([str(source)])["ajoutes"][0]
            fin.clear()
            debut = time.monotonic()
            moteur.convertir([{"id": fichier["id"], "cible": cible}], qualite)
            fin.wait(300)
            moteur.attendre(30)  # « fin » part juste avant que le fil de conversion se termine
            etat = moteur.liste()[0]
            resultats.append({"source": source.name, "cible": cible,
                              "ok": etat["etat"] == "reussi", "erreur": etat["erreur"],
                              "secondes": round(time.monotonic() - debut, 2)})
        moteur.vider()
    return resultats


def verifier(rapport: Path) -> int:
    with tempfile.TemporaryDirectory(prefix="anyx-verification-") as temporaire:
        dossier = Path(temporaire)
        (dossier / "sortie").mkdir()
        sources = creer_sources(dossier)
        resultats = convertir_tout(sources, dossier / "sortie")
    contenu = {
        "version": __version__,
        "windows": platform.platform(),
        "ffmpeg": str(outils.chemin_outil("ffmpeg")),
        "libreoffice": str(documents.trouver_soffice()),
        "conversions": len(resultats),
        "reussies": sum(r["ok"] for r in resultats),
        "resultats": resultats,
    }
    rapport.write_text(json.dumps(contenu, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if resultats and all(r["ok"] for r in resultats) else 1
