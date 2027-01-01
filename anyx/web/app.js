// Écrans et messages. Les noms de fichiers passent toujours par textContent, jamais innerHTML.
"use strict";

(() => {
  const T = window.TEXTES;
  const M = window.MESSAGES;
  const Roue = window.Roue;
  const $ = (id) => document.getElementById(id);
  const ICONES = { image: "image", video: "video", audio: "audio", document: "document", pdf: "pdf" };

  const etat = {
    ecran: "depot", // depot, choix, conversion, resultat
    fichiers: [],
    selection: null,
    apercu: null, // format survolé sur la roue
    dossier: "",
    qualite: "moyenne",
    theme: "sombre",
    libelles: {},
    version: "",
    module: false, // LibreOffice est-il installé ? Il améliore la mise en page des documents.
    total: 0,
    bilan: null,
    derniereAnnonce: -1,
    roueDessinee: "", // ce que la roue montre déjà, pour ne la redessiner qu'au besoin
  };

  let api = null;
  const libelle = (f) => etat.libelles[f] || f;
  // Un document sans LibreOffice reste dans la liste, mais il sera ignoré.

  // --- Démarrage : attendre pywebview avant d'appeler le pont ------------------

  window.addEventListener("pywebviewready", async () => {
    api = window.pywebview.api;
    const initial = await api.etat_initial();
    Object.assign(etat, {
      fichiers: initial.fichiers,
      dossier: initial.dossier,
      qualite: initial.qualite,
      theme: initial.theme,
      libelles: initial.libelles,
      version: initial.version,
      module: initial.module_documents,
    });
    etat.selection = etat.fichiers[0]?.id ?? null;
    etat.ecran = etat.fichiers.length ? "choix" : "depot";
    $("version-app").textContent = etat.version;
    appliquerTheme();
    afficher();
    // Fichiers donnés au lancement (« Envoyer vers ») et refusés : on dit pourquoi.
    if (initial.refus_depart) integrer(initial.refus_depart);
  });

  // --- Messages envoyés par Python ---------------------------------------------

  window.anyx = {
    recevoir(evenement, donnees) {
      if (evenement === "ajout") integrer(donnees);
      else if (evenement === "fichier") majFichier(donnees);
      else if (evenement === "fin") terminer(donnees);
    },
  };

  function integrer(resultat) {
    if (resultat.remplace) {
      etat.fichiers = [];
      etat.selection = null;
      etat.bilan = null;
    }
    // Un fichier reçu pendant l'ouverture peut aussi être dans l'état initial : jamais deux fois.
    etat.fichiers.push(...resultat.ajoutes.filter((f) => !etat.fichiers.some((g) => g.id === f.id)));
    if (!etat.fichiers.some((f) => f.id === etat.selection)) {
      etat.selection = resultat.ajoutes[0]?.id ?? etat.fichiers[0]?.id ?? null;
    }
    if (resultat.ajoutes.length && (etat.ecran === "depot" || etat.ecran === "resultat")) {
      etat.ecran = "choix";
    }
    const messages = resultat.refuses.map((r) => message(r.code, r.nom));
    if (resultat.en_trop) messages.push(M.trop_de_fichiers(resultat.en_trop));
    if (messages.length) bandeau(messages.join(" "));
    else if (resultat.ajoutes.length) bandeau(null);
    afficher();
  }

  function majFichier({ fichier, total }) {
    const i = etat.fichiers.findIndex((f) => f.id === fichier.id);
    if (i >= 0) etat.fichiers[i] = fichier;
    etat.total = total;
    annoncer(total);
    afficher();
  }

  function terminer(bilan) {
    if (bilan.annule) {
      etat.ecran = "choix";
      etat.fichiers.forEach((f) => { f.etat = "pret"; f.progression = 0; });
      bandeau(M.annulation());
    } else {
      etat.ecran = "resultat";
      etat.bilan = bilan;
      const messages = etat.fichiers.filter((f) => f.etat === "erreur")
        .map((f) => message(f.erreur, f.nom));
      if (messages.length) bandeau(messages.join(" "));
    }
    afficher();
  }

  function message(code, nom) {
    const fabrique = M[code] || M.inattendue;
    return fabrique(nom);
  }

  // --- Affichage -----------------------------------------------------------------

  function afficher() {
    document.body.dataset.ecran = etat.ecran;
    afficherListe();
    afficherCentre();
    afficherBas();
  }

  function afficherListe() {
    const n = etat.fichiers.length;
    $("compteur").textContent = T.compteur(n);
    $("liste-vide").hidden = n > 0;
    $("ajouter-liste").hidden = !(etat.ecran === "choix" && n < 10);
    $("fichiers").replaceChildren(...etat.fichiers.map(ligne));
  }

  function icone(nom, classe = "icone") {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", classe);
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", `icones.svg#${nom}`);
    svg.append(use);
    return svg;
  }

  function ligne(fichier) {
    const li = document.createElement("li");
    li.className = "ligne";
    const modifiable = etat.ecran === "choix";

    const carte = document.createElement("button");
    carte.type = "button";
    carte.className = "ligne-carte";
    carte.setAttribute("aria-current", String(modifiable && fichier.id === etat.selection));
    carte.disabled = !modifiable;
    carte.addEventListener("click", () => {
      etat.selection = fichier.id;
      afficher();
    });

    const nom = document.createElement("span");
    nom.className = "ligne-nom";
    nom.textContent = fichier.nom;
    nom.title = fichier.nom;

    const etiquette = document.createElement("span");
    etiquette.className = `ligne-etat ${fichier.etat}`;
    etiquette.textContent = T.etats[fichier.etat](libelle(fichier.cible));

    carte.append(icone(ICONES[fichier.type] || "document"), nom, etiquette);
    if (etat.ecran === "conversion") {
      const barre = document.createElement("span");
      barre.className = "ligne-barre";
      const fini = ["reussi", "erreur", "ignore", "annule"].includes(fichier.etat);
      barre.style.width = `${fini ? 100 : fichier.progression}%`;
      carte.append(barre);
    }
    li.append(carte);

    if (etat.ecran === "choix") {
      const croix = document.createElement("button");
      croix.type = "button";
      croix.className = "bouton-icone retirer";
      croix.setAttribute("aria-label", T.retirer(fichier.nom));
      croix.append(icone("croix"));
      croix.addEventListener("click", () => retirer(fichier.id));
      li.append(croix);
    }
    return li;
  }

  function afficherCentre() {
    const svg = $("roue");
    const centre = $("roue-centre");
    centre.dataset.mode = etat.ecran;
    // Un élément SVG n'a pas de propriété .hidden : on change l'attribut lui-même.
    $("coche").toggleAttribute("hidden", etat.ecran !== "resultat");
    $("appliquer-tous").hidden = true;
    $("recommencer").hidden = etat.ecran !== "resultat";
    $("conseil").hidden = true;

    if (etat.ecran === "depot") {
      dessiner("depot", () => Roue.depot(svg));
      centrer("", T.deposeIci, T.maximum);
    } else if (etat.ecran === "choix") {
      afficherChoix(svg);
    } else if (etat.ecran === "conversion") {
      dessiner("anneau", () => {});
      Roue.anneau(svg, etat.total);
      centrer("", `${etat.total} %`, T.enCours);
    } else if (etat.ecran === "resultat") {
      dessiner("anneau", () => {});
      Roue.anneau(svg, 100, true);
      centrer("", T.termine, T.bilan(etat.bilan.reussis, etat.bilan.total));
    }
  }

  function dessiner(cle, fabrique) {
    if (etat.roueDessinee !== cle) {
      fabrique();
      etat.roueDessinee = cle;
    }
  }

  function centrer(haut, principal, bas) {
    $("centre-haut").textContent = haut;
    $("centre-principal").textContent = principal;
    $("centre-bas").textContent = bas;
  }

  function afficherChoix(svg) {
    const fichier = selectionne();
    if (!fichier) return;
    // Anyx convertit les documents seul ; LibreOffice n'est qu'une suggestion.
    $("conseil").hidden = fichier.type !== "document" || etat.module;
    const cle = `choix:${fichier.id}:${fichier.cibles.join(",")}`;
    if (etat.roueDessinee !== cle) {
      Roue.choix(svg, {
        formats: fichier.cibles,
        choisi: fichier.cible,
        libelle,
        etiquette: T.choixFormats(fichier.nom),
        surChoix: (format) => choisir(fichier, format),
        surApercu: (format) => { etat.apercu = format; afficherCentre(); },
      }, true); // les parts apparaissent en fondu à chaque changement de fichier
      etat.roueDessinee = cle;
      etat.apercu = null;
    } else {
      Roue.marquer(svg, fichier.cible);
    }
    centrer(fichier.nom, libelle(etat.apercu || fichier.cible), "");

    const autres = etat.fichiers.filter(
      (f) => f.id !== fichier.id && f.type === fichier.type &&
        f.cible !== fichier.cible && f.cibles.includes(fichier.cible));
    const appliquer = $("appliquer-tous");
    appliquer.hidden = autres.length === 0; // visible seulement s'il change quelque chose
    appliquer.textContent = T.appliquerTous(libelle(fichier.cible), fichier.type);
  }

  function afficherBas() {
    $("dossier-chemin").textContent = cheminCourt(etat.dossier);
    $("dossier-chemin").title = etat.dossier;
    $("dossier-modifier").disabled = etat.ecran === "conversion";
    $("qualite").value = etat.qualite;
    $("qualite").disabled = etat.ecran === "conversion";

    const bouton = $("bouton-principal");
    bouton.disabled = false;
    if (etat.ecran === "depot") bouton.textContent = T.ajouter;
    if (etat.ecran === "choix") {
      bouton.textContent = T.convertir(etat.fichiers.length);
    }
    if (etat.ecran === "conversion") bouton.textContent = T.annuler;
    if (etat.ecran === "resultat") bouton.textContent = T.ouvrirDossier;
  }

  function cheminCourt(chemin) {
    const morceaux = chemin.split("\\").filter(Boolean);
    return morceaux.length > 2 ? morceaux.slice(-2).join("\\") : chemin;
  }

  function selectionne() {
    return etat.fichiers.find((f) => f.id === etat.selection) || etat.fichiers[0];
  }

  function bandeau(texte) {
    $("bandeau").hidden = !texte;
    $("bandeau-texte").textContent = texte || "";
  }

  function annoncer(total) {
    const palier = Math.floor(total / 25) * 25; // annoncé tous les 25 % seulement
    if (palier !== etat.derniereAnnonce) {
      etat.derniereAnnonce = palier;
      $("annonce").textContent = T.annonceProgression(palier);
    }
  }

  function appliquerTheme() {
    document.documentElement.dataset.theme = etat.theme;
    $("bouton-theme").textContent = etat.theme === "sombre" ? T.themeVersClair : T.themeVersSombre;
  }

  // --- Actions -----------------------------------------------------------------

  function choisir(fichier, cible) {
    fichier.cible = cible;
    etat.apercu = null;
    afficher();
  }

  async function retirer(id) {
    if (!(await api.retirer(id))) return;
    etat.fichiers = etat.fichiers.filter((f) => f.id !== id);
    if (etat.selection === id) etat.selection = etat.fichiers[0]?.id ?? null;
    if (!etat.fichiers.length) etat.ecran = "depot";
    afficher();
  }

  async function parcourir() {
    integrer(await api.parcourir());
  }

  async function convertir() {
    const demandes = etat.fichiers.map((f) => ({ id: f.id, cible: f.cible }));
    bandeau(null);
    etat.total = 0;
    etat.derniereAnnonce = -1;
    const reponse = await api.convertir(demandes, etat.qualite);
    if (reponse.erreur) {
      bandeau(message(reponse.erreur, ""));
      return;
    }
    // Si tout est déjà fini (images rapides), « fin » est peut-être arrivé avant cette ligne.
    if (etat.ecran !== "choix") return;
    etat.ecran = "conversion";
    etat.fichiers.forEach((f) => { if (f.etat === "pret") { f.etat = "attente"; f.progression = 0; } });
    afficher();
  }

  async function recommencer() {
    await api.vider();
    Object.assign(etat, { ecran: "depot", fichiers: [], selection: null, bilan: null });
    bandeau(null);
    afficher();
  }

  async function actionPrincipale() {
    if (etat.ecran === "depot") return parcourir();
    if (etat.ecran === "choix") return convertir();
    if (etat.ecran === "conversion") {
      $("bouton-principal").disabled = true;
      return api.annuler();
    }
    if (etat.ecran === "resultat") return api.ouvrir_dossier();
  }

  function ouvrirAPropos() {
    $("a-propos-version").textContent = T.version(etat.version);
    $("a-propos-outils").replaceChildren(...T.outils.map(([nom, licence]) => {
      const li = document.createElement("li");
      const n = document.createElement("span");
      n.textContent = nom;
      const l = document.createElement("span");
      l.className = "discret";
      l.textContent = licence;
      li.append(n, l);
      return li;
    }));
    $("a-propos").showModal();
  }

  // --- Branchements ------------------------------------------------------------

  function brancher() {
    $("titre-liste").textContent = T.fichiers;
    $("liste-vide").textContent = T.listeVide;
    $("ajouter-liste").textContent = T.ajouterCourt;
    $("dossier-titre").textContent = T.dossierSortie;
    $("dossier-modifier").textContent = T.modifier;
    $("qualite-titre").textContent = T.qualite;
    $("bandeau-fermer").textContent = T.fermer;
    $("recommencer").textContent = T.recommencer;
    $("conseil-texte").textContent = T.conseilLibreOffice;
    $("installer").textContent = T.installer;
    $("installer").addEventListener("click", () => api.installer_module());
    // Après l'installation de LibreOffice, Anyx le voit dès qu'on revient dans sa fenêtre.
    window.addEventListener("focus", async () => {
      if (!api || etat.module) return;
      etat.module = await api.module_documents();
      if (etat.module) afficher();
    });
    $("bouton-a-propos").setAttribute("aria-label", T.aPropos);
    $("bouton-a-propos").title = T.aPropos;
    $("a-propos-titre").textContent = T.aPropos;
    $("a-propos-texte").textContent = T.aProposTexte;
    $("a-propos-outils-titre").textContent = T.outilsUtilises;
    $("a-propos-journal").textContent = T.journal;
    $("a-propos-ouvrir-journal").textContent = T.ouvrirJournal;
    $("a-propos-ouvrir-journal").addEventListener("click", () => api.ouvrir_journal());
    $("a-propos-licences").textContent = T.licences;
    $("a-propos-licences").addEventListener("click", () => api.ouvrir_licences());
    $("a-propos-fermer").textContent = T.fermer;
    $("qualite").replaceChildren(...Object.entries(T.qualites).map(([valeur, texte]) => {
      const option = document.createElement("option");
      option.value = valeur;
      option.textContent = texte;
      return option;
    }));

    $("bouton-principal").addEventListener("click", actionPrincipale);
    $("ajouter-liste").addEventListener("click", parcourir);
    $("recommencer").addEventListener("click", recommencer);
    $("bandeau-fermer").addEventListener("click", () => bandeau(null));
    $("bouton-a-propos").addEventListener("click", ouvrirAPropos);
    $("qualite").addEventListener("change", (e) => {
      etat.qualite = e.target.value;
      api.enregistrer_qualite(etat.qualite);
    });
    $("dossier-modifier").addEventListener("click", async () => {
      const dossier = await api.choisir_dossier();
      if (dossier) { etat.dossier = dossier; afficherBas(); }
    });
    $("bouton-theme").addEventListener("click", () => {
      etat.theme = etat.theme === "sombre" ? "clair" : "sombre";
      appliquerTheme();
      api.enregistrer_theme(etat.theme);
    });
    $("appliquer-tous").addEventListener("click", () => {
      const modele = selectionne();
      etat.fichiers
        .filter((f) => f.type === modele.type && f.cibles.includes(modele.cible))
        .forEach((f) => { f.cible = modele.cible; });
      afficher();
    });

    // Python reçoit le dépôt. Ici, on ne fait que montrer que la fenêtre l'accepte.
    let profondeur = 0;
    document.addEventListener("dragenter", () => {
      profondeur++;
      if (etat.ecran !== "conversion") document.body.classList.add("survol-depot");
    });
    document.addEventListener("dragleave", () => {
      profondeur = Math.max(0, profondeur - 1);
      if (!profondeur) document.body.classList.remove("survol-depot");
    });
    document.addEventListener("drop", () => {
      profondeur = 0;
      document.body.classList.remove("survol-depot");
    });

    appliquerTheme();
    afficher();
  }

  brancher();
})();
