"""Trouver les programmes externes (FFmpeg, ffprobe), les lancer et les arrêter."""

import functools
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

journal = logging.getLogger(__name__)

SANS_FENETRE = subprocess.CREATE_NO_WINDOW


def dossier_ressources() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "ressources"
    return Path(__file__).resolve().parents[2] / "installateur" / "ressources"


@functools.cache
def chemin_outil(nom: str) -> Path | None:
    """ffmpeg.exe ou ffprobe.exe : d'abord celui fourni avec Anyx, sinon celui du PATH."""
    fourni = dossier_ressources() / "ffmpeg" / f"{nom}.exe"  # à côté de ses DLL
    if fourni.is_file():
        return fourni
    if getattr(sys, "frozen", False):
        return None  # la version installée n'utilise que ses propres outils
    trouve = shutil.which(nom)  # pratique en développement
    return Path(trouve) if trouve else None


def arreter(processus: subprocess.Popen) -> None:
    """Arrête un processus et ses processus enfants, puis attend qu'il soit fermé."""
    if processus.poll() is not None:
        return
    taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
    try:
        subprocess.run(
            [str(taskkill), "/T", "/F", "/PID", str(processus.pid)],
            capture_output=True, creationflags=SANS_FENETRE, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        journal.warning("taskkill a échoué, arrêt direct du processus %s", processus.pid)
    if processus.poll() is None:
        processus.kill()
    try:
        processus.wait(5)
    except subprocess.TimeoutExpired:
        journal.error("Le processus %s ne s'arrête pas", processus.pid)
