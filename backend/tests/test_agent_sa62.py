"""Tests SA-62 : sélection et appel réel des outils par l'agent (sans base ni LLM réels).

Catalogue simulé avec httpx.MockTransport (même format que les API de Marwen),
ToolRegistry réel de SA-65, graphe LangGraph réel de SA-61/SA-67.
    pytest tests/test_agent_sa62.py
"""
import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.schemas.llm import GenerateOut, LLMHealthOut, UnderstandOut
from app.services.agent.dependencies import AgentDependencies
from app.services.agent.graph import build_agent_graph
from app.services.agent.integration import build_agent_dependencies, registry_executor, render_tool_results
from app.services.agent.tool_adapter import build_read_tools
from app.services.agent.tool_selector import extraire_filtres, select_tools
from app.services.agent.tools import CatalogApi, ToolRegistry, get_tool_registry
from app.services.llm import get_llm_client
from app.services.llm.base import LLMClient, LLMUnavailableError
from app.services.memory import get_memory
from app.services.memory.base import MemoryLimits
from app.services.memory.in_memory import InMemoryConversationMemory
from app.services.rag.retriever import SimulatedRetriever, get_retriever

IIT = {"id": 1, "code": "IIT", "nom": "Institut International de Technologie", "ville": "Sfax", "site_web": None}
ISB = {"id": 2, "code": "ISB", "nom": "International School of Business", "ville": "Sfax", "site_web": None}


def formation(id_, etab, intitule, niveau="licence"):
    return {"id": id_, "code": f"F-{id_}", "intitule": intitule, "niveau": niveau, "domaine": "Informatique",
            "duree_annees": 3, "langue_enseignement": "français", "actif": True, "etablissement": etab}


def tarif(id_, total):
    return {"formation_id": id_, "annee_universitaire": "2026-2027", "frais_inscription": "200.000",
            "frais_scolarite": "5000.000", "devise": "TND", "modalites_paiement": None, "remarques": None,
            "total_annuel": total}


@pytest.fixture(autouse=True)
def config_agent_isolee(tmp_path, monkeypatch):
    # Configuration SA-67 par défaut (8 outils READ autorisés), hors du dossier de l'utilisateur
    monkeypatch.setenv("SMARTCAMPUS_AGENT_CONFIG_PATH", str(tmp_path / "agent-config.json"))


@pytest.fixture
def appels():
    return []


@pytest.fixture
def registre(appels):
    def catalogue(request: httpx.Request) -> httpx.Response:
        path, p = request.url.path, dict(request.url.params)
        appels.append((path, p))
        if path == "/api/v1/tarifs":
            items = [{**tarif(1, "5200.000"), "formation": formation(1, IIT, "Licence en informatique")},
                     {**tarif(2, None), "formation": formation(2, ISB, "Bachelor in Business")}]
            return httpx.Response(200, json={"total": 7, "limit": 10, "offset": 0, "items": items})
        if path == "/api/v1/formations":
            items = [formation(3, IIT, "Master en génie logiciel", "master")]
            return httpx.Response(200, json={"total": 1, "limit": 10, "offset": 0, "items": items})
        return httpx.Response(500, json={"detail": "route non simulée"})

    return ToolRegistry(CatalogApi("http://catalogue/api/v1", transport=httpx.MockTransport(catalogue)))


class FakeLLM(LLMClient):
    def __init__(self, intent="orientation", budget=None, online=None, panne=False):
        self.intent, self.budget, self.online, self.panne = intent, budget, online, panne

    def understand(self, message, language, history=None):
        if self.panne:
            raise LLMUnavailableError("service arrêté")
        return UnderstandOut(intent=self.intent, budget_dt=self.budget, online=self.online,
                             normalized_message=message, language=language,
                             pipeline_version="test", model_id="fake", mock=False)

    def generate(self, question, context, language):
        return GenerateOut(status="success", response="Réponse.", mode="llm_free_generation", language=language,
                           model_id="fake", latency_seconds=0.1)

    def health(self):
        return LLMHealthOut(reachable=True)


def memoire():
    return InMemoryConversationMemory(MemoryLimits(ttl_minutes=30, max_messages=20, max_chars=8000, max_stored=100))


# ---------- Sélection : filtres explicites seulement ----------
def test_filtres_du_message():
    etat = {"message": "Je cherche un master en informatique à l'IIT"}
    assert extraire_filtres(etat) == {"etablissement": "IIT", "niveau": "master", "domaine": "informatique"}


def test_filtres_arabizi_et_anglais():
    assert extraire_filtres({"message": "Nheb na9ra licence fel ISB"}) == {"etablissement": "ISB", "niveau": "licence"}
    assert extraire_filtres({"message": "A computer science bachelor"}) == {"niveau": "licence", "domaine": "informatique"}


def test_pas_de_filtre_devine():
    # deux niveaux différents cités : on ne choisit pas à la place du candidat
    assert extraire_filtres({"message": "Licence ou master ?"}) == {}
    assert extraire_filtres({"message": "Je cherche une formation"}) == {}


def test_reformulation_du_llm_utilisee():
    etat = {"message": "Nheb 9raya fel info", "normalized_message": "Je veux étudier l'informatique."}
    assert extraire_filtres(etat)["domaine"] == "informatique"


def test_selection_budget_avec_filtres_compatibles():
    calls = select_tools({"intent": "orientation", "budget_dt": 6000, "message": "Un master en informatique à l'IIT"})
    # /tarifs ne filtre pas par domaine : on ne l'envoie pas (argument refusé par SA-65)
    assert calls == [{"tool": "search_tarifs",
                      "arguments": {"budget_max_dt": 6000, "etablissement": "IIT", "niveau": "master", "limit": 10}}]


def test_selection_sans_budget_avec_domaine():
    calls = select_tools({"intent": "orientation", "message": "Formations en gestion ?"})
    assert calls == [{"tool": "search_formations", "arguments": {"domaine": "gestion", "limit": 10}}]


# ---------- Appel réel du ToolRegistry SA-65 ----------
def test_executor_appelle_le_registre(registre, appels):
    payload = {"call_id": "c-1", "tool": "search_tarifs", "arguments": {"budget_max_dt": 6000, "limit": 10},
               "session_id": "s-1", "user_role": "anonyme"}
    resultat = registry_executor(registre)(payload)
    assert resultat["call_id"] == "c-1" and resultat["status"] == "OK"
    assert resultat["sources"][0]["establishment_code"] == "IIT"
    assert appels[0] == ("/api/v1/tarifs", {"budget_max": "6000.0", "limit": "10"})


def test_executor_argument_refuse_par_sa65(registre):
    payload = {"call_id": "c-2", "tool": "search_tarifs", "arguments": {"budget_max_dt": 6000, "domaine": "x"},
               "session_id": None, "user_role": "anonyme"}
    assert registry_executor(registre)(payload)["status"] == "INVALID_ARGUMENTS"


# ---------- Réponse écrite à partir des données seulement ----------
def test_rendu_tarifs_fr(registre):
    lecture = build_read_tools(registry_executor(registre), render_tool_results)
    r = lecture({"intent": "orientation", "budget_dt": 6000, "language": "fr", "message": "budget 6000"})
    assert r["status"] == "OK"
    assert "ne dépasse pas 6000 DT" in r["answer"]
    assert "• Licence en informatique (IIT) : 5200 DT par an (2026-2027)" in r["answer"]
    assert "Bachelor in Business (ISB) : tarif non renseigné" in r["answer"]  # null -> jamais inventé
    assert "… et 5 autre(s) formation(s)." in r["answer"]
    assert {s["establishment_code"] for s in r["sources"]} == {"IIT", "ISB"}


def test_rendu_arabizi_et_mode_non_verifie(registre):
    lecture = build_read_tools(registry_executor(registre), render_tool_results)
    r = lecture({"intent": "orientation", "language": "arabizi", "online": True, "message": "nheb master"})
    assert r["answer"].startswith("Hethom formations elli ynasbou talbek :")
    assert "• Master en génie logiciel (IIT, master, 3 snin)" in r["answer"]
    assert "mech mektoub fel catalogue" in r["answer"]  # le mode en ligne n'est pas une donnée du catalogue


def test_rendu_sans_resultat_exploitable():
    assert render_tool_results({"language": "fr"}, [{"data": {"total": 0, "resultats": []}}]) == ""


# ---------- Graphe LangGraph SA-61 avec les vraies dépendances ----------
def test_graphe_orientation_avec_vrais_outils(registre):
    deps = build_agent_dependencies(FakeLLM(budget=6000), SimulatedRetriever(), registre, memoire())
    # profil complet (SA-66) : l'agent cherche directement, sans poser de question
    message = "Nheb na9ra licence informatique, el budget 6000 DT"
    etat = build_agent_graph(deps).invoke({"session_id": "s-1", "message": message, "language": "arabizi"})
    assert etat["route"] == "read_tools"
    assert etat["tool_calls"][0]["tool"] == "search_tarifs"
    assert etat["tool_results"][0]["status"] == "OK"
    assert "5200 DT fel 3am" in etat["answer"] and etat["sources"]


def test_graphe_memorise_le_tour(registre):
    m = memoire()
    deps = build_agent_dependencies(FakeLLM(), SimulatedRetriever(), registre, m)
    build_agent_graph(deps).invoke({"session_id": "s-2", "message": "Une formation ?", "language": "fr"})
    assert [x["role"] for x in m.context_for_llm("s-2")] == ["user", "assistant"]


def test_graphe_llm_arrete(registre):
    deps = build_agent_dependencies(FakeLLM(panne=True), SimulatedRetriever(), registre, memoire())
    etat = build_agent_graph(deps).invoke({"session_id": "s-3", "message": "Bonjour", "language": "fr"})
    assert etat["error"] == "LLM_UNAVAILABLE" and etat["route"] == "error"


# ---------- Route POST /agent/chat/{session_id} ----------
def test_route_agent_chat(registre):
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM(budget=6000)
    app.dependency_overrides[get_retriever] = lambda: SimulatedRetriever()
    app.dependency_overrides[get_tool_registry] = lambda: registre
    app.dependency_overrides[get_memory] = lambda: memoire()
    try:
        r = TestClient(app).post("/api/v1/agent/chat/3f6c2b8e-4d1a-4c7e-9f2b-1a2b3c4d5e6f",
                                 json={"message": "Une licence en informatique, budget 6000 DT ?", "language": "fr"})
    finally:
        app.dependency_overrides.clear()
    body = r.json()
    assert r.status_code == 200
    assert body["intent"] == "orientation" and body["route"] == "read_tools"
    assert body["tool_calls"] == [{"tool": "search_tarifs",
                                   "arguments": {"budget_max_dt": 6000, "niveau": "licence", "limit": 10}}]
    assert "5200 DT par an" in body["answer"] and body["sources"]


def test_route_agent_chat_action_bloquee(registre):
    app.dependency_overrides[get_llm_client] = lambda: FakeLLM(intent="cancel")
    app.dependency_overrides[get_tool_registry] = lambda: registre
    app.dependency_overrides[get_memory] = lambda: memoire()
    try:
        r = TestClient(app).post("/api/v1/agent/chat/3f6c2b8e-4d1a-4c7e-9f2b-1a2b3c4d5e6f",
                                 json={"message": "Nheb nannuli rendez-vous mte3i", "language": "arabizi"})
    finally:
        app.dependency_overrides.clear()
    body = r.json()
    # SA-63 : aucune API d'action n'existe encore -> rien n'est exécuté, le candidat est orienté vers l'administration
    assert body["route"] == "action" and body["tool_calls"] == [] and body["needs_human_review"] is True
    assert "mazelet mech disponible" in body["answer"]
