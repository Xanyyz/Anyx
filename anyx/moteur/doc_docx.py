"""Lire un DOCX directement, sans passer par du HTML : pour garder ce que Word montre.

Les polices (y compris celles du thème, comme Aptos), les tailles, les couleurs, le gras,
l'italique, le souligné, l'alignement des paragraphes et les vrais symboles des listes
(« - », « o », « a) »…) sont lus en suivant l'héritage des styles de Word :
réglages du document, puis style du paragraphe, puis style du texte, puis le texte lui-même.
"""

import re

from .doc_modele import (
    Bloc,
    Espacement,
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

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
V = "urn:schemas-microsoft-com:vml"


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
    lecteur.conteneur(document.element.body)
    return lecteur.blocs, lecteur.page(document.element.body)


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
        self._lire_styles(document)
        self.tabulation = self._tabulation(document)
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
        return resultat

    def _espacement(self, style: str | None, ppr, liste: tuple[str, int] | None) -> Espacement:
        """Réglages du document, puis du style, puis du niveau de liste, puis du paragraphe."""
        valeurs = dict(self.defauts_espace)
        for etape in self._chaine(style):
            valeurs.update(etape["espace"])
        if liste is not None:
            niveaux = self.listes.get(liste[0]) or {}
            reglage = niveaux.get(liste[1]) or niveaux.get(0)
            if reglage is not None:
                valeurs.update(reglage["espace"])
        valeurs.update(self._espace_ppr(ppr))
        return Espacement(style=style or "", **valeurs)

    def page(self, corps) -> Page | None:
        """Format et marges de la dernière section, en millimètres."""
        section = corps.find(_w("sectPr"))
        if section is None:
            return None
        taille, marges = section.find(_w("pgSz")), section.find(_w("pgMar"))

        def mm(element, attribut: str, defaut: float) -> float:
            valeur = _points(_val(element, attribut)) if element is not None else None
            return round(valeur / 72 * 25.4, 2) if valeur and valeur > 0 else defaut

        page = Page(mm(taille, "w", 210), mm(taille, "h", 297), mm(marges, "top", 22),
                    mm(marges, "bottom", 22), mm(marges, "left", 25), mm(marges, "right", 25))
        utile = (page.largeur - page.gauche - page.droite, page.hauteur - page.haut - page.bas)
        if min(utile) < 20:
            return None  # des marges qui ne laissent pas de place : on garde la page habituelle
        return page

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

    def paragraphe(self, p) -> None:
        ppr = p.find(_w("pPr"))
        style = _val(ppr.find(_w("pStyle"))) if ppr is not None else None
        style = style if style in self.styles else self.defaut_paragraphe
        images: list[Image] = []
        texte_du_style = self._texte_du_style(style)
        morceaux = nettoyer(self.morceaux(p, texte_du_style, images))
        liste = self._numpr(ppr.find(_w("numPr")) if ppr is not None else None)
        liste = liste or self._reglage(style, "liste")
        liste = liste if liste and liste[0] != "0" else None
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
        if morceaux:
            jc = _val(ppr.find(_w("jc"))) if ppr is not None else None
            jc = jc or self._reglage(style, "jc")
            alignement = _ALIGNEMENTS.get(jc or "", None) if jc else self.defaut_alignement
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
        self.blocs += images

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
            elif balise in (_w("hyperlink"), _w("smartTag"), _w("ins"), _w("fldSimple"),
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
        morceau = Morceau("", proprietes.get("gras", False), proprietes.get("italique", False),
                          proprietes.get("souligne", False), proprietes.get("police"),
                          proprietes.get("taille"), proprietes.get("couleur"))
        textes: list[str] = []
        for enfant in run:
            balise = enfant.tag
            if balise == _w("t"):
                textes.append(enfant.text or "")
            elif balise == _w("tab"):
                textes.append("\t")
            elif balise in (_w("br"), _w("cr")):
                textes.append("\n")
            elif balise == _w("noBreakHyphen"):
                textes.append("-")
            elif balise == _w("sym"):
                code = _val(enfant, "char") or ""
                if re.fullmatch(r"[0-9A-Fa-f]{1,5}", code):
                    textes.append(symbole_lisible(chr(int(code, 16))))
            elif balise in (_w("drawing"), _w("pict"), _w("object")) and images is not None:
                images += self._images(enfant)
        texte = "".join(textes)
        if (morceau.police or "").lower() in _POLICES_SYMBOLES:
            # Symbol et Wingdings rangent leurs dessins sur des codes privés : on les traduit,
            # et le texte prend la police ordinaire du document.
            texte, morceau.police = symbole_lisible(texte), None
        return [morceau.copie(texte)] if texte else []

    def _images(self, element) -> list[Image]:
        liens = [b.get(f"{{{R}}}embed") for b in element.iter(f"{{{A}}}blip")]
        liens += [i.get(f"{{{R}}}id") for i in element.iter(f"{{{V}}}imagedata")]
        trouvees = []
        for lien in filter(None, liens):
            partie = self.part.related_parts.get(lien)
            image = self.image_verifiee(partie.blob) if partie is not None else None
            if image:
                trouvees.append(image)
        return trouvees

    def tableau(self, tbl) -> None:
        tableau = Tableau()
        for ligne in tbl.iter(_w("tr")):
            if ligne.getparent() is not tbl:
                continue  # une ligne d'un tableau dans une cellule : lue avec sa cellule
            cellules = []
            for cellule in ligne.findall(_w("tc")):
                morceaux: Ligne = []
                for p in cellule.iter(_w("p")):
                    if morceaux:
                        morceaux.append(Morceau("\n"))
                    ppr = p.find(_w("pPr"))
                    style = _val(ppr.find(_w("pStyle"))) if ppr is not None else None
                    morceaux += self.morceaux(p, self._texte_du_style(
                        style if style in self.styles else self.defaut_paragraphe), None)
                cellules.append(nettoyer(morceaux))
            if any(cellules):
                tableau.lignes.append(cellules)
        if tableau.lignes:
            self.blocs.append(tableau)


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
