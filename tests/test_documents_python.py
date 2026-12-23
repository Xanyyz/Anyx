"""Documents convertis sans LibreOffice : chaque format vers chaque autre, relu ensuite."""

import base64
import html
import io
import re
import threading
import zipfile
from pathlib import Path

import docx
import pypdfium2 as pdfium
import pytest
from odf import draw, table, text
from odf.opendocument import OpenDocumentText, load
from odf.style import Style, TextProperties
from PIL import Image

from anyx import formats
from anyx.moteur import doc_lecture, documents
from anyx.moteur.doc_modele import Image as ImageBloc
from anyx.moteur.doc_modele import Paragraphe, Puce, Tableau, Titre
from anyx.moteur.file_attente import Moteur

PHRASES = ["Rapport d'été", "Les élèves ont réussi", "Première idée", "Deuxième idée",
           "Ville", "Gâteau"]


def petite_image() -> bytes:
    sortie = io.BytesIO()
    Image.new("RGB", (120, 60), (40, 120, 200)).save(sortie, "PNG")
    return sortie.getvalue()


def creer_docx(chemin: Path) -> Path:
    document = docx.Document()
    document.add_heading("Rapport d'été", level=1)
    paragraphe = document.add_paragraph("Les élèves ont ")
    paragraphe.add_run("réussi").bold = True
    paragraphe.add_run(" avec ")
    paragraphe.add_run("style").italic = True
    paragraphe.add_run(" et ")
    paragraphe.add_run("soin").underline = True
    document.add_paragraph("Première idée", style="List Bullet")
    document.add_paragraph("Deuxième idée", style="List Bullet")
    tableau = document.add_table(rows=2, cols=2)
    for (i, j), valeur in {(0, 0): "Ville", (0, 1): "Note", (1, 0): "Lyon",
                           (1, 1): "Gâteau"}.items():
        tableau.cell(i, j).text = valeur
    document.add_picture(io.BytesIO(petite_image()))
    document.save(chemin)
    return chemin


def creer_odt(chemin: Path) -> Path:
    document = OpenDocumentText()
    gras = Style(name="Gras", family="text")
    gras.addElement(TextProperties(fontweight="bold"))
    document.automaticstyles.addElement(gras)
    titre = text.H(outlinelevel=1)
    titre.addText("Rapport d'été")
    document.text.addElement(titre)
    paragraphe = text.P()
    paragraphe.addText("Les élèves ont ")
    span = text.Span(stylename=gras)
    span.addText("réussi")
    paragraphe.addElement(span)
    document.text.addElement(paragraphe)
    liste = text.List()
    for idee in ("Première idée", "Deuxième idée"):
        element = text.ListItem()
        p = text.P()
        p.addText(idee)
        element.addElement(p)
        liste.addElement(element)
    document.text.addElement(liste)
    grille = table.Table(name="T")
    grille.addElement(table.TableColumn(numbercolumnsrepeated=2))
    for valeurs in (("Ville", "Note"), ("Lyon", "Gâteau")):
        ligne = table.TableRow()
        for valeur in valeurs:
            cellule = table.TableCell()
            p = text.P()
            p.addText(valeur)
            cellule.addElement(p)
            ligne.addElement(cellule)
        grille.addElement(ligne)
    document.text.addElement(grille)
    lien = document.addPicture("image.png", "image/png", petite_image())
    p = text.P()
    cadre = draw.Frame(width="3cm", height="1.5cm", anchortype="as-char")
    cadre.addElement(draw.Image(href=lien))
    p.addElement(cadre)
    document.text.addElement(p)
    document.save(str(chemin))
    return chemin


def creer_html(chemin: Path) -> Path:
    image = base64.b64encode(petite_image()).decode()
    chemin.write_text(
        "<!DOCTYPE html><html><head><title>x</title><style>p{color:red}</style>"
        "<script>alert(1)</script></head><body>"
        "<h1>Rapport d'été</h1><p>Les élèves ont <b>réussi</b> avec <i>style</i>.</p>"
        "<ul><li>Première idée</li><li>Deuxième idée<ol><li>Sous-idée</li></ol></li></ul>"
        "<table><tr><th>Ville</th><th>Note</th></tr><tr><td>Lyon</td><td>Gâteau</td></tr>"
        f'</table><img src="data:image/png;base64,{image}">'
        '<img src="https://pistage.example/espion.gif"></body></html>',
        encoding="utf-8")
    return chemin


def creer_txt(chemin: Path) -> Path:
    chemin.write_text("Rapport d'été\n\nLes élèves ont réussi.\n\nPremière idée\nDeuxième idée"
                      "\n\nVille Gâteau\n", encoding="utf-8")
    return chemin


SOURCES = {"rapport.docx": creer_docx, "rapport.odt": creer_odt, "rapport.html": creer_html,
           "rapport.txt": creer_txt}


@pytest.fixture
def sans_libreoffice(monkeypatch):
    monkeypatch.setattr(documents, "trouver_soffice", lambda: None)


@pytest.fixture
def sources(tmp_path: Path) -> dict[str, Path]:
    dossier = tmp_path / "sources"
    dossier.mkdir()
    return {nom: fabrique(dossier / nom) for nom, fabrique in SOURCES.items()}


def texte_du_resultat(chemin: Path) -> str:
    suffixe = chemin.suffix.lower()
    if suffixe == ".pdf":
        document = pdfium.PdfDocument(chemin)
        return "\n".join(document[i].get_textpage().get_text_range() for i in range(len(document)))
    if suffixe == ".docx":
        document = docx.Document(chemin)
        cellules = [c.text for t in document.tables for r in t.rows for c in r.cells]
        return "\n".join([p.text for p in document.paragraphs] + cellules)
    if suffixe == ".odt":
        from odf import teletype

        document = load(str(chemin))
        return "\n".join(teletype.extractText(p) for p in document.getElementsByType(text.P)
                         + document.getElementsByType(text.H))
    contenu = chemin.read_text(encoding="utf-8")
    if suffixe == ".html":
        return html.unescape(re.sub(r"<[^>]+>", "", contenu))
    return contenu


def convertir(source: Path, dossier: Path, cible: str) -> Path:
    fin = threading.Event()
    moteur = Moteur(lambda: str(dossier), lambda e, d: fin.set() if e == "fin" else None)
    ajout = moteur.ajouter([str(source)])
    assert not ajout["refuses"], ajout["refuses"]
    moteur.convertir([{"id": ajout["ajoutes"][0]["id"], "cible": cible}], "moyenne")
    assert fin.wait(60)
    fichier = moteur.liste()[0]
    assert fichier["etat"] == "reussi", fichier["erreur"]
    return dossier / fichier["sortie"]


def _cas():
    for nom in SOURCES:
        source = formats.EXTENSIONS[nom.rsplit(".", 1)[1]]
        for cible in formats.cibles_possibles("document", source):
            yield nom, cible


@pytest.mark.usefixtures("sans_libreoffice")
@pytest.mark.parametrize(("nom", "cible"), list(_cas()))
def test_chaque_conversion_sans_libreoffice(sources, tmp_path, nom, cible):
    dossier = tmp_path / "sortie"
    dossier.mkdir()
    resultat = convertir(sources[nom], dossier, cible)
    contenu = texte_du_resultat(resultat)
    for phrase in PHRASES:
        assert phrase in contenu, (nom, cible, phrase, contenu[:400])
    assert "pistage.example" not in contenu
    if resultat.suffix in (".html", ".txt"):
        assert "pistage.example" not in resultat.read_text(encoding="utf-8")


@pytest.mark.parametrize("nom", ["rapport.docx", "rapport.odt", "rapport.html"])
def test_lecture_garde_la_structure(sources, nom):
    lecteur = {"docx": doc_lecture.lire_docx, "odt": doc_lecture.lire_odt,
               "html": doc_lecture.lire_html}[nom.rsplit(".", 1)[1]]
    blocs = lecteur(sources[nom])
    genres = {type(b) for b in blocs}
    assert {Titre, Paragraphe, Puce, Tableau, ImageBloc} <= genres, genres
    titre = next(b for b in blocs if isinstance(b, Titre))
    assert titre.niveau == 1
    paragraphe = next(b for b in blocs if isinstance(b, Paragraphe))
    assert any(m.gras and m.texte == "réussi" for m in paragraphe.morceaux)
    tableau = next(b for b in blocs if isinstance(b, Tableau))
    assert tableau.colonnes == 2 and len(tableau.lignes) == 2


def test_html_ignore_scripts_et_images_en_ligne(sources):
    blocs = doc_lecture.lire_html(sources["rapport.html"])
    textes = " ".join(str(b) for b in blocs)
    assert "alert" not in textes and "color:red" not in textes
    assert sum(isinstance(b, ImageBloc) for b in blocs) == 1  # seule l'image intégrée
    sous_idee = next(b for b in blocs if isinstance(b, Puce) and b.morceaux[0].texte == "Sous-idée")
    assert sous_idee.niveau == 1 and sous_idee.numero == 1


@pytest.mark.usefixtures("sans_libreoffice")
def test_docx_vers_pdf_garde_l_image_et_la_mise_en_forme(sources, tmp_path):
    resultat = convertir(sources["rapport.docx"], tmp_path, "PDF")
    page = pdfium.PdfDocument(resultat)[0]
    objets = [o.type for o in page.get_objects()]
    assert pdfium.raw.FPDF_PAGEOBJ_IMAGE in objets


@pytest.mark.usefixtures("sans_libreoffice")
def test_vers_docx_et_odt_garde_titres_listes_tableaux_images(sources, tmp_path):
    resultat = convertir(sources["rapport.html"], tmp_path, "DOCX")
    document = docx.Document(resultat)
    styles = [p.style.name for p in document.paragraphs]
    assert "Heading 1" in styles and "List Bullet" in styles and "List Number 2" in styles
    assert len(document.tables) == 1 and len(document.inline_shapes) == 1
    assert any(r.bold for p in document.paragraphs for r in p.runs if r.text == "réussi")
    odt = convertir(sources["rapport.html"], tmp_path, "ODT")
    with zipfile.ZipFile(odt) as archive:
        assert any(n.startswith("Pictures/") for n in archive.namelist())
    assert load(str(odt)).getElementsByType(table.Table)


@pytest.mark.usefixtures("sans_libreoffice")
def test_texte_windows_cp1252(tmp_path):
    source = tmp_path / "ancien.txt"
    source.write_bytes("Café à Noël".encode("cp1252"))
    dossier = tmp_path / "sortie"
    dossier.mkdir()
    assert "Café à Noël" in texte_du_resultat(convertir(source, dossier, "PDF"))


@pytest.mark.usefixtures("sans_libreoffice")
def test_caracteres_hors_arial(tmp_path):
    source = tmp_path / "symboles.txt"
    source.write_text("Flèche → étoile ★ coche ✓", encoding="utf-8")
    dossier = tmp_path / "sortie"
    dossier.mkdir()
    assert "★" in texte_du_resultat(convertir(source, dossier, "PDF"))


def test_libreoffice_en_echec_passe_par_python(tmp_path, sources, monkeypatch):
    monkeypatch.setattr(documents, "trouver_soffice", lambda: tmp_path / "soffice.exe")

    def echec(*_args):
        raise documents.ErreurConversion("conversion_impossible")

    monkeypatch.setattr(documents, "_par_libreoffice", echec)
    resultat = convertir(sources["rapport.txt"], tmp_path, "PDF")
    assert "Gâteau" in texte_du_resultat(resultat)


def test_bombe_de_decompression_refusee(tmp_path, monkeypatch):
    monkeypatch.setattr(documents, "TAILLE_MAX_ARCHIVE", 10_000)
    chemin = tmp_path / "bombe.docx"
    with zipfile.ZipFile(chemin, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"0" * 10_001)
    with pytest.raises(documents.ErreurConversion) as erreur:
        documents.analyser(chemin, "DOCX")
    assert erreur.value.code == "abime"
