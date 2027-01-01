"""Lire un DOCX directement, sans passer par du HTML : pour garder ce que Word montre.

Les polices (y compris celles du thème, comme Aptos), les tailles, les couleurs, le gras,
l'italique, le souligné, l'alignement des paragraphes et les vrais symboles des listes
(« - », « o », « a) »…) sont lus en suivant l'héritage des styles de Word :
réglages du document, puis style du paragraphe, puis style du texte, puis le texte lui-même.
S'y ajoutent les espacements, le format de page, les sauts de page, l'en-tête et le pied de
page (avec les numéros de page), les bordures et largeurs des tableaux, la taille des images.
"""

import re

from .doc_modele import (
    CHAMP_PAGE,
    CHAMP_PAGES,
    Bloc,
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

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V = "urn:schemas-microsoft-com:vml"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_LIENS_SURS = ("http://", "https://", "mailto:")
EMU_PAR_MM = 36000


def _w(nom: str) -> str:
    return f"{{{W}}}{nom}"


def _val(element, nom: str = "val") -> str | None:
    if element is None:
        return None
    return element.get(_w(nom))


def _vrai(element) -> bool | None:
    """<w:b/> vaut vrai ; <w:b w:val="0"/> vaut faux ; absent : on ne sait pas (héritage)."""
    if element is None:
        return None
    return _val(element) not in ("0", "false", "off", "none")


_ALIGNEMENTS = {"center": "centre", "right": "droite", "end": "droite", "both": "justifie",
                "distribute": "justifie", "left": None, "start": None}

# Les puces de Word viennent souvent des polices Symbol ou Wingdings, avec des codes privés.
_SYMBOLES = {"\uf0b7": "•", "\uf0a7": "▪", "\uf0d8": "➢", "\uf076": "❖", "\uf0fc": "✓",
             "\uf06e": "■", "\uf071": "❑", "\uf0de": "⇨", "\uf0e8": "➔", "\uf02d": "-",
             "\uf0a8": "◦", "\uf0b2": "◇", "\uf075": "◆", "\uf0aa": "•"}


_POLICES_SYMBOLES = {"symbol", "wingdings", "wingdings 2", "wingdings 3", "webdings"}


def symbole_lisible(texte: str) -> str:
    return "".join(_SYMBOLES.get(c, "•" if "\ue000" <= c <= "\uf8ff" else c) for c in texte)


# --- Lecture du document -------------------------------------------------------------


def lire(chemin, image_verifiee) -> list[Bloc]:
    return lire_avec_page(chemin, image_verifiee)[0]


def lire_avec_page(chemin, image_verifiee) -> tuple[list[Bloc], Page | None]:
    """Les blocs du document, et le format de sa page (None s'il n'est pas indiqué)."""
    import docx  # chargé seulement quand un DOCX est converti

    document = docx.Document(str(chemin))
    lecteur = _Lecteur(document, image_verifiee)
    corps = document.element.body
    lecteur.conteneur(corps)
    page = lecteur.sections(corps)
    lecteur.notes_de_fin()
    while lecteur.blocs and isinstance(lecteur.blocs[-1], SautDePage):
        lecteur.blocs.pop()  # un saut tout à la fin ne ferait qu'une page blanche
    return lecteur.blocs, page


def _points(valeur: str | None) -> float | None:
    """Word compte en vingtièmes de point (« twips »)."""
    if valeur is None or not re.fullmatch(r"-?\d+", valeur):
        return None
    return int(valeur) / 20


class _Lecteur:
    def __init__(self, document, image_verifiee):
        self.part = document.part
        self.image_verifiee = image_verifiee
        self.blocs: list[Bloc] = []
        self.theme = self._theme()
        self.styles: dict[str, object] = {}
        self.defaut_paragraphe: str | None = None
        self.defauts_texte: dict = {}
        self.defaut_alignement: str | None = None
        self.defauts_espace: dict = {}
        self.vides_en_attente: list = []  # les lignes vides avant le prochain bloc
        self.champs: list[dict] = []  # les champs ouverts : { PAGE }, { NUMPAGES }…
        self.dans_zone = False  # en train de lire un en-tête ou un pied de page
        self.fins_de_section: list[tuple[object, SautDePage | None, bool]] = []
        self.notes_xml = self._notes_xml(document)
        self.notes_en_attente: list[Note] = []  # appelées, pas encore rangées dans un bloc
        self.notes_fin: list[Note] = []  # les notes de fin, en fin de document
        self.compte_notes = {"footnote": 0, "endnote": 0}
        self.numero_note: str | None = None  # pendant la lecture d'une note : son numéro
        self.zones_texte: list[Bloc] = []  # le texte des zones de texte du paragraphe
        self._zones: dict[str, list[Bloc]] = {}
        self._lire_styles(document)
        self.tabulation = self._tabulation(document)
        self.compatibilite = self._compatibilite(document)
        self.listes = self._lire_listes()
        self.compteurs: dict[str, list[int]] = {}
        self._cache_texte: dict[str, dict] = {}

    # Thème : la police « du corps » et celle « des titres » (Aptos, Aptos Display…)
    def _theme(self) -> dict[str, str]:
        from docx.oxml import parse_xml

        polices = {}
        for relation in self.part.rels.values():
            if relation.reltype.endswith("/theme") and not relation.is_external:
                try:
                    racine = parse_xml(relation.target_part.blob)
                except Exception:  # noqa: BLE001 - un thème illisible ne bloque pas le document
                    return polices
                for genre, cle in (("minorFont", "minor"), ("majorFont", "major")):
                    latin = racine.find(f".//{{{A}}}{genre}/{{{A}}}latin")
                    if latin is not None and latin.get("typeface"):
                        polices[cle] = latin.get("typeface")
        return polices

    def _texte_rpr(self, rpr) -> dict:
        """Les réglages de texte écrits dans un <w:rPr>, sans l'héritage."""
        if rpr is None:
            return {}
        proprietes: dict = {}
        for cle, balise in (("gras", "b"), ("italique", "i")):
            valeur = _vrai(rpr.find(_w(balise)))
            if valeur is not None:
                proprietes[cle] = valeur
        souligne = rpr.find(_w("u"))
        if souligne is not None:  # <w:u/> seul : souligné simple
            proprietes["souligne"] = _val(souligne) != "none"
        polices = rpr.find(_w("rFonts"))
        if polices is not None:
            nom = _val(polices, "ascii") or _val(polices, "hAnsi")
            theme = _val(polices, "asciiTheme") or _val(polices, "hAnsiTheme")
            if theme:
                nom = self.theme.get("major" if theme.startswith("major") else "minor", nom)
            if nom:
                proprietes["police"] = nom
        taille = _val(rpr.find(_w("sz")))
        if taille and taille.isdigit():
            proprietes["taille"] = int(taille) / 2  # en demi-points dans le fichier
        position = _val(rpr.find(_w("vertAlign")))
        if position:
            proprietes["position"] = {"superscript": "exposant", "subscript": "indice"}.get(
                position)
        couleur = _val(rpr.find(_w("color")))
        if couleur and re.fullmatch(r"[0-9A-Fa-f]{6}", couleur) and couleur.upper() != "000000":
            proprietes["couleur"] = couleur.upper()
        elif couleur:
            proprietes["couleur"] = None  # « auto » ou noir : la couleur par défaut
        return proprietes

    def _lire_styles(self, document) -> None:
        racine = document.styles.element
        defauts = racine.find(_w("docDefaults"))
        if defauts is not None:
            self.defauts_texte = self._texte_rpr(defauts.find(f"{_w('rPrDefault')}/{_w('rPr')}"))
            ppr_defaut = defauts.find(f"{_w('pPrDefault')}/{_w('pPr')}")
            jc = ppr_defaut.find(_w("jc")) if ppr_defaut is not None else None
            self.defaut_alignement = _ALIGNEMENTS.get(_val(jc) or "")
            self.defauts_espace = self._espace_ppr(ppr_defaut)
        for style in racine.findall(_w("style")):
            identifiant = style.get(_w("styleId")) or ""
            ppr = style.find(_w("pPr"))
            numpr = ppr.find(_w("numPr")) if ppr is not None else None
            self.styles[identifiant] = {
                "type": style.get(_w("type")),
                "nom": (_val(style.find(_w("name"))) or "").lower(),
                "parent": _val(style.find(_w("basedOn"))),
                "texte": self._texte_rpr(style.find(_w("rPr"))),
                "jc": _val(ppr.find(_w("jc"))) if ppr is not None else None,
                "plan": _val(ppr.find(_w("outlineLvl"))) if ppr is not None else None,
                "liste": self._numpr(numpr),
                "espace": self._espace_ppr(ppr),
                "saut": _vrai(ppr.find(_w("pageBreakBefore"))) if ppr is not None else None,
                "bordures": _bordures(style.find(f"{_w('tblPr')}/{_w('tblBorders')}")),
                "tableau": _reglages_tableau(style.find(_w("tblPr"))),
            }
            if style.get(_w("type")) == "paragraph" and style.get(_w("default")) in ("1", "true"):
                self.defaut_paragraphe = identifiant

    @staticmethod
    def _tabulation(document) -> float:
        """Écart entre les taquets de tabulation par défaut, en points (1,25 cm en France)."""
        try:
            reglage = document.settings.element.find(_w("defaultTabStop"))
        except (KeyError, AttributeError, NotImplementedError):
            return 36.0
        valeur = _points(_val(reglage))
        return valeur if valeur and valeur > 0 else 36.0

    @staticmethod
    def _compatibilite(document) -> int:
        """La version de Word dont le document suit la mise en page (15 : Word 2013 et après)."""
        try:
            for reglage in document.settings.element.iter(_w("compatSetting")):
                if _val(reglage, "name") == "compatibilityMode":
                    valeur = _val(reglage) or ""
                    return int(valeur) if valeur.isdigit() else 15
        except (KeyError, AttributeError, NotImplementedError):
            return 15
        return 12  # pas de réglage : un document de Word 2007

    @staticmethod
    def _espace_ppr(ppr) -> dict:
        """Espacements et retraits écrits dans un <w:pPr>, sans l'héritage."""
        resultat: dict = {}
        if ppr is None:
            return resultat
        espacement = ppr.find(_w("spacing"))
        if espacement is not None:
            for cle, attribut in (("avant", "before"), ("apres", "after")):
                if _vrai_attribut(espacement, attribut + "Autospacing"):
                    resultat[cle] = 14.0  # « automatique » : ce que fait Word
                elif (valeur := _points(_val(espacement, attribut))) is not None:
                    resultat[cle] = max(0.0, valeur)
            ligne = _val(espacement, "line")
            if ligne and ligne.isdigit() and int(ligne) > 0:
                if (_val(espacement, "lineRule") or "auto") == "auto":
                    resultat["interligne"], resultat["interligne_pt"] = int(ligne) / 240, None
                else:  # « exactement » ou « au moins » : en points
                    resultat["interligne_pt"] = int(ligne) / 20
        retrait = ppr.find(_w("ind"))
        if retrait is not None:
            gauche = _points(_val(retrait, "left") or _val(retrait, "start"))
            if gauche is not None:
                resultat["gauche"] = gauche
            if (suspendu := _points(_val(retrait, "hanging"))) is not None:
                resultat["suspendu"], resultat["premiere_ligne"] = suspendu, -suspendu
            elif (premiere := _points(_val(retrait, "firstLine"))) is not None:
                resultat["premiere_ligne"], resultat["suspendu"] = premiere, 0.0
        contextuel = _vrai(ppr.find(_w("contextualSpacing")))
        if contextuel is not None:
            resultat["contextuel"] = contextuel
        taquets = ppr.find(_w("tabs"))
        if taquets is not None:
            poses, effaces = [], []
            for taquet in taquets.findall(_w("tab")):
                position = _points(_val(taquet, "pos"))
                genre = _val(taquet) or "left"
                if position is None:
                    continue
                if genre == "clear":
                    effaces.append(position)
                elif genre in _TAQUETS:
                    suite = {"dot": ".", "middleDot": "·", "hyphen": "-", "underscore": "_",
                             "heavy": "_"}.get(_val(taquet, "leader") or "", "")
                    poses.append((position, _TAQUETS[genre], suite))
            resultat["taquets"], resultat["effaces"] = poses, effaces
        return resultat

    def _espacement(self, style: str | None, ppr, liste: tuple[str, int] | None) -> Espacement:
        """Réglages du document, puis du style, puis du niveau de liste, puis du paragraphe."""
        valeurs = dict(self.defauts_espace)
        taquets: dict[float, tuple[float, str, str]] = {}
        etapes = [etape["espace"] for etape in self._chaine(style)]
        if liste is not None:
            niveaux = self.listes.get(liste[0]) or {}
            reglage = niveaux.get(liste[1]) or niveaux.get(0)
            if reglage is not None:
                etapes.append(reglage["espace"])
        for etape in [self.defauts_espace, *etapes, self._espace_ppr(ppr)]:
            etape = dict(etape)
            for position in etape.pop("effaces", []):
                taquets.pop(position, None)
            for taquet in etape.pop("taquets", []):
                taquets[taquet[0]] = taquet
            valeurs.update(etape)
        valeurs.pop("taquets", None)
        valeurs.pop("effaces", None)
        return Espacement(style=style or "", taquets=sorted(taquets.values()), **valeurs)

    def sections(self, corps) -> Page | None:
        """Le format de la première section. Chaque section suivante commence par un saut de
        page qui porte son propre format ; une section « continue » ne coupe pas la page."""
        finales = [*self.fins_de_section, (corps.find(_w("sectPr")), None, False)]
        pages: list[Page | None] = []
        references: dict[tuple[str, str], str] = {}  # une section reprend ceux d'avant
        for section, _saut, _manuel in finales:
            pages.append(self.page(section, references, pages[-1] if pages else None))
        for index, (_section, saut, manuel) in enumerate(self.fins_de_section):
            suivante = finales[index + 1][0]
            continue_ = suivante is not None and _val(suivante.find(_w("type"))) == "continuous"
            if saut is None:
                continue
            if continue_ and not manuel:
                self.blocs.remove(saut)
            elif pages[index + 1] is not None:
                saut.page = pages[index + 1]
        return pages[0]

    def page(self, section, references: dict | None = None,
             precedente: Page | None = None) -> Page | None:
        """Format, marges, colonnes, en-tête et pied d'une section, en millimètres."""
        if section is None:
            return None
        references = references if references is not None else {}
        taille, marges = section.find(_w("pgSz")), section.find(_w("pgMar"))
        base = precedente or Page()

        def mm(element, attribut: str, defaut: float) -> float:
            valeur = _points(_val(element, attribut)) if element is not None else None
            return round(valeur / 72 * 25.4, 2) if valeur and valeur > 0 else defaut

        page = Page(mm(taille, "w", base.largeur), mm(taille, "h", base.hauteur),
                    mm(marges, "top", base.haut), mm(marges, "bottom", base.bas),
                    mm(marges, "left", base.gauche), mm(marges, "right", base.droite),
                    mm(marges, "header", base.entete_marge), mm(marges, "footer", base.pied_marge))
        utile = (page.largeur - page.gauche - page.droite, page.hauteur - page.haut - page.bas)
        if min(utile) < 20:
            return None  # des marges qui ne laissent pas de place : on garde la page habituelle
        colonnes = section.find(_w("cols"))
        nombre = _val(colonnes, "num") if colonnes is not None else None
        if nombre and nombre.isdigit() and 1 < int(nombre) <= 6:
            page.colonnes = int(nombre)
            espace = _points(_val(colonnes, "space"))
            page.entre_colonnes = espace * 25.4 / 72 if espace is not None else 12.5
        for genre in ("header", "footer"):
            for reference in section.findall(_w(f"{genre}Reference")):
                lien = reference.get(f"{{{R}}}id")
                if lien:
                    references[genre, _val(reference, "type") or "default"] = lien
        page.entete = self._zone(references.get(("header", "default")))
        page.pied = self._zone(references.get(("footer", "default")))
        if _vrai(section.find(_w("titlePg"))):
            page.premiere_differente = True
            page.entete_premiere = self._zone(references.get(("header", "first")))
            page.pied_premiere = self._zone(references.get(("footer", "first")))
        return page

    def _zone(self, lien: str | None) -> list[Bloc]:
        """Les blocs d'un en-tête ou d'un pied de page."""
        if lien in self._zones:
            return self._zones[lien]
        self._zones[lien or ""] = self._lire_zone(lien)
        return self._zones[lien or ""]

    def _lire_zone(self, lien: str | None) -> list[Bloc]:
        partie = self.part.related_parts.get(lien) if lien else None
        element = getattr(partie, "element", None)
        if element is None:
            return []
        sauve = self.part, self.blocs, self.vides_en_attente, self.champs
        self.part, self.blocs, self.vides_en_attente, self.champs = partie, [], [], []
        self.dans_zone = True
        try:
            self.conteneur(element)
            return [b for b in self.blocs if not isinstance(b, SautDePage)]
        finally:
            self.part, self.blocs, self.vides_en_attente, self.champs = sauve
            self.dans_zone = False

    def _chaine(self, identifiant: str | None) -> list[dict]:
        """Le style et ses parents, du plus lointain au plus proche."""
        chaine, vus = [], set()
        while identifiant and identifiant in self.styles and identifiant not in vus:
            vus.add(identifiant)
            chaine.append(self.styles[identifiant])
            identifiant = self.styles[identifiant]["parent"]
        return list(reversed(chaine))

    def _texte_du_style(self, identifiant: str | None) -> dict:
        cle = identifiant or ""
        if cle not in self._cache_texte:
            proprietes = dict(self.defauts_texte)
            for style in self._chaine(identifiant):
                proprietes.update(style["texte"])
            self._cache_texte[cle] = proprietes
        return self._cache_texte[cle]

    def _reglage(self, identifiant: str | None, cle: str):
        valeur = None
        for style in self._chaine(identifiant):
            if style[cle] is not None:
                valeur = style[cle]
        return valeur

    # Listes : numbering.xml décrit, pour chaque liste et chaque niveau, ce qui s'affiche
    @staticmethod
    def _numpr(numpr) -> tuple[str, int] | None:
        if numpr is None:
            return None
        numero = _val(numpr.find(_w("numId")))
        niveau = _val(numpr.find(_w("ilvl"))) or "0"
        if not numero:
            return None
        return numero, int(niveau) if niveau.isdigit() else 0

    def _lire_listes(self) -> dict[str, dict[int, dict]]:
        try:
            racine = self.part.numbering_part.element
        except (KeyError, NotImplementedError, AttributeError):
            return {}
        abstraits: dict[str, dict[int, dict]] = {}
        for abstrait in racine.findall(_w("abstractNum")):
            niveaux = {}
            for niveau in abstrait.findall(_w("lvl")):
                ilvl = niveau.get(_w("ilvl")) or "0"
                debut = _val(niveau.find(_w("start"))) or "1"
                niveaux[int(ilvl) if ilvl.isdigit() else 0] = {
                    "format": _val(niveau.find(_w("numFmt"))) or "decimal",
                    "texte": _val(niveau.find(_w("lvlText"))) or "",
                    "debut": int(debut) if debut.lstrip("-").isdigit() else 1,
                    "espace": self._espace_ppr(niveau.find(_w("pPr"))),  # retraits de la puce
                }
            abstraits[abstrait.get(_w("abstractNumId")) or ""] = niveaux
        listes = {}
        for num in racine.findall(_w("num")):
            abstrait = _val(num.find(_w("abstractNumId")))
            if abstrait in abstraits:
                listes[num.get(_w("numId")) or ""] = abstraits[abstrait]
        return listes

    def _puce(self, numero: str, niveau: int) -> tuple[int | None, str] | None:
        """(numéro, symbole affiché), ou None si la liste n'existe pas."""
        niveaux = self.listes.get(numero)
        if not niveaux:
            return None
        reglage = niveaux.get(niveau) or niveaux.get(0)
        if reglage is None:
            return None
        compteurs = self.compteurs.setdefault(numero, [0] * 9)
        niveau = min(niveau, 8)
        if compteurs[niveau] == 0:
            compteurs[niveau] = reglage["debut"]
        else:
            compteurs[niveau] += 1
        for plus_bas in range(niveau + 1, 9):  # une sous-liste repart de son début
            compteurs[plus_bas] = 0
        if reglage["format"] == "bullet":
            return None, symbole_lisible(reglage["texte"]) or "•"
        if reglage["format"] == "none":
            return None, ""

        def remplacer(trouve) -> str:
            index = int(trouve.group(1)) - 1
            autre = niveaux.get(index, reglage)
            valeur = compteurs[index] if 0 <= index < 9 and compteurs[index] else autre["debut"]
            return _formater(valeur, autre["format"])

        symbole = re.sub(r"%([1-9])", remplacer, reglage["texte"]) or f"{compteurs[niveau]}."
        return compteurs[niveau], symbole

    # Le corps du document
    def conteneur(self, element) -> None:
        for enfant in element:
            if enfant.tag == _w("p"):
                self.paragraphe(enfant)
            elif enfant.tag == _w("tbl"):
                self.tableau(enfant)
            elif enfant.tag in (_w("sdt"), _w("customXml")):
                contenu = enfant.find(_w("sdtContent"))
                self.conteneur(contenu if contenu is not None else enfant)

    def _saut(self) -> SautDePage | None:
        if self.blocs and not isinstance(self.blocs[-1], SautDePage):
            self.blocs.append(SautDePage())
        self.vides_en_attente = []  # des lignes vides en bas d'une page ne décalent rien
        return self.blocs[-1] if self.blocs else None

    def paragraphe(self, p) -> None:
        ppr = p.find(_w("pPr"))
        style = _val(ppr.find(_w("pStyle"))) if ppr is not None else None
        style = style if style in self.styles else self.defaut_paragraphe
        saut = _vrai(ppr.find(_w("pageBreakBefore"))) if ppr is not None else None
        if saut if saut is not None else self._reglage(style, "saut"):
            self._saut()
        images: list[Image] = []
        texte_du_style = self._texte_du_style(style)
        parties = _couper_pages(self.morceaux(p, texte_du_style, images))
        if len(parties) == 1:
            self._paragraphe(parties[0], images, ppr, style, texte_du_style, True)
        else:  # un saut de page au milieu du paragraphe : la suite va sur la page suivante
            for index, morceaux in enumerate(parties):
                if index:
                    self._saut()
                if morceaux or (images and index == len(parties) - 1):
                    self._paragraphe(morceaux, images if index == len(parties) - 1 else [],
                                     ppr, style, texte_du_style, index == 0)
        section = ppr.find(_w("sectPr")) if ppr is not None else None
        if section is not None and not self.dans_zone:
            # La fin d'une section. Sa suite dira si elle commence sur une autre page.
            deja = bool(self.blocs) and isinstance(self.blocs[-1], SautDePage)
            self.fins_de_section.append((section, self._saut(), deja))

    def _paragraphe(self, morceaux: Ligne, images: list[Image], ppr, style: str | None,
                    texte_du_style: dict, premier: bool) -> None:
        liste = self._numpr(ppr.find(_w("numPr")) if ppr is not None else None)
        liste = liste or self._reglage(style, "liste")
        liste = liste if liste and liste[0] != "0" and premier else None
        espacement = self._espacement(style, ppr, liste)
        if not morceaux and not images:
            # Une ligne vide : Word lui donne la hauteur d'une ligne, plus ses espacements.
            marque = self._texte_rpr(ppr.find(_w("rPr")) if ppr is not None else None)
            taille = marque.get("taille") or texte_du_style.get("taille") or 11
            police = marque.get("police") or texte_du_style.get("police")
            self.vides_en_attente.append((espacement.avant, espacement.apres,
                                          espacement.interligne_pt,
                                          taille * espacement.interligne, police))
            return
        espacement.vides, self.vides_en_attente = self.vides_en_attente, []
        jc = _val(ppr.find(_w("jc"))) if ppr is not None else None
        jc = jc or self._reglage(style, "jc")
        alignement = _ALIGNEMENTS.get(jc or "", None) if jc else self.defaut_alignement
        for image in images:
            image.alignement = alignement
            if not morceaux:  # une image seule : les espacements du paragraphe sont les siens
                image.espacement = espacement
        avant = len(self.blocs)
        if morceaux:
            niveau_titre = self._niveau_titre(ppr, style)
            puce = self._puce(*liste) if liste else None
            if niveau_titre:
                self.blocs.append(Titre(niveau_titre, morceaux, alignement, espacement))
            elif puce is not None:
                numero, symbole = puce
                espacement.tabulation = self.tabulation
                self.blocs.append(Puce(morceaux, liste[1], numero, symbole, alignement,
                                       espacement))
            else:
                self.blocs.append(Paragraphe(morceaux, alignement, espacement))
        if len(self.blocs) > avant and self.notes_en_attente:
            self.blocs[-1].notes, self.notes_en_attente = self.notes_en_attente, []
        self.blocs += images
        self.blocs += self.zones_texte
        self.zones_texte = []

    def _niveau_titre(self, ppr, style: str | None) -> int | None:
        plan = _val(ppr.find(_w("outlineLvl"))) if ppr is not None else None
        plan = plan or self._reglage(style, "plan")
        if plan and plan.isdigit() and int(plan) < 9:
            return min(6, int(plan) + 1)
        for etape in reversed(self._chaine(style)):
            trouve = re.fullmatch(r"(?:heading|titre) ([1-9])", etape["nom"])
            if trouve:
                return min(6, int(trouve.group(1)))
            if etape["nom"] in ("title", "titre"):
                return 1
        return None

    def morceaux(self, element, herite: dict, images: list | None) -> Ligne:
        resultat: Ligne = []
        for enfant in element:
            balise = enfant.tag
            if balise == _w("r"):
                resultat += self._run(enfant, herite, images)
            elif balise == _w("fldSimple"):
                contenu = self.morceaux(enfant, herite, images)
                jeton = self._jeton(enfant.get(_w("instr")) or "")
                if jeton:  # le numéro de page, avec l'apparence du texte affiché
                    modele = contenu[0] if contenu else Morceau("", *self._apparence(herite))
                    contenu = [modele.copie(jeton)]
                resultat += contenu
            elif balise == _w("hyperlink"):
                contenu = self.morceaux(enfant, herite, images)
                adresse = self._adresse(enfant.get(f"{{{R}}}id"))
                resultat += [m.copie(m.texte) for m in contenu]
                for morceau in resultat[len(resultat) - len(contenu):]:
                    morceau.lien = adresse
            elif balise in (_w("smartTag"), _w("ins"),
                            _w("customXml"), _w("moveTo"), _w("bdo"), _w("dir")):
                resultat += self.morceaux(enfant, herite, images)
            elif balise == _w("sdt"):
                contenu = enfant.find(_w("sdtContent"))
                if contenu is not None:
                    resultat += self.morceaux(contenu, herite, images)
        return resultat

    def _run(self, run, herite: dict, images: list | None) -> Ligne:
        rpr = run.find(_w("rPr"))
        proprietes = dict(herite)
        style_texte = _val(rpr.find(_w("rStyle"))) if rpr is not None else None
        for style in self._chaine(style_texte):
            proprietes.update(style["texte"])
        proprietes.update(self._texte_rpr(rpr))
        if rpr is not None and _vrai(rpr.find(_w("vanish"))):
            return []  # texte masqué
        morceau = Morceau("", *self._apparence(proprietes))
        textes: list[str] = []
        for enfant in run:
            balise = enfant.tag
            if balise == _w("fldChar"):
                self._champ(_val(enfant, "fldCharType"), textes)
            elif balise == _w("instrText"):
                if self.champs and not self.champs[-1]["resultat"]:
                    self.champs[-1]["code"] += enfant.text or ""
            elif any(champ["remplace"] for champ in self.champs):
                continue  # le texte gardé par Word (« 1 ») : remplacé par le vrai numéro
            elif balise == _w("t"):
                textes.append(enfant.text or "")
            elif balise in (_w("tab"), _w("ptab")):
                textes.append("\t")
            elif balise == _w("br") and _val(enfant, "type") == "page":
                textes.append("\f")
            elif balise in (_w("br"), _w("cr")):
                textes.append("\n")
            elif balise == _w("noBreakHyphen"):
                textes.append("-")
            elif balise == _w("sym"):
                code = _val(enfant, "char") or ""
                if re.fullmatch(r"[0-9A-Fa-f]{1,5}", code):
                    textes.append(symbole_lisible(chr(int(code, 16))))
            elif balise == f"{{{MC}}}AlternateContent":
                # Le même dessin en deux versions : la récente si elle est là, sinon l'ancienne.
                choix = enfant.find(f"{{{MC}}}Choice")
                version = choix if choix is not None and len(choix) else enfant.find(
                    f"{{{MC}}}Fallback")
                for dessin in version if version is not None else []:
                    self._dessin(dessin, images)
            elif balise in (_w("drawing"), _w("pict"), _w("object")):
                self._dessin(enfant, images)
            elif balise in (_w("footnoteReference"), _w("endnoteReference")):
                textes.append(self._appel_de_note(enfant, balise == _w("endnoteReference")))
                morceau.position = morceau.position or "exposant"
            elif balise in (_w("footnoteRef"), _w("endnoteRef")) and self.numero_note:
                textes.append(self.numero_note)  # le numéro, au début du texte de la note
                morceau.position = morceau.position or "exposant"
        texte = "".join(textes)
        if (morceau.police or "").lower() in _POLICES_SYMBOLES:
            # Symbol et Wingdings rangent leurs dessins sur des codes privés : on les traduit,
            # et le texte prend la police ordinaire du document.
            texte, morceau.police = symbole_lisible(texte), None
        return [morceau.copie(texte)] if texte else []

    @staticmethod
    def _apparence(proprietes: dict) -> tuple:
        return (proprietes.get("gras", False), proprietes.get("italique", False),
                proprietes.get("souligne", False), proprietes.get("police"),
                proprietes.get("taille"), proprietes.get("couleur"), proprietes.get("position"))

    def _adresse(self, lien: str | None) -> str | None:
        """L'adresse d'un lien, seulement vers le Web ou une adresse e-mail."""
        relation = self.part.rels.get(lien) if lien else None
        adresse = getattr(relation, "target_ref", None) if relation is not None else None
        if relation is None or not relation.is_external or not isinstance(adresse, str):
            return None
        adresse = adresse.strip()
        return adresse if adresse.lower().startswith(_LIENS_SURS) and len(adresse) < 2000 else None

    def _dessin(self, dessin, images: list | None) -> None:
        """Une image, ou une zone de texte : son texte suit le paragraphe, dans un cadre de la
        largeur de la zone."""
        if images is not None:
            images += self._images(dessin)
        if self.dans_zone:
            return
        for contenu in dessin.iter(_w("txbxContent")):
            if any(a.tag == _w("txbxContent") for a in contenu.iterancestors()):
                continue  # une zone dans une zone : lue avec la première
            sauve = self.blocs, self.vides_en_attente, self.zones_texte
            self.blocs, self.vides_en_attente, self.zones_texte = [], [], []
            try:
                self.conteneur(contenu)
                lus = [b for b in self.blocs if not isinstance(b, SautDePage)]
            finally:
                self.blocs, self.vides_en_attente, self.zones_texte = sauve
            texte: Ligne = []
            for bloc in lus:
                if isinstance(bloc, Titre | Paragraphe | Puce) and bloc.morceaux:
                    texte += ([Morceau("\n")] if texte else []) + bloc.morceaux
            if not texte:
                self.zones_texte += lus  # seulement des images ou des tableaux
                continue
            cadre = Tableau([[nettoyer(texte)]], bordures=_zone_bordee(dessin))
            taille = _taille_dessin(dessin) or _taille_forme(contenu)
            if taille:
                cadre.largeurs = [taille[0]]
            self.zones_texte.append(cadre)

    def _notes_xml(self, document) -> dict[str, dict[str, object]]:
        """Les notes de bas de page et de fin, par numéro interne."""
        from docx.oxml import parse_xml

        notes: dict[str, dict[str, object]] = {"footnote": {}, "endnote": {}}
        for relation in document.part.rels.values():
            genre = relation.reltype.rsplit("/", 1)[-1][:-1]  # footnotes -> footnote
            if genre not in notes or relation.is_external:
                continue
            try:
                racine = parse_xml(relation.target_part.blob)
            except Exception:  # noqa: BLE001, S112 - des notes illisibles n'empêchent rien
                continue
            for note in racine.findall(_w(genre)):
                if (_val(note, "type") or "normal") == "normal":
                    notes[genre][_val(note, "id") or ""] = note
        return notes

    def _appel_de_note(self, reference, de_fin: bool) -> str:
        """Le numéro affiché là où la note est appelée ; la note est lue et gardée."""
        genre = "endnote" if de_fin else "footnote"
        self.compte_notes[genre] += 1
        rang = self.compte_notes[genre]
        numero = _romain(rang).lower() if de_fin else str(rang)
        note = self.notes_xml[genre].get(_val(reference, "id") or "")
        if note is None or self.numero_note is not None:
            return numero
        sauve_champs, self.champs, self.numero_note = self.champs, [], numero
        try:
            paragraphes = []
            for p in note.iter(_w("p")):
                ppr = p.find(_w("pPr"))
                style = _val(ppr.find(_w("pStyle"))) if ppr is not None else None
                style = style if style in self.styles else self.defaut_paragraphe
                ligne = nettoyer(self.morceaux(p, self._texte_du_style(style), None))
                if ligne:
                    paragraphes.append(ligne)
        finally:
            self.champs, self.numero_note = sauve_champs, None
        (self.notes_fin if de_fin else self.notes_en_attente).append(Note(numero, paragraphes))
        return numero

    def notes_de_fin(self) -> None:
        """Les notes de fin, à la fin du document, après un trait."""
        if self.notes_en_attente:  # appelées dans un tableau : rangées dans le dernier bloc
            for bloc in reversed(self.blocs):
                if isinstance(bloc, Titre | Paragraphe | Puce):
                    bloc.notes += self.notes_en_attente
                    break
            self.notes_en_attente = []
        if self.notes_fin:
            self.blocs.append(Paragraphe([Morceau("Notes", gras=True)]))
            for note in self.notes_fin:
                for index, ligne in enumerate(note.paragraphes or [[]]):
                    if index == 0 and not (ligne and ligne[0].texte.startswith(note.numero)):
                        ligne = [Morceau(note.numero, position="exposant"), Morceau(" "), *ligne]
                    self.blocs.append(Paragraphe(ligne))

    def _jeton(self, code: str) -> str:
        """Dans un en-tête ou un pied : { PAGE } et { NUMPAGES } deviennent des numéros."""
        if not self.dans_zone:
            return ""
        mot = (code.split() or [""])[0].upper()
        return {"PAGE": CHAMP_PAGE, "NUMPAGES": CHAMP_PAGES, "SECTIONPAGES": CHAMP_PAGES}.get(
            mot, "")

    def _champ(self, genre: str | None, textes: list[str]) -> None:
        """Un champ de Word : début, code, séparation, texte affiché, fin."""
        if genre == "begin":
            self.champs.append({"code": "", "resultat": False, "remplace": False})
        elif genre in ("separate", "end") and self.champs:
            champ = self.champs[-1] if genre == "separate" else self.champs.pop()
            if not champ["resultat"]:
                champ["resultat"] = True
                jeton = self._jeton(champ["code"])
                if jeton:
                    textes.append(jeton)
                    champ["remplace"] = True

    def _images(self, element) -> list[Image]:
        trouvees = []
        for dessin in [element, *element.iter(f"{{{WP}}}inline", f"{{{WP}}}anchor")]:
            if dessin is element and dessin.tag == _w("drawing"):
                continue  # ses images sont dans <wp:inline> ou <wp:anchor>, avec leur taille
            liens = [b.get(f"{{{R}}}embed") for b in dessin.iter(f"{{{A}}}blip")]
            liens += [i.get(f"{{{R}}}id") for i in dessin.iter(f"{{{V}}}imagedata")]
            taille = _taille_dessin(dessin)
            for lien in filter(None, liens[:1]):
                partie = self.part.related_parts.get(lien)
                image = self.image_verifiee(partie.blob) if partie is not None else None
                if image:
                    if taille:
                        image.largeur_mm, image.hauteur_mm = taille
                    trouvees.append(image)
        return trouvees

    def tableau(self, tbl) -> None:
        tableau = Tableau()
        proprietes = tbl.find(_w("tblPr"))
        style = _val(proprietes.find(_w("tblStyle"))) if proprietes is not None else None
        colonnes = [_points(_val(c, "w")) for c in tbl.findall(f"{_w('tblGrid')}/{_w('gridCol')}")]
        if colonnes and all(c and c > 0 for c in colonnes):
            tableau.largeurs = [c * 25.4 / 72 for c in colonnes]
        # Les bordures : celles du style du tableau, puis celles du tableau lui-même.
        cotes: dict = {}
        for etape in self._chaine(style):
            cotes.update(etape.get("bordures") or {})
        if proprietes is not None:
            cotes.update(_bordures(proprietes.find(_w("tblBorders"))) or {})
        visibles = [c for c in cotes.values() if c is not None]
        tableau.bordures = bool(visibles)
        if visibles:
            tableau.trait, tableau.couleur_trait = visibles[0]
        reglages = {"retrait": 0.0, "marge": 108 / 20}  # Word : 0,19 cm autour du texte
        for etape in self._chaine(style):
            reglages.update(etape.get("tableau") or {})
        reglages.update(_reglages_tableau(proprietes))
        tableau.marge_cellule = reglages["marge"] * 25.4 / 72
        # Avant Word 2013, c'est le texte de la première colonne qui s'aligne sur la marge.
        decalage = reglages["marge"] if self.compatibilite < 15 else 0
        tableau.retrait = (reglages["retrait"] - decalage) * 25.4 / 72
        jc = _val(proprietes.find(_w("jc"))) if proprietes is not None else None
        tableau.alignement = _ALIGNEMENTS.get(jc or "")
        for ligne in tbl.iter(_w("tr")):
            if ligne.getparent() is not tbl:
                continue  # une ligne d'un tableau dans une cellule : lue avec sa cellule
            cellules = []
            for cellule in ligne.findall(_w("tc")):
                position = (len(tableau.lignes), len(cellules))
                tcpr = cellule.find(_w("tcPr"))
                if tcpr is not None:
                    portee = _val(tcpr.find(_w("gridSpan")))
                    if portee and portee.isdigit() and int(portee) > 1:
                        tableau.portees[position] = int(portee)
                    fond = _val(tcpr.find(_w("shd")), "fill")
                    if fond and re.fullmatch(r"[0-9A-Fa-f]{6}", fond) and fond.upper() != "FFFFFF":
                        tableau.fonds[position] = fond.upper()
                morceaux: Ligne = []
                for p in cellule.iter(_w("p")):
                    if morceaux:
                        morceaux.append(Morceau("\n"))
                    ppr = p.find(_w("pPr"))
                    style = _val(ppr.find(_w("pStyle"))) if ppr is not None else None
                    morceaux += self.morceaux(p, self._texte_du_style(
                        style if style in self.styles else self.defaut_paragraphe), None)
                morceaux = [m.copie(m.texte.replace("\f", "\n")) for m in morceaux]
                cellules.append(nettoyer(morceaux))
            if cellules:
                tableau.lignes.append(cellules)
        if tableau.lignes:
            self.blocs.append(tableau)


_TAQUETS = {"left": "gauche", "start": "gauche", "center": "centre", "right": "droite",
            "end": "droite", "decimal": "decimal"}


def _couper_pages(morceaux: Ligne) -> list[Ligne]:
    """Coupe le paragraphe à chaque saut de page (« \\f »)."""
    parties: list[Ligne] = [[]]
    for morceau in morceaux:
        for index, texte in enumerate(morceau.texte.split("\f")):
            if index:
                parties.append([])
            if texte:
                parties[-1].append(morceau.copie(texte))
    return [nettoyer(partie) for partie in parties]


def _reglages_tableau(proprietes) -> dict:
    """Retrait du tableau et marge gauche des cellules, en points, s'ils sont écrits."""
    if proprietes is None:
        return {}
    reglages = {}
    retrait = proprietes.find(_w("tblInd"))
    if retrait is not None and _val(retrait, "type") in (None, "dxa"):
        if (valeur := _points(_val(retrait, "w"))) is not None:
            reglages["retrait"] = valeur
    marge = proprietes.find(f"{_w('tblCellMar')}/{_w('left')}")
    if marge is None:
        marge = proprietes.find(f"{_w('tblCellMar')}/{_w('start')}")
    if marge is not None and _val(marge, "type") in (None, "dxa"):
        if (valeur := _points(_val(marge, "w"))) is not None and valeur >= 0:
            reglages["marge"] = valeur
    return reglages


def _bordures(element) -> dict | None:
    """Les côtés d'un <w:tblBorders> : (épaisseur en points, couleur), ou None s'il n'y en a pas."""
    if element is None:
        return None
    cotes: dict = {}
    for cote in element:
        nom = cote.tag.rsplit("}", 1)[-1]
        if _val(cote) in ("nil", "none", None):
            cotes[nom] = None
            continue
        taille = _val(cote, "sz")
        couleur = _val(cote, "color")
        epaisseur = int(taille) / 8 if taille and taille.isdigit() and int(taille) else 0.5
        couleur = couleur.upper() if couleur and re.fullmatch(r"[0-9A-Fa-f]{6}", couleur) else None
        cotes[nom] = (max(0.25, min(epaisseur, 6.0)), None if couleur == "000000" else couleur)
    return cotes


def _zone_bordee(dessin) -> bool:
    """Une zone de texte a un cadre, sauf si son dessin dit qu'il n'y en a pas."""
    for forme in dessin.iter(f"{{{V}}}rect", f"{{{V}}}shape", f"{{{V}}}roundrect"):
        if (forme.get("stroked") or "").lower() in ("f", "false"):
            return False
    for trait in dessin.iter(f"{{{A}}}ln"):
        if trait.find(f"{{{A}}}noFill") is not None:
            return False
    return True


def _taille_forme(contenu) -> tuple[float, float] | None:
    """La taille d'une ancienne zone de texte (VML), d'après la forme qui la contient."""
    for ancetre in contenu.iterancestors():
        if ancetre.tag.startswith(f"{{{V}}}"):
            styles = dict(re.findall(r"([\w-]+)\s*:\s*([\d.]+)pt", ancetre.get("style") or ""))
            if "width" in styles and "height" in styles:
                return float(styles["width"]) * 25.4 / 72, float(styles["height"]) * 25.4 / 72
    return None


def _taille_dessin(dessin) -> tuple[float, float] | None:
    """La taille d'une image dans la page, en millimètres."""
    etendue = dessin.find(f"{{{WP}}}extent")
    if etendue is not None:
        largeur, hauteur = etendue.get("cx"), etendue.get("cy")
        if largeur and hauteur and largeur.isdigit() and hauteur.isdigit() and int(largeur):
            return int(largeur) / EMU_PAR_MM, int(hauteur) / EMU_PAR_MM
        return None
    for forme in dessin.iter(f"{{{V}}}shape", f"{{{V}}}rect"):  # les anciennes : « width:120pt »
        styles = dict(re.findall(r"([\w-]+)\s*:\s*([\d.]+)pt", forme.get("style") or ""))
        if "width" in styles and "height" in styles:
            return float(styles["width"]) * 25.4 / 72, float(styles["height"]) * 25.4 / 72
    return None


def _vrai_attribut(element, nom: str) -> bool:
    return _val(element, nom) in ("1", "true", "on")


def _formater(valeur: int, format_numero: str) -> str:
    if format_numero in ("lowerLetter", "upperLetter"):
        lettres = ""
        while valeur > 0:
            valeur, reste = divmod(valeur - 1, 26)
            lettres = chr(97 + reste) + lettres
        return lettres.upper() if format_numero == "upperLetter" else lettres
    if format_numero in ("lowerRoman", "upperRoman"):
        romain = _romain(valeur)
        return romain if format_numero == "upperRoman" else romain.lower()
    if format_numero == "decimalZero":
        return f"{valeur:02d}"
    return str(valeur)


def _romain(valeur: int) -> str:
    if not 0 < valeur < 4000:
        return str(valeur)
    resultat = ""
    for nombre, lettres in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"),
                            (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"),
                            (4, "IV"), (1, "I")):
        while valeur >= nombre:
            resultat += lettres
            valeur -= nombre
    return resultat
