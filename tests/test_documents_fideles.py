"""Sans Word ni LibreOffice : polices, tailles, couleurs, alignements et puces sont gardés."""

import re

import pypdfium2 as pdfium
import pytest

from anyx.moteur import doc_docx, doc_ecriture, doc_lecture, documents, polices
from anyx.moteur.doc_modele import Morceau, Paragraphe, Puce, Titre
from tests.exemples_docx import creer_docx_cours
from tests.test_cas_limites import lancer


@pytest.fixture
def sans_libreoffice(monkeypatch):
    monkeypatch.setattr(documents, "trouver_soffice", lambda: None)


@pytest.fixture
def cours(tmp_path):
    return creer_docx_cours(tmp_path / "cours.docx")


def test_docx_lu_avec_polices_couleurs_alignement_et_puces(cours):
    blocs = doc_lecture.lire_docx(cours)
    titre = blocs[0]
    assert isinstance(titre, Paragraphe) and titre.alignement == "centre"
    assert titre.morceaux[0].police == "Aptos" and titre.morceaux[0].taille == 11
    puces = [(b.niveau, b.symbole, b.morceaux[0].texte) for b in blocs if isinstance(b, Puce)]
    assert puces == [(0, "-", "L'hémisphère gauche"), (0, "-", "Aphasie de Broca :"),
                     (1, "o", "Lobe frontal inférieur gauche"), (0, "a)", "Première étape"),
                     (0, "b)", "Deuxième étape")]
    lesion = next(b for b in blocs if isinstance(b, Paragraphe) and b.morceaux[0].texte == "Lésion")
    apparences = [(m.texte.strip(), m.gras, m.couleur) for m in lesion.morceaux]
    assert ("hyperactif", False, "1F4EE0") in apparences
    assert ("désinhibition", True, None) in apparences
    section = blocs[-1]
    assert isinstance(section, Titre) and section.niveau == 1
    assert section.morceaux[0].couleur is not None  # le bleu du style « Titre 1 »


def polices_du_pdf(chemin) -> set[str]:
    contenu = chemin.read_bytes()
    return {n.split(b"+")[-1].decode() for n in re.findall(rb"/BaseFont\s*/([^\s/>\]]+)", contenu)}


def test_pdf_par_python_fidele(cours, tmp_path, sans_libreoffice):
    sortie = tmp_path / "Convertis"
    sortie.mkdir()
    _moteur, _ajout, bilan = lancer([cours], sortie, {"cours.docx": "PDF"})
    assert bilan["reussis"] == 1
    pdf = sortie / "cours.pdf"
    assert b"fpdf" in pdf.read_bytes().lower() or b"Anyx" in pdf.read_bytes()  # écrit par Anyx

    # La vraie police, si elle est sur ce PC (Aptos l'est quand Word 365 est installé).
    noms = polices_du_pdf(pdf)
    if polices.fichiers_famille("Aptos"):
        assert any(n.startswith("Aptos") for n in noms), noms
    else:
        assert any(n.startswith("Arial") for n in noms), noms

    with pdfium.PdfDocument(pdf) as document:
        page = document[0]
        texte = page.get_textpage()
        contenu = texte.get_text_range()
        # Les vrais symboles des listes, devant leur texte
        assert re.search(r"-\s*L'hémisphère gauche", contenu)
        assert re.search(r"o\s*Lobe frontal inférieur gauche", contenu)
        assert re.search(r"a\)\s*Première étape", contenu) and re.search(r"b\)\s*Deux", contenu)
        # Le titre est centré : son milieu est au milieu de la page
        debut = contenu.index("Lobe / régions")
        gauche = texte.get_charbox(debut)[0]
        droite = texte.get_charbox(debut + len("Lobe / régions") - 1)[2]
        assert abs((gauche + droite) / 2 - page.get_width() / 2) < 3
        # Le mot en bleu est bien bleu
        image = page.render(scale=2).to_pil().convert("RGB")
    couleurs = image.getcolors(image.width * image.height)
    bleus = sum(n for n, (r, g, b) in couleurs if b > 180 and r < 110 and g < 140)
    assert bleus > 30


def test_police_introuvable_remplacee_par_arial(tmp_path):
    blocs = [Paragraphe([Morceau("Bonjour", police="Police Qui N'Existe Pas", taille=14)])]
    doc_ecriture.ecrire_pdf(blocs, tmp_path / "x.pdf", "x")
    assert any(n.startswith("Arial") for n in polices_du_pdf(tmp_path / "x.pdf"))


def test_vers_odt_docx_html_garde_polices_couleurs_alignement(cours, tmp_path):
    blocs = doc_lecture.lire_docx(cours)
    doc_ecriture.ecrire_odt(blocs, tmp_path / "x.odt")
    doc_ecriture.ecrire_docx(blocs, tmp_path / "x.docx")
    doc_ecriture.ecrire_html(blocs, tmp_path / "x.html", "x")
    for relus in (doc_lecture.lire_odt(tmp_path / "x.odt"),
                  doc_lecture.lire_docx(tmp_path / "x.docx"),
                  doc_lecture.lire_html(tmp_path / "x.html")):
        assert relus[0].alignement == "centre"
        assert relus[0].morceaux[-1].police == "Aptos"
        couleurs = {m.couleur for b in relus for m in getattr(b, "morceaux", [])}
        assert "1F4EE0" in couleurs
    page = (tmp_path / "x.html").read_text(encoding="utf-8")
    assert "list-style-type:&quot;o &quot;" in page  # la puce « o » de la sous-liste


def test_html_center_font_et_align():
    blocs = doc_lecture.lire_html_texte(
        '<center>Titre <font color="red" face="Georgia">rouge</font></center>'
        '<p align="right" style="font-size:12px">droite</p>'
        '<p style="text-align:justify">justifié <span style="color:rgb(31,78,224);'
        'font-family:\'Aptos\', sans-serif">bleu</span></p><p>normal</p>')
    assert [b.alignement for b in blocs] == ["centre", "droite", "justifie", None]
    assert (blocs[0].morceaux[-1].couleur, blocs[0].morceaux[-1].police) == ("FF0000", "Georgia")
    assert blocs[1].morceaux[0].taille == 9
    assert (blocs[2].morceaux[-1].couleur, blocs[2].morceaux[-1].police) == ("1F4EE0", "Aptos")


def test_nom_de_police_sans_danger_dans_le_html(tmp_path):
    blocs = [Paragraphe([Morceau("x", police="Evil\"><script>alert(1)</script>")])]
    doc_ecriture.ecrire_html(blocs, tmp_path / "x.html", "x")
    assert "<script>" not in (tmp_path / "x.html").read_text(encoding="utf-8")


def test_symboles_de_word_traduits():
    assert doc_docx.symbole_lisible("\uf0b7") == "•"  # la puce ronde de la police Symbol
    assert doc_docx.symbole_lisible("\uf0a7") == "▪"  # le carré de Wingdings
    assert doc_docx.symbole_lisible("\ue123") == "•"  # un code privé inconnu
    assert doc_docx.symbole_lisible("o") == "o"


@pytest.mark.parametrize(("valeur", "format_numero", "attendu"), [
    (1, "decimal", "1"), (3, "lowerLetter", "c"), (28, "upperLetter", "AB"),
    (4, "lowerRoman", "iv"), (1994, "upperRoman", "MCMXCIV"), (7, "decimalZero", "07"),
])
def test_numeros_de_liste(valeur, format_numero, attendu):
    assert doc_docx._formater(valeur, format_numero) == attendu
