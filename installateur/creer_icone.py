"""Dessine installateur/ressources/anyx.ico d'après le logo de l'interface (anyx/web/index.html).

Usage : python installateur/creer_icone.py
Le logo est une roue de six parts et un X, en dégradé bleu vers violet, sur 64 × 64.
"""

import math
import re
from pathlib import Path

from PIL import Image, ImageDraw

RACINE = Path(__file__).resolve().parents[1]
PAGE = RACINE / "anyx" / "web" / "index.html"
THEME = RACINE / "anyx" / "web" / "theme.css"
ICONE = RACINE / "installateur" / "ressources" / "anyx.ico"
APERCU = RACINE / "installateur" / "ressources" / "anyx-256.png"

GRAND = 1024  # dessin à grande taille, puis réduction : des bords lisses
ECHELLE = GRAND / 64
CENTRE = 32
RAYON_EXTERIEUR, RAYON_INTERIEUR = 26, 16
TAILLES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def couleurs() -> tuple[str, str]:
    """Les deux couleurs du dégradé, lues dans theme.css : une seule source de vérité."""
    css = THEME.read_text(encoding="utf-8")
    debut = re.search(r"--degrade-icone-debut:\s*(#[0-9A-Fa-f]{6})", css)
    fin = re.search(r"--degrade-icone-fin:\s*(#[0-9A-Fa-f]{6})", css)
    if not debut or not fin:
        raise SystemExit("Couleurs du dégradé introuvables dans theme.css")
    return debut.group(1), fin.group(1)


def parts() -> list[tuple[float, float]]:
    """Angle de début et de fin de chaque part, d'après les tracés du logo."""
    html = PAGE.read_text(encoding="utf-8")
    roue = html[html.index('<g class="logo-roue">'):html.index("</g>")]
    angles = []
    motif = r'<path d="M([\d.]+) ([\d.]+)([aA])26 26 0 0 1\s*(-?[\d.]+)\s*(-?[\d.]+)'
    for x, y, lettre, bx, by in re.findall(motif, roue):
        x, y, bx, by = float(x), float(y), float(bx), float(by)
        if lettre == "a":  # « a » : fin de l'arc relative au départ ; « A » : absolue
            bx, by = x + bx, y + by
        debut = math.atan2(y - CENTRE, x - CENTRE)
        fin = math.atan2(by - CENTRE, bx - CENTRE)
        if fin < debut:
            fin += 2 * math.pi
        angles.append((debut, fin))
    if len(angles) != 6:
        raise SystemExit(f"Six parts attendues dans le logo, {len(angles)} trouvées")
    return angles


def point(rayon: float, angle: float) -> tuple[float, float]:
    return ((CENTRE + rayon * math.cos(angle)) * ECHELLE,
            (CENTRE + rayon * math.sin(angle)) * ECHELLE)


def masque() -> Image.Image:
    forme = Image.new("L", (GRAND, GRAND), 0)
    dessin = ImageDraw.Draw(forme)
    for debut, fin in parts():
        pas = [debut + (fin - debut) * i / 48 for i in range(49)]
        contour = [point(RAYON_EXTERIEUR, a) for a in pas]
        contour += [point(RAYON_INTERIEUR, a) for a in reversed(pas)]
        dessin.polygon(contour, fill=255)
    # Le X : deux traits de 6 unités aux bouts arrondis, de (26, 26) à (38, 38).
    epaisseur = 6 * ECHELLE
    for (x1, y1), (x2, y2) in (((26, 26), (38, 38)), ((38, 26), (26, 38))):
        a, b = (x1 * ECHELLE, y1 * ECHELLE), (x2 * ECHELLE, y2 * ECHELLE)
        dessin.line([a, b], fill=255, width=round(epaisseur))
        for cx, cy in (a, b):
            r = epaisseur / 2
            dessin.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
    return forme


def degrade(debut: str, fin: str) -> Image.Image:
    """Dégradé en diagonale, du coin haut gauche au coin bas droit."""
    rgb_debut = Image.new("RGB", (GRAND, GRAND), debut)
    rgb_fin = Image.new("RGB", (GRAND, GRAND), fin)
    dernier = 2 * (GRAND - 1)
    poids = bytes((x + y) * 255 // dernier for y in range(GRAND) for x in range(GRAND))
    return Image.composite(rgb_fin, rgb_debut, Image.frombytes("L", (GRAND, GRAND), poids))


def main() -> None:
    debut, fin = couleurs()
    logo = degrade(debut, fin).convert("RGBA")
    logo.putalpha(masque())
    ICONE.parent.mkdir(exist_ok=True)
    grande = logo.resize((256, 256), Image.Resampling.LANCZOS)
    grande.save(APERCU)
    grande.save(ICONE, sizes=[(t, t) for t in TAILLES])
    print(f"{ICONE.relative_to(RACINE)} : {', '.join(map(str, TAILLES))} pixels")


if __name__ == "__main__":
    main()
