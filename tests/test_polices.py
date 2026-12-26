"""Polices de Word (Aptos…) prêtées à LibreOffice pour les PDF."""

import re
import zipfile
from pathlib import Path

import docx
import pytest
from docx.shared import Pt

from anyx.moteur import documents, polices
from tests.test_cas_limites import lancer


def creer_docx_aptos(chemin: Path) -> Path:
    """Comme un document tout neuf de Word 365 : du texte en Aptos, et du gras."""
    document = docx.Document()
    document.styles["Normal"].font.name = "Aptos"
    document.styles["Normal"].font.size = Pt(11)
    paragraphe = document.add_paragraph()
    paragraphe.add_run("Amnésie :").bold = True
    document.add_paragraph("Lobe temporal", style="List Bullet")
    document.save(chemin)
    return chemin


def test_noms_des_polices_d_un_docx(tmp_path):
    noms = polices.polices_du_document(creer_docx_aptos(tmp_path / "cours.docx"))
    assert "aptos" in noms


def test_noms_des_polices_d_un_odt(tmp_path):
    chemin = tmp_path / "cours.odt"
    with zipfile.ZipFile(chemin, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", (
            '<office:font-face-decls><style:font-face style:name="Aptos Display" '
            'svg:font-family="&apos;Aptos Display&apos;"/></office:font-face-decls>'))
    assert "aptos display" in polices.polices_du_document(chemin)


def test_fichier_illisible_aucune_police(tmp_path):
    (tmp_path / "abime.docx").write_bytes(b"pas une archive")
    assert polices.polices_du_document(tmp_path / "abime.docx") == set()


def test_seules_les_polices_du_document_sont_pretees(tmp_path, monkeypatch):
    nuage = tmp_path / "FontCache" / "4" / "CloudFonts"
    for famille, nom in (("Aptos", "1.ttf"), ("Aptos", "2.TTF"), ("Aptos Display", "3.ttf"),
                         ("PT Sans", "4.ttf"), ("Aptos", "lisez-moi.txt")):
        (nuage / famille).mkdir(parents=True, exist_ok=True)
        (nuage / famille / nom).write_bytes(b"police")
    monkeypatch.setattr(polices, "dossiers_office", lambda: [nuage])
    noms = [f.name for f in polices.fichiers_a_preter({"aptos", "calibri"})]
    assert noms == ["1.ttf", "2.TTF"]


def test_polices_rendues_meme_si_la_conversion_echoue(tmp_path, monkeypatch):
    journal: list[tuple[str, str]] = []

    class FauxGdi:
        def AddFontResourceExW(self, chemin, _drapeaux, _reserve):  # noqa: N802 (nom Windows)
            journal.append(("prêtée", Path(chemin).name))
            return 1

        def RemoveFontResourceExW(self, chemin, _drapeaux, _reserve):  # noqa: N802
            journal.append(("rendue", Path(chemin).name))
            return 1

    monkeypatch.setattr(polices, "_gdi", FauxGdi())
    monkeypatch.setattr(polices, "fichiers_a_preter", lambda _noms: [Path("a.ttf"), Path("b.ttf")])
    with pytest.raises(RuntimeError), polices.pretees(tmp_path / "x.docx") as nombre:
        assert nombre == 2
        raise RuntimeError("LibreOffice a planté")
    assert journal == [("prêtée", "a.ttf"), ("prêtée", "b.ttf"),
                       ("rendue", "a.ttf"), ("rendue", "b.ttf")]


@pytest.mark.skipif(documents.trouver_soffice() is None, reason="LibreOffice non installé")
@pytest.mark.skipif(not polices.fichiers_a_preter({"aptos"}), reason="Aptos absente d'Office")
def test_docx_en_aptos_reste_en_aptos_dans_le_pdf(tmp_path):
    """Le défaut signalé : sans les polices de Word, du Times pour Aptos et du Bodoni en gras."""
    sortie = tmp_path / "Convertis"
    sortie.mkdir()
    source = creer_docx_aptos(tmp_path / "cours.docx")
    _moteur, _ajout, bilan = lancer([source], sortie, {"cours.docx": "PDF"})
    assert bilan["reussis"] == 1
    contenu = (sortie / "cours.pdf").read_bytes()
    noms = {n.split(b"+")[-1].decode() for n in re.findall(rb"/BaseFont\s*/([^\s/>\]]+)", contenu)}
    assert {"Aptos", "Aptos-Bold"} <= noms, noms
