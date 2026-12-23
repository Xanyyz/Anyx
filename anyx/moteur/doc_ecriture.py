"""Écrire le modèle simple vers TXT, HTML, DOCX, ODT ou PDF."""

import base64
import html
import io
import logging
import os
from pathlib import Path

from .doc_modele import (
    Bloc,
    Code,
    Image,
    Ligne,
    Morceau,
    Paragraphe,
    Puce,
    Tableau,
    Titre,
    texte_de,
)

# fontTools signale les tables de police qu'il ne sait pas alléger : rien de grave, pas de journal.
logging.getLogger("fontTools.subset").setLevel(logging.ERROR)

LARGEUR_IMAGE_CM = 16.0  # largeur utile d'une page A4 avec des marges de 2,5 cm


def _puce_texte(puce: Puce) -> str:
    return f"{puce.numero}." if puce.numero is not None else "•"


# --- TXT ---------------------------------------------------------------------------


def ecrire_txt(blocs: list[Bloc], chemin: Path) -> None:
    parties: list[str] = []
    for bloc in blocs:
        if isinstance(bloc, Titre | Paragraphe):
            parties.append(texte_de(bloc.morceaux))
        elif isinstance(bloc, Puce):
            parties.append("  " * bloc.niveau + f"{_puce_texte(bloc)} {texte_de(bloc.morceaux)}")
        elif isinstance(bloc, Tableau):
            parties.append("\n".join("\t".join(texte_de(c).replace("\n", " ") for c in ligne)
                                     for ligne in bloc.lignes))
        elif isinstance(bloc, Code):
            parties.append(bloc.texte)
    # Les éléments d'une même liste restent collés ; le reste est séparé par une ligne vide.
    texte, precedent = "", None
    for bloc, partie in zip((b for b in blocs if not isinstance(b, Image)), parties, strict=True):
        if texte:
            texte += "\n" if isinstance(bloc, Puce) and isinstance(precedent, Puce) else "\n\n"
        texte += partie
        precedent = bloc
    chemin.write_text(texte + "\n", encoding="utf-8")


# --- HTML --------------------------------------------------------------------------


def _html_morceaux(morceaux: Ligne) -> str:
    resultat = []
    for m in morceaux:
        texte = html.escape(m.texte).replace("\n", "<br>")
        if m.souligne:
            texte = f"<u>{texte}</u>"
        if m.italique:
            texte = f"<em>{texte}</em>"
        if m.gras:
            texte = f"<strong>{texte}</strong>"
        resultat.append(texte)
    return "".join(resultat)


def ecrire_html(blocs: list[Bloc], chemin: Path, titre: str) -> None:
    corps: list[str] = []
    listes: list[str] = []  # balises de liste ouvertes

    def fermer_listes(jusqua: int) -> None:
        while len(listes) > jusqua:
            corps.append(f"</{listes.pop()}>")

    for bloc in blocs:
        if isinstance(bloc, Puce):
            balise = "ol" if bloc.numero is not None else "ul"
            fermer_listes(bloc.niveau + 1)
            while len(listes) < bloc.niveau + 1:
                listes.append(balise)
                corps.append(f"<{balise}>")
            corps.append(f"<li>{_html_morceaux(bloc.morceaux)}</li>")
            continue
        fermer_listes(0)
        if isinstance(bloc, Titre):
            corps.append(f"<h{bloc.niveau}>{_html_morceaux(bloc.morceaux)}</h{bloc.niveau}>")
        elif isinstance(bloc, Paragraphe):
            corps.append(f"<p>{_html_morceaux(bloc.morceaux)}</p>")
        elif isinstance(bloc, Tableau):
            lignes = "".join(
                "<tr>" + "".join(f"<td>{_html_morceaux(c)}</td>" for c in ligne) + "</tr>"
                for ligne in bloc.lignes)
            corps.append(f"<table>{lignes}</table>")
        elif isinstance(bloc, Image):
            type_mime = "image/jpeg" if bloc.donnees[:2] == b"\xff\xd8" else "image/png"
            donnees = base64.b64encode(bloc.donnees).decode("ascii")
            corps.append(f'<p><img src="data:{type_mime};base64,{donnees}" alt=""></p>')
        elif isinstance(bloc, Code):
            corps.append(f"<pre>{html.escape(bloc.texte)}</pre>")
    fermer_listes(0)
    page = (
        '<!DOCTYPE html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{html.escape(titre)}</title>\n"
        "<style>body{font-family:'Segoe UI',Arial,sans-serif;max-width:46em;margin:2em auto;"
        "line-height:1.5;padding:0 1em}img{max-width:100%}table{border-collapse:collapse}"
        "td{border:1px solid #999;padding:.3em .6em;vertical-align:top}</style>\n"
        "</head>\n<body>\n" + "\n".join(corps) + "\n</body>\n</html>\n"
    )
    chemin.write_text(page, encoding="utf-8")


# --- DOCX, avec python-docx --------------------------------------------------------


def ecrire_docx(blocs: list[Bloc], chemin: Path) -> None:
    import docx
    from docx.shared import Cm, Pt

    document = docx.Document()
    for bloc in blocs:
        if isinstance(bloc, Titre):
            _runs_docx(document.add_heading(level=min(bloc.niveau, 9)), bloc.morceaux)
        elif isinstance(bloc, Paragraphe):
            _runs_docx(document.add_paragraph(), bloc.morceaux)
        elif isinstance(bloc, Puce):
            base = "List Number" if bloc.numero is not None else "List Bullet"
            style = base if bloc.niveau == 0 else f"{base} {min(bloc.niveau + 1, 3)}"
            _runs_docx(document.add_paragraph(style=style), bloc.morceaux)
        elif isinstance(bloc, Tableau):
            tableau = document.add_table(rows=len(bloc.lignes), cols=bloc.colonnes)
            tableau.style = "Table Grid"
            for i, ligne in enumerate(bloc.lignes):
                for j, cellule in enumerate(ligne):
                    _runs_docx(tableau.cell(i, j).paragraphs[0], cellule)
        elif isinstance(bloc, Image):
            largeur = min(LARGEUR_IMAGE_CM, bloc.largeur / 96 * 2.54)
            document.add_picture(io.BytesIO(bloc.donnees), width=Cm(largeur))
        elif isinstance(bloc, Code):
            paragraphe = document.add_paragraph()
            run = paragraphe.add_run(bloc.texte)
            run.font.name = "Consolas"
            run.font.size = Pt(10)
    document.save(str(chemin))


def _runs_docx(paragraphe, morceaux: Ligne) -> None:
    for m in morceaux:
        morceaux_ligne = m.texte.split("\n")
        for index, partie in enumerate(morceaux_ligne):
            run = paragraphe.add_run(partie)
            # None plutôt que False : le style du paragraphe décide (un titre reste en gras)
            run.bold = m.gras or None
            run.italic = m.italique or None
            run.underline = m.souligne or None
            if index < len(morceaux_ligne) - 1:
                run.add_break()


# --- ODT, avec odfpy ---------------------------------------------------------------


def ecrire_odt(blocs: list[Bloc], chemin: Path) -> None:
    from odf import draw, table, text
    from odf.opendocument import OpenDocumentText
    from odf.style import ParagraphProperties, Style, TableCellProperties, TextProperties

    document = OpenDocumentText()
    styles_texte: dict[tuple[bool, bool, bool], str] = {}

    def style_texte(gras: bool, italique: bool, souligne: bool) -> str | None:
        cle = (gras, italique, souligne)
        if not any(cle):
            return None
        if cle not in styles_texte:
            nom = f"T{len(styles_texte) + 1}"
            proprietes = {}
            if gras:
                proprietes["fontweight"] = "bold"
            if italique:
                proprietes["fontstyle"] = "italic"
            if souligne:
                proprietes.update(textunderlinestyle="solid", textunderlinewidth="auto",
                                  textunderlinecolor="font-color")
            style = Style(name=nom, family="text")
            style.addElement(TextProperties(**proprietes))
            document.automaticstyles.addElement(style)
            styles_texte[cle] = nom
        return styles_texte[cle]

    def remplir(element, morceaux: Ligne) -> None:
        for m in morceaux:
            nom = style_texte(m.gras, m.italique, m.souligne)
            for index, partie in enumerate(m.texte.split("\n")):
                if index:
                    element.addElement(text.LineBreak())
                if partie:
                    if nom:
                        span = text.Span(stylename=nom)
                        span.addText(partie)
                        element.addElement(span)
                    else:
                        element.addText(partie)

    titres = {}
    for niveau in range(1, 7):
        style = Style(name=f"Titre{niveau}", family="paragraph")
        taille = f"{max(12, 22 - 2 * niveau)}pt"
        style.addElement(TextProperties(fontsize=taille, fontweight="bold"))
        style.addElement(ParagraphProperties(margintop="0.4cm", marginbottom="0.2cm"))
        document.styles.addElement(style)
        titres[niveau] = style
    retraits = {}
    for niveau in range(4):
        style = Style(name=f"Puce{niveau}", family="paragraph")
        style.addElement(ParagraphProperties(marginleft=f"{0.6 + 0.6 * niveau}cm",
                                             textindent="-0.5cm"))
        document.automaticstyles.addElement(style)
        retraits[niveau] = style
    code = Style(name="Code", family="paragraph")
    code.addElement(TextProperties(fontname="Consolas", fontfamily="Consolas", fontsize="10pt"))
    document.styles.addElement(code)
    bordure = Style(name="Cellule", family="table-cell")
    bordure.addElement(TableCellProperties(border="0.5pt solid #999999", padding="0.1cm"))
    document.automaticstyles.addElement(bordure)

    for numero_image, bloc in enumerate(blocs, 1):
        if isinstance(bloc, Titre):
            element = text.H(outlinelevel=bloc.niveau, stylename=titres[min(bloc.niveau, 6)])
            remplir(element, bloc.morceaux)
        elif isinstance(bloc, Paragraphe):
            element = text.P()
            remplir(element, bloc.morceaux)
        elif isinstance(bloc, Puce):
            element = text.P(stylename=retraits[min(bloc.niveau, 3)])
            element.addText(f"{_puce_texte(bloc)}\t")
            remplir(element, bloc.morceaux)
        elif isinstance(bloc, Tableau):
            element = table.Table(name=f"Tableau{numero_image}")
            element.addElement(table.TableColumn(numbercolumnsrepeated=bloc.colonnes))
            for ligne in bloc.lignes:
                rangee = table.TableRow()
                for j in range(bloc.colonnes):
                    cellule = table.TableCell(stylename=bordure)
                    paragraphe = text.P()
                    remplir(paragraphe, ligne[j] if j < len(ligne) else [])
                    cellule.addElement(paragraphe)
                    rangee.addElement(cellule)
                element.addElement(rangee)
        elif isinstance(bloc, Image):
            ext = "jpg" if bloc.donnees[:2] == b"\xff\xd8" else "png"
            lien = document.addPicture(f"Pictures/image{numero_image}.{ext}",
                                       "image/jpeg" if ext == "jpg" else "image/png",
                                       bloc.donnees)
            largeur = min(LARGEUR_IMAGE_CM, bloc.largeur / 96 * 2.54)
            hauteur = largeur * bloc.hauteur / max(1, bloc.largeur)
            element = text.P()
            cadre = draw.Frame(width=f"{largeur:.2f}cm", height=f"{hauteur:.2f}cm",
                               anchortype="as-char")
            cadre.addElement(draw.Image(href=lien))
            element.addElement(cadre)
        elif isinstance(bloc, Code):
            element = text.P(stylename=code)
            remplir(element, [Morceau(bloc.texte)])
        else:
            continue
        document.text.addElement(element)
    document.save(str(chemin))


# --- PDF, avec fpdf2 ---------------------------------------------------------------

_POLICES = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts"
_TEXTE = {"": "arial.ttf", "B": "arialbd.ttf", "I": "ariali.ttf", "BI": "arialbi.ttf"}
_CODE = {"": "consola.ttf"}
_SECOURS = {"segoe": "segoeui.ttf", "symboles": "seguisym.ttf"}
_TAILLES_TITRE = {1: 20, 2: 16, 3: 14, 4: 12.5, 5: 12, 6: 11.5}


def ecrire_pdf(blocs: list[Bloc], chemin: Path, titre: str) -> None:
    from fpdf import FPDF

    pdf = FPDF(format="A4", unit="mm")
    pdf.set_margins(25, 22, 25)
    pdf.set_auto_page_break(True, margin=22)
    pdf.set_title(titre)
    pdf.set_creator("Anyx")
    for style, fichier in _TEXTE.items():
        pdf.add_font("Texte", style, _POLICES / fichier)
    for style, fichier in _CODE.items():
        pdf.add_font("Code", style, _POLICES / fichier)
    secours = []
    for nom, fichier in _SECOURS.items():
        if (_POLICES / fichier).is_file():
            pdf.add_font(nom, "", _POLICES / fichier)
            secours.append(nom)
    pdf.set_fallback_fonts(secours, exact_match=False)  # caractères absents d'Arial
    pdf.add_page()
    precedent = None
    for bloc in blocs:
        _espace_avant(pdf, bloc, precedent)
        if isinstance(bloc, Titre):
            _ecrire_ligne(pdf, bloc.morceaux, _TAILLES_TITRE[min(bloc.niveau, 6)], gras=True)
        elif isinstance(bloc, Paragraphe):
            _ecrire_ligne(pdf, bloc.morceaux, 11)
        elif isinstance(bloc, Puce):
            _ecrire_puce(pdf, bloc)
        elif isinstance(bloc, Tableau):
            _ecrire_tableau(pdf, bloc)
        elif isinstance(bloc, Image):
            largeur = min(pdf.epw, bloc.largeur / 96 * 25.4)
            pdf.image(io.BytesIO(bloc.donnees), w=largeur, x=pdf.l_margin)
        elif isinstance(bloc, Code):
            pdf.set_font("Code", "", 9.5)
            pdf.multi_cell(0, 4.8, bloc.texte, new_x="LMARGIN", new_y="NEXT")
        precedent = bloc
    pdf.output(str(chemin))


def _espace_avant(pdf, bloc: Bloc, precedent: Bloc | None) -> None:
    if precedent is None:
        return
    if isinstance(bloc, Puce) and isinstance(precedent, Puce):
        pdf.ln(1)
    elif isinstance(bloc, Titre):
        pdf.ln(5)
    else:
        pdf.ln(3)


def _ecrire_ligne(pdf, morceaux: Ligne, taille: float, gras: bool = False) -> None:
    hauteur = taille * 0.5
    for m in morceaux:
        style = ("B" if m.gras or gras else "") + ("I" if m.italique else "")
        pdf.set_font("Texte", style, taille)
        pdf.set_text_color(0)
        if m.souligne:
            pdf.set_font("Texte", style + "U", taille)
        pdf.write(hauteur, m.texte)
    pdf.ln(hauteur)


def _ecrire_puce(pdf, puce: Puce) -> None:
    retrait = 6 + 6 * min(puce.niveau, 4)
    marge = pdf.l_margin
    pdf.set_font("Texte", "", 11)
    pdf.set_x(marge + retrait - 5)
    pdf.write(5.5, _puce_texte(puce) + " ")
    pdf.set_left_margin(marge + retrait)  # le texte qui passe à la ligne reste aligné
    pdf.set_x(max(pdf.get_x(), marge + retrait))
    try:
        _ecrire_ligne(pdf, puce.morceaux, 11)
    finally:
        pdf.set_left_margin(marge)
        pdf.set_x(marge)


def _ecrire_tableau(pdf, tableau: Tableau) -> None:
    pdf.set_font("Texte", "", 10)
    with pdf.table(text_align="LEFT", first_row_as_headings=False, line_height=5,
                   padding=1.5) as grille:
        for ligne in tableau.lignes:
            rangee = grille.row()
            for j in range(tableau.colonnes):
                rangee.cell(texte_de(ligne[j]) if j < len(ligne) else "")
    pdf.set_x(pdf.l_margin)
