"""Tests SA-46 : découpage, embeddings et index FAISS (sans base ni modèle)."""
import numpy as np
import pytest

from app.services.vector.chunking import ExtractionError, decouper, empreinte, extraire_pages, nettoyer
from app.services.vector.embeddings import HashingEmbedder, creer_embedder, normaliser
from app.services.vector.faiss_store import FaissStore, IndexIncompatible


# ---------- Découpage ----------
def test_nettoyage_espaces_et_mots_coupes():
    assert nettoyer("Frais  d'ins-\ncription\r\n\n\n\nTotal : 5200 DT") == "Frais d'inscription\n\nTotal : 5200 DT"


def test_decoupage_taille_chevauchement_et_pages():
    phrase = "Les frais de la licence sont de 5200 DT par an. "
    pages = [(1, phrase * 30), (2, "Page deux courte.")]
    morceaux = decouper(pages, taille=300, chevauchement=60)
    assert all(len(m.contenu) <= 300 for m in morceaux)
    assert morceaux[-1].contenu == "Page deux courte." and morceaux[-1].page_start == 2
    assert {m.page_start for m in morceaux[:-1]} == {1}  # un passage ne déborde pas d'une page
    # chevauchement : la fin d'un passage est reprise au début du suivant
    assert morceaux[1].contenu.startswith(morceaux[0].contenu.split(". ")[-1].rstrip(".")[:20])


def test_decoupage_phrase_tres_longue_et_texte_court():
    long = "mot " * 400
    morceaux = decouper([(None, long)], taille=200, chevauchement=0)
    assert len(morceaux) >= 7 and all(len(m.contenu) <= 200 for m in morceaux)
    assert decouper([(None, "Court.")], 200, 20)[0].contenu == "Court."
    with pytest.raises(ValueError):
        decouper([(None, "x")], taille=50, chevauchement=10)


def test_empreinte_ignore_casse_et_espaces():
    assert empreinte("Frais  :  200 DT") == empreinte("frais : 200 dt")
    assert empreinte("200 DT") != empreinte("300 DT")


def test_extraction_txt_et_pdf(tmp_path):
    txt = tmp_path / "a.txt"
    txt.write_text("Bonjour\n\nFrais 200 DT", encoding="utf-8")
    assert extraire_pages(txt, "text/plain") == [(None, "Bonjour\n\nFrais 200 DT")]
    vide = tmp_path / "vide.txt"
    vide.write_text("   \n ", encoding="utf-8")
    with pytest.raises(ExtractionError, match="Aucun texte"):
        extraire_pages(vide, "text/plain")
    faux = tmp_path / "faux.pdf"
    faux.write_bytes(b"%PDF-1.4 casse")
    with pytest.raises(ExtractionError):
        extraire_pages(faux, "application/pdf")


def test_extraction_pdf_multipage(tmp_path):
    pypdf = pytest.importorskip("pypdf")
    reportlab = pytest.importorskip("reportlab.pdfgen.canvas")
    chemin = tmp_path / "doc.pdf"
    c = reportlab.Canvas(str(chemin))
    c.drawString(72, 700, "Page un : frais 200 DT")
    c.showPage()
    c.drawString(72, 700, "Page deux : conditions d'admission")
    c.save()
    pages = extraire_pages(chemin, "application/pdf")
    assert [n for n, _ in pages] == [1, 2] and "admission" in pages[1][1]
    assert pypdf  # utilisé


# ---------- Embeddings ----------
def test_hashing_normalise_et_deterministe():
    e = HashingEmbedder(dim=256)
    v = e.embed_passages(["Frais de la licence", "Frais de la licence", "Conditions d'admission"])
    assert v.shape == (3, 256) and v.dtype == np.float32
    assert np.allclose(np.linalg.norm(v, axis=1), 1.0)
    assert np.allclose(v[0], v[1])
    q = e.embed_query("frais licence")
    assert float(v[0] @ q) > float(v[2] @ q)


def test_fabrique_et_normalisation():
    assert creer_embedder("hashing", "x", dim=64).name == "hashing-64"
    with pytest.raises(ValueError):
        creer_embedder("inconnu", "x")
    assert np.allclose(normaliser(np.zeros(4)), 0)  # vecteur nul : pas de division par zéro


# ---------- FAISS ----------
def vecteurs(n, dim=8, graine=0):
    return normaliser(np.random.default_rng(graine).normal(size=(n, dim)))


def test_faiss_ajout_recherche_filtre_suppression(tmp_path):
    store = FaissStore(tmp_path, 8, "m")
    v = vecteurs(5)
    store.ajouter([10, 11, 12, 13, 14], v)
    assert store.rechercher(v[2], 1) == [(12, pytest.approx(1.0, abs=1e-5))]
    # filtre : seuls les id autorisés sont renvoyés
    assert {i for i, _ in store.rechercher(v[2], 5, autorises=[11, 13])} == {11, 13}
    assert store.rechercher(v[2], 5, autorises=[]) == []
    # ré-ajout du même id : pas de doublon
    store.ajouter([12], v[2:3])
    assert store.taille == 5
    assert store.supprimer([12, 99]) == 1 and not store.contient(12) and store.contient(13)


def test_faiss_persistance_rechargement_et_compatibilite(tmp_path):
    ecrivain = FaissStore(tmp_path, 8, "m")
    ecrivain.ajouter([1, 2], vecteurs(2))
    ecrivain.sauvegarder()
    lecteur = FaissStore(tmp_path, 8, "m").charger()
    assert lecteur.taille == 2
    ecrivain.ajouter([3], vecteurs(1, graine=1))
    ecrivain.sauvegarder()
    assert lecteur.recharger_si_modifie() and lecteur.taille == 3
    assert not lecteur.recharger_si_modifie()
    with pytest.raises(IndexIncompatible):
        FaissStore(tmp_path, 8, "autre-modele").charger()
    with pytest.raises(IndexIncompatible):
        FaissStore(tmp_path, 16, "m").charger()
    assert not list(tmp_path.glob("*.part"))


def test_faiss_index_absent_et_vide(tmp_path):
    store = FaissStore(tmp_path / "nouveau", 8, "m").charger()
    assert store.taille == 0 and store.rechercher(vecteurs(1)[0], 3) == []
    with pytest.raises(ValueError):
        store.ajouter([1], vecteurs(1, dim=4))


# ---------- Client Ollama (faux serveur) ----------
def test_ollama_embed_format_et_erreurs():
    import httpx

    from app.services.vector.embeddings import EmbeddingError, OllamaEmbedder

    recues = []

    def serveur(requete: httpx.Request) -> httpx.Response:
        import json

        corps = json.loads(requete.content)
        recues.append((requete.url.path, corps))
        if corps["model"] == "absent":
            return httpx.Response(404, json={"error": "model not found"})
        return httpx.Response(200, json={"model": corps["model"], "embeddings": [[3.0, 4.0, 0.0]] * len(corps["input"])})

    e = OllamaEmbedder("http://ollama:11434/", "bge-m3", batch=2, query_prefix="q: ")
    e._client = httpx.Client(transport=httpx.MockTransport(serveur))
    v = e.embed_passages(["a", "b", "c"])
    assert v.shape == (3, 3) and np.allclose(v[0], [0.6, 0.8, 0.0])
    assert e.dim == 3 and e.name == "ollama:bge-m3"
    assert [r[0] for r in recues] == ["/api/embed", "/api/embed"]  # 2 lots (batch=2)
    e.embed_query("frais")
    assert recues[-1][1] == {"model": "bge-m3", "input": ["q: frais"]}

    absent = OllamaEmbedder("http://ollama:11434", "absent")
    absent._client = httpx.Client(transport=httpx.MockTransport(serveur))
    with pytest.raises(EmbeddingError, match="404"):
        absent.embed_query("x")
