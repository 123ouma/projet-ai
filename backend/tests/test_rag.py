"""Tests SA-54 / SA-55 : contexte RAG et réponse avec sources (sans LLM réel ni base).

    pytest tests/test_rag.py
"""
import pytest

from app.schemas.llm import GenerateOut, LLMHealthOut
from app.services.llm import LLMClient, LLMUnavailableError
from app.services.rag.context import LIMITE_CONTEXTE, construire_contexte, selectionner_passages
from app.services.rag.contract import Passage, RagStatus
from app.services.rag.retriever import SimulatedRetriever
from app.services.rag.service import SANS_SOURCE, repondre


def passage(n, score, contenu="Contenu officiel de test.", etab="IIT", **kw):
    return Passage(chunk_id=f"DOC-{n}-CH-1", document_id=f"DOC-{n}", content=contenu, score=score,
                   establishment_code=etab, title=f"Document {n}", source_url=f"https://example.org/{n}.pdf",
                   page_start=4, page_end=5, **kw)


class FakeLLM(LLMClient):
    def __init__(self, status="success", mode="llm_free_generation", texte="Les frais sont de 5200 DT.", erreur=None):
        self.status, self.mode, self.texte, self.erreur = status, mode, texte, erreur
        self.appels = []

    def understand(self, message, language, history=None):
        raise NotImplementedError

    def generate(self, question, context, language):
        self.appels.append((question, context, language))
        if self.erreur:
            raise self.erreur
        return GenerateOut(status=self.status, response=self.texte, mode=self.mode, language=language,
                           model_id="fake", latency_seconds=0.1)

    def health(self):
        return LLMHealthOut(reachable=True)


class FakeRetriever:
    name = "fake"

    def __init__(self, passages):
        self.passages = passages
        self.filtres = None

    def search(self, query, establishment_code=None, formation_id=None, top_k=5):
        from app.services.rag.contract import SearchResult

        self.filtres = (establishment_code, formation_id)
        return SearchResult(query=query, results=self.passages)


# ---------- SA-54 : sélection et contexte ----------
def test_selection_seuil_doublons_et_ordre():
    choisis = selectionner_passages([passage(1, 0.7), passage(2, 0.9), passage(1, 0.7), passage(3, 0.1)])
    assert [p.chunk_id for p in choisis] == ["DOC-2-CH-1", "DOC-1-CH-1"]  # 0.1 < seuil, doublon retiré


def test_selection_ecarte_les_passages_peu_pertinents_par_rapport_au_meilleur():
    choisis = selectionner_passages([passage(1, 1.0), passage(2, 0.75), passage(3, 0.5)])
    assert [p.document_id for p in choisis] == ["DOC-1", "DOC-2"]  # 0.5 < 0.7 × 1.0


def test_selection_maximum_quatre():
    assert len(selectionner_passages([passage(i, 0.5 + i / 100) for i in range(8)])) == 4


def test_contexte_garde_la_provenance():
    contexte, utilises = construire_contexte([passage(1, 0.9, "Total annuel : 5200 DT.")])
    assert contexte == "[Source 1] — IIT — Document 1 — p. 4-5\nTotal annuel : 5200 DT."
    assert len(utilises) == 1


def test_contexte_respecte_la_limite_du_service_llm():
    longs = [passage(i, 0.9, "x" * 1000) for i in range(4)]
    contexte, utilises = construire_contexte(longs)
    assert len(contexte) <= LIMITE_CONTEXTE
    assert contexte.endswith("…")  # le dernier passage est coupé proprement
    assert len(utilises) == 3  # seuls les passages transmis seront cités


def test_contexte_vide():
    assert construire_contexte([]) == ("", [])


# ---------- SA-55 : réponse avec sources ----------
def test_reponse_sourcee():
    llm = FakeLLM()
    r = repondre("Quels sont les frais ?", "fr", FakeRetriever([passage(1, 0.9), passage(2, 0.7, etab="ISB")]), llm)
    assert r.status == RagStatus.ANSWERED and r.answer == "Les frais sont de 5200 DT."
    assert [s.document_id for s in r.sources] == ["DOC-1", "DOC-2"]
    assert r.sources[1].establishment_code == "ISB" and r.sources[0].title == "Document 1"
    assert r.needs_human_review is False
    question, contexte, langue = llm.appels[0]
    assert "[Source 1]" in contexte and "[Source 2]" in contexte and langue == "fr"


@pytest.mark.parametrize("langue", ["fr", "en", "arabizi"])
def test_sans_passage_pas_d_appel_llm(langue):
    llm = FakeLLM()
    r = repondre("Win el campus?", langue, FakeRetriever([passage(1, 0.05)]), llm)
    assert r.status == RagStatus.NO_RELIABLE_SOURCE and r.answer == SANS_SOURCE[langue]
    assert r.sources == [] and r.needs_human_review is True
    assert llm.appels == []


@pytest.mark.parametrize(("status", "mode"), [
    ("success", "missing_context"),
    ("unsupported_topic", "periodic_fee_requires_retrieval"),
    ("unsupported_topic", "controlled_arabizi_limited"),
])
def test_llm_sans_reponse_fondee(status, mode):
    r = repondre("Frais par mois ?", "fr", FakeRetriever([passage(1, 0.9)]), FakeLLM(status=status, mode=mode))
    assert r.status == RagStatus.NO_RELIABLE_SOURCE and r.sources == [] and r.generation_mode == mode


def test_filtres_transmis_a_la_recherche():
    retriever = FakeRetriever([passage(1, 0.9)])
    repondre("frais", "fr", retriever, FakeLLM(), establishment_code="ISB", formation_id="F-1")
    assert retriever.filtres == ("ISB", "F-1")


def test_retriever_simule_trilingue():
    r = SimulatedRetriever()
    assert r.search("Quels sont les frais de la licence informatique ?").results[0].establishment_code == "IIT"
    assert r.search("B9addech el licence fel IIT?").results
    assert r.search("Win el campus?").results == []
    assert all(p.establishment_code == "ISB" for p in r.search("frais master", establishment_code="ISB").results)


# ---------- Route ----------
@pytest.fixture
def client():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services.llm import get_llm_client
    from app.services.rag.retriever import get_retriever

    def installer(llm):
        app.dependency_overrides[get_llm_client] = lambda: llm
        app.dependency_overrides[get_retriever] = lambda: SimulatedRetriever()
        return TestClient(app)

    yield installer
    app.dependency_overrides.clear()


def test_route_reponse_avec_sources(client):
    r = client(FakeLLM()).post("/api/v1/rag/answer", json={"question": "Quels sont les frais de la licence informatique ?"})
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ANSWERED" and body["retriever"] == "simulated"
    assert body["sources"][0]["title"].startswith("[TEST]")


def test_route_sans_source(client):
    body = client(FakeLLM()).post("/api/v1/rag/answer", json={"question": "Win el campus?", "language": "arabizi"}).json()
    assert body["status"] == "NO_RELIABLE_SOURCE" and body["needs_human_review"] is True


def test_route_llm_indisponible_503(client):
    r = client(FakeLLM(erreur=LLMUnavailableError("injoignable"))).post(
        "/api/v1/rag/answer", json={"question": "Quels sont les frais de la licence informatique ?"})
    assert r.status_code == 503


@pytest.mark.parametrize("payload", [{"question": ""}, {"question": "x" * 601}, {"question": "frais", "language": "de"}])
def test_route_validation(client, payload):
    assert client(FakeLLM()).post("/api/v1/rag/answer", json=payload).status_code == 422


@pytest.mark.parametrize(
    ("question", "attendu"),
    [
        ("Quels sont les frais de la licence informatique ?", ["TEST-IIT-0001-CH-0001"]),
        ("How long is the bachelor?", ["TEST-IIT-0001-CH-0002"]),
        ("chnoua el wra9 elli lazem?", ["TEST-IIT-0002-CH-0001"]),
    ],
)
def test_retriever_simule_ne_cite_que_les_passages_utiles(question, attendu):
    # Le titre « Fiche tarifs » est partagé par plusieurs morceaux : il ne doit pas
    # faire citer le morceau « durée » pour une question sur les frais.
    choisis = selectionner_passages(SimulatedRetriever().search(question).results)
    assert [p.chunk_id for p in choisis] == attendu


@pytest.mark.parametrize(
    ("mode", "texte"),
    [
        # RC8.1 : garde-fous du service LLM (status="success" mais pas de réponse fondée)
        ("guardrail_untrusted_context", "Je ne dispose pas de cette information dans le contexte fourni."),
        ("guardrail_unsupported_number", "Je ne dispose pas de cette information dans le contexte fourni."),
        ("guardrail_missing_admission", "I do not have that information in the provided context."),
        # Mode inconnu mais texte « information absente » : pas de sources citées
        ("llm_free_generation", "Ma 3andich ma3louma suffisante fel contexte."),
    ],
)
def test_garde_fous_rc81_sans_source(mode, texte):
    r = repondre("Quels sont les frais ?", "fr", FakeRetriever([passage(1, 0.9)]), FakeLLM(mode=mode, texte=texte))
    assert r.status == RagStatus.NO_RELIABLE_SOURCE and r.sources == [] and r.needs_human_review is True
    assert r.generation_mode == mode
