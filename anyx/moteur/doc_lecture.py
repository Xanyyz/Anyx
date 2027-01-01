"""Lire un document (TXT, HTML, DOCX, ODT) vers le modèle simple de doc_modele."""

import base64
import binascii
import io
import logging
import re
import warnings
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

from PIL import Image as ImagePil
from PIL import UnidentifiedImageError

from ..modeles import LIMITE_PIXELS, ErreurConversion
from .doc_docx import symbole_lisible
from .doc_modele import (
    Bloc,
    Code,
    Image,
    Ligne,
    Morceau,
    Page,
    Paragraphe,
    Puce,
    Tableau,
    Titre,
    nettoyer,
)

journal = logging.getLogger(__name__)

TAILLE_MAX_IMAGE = 30 * 1024 * 1024


# --- Images ------------------------------------------------------------------------


def image_verifiee(donnees: bytes) -> Image | None:
    """Ouvre une image avec Pillow et la ramène en PNG ou JPEG. None si elle est illisible."""
    if not donnees or len(donnees) > TAILLE_MAX_IMAGE:
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ImagePil.DecompressionBombWarning)
            with ImagePil.open(io.BytesIO(donnees)) as image:
                if image.width * image.height > LIMITE_PIXELS:
                    return None
                if image.format == "JPEG" and image.mode in ("RGB", "L"):
                    return Image(donnees, image.width, image.height)
                sortie = io.BytesIO()
                image.convert("RGBA").save(sortie, "PNG")
                return Image(sortie.getvalue(), image.width, image.height)
    except (UnidentifiedImageError, OSError, ValueError, ImagePil.DecompressionBombError):
        return None


def _image_depuis_src(src: str, dossier: Path | None) -> Image | None:
    """data:… ou fichier local. Une adresse Internet n'est jamais chargée."""
    src = src.strip()
    if src.lower().startswith("data:"):
        entete, _, contenu = src.partition(",")
        if ";base64" not in entete.lower():
            return None
        try:
            return image_verifiee(base64.b64decode(contenu, validate=False))
        except (binascii.Error, ValueError):
            return None
    adresse = urlparse(src)
    if adresse.scheme.lower() in ("http", "https", "ftp") or src.startswith("//"):
        return None  # vie privée : rien n'est téléchargé
    if dossier is None:
        return None
    chemin = Path(unquote(adresse.path.lstrip("/"))) if adresse.scheme == "file" else Path(
        unquote(src))
    if not chemin.is_absolute():
        chemin = dossier / chemin
    try:
        if chemin.is_file() and chemin.stat().st_size <= TAILLE_MAX_IMAGE:
            return image_verifiee(chemin.read_bytes())
    except OSError:
        return None
    return None


# --- TXT ---------------------------------------------------------------------------


def decoder_texte(donnees: bytes) -> str:
    for encodage in ("utf-8-sig", "cp1252"):
        try:
            return donnees.decode(encodage)
        except UnicodeDecodeError:
            continue
    return donnees.decode("latin-1")


def lire_txt(chemin: Path) -> list[Bloc]:
    texte = decoder_texte(chemin.read_bytes()).replace("\r\n", "\n").replace("\r", "\n")
    blocs: list[Bloc] = []
    for paragraphe in re.split(r"\n\s*\n", texte):
        if paragraphe.strip():
            blocs.append(Paragraphe([Morceau(paragraphe.strip("\n"))]))
    return blocs


# --- HTML --------------------------------------------------------------------------

_IGNORES = {"script", "style", "head", "title", "noscript", "template", "svg", "object",
            "iframe", "button", "select", "textarea", "math"}
_BLOCS = {"p", "div", "section", "article", "header", "footer", "main", "aside", "blockquote",
          "figure", "figcaption", "address", "center", "dd", "dt", "dl", "form", "nav", "hr"}
_STYLES = {"b": (1, 0, 0), "strong": (1, 0, 0), "i": (0, 1, 0), "em": (0, 1, 0),
           "cite": (0, 1, 0), "var": (0, 1, 0), "u": (0, 0, 1), "ins": (0, 0, 1),
           "th": (1, 0, 0)}
_VIDES = {"br", "img", "hr", "meta", "link", "input", "wbr", "col", "area", "base", "source"}


def _style_css(style: str) -> tuple[int, int, int]:
    style = style.lower()
    gras = bool(re.search(r"font-weight\s*:\s*(bold|bolder|[6-9]00)", style))
    italique = bool(re.search(r"font-style\s*:\s*(italic|oblique)", style))
    souligne = "underline" in style
    return int(gras), int(italique), int(souligne)


_COULEURS_NOMMEES = {"red": "FF0000", "blue": "0000FF", "green": "008000", "navy": "000080",
                     "purple": "800080", "orange": "FFA500", "gray": "808080", "grey": "808080",
                     "maroon": "800000", "teal": "008080", "olive": "808000", "black": None}
_TAILLES_FONT = {"1": 7.5, "2": 10, "3": 12, "4": 13.5, "5": 18, "6": 24, "7": 36}
_ALIGNEMENTS_HTML = {"center": "centre", "right": "droite", "end": "droite",
                     "justify": "justifie"}


def _couleur_css(valeur: str) -> str | None:
    valeur = valeur.strip().lower()
    if re.fullmatch(r"#[0-9a-f]{6}", valeur):
        return valeur[1:].upper() if valeur != "#000000" else None
    if re.fullmatch(r"#[0-9a-f]{3}", valeur):
        return "".join(c * 2 for c in valeur[1:]).upper() if valeur != "#000" else None
    trouve = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)[^)]*\)", valeur)
    if trouve:
        code = "".join(f"{min(255, int(n)):02X}" for n in trouve.groups())
        return code if code != "000000" else None
    return _COULEURS_NOMMEES.get(valeur)


def _apparence_css(style: str) -> dict:
    """Police, taille et couleur d'un attribut style. Seules les valeurs présentes."""
    resultat: dict = {}
    for declaration in style.split(";"):
        nom, _, valeur = declaration.partition(":")
        nom, valeur = nom.strip().lower(), valeur.strip()
        if nom == "color":
            if (couleur := _couleur_css(valeur)) is not None or valeur.lower() == "black":
                resultat["couleur"] = couleur
        elif nom == "font-family":
            premiere = valeur.split(",")[0].strip().strip("'\"")
            if premiere and premiere.lower() not in ("serif", "sans-serif", "monospace",
                                                     "inherit", "initial"):
                resultat["police"] = premiere
        elif nom == "font-size":
            trouve = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(pt|px)", valeur.lower())
            if trouve:
                nombre = float(trouve.group(1))
                resultat["taille"] = nombre if trouve.group(2) == "pt" else round(nombre * 0.75, 1)
    return resultat


def _alignement_html(attrs: dict) -> str | None:
    trouve = re.search(r"text-align\s*:\s*([a-z]+)", attrs.get("style", "").lower())
    valeur = trouve.group(1) if trouve else attrs.get("align", "").lower()
    return _ALIGNEMENTS_HTML.get(valeur)


class _LecteurHtml(HTMLParser):
    def __init__(self, dossier: Path | None):
        super().__init__(convert_charrefs=True)
        self.dossier = dossier
        self.blocs: list[Bloc] = []
        self.courant: Ligne = []
        self.pile: list[tuple[str, tuple[int, int, int]]] = []
        self.effets = [0, 0, 0]  # gras, italique, souligné
        self.apparences: list[tuple[str, dict]] = []  # police, taille, couleur des balises
        self.alignements: list[tuple[str, str | None]] = []
        self.ignore = 0
        self.titre: int | None = None
        self.listes: list[dict] = []
        self.puce: tuple[int, int | None] | None = None
        self.tableau: Tableau | None = None
        self.ligne: list[Ligne] | None = None
        self.cellule: Ligne | None = None
        self.pre = 0
        self.texte_pre: list[str] = []

    # Mise en forme
    def _pousser(self, balise: str, effets: tuple[int, int, int]) -> None:
        self.pile.append((balise, effets))
        self.effets = [a + b for a, b in zip(self.effets, effets, strict=True)]

    def _retirer(self, balise: str) -> None:
        for index in range(len(self.pile) - 1, -1, -1):
            if self.pile[index][0] == balise:
                for _, effets in self.pile[index:]:
                    self.effets = [a - b for a, b in zip(self.effets, effets, strict=True)]
                del self.pile[index:]
                return

    def _ajouter(self, texte: str) -> None:
        cible = self.cellule if self.cellule is not None else self.courant
        gras, italique, souligne = (e > 0 for e in self.effets)
        apparence: dict = {}
        for _balise, valeurs in self.apparences:
            apparence.update(valeurs)
        cible.append(Morceau(texte, gras, italique, souligne, apparence.get("police"),
                             apparence.get("taille"), apparence.get("couleur")))

    def _alignement(self) -> str | None:
        return self.alignements[-1][1] if self.alignements else None

    def _fermer(self) -> None:
        if self.cellule is not None:
            if self.cellule and not self.cellule[-1].texte.endswith("\n"):
                self._ajouter("\n")
            return
        morceaux = nettoyer(self.courant)
        self.courant = []
        while morceaux and morceaux[-1].texte.strip("\n ") == "":
            morceaux.pop()
        if not morceaux or not "".join(m.texte for m in morceaux).strip():
            return
        morceaux[0].texte = morceaux[0].texte.lstrip("\n ")
        morceaux[-1].texte = morceaux[-1].texte.rstrip("\n ")
        alignement = self._alignement()
        if self.titre is not None:
            self.blocs.append(Titre(self.titre, morceaux, alignement))
        elif self.puce is not None:
            niveau, numero = self.puce
            self.blocs.append(Puce(morceaux, niveau, numero, alignement=alignement))
        else:
            self.blocs.append(Paragraphe(morceaux, alignement))

    # Balises
    def handle_starttag(self, balise: str, attributs: list) -> None:
        attrs = {k: v or "" for k, v in attributs}
        if self.ignore or balise in _IGNORES:
            if balise not in _VIDES:
                self.ignore += 1
            return
        if balise in _STYLES:
            self._pousser(balise, _STYLES[balise])
        elif balise == "span" or (balise not in _VIDES and "style" in attrs):
            self._pousser(balise, _style_css(attrs.get("style", "")))
        if balise not in _VIDES:
            apparence = _apparence_css(attrs.get("style", ""))
            if balise == "font":
                if attrs.get("color"):
                    apparence["couleur"] = _couleur_css(attrs["color"])
                if attrs.get("face"):
                    apparence["police"] = attrs["face"].split(",")[0].strip()
                if attrs.get("size") in _TAILLES_FONT:
                    apparence["taille"] = _TAILLES_FONT[attrs["size"]]
            if apparence:
                self.apparences.append((balise, apparence))
        alignement = "centre" if balise == "center" else _alignement_html(attrs)
        if alignement and (balise in _BLOCS or balise == "li" or re.fullmatch(r"h[1-6]", balise)):
            self._fermer()  # le texte d'avant garde son propre alignement
            self.alignements.append((balise, alignement))
        if balise == "br":
            self._ajouter("\n")
        elif balise in _BLOCS:
            self._fermer()
        elif re.fullmatch(r"h[1-6]", balise):
            self._fermer()
            self.titre = int(balise[1])
        elif balise in ("ul", "ol"):
            self._fermer()
            debut = attrs.get("start", "1")
            self.listes.append({"ordonnee": balise == "ol",
                                "numero": int(debut) if debut.isdigit() else 1})
        elif balise == "li":
            self._ouvrir_puce()
        elif balise == "table" and self.tableau is None:
            self._fermer()
            self.tableau = Tableau()
        elif balise == "tr" and self.tableau is not None:
            self.ligne = []
        elif balise in ("td", "th") and self.ligne is not None:
            self.cellule = []
        elif balise == "pre":
            self._fermer()
            self.pre += 1
        elif balise == "img" and self.cellule is None:
            image = _image_depuis_src(attrs.get("src", ""), self.dossier)
            if image:
                self._fermer()
                self.blocs.append(image)

    def _ouvrir_puce(self) -> None:
        self._fermer()
        if not self.listes:
            self.listes.append({"ordonnee": False, "numero": 1})
        liste = self.listes[-1]
        numero = liste["numero"] if liste["ordonnee"] else None
        if liste["ordonnee"]:
            liste["numero"] += 1
        self.puce = (len(self.listes) - 1, numero)

    def handle_endtag(self, balise: str) -> None:
        if self.ignore:
            if balise in _IGNORES or balise not in _VIDES:
                self.ignore -= 1
            return
        if balise in _BLOCS or re.fullmatch(r"h[1-6]", balise):
            self._fermer()
            if balise.startswith("h") and len(balise) == 2:
                self.titre = None
        elif balise == "li":
            self._fermer()
            self.puce = None
        elif balise in ("ul", "ol"):
            self._fermer()
            if self.listes:
                self.listes.pop()
            self.puce = (len(self.listes) - 1, None) if self.listes else None
        elif balise in ("td", "th") and self.cellule is not None and self.ligne is not None:
            self.ligne.append(nettoyer(self.cellule))
            self.cellule = None
        elif balise == "tr" and self.ligne is not None and self.tableau is not None:
            if any(self.ligne):
                self.tableau.lignes.append(self.ligne)
            self.ligne = None
        elif balise == "table" and self.tableau is not None:
            if self.tableau.lignes:
                self.blocs.append(self.tableau)
            self.tableau = None
        elif balise == "pre" and self.pre:
            self.pre -= 1
            texte = "".join(self.texte_pre).strip("\n")
            self.texte_pre = []
            if texte.strip():
                self.blocs.append(Code(texte))
        if balise in _STYLES or balise == "span" or any(b == balise for b, _ in self.pile):
            self._retirer(balise)
        for pile in (self.apparences, self.alignements):
            for index in range(len(pile) - 1, -1, -1):
                if pile[index][0] == balise:
                    del pile[index:]
                    break

    def handle_data(self, donnees: str) -> None:
        if self.ignore:
            return
        if self.pre:
            self.texte_pre.append(donnees)
            return
        texte = re.sub(r"\s+", " ", donnees)
        if texte:
            self._ajouter(texte)

    def terminer(self) -> list[Bloc]:
        self.close()
        self._fermer()
        if self.tableau is not None and self.tableau.lignes:
            self.blocs.append(self.tableau)
        return self.blocs


def lire_html_texte(html: str, dossier: Path | None = None) -> list[Bloc]:
    lecteur = _LecteurHtml(dossier)
    lecteur.feed(html)
    return lecteur.terminer()


def lire_html(chemin: Path) -> list[Bloc]:
    return lire_html_texte(decoder_texte(chemin.read_bytes()), chemin.parent)


# --- DOCX, lu directement (doc_docx) -------------------------------------------------


def lire_docx(chemin: Path) -> list[Bloc]:
    return lire_docx_avec_page(chemin)[0]


def lire_docx_avec_page(chemin: Path) -> tuple[list[Bloc], Page | None]:
    from . import doc_docx

    try:
        return doc_docx.lire_avec_page(chemin, image_verifiee)
    except (zipfile.BadZipFile, KeyError, ValueError) as erreur:
        raise ErreurConversion("abime") from erreur


# --- ODT, avec odfpy ---------------------------------------------------------------


def lire_odt(chemin: Path) -> list[Bloc]:
    from odf import opendocument  # chargé seulement quand un ODT est converti

    try:
        document = opendocument.load(str(chemin))
        archive = zipfile.ZipFile(chemin)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as erreur:
        raise ErreurConversion("abime") from erreur
    with archive:
        lecteur = _LecteurOdt(document, archive)
        for enfant in document.text.childNodes:
            lecteur.bloc(enfant)
        return lecteur.blocs


_ALIGNEMENTS_ODT = {"center": "centre", "end": "droite", "right": "droite",
                    "justify": "justifie"}


class _LecteurOdt:
    def __init__(self, document, archive: zipfile.ZipFile):
        from odf.namespaces import DRAWNS, FONS, STYLENS, SVGNS, TABLENS, TEXTNS, XLINKNS

        self.ns = {"text": TEXTNS, "table": TABLENS, "draw": DRAWNS, "style": STYLENS,
                   "fo": FONS, "xlink": XLINKNS, "svg": SVGNS}
        self.archive = archive
        self.blocs: list[Bloc] = []
        self.polices = self._polices(document)
        self.defaut: dict = {}
        self.styles = self._styles(document)
        self.listes_numerotees, self.symboles = self._listes(document)

    def _nom(self, noeud) -> tuple[str, str] | None:
        return getattr(noeud, "qname", None)

    def _attr(self, noeud, espace: str, nom: str) -> str | None:
        try:
            return noeud.getAttrNS(self.ns[espace], nom)
        except (AttributeError, KeyError, ValueError):
            return None

    def _polices(self, document) -> dict[str, str]:
        """style:font-face : le nom interne d'une police -> son vrai nom de famille."""
        polices = {}
        for police in getattr(document.fontfacedecls, "childNodes", []):
            nom = self._attr(police, "style", "name")
            famille = (self._attr(police, "svg", "font-family") or nom or "").strip("'\" ")
            if nom and famille:
                polices[nom] = famille
        return polices

    def _texte(self, proprietes) -> dict:
        """Les réglages d'un <style:text-properties>, sans l'héritage."""
        resultat: dict = {}
        poids = self._attr(proprietes, "fo", "font-weight")
        if poids:
            resultat["gras"] = poids == "bold" or (poids[:1] in "6789" and poids.isdigit())
        style = self._attr(proprietes, "fo", "font-style")
        if style:
            resultat["italique"] = style in ("italic", "oblique")
        souligne = self._attr(proprietes, "style", "text-underline-style")
        if souligne:
            resultat["souligne"] = souligne != "none"
        police = self._attr(proprietes, "style", "font-name")
        famille = self.polices.get(police or "") or self._attr(proprietes, "fo", "font-family")
        if famille:
            resultat["police"] = famille.strip("'\" ")
        taille = self._attr(proprietes, "fo", "font-size") or ""
        if re.fullmatch(r"\d+(\.\d+)?pt", taille):
            resultat["taille"] = float(taille[:-2])
        couleur = self._attr(proprietes, "fo", "color") or ""
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", couleur):
            resultat["couleur"] = couleur[1:].upper() if couleur != "#000000" else None
        return resultat

    def _styles(self, document) -> dict[str, dict]:
        bruts: dict[str, dict] = {}
        for conteneur in (document.styles, document.automaticstyles):
            for style in conteneur.childNodes:
                nom = self._nom(style)
                if nom not in ((self.ns["style"], "style"), (self.ns["style"], "default-style")):
                    continue
                texte, alignement = {}, None
                for propriete in style.childNodes:
                    if self._nom(propriete) == (self.ns["style"], "text-properties"):
                        texte = self._texte(propriete)
                    elif self._nom(propriete) == (self.ns["style"], "paragraph-properties"):
                        alignement = _ALIGNEMENTS_ODT.get(
                            self._attr(propriete, "fo", "text-align") or "")
                if nom[1] == "default-style":
                    if self._attr(style, "style", "family") == "paragraph":
                        self.defaut = texte
                    continue
                bruts[self._attr(style, "style", "name") or ""] = {
                    "parent": self._attr(style, "style", "parent-style-name"),
                    "texte": texte, "alignement": alignement}
        resolus: dict[str, dict] = {}
        for nom in bruts:
            chaine, courant, vus = [], nom, set()
            while courant and courant in bruts and courant not in vus:
                vus.add(courant)
                chaine.append(bruts[courant])
                courant = bruts[courant]["parent"]
            texte: dict = {}
            alignement = None
            for etape in reversed(chaine):  # du parent le plus lointain au style lui-même
                texte.update(etape["texte"])
                alignement = etape["alignement"] or alignement
            resolus[nom] = {"texte": texte, "alignement": alignement}
        return resolus

    def _listes(self, document) -> tuple[set[str], dict[str, dict[int, str]]]:
        """Les listes numérotées, et le caractère de chaque niveau des listes à puces."""
        numerotees: set[str] = set()
        symboles: dict[str, dict[int, str]] = {}
        for conteneur in (document.styles, document.automaticstyles):
            for style in conteneur.childNodes:
                if self._nom(style) != (self.ns["text"], "list-style"):
                    continue
                nom = self._attr(style, "style", "name") or ""
                niveaux = [e for e in style.childNodes if self._nom(e)]
                if niveaux and self._nom(niveaux[0])[1] == "list-level-style-number":
                    numerotees.add(nom)
                for niveau in niveaux:
                    caractere = self._attr(niveau, "text", "bullet-char")
                    rang = self._attr(niveau, "text", "level") or "1"
                    if caractere and rang.isdigit():
                        symboles.setdefault(nom, {})[int(rang) - 1] = caractere
        return numerotees, symboles

    def _effets(self, noeud, herites: dict) -> dict:
        propres = self.styles.get(self._attr(noeud, "text", "style-name") or "", {})
        return {**herites, **propres.get("texte", {})}

    def _alignement(self, noeud) -> str | None:
        style = self.styles.get(self._attr(noeud, "text", "style-name") or "", {})
        return style.get("alignement")

    @staticmethod
    def _morceau(texte: str, effets: dict) -> Morceau:
        return Morceau(texte, bool(effets.get("gras")), bool(effets.get("italique")),
                       bool(effets.get("souligne")), effets.get("police"), effets.get("taille"),
                       effets.get("couleur"))

    def morceaux(self, noeud, effets: dict | None = None, images: list | None = None) -> Ligne:
        effets = effets if effets is not None else {}
        resultat: Ligne = []
        for enfant in noeud.childNodes:
            if enfant.nodeType == enfant.TEXT_NODE:
                resultat.append(self._morceau(str(enfant.data), effets))
                continue
            nom = self._nom(enfant)
            if nom == (self.ns["text"], "span"):
                resultat += self.morceaux(enfant, self._effets(enfant, effets), images)
            elif nom == (self.ns["text"], "s"):
                nombre = self._attr(enfant, "text", "c") or "1"
                espaces = " " * int(nombre) if nombre.isdigit() else " "
                resultat.append(self._morceau(espaces, effets))
            elif nom == (self.ns["text"], "tab"):
                resultat.append(self._morceau("\t", effets))
            elif nom == (self.ns["text"], "line-break"):
                resultat.append(self._morceau("\n", effets))
            elif nom == (self.ns["draw"], "frame") and images is not None:
                images += self._images(enfant)
            elif nom and nom[1] not in ("note", "annotation", "bookmark", "soft-page-break"):
                resultat += self.morceaux(enfant, effets, images)
        return resultat

    def _images(self, cadre) -> list[Image]:
        trouvees = []
        for enfant in cadre.childNodes:
            if self._nom(enfant) == (self.ns["draw"], "image"):
                lien = self._attr(enfant, "xlink", "href") or ""
                try:
                    image = image_verifiee(self.archive.read(lien))
                except (KeyError, OSError):
                    image = None
                if image:
                    trouvees.append(image)
        return trouvees

    def bloc(self, noeud, niveau_liste: int = -1, numerotee: bool = False,
             compteur: list[int] | None = None, liste: str = "") -> None:
        nom = self._nom(noeud)
        if not nom:
            return
        if nom in ((self.ns["text"], "p"), (self.ns["text"], "h")):
            self._paragraphe(noeud, nom[1] == "h", niveau_liste, numerotee, compteur, liste)
        elif nom == (self.ns["text"], "list"):
            style = self._attr(noeud, "text", "style-name") or ""
            numerote = style in self.listes_numerotees if style else numerotee
            compte = [1]
            for element in noeud.childNodes:
                for enfant in getattr(element, "childNodes", []):
                    self.bloc(enfant, niveau_liste + 1, numerote, compte, style or liste)
                if self._nom(element) == (self.ns["text"], "list-item"):
                    compte[0] += 1
        elif nom == (self.ns["table"], "table"):
            self._tableau(noeud)
        elif nom[1] in ("section", "table-of-content", "index-body"):
            for enfant in noeud.childNodes:
                self.bloc(enfant, niveau_liste, numerotee, compteur, liste)

    def _paragraphe(self, noeud, titre: bool, niveau_liste: int, numerotee: bool,
                    compteur: list[int] | None, liste: str = "") -> None:
        images: list[Image] = []
        morceaux = nettoyer(self.morceaux(noeud, self._effets(noeud, dict(self.defaut)), images))
        if morceaux:
            alignement = self._alignement(noeud)
            if titre:
                niveau = self._attr(noeud, "text", "outline-level") or "1"
                niveau_titre = min(6, int(niveau)) if niveau.isdigit() else 1
                self.blocs.append(Titre(niveau_titre, morceaux, alignement))
            elif niveau_liste >= 0:
                numero = compteur[0] if numerotee and compteur else None
                symbole = None
                if numero is None:
                    caractere = self.symboles.get(liste, {}).get(niveau_liste)
                    symbole = symbole_lisible(caractere) if caractere else None
                self.blocs.append(Puce(morceaux, niveau_liste, numero, symbole, alignement))
            else:
                self.blocs.append(Paragraphe(morceaux, alignement))
        self.blocs += images

    def _tableau(self, noeud) -> None:
        tableau = Tableau()
        for ligne in self._lignes(noeud):
            cellules = []
            for cellule in ligne.childNodes:
                if self._nom(cellule) == (self.ns["table"], "table-cell"):
                    morceaux: Ligne = []
                    for paragraphe in cellule.childNodes:
                        if morceaux:
                            morceaux.append(Morceau("\n"))
                        morceaux += self.morceaux(
                            paragraphe, self._effets(paragraphe, dict(self.defaut)))
                    cellules.append(nettoyer(morceaux))
            if any(cellules):
                tableau.lignes.append(cellules)
        if tableau.lignes:
            self.blocs.append(tableau)

    def _lignes(self, noeud):
        for enfant in noeud.childNodes:
            nom = self._nom(enfant)
            if nom == (self.ns["table"], "table-row"):
                yield enfant
            elif nom and nom[1] in ("table-header-rows", "table-rows", "table-row-group"):
                yield from self._lignes(enfant)
