# Anyx

[![Tests](https://github.com/Xanyyz/Anyx/actions/workflows/tests.yml/badge.svg)](https://github.com/Xanyyz/Anyx/actions/workflows/tests.yml)

Convertisseur de fichiers pour Windows. On dépose ses fichiers, on choisit le format sur la roue,
et c'est converti, sans rien envoyer sur Internet.

**[Télécharger Anyx pour Windows](https://github.com/Xanyyz/Anyx/releases/latest)**
(`Installer Anyx.exe`, dans « Assets »). Les nouveautés de chaque version sont dans
[`CHANGELOG.md`](CHANGELOG.md).

![Anyx avec une image, une vidéo, un son et un document à convertir](docs/capture.png)

## Installer Anyx

1. Télécharge **`Installer Anyx.exe`** (lien ci-dessus), puis double-clique dessus.
   Si on t'a donné le dossier d'Anyx, il est à la racine du dossier.
2. Si Windows affiche « Windows a protégé votre ordinateur » : clique sur
   « Informations complémentaires », puis sur « Exécuter quand même ».
   L'installateur n'est pas signé, c'est pour cela que Windows prévient.
3. Clique sur « Installer ». Anyx s'ouvre tout seul quelques secondes plus tard.

Pas besoin d'être administrateur. Un raccourci est créé sur le Bureau et dans le menu Démarrer.
Il faut Windows 10 (version 1809 ou plus récente) ou Windows 11.

Si tu as récupéré Anyx avec Git, `Installer Anyx.exe` n'est pas inclus, car il est trop lourd :
télécharge-le avec le lien ci-dessus, ou fabrique-le comme expliqué plus bas.

Pour désinstaller : Paramètres > Applications > Applications installées > Anyx > Désinstaller.
Les fichiers déjà convertis ne sont jamais supprimés.

## Ce qu'Anyx convertit

| Type | Fichiers acceptés | Formats proposés |
| --- | --- | --- |
| Images | PNG, JPEG, WebP, GIF, BMP, TIFF, ICO | PNG, JPEG, WebP, GIF, BMP, TIFF, ICO, PDF |
| Vidéos | MP4, MKV, MOV, AVI, WebM | MP4, MKV, MOV, AVI, WebM, GIF, MP3, WAV |
| Sons | MP3, WAV, FLAC, AAC, OGG, M4A | MP3, WAV, FLAC, AAC, OGG, M4A |
| Documents | DOCX, ODT, HTML, TXT | DOCX, ODT, HTML, TXT, PDF |
| PDF | PDF | PNG, JPEG (une image par page), TXT |

- Jusqu'à 10 fichiers à la fois, de types mélangés.
- Trois façons d'ajouter des fichiers : les glisser dans la fenêtre, cliquer sur « Ajouter des fichiers »,
  ou faire un clic droit sur des fichiers dans l'Explorateur, puis « Envoyer vers » > « Anyx ».
  Sous Windows 11, « Envoyer vers » est dans « Afficher d'autres options ».
- Le format réel est lu dans le fichier : une image PNG nommée `.jpg` est bien reconnue comme PNG.
- Trois niveaux de qualité : basse, moyenne, haute.
- Les fichiers d'origine ne sont jamais modifiés, et aucun fichier existant n'est écrasé :
  si `photo.png` existe déjà, le résultat s'appelle `photo (1).png`.
- Documents en PDF : si Microsoft Word est installé, Anyx lui demande de faire le PDF, sans
  fenêtre. Le résultat est alors exactement celui de Word. Sinon, LibreOffice (gratuit) s'il est
  installé. Sinon, Anyx convertit seul, en gardant la mise en page : polices, couleurs,
  espacements, listes, tabulations, tableaux, images, sauts de page, en-têtes et pieds de page
  avec les numéros, notes de bas de page, liens, pages en paysage et colonnes.
  Rien de tout cela n'est obligatoire.

## Comment ça marche

- **Le vrai format d'abord.** Anyx lit le début de chaque fichier pour savoir ce qu'il est
  vraiment, sans se fier à son extension, puis ne propose que les conversions possibles.
- **Images, vidéos et sons** : Pillow pour les images, FFmpeg pour les vidéos et les sons,
  pypdfium2 pour les PDF. Une conversion annulée s'arrête tout de suite, et un fichier à moitié
  écrit n'est jamais laissé : tout est écrit à côté, puis renommé une fois fini.
- **Documents en PDF, par ordre de préférence** : Microsoft Word, piloté sans fenêtre et lancé
  en avance pour que ce soit rapide ; sinon LibreOffice, à qui Anyx prête le temps de la
  conversion les polices d'Office qu'il ne voit pas (Aptos) ; sinon Anyx lui-même, en Python.
- **Sans Word ni LibreOffice**, Anyx lit le DOCX ou l'ODT comme Word et LibreOffice le font :
  il suit l'héritage des styles (réglages du document, puis styles, puis texte), retrouve les
  fichiers des polices sur le PC, calcule la hauteur des lignes à partir des mesures de chaque
  police, et reproduit des règles de mise en page que Word ne documente pas, par exemple :
  entre deux paragraphes, Word garde le plus grand des deux espaces, LibreOffice les additionne.
  Chaque règle a été vérifiée en comparant, au dixième de millimètre près, les PDF d'Anyx à ceux
  que Word et LibreOffice font des mêmes documents. Les tests refont ces comparaisons.

## Limites connues

Sans Word ni LibreOffice, ce qui n'est pas encore reproduit :

- les zones de texte et les images « flottantes » sont placées sous leur paragraphe, et non à
  l'endroit exact où elles flottent dans la page ;
- les formes dessinées (flèches, cadres décoratifs), les graphiques, SmartArt et équations ;
- les tableaux dans les cellules d'un tableau, et le texte mélangé de plusieurs polices dans une
  même cellule (la cellule prend la police de son début) ;
- les numéros de page qui repartent de 1 à une nouvelle section ;
- les notes de fin sont rangées à la fin du document, sous un titre « Notes ».

Avec Word installé, tout cela est fait par Word lui-même.

## Vie privée

Tout se passe sur l'ordinateur : aucun fichier n'est envoyé sur Internet. Pas de compte, pas de
statistiques, pas de publicité. Anyx note ses erreurs dans un journal, `%APPDATA%\Anyx\journal.log`.
Ce journal reste sur l'ordinateur, mais il contient des noms de fichiers : relis-le avant de le partager.

## Développer Anyx

Il faut Python 3.13.

| Commande | Effet |
| --- | --- |
| `py -m venv .venv` | Crée l'environnement Python du projet |
| `.venv\Scripts\activate` | L'active |
| `pip install -r requirements.txt` | Installe les bibliothèques |
| `python -m anyx` | Lance Anyx (`set ANYX_DEBUG=1` pour les outils de développement) |
| `pytest` | Lance les tests |
| `ruff check .` | Vérifie le code |

FFmpeg : Anyx utilise celui de `installateur\ressources\ffmpeg\` s'il y est, sinon celui du PATH.

### Organisation du code

Trois couches séparées : l'interface, le pont et le moteur.

- `anyx/web/` : l'interface en HTML, CSS et JavaScript. Elle ne touche jamais au disque.
  Couleurs dans `theme.css`, textes dans `textes.js`, roue dans `roue.js`.
- `anyx/api.py` : le pont, c'est-à-dire les seules fonctions que l'interface peut appeler.
- `anyx/moteur/` : analyse des fichiers, file d'attente, conversions (Pillow, FFmpeg, pypdfium2,
  documents), noms de sortie sans écrasement.
- `anyx/canal.py` : « Envoyer vers » quand Anyx est déjà ouvert : le second lancement passe
  ses fichiers à la fenêtre ouverte.
- `anyx/formats.py` : la table des formats, lue à la fois par l'interface et par le moteur.
- `tests/` : les tests automatiques, dont un par cas limite (`tests/test_cas_limites.py`).
- `installateur/` : tout ce qui sert à fabriquer l'installateur.
- `docs/` : la capture d'écran de ce README.
- `.github/workflows/tests.yml` : à chaque envoi sur GitHub, la vérification du code et les tests
  tournent sur un Windows tout neuf, sans Word ni LibreOffice.

Réglages et journal : `%APPDATA%\Anyx\`.

### Fabriquer l'installateur

Il faut Inno Setup 6 :

```
winget install JRSoftware.InnoSetup --scope user
python installateur\construire.py --ffmpeg <dossier contenant ffmpeg.exe, ffprobe.exe et leurs DLL>
```

L'option `--ffmpeg` ne sert que la première fois : FFmpeg est ensuite gardé dans
`installateur\ressources\ffmpeg\`. Le script dessine l'icône, copie FFmpeg sans le modifier,
rassemble les licences de tout ce qui est livré, crée le programme avec PyInstaller, puis
l'installateur avec Inno Setup. Il dépose `Installer Anyx.exe` et `A-LIRE.txt` à la racine.
Tout le reste va dans `build\`.

Pour vérifier qu'il ne manque rien au programme installé, sur n'importe quel PC :

```
"%LOCALAPPDATA%\Programs\Anyx\Anyx.exe" --verifier rapport.json
```

Anyx convertit alors de petits fichiers de test vers chaque format, puis écrit le résultat dans
`rapport.json`. Il ne touche à aucun autre fichier.

Numéro de version dans `anyx/__init__.py` et `pyproject.toml` : 1.0.1 pour une correction,
1.1.0 pour une nouveauté. Chaque version est décrite dans `CHANGELOG.md`.

### Publier une version

Sur GitHub, « Releases » > « Draft a new release », un tag `v` suivi du numéro (`v1.5.0`),
le texte de la version tiré de `CHANGELOG.md`, et `Installer Anyx.exe` en pièce jointe.

## Licence

Anyx est un logiciel libre, sous licence GPL 3 ou plus récente (fichier `LICENSE`).
Il est livré avec FFmpeg (GPL 3) et d'autres logiciels libres. Leur liste et leurs licences sont
dans Anyx, sous « À propos » > « Voir les licences ».
