"""Documents (DOCX, ODT, TXT, HTML).

Vers PDF, Microsoft Word est utilisé s'il est installé : le PDF est celui que Word ferait.
Sinon LibreOffice, s'il est installé, pour un résultat fidèle. Sinon Anyx les convertit seul,
avec Python, en gardant l'essentiel de la mise en page.
"""

import logging
import os
import re
import subprocess
import winreg
import zipfile
from contextlib import nullcontext
from pathlib import Path

from ..modeles import ErreurConversion, Fichier
from . import chemins, doc_ecriture, doc_lecture, polices, sortie, word
from .controle import Controle

journal = logging.getLogger(__name__)

PAGE_LIBREOFFICE = "https://fr.libreoffice.org/download/telecharger-libreoffice/"
DELAI = 120  # secondes sans résultat avant d'abandonner
TAILLE_MAX_ARCHIVE = 500 * 1024 * 1024  # un DOCX qui se décompresse en plus est refusé

# Filtre d'export de LibreOffice pour chaque format cible.
FILTRES = {
    "PDF": "pdf:writer_pdf_Export",
    "DOCX": 'docx:MS Word 2007 XML',
    "ODT": "odt:writer8",
    "HTML": "html:HTML (StarWriter)",
}
_CLES_REGISTRE = (
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\LibreOffice\UNO\InstallPath"),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\LibreOffice\UNO\InstallPath"),
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\LibreOffice\UNO\InstallPath"),
)


# --- Trouver LibreOffice -----------------------------------------------------------


def trouver_soffice() -> Path | None:
    """Program Files\\LibreOffice\\program d'abord, puis le registre de Windows."""
    for variable in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base:
            chemin = Path(base) / "LibreOffice" / "program" / "soffice.exe"
            if chemin.is_file():
                return chemin
    for racine, cle in _CLES_REGISTRE:
        try:
            with winreg.OpenKey(racine, cle) as ouverte:
                dossier, _ = winreg.QueryValueEx(ouverte, "")
        except OSError:
            continue
        chemin = Path(dossier) / "soffice.exe"
        if chemin.is_file():
            return chemin
    return None


def profil() -> Path:
    """Profil séparé : évite un blocage si LibreOffice est déjà ouvert."""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Anyx" / "libreoffice-profil"


# --- Reconnaître un document ---------------------------------------------------------


def analyser(chemin: Path, format_extension: str) -> str:
    """Le contenu réel décide : un DOCX et un ODT sont tous deux des archives ZIP."""
    if format_extension in ("DOCX", "ODT"):
        return _format_archive(chemin)
    debut = _lire_debut(chemin)
    if b"\x00" in debut:
        raise ErreurConversion("abime")  # un fichier binaire, pas du texte
    return format_extension  # TXT ou HTML : du texte, que LibreOffice saura ouvrir


def _format_archive(chemin: Path) -> str:
    try:
        with zipfile.ZipFile(chemin) as archive:
            if sum(info.file_size for info in archive.infolist()) > TAILLE_MAX_ARCHIVE:
                raise ErreurConversion("abime")  # bombe de décompression
            noms = set(archive.namelist())
            if "mimetype" in noms:
                type_mime = archive.read("mimetype").strip()
                if type_mime == b"application/vnd.oasis.opendocument.text":
                    return "ODT"
            if "word/document.xml" in noms:
                return "DOCX"
    except (zipfile.BadZipFile, OSError, KeyError) as erreur:
        if _lire_debut(chemin).startswith(_SIGNATURE_CHIFFRE):
            raise ErreurConversion("document_protege") from erreur
        raise ErreurConversion("abime") from erreur
    raise ErreurConversion("inconnu")  # une archive, mais pas un document texte


# Un DOCX protégé par un mot de passe n'est plus une archive ZIP : Word le chiffre dans un
# « fichier composé », reconnaissable à ses premiers octets.
_SIGNATURE_CHIFFRE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _lire_debut(chemin: Path) -> bytes:
    try:
        with chemin.open("rb") as fichier:
            return fichier.read(8192)
    except OSError as erreur:
        raise ErreurConversion("abime") from erreur


# --- Convertir -----------------------------------------------------------------------


def convertir_document(fichier: Fichier, temporaire: Path, qualite: str,
                       controle: Controle) -> None:
    soffice = trouver_soffice()
    # Ni Word ni LibreOffice ne lisent les chemins \\?\ des dossiers très profonds : Python oui.
    long = chemins.est_etendu(fichier.chemin) or chemins.est_etendu(temporaire)
    avec_word = (fichier.format_cible == "PDF" and fichier.format_source in ("DOCX", "ODT")
                 and not long and word.disponible())
    if avec_word:
        try:
            _par_word(fichier, temporaire, qualite, controle)
            return
        except ErreurConversion as erreur:
            if erreur.code != "conversion_impossible":
                raise
            journal.warning("Word a échoué sur %s : LibreOffice ou Python à la place",
                            fichier.chemin.name)
        controle.verifier()
    # Vers TXT, il n'y a pas de mise en page à garder : Python suffit. Et LibreOffice 26.8
    # reste bloqué sans rien dire sur un DOCX qui contient un tableau.
    if soffice is not None and not long and fichier.format_cible != "TXT":
        try:
            _par_libreoffice(soffice, fichier, temporaire, controle)
            return
        except ErreurConversion as erreur:
            if erreur.code != "conversion_impossible":
                raise
            journal.warning("LibreOffice a échoué sur %s : conversion avec Python",
                            fichier.chemin.name)
    controle.verifier()
    convertir_avec_python(fichier, temporaire)


# --- Avec Word ----------------------------------------------------------------------


def _par_word(fichier: Fichier, temporaire: Path, qualite: str, controle: Controle) -> None:
    travail = sortie.dossier_temporaire(temporaire.parent)
    try:
        resultat = travail / "resultat.pdf"
        word.convertir_pdf(fichier.chemin, resultat, qualite == "basse", controle)
        if not resultat.is_file() or resultat.stat().st_size == 0:
            raise ErreurConversion("conversion_impossible")
        resultat.replace(temporaire)
    finally:
        sortie.supprimer(travail)


def preparer(fichiers: list[Fichier]) -> None:
    """Des documents arrivent dans la liste : Word se prépare s'ils iront vers PDF."""
    if any(f.type == "document" and f.format_source in ("DOCX", "ODT")
           and f.format_cible == "PDF" and not chemins.est_etendu(f.chemin) for f in fichiers):
        word.prechauffer()


def fin_de_serie() -> None:
    """Appelée quand toute la file est passée : le Word d'Anyx se ferme."""
    word.fermer()


# --- Sans LibreOffice : avec Python --------------------------------------------------

_LECTEURS = {"TXT": doc_lecture.lire_txt, "HTML": doc_lecture.lire_html,
             "DOCX": doc_lecture.lire_docx, "ODT": doc_lecture.lire_odt}


def convertir_avec_python(fichier: Fichier, temporaire: Path) -> None:
    page = None
    try:
        if fichier.format_source == "DOCX":  # Word indique aussi le format de sa page
            blocs, page = doc_lecture.lire_docx_avec_page(fichier.chemin)
        elif fichier.format_source == "ODT":
            blocs, page = doc_lecture.lire_odt_avec_page(fichier.chemin)
        else:
            blocs = _LECTEURS[fichier.format_source](fichier.chemin)
    except ErreurConversion:
        raise
    except Exception as erreur:  # un fichier mal formé peut faire échouer la bibliothèque
        journal.exception("Lecture impossible de %s", fichier.chemin.name)
        raise ErreurConversion("abime") from erreur
    titre = fichier.chemin.stem
    cible = fichier.format_cible
    if cible == "TXT":
        doc_ecriture.ecrire_txt(blocs, temporaire)
    elif cible == "HTML":
        doc_ecriture.ecrire_html(blocs, temporaire, titre)
    elif cible == "DOCX":
        doc_ecriture.ecrire_docx(blocs, temporaire)
    elif cible == "ODT":
        doc_ecriture.ecrire_odt(blocs, temporaire)
    elif cible == "PDF":
        doc_ecriture.ecrire_pdf(blocs, temporaire, titre, page)
    else:
        raise ErreurConversion("demande_invalide")


# --- Avec LibreOffice ----------------------------------------------------------------


def _par_libreoffice(soffice: Path, fichier: Fichier, temporaire: Path,
                     controle: Controle) -> None:
    travail = sortie.dossier_temporaire(temporaire.parent)
    try:
        source = _preparer_source(fichier, travail)
        # En PDF, les polices comptent : celles que Word a téléchargées sont prêtées à LibreOffice.
        avec_polices = fichier.format_cible == "PDF" and fichier.format_source in ("DOCX", "ODT")
        with polices.pretees(source) if avec_polices else nullcontext():
            _lancer(soffice, source, fichier, travail / "resultat", controle)
        produit = _trouver_resultat(travail / "resultat")
        produit.replace(temporaire)
    finally:
        sortie.supprimer(travail)


def _preparer_source(fichier: Fichier, travail: Path) -> Path:
    """Un HTML peut charger des images en ligne : on convertit une copie sans ces liens."""
    if fichier.format_source != "HTML":
        return fichier.chemin
    copie = travail / f"source{fichier.chemin.suffix or '.html'}"
    contenu = fichier.chemin.read_bytes()
    copie.write_bytes(retirer_liens_en_ligne(contenu))
    return copie


_LIEN_EN_LIGNE = rb"(?:https?:|ftp:|//)"
_ATTRIBUTS = rb"(?i)\b(src|srcset|poster|data|background|href|xlink:href|action|lowsrc)(\s*=\s*)"
_MOTIFS_EN_LIGNE = (
    # Valeur entre guillemets qui contient une adresse, même après une autre (srcset).
    re.compile(_ATTRIBUTS + rb"([\"'])[^\"']*?" + _LIEN_EN_LIGNE + rb"[^\"']*\3"),
    # Valeur sans guillemets : poster=https://…
    re.compile(_ATTRIBUTS + rb"()" + _LIEN_EN_LIGNE + rb"[^\s>]*"),
    # CSS : url(https://…) et @import "https://…"
    re.compile(rb"(?i)url\(\s*([\"']?)\s*" + _LIEN_EN_LIGNE + rb"[^)]*\)"),
    re.compile(rb"(?i)@import\s+([\"'])\s*" + _LIEN_EN_LIGNE + rb"[^\"']*\1\s*;?"),
)


def retirer_liens_en_ligne(contenu: bytes) -> bytes:
    """Neutralise toute adresse Internet qui pourrait être chargée pendant la conversion."""
    contenu = _MOTIFS_EN_LIGNE[0].sub(rb"\1\2\3about:blank\3", contenu)
    contenu = _MOTIFS_EN_LIGNE[1].sub(rb"\1\2about:blank", contenu)
    contenu = _MOTIFS_EN_LIGNE[2].sub(rb"url()", contenu)
    contenu = _MOTIFS_EN_LIGNE[3].sub(b"", contenu)
    return contenu


def _filtre_import(fichier: Fichier, source: Path) -> list[str]:
    if fichier.format_source == "HTML":
        return ["--infilter=HTML (StarWriter)"]  # ouvert dans Writer, pas dans Writer/Web
    if fichier.format_source == "TXT":
        try:
            source.read_bytes().decode("utf-8")
            return ["--infilter=Text (encoded):UTF8"]
        except (UnicodeDecodeError, OSError):
            return []  # encodage de Windows : LibreOffice le devine
    return []


def _lancer(soffice: Path, source: Path, fichier: Fichier, sortie_lo: Path,
            controle: Controle) -> None:
    sortie_lo.mkdir()
    commande = [
        str(soffice), "--headless", "--norestore", "--nologo", "--nodefault", "--nolockcheck",
        f"-env:UserInstallation={profil().as_uri()}",
        *_filtre_import(fichier, source),
        "--convert-to", FILTRES[fichier.format_cible],
        "--outdir", str(sortie_lo), str(source),
    ]
    processus = controle.lancer(commande, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        _, erreurs = processus.communicate(timeout=DELAI)
    except subprocess.TimeoutExpired:
        controle.arreter()
        journal.warning("LibreOffice n'a pas répondu en %s s pour %s", DELAI, fichier.chemin.name)
        raise ErreurConversion("conversion_impossible") from None
    finally:
        controle.liberer(processus)
    controle.verifier()
    if processus.returncode != 0:
        journal.warning("LibreOffice a échoué sur %s (code %s) : %s", fichier.chemin.name,
                        processus.returncode, erreurs.decode("utf-8", "replace")[-1000:])


def _trouver_resultat(dossier: Path) -> Path:
    """LibreOffice peut échouer sans le dire : seul le fichier produit fait foi."""
    produits = [p for p in dossier.iterdir() if p.is_file() and p.stat().st_size > 0]
    if len(produits) != 1:
        raise ErreurConversion("conversion_impossible")
    return produits[0]
