"""Trouver les fichiers des polices d'un document, et prêter celles d'Office à LibreOffice.

Sans Word ni LibreOffice, Anyx écrit lui-même le PDF : il lui faut le fichier de chaque police
(Aptos, Calibri…), en version normale, grasse et italique. Il les cherche parmi les polices de
Windows, puis parmi celles que Word a téléchargées.

Avec LibreOffice, les polices d'Office lui sont prêtées le temps d'une conversion en PDF.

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
import winreg
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache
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


# --- Les fichiers d'une famille de polices, pour écrire un PDF -------------------------

_CLE_POLICES = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
_SUFFIXES = ((" bold italic", "BI"), (" bold oblique", "BI"), (" italic", "I"),
             (" oblique", "I"), (" bold", "B"), (" regular", ""))
_STYLES_NOMMES = {"regular": "", "normal": "", "bold": "B", "italic": "I", "oblique": "I",
                  "bold italic": "BI", "bold oblique": "BI"}


class FichierPolice(type(Path())):
    """Le fichier d'une police. Dans une collection (.ttc), numero dit laquelle prendre."""

    def __init__(self, *segments, numero: int = 0):
        super().__init__(*segments)
        self.numero = numero


def _numero(chemin: Path) -> int:
    return getattr(chemin, "numero", 0)


@cache
def _index_windows() -> dict[str, dict[str, Path]]:
    return _registre()[0]


@cache
def _registre() -> tuple[dict[str, dict[str, Path]], dict[str, dict[str, Path]]]:
    """Les polices installées, d'après le registre : « aptos » -> {"": …, "B": …}.
    À part, les collections (« Cambria & Cambria Math », dans cambria.ttc)."""
    collections: dict[str, dict[str, Path]] = {}
    racine = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
    perso = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    index: dict[str, dict[str, Path]] = {}
    for ruche, dossier in ((winreg.HKEY_LOCAL_MACHINE, racine),
                           (winreg.HKEY_CURRENT_USER, perso / "Microsoft" / "Windows" / "Fonts")):
        try:
            cle = winreg.OpenKey(ruche, _CLE_POLICES)
        except OSError:
            continue
        with cle:
            for numero in range(10000):
                try:
                    nom, fichier, _type = winreg.EnumValue(cle, numero)
                except OSError:
                    break
                nom = re.sub(r"\s*\((TrueType|OpenType)\)$", "", str(nom)).strip()
                if not isinstance(fichier, str):
                    continue
                chemin = Path(fichier) if Path(fichier).is_absolute() else dossier / fichier
                suffixe_fichier = chemin.suffix.lower()
                if suffixe_fichier not in (".ttf", ".otf", ".ttc"):
                    continue
                collection = suffixe_fichier == ".ttc" or "&" in nom
                for partie in nom.split("&"):
                    famille, style = _style_du_nom(partie.strip())
                    rangement = collections if collection else index
                    rangement.setdefault(famille.casefold(), {}).setdefault(style, chemin)
    return index, collections


def _style_du_nom(nom: str) -> tuple[str, str]:
    for suffixe, code in _SUFFIXES:
        if nom.lower().endswith(suffixe):
            return nom[: -len(suffixe)], code
    return nom, ""


def _dans_collection(chemin: Path, nom: str, style: str) -> FichierPolice | None:
    """La police « nom » de ce style, dans une collection .ttc."""
    from fontTools.ttLib import TTLibError
    from fontTools.ttLib.ttCollection import TTCollection

    try:
        with TTCollection(str(chemin), lazy=True) as collection:
            for numero, police in enumerate(collection.fonts):
                table = police["name"]
                famille, sous_famille = table.getDebugName(1), table.getDebugName(2)
                if (famille or "").casefold() == nom.casefold() and _STYLES_NOMMES.get(
                        (sous_famille or "").lower()) == style:
                    return FichierPolice(chemin, numero=numero)
    except (TTLibError, OSError, KeyError, AttributeError):
        return None
    return None


def _noms_police(chemin: Path) -> tuple[str, str] | None:
    """(famille, style) écrits dans le fichier, par exemple ("Aptos", "Bold")."""
    from fontTools.ttLib import TTFont, TTLibError

    try:
        with TTFont(str(chemin), lazy=True) as police:
            table = police["name"]
            famille, style = table.getDebugName(1), table.getDebugName(2)
    except (TTLibError, OSError, KeyError, AttributeError):
        return None
    if not famille or not style:
        return None
    return famille, style


def _famille_office(nom: str) -> dict[str, Path]:
    trouves: dict[str, Path] = {}
    for dossier in dossiers_office():
        famille = dossier / nom
        if not famille.is_dir():
            continue
        for fichier in sorted(famille.iterdir()):
            if fichier.suffix.lower() not in EXTENSIONS:
                continue
            noms = _noms_police(fichier)
            if noms and noms[0].casefold() == nom.casefold():
                style = _STYLES_NOMMES.get(noms[1].lower())
                if style is not None:
                    trouves.setdefault(style, fichier)
    return trouves


def _contours_truetype(chemin: Path) -> bool:
    """fpdf2 ne sait écrire que les polices à contours TrueType (table « glyf »)."""
    return _contours(str(chemin), _numero(chemin))


@cache
def _contours(chemin: str, numero: int) -> bool:
    from fontTools.ttLib import TTFont, TTLibError

    try:
        with TTFont(chemin, lazy=True, fontNumber=numero) as police:
            return "glyf" in police
    except (TTLibError, OSError):
        return False


@cache
def fichiers_famille(nom: str) -> dict[str, Path]:
    """Les fichiers de la famille : {"": normal, "B": gras, "I": italique, "BI": les deux}.
    Vide si la police n'est ni dans Windows ni dans Office."""
    trouves = dict(_index_windows().get(nom.casefold(), {}))
    if "" not in trouves:
        trouves = {**_famille_office(nom), **trouves}
    for style, chemin in _registre()[1].get(nom.casefold(), {}).items():
        if style not in trouves and (police := _dans_collection(chemin, nom, style)):
            trouves[style] = police
    return {style: chemin for style, chemin in trouves.items()
            if chemin.is_file() and _contours_truetype(chemin)}


def hauteur_de_ligne(chemin: Path) -> float:
    """Hauteur d'une ligne simple, en multiple de la taille, comme Word la calcule.
    Une police récente (Aptos) demande qu'on lise ses mesures typographiques
    (drapeau USE_TYPO_METRICS) ; sinon Word prend les mesures Windows, plus l'interligne
    externe que la police prévoit au-delà (Arial, Times)."""
    return _hauteur(str(chemin), _numero(chemin))


@cache
def _hauteur(chemin: str, numero: int) -> float:
    from fontTools.ttLib import TTFont, TTLibError

    try:
        with TTFont(chemin, lazy=True, fontNumber=numero) as police:
            unites = police["head"].unitsPerEm
            os2, hhea = police["OS/2"], police["hhea"]
            if os2.fsSelection & (1 << 7):
                hauteur = os2.sTypoAscender - os2.sTypoDescender + os2.sTypoLineGap
            else:
                windows = os2.usWinAscent + os2.usWinDescent
                externe = hhea.lineGap - (windows - (hhea.ascent - hhea.descent))
                hauteur = windows + max(0, externe)
    except (TTLibError, OSError, KeyError, AttributeError):
        return 1.15
    if not unites or hauteur <= 0:
        return 1.15
    return hauteur / unites
