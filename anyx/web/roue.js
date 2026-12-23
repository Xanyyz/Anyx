// Dessin de la roue. Elle s'adapte toute seule de 3 à 8 parts.
"use strict";

window.Roue = (() => {
  const SVG = "http://www.w3.org/2000/svg";
  const C = 195, R_EXT = 172, R_INT = 102, ESPACE = 3; // 3 px de chaque côté : 6 px entre deux parts
  const SORTIE = 8; // la part choisie sort de la roue
  const R_ANNEAU = 137, EPAISSEUR = 70; // pendant la conversion, de 102 à 172
  const CIRCONFERENCE = 2 * Math.PI * R_ANNEAU;
  const R_TEXTE = (R_EXT + R_INT) / 2;

  const point = (r, a) => `${C + r * Math.cos(a)} ${C + r * Math.sin(a)}`;

  function angles(index, total) {
    const pas = (2 * Math.PI) / total;
    const milieu = -Math.PI / 2 + index * pas; // la première part est en haut
    return { milieu, debut: milieu - pas / 2, fin: milieu + pas / 2 };
  }

  function tracerPart(index, total) {
    const { debut, fin } = angles(index, total);
    const e = ESPACE / R_EXT, i = ESPACE / R_INT;
    return `M${point(R_EXT, debut + e)}
      A${R_EXT} ${R_EXT} 0 0 1 ${point(R_EXT, fin - e)}
      L${point(R_INT, fin - i)}
      A${R_INT} ${R_INT} 0 0 0 ${point(R_INT, debut + i)} Z`;
  }

  function element(nom, attributs = {}, parent = null) {
    const el = document.createElementNS(SVG, nom);
    for (const [cle, valeur] of Object.entries(attributs)) el.setAttribute(cle, valeur);
    if (parent) parent.append(el);
    return el;
  }

  function degrades(svg) {
    const defs = element("defs", {}, svg);
    const choisie = element("linearGradient", { id: "degrade-part", x1: 0, y1: 0, x2: 1, y2: 1 }, defs);
    element("stop", { offset: 0, class: "degrade-bouton-debut" }, choisie);
    element("stop", { offset: 1, class: "degrade-bouton-fin" }, choisie);
    // En unités de la zone de dessin : le dégradé suit tout l'anneau, pas un seul tracé.
    const anneau = element("linearGradient", {
      id: "degrade-anneau", gradientUnits: "userSpaceOnUse", x1: 23, y1: 23, x2: 367, y2: 367,
    }, defs);
    element("stop", { offset: 0, class: "degrade-debut" }, anneau);
    element("stop", { offset: 1, class: "degrade-fin" }, anneau);
  }

  function vider(svg) {
    svg.replaceChildren();
    degrades(svg);
  }

  // --- Les écrans --------------------------------------------------------------

  function depot(svg) {
    vider(svg);
    svg.setAttribute("class", "roue mode-depot");
    element("circle", { class: "depot-anneau", cx: C, cy: C, r: R_EXT - 1 }, svg);
    element("circle", { class: "depot-centre", cx: C, cy: C, r: R_INT }, svg);
  }

  /**
   * Les parts d'un fichier. options : formats, choisi, libelle(f), etiquette, surChoix(f),
   * surApercu(f | null). Au clavier : Tab entre dans la roue, les
   * flèches passent d'une part à l'autre, Entrée ou Espace choisit.
   */
  function choix(svg, options, apparition) {
    vider(svg);
    svg.setAttribute("class", `roue mode-choix${apparition ? " apparition" : ""}`);
    const groupe = element("g", { role: "radiogroup", "aria-label": options.etiquette }, svg);
    const parts = options.formats.map((format, index) => {
      const { milieu } = angles(index, options.formats.length);
      const part = element("g", {
        class: "part",
        role: "radio",
        "aria-label": options.libelle(format),
        "data-format": format,
        "data-dx": Math.cos(milieu) * SORTIE,
        "data-dy": Math.sin(milieu) * SORTIE,
      }, groupe);
      element("path", { d: tracerPart(index, options.formats.length) }, part);
      const texte = element("text", {
        x: C + R_TEXTE * Math.cos(milieu),
        y: C + R_TEXTE * Math.sin(milieu),
        "text-anchor": "middle",
        "dominant-baseline": "central",
      }, part);
      texte.textContent = options.libelle(format);

      part.addEventListener("click", () => options.surChoix(format));
      part.addEventListener("pointerenter", () => options.surApercu(format));
      part.addEventListener("pointerleave", () => options.surApercu(null));
      part.addEventListener("focus", () => options.surApercu(format));
      part.addEventListener("blur", () => options.surApercu(null));
      return part;
    });
    marquer(svg, options.choisi);

    groupe.addEventListener("keydown", (evenement) => {
      const sens = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[evenement.key];
      const actuelle = parts.indexOf(document.activeElement);
      if (sens && actuelle >= 0) {
        evenement.preventDefault();
        const suivante = parts[(actuelle + sens + parts.length) % parts.length];
        parts.forEach((p) => p.setAttribute("tabindex", p === suivante ? 0 : -1));
        suivante.focus();
      } else if ((evenement.key === "Enter" || evenement.key === " ") && actuelle >= 0) {
        evenement.preventDefault();
        options.surChoix(parts[actuelle].dataset.format);
      }
    });
    return parts;
  }

  /** Change la part choisie sans tout redessiner : elle sort de la roue en 180 ms. */
  function marquer(svg, format) {
    for (const part of svg.querySelectorAll(".part")) {
      const choisie = part.dataset.format === format;
      part.classList.toggle("choisie", choisie);
      part.setAttribute("aria-checked", String(choisie));
      part.setAttribute("tabindex", choisie ? 0 : -1);
      part.style.transform = choisie ? `translate(${part.dataset.dx}px, ${part.dataset.dy}px)` : "";
    }
  }

  function anneau(svg, pourcentage, complet) {
    let remplissage = svg.querySelector(".anneau-rempli");
    if (!remplissage) {
      vider(svg);
      svg.setAttribute("class", "roue mode-anneau");
      const attributs = { cx: C, cy: C, r: R_ANNEAU, "stroke-width": EPAISSEUR, fill: "none" };
      element("circle", { ...attributs, class: "anneau-fond" }, svg);
      remplissage = element("circle", {
        ...attributs,
        class: "anneau-rempli",
        "stroke-dasharray": CIRCONFERENCE,
        transform: `rotate(-90 ${C} ${C})`, // on part du haut
      }, svg);
      remplissage.style.strokeDashoffset = `${CIRCONFERENCE}`; // vide au départ
      remplissage.getBoundingClientRect(); // fixe ce départ avant la première transition
    }
    const p = complet ? 100 : Math.max(0, Math.min(100, pourcentage));
    // Par le style et non l'attribut : la transition CSS donne un remplissage continu.
    remplissage.style.strokeDashoffset = `${CIRCONFERENCE * (1 - p / 100)}`;
  }

  return { tracerPart, depot, choix, marquer, anneau };
})();
