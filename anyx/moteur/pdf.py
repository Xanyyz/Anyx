"""PDF vers images ou texte, avec pypdfium2. Fonctionne sans LibreOffice."""

import logging
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pypdfium2 as pdfium

from ..modeles import ErreurConversion, Fichier
from .controle import Controle
from .images import QUALITE as QUALITE_JPEG

journal = logging.getLogger(__name__)

POINTS_PAR_POUCE = {"basse": 100, "moyenne": 150, "haute": 220}
LIMITE_PIXELS_PAGE = 60_000_000  # une page géante est réduite pour ne pas saturer la mémoire


def ouvrir(chemin: Path) -> "pdfium.PdfDocument":
    """Ouvre un PDF, ou explique pourquoi c'est impossible."""
    # Chargé au premier PDF seulement : pypdfium2 ralentirait l'ouverture d'Anyx de 0,3 s.
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    try:
        return pdfium.PdfDocument(chemin)
    except pdfium.PdfiumError as erreur:
        if erreur.err_code == pdfium_c.FPDF_ERR_PASSWORD:
            raise ErreurConversion("pdf_protege") from erreur
        raise ErreurConversion("abime") from erreur
    except OSError as erreur:
        raise ErreurConversion("abime") from erreur


def verifier(chemin: Path) -> int:
    """Nombre de pages. Sert à refuser dès l'ajout un PDF protégé ou abîmé."""
    document = ouvrir(chemin)
    try:
        pages = len(document)
    finally:
        document.close()
    if pages == 0:
        raise ErreurConversion("abime")
    return pages


def convertir_pdf(fichier: Fichier, temporaire: Path, qualite: str, controle: Controle) -> None:
    document = ouvrir(fichier.chemin)
    try:
        if fichier.format_cible == "TXT":
            _vers_texte(document, temporaire, controle)
        else:
            _vers_images(document, fichier, temporaire, qualite, controle)
    finally:
        document.close()


def _vers_texte(document: "pdfium.PdfDocument", temporaire: Path, controle: Controle) -> None:
    morceaux = []
    for numero in range(len(document)):
        controle.verifier()
        page = document[numero]
        try:
            texte_page = page.get_textpage()
            morceaux.append(texte_page.get_text_range().replace("\r\n", "\n"))
            texte_page.close()
        finally:
            page.close()
        controle.progression(round((numero + 1) / len(document) * 100))
    texte = "\n\n".join(m.strip("\n") for m in morceaux)
    if not texte.strip():
        raise ErreurConversion("pdf_scanne")  # un PDF scanné n'a que des images
    temporaire.write_text(texte + "\n", encoding="utf-8")


def _vers_images(document: "pdfium.PdfDocument", fichier: Fichier, temporaire: Path,
                 qualite: str, controle: Controle) -> None:
    """Une page donne une image. Plusieurs pages donnent une image par page, dans un dossier."""
    total = len(document)
    ext = temporaire.suffix
    if total == 1:
        _rendre(document, 0, temporaire, fichier.format_cible, qualite)
        return
    temporaire.mkdir()  # le moteur publiera ce dossier sous le nom du PDF
    chiffres = len(str(total))
    for numero in range(total):
        controle.verifier()
        nom = f"{fichier.chemin.stem} - page {numero + 1:0{chiffres}d}{ext}"
        _rendre(document, numero, temporaire / nom, fichier.format_cible, qualite)
        controle.progression(round((numero + 1) / total * 100))


def _rendre(document: "pdfium.PdfDocument", numero: int, destination: Path, cible: str,
            qualite: str) -> None:
    import pypdfium2 as pdfium

    page = document[numero]
    try:
        largeur, hauteur = page.get_size()  # en points (1/72 de pouce)
        echelle = POINTS_PAR_POUCE[qualite] / 72
        pixels = largeur * hauteur * echelle * echelle
        if pixels > LIMITE_PIXELS_PAGE:
            echelle *= (LIMITE_PIXELS_PAGE / pixels) ** 0.5
        image = page.render(scale=echelle).to_pil()
    except pdfium.PdfiumError as erreur:
        raise ErreurConversion("abime") from erreur
    finally:
        page.close()
    if cible == "JPEG":
        image.convert("RGB").save(destination, "JPEG", quality=QUALITE_JPEG[qualite])
    else:
        image.save(destination, "PNG")
