"""Écrire le modèle simple vers TXT, HTML, DOCX, ODT ou PDF."""

import base64
import html
import io
import json
import logging
import os
from pathlib import Path

from .doc_modele import (
    CHAMP_PAGE,
    CHAMP_PAGES,
    Bloc,
    Code,
    Espacement,
    Image,
    Ligne,
    Morceau,
    Page,
    Paragraphe,
    Puce,
    SautDePage,
    Tableau,
    Titre,
    texte_de,
)

# fontTools signale les tables de police qu'il ne sait pas alléger : rien de grave, pas de journal.
logging.getLogger("fontTools.subset").setLevel(logging.ERROR)

LARGEUR_IMAGE_CM = 16.0  # largeur utile d'une page A4 avec des marges de 2,5 cm


def _taille_image_cm(image: Image) -> tuple[float, float]:
    """La taille de l'image dans le document s'il la donne, sinon 96 points par pouce ;
    jamais plus large que la page."""
    if image.largeur_mm and image.hauteur_mm:
        largeur, hauteur = image.largeur_mm / 10, image.hauteur_mm / 10
    else:
        largeur = image.largeur / 96 * 2.54
        hauteur = largeur * image.hauteur / max(1, image.largeur)
    if largeur > LARGEUR_IMAGE_CM:
        largeur, hauteur = LARGEUR_IMAGE_CM, hauteur * LARGEUR_IMAGE_CM / largeur
    return largeur, hauteur


def _puce_texte(puce: Puce) -> str:
    if puce.symbole is not None:
        return puce.symbole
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
    ecrits = (b for b in blocs if not isinstance(b, Image | SautDePage))
    for bloc, partie in zip(ecrits, parties, strict=True):
        if texte:
            texte += "\n" if isinstance(bloc, Puce) and isinstance(precedent, Puce) else "\n\n"
        texte += partie
        precedent = bloc
    chemin.write_text(texte + "\n", encoding="utf-8")


# --- HTML --------------------------------------------------------------------------


def _css_morceau(m: Morceau) -> str:
    regles = []
    if m.police:
        regles.append(f"font-family:{_nom_css(m.police)}")
    if m.taille:
        regles.append(f"font-size:{m.taille:g}pt")
    if m.couleur:
        regles.append(f"color:#{m.couleur}")
    return ";".join(regles)


def _nom_css(police: str) -> str:
    """Un nom de police sûr dans un attribut style : lettres, chiffres, espaces et tirets."""
    propre = "".join(c for c in police if c.isalnum() or c in " -_")
    return f"'{propre}'"


_ALIGN_CSS = {"centre": "center", "droite": "right", "justifie": "justify"}


def _attribut_alignement(alignement: str | None) -> str:
    return f' style="text-align:{_ALIGN_CSS[alignement]}"' if alignement in _ALIGN_CSS else ""


def _html_morceaux(morceaux: Ligne) -> str:
    resultat = []
    for m in morceaux:
        texte = html.escape(m.texte).replace("\n", "<br>")
        css = _css_morceau(m)
        if css:
            texte = f'<span style="{html.escape(css)}">{texte}</span>'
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
            symbole = ""
            if bloc.symbole is not None and bloc.symbole not in ("•", f"{bloc.numero}."):
                # Le symbole exact du document : « - », « o », « a) »…
                css = "list-style-type:" + json.dumps(bloc.symbole + " ")
                symbole = f' style="{html.escape(css)}"'
            corps.append(f"<li{symbole}>{_html_morceaux(bloc.morceaux)}</li>")
            continue
        fermer_listes(0)
        if isinstance(bloc, Titre):
            alignement = _attribut_alignement(bloc.alignement)
            corps.append(f"<h{bloc.niveau}{alignement}>{_html_morceaux(bloc.morceaux)}"
                         f"</h{bloc.niveau}>")
        elif isinstance(bloc, Paragraphe):
            alignement = _attribut_alignement(bloc.alignement)
            corps.append(f"<p{alignement}>{_html_morceaux(bloc.morceaux)}</p>")
        elif isinstance(bloc, Tableau):
            lignes = "".join(
                "<tr>" + "".join(f"<td>{_html_morceaux(c)}</td>" for c in ligne) + "</tr>"
                for ligne in bloc.lignes)
            corps.append(f"<table>{lignes}</table>")
        elif isinstance(bloc, Image):
            type_mime = "image/jpeg" if bloc.donnees[:2] == b"\xff\xd8" else "image/png"
            donnees = base64.b64encode(bloc.donnees).decode("ascii")
            largeur = _taille_image_cm(bloc)[0]
            corps.append(f"<p{_attribut_alignement(bloc.alignement)}><img src=\"data:{type_mime};"
                         f'base64,{donnees}" alt="" style="width:{largeur:.2f}cm"></p>')
        elif isinstance(bloc, SautDePage):
            corps.append('<div style="break-after:page"></div>')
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
            paragraphe = document.add_heading(level=min(bloc.niveau, 9))
            _runs_docx(paragraphe, bloc.morceaux, bloc.alignement)
        elif isinstance(bloc, Paragraphe):
            _runs_docx(document.add_paragraph(), bloc.morceaux, bloc.alignement)
        elif isinstance(bloc, Puce):
            base = "List Number" if bloc.numero is not None else "List Bullet"
            style = base if bloc.niveau == 0 else f"{base} {min(bloc.niveau + 1, 3)}"
            _runs_docx(document.add_paragraph(style=style), bloc.morceaux, bloc.alignement)
        elif isinstance(bloc, Tableau):
            tableau = document.add_table(rows=len(bloc.lignes), cols=bloc.colonnes)
            tableau.style = "Table Grid"
            for i, ligne in enumerate(bloc.lignes):
                for j, cellule in enumerate(ligne):
                    _runs_docx(tableau.cell(i, j).paragraphs[0], cellule)
        elif isinstance(bloc, Image):
            largeur, hauteur = _taille_image_cm(bloc)
            document.add_picture(io.BytesIO(bloc.donnees), width=Cm(largeur), height=Cm(hauteur))
            _runs_docx(document.paragraphs[-1], [], bloc.alignement)
        elif isinstance(bloc, SautDePage):
            document.add_page_break()
        elif isinstance(bloc, Code):
            paragraphe = document.add_paragraph()
            run = paragraphe.add_run(bloc.texte)
            run.font.name = "Consolas"
            run.font.size = Pt(10)
    document.save(str(chemin))


def _runs_docx(paragraphe, morceaux: Ligne, alignement: str | None = None) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    alignements = {"centre": WD_ALIGN_PARAGRAPH.CENTER, "droite": WD_ALIGN_PARAGRAPH.RIGHT,
                   "justifie": WD_ALIGN_PARAGRAPH.JUSTIFY}
    if alignement in alignements:
        paragraphe.alignment = alignements[alignement]
    for m in morceaux:
        morceaux_ligne = m.texte.split("\n")
        for index, partie in enumerate(morceaux_ligne):
            run = paragraphe.add_run(partie)
            # None plutôt que False : le style du paragraphe décide (un titre reste en gras)
            run.bold = m.gras or None
            run.italic = m.italique or None
            run.underline = m.souligne or None
            if m.police:
                run.font.name = m.police
            if m.taille:
                run.font.size = Pt(m.taille)
            if m.couleur:
                run.font.color.rgb = RGBColor.from_string(m.couleur)
            if index < len(morceaux_ligne) - 1:
                run.add_break()


# --- ODT, avec odfpy ---------------------------------------------------------------


def ecrire_odt(blocs: list[Bloc], chemin: Path) -> None:
    from odf import draw, table, text
    from odf.opendocument import OpenDocumentText
    from odf.style import (
        FontFace,
        ParagraphProperties,
        Style,
        TableCellProperties,
        TextProperties,
    )

    document = OpenDocumentText()
    styles_texte: dict[tuple, str] = {}
    polices: set[str] = set()

    def style_texte(m: Morceau) -> str | None:
        cle = m.apparence()
        if not any(cle):
            return None
        if cle not in styles_texte:
            nom = f"T{len(styles_texte) + 1}"
            proprietes = {}
            if m.gras:
                proprietes["fontweight"] = "bold"
            if m.italique:
                proprietes["fontstyle"] = "italic"
            if m.souligne:
                proprietes.update(textunderlinestyle="solid", textunderlinewidth="auto",
                                  textunderlinecolor="font-color")
            if m.police:
                if m.police not in polices:  # chaque police est déclarée une fois
                    polices.add(m.police)
                    document.fontfacedecls.addElement(
                        FontFace(name=m.police, fontfamily=f"'{m.police}'"))
                proprietes["fontname"] = m.police
            if m.taille:
                proprietes["fontsize"] = f"{m.taille:g}pt"
            if m.couleur:
                proprietes["color"] = f"#{m.couleur}"
            style = Style(name=nom, family="text")
            style.addElement(TextProperties(**proprietes))
            document.automaticstyles.addElement(style)
            styles_texte[cle] = nom
        return styles_texte[cle]

    styles_alignes: dict = {}  # odfpy : Style est une fonction, pas un type

    def aligne(base, alignement: str | None):
        """Le style du paragraphe, centré, à droite ou justifié s'il le faut."""
        if alignement not in ("centre", "droite", "justifie"):
            return base
        cle = (base.getAttribute("name") if base is not None else "", alignement)
        if cle not in styles_alignes:
            style = Style(name=f"Aligne{len(styles_alignes) + 1}", family="paragraph")
            if base is not None:
                style.setAttribute("parentstylename", base.getAttribute("name"))
            valeur = {"centre": "center", "droite": "end", "justifie": "justify"}[alignement]
            style.addElement(ParagraphProperties(textalign=valeur))
            document.automaticstyles.addElement(style)
            styles_alignes[cle] = style
        return styles_alignes[cle]

    def remplir(element, morceaux: Ligne) -> None:
        for m in morceaux:
            nom = style_texte(m)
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
    saut = Style(name="SautDePage", family="paragraph")
    saut.addElement(ParagraphProperties(breakafter="page"))
    document.automaticstyles.addElement(saut)
    bordure = Style(name="Cellule", family="table-cell")
    bordure.addElement(TableCellProperties(border="0.5pt solid #999999", padding="0.1cm"))
    document.automaticstyles.addElement(bordure)

    for numero_image, bloc in enumerate(blocs, 1):
        if isinstance(bloc, Titre):
            element = text.H(outlinelevel=bloc.niveau,
                             stylename=aligne(titres[min(bloc.niveau, 6)], bloc.alignement))
            remplir(element, bloc.morceaux)
        elif isinstance(bloc, Paragraphe):
            style = aligne(None, bloc.alignement)
            element = text.P(stylename=style) if style is not None else text.P()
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
            largeur, hauteur = _taille_image_cm(bloc)
            style = aligne(None, bloc.alignement)
            element = text.P(stylename=style) if style is not None else text.P()
            cadre = draw.Frame(width=f"{largeur:.2f}cm", height=f"{hauteur:.2f}cm",
                               anchortype="as-char")
            cadre.addElement(draw.Image(href=lien))
            element.addElement(cadre)
        elif isinstance(bloc, Code):
            element = text.P(stylename=code)
            remplir(element, [Morceau(bloc.texte)])
        elif isinstance(bloc, SautDePage):
            element = text.P(stylename=saut)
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
_ALIGN_PDF = {"centre": "CENTER", "droite": "RIGHT", "justifie": "JUSTIFY"}
TAILLE_TEXTE = 11
INTERLIGNE = 1.2


class _PolicesPdf:
    """Les polices du document, ajoutées au PDF à la première utilisation.
    Une police introuvable est remplacée par Arial."""

    def __init__(self, pdf, blocs: list[Bloc]):
        self.pdf = pdf
        self.familles: dict[str, str] = {}
        self.hauteurs: dict[str, float] = {"Texte": 1.15, "Code": 1.17}
        for style, fichier in _TEXTE.items():
            pdf.add_font("Texte", style, _POLICES / fichier)
        for style, fichier in _CODE.items():
            pdf.add_font("Code", style, _POLICES / fichier)
        secours = []
        for nom, fichier in _SECOURS.items():
            if (_POLICES / fichier).is_file():
                pdf.add_font(nom, "", _POLICES / fichier)
                secours.append(nom)
        pdf.set_fallback_fonts(secours, exact_match=False)  # caractères absents de la police
        self.principale = self.famille(_police_principale(blocs))

    def famille(self, nom: str | None) -> str:
        if not nom:
            return getattr(self, "principale", "Texte")
        cle = nom.casefold()
        if cle not in self.familles:
            self.familles[cle] = self._ajouter(nom)
        return self.familles[cle]

    def _ajouter(self, nom: str) -> str:
        from . import polices

        fichiers = polices.fichiers_famille(nom)
        if "" not in fichiers:
            return "Texte"
        famille = f"Police{len(self.familles) + 1}"
        try:
            for style in ("", "B", "I", "BI"):
                # Sans fichier gras ou italique, on prend le plus proche plutôt que rien.
                fichier = fichiers.get(style) or fichiers.get(style[:1]) or fichiers[""]
                self.pdf.add_font(famille, style, fichier,
                                  collection_font_number=getattr(fichier, "numero", 0))
        except Exception:  # noqa: BLE001 - une police que fpdf2 ne sait pas lire : Arial
            logging.getLogger(__name__).info("Police %s illisible : Arial à la place", nom)
            return "Texte"
        self.hauteurs[famille] = polices.hauteur_de_ligne(fichiers[""])
        return famille

    def hauteur(self, nom: str | None) -> float:
        """Hauteur d'une ligne « simple » de cette police, en multiple de sa taille."""
        return self.hauteurs.get(self.famille(nom), 1.15)


def _police_principale(blocs: list[Bloc]) -> str | None:
    """La police la plus utilisée du document : celle du texte sans police précisée."""
    comptes: dict[str, int] = {}
    for bloc in blocs:
        lignes = [bloc.morceaux] if isinstance(bloc, Titre | Paragraphe | Puce) else []
        if isinstance(bloc, Tableau):
            lignes = [cellule for ligne in bloc.lignes for cellule in ligne]
        for ligne in lignes:
            for m in ligne:
                if m.police:
                    comptes[m.police] = comptes.get(m.police, 0) + len(m.texte)
    return max(comptes, key=comptes.__getitem__) if comptes else None


def ecrire_pdf(blocs: list[Bloc], chemin: Path, titre: str, page: Page | None = None) -> None:
    from fpdf import FPDF

    page = page or Page()
    pdf = FPDF(format=(page.largeur, page.hauteur), unit="mm")
    pdf.set_margins(page.gauche, page.haut, page.droite)
    pdf.set_auto_page_break(True, margin=page.bas)
    pdf.set_title(titre)
    pdf.set_creator("Anyx")
    zones = [page.entete, page.pied, page.entete_premiere, page.pied_premiere]
    polices = _PolicesPdf(pdf, blocs + [b for zone in zones for b in zone])
    pdf.c_margin = 0  # le texte commence pile à la marge, comme dans Word
    pdf.add_page()
    precedent, apres_saut = None, False
    for bloc in blocs:
        if isinstance(bloc, SautDePage):
            pdf.add_page()
            precedent, apres_saut = None, True
            continue
        espace = _espace_avant(bloc, precedent, polices)
        if precedent is None:
            # Comme Word : en haut de la première page, l'espace avant du paragraphe est
            # gardé ; après un saut de page, il ne l'est pas.
            pdf.set_y(pdf.t_margin + (0 if apres_saut else espace))
            espace = 0
        _ecrire_bloc(pdf, polices, bloc, espace)
        precedent = bloc
    if any(zones):
        _ecrire_entetes(pdf, polices, page)
    pdf.output(str(chemin))


def _ecrire_bloc(pdf, polices: "_PolicesPdf", bloc: Bloc, espace: float) -> None:
    if isinstance(bloc, Titre):
        _ecrire_texte(pdf, polices, bloc.morceaux, _TAILLES_TITRE[min(bloc.niveau, 6)],
                      bloc.alignement, espace, titre=True, espacement=bloc.espacement)
    elif isinstance(bloc, Paragraphe):
        _ecrire_texte(pdf, polices, bloc.morceaux, TAILLE_TEXTE, bloc.alignement, espace,
                      espacement=bloc.espacement)
    elif isinstance(bloc, Puce):
        _ecrire_texte(pdf, polices, bloc.morceaux, TAILLE_TEXTE, bloc.alignement, espace,
                      puce=bloc)
    elif isinstance(bloc, Tableau):
        pdf.ln(espace)
        _ecrire_tableau(pdf, polices, bloc)
    elif isinstance(bloc, Image):
        pdf.ln(espace)
        _ecrire_image(pdf, bloc)
    elif isinstance(bloc, Code):
        pdf.ln(espace)
        pdf.set_font("Code", "", 9.5)
        pdf.set_text_color(0)
        pdf.multi_cell(0, 4.8, bloc.texte, new_x="LMARGIN", new_y="NEXT")


def _ecrire_image(pdf, image: Image) -> None:
    if image.largeur_mm and image.hauteur_mm:
        largeur, hauteur = image.largeur_mm, image.hauteur_mm
    else:
        largeur = image.largeur / 96 * 25.4
        hauteur = largeur * image.hauteur / max(1, image.largeur)
    if largeur > pdf.epw:
        largeur, hauteur = pdf.epw, hauteur * pdf.epw / largeur
    limite = pdf.h - pdf.t_margin - pdf.b_margin
    if hauteur > limite:  # plus haute qu'une page : réduite pour tenir
        largeur, hauteur = largeur * limite / hauteur, limite
    if pdf.get_y() + hauteur > pdf.h - pdf.b_margin:
        pdf.add_page()
    x = pdf.l_margin
    if image.alignement == "centre":
        x += (pdf.epw - largeur) / 2
    elif image.alignement == "droite":
        x += pdf.epw - largeur
    pdf.image(io.BytesIO(image.donnees), x=x, y=pdf.get_y(), w=largeur, h=hauteur)
    pdf.set_y(pdf.get_y() + hauteur)


def _avec_numeros(bloc: Bloc, numero: int, total: int) -> Bloc:
    """Le bloc d'un en-tête ou d'un pied, avec les vrais numéros de page à la place des champs."""
    from dataclasses import replace

    def remplacer(ligne: Ligne) -> Ligne:
        return [m.copie(m.texte.replace(CHAMP_PAGE, str(numero)).replace(CHAMP_PAGES, str(total)))
                for m in ligne]

    if isinstance(bloc, Titre | Paragraphe | Puce):
        return replace(bloc, morceaux=remplacer(bloc.morceaux))
    if isinstance(bloc, Tableau):
        return replace(bloc, lignes=[[remplacer(c) for c in ligne] for ligne in bloc.lignes])
    return bloc


def _hauteur_zone(blocs: list[Bloc], polices: "_PolicesPdf") -> float:
    """La hauteur, en millimètres, qu'un pied de page prendra : pour le poser au bon endroit."""
    total, precedent = 0.0, None
    for bloc in blocs:
        total += _espace_avant(bloc, precedent, polices) if precedent is not None else 0
        if isinstance(bloc, Titre | Paragraphe | Puce):
            taille = max((m.taille or TAILLE_TEXTE for m in bloc.morceaux), default=TAILLE_TEXTE)
            reglages = bloc.espacement
            premier = bloc.morceaux[0].police if bloc.morceaux else None
            if reglages is not None and reglages.interligne_pt:
                ligne = reglages.interligne_pt
            else:
                ligne = taille * (reglages.interligne if reglages else INTERLIGNE)
                ligne *= polices.hauteur(premier)
            total += ligne * (1 + texte_de(bloc.morceaux).count("\n")) * MM_PAR_POINT
        elif isinstance(bloc, Tableau):
            total += len(bloc.lignes) * 5.5
        elif isinstance(bloc, Image):
            total += bloc.hauteur_mm or bloc.hauteur / 96 * 25.4
        precedent = bloc
    return total


def _ecrire_entetes(pdf, polices: "_PolicesPdf", page: Page) -> None:
    """En-tête et pied de page sur chaque page, une fois le nombre de pages connu."""
    total = pdf.pages_count
    pdf.set_auto_page_break(False)
    for numero in range(1, total + 1):
        pdf.page = numero
        premiere = numero == 1 and page.premiere_differente
        for blocs, en_haut in ((page.entete_premiere if premiere else page.entete, True),
                               (page.pied_premiere if premiere else page.pied, False)):
            if not blocs:
                continue
            blocs = [_avec_numeros(b, numero, total) for b in blocs]
            pdf.set_top_margin(min(page.entete_marge, page.haut))  # le texte peut monter jusque-là
            if en_haut:
                pdf.set_y(page.entete_marge)
            else:
                pdf.set_y(max(page.hauteur / 2,
                              page.hauteur - page.pied_marge - _hauteur_zone(blocs, polices)))
            precedent = None
            for bloc in blocs:
                espace = _espace_avant(bloc, precedent, polices) if precedent is not None else 0
                _ecrire_bloc(pdf, polices, bloc, espace)
                precedent = bloc


MM_PAR_POINT = 25.4 / 72


def _espace_avant(bloc: Bloc, precedent: Bloc | None, polices: "_PolicesPdf") -> float:
    """En millimètres. Avec les réglages de Word : entre deux paragraphes, Word garde le plus
    grand de l'espace après le premier et de l'espace avant le second, et chaque ligne vide
    entre eux compte pour une ligne. Sinon, des espacements simples."""
    avant: Espacement | None = getattr(bloc, "espacement", None)
    apres: Espacement | None = getattr(precedent, "espacement", None)
    if avant is not None or apres is not None:
        en_cours = apres.apres if apres is not None and precedent is not None else 0
        points = 0.0
        for espace_avant, espace_apres, fixe, simple, police in (avant.vides if avant else []):
            points += max(en_cours, espace_avant)
            points += fixe if fixe is not None else simple * polices.hauteur(police)
            en_cours = espace_apres
        if avant is None:
            return (points + en_cours) * MM_PAR_POINT
        if (apres is not None and not avant.vides and avant.style == apres.style
                and (avant.contextuel or apres.contextuel)):
            return 0  # « ne pas ajouter d'espace entre paragraphes du même style »
        return (points + max(en_cours, avant.avant)) * MM_PAR_POINT
    if precedent is None:
        return 0
    if isinstance(bloc, Puce) and isinstance(precedent, Puce):
        return 1
    if isinstance(bloc, Titre):
        return 5
    return 3


def _couleur(code: str | None) -> tuple[int, int, int]:
    if not code:
        return 0, 0, 0
    return int(code[0:2], 16), int(code[2:4], 16), int(code[4:6], 16)


def _positions_puce(reglages: Espacement, largeur_symbole: float) -> tuple[float, float]:
    """(début du symbole, début du texte), en points depuis la marge, comme Word les place :
    le symbole au retrait de première ligne, puis une tabulation jusqu'au retrait du texte
    s'il est plus loin, sinon jusqu'au taquet par défaut suivant."""
    debut = max(0.0, reglages.gauche + reglages.premiere_ligne)
    fin_symbole = debut + largeur_symbole
    if reglages.suspendu > 0 and reglages.gauche > fin_symbole:
        return debut, reglages.gauche
    pas = reglages.tabulation or 36.0
    return debut, (int(fin_symbole // pas) + 1) * pas


def _ecrire_texte(pdf, polices: _PolicesPdf, morceaux: Ligne, taille: float,
                  alignement: str | None, espace: float, titre: bool = False,
                  puce: Puce | None = None, espacement: Espacement | None = None) -> None:
    """Un paragraphe : chaque morceau garde sa police, sa taille et sa couleur."""
    premier = morceaux[0] if morceaux else Morceau("")
    options = {"text_align": _ALIGN_PDF.get(alignement or "", "LEFT"), "top_margin": espace}
    reglages = (puce.espacement if puce is not None else espacement) or None
    interligne = INTERLIGNE
    if reglages is not None:
        taille_base = max((m.taille or taille for m in morceaux), default=taille)
        if reglages.interligne_pt:
            interligne = reglages.interligne_pt / taille_base
        else:  # comme Word : la hauteur naturelle de la police, fois l'interligne choisi
            interligne = reglages.interligne * polices.hauteur(premier.police)
        if puce is None:
            options.update(indent=reglages.gauche * MM_PAR_POINT,
                           first_line_indent=reglages.premiere_ligne * MM_PAR_POINT)
    if puce is not None:
        # Le symbole prend la police et la couleur du début de l'élément, comme dans Word.
        pdf.set_font(polices.famille(premier.police), "", premier.taille or taille)
        pdf.set_text_color(*_couleur(premier.couleur))
        symbole = _puce_texte(puce)
        largeur = pdf.get_string_width(symbole)
        if reglages is not None:
            debut, texte = _positions_puce(reglages, largeur / MM_PAR_POINT)
            options.update(indent=texte * MM_PAR_POINT, bullet_string=symbole,
                           bullet_r_margin=max(0.5, (texte - debut) * MM_PAR_POINT - largeur))
        else:
            options.update(indent=6 + 6 * min(puce.niveau, 4), bullet_string=symbole,
                           bullet_r_margin=2.5)
    with pdf.text_columns(line_height=interligne) as colonnes:
        with colonnes.paragraph(**options) as paragraphe:
            for m in morceaux:
                # Un titre sans taille précisée vient d'un HTML ou d'un ODT simple : en gras.
                gras = m.gras or (titre and m.taille is None)
                style = ("B" if gras else "") + ("I" if m.italique else "")
                style += "U" if m.souligne else ""
                pdf.set_font(polices.famille(m.police), style, m.taille or taille)
                pdf.set_text_color(*_couleur(m.couleur))
                paragraphe.write(m.texte)
    pdf.set_text_color(0)


def _ecrire_tableau(pdf, polices: _PolicesPdf, tableau: Tableau) -> None:
    """Un tableau avec ses largeurs de colonnes, ses bordures, ses couleurs de fond et ses
    cellules fusionnées ; chaque cellule prend la police de son texte."""
    from fpdf.fonts import FontFace

    colonnes = tableau.colonnes
    if not colonnes:
        return
    options: dict = {"text_align": "LEFT", "first_row_as_headings": False, "v_align": "TOP",
                     "align": {"centre": "CENTER", "droite": "RIGHT"}.get(
                         tableau.alignement or "", "LEFT")}
    taille = TAILLE_TEXTE
    if tableau.largeurs is not None and len(tableau.largeurs) == colonnes:
        options["col_widths"] = tuple(tableau.largeurs)
        options["width"] = min(pdf.epw, sum(tableau.largeurs))
        premiers = [c[0] for ligne in tableau.lignes for c in ligne if c]
        taille = premiers[0].taille or TAILLE_TEXTE if premiers else TAILLE_TEXTE
        police = premiers[0].police if premiers else None
        # Comme Word : une marge à gauche et à droite du texte, rien en haut ni en bas, mais
        # chaque ligne compte aussi l'épaisseur de sa bordure.
        marge, trait = tableau.marge_cellule, tableau.trait * MM_PAR_POINT
        options.update(padding=(trait if tableau.bordures else 0, marge, 0, marge),
                       line_height=taille * polices.hauteur(police) * MM_PAR_POINT)
    else:  # un tableau venu d'un HTML ou d'un ODT : simple et lisible
        taille = 10
        options.update(padding=1.5, line_height=5)
    if tableau.bordures is False:
        options["borders_layout"] = "NONE"
    pdf.set_draw_color(*_couleur(tableau.couleur_trait))
    pdf.set_line_width(tableau.trait * MM_PAR_POINT if tableau.bordures else 0.2)
    pdf.set_font(polices.principale, "", taille)
    pdf.set_text_color(0)
    marge_page = pdf.l_margin
    pdf.set_left_margin(max(0.0, marge_page + tableau.retrait))  # fpdf2 part de la marge
    with pdf.table(**options) as grille:
        for i, ligne in enumerate(tableau.lignes):
            rangee, occupees = grille.row(), 0
            for j, cellule in enumerate(ligne):
                portee = min(tableau.portees.get((i, j), 1), colonnes - occupees)
                if portee <= 0:
                    break
                premier = cellule[0] if cellule else Morceau("")
                style = ("B" if premier.gras else "") + ("I" if premier.italique else "")
                style += "U" if premier.souligne else ""
                fond = tableau.fonds.get((i, j))
                apparence = FontFace(polices.famille(premier.police), style or None,
                                     premier.taille or taille,
                                     _couleur(premier.couleur) if premier.couleur else None,
                                     _couleur(fond) if fond else None)
                rangee.cell(texte_de(cellule), style=apparence, colspan=portee)
                occupees += portee
            for _ in range(colonnes - occupees):
                rangee.cell("")
    pdf.set_left_margin(marge_page)
    pdf.set_draw_color(0)
    pdf.set_line_width(0.2)
    pdf.set_x(pdf.l_margin)
