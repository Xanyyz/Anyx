"""Table unique des formats. La roue et le moteur la lisent tous les deux."""

from dataclasses import dataclass


@dataclass(frozen=True)
class TypeFichier:
    nom: str
    sources: tuple[str, ...]
    cibles: tuple[str, ...]  # dans l'ordre de la roue, en partant du haut
    defaut: str  # format présélectionné
    repli: str | None  # présélectionné si le fichier est déjà au format par défaut
    libreoffice: bool = False  # toutes ses conversions passent par LibreOffice


TYPES: dict[str, TypeFichier] = {
    "image": TypeFichier(
        "image",
        ("PNG", "JPEG", "WEBP", "GIF", "BMP", "TIFF", "ICO"),
        ("PNG", "JPEG", "WEBP", "GIF", "BMP", "TIFF", "ICO", "PDF"),
        "PNG",
        "JPEG",
    ),
    "video": TypeFichier(
        "video",
        ("MP4", "MKV", "MOV", "AVI", "WEBM"),
        ("MP4", "MKV", "MOV", "AVI", "WEBM", "GIF", "MP3", "WAV"),
        "MP4",
        "WEBM",
    ),
    "audio": TypeFichier(
        "audio",
        ("MP3", "WAV", "FLAC", "AAC", "OGG", "M4A"),
        ("MP3", "WAV", "FLAC", "AAC", "OGG", "M4A"),
        "MP3",
        "WAV",
    ),
    "document": TypeFichier(
        "document",
        ("DOCX", "ODT", "TXT", "HTML"),
        ("DOCX", "ODT", "TXT", "HTML", "PDF"),
        "PDF",
        None,
        libreoffice=True,
    ),
    "pdf": TypeFichier("pdf", ("PDF",), ("PNG", "JPEG", "TXT"), "PNG", None),
}

# Extension du fichier déposé -> format. Sert de premier indice : le contenu réel décide.
EXTENSIONS: dict[str, str] = {
    "png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "webp": "WEBP", "gif": "GIF",
    "bmp": "BMP", "tif": "TIFF", "tiff": "TIFF", "ico": "ICO",
    "mp4": "MP4", "mkv": "MKV", "mov": "MOV", "avi": "AVI", "webm": "WEBM",
    "mp3": "MP3", "wav": "WAV", "flac": "FLAC", "aac": "AAC", "ogg": "OGG", "m4a": "M4A",
    "docx": "DOCX", "odt": "ODT", "txt": "TXT", "html": "HTML", "htm": "HTML",
    "pdf": "PDF",
}  # fmt: skip

_EXTENSION_SORTIE = {"JPEG": "jpg", "TIFF": "tiff"}
_LIBELLES = {"WEBP": "WebP", "WEBM": "WebM"}


def type_du_format(format_source: str) -> str | None:
    """Type auquel appartient un format source. Un PDF est toujours du type « pdf »."""
    for type_fichier in TYPES.values():
        if format_source in type_fichier.sources:
            return type_fichier.nom
    return None


def cibles_possibles(type_nom: str, format_source: str) -> list[str]:
    """Formats proposés sur la roue : tous sauf le format d'origine."""
    return [c for c in TYPES[type_nom].cibles if c != format_source]


def cible_par_defaut(type_nom: str, format_source: str) -> str:
    type_fichier = TYPES[type_nom]
    if type_fichier.defaut != format_source:
        return type_fichier.defaut
    return type_fichier.repli or cibles_possibles(type_nom, format_source)[0]


def extension_sortie(format_cible: str) -> str:
    return _EXTENSION_SORTIE.get(format_cible, format_cible.lower())


def libelle(format_nom: str) -> str:
    """Nom affiché à l'écran (WebP plutôt que WEBP)."""
    return _LIBELLES.get(format_nom, format_nom)
