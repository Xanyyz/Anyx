"""Écrire le modèle simple vers TXT, HTML, DOCX, ODT ou PDF."""

import base64
import html
import io
import json
import logging
import math
import os
from pathlib import Path

from .doc_modele import (
    CHAMP_PAGE,
    CHAMP_PAGES,
    Bloc,
    Code,
    Colonnes,
    Espacement,
    Image,
    Ligne,
    Morceau,
    Note,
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


def _notes_a_la_fin(blocs: list[Bloc]) -> list[Bloc]:
    """Hors PDF, les notes de bas de page sont rangées à la fin du document."""
    notes = [note for bloc in blocs for note in getattr(bloc, "notes", [])]
    if not notes:
        return blocs
    fin: list[Bloc] = [Paragraphe([Morceau("Notes", gras=True)])]
    for note in notes:
        for index, ligne in enumerate(note.paragraphes or [[]]):
            if index == 0 and not (ligne and ligne[0].texte.startswith(note.numero)):
                ligne = [Morceau(note.numero, position="exposant"), Morceau(" "), *ligne]
            fin.append(Paragraphe(ligne))
    return [*blocs, *fin]


_EXPOSANTS = str.maketrans("0123456789ivx+-()", "⁰¹²³⁴⁵⁶⁷⁸⁹ⁱᵛˣ⁺⁻⁽⁾")
_INDICES = str.maketrans("0123456789+-()", "₀₁₂₃₄₅₆₇₈₉₊₋₍₎")


def _texte_brut(morceaux: Ligne) -> str:
    """Le texte, avec les exposants et les indices en caractères Unicode (m², H₂O)."""
    parties = []
    for m in morceaux:
        if m.position == "exposant":
            parties.append(m.texte.translate(_EXPOSANTS))
        elif m.position == "indice":
            parties.append(m.texte.translate(_INDICES))
        else:
            parties.append(m.texte)
    return "".join(parties)


def _puce_texte(puce: Puce) -> str:
    if puce.symbole is not None:
        return puce.symbole
    return f"{puce.numero}." if puce.numero is not None else "•"


# --- TXT ---------------------------------------------------------------------------


def ecrire_txt(blocs: list[Bloc], chemin: Path) -> None:
    blocs = _notes_a_la_fin(blocs)
    parties: list[str] = []
    for bloc in blocs:
        if isinstance(bloc, Titre | Paragraphe):
            parties.append(_texte_brut(bloc.morceaux))
        elif isinstance(bloc, Puce):
            parties.append("  " * bloc.niveau + f"{_puce_texte(bloc)} {_texte_brut(bloc.morceaux)}")
        elif isinstance(bloc, Tableau):
            parties.append("\n".join("\t".join(_texte_brut(c).replace("\n", " ") for c in ligne)
                                     for ligne in bloc.lignes))
        elif isinstance(bloc, Code):
            parties.append(bloc.texte)
    # Les éléments d'une même liste restent collés ; le reste est séparé par une ligne vide.
    texte, precedent = "", None
    ecrits = (b for b in blocs if not isinstance(b, Image | SautDePage | Colonnes))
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
        if m.position in ("exposant", "indice"):
            balise = "sup" if m.position == "exposant" else "sub"
            texte = f"<{balise}>{texte}</{balise}>"
        if m.lien:
            texte = f'<a href="{html.escape(m.lien, quote=True)}">{texte}</a>'
        resultat.append(texte)
    return "".join(resultat)


def ecrire_html(blocs: list[Bloc], chemin: Path, titre: str) -> None:
    blocs = _notes_a_la_fin(blocs)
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
    for bloc in _notes_a_la_fin(blocs):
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
            if m.position == "exposant":
                run.font.superscript = True
            elif m.position == "indice":
                run.font.subscript = True
            if m.lien:
                _lien_docx(paragraphe, run, m.lien)
            if index < len(morceaux_ligne) - 1:
                run.add_break()


def _lien_docx(paragraphe, run, adresse: str) -> None:
    """Met le texte dans un lien cliquable : python-docx ne sait pas le faire seul."""
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    relation = paragraphe.part.relate_to(adresse, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    lien = OxmlElement("w:hyperlink")
    lien.set(qn("r:id"), relation)
    run._r.addprevious(lien)
    lien.append(run._r)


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
        cle = m.apparence()[:-1]  # sans le lien : il n'est pas une mise en forme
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
            if m.position in ("exposant", "indice"):
                proprietes["textposition"] = "super 58%" if m.position == "exposant" else "sub 58%"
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
            cible = element
            if m.lien:
                cible = text.A(href=m.lien, type="simple")
                element.addElement(cible)
            for index, partie in enumerate(m.texte.split("\n")):
                if index:
                    cible.addElement(text.LineBreak())
                if partie:
                    if nom:
                        span = text.Span(stylename=nom)
                        span.addText(partie)
                        cible.addElement(span)
                    else:
                        cible.addText(partie)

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

    for numero_image, bloc in enumerate(_notes_a_la_fin(blocs), 1):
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
    pdf.set_title(titre)
    pdf.set_creator("Anyx")
    sections = [page] + [b.page for b in blocs if isinstance(b, SautDePage) and b.page]
    zones = [b for s in sections
             for zone in (s.entete, s.pied, s.entete_premiere, s.pied_premiere) for b in zone]
    notes = [Paragraphe(ligne) for b in blocs for note in getattr(b, "notes", [])
             for ligne in note.paragraphes]
    polices = _PolicesPdf(pdf, blocs + zones + notes)
    pdf.c_margin = 0  # le texte commence pile à la marge, comme dans Word
    ecrivain = _EcrivainPdf(pdf, polices, page)
    ecrivain.ecrire(blocs)
    ecrivain.finir()
    pdf.output(str(chemin))


TRAIT_DES_NOTES = 50.8  # Word : un trait de 5 cm au-dessus des notes de bas de page
TAILLE_NOTES = 10


class _EcrivainPdf:
    """Écrit les blocs page après page : sections, colonnes, notes de bas de page ; puis, une
    fois le nombre de pages connu, les en-têtes, les pieds de page et les notes."""

    def __init__(self, pdf, polices: "_PolicesPdf", page: Page):
        self.pdf, self.polices = pdf, polices
        self.debuts: list[tuple[int, Page]] = []  # (première page de la section, section)
        self.notes: dict[int, list[Note]] = {}
        self.reserves: dict[int, float] = {}  # la place gardée en bas de page pour les notes
        self.flux = None  # le texte sur plusieurs colonnes, en cours
        self._section(page)

    def _section(self, page: Page) -> None:
        self._fermer_flux()
        self.page = page
        self.colonnes = Colonnes(page.colonnes, page.entre_colonnes)
        pdf = self.pdf
        pdf.set_margins(page.gauche, page.haut, page.droite)
        pdf.set_auto_page_break(True, margin=page.bas)
        paysage = page.largeur > page.hauteur
        pdf.add_page(orientation="L" if paysage else "P",
                     format=(min(page.largeur, page.hauteur), max(page.largeur, page.hauteur)))
        self.debuts.append((pdf.page, page))

    def ecrire(self, blocs: list[Bloc]) -> None:
        precedent, apres_saut = None, False
        for bloc in blocs:
            if isinstance(bloc, Colonnes):  # une partie du texte sur plusieurs colonnes
                self._fermer_flux()
                self.colonnes = bloc if bloc.nombre > 1 else Colonnes(
                    self.page.colonnes, self.page.entre_colonnes)
                continue
            if isinstance(bloc, SautDePage):
                if bloc.page is not None:
                    self._section(bloc.page)
                else:
                    self._fermer_flux()
                    self.pdf.add_page()
                precedent, apres_saut = None, True
                continue
            espace = _espace_avant(bloc, precedent, self.polices)
            if precedent is None and self.flux is None:
                # Comme Word : en haut de la première page, l'espace avant du paragraphe est
                # gardé ; après un saut de page, il ne l'est pas.
                self.pdf.set_y(self.pdf.t_margin + (0 if apres_saut else espace))
                espace = 0
            self._bloc(bloc, espace)
            precedent = bloc
        self._fermer_flux()

    def _bloc(self, bloc: Bloc, espace: float) -> None:
        notes = getattr(bloc, "notes", None) or []
        if notes:
            self._reserver(notes)
        depart = self.pdf.page
        if (self.colonnes.nombre > 1 and isinstance(bloc, Titre | Paragraphe | Puce)
                and "\t" not in texte_de(bloc.morceaux)):
            _ecrire_bloc(self.pdf, self.polices, bloc, espace, self._ouvrir_flux())
        else:
            self._fermer_flux()
            _ecrire_bloc(self.pdf, self.polices, bloc, espace)
        if notes:
            self.notes.setdefault(depart, []).extend(notes)
        self.pdf.set_auto_page_break(True, self.page.bas + self.reserves.get(self.pdf.page, 0))

    # Plusieurs colonnes : les paragraphes se suivent dans un même flux, qui passe d'une
    # colonne à l'autre ; un tableau ou une image le coupe.
    def _ouvrir_flux(self):
        if self.flux is None:
            gestion = self.pdf.text_columns(ncols=self.colonnes.nombre,
                                            gutter=self.colonnes.entre, line_height=INTERLIGNE)
            self.flux = (gestion, gestion.__enter__())
        return self.flux[1]

    def _fermer_flux(self) -> None:
        if self.flux is not None:
            gestion, self.flux = self.flux[0], None
            gestion.__exit__(None, None, None)
            self.pdf.set_text_color(0)

    # Notes de bas de page : leur place est gardée en bas de la page où elles sont appelées.
    def _reserver(self, notes: list[Note]) -> None:
        pdf = self.pdf
        for _essai in range(2):
            deja = self.reserves.get(pdf.page, 0)
            total = deja + self._hauteur_notes(notes) + (0 if deja else self._separateur())
            if pdf.get_y() + 6 <= pdf.h - self.page.bas - total or _essai:
                break
            self._fermer_flux()
            pdf.add_page()  # plus la place pour le paragraphe et ses notes : page suivante
        self.reserves[pdf.page] = total
        pdf.set_auto_page_break(True, self.page.bas + total)

    def _separateur(self) -> float:
        return TAILLE_TEXTE * self.polices.hauteur(None) * MM_PAR_POINT

    def _hauteur_notes(self, notes: list[Note]) -> float:
        pdf, hauteur = self.pdf, 0.0
        for note in notes:
            for ligne in note.paragraphes or [[Morceau(note.numero)]]:
                largeur = 0.0
                for m in ligne:
                    pdf.set_font(self.polices.famille(m.police), "B" if m.gras else "",
                                 m.taille or TAILLE_NOTES)
                    largeur += pdf.get_string_width(m.texte)
                premier = ligne[0] if ligne else Morceau("")
                taille = max((m.taille or TAILLE_NOTES for m in ligne), default=TAILLE_NOTES)
                lignes = max(1, math.ceil(largeur / max(1.0, pdf.epw * 0.97)))
                hauteur += lignes * taille * self.polices.hauteur(premier.police) * MM_PAR_POINT
        return hauteur

    def finir(self) -> None:
        """En-têtes, pieds de page et notes, sur chaque page."""
        pdf = self.pdf
        total = pdf.pages_count
        pdf.set_auto_page_break(False)
        for numero in range(1, total + 1):
            debut, page = next((d, s) for d, s in reversed(self.debuts) if d <= numero)
            pdf.page = numero
            # Revenir sur une page ne remet pas sa taille : une page en paysage reste large.
            pdf.w, pdf.h = page.largeur, page.hauteur
            pdf.w_pt, pdf.h_pt = page.largeur * pdf.k, page.hauteur * pdf.k
            pdf.set_margins(page.gauche, min(page.entete_marge, page.haut), page.droite)
            if self.notes.get(numero):
                self._ecrire_notes(page, numero)
            premiere = numero == debut and page.premiere_differente
            for blocs, en_haut in ((page.entete_premiere if premiere else page.entete, True),
                                   (page.pied_premiere if premiere else page.pied, False)):
                if not blocs:
                    continue
                blocs = [_avec_numeros(b, numero, total) for b in blocs]
                if en_haut:
                    pdf.set_y(page.entete_marge)
                else:
                    pdf.set_y(max(page.hauteur / 2, page.hauteur - page.pied_marge
                                  - _hauteur_zone(blocs, self.polices)))
                precedent = None
                for bloc in blocs:
                    espace = (_espace_avant(bloc, precedent, self.polices)
                              if precedent is not None else 0)
                    _ecrire_bloc(pdf, self.polices, bloc, espace)
                    precedent = bloc

    def _ecrire_notes(self, page: Page, numero: int) -> None:
        pdf = self.pdf
        haut = page.hauteur - page.bas - self.reserves.get(numero, 0)
        separateur = self._separateur()
        pdf.set_draw_color(0)
        pdf.set_line_width(0.5 * MM_PAR_POINT)
        milieu = haut + separateur / 2
        pdf.line(page.gauche, milieu, page.gauche + min(TRAIT_DES_NOTES, pdf.epw), milieu)
        pdf.set_y(haut + separateur)
        for note in self.notes[numero]:
            for index, ligne in enumerate(note.paragraphes or [[]]):
                if index == 0 and not (ligne and ligne[0].texte.startswith(note.numero)):
                    ligne = [Morceau(note.numero, position="exposant"), Morceau(" "), *ligne]
                _ecrire_texte(pdf, self.polices, ligne, TAILLE_NOTES, None, 0,
                              espacement=Espacement(interligne=1.0))


def _ecrire_bloc(pdf, polices: "_PolicesPdf", bloc: Bloc, espace: float,
                 colonnes=None) -> None:
    if isinstance(bloc, Titre | Paragraphe):
        titre = isinstance(bloc, Titre)
        taille = _TAILLES_TITRE[min(bloc.niveau, 6)] if titre else TAILLE_TEXTE
        if "\t" in texte_de(bloc.morceaux) and bloc.espacement is not None and _ecrire_tabule(
                pdf, polices, bloc.morceaux, taille, bloc.espacement, espace, titre):
            return
        _ecrire_texte(pdf, polices, bloc.morceaux, taille, bloc.alignement, espace, titre=titre,
                      espacement=bloc.espacement, colonnes=colonnes)
    elif isinstance(bloc, Puce):
        _ecrire_texte(pdf, polices, bloc.morceaux, TAILLE_TEXTE, bloc.alignement, espace,
                      puce=bloc, colonnes=colonnes)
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


def _style_pdf(m: Morceau, titre: bool = False) -> str:
    # Un titre sans taille précisée vient d'un HTML ou d'un ODT simple : en gras.
    gras = m.gras or (titre and m.taille is None)
    return ("B" if gras else "") + ("I" if m.italique else "") + ("U" if m.souligne else "")


_POSITIONS_PDF = {"exposant": "SUP", "indice": "SUB"}


def _ecrire_tabule(pdf, polices: "_PolicesPdf", morceaux: Ligne, taille: float,
                   reglages: Espacement, espace: float, titre: bool) -> bool:
    """Une ligne avec des tabulations, placée taquet par taquet comme dans Word. Faux si elle
    ne tient pas sur une ligne : elle est alors écrite comme un paragraphe ordinaire."""
    if "\n" in texte_de(morceaux):
        return False
    groupes: list[Ligne] = [[]]
    for m in morceaux:
        for index, partie in enumerate(m.texte.split("\t")):
            if index:
                groupes.append([])
            if partie:
                groupes[-1].append(m.copie(partie))

    def choisir(m: Morceau) -> None:
        pdf.set_font(polices.famille(m.police), _style_pdf(m, titre), m.taille or taille)
        pdf.char_vpos = _POSITIONS_PDF.get(m.position or "", "LINE")

    def largeur(ligne: Ligne) -> float:
        total = 0.0
        for m in ligne:
            choisir(m)
            total += pdf.get_string_width(m.texte)
        return total

    premier = morceaux[0] if morceaux else Morceau("")
    taille_base = max((m.taille or taille for m in morceaux), default=taille)
    points = reglages.interligne_pt or (
        taille_base * reglages.interligne * polices.hauteur(premier.police))
    hauteur = points * MM_PAR_POINT
    marge = pdf.l_margin
    x = marge + max(0.0, reglages.gauche + reglages.premiere_ligne) * MM_PAR_POINT
    placements: list[tuple[float, Ligne, tuple[float, str] | None]] = []
    for index, groupe in enumerate(groupes):
        mesure = largeur(groupe)
        debut, suite = x, None
        if index:
            taquet = next((t for t in reglages.taquets
                           if marge + t[0] * MM_PAR_POINT > x + 0.05), None)
            if taquet is not None:
                position, genre, caractere = marge + taquet[0] * MM_PAR_POINT, taquet[1], taquet[2]
            else:  # les taquets par défaut, tous les 1,25 cm
                pas = (reglages.tabulation or 36.0) * MM_PAR_POINT
                position = marge + (math.floor((x - marge) / pas + 1e-6) + 1) * pas
                genre, caractere = "gauche", ""
            if genre == "droite":
                debut = position - mesure
            elif genre == "centre":
                debut = position - mesure / 2
            elif genre == "decimal":
                texte = texte_de(groupe)
                coupure = min((texte.find(s) for s in ",." if s in texte), default=len(texte))
                avant = [groupe[0].copie(texte[:coupure])] if groupe else []
                debut = position - largeur(avant)
            else:
                debut = position
            debut = max(debut, x)
            suite = (x, caractere) if caractere else None
        placements.append((debut, groupe, suite))
        x = debut + mesure
    if x > pdf.w - 2:  # Word accepte un taquet dans la marge de droite, pas hors de la feuille
        return False
    y = pdf.get_y() + espace
    if y + hauteur > pdf.h - pdf.b_margin:
        pdf.add_page()
        y = pdf.t_margin
    for debut, groupe, suite in placements:
        if suite is not None and groupe:
            choisir(groupe[0].copie(""))
            pdf.char_vpos = "LINE"
            un = pdf.get_string_width(suite[1]) or 1
            nombre = int((debut - suite[0] - un / 2) / un)
            if nombre > 0:
                pdf.set_text_color(*_couleur(groupe[0].couleur))
                pdf.set_xy(debut - nombre * un - un / 2, y)
                pdf.cell(nombre * un, hauteur, suite[1] * nombre)
        position = debut
        for m in groupe:
            choisir(m)
            mesure = pdf.get_string_width(m.texte)
            pdf.set_text_color(*_couleur(m.couleur))
            pdf.set_xy(position, y)
            pdf.cell(mesure, hauteur, m.texte, link=m.lien or "")
            position += mesure
    pdf.char_vpos = "LINE"
    pdf.set_text_color(0)
    pdf.set_xy(pdf.l_margin, y + hauteur)
    return True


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
            points += en_cours + espace_avant if avant.cumul else max(en_cours, espace_avant)
            points += fixe if fixe is not None else simple * polices.hauteur(police)
            en_cours = espace_apres
        if avant is None:
            return (points + en_cours) * MM_PAR_POINT
        if (apres is not None and not avant.vides and avant.style == apres.style
                and (avant.contextuel or apres.contextuel)):
            return 0  # « ne pas ajouter d'espace entre paragraphes du même style »
        if avant.cumul:
            return (points + en_cours + avant.avant) * MM_PAR_POINT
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
                  puce: Puce | None = None, espacement: Espacement | None = None,
                  colonnes=None) -> None:
    """Un paragraphe : chaque morceau garde sa police, sa taille, sa couleur, sa position
    (exposant, indice) et son lien. Avec colonnes, il s'ajoute au flux sur plusieurs colonnes."""
    morceaux = [m.copie(m.texte.replace("\t", " ")) if "\t" in m.texte else m for m in morceaux]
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
    def remplir(paragraphe) -> None:
        for m in morceaux:
            pdf.set_font(polices.famille(m.police), _style_pdf(m, titre), m.taille or taille)
            pdf.set_text_color(*_couleur(m.couleur))
            pdf.char_vpos = _POSITIONS_PDF.get(m.position or "", "LINE")
            paragraphe.write(m.texte, link=m.lien)
        pdf.char_vpos = "LINE"

    if colonnes is not None:
        with colonnes.paragraph(line_height=interligne, **options) as paragraphe:
            remplir(paragraphe)
        return
    with pdf.text_columns(line_height=interligne) as bloc_texte:
        with bloc_texte.paragraph(**options) as paragraphe:
            remplir(paragraphe)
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
