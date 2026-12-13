"""Tests SA-41 : stockage des fichiers (sans base)."""
import io

import pytest

from app.services.documents.storage import FichierInvalide, StockageDocuments, nom_propre


@pytest.fixture
def stockage(tmp_path):
    return StockageDocuments(tmp_path, taille_max_octets=1000)


def test_nom_propre_retire_chemin_et_accents():
    assert nom_propre("../../etc/Fiche tarifs é.pdf") == "Fiche_tarifs_e.pdf"
    assert nom_propre("C:\\Users\\x\\a b.txt") == "a_b.txt"
    assert nom_propre("") == "document"


def test_enregistrement_et_empreinte(stockage, tmp_path):
    f = stockage.enregistrer(io.BytesIO(b"Frais : 200 DT"), "fiche.txt", 7, 1)
    assert f.chemin.startswith("7/v1-") and f.chemin.endswith(".txt")
    assert f.type_mime == "text/plain" and f.taille_octets == 14 and len(f.sha256) == 64
    assert (tmp_path / f.chemin).read_bytes() == b"Frais : 200 DT"
    assert not list((tmp_path / "7").glob("*.part"))  # pas de fichier temporaire oublié


@pytest.mark.parametrize(
    "contenu, nom, message",
    [
        (b"abc", "image.png", "Format non accepté"),
        (b"", "vide.txt", "vide"),
        (b"pas un pdf", "faux.pdf", "PDF valide"),
        (b"x" * 1001, "gros.txt", "trop volumineux"),
    ],
)
def test_fichiers_refuses(stockage, tmp_path, contenu, nom, message):
    with pytest.raises(FichierInvalide, match=message):
        stockage.enregistrer(io.BytesIO(contenu), nom, 1, 1)
    assert not list(tmp_path.rglob("*.part"))


def test_chemin_hors_stockage_refuse(stockage):
    with pytest.raises(FichierInvalide):
        stockage.chemin_absolu("../../etc/passwd")


def test_suppression_dossier(stockage, tmp_path):
    stockage.enregistrer(io.BytesIO(b"a"), "a.txt", 3, 1)
    stockage.enregistrer(io.BytesIO(b"b"), "b.md", 3, 2)
    stockage.supprimer_dossier(3)
    assert not (tmp_path / "3").exists()
