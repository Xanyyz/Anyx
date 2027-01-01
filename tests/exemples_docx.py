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
