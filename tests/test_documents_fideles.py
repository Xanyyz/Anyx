"""Sans Word ni LibreOffice : polices, tailles, couleurs, alignements, puces, espacements
et format de page sont gardés."""

import re
import zipfile
from pathlib import Path

import pypdfium2 as pdfium
import pytest

from anyx.moteur import doc_docx, doc_ecriture, doc_lecture, documents, polices
from anyx.moteur.doc_modele import (
    CHAMP_PAGE,
    CHAMP_PAGES,
    Colonnes,
    Espacement,
    Image,
    Morceau,
    Paragraphe,
    Puce,
    SautDePage,
    Tableau,
    Titre,
    texte_de,
)
from tests.exemples_docx import creer_docx_complet, creer_docx_cours, creer_docx_mise_en_page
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
    section = next(b for b in blocs if isinstance(b, Titre))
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


# --- Espacements et page, comme Word les met -------------------------------------------------

def test_page_et_espacements_lus(cours):
    blocs, page = doc_lecture.lire_docx_avec_page(cours)
    # Le modèle de python-docx : format Lettre US, marges de 2,54 cm et 3,17 cm.
    assert (round(page.largeur, 1), round(page.hauteur, 1)) == (215.9, 279.4)
    assert (round(page.haut, 1), round(page.gauche, 2)) == (25.4, 31.75)
    lesion = next(b for b in blocs if isinstance(b, Paragraphe) and b.morceaux[0].texte == "Lésion")
    assert (lesion.espacement.apres, lesion.espacement.interligne) == (10, 1.15)
    puce = next(b for b in blocs if isinstance(b, Puce))
    assert (puce.espacement.gauche, puce.espacement.suspendu) == (36, 18)
    section = next(b for b in blocs if isinstance(b, Titre))
    assert section.espacement.avant == 24
    assert len(section.espacement.vides) == 1  # la ligne vide juste avant le titre


class _Hauteurs:
    def hauteur(self, _police):
        return 1.0


def _ecart(precedent, bloc):
    millimetres = doc_ecriture._espace_avant(bloc, precedent, _Hauteurs())
    return round(millimetres / doc_ecriture.MM_PAR_POINT, 3)


def test_word_garde_le_plus_grand_des_deux_espaces():
    haut = Paragraphe([Morceau("a")], espacement=Espacement(apres=10))
    assert _ecart(haut, Paragraphe([Morceau("b")], espacement=Espacement(avant=6))) == 10
    assert _ecart(haut, Paragraphe([Morceau("b")], espacement=Espacement(avant=24))) == 24
    # Une ligne vide (11 pt, interligne 1) : après 10, la ligne, puis le plus grand de 10 et 24.
    vide = Espacement(avant=24, vides=[(0, 10, None, 11, None)])
    assert _ecart(haut, Paragraphe([Morceau("b")], espacement=vide)) == 10 + 11 + 24
    # « Ne pas ajouter d'espace entre paragraphes du même style »
    liste = Espacement(apres=10, style="Liste", contextuel=True)
    assert _ecart(Puce([Morceau("a")], espacement=liste),
                  Puce([Morceau("b")], espacement=Espacement(style="Liste", contextuel=True))) == 0


def test_hauteur_de_ligne_comme_word():
    arial = polices.fichiers_famille("Arial")
    if not arial:
        pytest.skip("Arial n'est pas sur ce PC")
    assert polices.hauteur_de_ligne(arial[""]) == pytest.approx(1.15, abs=0.01)
    aptos = polices.fichiers_famille("Aptos")
    if aptos:  # Aptos demande ses mesures typographiques
        assert polices.hauteur_de_ligne(aptos[""]) == pytest.approx(1.221, abs=0.01)


def _positions(chemin, reperes):
    with pdfium.PdfDocument(chemin) as pdf:
        page = pdf[0]
        texte, hauteur = page.get_textpage(), page.get_height()
        tout = texte.get_text_range()
        resultat = {}
        for repere in reperes:
            gauche, _bas, _droite, haut = texte.get_charbox(tout.index(repere))
            resultat[repere] = (gauche * 25.4 / 72, (hauteur - haut) * 25.4 / 72)
        return resultat, (page.get_width() * 25.4 / 72, hauteur * 25.4 / 72)


def test_pdf_par_python_place_le_texte_comme_word(cours, tmp_path):
    blocs, page = doc_lecture.lire_docx_avec_page(cours)
    pdf = tmp_path / "cours.pdf"
    doc_ecriture.ecrire_pdf(blocs, pdf, "cours", page)
    positions, format_page = _positions(pdf, ["Aphasie :", "L'hémisphère", "Lobe frontal", "Lésion",
                                              "Lobe orbitofrontal"])
    assert format_page == pytest.approx((215.9, 279.4), abs=0.2)
    assert positions["Aphasie :"][0] == pytest.approx(31.75, abs=0.5)  # pile à la marge
    assert positions["L'hémisphère"][0] == pytest.approx(31.75 + 12.7, abs=0.6)  # retrait 36 pt
    assert positions["Lobe frontal"][0] == pytest.approx(31.75 + 25.4, abs=0.6)  # niveau 2
    if polices.fichiers_famille("Aptos") and polices.fichiers_famille("Calibri"):
        # Mesures relevées sur le PDF que Word fait du même document.
        assert positions["Aphasie :"][1] == pytest.approx(35.5, abs=0.6)
        assert positions["Lésion"][1] == pytest.approx(89.3, abs=0.6)
        assert positions["Lobe orbitofrontal"][1] == pytest.approx(112.7, abs=0.6)


# --- Sauts de page, en-têtes et pieds, tableaux, images -------------------------------------

@pytest.fixture
def mise_en_page(tmp_path):
    from PIL import Image as Pil

    image = tmp_path / "carre.png"
    Pil.new("RGB", (400, 200), (200, 60, 60)).save(image)
    return creer_docx_mise_en_page(tmp_path / "mise-en-page.docx", image)


def test_mise_en_page_lue(mise_en_page):
    blocs, page = doc_lecture.lire_docx_avec_page(mise_en_page)
    assert sum(isinstance(b, SautDePage) for b in blocs) == 2
    assert texte_de(page.entete[0].morceaux) == "Cours de neurologie"
    assert page.entete[0].alignement == "droite"
    assert texte_de(page.pied[0].morceaux) == f"Page {CHAMP_PAGE} sur {CHAMP_PAGES}"
    assert page.premiere_differente and page.entete_premiere == []
    assert texte_de(page.pied_premiere[0].morceaux) == "Couverture"
    tableau = next(b for b in blocs if isinstance(b, Tableau))
    assert [round(x) for x in tableau.largeurs] == [30, 50, 40]
    assert tableau.bordures is True and tableau.fonds == {(0, 0): "D9E2F3"}
    assert tableau.portees == {(2, 1): 2} and tableau.colonnes == 3
    assert tableau.retrait == pytest.approx(-1.9, abs=0.05)  # un document de Word 2010
    image = next(b for b in blocs if isinstance(b, Image))
    assert (round(image.largeur_mm), round(image.hauteur_mm)) == (50, 25)
    assert image.alignement == "centre" and image.espacement.apres == 10


def test_saut_de_page_au_milieu_d_un_paragraphe(tmp_path):
    import docx as python_docx
    from docx.enum.text import WD_BREAK

    document = python_docx.Document()
    paragraphe = document.add_paragraph("Avant")
    paragraphe.add_run().add_break(WD_BREAK.PAGE)
    paragraphe.add_run("Après")
    document.add_page_break()  # tout à la fin : pas de page blanche
    document.save(tmp_path / "saut.docx")
    blocs = doc_lecture.lire_docx(tmp_path / "saut.docx")
    assert [type(b).__name__ for b in blocs] == ["Paragraphe", "SautDePage", "Paragraphe"]
    assert [texte_de(b.morceaux) for b in blocs if isinstance(b, Paragraphe)] == ["Avant", "Après"]


def test_pdf_mise_en_page_comme_word(mise_en_page, tmp_path):
    blocs, page = doc_lecture.lire_docx_avec_page(mise_en_page)
    sortie = tmp_path / "mise-en-page.pdf"
    doc_ecriture.ecrire_pdf(blocs, sortie, "x", page)
    with pdfium.PdfDocument(sortie) as pdf:
        textes = [pdf[i].get_textpage().get_text_range() for i in range(len(pdf))]
        images = [o for o in pdf[2].get_objects() if o.type == 3]
        gauche, bas, droite, haut = images[0].get_bounds()
    assert len(textes) == 3
    assert "Couverture" in textes[0] and "Cours de neurologie" not in textes[0]
    assert "Page 2 sur 3" in textes[1] and "Cours de neurologie" in textes[1]
    assert "Page 3 sur 3" in textes[2] and "Troisième page" in textes[2]
    assert round((droite - gauche) * 25.4 / 72) == 50 and round((haut - bas) * 25.4 / 72) == 25
    assert (gauche + droite) / 2 * 25.4 / 72 == pytest.approx(215.9 / 2, abs=0.5)  # centrée

    if polices.fichiers_famille("Cambria") and polices.fichiers_famille("Calibri"):
        # Mesures relevées sur le PDF que Word fait du même document : (page, x, y) en mm.
        attendus = {"Cours de": (2, 151.1, 13.8), "Page 2": (2, 98.1, 263.3),
                    "Première": (1, 32.1, 35.5), "Lobe": (2, 31.9, 33.6),
                    "Occipital": (2, 32.0, 43.0), "Après": (3, 31.8, 64.5)}
        with pdfium.PdfDocument(sortie) as pdf:
            for repere, (numero, x, y) in attendus.items():
                feuille = pdf[numero - 1]
                texte = feuille.get_textpage()
                g, _b, _d, h = texte.get_charbox(texte.get_text_range().index(repere))
                assert g * 25.4 / 72 == pytest.approx(x, abs=0.8), repere
                assert (feuille.get_height() - h) * 25.4 / 72 == pytest.approx(y, abs=0.8), repere


def test_autres_formats_gardent_sauts_et_images(mise_en_page, tmp_path):
    blocs = doc_lecture.lire_docx(mise_en_page)
    doc_ecriture.ecrire_docx(blocs, tmp_path / "copie.docx")
    doc_ecriture.ecrire_html(blocs, tmp_path / "copie.html", "copie")
    doc_ecriture.ecrire_odt(blocs, tmp_path / "copie.odt")
    doc_ecriture.ecrire_txt(blocs, tmp_path / "copie.txt")
    with zipfile.ZipFile(tmp_path / "copie.docx") as archive:
        assert archive.read("word/document.xml").count(b'w:type="page"') == 2
    page_html = (tmp_path / "copie.html").read_text(encoding="utf-8")
    assert page_html.count("break-after:page") == 2 and "width:5.00cm" in page_html
    with zipfile.ZipFile(tmp_path / "copie.odt") as archive:
        assert b'fo:break-after="page"' in archive.read("content.xml")
    assert "Après l'image." in (tmp_path / "copie.txt").read_text(encoding="utf-8")


def test_police_rangee_dans_une_collection():
    cambria = polices.fichiers_famille("Cambria")
    if "" not in cambria:
        pytest.skip("Cambria n'est pas sur ce PC")
    assert cambria[""].suffix.lower() == ".ttc"
    assert polices.hauteur_de_ligne(cambria[""]) == pytest.approx(1.172, abs=0.01)
    assert polices.fichiers_famille("Cambria Math")[""].numero == 1


# --- Notes, liens, exposants, tabulations, zones de texte, paysage et colonnes ---------------

FICHIERS = Path(__file__).parent / "fichiers"  # des ODT faits par LibreOffice


@pytest.fixture
def complet(tmp_path):
    return creer_docx_complet(tmp_path / "complet.docx")


def _paragraphe(blocs, debut: str):
    return next(b for b in blocs if isinstance(b, Paragraphe) and texte_de(b.morceaux)
                .startswith(debut))


def test_docx_complet_lu(complet):
    blocs, page = doc_lecture.lire_docx_avec_page(complet)
    broca = _paragraphe(blocs, "L'aire de Broca")
    assert [n.numero for n in broca.notes] == ["1"]
    assert texte_de(broca.notes[0].paragraphes[0]) == "1 Broca, 1861."
    positions = [(m.texte, m.position) for m in broca.morceaux if m.position]
    assert positions == [("1", "exposant"), ("2", "exposant"), ("2", "indice"), ("i", "exposant")]
    site = _paragraphe(blocs, "Site")
    assert [m.lien for m in site.morceaux if m.lien] == ["https://www.example.org/cours"]
    sommaire = _paragraphe(blocs, "Introduction")
    assert [(round(p), g, s) for p, g, s in sommaire.espacement.taquets] == [(454, "droite", ".")]
    cadre = next(b for b in blocs if isinstance(b, Tableau))
    assert texte_de(cadre.lignes[0][0]) == "Texte dans une zone" and cadre.bordures
    assert round(cadre.largeurs[0]) == 71
    saut = next(b for b in blocs if isinstance(b, SautDePage))
    assert (round(saut.page.largeur), round(saut.page.hauteur), saut.page.colonnes) == (279, 216, 2)
    assert (round(page.largeur), page.colonnes) == (216, 1)
    fin = _paragraphe(blocs, "i")
    assert texte_de(fin.morceaux) == "i Voir le manuel."  # la note de fin, à la fin


def _reperes(chemin, reperes):
    resultat = {}
    with pdfium.PdfDocument(chemin) as pdf:
        formats = [(round(p.get_width() * 25.4 / 72), round(p.get_height() * 25.4 / 72))
                   for p in pdf]
        for numero, feuille in enumerate(pdf, 1):
            texte = feuille.get_textpage()
            tout = texte.get_text_range()
            for repere in reperes:
                if repere in tout and repere not in resultat:
                    g, _b, _d, h = texte.get_charbox(tout.index(repere))
                    resultat[repere] = (numero, g * 25.4 / 72,
                                        (feuille.get_height() - h) * 25.4 / 72)
    return resultat, formats


def test_pdf_complet_comme_word(complet, tmp_path):
    blocs, page = doc_lecture.lire_docx_avec_page(complet)
    sortie = tmp_path / "complet.pdf"
    doc_ecriture.ecrire_pdf(blocs, sortie, "x", page)
    contenu = sortie.read_bytes()
    assert b"/URI" in contenu and b"example.org/cours" in contenu  # le lien est cliquable
    # Mesures relevées sur le PDF que Word fait du même document : (page, x, y) en mm.
    attendus = {"Broca, 1861": (1, 34.0, 250.9), "12": (1, 187.8, 52.8),
                "Note": (1, 70.1, 61.6), "Paragraphe 7": (2, 32.0, 110.5),
                "Voir le": (2, 147.6, 31.1)}
    positions, formats = _reperes(sortie, attendus)
    assert formats == [(216, 279), (279, 216)]  # la deuxième section est en paysage
    if polices.fichiers_famille("Cambria"):
        for repere, (numero, x, y) in attendus.items():
            assert positions[repere][0] == numero, repere
            assert positions[repere][1] == pytest.approx(x, abs=1), repere
            assert positions[repere][2] == pytest.approx(y, abs=3), repere


def test_autres_formats_gardent_notes_liens_exposants(complet, tmp_path):
    blocs = doc_lecture.lire_docx(complet)
    doc_ecriture.ecrire_html(blocs, tmp_path / "c.html", "c")
    doc_ecriture.ecrire_txt(blocs, tmp_path / "c.txt")
    doc_ecriture.ecrire_docx(blocs, tmp_path / "c.docx")
    doc_ecriture.ecrire_odt(blocs, tmp_path / "c.odt")
    page = (tmp_path / "c.html").read_text(encoding="utf-8")
    assert re.search(r"<sup>(<span[^>]*>)?2", page) and re.search(r"<sub>(<span[^>]*>)?2", page)
    assert '<a href="https://www.example.org/cours">' in page and "Broca, 1861." in page
    texte = (tmp_path / "c.txt").read_text(encoding="utf-8")
    assert "4 cm²" in texte and "O₂" in texte and "¹ Broca, 1861." in texte
    with zipfile.ZipFile(tmp_path / "c.docx") as archive:
        xml = archive.read("word/document.xml")
    assert b"<w:hyperlink" in xml and b'w:vertAlign w:val="superscript"' in xml
    with zipfile.ZipFile(tmp_path / "c.odt") as archive:
        xml = archive.read("content.xml")
    assert b"<text:a" in xml and b"super 58%" in xml


def test_lien_dangereux_ignore(tmp_path):
    import docx as python_docx
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import parse_xml

    document = python_docx.Document()
    paragraphe = document.add_paragraph()
    relation = document.part.relate_to("javascript:alert(1)", RELATIONSHIP_TYPE.HYPERLINK,
                                       is_external=True)
    paragraphe._p.append(parse_xml(
        '<w:hyperlink xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        f'r:id="{relation}"><w:r><w:t>clic</w:t></w:r></w:hyperlink>'))
    document.save(tmp_path / "lien.docx")
    blocs = doc_lecture.lire_docx(tmp_path / "lien.docx")
    assert blocs[0].morceaux[0].lien is None


def test_odt_de_libreoffice_lu(tmp_path):
    blocs, page = doc_lecture.lire_odt_avec_page(FICHIERS / "mise-en-page.odt")
    assert sum(isinstance(b, SautDePage) for b in blocs) == 2
    assert texte_de(page.entete[0].morceaux) == "Cours de neurologie"
    assert texte_de(page.pied[0].morceaux) == f"Page {CHAMP_PAGE} sur {CHAMP_PAGES}"
    assert page.premiere_differente and texte_de(page.pied_premiere[0].morceaux) == "Couverture"
    tableau = next(b for b in blocs if isinstance(b, Tableau))
    assert [round(x) for x in tableau.largeurs] == [30, 50, 40]
    assert tableau.bordures and tableau.fonds == {(0, 0): "D9E2F3"}
    assert tableau.portees == {(2, 1): 2}
    image = next(b for b in blocs if isinstance(b, Image))
    assert (round(image.largeur_mm), round(image.hauteur_mm)) == (50, 25)

    blocs, page = doc_lecture.lire_odt_avec_page(FICHIERS / "complet.odt")
    broca = _paragraphe(blocs, "L'aire de Broca")
    assert texte_de(broca.notes[0].paragraphes[0]) == "1 Broca, 1861."
    assert ("2", "indice") in [(m.texte, m.position) for m in broca.morceaux]
    site = _paragraphe(blocs, "Site")
    assert "https://www.example.org/cours" in [m.lien for m in site.morceaux]
    saut = next(b for b in blocs if isinstance(b, SautDePage) and b.page)
    assert round(saut.page.largeur) == 279
    assert any(isinstance(b, Colonnes) and b.nombre == 2 for b in blocs)


def test_pdf_d_un_odt_comme_libreoffice(tmp_path):
    blocs, page = doc_lecture.lire_odt_avec_page(FICHIERS / "mise-en-page.odt")
    sortie = tmp_path / "odt.pdf"
    doc_ecriture.ecrire_pdf(blocs, sortie, "x", page)
    # Mesures relevées sur le PDF que LibreOffice fait du même ODT.
    attendus = {"Cours de": (2, 151.2, 13.8), "Page 2": (2, 98.2, 263.2),
                "Première": (1, 32.1, 35.5), "Lobe": (2, 32.0, 33.6), "Après": (3, 31.8, 64.4)}
    positions, formats = _reperes(sortie, attendus)
    assert len(formats) == 3
    if polices.fichiers_famille("Cambria") and polices.fichiers_famille("Calibri"):
        for repere, (numero, x, y) in attendus.items():
            assert positions[repere][0] == numero, repere
            assert positions[repere][1] == pytest.approx(x, abs=0.8), repere
            assert positions[repere][2] == pytest.approx(y, abs=0.8), repere
