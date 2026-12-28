# Réglages PyInstaller. Ne pas lancer directement : python installateur/construire.py
# Programme créé en dossier (--onedir), plus rapide à démarrer qu'un seul fichier.

import os

RACINE = os.path.dirname(SPECPATH)  # le dossier du projet, un cran au-dessus de installateur/
RESSOURCES = os.path.join(SPECPATH, "ressources")

from PyInstaller.utils.hooks import collect_data_files

a = Analysis(
    [os.path.join(SPECPATH, "lancer_anyx.py")],
    pathex=[RACINE],
    datas=[
        (os.path.join(RACINE, "anyx", "web"), "anyx/web"),
        # Le script qui fait convertir les documents par Word, s'il est installé.
        (os.path.join(RACINE, "anyx", "moteur", "word.ps1"), "anyx/moteur"),
        # FFmpeg reste un programme séparé, non modifié (licence GPL), avec ses DLL.
        (os.path.join(RESSOURCES, "ffmpeg", "*.exe"), "ressources/ffmpeg"),
        (os.path.join(RESSOURCES, "ffmpeg", "*.dll"), "ressources/ffmpeg"),
        # Modèle de document vide de python-docx, indispensable pour écrire un DOCX.
        *collect_data_files("docx"),
        *collect_data_files("fpdf"),
    ],
    # unittest reste : fpdf2 en a besoin pour écrire un PDF.
    excludes=["tkinter", "pydoc", "pytest", "PIL.ImageQt", "PIL.ImageTk"],
)
# PyInstaller recopie les DLL de FFmpeg à la racine, comme si Anyx en avait besoin : il n'en a pas
# besoin, seul ffmpeg.exe les charge, depuis son propre dossier. On retire ce doublon (190 Mo).
_DLL_FFMPEG = {nom.lower() for nom in os.listdir(os.path.join(RESSOURCES, "ffmpeg")) if nom.lower().endswith(".dll")}
a.binaries = [b for b in a.binaries
              if not (os.path.basename(b[0]).lower() in _DLL_FFMPEG and os.path.dirname(b[0]) == "")]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Anyx",
    icon=os.path.join(RESSOURCES, "anyx.ico"),
    version=os.path.join(RACINE, "build", "version.txt"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Anyx", upx=False)
