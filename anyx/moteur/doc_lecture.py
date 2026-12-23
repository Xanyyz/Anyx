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


class _LecteurHtml(HTMLParser):
    def __init__(self, dossier: Path | None):
        super().__init__(convert_charrefs=True)
        self.dossier = dossier
        self.blocs: list[Bloc] = []
        self.courant: Ligne = []
        self.pile: list[tuple[str, tuple[int, int, int]]] = []
        self.effets = [0, 0, 0]  # gras, italique, souligné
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
        cible.append(Morceau(texte, gras, italique, souligne))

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
        if self.titre is not None:
            self.blocs.append(Titre(self.titre, morceaux))
        elif self.puce is not None:
            niveau, numero = self.puce
            self.blocs.append(Puce(morceaux, niveau, numero))
        else:
            self.blocs.append(Paragraphe(morceaux))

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


# --- DOCX, avec mammoth ------------------------------------------------------------


def lire_docx(chemin: Path) -> list[Bloc]:
    import mammoth  # chargé seulement quand un DOCX est converti

    try:
        with chemin.open("rb") as fichier:
            resultat = mammoth.convert_to_html(fichier, style_map="u => u")
    except (zipfile.BadZipFile, KeyError, ValueError) as erreur:
        raise ErreurConversion("abime") from erreur
    for message in resultat.messages[:20]:
        journal.info("mammoth (%s) : %s", chemin.name, message.message)
    return lire_html_texte(resultat.value)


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


class _LecteurOdt:
    def __init__(self, document, archive: zipfile.ZipFile):
        from odf.namespaces import DRAWNS, FONS, STYLENS, TABLENS, TEXTNS, XLINKNS

        self.ns = {"text": TEXTNS, "table": TABLENS, "draw": DRAWNS, "style": STYLENS,
                   "fo": FONS, "xlink": XLINKNS}
        self.archive = archive
        self.blocs: list[Bloc] = []
        self.styles = self._styles(document)
        self.listes_numerotees = self._listes_numerotees(document)

    def _nom(self, noeud) -> tuple[str, str] | None:
        return getattr(noeud, "qname", None)

    def _attr(self, noeud, espace: str, nom: str) -> str | None:
        try:
            return noeud.getAttrNS(self.ns[espace], nom)
        except (AttributeError, KeyError, ValueError):
            return None

    def _styles(self, document) -> dict[str, tuple[int, int, int]]:
        bruts: dict[str, tuple[str | None, tuple[int, int, int]]] = {}
        for conteneur in (document.styles, document.automaticstyles):
            for style in conteneur.childNodes:
                if self._nom(style) != (self.ns["style"], "style"):
                    continue
                effets = [0, 0, 0]
                for propriete in style.childNodes:
                    if self._nom(propriete) == (self.ns["style"], "text-properties"):
                        poids = self._attr(propriete, "fo", "font-weight") or ""
                        effets[0] = int(poids == "bold" or poids[:1] in "6789" and poids != "")
                        effets[1] = int(self._attr(propriete, "fo", "font-style") == "italic")
                        soul = self._attr(propriete, "style", "text-underline-style")
                        effets[2] = int(bool(soul) and soul != "none")
                bruts[self._attr(style, "style", "name") or ""] = (
                    self._attr(style, "style", "parent-style-name"), tuple(effets))
        resolus: dict[str, tuple[int, int, int]] = {}
        for nom in bruts:
            effets, parent, vus = list(bruts[nom][1]), bruts[nom][0], {nom}
            while parent and parent in bruts and parent not in vus:
                vus.add(parent)
                effets = [a or b for a, b in zip(effets, bruts[parent][1], strict=True)]
                parent = bruts[parent][0]
            resolus[nom] = tuple(effets)  # type: ignore[assignment]
        return resolus

    def _listes_numerotees(self, document) -> set[str]:
        noms = set()
        for conteneur in (document.styles, document.automaticstyles):
            for style in conteneur.childNodes:
                if self._nom(style) == (self.ns["text"], "list-style"):
                    premier = next((e for e in style.childNodes if self._nom(e)), None)
                    if premier is not None and self._nom(premier)[1] == "list-level-style-number":
                        noms.add(self._attr(style, "style", "name") or "")
        return noms

    def _effets(self, noeud, herites: tuple[int, int, int]) -> tuple[int, int, int]:
        propres = self.styles.get(self._attr(noeud, "text", "style-name") or "", (0, 0, 0))
        return tuple(a or b for a, b in zip(herites, propres, strict=True))  # type: ignore

    def morceaux(self, noeud, effets=(0, 0, 0), images: list | None = None) -> Ligne:
        resultat: Ligne = []
        for enfant in noeud.childNodes:
            if enfant.nodeType == enfant.TEXT_NODE:
                resultat.append(Morceau(str(enfant.data), *(bool(e) for e in effets)))
                continue
            nom = self._nom(enfant)
            if nom == (self.ns["text"], "span"):
                resultat += self.morceaux(enfant, self._effets(enfant, effets), images)
            elif nom == (self.ns["text"], "s"):
                nombre = self._attr(enfant, "text", "c") or "1"
                resultat.append(Morceau(" " * int(nombre) if nombre.isdigit() else " "))
            elif nom == (self.ns["text"], "tab"):
                resultat.append(Morceau("\t"))
            elif nom == (self.ns["text"], "line-break"):
                resultat.append(Morceau("\n"))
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
             compteur: list[int] | None = None) -> None:
        nom = self._nom(noeud)
        if not nom:
            return
        if nom in ((self.ns["text"], "p"), (self.ns["text"], "h")):
            self._paragraphe(noeud, nom[1] == "h", niveau_liste, numerotee, compteur)
        elif nom == (self.ns["text"], "list"):
            style = self._attr(noeud, "text", "style-name") or ""
            numerote = style in self.listes_numerotees if style else numerotee
            compte = [1]
            for element in noeud.childNodes:
                for enfant in getattr(element, "childNodes", []):
                    self.bloc(enfant, niveau_liste + 1, numerote, compte)
                if self._nom(element) == (self.ns["text"], "list-item"):
                    compte[0] += 1
        elif nom == (self.ns["table"], "table"):
            self._tableau(noeud)
        elif nom[1] in ("section", "table-of-content", "index-body"):
            for enfant in noeud.childNodes:
                self.bloc(enfant, niveau_liste, numerotee, compteur)

    def _paragraphe(self, noeud, titre: bool, niveau_liste: int, numerotee: bool,
                    compteur: list[int] | None) -> None:
        images: list[Image] = []
        morceaux = nettoyer(self.morceaux(noeud, self._effets(noeud, (0, 0, 0)), images))
        if morceaux:
            if titre:
                niveau = self._attr(noeud, "text", "outline-level") or "1"
                self.blocs.append(Titre(min(6, int(niveau)) if niveau.isdigit() else 1, morceaux))
            elif niveau_liste >= 0:
                numero = compteur[0] if numerotee and compteur else None
                self.blocs.append(Puce(morceaux, niveau_liste, numero))
            else:
                self.blocs.append(Paragraphe(morceaux))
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
                        morceaux += self.morceaux(paragraphe, self._effets(paragraphe, (0, 0, 0)))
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
