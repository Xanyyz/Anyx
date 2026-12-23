"""Construit Anyx de bout en bout : icône, FFmpeg, licences, programme, puis installateur.

Usage :
    python installateur/construire.py                 FFmpeg déjà dans ressources/ffmpeg
    python installateur/construire.py --ffmpeg <dossier contenant ffmpeg.exe et ffprobe.exe>
    python installateur/construire.py --sans-installateur

Résultat, à la racine du projet : « Installer Anyx.exe » et A-LIRE.txt, à donner tels quels.
Le programme seul, pour les essais, est dans build/dist/Anyx/.
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

from anyx import __version__  # noqa: E402

RESSOURCES = RACINE / "installateur" / "ressources"
FFMPEG = RESSOURCES / "ffmpeg"
CONSTRUCTION = RACINE / "build"
LICENCES = CONSTRUCTION / "licences"
DIST = CONSTRUCTION / "dist"  # tout ce qui est intermédiaire reste dans build/
PROGRAMME = DIST / "Anyx"
# Ce qu'on donne, bien en vue à la racine du projet : l'installateur et A-LIRE.txt.
INSTALLATEUR = RACINE / "Installer Anyx.exe"
SITE = Path(sys.prefix) / "Lib" / "site-packages"

# Paquets livrés avec Anyx : nom affiché, dossier dist-info, licence.
PAQUETS = [
    ("pywebview", "pywebview", "BSD-3-Clause"),
    ("Pillow", "pillow", "MIT-CMU"),
    ("pypdfium2", "pypdfium2", "Apache-2.0 ou BSD-3-Clause, avec PDFium et ses composants"),
    ("mammoth", "mammoth", "BSD-2-Clause"),
    ("python-docx", "python_docx", "MIT"),
    ("fpdf2", "fpdf2", "LGPL-3.0"),
    ("fontTools", "fonttools", "MIT"),
    ("lxml", "lxml", "BSD-3-Clause"),
    ("defusedxml", "defusedxml", "PSF-2.0"),
    ("bottle", "bottle", "MIT"),
    ("pythonnet", "pythonnet", "MIT"),
    ("clr_loader", "clr_loader", "MIT"),
    ("cffi", "cffi", "MIT-0"),
    ("pycparser", "pycparser", "BSD-3-Clause"),
    ("typing_extensions", "typing_extensions", "PSF-2.0"),
    ("PyInstaller (programme de démarrage)", "pyinstaller", "GPL-2.0 avec une exception"),
]
# Paquets sans fichier de licence : on note ce que dit leur fiche et où lire le texte complet.
SANS_FICHIER = {
    "odfpy": ("Apache-2.0, GPL-2.0 ou LGPL-2.1 au choix (Anyx retient Apache-2.0). "
              "Copyright Søren Roug, European Environment Agency.",
              "https://github.com/eea/odfpy"),
    "cobble": ("BSD-2-Clause. Copyright Michael Williamson.",
               "https://github.com/mwilliamson/python-cobble"),
    "proxy_tools": ("MIT. Copyright Armin Ronacher, adapté par Jonathan Tushman.",
                    "https://github.com/jtushman/proxy_tools"),
    "Microsoft WebView2 (bibliothèques fournies avec pywebview)": (
        "Licence du SDK WebView2 de Microsoft (BSD-3-Clause). Copyright Microsoft Corporation.",
        "https://www.nuget.org/packages/Microsoft.Web.WebView2/License"),
}


def etape(texte: str) -> None:
    print(f"\n== {texte}", flush=True)


def trouver_ffmpeg(dossier: Path | None) -> Path:
    """Le dossier qui contient ffmpeg.exe et ffprobe.exe (et leurs DLL, pour une version shared)."""
    candidats = [dossier] if dossier else [FFMPEG]
    if not dossier and shutil.which("ffmpeg"):
        candidats.append(Path(shutil.which("ffmpeg")).parent)
    for candidat in candidats:
        if candidat and all((candidat / nom).is_file() for nom in ("ffmpeg.exe", "ffprobe.exe")):
            return candidat
    raise SystemExit("ffmpeg.exe et ffprobe.exe introuvables. Indique leur dossier avec --ffmpeg.")


def preparer_ffmpeg(source: Path) -> tuple[str, str]:
    """Copie FFmpeg dans ressources/ffmpeg, sans le modifier. Renvoie version et configuration.

    Seuls ffmpeg.exe, ffprobe.exe et leurs DLL sont copiés : ffplay ne sert pas à Anyx.
    """
    if source.resolve() != FFMPEG.resolve():
        if FFMPEG.exists():
            shutil.rmtree(FFMPEG)
        FFMPEG.mkdir(parents=True)
        for fichier in [source / "ffmpeg.exe", source / "ffprobe.exe", *source.glob("*.dll")]:
            shutil.copy2(fichier, FFMPEG / fichier.name)
        # La licence et la liste des composants sont souvent un cran plus haut que bin/.
        for nom in ("LICENSE", "LICENSE.txt", "README.txt"):
            for dossier in (source, source.parent):
                if (dossier / nom).is_file():
                    shutil.copy2(dossier / nom, FFMPEG / nom)
                    break
    lignes = subprocess.run([str(FFMPEG / "ffmpeg.exe"), "-hide_banner", "-version"],
                            capture_output=True, text=True, check=True).stdout.splitlines()
    version = lignes[0].removeprefix("ffmpeg version ").split(" Copyright")[0]
    configuration = next((ligne for ligne in lignes if ligne.startswith("configuration:")), "")
    return version, configuration


def rassembler_licences(version_ffmpeg: str, configuration: str) -> None:
    if LICENCES.exists():
        shutil.rmtree(LICENCES)
    LICENCES.mkdir(parents=True)
    shutil.copy2(RACINE / "LICENSE", LICENCES / "Anyx-GPL-3.0.txt")
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", LICENCES / "Python-PSF.txt")
    shutil.copy2(RACINE / "anyx" / "web" / "licences" / "tabler-icons.txt",
                 LICENCES / "Tabler-Icons-MIT.txt")
    resume = ["Logiciels livrés avec Anyx et leur licence", "=" * 44, "",
              f"Anyx {__version__} : GPL-3.0 ou plus récente (Anyx-GPL-3.0.txt)",
              "Python : PSF (Python-PSF.txt)", "Tabler Icons : MIT (Tabler-Icons-MIT.txt)",
              f"FFmpeg {version_ffmpeg} : GPL-3.0 (dossier FFmpeg)"]
    for nom, dossier, licence in PAQUETS:
        infos = sorted(SITE.glob(f"{dossier}-*.dist-info"))
        if not infos:
            raise SystemExit(f"Paquet introuvable : {dossier}")
        textes = [p for p in infos[-1].rglob("*") if p.is_file() and
                  re.search(r"(?i)licen[cs]e|copying|notice", str(p.relative_to(infos[-1])))]
        if not textes:
            raise SystemExit(f"Aucun texte de licence pour {dossier}")
        destination = LICENCES / nom.split(" ")[0]
        for texte in textes:
            relatif = texte.relative_to(infos[-1])
            parties = relatif.parts[1:] if relatif.parts[0] == "licenses" else relatif.parts
            cible = destination.joinpath(*parties)
            cible.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(texte, cible)
        version = infos[-1].name.removeprefix(f"{dossier}-").removesuffix(".dist-info")
        resume.append(f"{nom} {version} : {licence} (dossier {destination.name})")
    for nom, (licence, adresse) in SANS_FICHIER.items():
        resume.append(f"{nom} : {licence} Texte complet : {adresse}")
    ffmpeg = LICENCES / "FFmpeg"
    ffmpeg.mkdir()
    for nom in ("LICENSE", "LICENSE.txt", "README.txt"):
        if (FFMPEG / nom).is_file():
            shutil.copy2(FFMPEG / nom, ffmpeg / ("LICENSE" if nom.startswith("LICENSE") else nom))
    (ffmpeg / "CONFIGURATION.txt").write_text(configuration + "\n", encoding="utf-8")
    (ffmpeg / "CODE-SOURCE.txt").write_text(code_source_ffmpeg(version_ffmpeg), encoding="utf-8")
    (LICENCES / "LISEZ-MOI.txt").write_text("\n".join(resume) + "\n", encoding="utf-8")


def code_source_ffmpeg(version: str) -> str:
    """Où trouver le code source exact de ce FFmpeg, comme le demande la GPL."""
    commit = re.search(r"-g([0-9a-f]{7,40})", version)
    if commit:  # construit depuis le dépôt Git, par exemple par BtbN
        source = (f"- FFmpeg, commit {commit.group(1)} : "
                  f"https://github.com/FFmpeg/FFmpeg/tree/{commit.group(1)}")
    else:
        numero = version.split("-")[0].lstrip("n")
        source = f"- FFmpeg {numero} : https://ffmpeg.org/releases/ffmpeg-{numero}.tar.xz"
    if "gyan" in version:
        recette = "https://www.gyan.dev/ffmpeg/builds/ (liste des composants : README.txt)"
    else:
        recette = "https://github.com/BtbN/FFmpeg-Builds (scripts qui fixent chaque composant)"
    return f"""FFmpeg fourni avec Anyx
=======================

Version exacte : {version}
ffmpeg.exe, ffprobe.exe et leurs bibliothèques (DLL) sont livrés tels quels, sans modification,
comme programmes séparés. Anyx les lance avec une liste d'arguments ; il ne les intègre pas à son
propre code.

Licence : GNU GPL version 3 (fichier LICENSE). Ce programme contient notamment x264 (H.264).
Options de construction exactes : CONFIGURATION.txt.

Code source de cette version :
{source}
- Bibliothèques ajoutées et façon de les assembler : {recette}

Si tu reçois Anyx de quelqu'un et que tu veux ce code source, demande-le à cette personne :
elle doit pouvoir te le fournir pendant trois ans, comme le demande la GPL.
"""


def fichier_version() -> Path:
    """Les informations affichées dans les propriétés du programme, sous Windows."""
    nombres = [*map(int, __version__.split(".")), 0]
    chemin = CONSTRUCTION / "version.txt"
    CONSTRUCTION.mkdir(exist_ok=True)
    chemin.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={tuple(nombres)}, prodvers={tuple(nombres)}),
  kids=[
    StringFileInfo([StringTable("040C04B0", [
      StringStruct("CompanyName", "Anyx"),
      StringStruct("FileDescription", "Anyx, convertisseur de fichiers"),
      StringStruct("FileVersion", "{__version__}"),
      StringStruct("ProductName", "Anyx"),
      StringStruct("ProductVersion", "{__version__}"),
      StringStruct("LegalCopyright", "GPL-3.0 ou plus récente"),
      StringStruct("OriginalFilename", "Anyx.exe")])]),
    VarFileInfo([VarStruct("Translation", [0x040C, 1200])])
  ]
)
""", encoding="utf-8")
    return chemin


def construire_programme() -> None:
    fichier_version()
    if PROGRAMME.exists():
        shutil.rmtree(PROGRAMME)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(DIST), "--workpath", str(CONSTRUCTION / "pyinstaller"),
                    str(RACINE / "installateur" / "anyx.spec")], cwd=RACINE, check=True)
    shutil.copytree(LICENCES, PROGRAMME / "licences")


def trouver_iscc() -> Path | None:
    import os

    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("ProgramFiles", "")):
        for chemin in (Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe",
                       Path(base) / "Inno Setup 6" / "ISCC.exe"):
            if chemin.is_file():
                return chemin
    trouve = shutil.which("ISCC")
    return Path(trouve) if trouve else None


def construire_installateur() -> Path:
    iscc = trouver_iscc()
    if iscc is None:
        raise SystemExit("Inno Setup 6 introuvable : winget install JRSoftware.InnoSetup")
    subprocess.run([str(iscc), f"/DVersion={__version__}", f"/DRacine={RACINE}",
                    str(RACINE / "installateur" / "anyx.iss")], check=True)
    return INSTALLATEUR


def taille(chemin: Path) -> str:
    octets = chemin.stat().st_size if chemin.is_file() else sum(
        p.stat().st_size for p in chemin.rglob("*") if p.is_file())
    return f"{octets / 1024 / 1024:.0f} Mo"


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("--ffmpeg", type=Path, help="dossier de ffmpeg.exe et ffprobe.exe")
    options.add_argument("--sans-installateur", action="store_true")
    arguments = options.parse_args()

    etape("Icône")
    subprocess.run([sys.executable, str(RACINE / "installateur" / "creer_icone.py")], check=True)
    etape("FFmpeg")
    version, configuration = preparer_ffmpeg(trouver_ffmpeg(arguments.ffmpeg))
    print(f"FFmpeg {version}")
    etape("Licences")
    rassembler_licences(version, configuration)
    etape("Programme (PyInstaller)")
    construire_programme()
    print(f"{PROGRAMME.relative_to(RACINE)} : {taille(PROGRAMME)}")
    if not arguments.sans_installateur:
        etape("Installateur (Inno Setup)")
        installateur = construire_installateur()
        shutil.copy2(RACINE / "installateur" / "A-LIRE.txt", RACINE / "A-LIRE.txt")
        print(f"{installateur.relative_to(RACINE)} : {taille(installateur)}")


if __name__ == "__main__":
    main()
