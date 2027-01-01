"""Un DOCX comme ceux de Word 365 : Aptos, titre centré, puces « - » puis « o », couleur."""

from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.shared import Pt, RGBColor

_W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
_LISTE = f"""<w:abstractNum {_W} w:abstractNumId="90">
  <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="-"/>
    <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
  <w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="o"/>
    <w:pPr><w:ind w:left="1440" w:hanging="360"/></w:pPr>
    <w:rPr><w:rFonts w:ascii="Courier New" w:hAnsi="Courier New"/></w:rPr></w:lvl>
</w:abstractNum>"""
_NUMEROS = f"""<w:abstractNum {_W} w:abstractNumId="91">
  <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/>
    <w:lvlText w:val="%1)"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
</w:abstractNum>"""


def _liste(document, abstrait: str, numero: int) -> None:
    numerotation = document.part.numbering_part.element
    premier_num = numerotation.find(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}num")
    element = parse_xml(abstrait)
    if premier_num is not None:
        premier_num.addprevious(element)  # les abstractNum avant les num, comme le veut Word
    else:
        numerotation.append(element)
    identifiant = element.get(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}abstractNumId")
    numerotation.append(parse_xml(
        f'<w:num {_W} w:numId="{numero}"><w:abstractNumId w:val="{identifiant}"/></w:num>'))


def _puce(document, texte: str, numero: int, niveau: int):
    paragraphe = document.add_paragraph(texte)
    ppr = paragraphe._p.get_or_add_pPr()
    ppr.append(parse_xml(f'<w:numPr {_W}><w:ilvl w:val="{niveau}"/>'
                         f'<w:numId w:val="{numero}"/></w:numPr>'))
    return paragraphe


def creer_docx_cours(chemin: Path) -> Path:
    document = docx.Document()
    document.styles["Normal"].font.name = "Aptos"
    document.styles["Normal"].font.size = Pt(11)
    _liste(document, _LISTE, 90)
    _liste(document, _NUMEROS, 91)
    titre = document.add_paragraph("Lobe / régions")
    titre.alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph().add_run("Aphasie :").bold = True
    _puce(document, "L'hémisphère gauche", 90, 0)
    _puce(document, "Aphasie de Broca :", 90, 0)
    _puce(document, "Lobe frontal inférieur gauche", 90, 1)
    _puce(document, "Première étape", 91, 0)
    _puce(document, "Deuxième étape", 91, 0)
    paragraphe = document.add_paragraph()
    paragraphe.add_run("Lésion").bold = True
    paragraphe.add_run(" : un profil ")
    bleu = paragraphe.add_run("hyperactif")
    bleu.font.color.rgb = RGBColor(0x1F, 0x4E, 0xE0)
    paragraphe.add_run(" avec ")
    paragraphe.add_run("désinhibition").bold = True
    document.add_paragraph()  # une ligne vide, comme dans le cours de l'ami
    document.add_heading("Lobe orbitofrontal", level=1)
    document.add_paragraph("Un paragraphe assez long pour passer à la ligne : on va observer deux "
                           "types de modifications comportementales, un profil hyperactif avec "
                           "désinhibition et excitation, et un profil pseudo-dépressif.")
    document.save(chemin)
    return chemin


def _champ(paragraphe, code: str, affiche: str) -> None:
    """Un champ de Word, comme Word l'écrit : début, code, séparation, texte gardé, fin."""
    for morceau in (f'<w:r {_W}><w:fldChar w:fldCharType="begin"/></w:r>',
                    f'<w:r {_W}><w:instrText xml:space="preserve"> {code} </w:instrText></w:r>',
                    f'<w:r {_W}><w:fldChar w:fldCharType="separate"/></w:r>',
                    f"<w:r {_W}><w:t>{affiche}</w:t></w:r>",
                    f'<w:r {_W}><w:fldChar w:fldCharType="end"/></w:r>'):
        paragraphe._p.append(parse_xml(morceau))


def creer_docx_mise_en_page(chemin: Path, image: Path) -> Path:
    """Un document de trois pages : en-tête, pied « Page 1 sur 3 », première page sans en-tête,
    saut de page, tableau quadrillé avec largeurs, fond et cellules fusionnées, image de 5 cm."""
    from docx.oxml.ns import qn
    from docx.shared import Cm

    document = docx.Document()
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.header.paragraphs[0].text = "Cours de neurologie"
    section.header.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    pied = section.footer.paragraphs[0]
    pied.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pied.add_run("Page ")
    _champ(pied, "PAGE", "1")
    pied.add_run(" sur ")
    _champ(pied, "NUMPAGES", "1")
    section.first_page_footer.paragraphs[0].text = "Couverture"

    document.add_heading("Première page", level=1)
    document.add_paragraph("Texte de la couverture.")
    document.add_page_break()
    document.add_heading("Deuxième page", level=1)
    tableau = document.add_table(rows=3, cols=3)
    tableau.style = "Table Grid"
    for i, ligne in enumerate([["Lobe", "Rôle", "Lésion"], ["Frontal", "Décision", "Apathie"],
                               ["Occipital", "Vision", ""]]):
        for j, texte in enumerate(ligne):
            tableau.cell(i, j).text = texte
    for i, largeur in enumerate((Cm(3), Cm(5), Cm(4))):
        for cellule in tableau.columns[i].cells:
            cellule.width = largeur
    grille = tableau._tbl.find(qn("w:tblGrid"))
    for colonne, largeur in zip(grille, (Cm(3), Cm(5), Cm(4)), strict=True):
        colonne.set(qn("w:w"), str(int(largeur.twips)))
    tableau.cell(0, 0).paragraphs[0].runs[0].bold = True
    tableau.cell(0, 0)._tc.get_or_add_tcPr().append(parse_xml(
        f'<w:shd {_W} w:val="clear" w:color="auto" w:fill="D9E2F3"/>'))
    tableau.cell(2, 1).merge(tableau.cell(2, 2))
    tableau.cell(2, 1).text = "Vision (fusionnée)"
    titre = document.add_paragraph("Troisième page, par « saut de page avant »")
    titre.paragraph_format.page_break_before = True
    document.add_picture(str(image), width=Cm(5))
    document.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    document.add_paragraph("Après l'image.")
    document.save(chemin)
    return chemin


_NOTES = f"""<w:footnotes {_W}>
  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
  <w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/>
    </w:r></w:p></w:footnote>
  <w:footnote w:id="1"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>
    <w:r><w:rPr><w:vertAlign w:val="superscript"/><w:sz w:val="20"/></w:rPr><w:footnoteRef/></w:r>
    <w:r><w:rPr><w:sz w:val="20"/></w:rPr><w:t xml:space="preserve"> Broca, 1861.</w:t></w:r>
  </w:p></w:footnote>
</w:footnotes>"""
_NOTES_FIN = f"""<w:endnotes {_W}>
  <w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>
  <w:endnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/>
    </w:r></w:p></w:endnote>
  <w:endnote w:id="1"><w:p><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:endnoteRef/>
    </w:r><w:r><w:t xml:space="preserve"> Voir le manuel.</w:t></w:r></w:p></w:endnote>
</w:endnotes>"""


def _partie(document, nom: str, type_contenu: str, relation: str, xml: str) -> None:
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    partie = Part(PackURI(f"/word/{nom}"), type_contenu, xml.encode("utf-8"), document.part.package)
    document.part.relate_to(partie, relation)


def creer_docx_complet(chemin: Path) -> Path:
    """Notes de bas de page et de fin, lien, exposant et indice, tabulations, zone de texte,
    puis une section en paysage sur deux colonnes."""
    from docx.enum.section import WD_ORIENT, WD_SECTION
    from docx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE

    document = docx.Document()
    _partie(document, "footnotes.xml", CONTENT_TYPE.WML_FOOTNOTES, RELATIONSHIP_TYPE.FOOTNOTES,
            _NOTES)
    _partie(document, "endnotes.xml", CONTENT_TYPE.WML_ENDNOTES, RELATIONSHIP_TYPE.ENDNOTES,
            _NOTES_FIN)
    paragraphe = document.add_paragraph("L'aire de Broca")
    paragraphe._p.append(parse_xml(f'<w:r {_W}><w:rPr><w:vertAlign w:val="superscript"/>'
                                   '</w:rPr><w:footnoteReference w:id="1"/></w:r>'))
    paragraphe.add_run(" mesure 4 cm")
    paragraphe.add_run("2").font.superscript = True
    paragraphe.add_run(" ; elle consomme de l'O")
    paragraphe.add_run("2").font.subscript = True
    paragraphe.add_run(".")
    paragraphe._p.append(parse_xml(f'<w:r {_W}><w:rPr><w:vertAlign w:val="superscript"/>'
                                   '</w:rPr><w:endnoteReference w:id="1"/></w:r>'))
    lien = document.add_paragraph("Site : ")
    relation = document.part.relate_to("https://www.example.org/cours",
                                       RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    lien._p.append(parse_xml(
        f'<w:hyperlink {_W} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/'
        f'relationships" r:id="{relation}"><w:r><w:rPr><w:color w:val="0563C1"/>'
        '<w:u w:val="single"/></w:rPr><w:t>example.org/cours</w:t></w:r></w:hyperlink>'))
    lien._p.append(parse_xml(f'<w:r {_W}><w:t xml:space="preserve"> (en ligne)</w:t></w:r>'))
    for gauche, droite in (("Introduction", "1"), ("Le lobe frontal", "12")):
        ligne = document.add_paragraph(f"{gauche}\t{droite}")
        ligne.paragraph_format.tab_stops.add_tab_stop(
            docx.shared.Cm(16), docx.enum.text.WD_TAB_ALIGNMENT.RIGHT,
            docx.enum.text.WD_TAB_LEADER.DOTS)
    document.add_paragraph("Nom\tPrénom\tNote")
    zone = document.add_paragraph("Avant la zone.")
    zone._p.append(parse_xml(
        f'<w:r {_W} xmlns:v="urn:schemas-microsoft-com:vml"><w:pict><v:rect '
        'style="width:200pt;height:30pt"><v:textbox><w:txbxContent><w:p><w:r>'
        "<w:t>Texte dans une zone</w:t></w:r></w:p></w:txbxContent></v:textbox></v:rect>"
        "</w:pict></w:r>"))
    section = document.add_section(WD_SECTION.NEW_PAGE)
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    from docx.oxml.ns import qn

    colonnes = section._sectPr.find(qn("w:cols"))
    if colonnes is None:
        colonnes = parse_xml(f"<w:cols {_W}/>")
        section._sectPr.append(colonnes)
    colonnes.set(qn("w:num"), "2")
    colonnes.set(qn("w:space"), "720")
    for numero in range(1, 13):
        document.add_paragraph(f"Paragraphe {numero} de la partie en paysage, assez long "
                               "pour remplir plusieurs lignes dans une colonne étroite.")
    document.save(chemin)
    return chemin
