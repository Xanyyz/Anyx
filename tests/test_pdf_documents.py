"""PDF (pypdfium2) et documents (LibreOffice, si installé)."""

import threading
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytest
from PIL import Image

from anyx import formats
from anyx.modeles import ErreurConversion
from anyx.moteur import analyse, documents, file_attente, sortie
from anyx.moteur.file_attente import Moteur

LIBREOFFICE = documents.trouver_soffice()
avec_libreoffice = pytest.mark.skipif(LIBREOFFICE is None, reason="LibreOffice non installé")


def pdf_texte(chemin: Path, pages: list[str]) -> Path:
    """Écrit un petit PDF valide, une ligne de texte par page (police Helvetica)."""
    objets = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    enfants = []
    for texte in pages:
        flux = f"BT /F1 24 Tf 72 720 Td ({texte}) Tj ET".encode("latin-1")
        n_page, n_flux = len(objets) + 1, len(objets) + 2
        enfants.append(f"{n_page} 0 R")
        objets.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                      f"/Contents {n_flux} 0 R /Resources << /Font << /F1 << /Type /Font "
                      f"/Subtype /Type1 /BaseFont /Helvetica >> >> >> >>")
        objets.append(f"<< /Length {len(flux)} >>\nstream\n{flux.decode('latin-1')}\nendstream")
    objets[1] = f"<< /Type /Pages /Kids [{' '.join(enfants)}] /Count {len(pages)} >>"
    contenu = bytearray(b"%PDF-1.4\n")
    positions = []
    for numero, objet in enumerate(objets, 1):
        positions.append(len(contenu))
        contenu += f"{numero} 0 obj\n{objet}\nendobj\n".encode("latin-1")
    debut_xref = len(contenu)
    contenu += f"xref\n0 {len(objets) + 1}\n0000000000 65535 f \n".encode()
    for position in positions:
        contenu += f"{position:010d} 00000 n \n".encode()
    contenu += (f"trailer\n<< /Size {len(objets) + 1} /Root 1 0 R >>\n"
                f"startxref\n{debut_xref}\n%%EOF\n").encode()
    chemin.write_bytes(bytes(contenu))
    return chemin


@pytest.fixture
def pdfs(tmp_path: Path) -> dict[str, Path]:
    dossier = tmp_path / "pdf"
    dossier.mkdir()
    pdf_texte(dossier / "rapport.pdf", ["Bonjour Anyx"])
    pdf_texte(dossier / "contrat.pdf", ["Page un", "Page deux", "Page trois"])
    Image.new("RGB", (400, 500), "white").save(dossier / "scan.pdf")  # aucune ligne de texte
    (dossier / "abime.pdf").write_bytes(b"%PDF-1.4\nrien de valable")
    return {p.name: p for p in dossier.iterdir()}


class Attente:
    def __init__(self):
        self.fin = threading.Event()
        self.bilan: dict = {}

    def __call__(self, evenement, donnees):
        if evenement == "fin":
            self.bilan = donnees
            self.fin.set()


def convertir(chemins, sortie_dossier: Path, cible: str, qualite: str = "moyenne") -> Moteur:
    attente = Attente()
    moteur = Moteur(lambda: str(sortie_dossier), attente)
    ajout = moteur.ajouter([str(c) for c in chemins])
    assert not ajout["refuses"], ajout["refuses"]
    moteur.convertir([{"id": f["id"], "cible": cible} for f in ajout["ajoutes"]], qualite)
    assert attente.fin.wait(150)
    return moteur


# --- PDF ---------------------------------------------------------------------------


def test_pdf_reconnu_meme_mal_nomme(pdfs, tmp_path):
    copie = tmp_path / "rapport.png"
    copie.write_bytes(pdfs["rapport.pdf"].read_bytes())
    assert analyse.analyser(copie).type == "pdf"
    assert formats.cibles_possibles("pdf", "PDF") == ["PNG", "JPEG", "TXT"]


def test_pdf_abime_refuse(pdfs):
    with pytest.raises(ErreurConversion) as erreur:
        analyse.analyser(pdfs["abime.pdf"])
    assert erreur.value.code == "abime"


def test_pdf_protege_refuse(pdfs, monkeypatch):
    def protege(_chemin):
        raise pdfium.PdfiumError("mot de passe", err_code=pdfium_c.FPDF_ERR_PASSWORD)

    monkeypatch.setattr(pdfium, "PdfDocument", protege)
    with pytest.raises(ErreurConversion) as erreur:
        analyse.analyser(pdfs["rapport.pdf"])
    assert erreur.value.code == "pdf_protege"


def test_pdf_vers_texte(pdfs, tmp_path):
    moteur = convertir([pdfs["contrat.pdf"]], tmp_path, "TXT")
    texte = (tmp_path / moteur.liste()[0]["sortie"]).read_text(encoding="utf-8")
    assert [ligne for ligne in texte.splitlines() if ligne] == ["Page un", "Page deux",
                                                                "Page trois"]


def test_pdf_scanne_vers_texte(pdfs, tmp_path):
    dossier = tmp_path / "sortie"
    dossier.mkdir()
    moteur = convertir([pdfs["scan.pdf"]], dossier, "TXT")
    assert moteur.liste()[0]["erreur"] == "pdf_scanne"
    assert list(dossier.iterdir()) == []


def test_une_page_donne_une_image(pdfs, tmp_path):
    moteur = convertir([pdfs["rapport.pdf"]], tmp_path, "PNG")
    with Image.open(tmp_path / moteur.liste()[0]["sortie"]) as image:
        largeur, hauteur = image.size  # 8,5 × 11 pouces à 150 points par pouce
        assert (largeur, abs(hauteur - 1650) <= 1) == (1275, True)


def test_plusieurs_pages_dans_un_sous_dossier(pdfs, tmp_path):
    (tmp_path / "contrat").mkdir()  # déjà pris : le sous-dossier devient « contrat (1) »
    moteur = convertir([pdfs["contrat.pdf"]], tmp_path, "JPEG")
    fichier = moteur.liste()[0]
    assert fichier["etat"] == "reussi" and fichier["sortie"] == "contrat (1)"
    noms = sorted(p.name for p in (tmp_path / "contrat (1)").iterdir())
    assert noms == ["contrat - page 1.jpg", "contrat - page 2.jpg", "contrat - page 3.jpg"]
    assert not list(tmp_path.glob(".anyx-temp-*"))


@pytest.mark.parametrize(("qualite", "largeur"), [("basse", 850), ("haute", 1870)])
def test_qualite_des_pages(pdfs, tmp_path, qualite, largeur):
    moteur = convertir([pdfs["rapport.pdf"]], tmp_path, "PNG", qualite)
    with Image.open(tmp_path / moteur.liste()[0]["sortie"]) as image:
        assert abs(image.width - largeur) <= 1


def test_image_vers_pdf_puis_retour(images, tmp_path):
    moteur = convertir([images["tournee.jpg"]], tmp_path, "PDF")
    resultat = tmp_path / moteur.liste()[0]["sortie"]
    assert len(pdfium.PdfDocument(resultat)) == 1
    retour = tmp_path / "retour"
    retour.mkdir()
    assert convertir([resultat], retour, "PNG").liste()[0]["etat"] == "reussi"


# --- Documents ---------------------------------------------------------------------


def archive(chemin: Path, contenu: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(chemin, "w") as zip_:
        for nom, donnees in contenu.items():
            zip_.writestr(nom, donnees)
    return chemin


def test_le_contenu_d_un_document_decide(tmp_path):
    odt = archive(tmp_path / "vraiment-odt.docx",
                  {"mimetype": b"application/vnd.oasis.opendocument.text", "content.xml": b""})
    docx = archive(tmp_path / "lettre.docx", {"word/document.xml": b"<w:document/>"})
    tableur = archive(tmp_path / "tableur.odt",
                      {"mimetype": b"application/vnd.oasis.opendocument.spreadsheet"})
    (tmp_path / "faux.docx").write_bytes(b"pas une archive")
    (tmp_path / "binaire.txt").write_bytes(b"\x00\x01\x02")
    (tmp_path / "notes.txt").write_text("Bonjour", encoding="utf-8")
    assert analyse.analyser(odt).format_source == "ODT"
    assert analyse.analyser(docx).format_source == "DOCX"
    assert analyse.analyser(tmp_path / "notes.txt").format_source == "TXT"
    for nom, code in [("tableur.odt", "inconnu"), ("faux.docx", "abime"),
                      ("binaire.txt", "abime")]:
        with pytest.raises(ErreurConversion) as erreur:
            analyse.analyser(tmp_path / nom)
        assert erreur.value.code == code, nom
    assert tableur.exists()


def test_html_sans_liens_en_ligne():
    html = (b'<html><head><link href="https://suivi.example/a.css">'
            b'<style>@import "http://x.example/b.css"; body{background:url(//x.example/c.png)}'
            b'</style></head><body><img src="https://pixel.example/p.gif" alt="a">'
            b"<img src='image-locale.png'><img srcset=\"locale.png 1x, http://x.example/d.png 2x\">"
            b"<video poster=https://y.example/v.jpg></video>"
            b'<a href="https://site.example">lien</a></body></html>')
    propre = documents.retirer_liens_en_ligne(html)
    for adresse in (b"suivi.example", b"x.example", b"y.example", b"pixel.example",
                    b"site.example"):
        assert adresse not in propre
    assert b"image-locale.png" in propre and b"lien</a>" in propre


def test_trouver_libreoffice(tmp_path, monkeypatch):
    programme = tmp_path / "PF" / "LibreOffice" / "program"
    programme.mkdir(parents=True)
    (programme / "soffice.exe").touch()
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "PF"))
    assert documents.trouver_soffice() == programme / "soffice.exe"


def test_sans_libreoffice_le_document_est_converti_avec_python(tmp_path, images, monkeypatch):
    monkeypatch.setattr(documents, "trouver_soffice", lambda: None)
    texte = tmp_path / "notes.txt"
    texte.write_text("Bonjour", encoding="utf-8")
    sortie_dossier = tmp_path / "sortie"
    sortie_dossier.mkdir()
    attente = Attente()
    moteur = Moteur(lambda: str(sortie_dossier), attente)
    ajout = moteur.ajouter([str(texte), str(images["transparente.png"])])
    moteur.convertir([{"id": f["id"], "cible": f["cible"]} for f in ajout["ajoutes"]], "moyenne")
    assert attente.fin.wait(30)
    assert attente.bilan["reussis"] == 2
    assert (sortie_dossier / "notes.pdf").is_file()


def test_supprimer_refuse_ce_qui_n_est_pas_a_anyx(tmp_path):
    precieux = tmp_path / "precieux.docx"
    precieux.write_bytes(b"x")
    with pytest.raises(ValueError):
        sortie.supprimer(precieux)
    assert precieux.exists()


def test_documents_dans_la_table():
    assert file_attente.type_disponible("document")
    # Toutes les cibles sauf TXT, que Python écrit toujours lui-même.
    assert set(documents.FILTRES) == set(formats.TYPES["document"].cibles) - {"TXT"}


# --- Avec LibreOffice installé -------------------------------------------------------


@avec_libreoffice
@pytest.mark.parametrize("cible", ["PDF", "DOCX", "ODT", "HTML"])
def test_texte_vers_chaque_format(tmp_path, cible):
    texte = tmp_path / "notes.txt"
    texte.write_text("Bonjour Anyx, avec des accents : é à ç.", encoding="utf-8")
    sortie_dossier = tmp_path / "sortie"
    sortie_dossier.mkdir()
    fichier = convertir([texte], sortie_dossier, cible).liste()[0]
    assert fichier["etat"] == "reussi", fichier["erreur"]
    assert fichier["sortie"].endswith("." + formats.extension_sortie(cible))


@avec_libreoffice
@pytest.mark.parametrize("source", ["DOCX", "ODT", "HTML"])
def test_chaque_document_vers_pdf_et_txt(tmp_path, source):
    texte = tmp_path / "notes.txt"
    texte.write_text("Bonjour Anyx", encoding="utf-8")
    depart = tmp_path / "depart"
    depart.mkdir()
    document = depart / convertir([texte], depart, source).liste()[0]["sortie"]
    for cible in ("PDF", "TXT"):
        dossier = tmp_path / cible
        dossier.mkdir()
        fichier = convertir([document], dossier, cible).liste()[0]
        assert fichier["etat"] == "reussi", (source, cible, fichier["erreur"])
    resultat = (tmp_path / "TXT" / f"{document.stem}.txt").read_text(encoding="utf-8-sig")
    assert "Bonjour Anyx" in resultat
