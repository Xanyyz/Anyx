"""Lire un ODT (LibreOffice, OpenOffice) en gardant ce que LibreOffice montre.

Comme pour un DOCX : polices, tailles, couleurs, gras, italique, souligné, exposants et
indices, alignements, symboles et retraits des listes, espacements, taquets de tabulation,
format de page et marges, colonnes, en-tête et pied de page (avec les numéros de page),
sauts de page, changements de format de page, notes, liens, tableaux (largeurs, bordures,
fonds, cellules fusionnées) et taille des images. Les styles suivent leur héritage :
style par défaut, puis parents, puis le style lui-même.
"""

import re
import zipfile

from .doc_docx import symbole_lisible
from .doc_modele import (
    CHAMP_PAGE,
    CHAMP_PAGES,
    Bloc,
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
    nettoyer,
)

_ALIGNEMENTS = {"center": "centre", "end": "droite", "right": "droite", "justify": "justifie"}
_TAQUETS = {"left": "gauche", "center": "centre", "right": "droite", "char": "decimal"}
_UNITES = {"cm": 72 / 2.54, "mm": 72 / 25.4, "in": 72.0, "pt": 1.0, "pc": 12.0, "px": 0.75}
_LIENS_SURS = ("http://", "https://", "mailto:")


def points(valeur: str | None) -> float | None:
    """« 0.5cm », « 12pt »… en points."""
    trouve = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(cm|mm|in|pt|pc|px)\s*", valeur or "")
    if not trouve:
        return None
    return float(trouve.group(1)) * _UNITES[trouve.group(2)]


def _mm(valeur: str | None) -> float | None:
    mesure = points(valeur)
    return mesure * 25.4 / 72 if mesure is not None else None


def lire(document, archive: zipfile.ZipFile, image_verifiee) -> tuple[list[Bloc], Page | None]:
    lecteur = LecteurOdt(document, archive, image_verifiee)
    for enfant in document.text.childNodes:
        lecteur.bloc(enfant)
    lecteur.terminer()
    while lecteur.blocs and isinstance(lecteur.blocs[-1], SautDePage):
        lecteur.blocs.pop()
    return lecteur.blocs, lecteur.page(lecteur.premier_maitre)


class LecteurOdt:
    def __init__(self, document, archive: zipfile.ZipFile, image_verifiee):
        from odf.namespaces import (
            DRAWNS,
            FONS,
            OFFICENS,
            STYLENS,
            SVGNS,
            TABLENS,
            TEXTNS,
            XLINKNS,
        )

        self.ns = {"text": TEXTNS, "table": TABLENS, "draw": DRAWNS, "style": STYLENS,
                   "fo": FONS, "xlink": XLINKNS, "svg": SVGNS, "office": OFFICENS}
        self.document = document
        self.archive = archive
        self.image_verifiee = image_verifiee
        self.blocs: list[Bloc] = []
        self.polices = self._polices(document)
        self.defaut: dict = {}
        self.defaut_espace: dict = {}
        self.styles = self._styles(document)
        self.listes_numerotees, self.symboles, self.retraits = self._listes(document)
        self.cumul = not self._reglage_vrai("ParaSpaceMax")
        self.maitres = {self._attr(m, "style", "name") or "": m
                        for m in document.masterstyles.childNodes if self._nom(m)}
        self.premier_maitre: str | None = None
        self.dans_zone = False
        self.vides_en_attente: list = []
        self.notes_en_attente: list[Note] = []
        self.notes_fin: list[Note] = []

    # --- Petits outils ----------------------------------------------------------------
    def _nom(self, noeud) -> tuple[str, str] | None:
        return getattr(noeud, "qname", None)

    def _est(self, noeud, espace: str, nom: str) -> bool:
        return self._nom(noeud) == (self.ns[espace], nom)

    def _attr(self, noeud, espace: str, nom: str) -> str | None:
        try:
            return noeud.getAttrNS(self.ns[espace], nom)
        except (AttributeError, KeyError, ValueError):
            return None

    def _enfants(self, noeud, espace: str, nom: str) -> list:
        return [e for e in getattr(noeud, "childNodes", []) if self._est(e, espace, nom)]

    def _reglage_vrai(self, nom: str) -> bool:
        """Un réglage de settings.xml : LibreOffice y note par exemple comment il espace."""
        try:
            reglages = self.archive.read("settings.xml")
        except (KeyError, OSError):
            return False
        motif = rb'config:name="' + nom.encode() + rb'"[^>]*>true<'
        return re.search(motif, reglages) is not None

    # --- Styles -----------------------------------------------------------------------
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
        taille = points(self._attr(proprietes, "fo", "font-size"))
        if taille:
            resultat["taille"] = round(taille, 2)
        couleur = self._attr(proprietes, "fo", "color") or ""
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", couleur):
            resultat["couleur"] = couleur[1:].upper() if couleur != "#000000" else None
        position = (self._attr(proprietes, "style", "text-position") or "").split()
        if position:
            premier = position[0]
            if premier == "super" or (premier.endswith("%") and premier[:-1].lstrip("-")
                                      .replace(".", "").isdigit() and float(premier[:-1]) > 0):
                resultat["position"] = "exposant"
            elif premier == "sub" or premier.startswith("-"):
                resultat["position"] = "indice"
            else:
                resultat["position"] = None
        return resultat

    def _espace(self, proprietes) -> dict:
        """Espacements, retraits, interligne et taquets d'un <style:paragraph-properties>."""
        resultat: dict = {}
        for cle, nom in (("avant", "margin-top"), ("apres", "margin-bottom"),
                         ("gauche", "margin-left"), ("premiere_ligne", "text-indent")):
            valeur = points(self._attr(proprietes, "fo", nom))
            if valeur is not None:
                resultat[cle] = max(0.0, valeur) if cle in ("avant", "apres") else valeur
        if "premiere_ligne" in resultat:
            resultat["suspendu"] = max(0.0, -resultat["premiere_ligne"])
        ligne = self._attr(proprietes, "fo", "line-height") or ""
        if ligne.endswith("%") and ligne[:-1].replace(".", "").isdigit():
            resultat["interligne"], resultat["interligne_pt"] = float(ligne[:-1]) / 100, None
        elif (fixe := points(ligne) or points(
                self._attr(proprietes, "style", "line-height-at-least"))) is not None:
            resultat["interligne_pt"] = fixe
        contextuel = self._attr(proprietes, "style", "contextual-spacing")
        if contextuel:
            resultat["contextuel"] = contextuel == "true"
        for liste in self._enfants(proprietes, "style", "tab-stops"):
            taquets = []
            for taquet in self._enfants(liste, "style", "tab-stop"):
                position = points(self._attr(taquet, "style", "position"))
                genre = _TAQUETS.get(self._attr(taquet, "style", "type") or "left", "gauche")
                suite = (self._attr(taquet, "style", "leader-text") or "").strip()[:1]
                if self._attr(taquet, "style", "leader-style") in (None, "none") and not suite:
                    suite = ""
                if position is not None:
                    taquets.append((position, genre, suite))
            resultat["taquets"] = sorted(taquets)
        return resultat

    def _styles(self, document) -> dict[str, dict]:
        bruts: dict[str, dict] = {}
        for conteneur in (document.styles, document.automaticstyles):
            for style in conteneur.childNodes:
                nom = self._nom(style)
                if nom not in ((self.ns["style"], "style"), (self.ns["style"], "default-style")):
                    continue
                brut = {"parent": self._attr(style, "style", "parent-style-name"), "texte": {},
                        "alignement": None, "espace": {}, "saut_avant": None, "saut_apres": None,
                        "maitre": self._attr(style, "style", "master-page-name"),
                        "colonne": None, "cellule": {}, "tableau": {}, "colonnes": None}
                for propriete in style.childNodes:
                    genre = (self._nom(propriete) or ("", ""))[1]
                    if genre == "text-properties":
                        brut["texte"] = self._texte(propriete)
                    elif genre in ("paragraph-properties", "table-properties"):
                        brut["alignement"] = _ALIGNEMENTS.get(
                            self._attr(propriete, "fo", "text-align") or "")
                        if genre == "paragraph-properties":
                            brut["espace"] = self._espace(propriete)
                        else:
                            brut["tableau"] = {
                                "largeur": _mm(self._attr(propriete, "style", "width")),
                                "retrait": _mm(self._attr(propriete, "fo", "margin-left")),
                                "alignement": {"center": "centre", "right": "droite"}.get(
                                    self._attr(propriete, "table", "align") or "")}
                        for cle, attribut in (("saut_avant", "break-before"),
                                              ("saut_apres", "break-after")):
                            valeur = self._attr(propriete, "fo", attribut)
                            if valeur:
                                brut[cle] = valeur == "page"
                    elif genre == "table-column-properties":
                        brut["colonne"] = _mm(self._attr(propriete, "style", "column-width"))
                    elif genre == "table-cell-properties":
                        brut["cellule"] = self._cellule(propriete)
                    elif genre == "section-properties":
                        for colonnes in self._enfants(propriete, "style", "columns"):
                            nombre = self._attr(colonnes, "fo", "column-count") or "1"
                            if nombre.isdigit() and 1 < int(nombre) <= 6:
                                brut["colonnes"] = Colonnes(int(nombre), _mm(self._attr(
                                    colonnes, "fo", "column-gap")) or 12.5)
                if nom[1] == "default-style":
                    if self._attr(style, "style", "family") == "paragraph":
                        self.defaut, self.defaut_espace = brut["texte"], brut["espace"]
                    continue
                bruts[self._attr(style, "style", "name") or ""] = brut
        resolus: dict[str, dict] = {}
        for nom, brut in bruts.items():
            chaine, courant, vus = [], nom, set()
            while courant and courant in bruts and courant not in vus:
                vus.add(courant)
                chaine.append(bruts[courant])
                courant = bruts[courant]["parent"]
            resolu = {"texte": {}, "alignement": None, "espace": {}, "saut_avant": False,
                      "saut_apres": False}
            for etape in reversed(chaine):  # du parent le plus lointain au style lui-même
                resolu["texte"].update(etape["texte"])
                resolu["espace"].update(etape["espace"])
                resolu["alignement"] = etape["alignement"] or resolu["alignement"]
                for cle in ("saut_avant", "saut_apres"):
                    if etape[cle] is not None:
                        resolu[cle] = etape[cle]
            resolu.update(maitre=brut["maitre"], colonne=brut["colonne"], cellule=brut["cellule"],
                          tableau=brut["tableau"], colonnes=brut["colonnes"])
            resolus[nom] = resolu
        return resolus

    def _cellule(self, proprietes) -> dict:
        resultat: dict = {}
        bordures = [self._attr(proprietes, "fo", nom) for nom in
                    ("border", "border-top", "border-left", "border-bottom", "border-right")]
        visibles = [b for b in bordures if b and b != "none"]
        if visibles:
            epaisseur = points(visibles[0].split()[0]) or 0.5
            couleur = re.search(r"#([0-9A-Fa-f]{6})", visibles[0])
            resultat["bordure"] = (max(0.25, min(epaisseur, 6.0)),
                                   couleur.group(1).upper() if couleur else None)
        elif any(b == "none" for b in bordures):
            resultat["bordure"] = None
        fond = self._attr(proprietes, "fo", "background-color") or ""
        if re.fullmatch(r"#[0-9A-Fa-f]{6}", fond) and fond.lower() != "#ffffff":
            resultat["fond"] = fond[1:].upper()
        marge = points(self._attr(proprietes, "fo", "padding-left")
                       or self._attr(proprietes, "fo", "padding"))
        if marge is not None:
            resultat["marge"] = marge * 25.4 / 72
        return resultat

    def _listes(self, document):
        """Les listes numérotées, le caractère et les retraits de chaque niveau."""
        numerotees: set[str] = set()
        symboles: dict[str, dict[int, str]] = {}
        retraits: dict[str, dict[int, dict]] = {}
        for conteneur in (document.styles, document.automaticstyles):
            for style in conteneur.childNodes:
                if not self._est(style, "text", "list-style"):
                    continue
                nom = self._attr(style, "style", "name") or ""
                niveaux = [e for e in style.childNodes if self._nom(e)]
                if niveaux and self._nom(niveaux[0])[1] == "list-level-style-number":
                    numerotees.add(nom)
                for niveau in niveaux:
                    rang = self._attr(niveau, "text", "level") or "1"
                    if not rang.isdigit():
                        continue
                    caractere = self._attr(niveau, "text", "bullet-char")
                    if caractere:
                        symboles.setdefault(nom, {})[int(rang) - 1] = caractere
                    reglage = self._retrait_liste(niveau)
                    if reglage:
                        retraits.setdefault(nom, {})[int(rang) - 1] = reglage
        return numerotees, symboles, retraits

    def _retrait_liste(self, niveau) -> dict:
        for proprietes in self._enfants(niveau, "style", "list-level-properties"):
            alignement = self._enfants(proprietes, "style", "list-level-label-alignment")
            if alignement:
                gauche = points(self._attr(alignement[0], "fo", "margin-left")) or 0.0
                retrait = points(self._attr(alignement[0], "fo", "text-indent")) or 0.0
                return {"gauche": gauche, "premiere_ligne": retrait, "suspendu": max(0.0, -retrait)}
            avant = points(self._attr(proprietes, "text", "space-before")) or 0.0
            largeur = points(self._attr(proprietes, "text", "min-label-width")) or 0.0
            return {"gauche": avant + largeur, "premiere_ligne": -largeur, "suspendu": largeur}
        return {}

    def _style(self, noeud, espace: str = "text") -> dict:
        return self.styles.get(self._attr(noeud, espace, "style-name") or "", {})

    def _effets(self, noeud, herites: dict) -> dict:
        return {**herites, **self._style(noeud).get("texte", {})}

    def _espacement(self, noeud, liste: str = "", niveau: int = -1) -> Espacement:
        valeurs = {**self.defaut_espace, **self._style(noeud).get("espace", {})}
        if niveau >= 0:
            valeurs.update(self.retraits.get(liste, {}).get(niveau, {}))
        taquets = [(p + valeurs.get("gauche", 0), g, s) for p, g, s in valeurs.pop("taquets", [])]
        espacement = Espacement(style=self._attr(noeud, "text", "style-name") or "",
                                taquets=taquets, **valeurs)
        espacement.cumul = self.cumul
        return espacement

    # --- Pages ------------------------------------------------------------------------
    def page(self, nom: str | None) -> Page | None:
        """Le format, les marges, les colonnes, l'en-tête et le pied d'une page maîtresse."""
        maitre = self.maitres.get(nom or "Standard") or next(iter(self.maitres.values()), None)
        if maitre is None:
            return None
        nom_mise_en_page = self._attr(maitre, "style", "page-layout-name") or ""
        mise_en_page = next((s for s in self.document.automaticstyles.childNodes
                             if self._est(s, "style", "page-layout")
                             and self._attr(s, "style", "name") == nom_mise_en_page), None)
        if mise_en_page is None:
            return None
        proprietes = (self._enfants(mise_en_page, "style", "page-layout-properties") or [None])[0]
        if proprietes is None:
            return None

        def mesure(nom_attribut: str, defaut: float) -> float:
            valeur = _mm(self._attr(proprietes, "fo", nom_attribut))
            return valeur if valeur is not None and valeur >= 0 else defaut

        page = Page(mesure("page-width", 210), mesure("page-height", 297),
                    mesure("margin-top", 20), mesure("margin-bottom", 20),
                    mesure("margin-left", 20), mesure("margin-right", 20))
        page.entete_marge, page.pied_marge = page.haut, page.bas
        for colonnes in self._enfants(proprietes, "style", "columns"):
            nombre = self._attr(colonnes, "fo", "column-count") or "1"
            if nombre.isdigit() and 1 < int(nombre) <= 6:
                page.colonnes = int(nombre)
                page.entre_colonnes = _mm(self._attr(colonnes, "fo", "column-gap")) or 12.5
        hauteurs = {}
        for genre in ("header", "footer"):
            for style in self._enfants(mise_en_page, "style", f"{genre}-style"):
                for zone in self._enfants(style, "style", "header-footer-properties"):
                    # La hauteur minimale compte aussi l'espace entre l'en-tête et le texte.
                    hauteurs[genre] = _mm(self._attr(zone, "fo", "min-height")) or 0
        entete = self._enfants(maitre, "style", "header")
        pied = self._enfants(maitre, "style", "footer")
        if entete and self._attr(entete[0], "style", "display") != "false":
            page.entete = self._zone(entete[0])
            page.haut += hauteurs.get("header", 0)  # le texte commence sous l'en-tête
        if pied and self._attr(pied[0], "style", "display") != "false":
            page.pied = self._zone(pied[0])
            page.bas += hauteurs.get("footer", 0)
        premiere_entete = self._enfants(maitre, "style", "header-first")
        premier_pied = self._enfants(maitre, "style", "footer-first")
        if premiere_entete or premier_pied:
            page.premiere_differente = True
            page.entete_premiere = self._zone(premiere_entete[0]) if premiere_entete else []
            page.pied_premiere = self._zone(premier_pied[0]) if premier_pied else []
        utile = (page.largeur - page.gauche - page.droite, page.hauteur - page.haut - page.bas)
        return page if min(utile) >= 20 else None

    def _zone(self, noeud) -> list[Bloc]:
        sauve = self.blocs, self.vides_en_attente, self.notes_en_attente
        self.blocs, self.vides_en_attente, self.notes_en_attente = [], [], []
        self.dans_zone = True
        try:
            for enfant in noeud.childNodes:
                self.bloc(enfant)
            return [b for b in self.blocs if not isinstance(b, SautDePage)]
        finally:
            self.blocs, self.vides_en_attente, self.notes_en_attente = sauve
            self.dans_zone = False

    def _saut(self, page: Page | None = None) -> None:
        if not self.blocs:
            return
        if isinstance(self.blocs[-1], SautDePage):
            self.blocs[-1].page = self.blocs[-1].page or page
        else:
            self.blocs.append(SautDePage(page))
        self.vides_en_attente = []

    def _avant_bloc(self, style: dict) -> None:
        """Saut de page avant, ou nouvelle page maîtresse (un autre format de page)."""
        if self.dans_zone:
            return
        maitre = style.get("maitre")
        if maitre:
            if not self.blocs and self.premier_maitre is None:
                self.premier_maitre = maitre
            else:
                self._saut(self.page(maitre))
        elif style.get("saut_avant"):
            self._saut()

    # --- Texte ------------------------------------------------------------------------
    @staticmethod
    def _morceau(texte: str, effets: dict) -> Morceau:
        return Morceau(texte, bool(effets.get("gras")), bool(effets.get("italique")),
                       bool(effets.get("souligne")), effets.get("police"), effets.get("taille"),
                       effets.get("couleur"), effets.get("position"), effets.get("lien"))

    def morceaux(self, noeud, effets: dict | None = None, images: list | None = None) -> Ligne:
        effets = effets if effets is not None else {}
        resultat: Ligne = []
        for enfant in noeud.childNodes:
            if enfant.nodeType == enfant.TEXT_NODE:
                resultat.append(self._morceau(str(enfant.data), effets))
                continue
            nom = self._nom(enfant)
            if not nom:
                continue
            espace, local = nom
            if (espace, local) == (self.ns["text"], "span"):
                resultat += self.morceaux(enfant, self._effets(enfant, effets), images)
            elif (espace, local) == (self.ns["text"], "a"):
                adresse = (self._attr(enfant, "xlink", "href") or "").strip()
                lien = adresse if adresse.lower().startswith(_LIENS_SURS) else None
                resultat += self.morceaux(enfant, {**self._effets(enfant, effets), "lien": lien},
                                          images)
            elif (espace, local) == (self.ns["text"], "s"):
                nombre = self._attr(enfant, "text", "c") or "1"
                espaces = " " * min(int(nombre), 200) if nombre.isdigit() else " "
                resultat.append(self._morceau(espaces, effets))
            elif (espace, local) == (self.ns["text"], "tab"):
                resultat.append(self._morceau("\t", effets))
            elif (espace, local) == (self.ns["text"], "line-break"):
                resultat.append(self._morceau("\n", effets))
            elif (espace, local) in ((self.ns["text"], "page-number"),
                                     (self.ns["text"], "page-count")) and self.dans_zone:
                jeton = CHAMP_PAGE if local == "page-number" else CHAMP_PAGES
                resultat.append(self._morceau(jeton, effets))
            elif (espace, local) == (self.ns["text"], "note"):
                resultat += self._note(enfant, effets)
            elif (espace, local) == (self.ns["draw"], "frame"):
                if images is not None:
                    images += self._images(enfant)
            elif local not in ("annotation", "bookmark", "soft-page-break", "note-body",
                               "bookmark-start", "bookmark-end", "sequence-decls"):
                resultat += self.morceaux(enfant, effets, images)
        return resultat

    def _note(self, note, effets: dict) -> Ligne:
        """L'appel de note, en exposant ; son texte est gardé pour le bas de la page."""
        citations = self._enfants(note, "text", "note-citation")
        citation = "".join(self._texte_brut(c) for c in citations)
        numero = citation.strip() or "*"
        paragraphes = []
        for corps in self._enfants(note, "text", "note-body"):
            for paragraphe in corps.childNodes:
                if self._nom(paragraphe) in ((self.ns["text"], "p"), (self.ns["text"], "h")):
                    ligne = nettoyer(self.morceaux(paragraphe, self._effets(
                        paragraphe, dict(self.defaut)), None))
                    if ligne:
                        paragraphes.append(ligne)
        if paragraphes:
            paragraphes[0] = [Morceau(numero, position="exposant"), Morceau(" "), *paragraphes[0]]
        cible = self.notes_fin if self._attr(note, "text", "note-class") == "endnote" else (
            self.notes_en_attente)
        cible.append(Note(numero, paragraphes))
        return [self._morceau(numero, {**effets, "position": "exposant"})]

    def _texte_brut(self, noeud) -> str:
        if noeud.nodeType == noeud.TEXT_NODE:
            return str(noeud.data)
        return "".join(self._texte_brut(e) for e in noeud.childNodes)

    def _images(self, cadre) -> list[Image]:
        trouvees = []
        largeur = _mm(self._attr(cadre, "svg", "width"))
        hauteur = _mm(self._attr(cadre, "svg", "height"))
        for enfant in cadre.childNodes:
            if self._est(enfant, "draw", "image"):
                lien = self._attr(enfant, "xlink", "href") or ""
                try:
                    image = self.image_verifiee(self.archive.read(lien))
                except (KeyError, OSError):
                    image = None
                if image:
                    if largeur and hauteur:
                        image.largeur_mm, image.hauteur_mm = largeur, hauteur
                    trouvees.append(image)
            elif self._est(enfant, "draw", "text-box"):  # une zone de texte : dans un cadre
                texte: Ligne = []
                for paragraphe in enfant.childNodes:
                    ligne = self.morceaux(paragraphe, self._effets(paragraphe, dict(self.defaut)))
                    if ligne:
                        texte += ([Morceau("\n")] if texte else []) + ligne
                if texte:
                    cadre_texte = Tableau([[nettoyer(texte)]], bordures=True)
                    if largeur:
                        cadre_texte.largeurs = [largeur]
                    trouvees.append(cadre_texte)
        return trouvees

    # --- Blocs ------------------------------------------------------------------------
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
                if self._est(element, "text", "list-item"):
                    compte[0] += 1
        elif nom == (self.ns["table"], "table"):
            self._tableau(noeud)
        elif nom[1] in ("section", "table-of-content", "index-body"):
            colonnes = self._style(noeud).get("colonnes") if nom[1] == "section" else None
            if colonnes is not None and not self.dans_zone:
                self.blocs.append(colonnes)
            for enfant in noeud.childNodes:
                self.bloc(enfant, niveau_liste, numerotee, compteur, liste)
            if colonnes is not None and not self.dans_zone:
                self.blocs.append(Colonnes(1))

    def _paragraphe(self, noeud, titre: bool, niveau_liste: int, numerotee: bool,
                    compteur: list[int] | None, liste: str = "") -> None:
        style = self._style(noeud)
        self._avant_bloc(style)
        images: list = []
        effets = self._effets(noeud, dict(self.defaut))
        morceaux = nettoyer(self.morceaux(noeud, effets, images))
        espacement = self._espacement(noeud, liste, niveau_liste)
        alignement = style.get("alignement")
        if not morceaux and not images:
            # Une ligne vide : LibreOffice lui donne la hauteur d'une ligne.
            taille = effets.get("taille") or 12
            self.vides_en_attente.append((espacement.avant, espacement.apres,
                                          espacement.interligne_pt,
                                          taille * espacement.interligne, effets.get("police")))
        else:
            espacement.vides, self.vides_en_attente = self.vides_en_attente, []
            if morceaux:
                if titre:
                    niveau = self._attr(noeud, "text", "outline-level") or "1"
                    niveau_titre = min(6, int(niveau)) if niveau.isdigit() else 1
                    bloc = Titre(niveau_titre, morceaux, alignement, espacement)
                elif niveau_liste >= 0:
                    numero = compteur[0] if numerotee and compteur else None
                    symbole = None
                    if numero is None:
                        caractere = self.symboles.get(liste, {}).get(niveau_liste)
                        symbole = symbole_lisible(caractere) if caractere else None
                    bloc = Puce(morceaux, niveau_liste, numero, symbole, alignement, espacement)
                else:
                    bloc = Paragraphe(morceaux, alignement, espacement)
                bloc.notes, self.notes_en_attente = self.notes_en_attente, []
                self.blocs.append(bloc)
            for image in images:
                if isinstance(image, Image):
                    image.alignement = alignement
                    if not morceaux:
                        image.espacement = espacement
                self.blocs.append(image)
        if style.get("saut_apres") and not self.dans_zone:
            self._saut()

    def _tableau(self, noeud) -> None:
        style = self._style(noeud, "table")
        self._avant_bloc(style)
        reglages = style.get("tableau", {})
        tableau = Tableau(alignement=reglages.get("alignement"))
        largeurs = list(self._colonnes(noeud))
        if largeurs and all(largeurs):
            tableau.largeurs = largeurs
        bordures = []
        for ligne in self._lignes(noeud):
            cellules: list[Ligne] = []
            for cellule in ligne.childNodes:
                if not self._est(cellule, "table", "table-cell"):
                    continue
                position = (len(tableau.lignes), len(cellules))
                portee = self._attr(cellule, "table", "number-columns-spanned") or "1"
                if portee.isdigit() and int(portee) > 1:
                    tableau.portees[position] = int(portee)
                proprietes = self._style(cellule, "table").get("cellule", {})
                if "bordure" in proprietes:
                    bordures.append(proprietes["bordure"])
                if proprietes.get("fond"):
                    tableau.fonds[position] = proprietes["fond"]
                if "marge" in proprietes:
                    tableau.marge_cellule = proprietes["marge"]
                morceaux: Ligne = []
                for paragraphe in cellule.childNodes:
                    if morceaux:
                        morceaux.append(Morceau("\n"))
                    morceaux += self.morceaux(
                        paragraphe, self._effets(paragraphe, dict(self.defaut)))
                cellules.append(nettoyer(morceaux))
            if cellules:
                tableau.lignes.append(cellules)
        visibles = [b for b in bordures if b is not None]
        tableau.bordures = bool(visibles) if bordures else None
        if visibles:
            tableau.trait, tableau.couleur_trait = visibles[0]
        if reglages.get("retrait") is not None:
            tableau.retrait = reglages["retrait"]
        if tableau.lignes:
            self.blocs.append(tableau)
        if style.get("saut_apres") and not self.dans_zone:
            self._saut()

    def _colonnes(self, noeud):
        for enfant in noeud.childNodes:
            if self._est(enfant, "table", "table-column"):
                largeur = self._style(enfant, "table").get("colonne")
                nombre = self._attr(enfant, "table", "number-columns-repeated") or "1"
                for _ in range(min(int(nombre), 64) if nombre.isdigit() else 1):
                    yield largeur
            elif (self._nom(enfant) or ("", ""))[1] in ("table-columns", "table-header-columns",
                                                        "table-column-group"):
                yield from self._colonnes(enfant)

    def _lignes(self, noeud):
        for enfant in noeud.childNodes:
            nom = self._nom(enfant)
            if nom == (self.ns["table"], "table-row"):
                yield enfant
            elif nom and nom[1] in ("table-header-rows", "table-rows", "table-row-group"):
                yield from self._lignes(enfant)

    def terminer(self) -> None:
        """Les notes de fin, à la fin du document. Une section en colonnes qui commence sur
        une nouvelle page : les colonnes vont après le saut, qui sinon les annulerait."""
        for index in range(len(self.blocs) - 1):
            if isinstance(self.blocs[index], Colonnes) and isinstance(self.blocs[index + 1],
                                                                       SautDePage):
                self.blocs[index], self.blocs[index + 1] = self.blocs[index + 1], self.blocs[index]
        if self.notes_en_attente:
            for bloc in reversed(self.blocs):
                if isinstance(bloc, Titre | Paragraphe | Puce):
                    bloc.notes += self.notes_en_attente
                    break
            self.notes_en_attente = []
        if self.notes_fin:
            self.blocs.append(Paragraphe([Morceau("Notes", gras=True)]))
            for note in self.notes_fin:
                for ligne in note.paragraphes:
                    self.blocs.append(Paragraphe(ligne))
