"""Polices d'Office prêtées à LibreOffice le temps d'une conversion en PDF.

Word télécharge certaines polices, dont Aptos (sa police par défaut depuis 2024), dans un dossier
à lui que les autres programmes ne voient pas. Sans elles, LibreOffice en met d'autres à la place :
du Times pour le texte, une police très épaisse pour le gras. Anyx les prête donc à Windows,
pour la session seulement et le temps de la conversion (AddFontResourceEx), puis les rend.
Rien n'est copié ni installé, et seules les polices utilisées par le document sont prêtées.
"""

import ctypes
import logging
import os
import re
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

journal = logging.getLogger(__name__)

EXTENSIONS = {".ttf", ".otf", ".ttc"}
MAX_FICHIERS = 200
TAILLE_MAX_PARTIE = 20 * 1024 * 1024

# Là où un DOCX ou un ODT nomme ses polices.
_PARTIES = re.compile(
    r"word/(document|styles|fontTable|numbering|header\d*|footer\d*)\.xml|word/theme/theme\d*\.xml"
    r"|content\.xml|styles\.xml")
_NOMS = re.compile(
    rb'(?:w:name|w:ascii|w:hAnsi|w:cs|w:eastAsia|typeface|svg:font-family|style:name)="([^"]{1,100})"')

_gdi = ctypes.WinDLL("gdi32")
_gdi.AddFontResourceExW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
_gdi.RemoveFontResourceExW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]


def dossiers_office() -> list[Path]:
    """Les polices téléchargées par Office, rangées par famille : CloudFonts\\Aptos\\….ttf"""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return sorted((Path(base) / "Microsoft" / "FontCache").glob("*/CloudFonts"))


def polices_du_document(chemin: Path) -> set[str]:
    """Les noms de polices d'un DOCX ou d'un ODT, en minuscules. Rien si on ne peut pas lire."""
    noms: set[str] = set()
    try:
        with zipfile.ZipFile(chemin) as archive:
            for info in archive.infolist():
                if _PARTIES.fullmatch(info.filename) and info.file_size <= TAILLE_MAX_PARTIE:
                    for brut in _NOMS.findall(archive.read(info)):
                        nom = brut.decode("utf-8", "replace")
                        nom = nom.replace("&apos;", "").replace("&quot;", "").strip("'\" ")
                        if nom:
                            noms.add(nom.casefold())
    except (zipfile.BadZipFile, OSError, KeyError):
        pass
    return noms


def fichiers_a_preter(noms: set[str]) -> list[Path]:
    fichiers: list[Path] = []
    for dossier in dossiers_office():
        try:
            familles = [f for f in dossier.iterdir() if f.is_dir() and f.name.casefold() in noms]
            for famille in familles:
                fichiers += sorted(f for f in famille.iterdir()
                                   if f.is_file() and f.suffix.lower() in EXTENSIONS)
        except OSError:
            continue
    return fichiers[:MAX_FICHIERS]


@contextmanager
def pretees(document: Path) -> Iterator[int]:
    """Prête à Windows les polices d'Office du document, puis les rend, quoi qu'il arrive."""
    fichiers = fichiers_a_preter(polices_du_document(document))
    pretes = [f for f in fichiers if _gdi.AddFontResourceExW(str(f), 0, None)]
    if pretes:
        journal.info("%d police(s) d'Office prêtée(s) à LibreOffice", len(pretes))
    try:
        yield len(pretes)
    finally:
        for fichier in pretes:
            _gdi.RemoveFontResourceExW(str(fichier), 0, None)
