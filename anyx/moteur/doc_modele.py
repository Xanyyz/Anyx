"""Un document simple, commun à tous les formats : titres, paragraphes, listes, tableaux, images.

Chaque format est lu vers ce modèle, puis écrit à partir de lui. C'est ce qui permet de
convertir les documents sans Word ni LibreOffice. La mise en page est simplifiée, mais les
polices, tailles, couleurs, alignements et symboles de puces du document sont gardés.
"""

from dataclasses import dataclass, field


@dataclass
class Morceau:
    """Un bout de texte avec la même mise en forme. « \\n » est un retour à la ligne."""

    texte: str
    gras: bool = False
    italique: bool = False
    souligne: bool = False
    police: str | None = None  # « Aptos » ; None : la police par défaut de l'écrivain
    taille: float | None = None  # en points
    couleur: str | None = None  # « 1F4EE0 » ; None : noir

    def apparence(self) -> tuple:
        return (self.gras, self.italique, self.souligne, self.police, self.taille, self.couleur)

    def copie(self, texte: str) -> "Morceau":
        return Morceau(texte, *self.apparence())


Ligne = list[Morceau]
ALIGNEMENTS = ("centre", "droite", "justifie")  # None : à gauche


@dataclass
class Espacement:
    """Les espacements d'un paragraphe, en points, tels que Word les a réglés.
    Absents (None sur le bloc), l'écrivain choisit des espacements simples."""

    avant: float = 0
    apres: float = 0
    interligne: float = 1.0  # multiple de l'interligne simple
    interligne_pt: float | None = None  # interligne fixe, en points, s'il est imposé
    gauche: float = 0  # retrait du texte
    suspendu: float = 0  # une puce se place à gauche - suspendu
    premiere_ligne: float = 0  # retrait de la première ligne (négatif : suspendu)
    style: str = ""
    contextuel: bool = False  # pas d'espace entre deux paragraphes du même style
    # Les lignes vides juste avant : (avant, après, hauteur fixe ou None, taille × interligne,
    # police), en points.
    vides: list[tuple[float, float, float | None, float, str | None]] = field(
        default_factory=list)
    tabulation: float = 36.0  # taquets par défaut : après une puce, le texte va au suivant


@dataclass
class Page:
    """Format et marges de la page, en millimètres."""

    largeur: float = 210
    hauteur: float = 297
    haut: float = 22
    bas: float = 22
    gauche: float = 25
    droite: float = 25


@dataclass
class Titre:
    niveau: int  # 1 à 6
    morceaux: Ligne
    alignement: str | None = None
    espacement: Espacement | None = None


@dataclass
class Paragraphe:
    morceaux: Ligne
    alignement: str | None = None
    espacement: Espacement | None = None


@dataclass
class Puce:
    """Un élément de liste. Les listes imbriquées ont un niveau plus grand."""

    morceaux: Ligne
    niveau: int = 0
    numero: int | None = None  # None : liste à puces
    symbole: str | None = None  # affiché devant : « o », « - », « a) »… Sinon « • » ou « 1. »
    alignement: str | None = None
    espacement: Espacement | None = None


@dataclass
class Tableau:
    lignes: list[list[Ligne]] = field(default_factory=list)

    @property
    def colonnes(self) -> int:
        return max((len(ligne) for ligne in self.lignes), default=0)


@dataclass
class Image:
    donnees: bytes  # PNG ou JPEG, déjà vérifié par Pillow
    largeur: int
    hauteur: int


@dataclass
class Code:
    texte: str


Bloc = Titre | Paragraphe | Puce | Tableau | Image | Code


def texte_de(morceaux: Ligne) -> str:
    return "".join(m.texte for m in morceaux)


def nettoyer(morceaux: Ligne) -> Ligne:
    """Fusionne les morceaux voisins de même style et retire les espaces en trop aux bords."""
    resultat: Ligne = []
    for morceau in morceaux:
        if not morceau.texte:
            continue
        precedent = resultat[-1] if resultat else None
        if precedent and precedent.apparence() == morceau.apparence():
            precedent.texte += morceau.texte
        else:
            resultat.append(morceau.copie(morceau.texte))
    if resultat:
        resultat[0].texte = resultat[0].texte.lstrip(" ")
        resultat[-1].texte = resultat[-1].texte.rstrip(" ")
    return [m for m in resultat if m.texte]
