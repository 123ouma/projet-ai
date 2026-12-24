"""Tests SA-53 : recherche dans la base vectorielle (contrat 6.4) et branchement au RAG.

Les tests unitaires tournent sans base ; les tests d'intégration ont besoin de TEST_DATABASE_URL.
"""
import os
import uuid
from types import SimpleNamespace

import pytest

from app.services.rag.contract import SearchResult
from app.services.rag.vector_retriever import FaissRetriever, RechercheIndisponible, dedoublonner, vers_passage
from app.services.vector.index import Resultat


def resultat(n, score, hash_="h", source_url=None, formation_id=None):
    chunk = SimpleNamespace(chunk_code=f"DOC-{n}-v1-CH-0001", contenu=f"Texte {n}", content_hash=hash_,
                            page_start=2, page_end=2)
    doc = SimpleNamespace(id=n, code=f"DOC-{n}", titre=f"Titre {n}", etablissement_code="IIT",
                          formation_id=formation_id, source_url=source_url)
    return Resultat(chunk, doc, score)


# ---------- Unitaires ----------
def test_dedoublonnage_garde_le_meilleur_score():
    uniques = dedoublonner([resultat(1, 0.5, "a"), resultat(2, 0.9, "a"), resultat(3, 0.7, "b"), resultat(4, 0.6, "c")], 2)
    assert [r.document.code for r in uniques] == ["DOC-2", "DOC-3"]


def test_conversion_contrat_6_4():
    p = vers_passage(resultat(7, 1.2, formation_id=3), base_publique="https://api.tn/", prefixe_api="/api/v1")
    assert p.chunk_id == "DOC-7-v1-CH-0001" and p.document_id == "DOC-7" and p.title == "Titre 7"
    assert p.source_url == "https://api.tn/api/v1/documents/7/fichier" and p.formation_id == "3"
    assert p.score == 1.0 and p.page_start == 2 and p.establishment_code == "IIT"
    assert vers_passage(resultat(1, -0.2)).score == 0.0
    assert vers_passage(resultat(1, 0.5, source_url="https://iit.tn/f.pdf")).source_url == "https://iit.tn/f.pdf"


class FakeIndex:
    def __init__(self, resultats=None, erreur=None):
        self.resultats, self.erreur, self.appels = resultats or [], erreur, []

    def rechercher(self, db, question, k, etablissement=None, formation_id=None):
        self.appels.append((question, k, etablissement, formation_id))
        if self.erreur:
            raise self.erreur
        return self.resultats


class FakeSession:
    def __enter__(self):
        return None

    def __exit__(self, *a):
        return False


def test_retriever_filtres_top_k_et_erreurs():
    index = FakeIndex([resultat(1, 0.8, "a"), resultat(2, 0.8, "a"), resultat(3, 0.4, "b")])
    r = FaissRetriever(FakeSession, lambda: index)
    res = r.search("frais", establishment_code="IIT", formation_id="5", top_k=2)
    assert isinstance(res, SearchResult) and [p.document_id for p in res.results] == ["DOC-1", "DOC-3"]
    assert index.appels == [("frais", 6, "IIT", "5")]  # suréchantillonnage x3
    assert r.search("   ").results == []
    r.search("x", top_k=500)
    assert index.appels[-1][1] == 60  # top_k plafonné à 20
    with pytest.raises(RechercheIndisponible, match="EmbeddingError"):
        from app.services.vector.embeddings import EmbeddingError

        FaissRetriever(FakeSession, lambda: FakeIndex(erreur=EmbeddingError("Ollama injoignable"))).search("frais")


# ---------- Intégration ----------
integration = pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL non défini")


@pytest.fixture(scope="module")
def base():
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("TEST_DATABASE_URL non défini")
    from app.core.database import SessionLocal
    from app.scripts import documents_test

    with SessionLocal() as db:
        documents_test.charger(db)
    return documents_test


@integration
def test_recherche_reelle_contrat_et_securite(base):
    r = FaissRetriever()
    res = r.search("Quels sont les frais de scolarité de la licence informatique à l'IIT ?", top_k=10)
    ids = [p.document_id for p in res.results]
    assert ids and ids[0] == "TEST-IIT-TARIFS"
    assert not set(ids) & base.INTERDITS
    assert len({p.chunk_id for p in res.results}) == len(res.results)
    p = res.results[0]
    assert p.chunk_id.startswith("TEST-IIT-TARIFS-v1-CH-") and p.title.startswith("[TEST]")
    assert p.source_url.endswith("/documents/") is False and "/fichier" in p.source_url
    assert all(0 <= x.score <= 1 for x in res.results)
    assert [p.score for p in res.results] == sorted((p.score for p in res.results), reverse=True)
    assert {p.establishment_code for p in r.search("frais", establishment_code="ISB").results} == {"ISB"}


@integration
def test_contenu_identique_dans_deux_documents_renvoye_une_fois(base):
    from fastapi.testclient import TestClient

    from app.core.database import SessionLocal
    from app.main import app
    from app.services import indexing
    from app.services.vector import get_vector_index

    client = TestClient(app)
    admin = {"X-Admin-Token": os.environ["ADMIN_API_TOKEN"]}
    texte = f"Calendrier du cycle doublon {uuid.uuid4().hex[:6]} : rentrée le 15 septembre.".encode()
    for _ in range(2):
        code = f"TEST-DUP-{uuid.uuid4().hex[:6].upper()}"
        client.post("/api/v1/documents", data={"code": code, "titre": "Calendrier", "publier": "true"},
                    files={"fichier": ("cal.txt", texte, "text/plain")}, headers=admin)
    with SessionLocal() as db:
        indexing.traiter(db, get_vector_index(), max_jobs=200)
    res = FaissRetriever().search(texte.decode(), top_k=5)
    assert sum(texte.decode() in p.content for p in res.results) == 1


@integration
def test_routes_rag_search_et_answer_de_bout_en_bout(base):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.llm import get_llm_client
    from app.services.rag.retriever import get_retriever
    from tests.test_rag import FakeLLM

    get_retriever.cache_clear()
    assert get_retriever().name == "faiss"  # moteur réel par défaut
    llm = FakeLLM(texte="Les frais annuels sont de 5200 DT.")
    app.dependency_overrides[get_llm_client] = lambda: llm
    try:
        client = TestClient(app)
        r = client.post("/api/v1/rag/search", json={"query": "frais licence informatique IIT", "top_k": 3})
        assert r.status_code == 200 and r.json()["results"][0]["document_id"] == "TEST-IIT-TARIFS"
        assert client.post("/api/v1/rag/search", json={"query": ""}).status_code == 422

        r = client.post("/api/v1/rag/answer", json={"question": "Quels sont les frais de scolarité de la licence informatique à l'IIT ?"})
        body = r.json()
        assert r.status_code == 200 and body["status"] == "ANSWERED" and body["retriever"] == "faiss"
        assert body["sources"][0]["document_id"] == "TEST-IIT-TARIFS"
        assert "5200 DT" in llm.appels[0][1]  # le contexte envoyé au LLM vient du vrai document

        app.dependency_overrides[get_retriever] = lambda: FaissRetriever(FakeSession, lambda: FakeIndex(erreur=OSError("disque")))
        assert client.post("/api/v1/rag/search", json={"query": "frais"}).status_code == 503
        assert client.post("/api/v1/rag/answer", json={"question": "frais"}).status_code == 503
    finally:
        app.dependency_overrides.clear()


@integration
@pytest.mark.parametrize("mode", ["dense", "lexical", "hybride"])
def test_moteur_avance_sur_postgresql(base, mode, monkeypatch):
    from app.core.config import get_settings
    from app.services.rag.avance.retriever import creer_retriever_avance

    s = get_settings().model_copy(update={"rag_mode": mode, "rag_rerank": False})
    r = creer_retriever_avance("avance", s)
    for question in ("Quels sont les frais de scolarité de la licence informatique à l'IIT ?", "remise note interne",
                     "tarif 2024 périmé", "9999 DT brouillon"):
        res = r.search(question, top_k=20).results
        assert not {p.document_id for p in res} & base.INTERDITS, (mode, question)
    res = r.search("Quels sont les frais de scolarité de la licence informatique à l'IIT ?").results
    assert res[0].document_id == "TEST-IIT-TARIFS" and len(res) <= 3 and "/fichier" in res[0].source_url
    assert {p.establishment_code for p in r.search("frais", establishment_code="ISB").results} == {"ISB"}


@integration
def test_moteur_avance_suit_les_retraits(base):
    """Un document retiré disparaît aussi de BM25, sans redémarrer l'API."""
    from app.core.config import get_settings
    from app.core.database import SessionLocal
    from app.models import Document
    from app.services.rag.avance.retriever import creer_retriever_avance

    r = creer_retriever_avance("avance", get_settings().model_copy(update={"rag_mode": "lexical", "rag_rerank": False}))

    def trouves():
        return {p.document_id for p in r.search("master management frais", top_k=20).results}

    def statut(valeur):
        with SessionLocal() as db:
            db.query(Document).filter(Document.code == "TEST-ISB-MASTER").update({"statut": valeur})
            db.commit()

    assert "TEST-ISB-MASTER" in trouves()
    statut("retire")
    try:
        assert "TEST-ISB-MASTER" not in trouves()
    finally:
        statut("publie")
