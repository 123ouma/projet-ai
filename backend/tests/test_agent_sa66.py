"""Tests SA-66 : parcours d'orientation personnalisé sur plusieurs messages.

Graphe LangGraph réel (SA-61), mémoire réelle (SA-26), ToolRegistry réel (SA-65) sur un
catalogue simulé (httpx.MockTransport). Le LLM est simulé : il ne comprend pas les réponses
courtes (« licence », « 6000 ») — c'est justement le cas que le parcours doit gérer.
    pytest tests/test_agent_sa66.py
"""
import httpx
import pytest

from app.schemas.llm import GenerateOut, LLMHealthOut, UnderstandOut
from app.services.agent.graph import build_agent_graph
from app.services.agent.integration import build_agent_dependencies
from app.services.agent.orientation import QUESTIONS, construire_profil, prochaine_question
from app.services.agent.tools import CatalogApi, ToolRegistry
from app.services.llm.base import LLMClient
from app.services.memory.base import MemoryLimits
from app.services.memory.in_memory import InMemoryConversationMemory
from app.services.rag.retriever import SimulatedRetriever

IIT = {"id": 1, "code": "IIT", "nom": "IIT", "ville": "Sfax", "site_web": None}
ISB = {"id": 2, "code": "ISB", "nom": "ISB", "ville": "Sfax", "site_web": None}


def formation(id_, etab, intitule, domaine, niveau="licence"):
    return {"id": id_, "code": f"F-{id_}", "intitule": intitule, "niveau": niveau, "domaine": domaine,
            "duree_annees": 3, "langue_enseignement": "français", "actif": True, "etablissement": etab}


def tarif(id_, total):
    return {"formation_id": id_, "annee_universitaire": "2026-2027", "frais_inscription": "500.000",
            "frais_scolarite": "0", "devise": "TND", "modalites_paiement": None, "remarques": None,
            "total_annuel": total}


@pytest.fixture(autouse=True)
def config_agent_isolee(tmp_path, monkeypatch):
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
            items = [
                {**tarif(2, "6500.000"), "formation": formation(2, ISB, "Licence en gestion", "Gestion")},
                {**tarif(3, "6000.000"), "formation": formation(3, IIT, "Licence en informatique", "Informatique")},
                {**tarif(4, "5800.000"), "formation": formation(4, ISB, "Licence data", "Informatique décisionnelle")},
            ]
            return httpx.Response(200, json={"total": 3, "limit": 10, "offset": 0, "items": items})
        if path == "/api/v1/formations":
            items = [formation(3, IIT, "Licence en informatique", "Informatique")]
            return httpx.Response(200, json={"total": 1, "limit": 10, "offset": 0, "items": items})
        return httpx.Response(500, json={"detail": "route non simulée"})

    return ToolRegistry(CatalogApi("http://catalogue/api/v1", transport=httpx.MockTransport(catalogue)))


class LLMSimule(LLMClient):
    """« orientation » seulement si le message parle de formation ; sinon « unclear »."""

    def understand(self, message, language, history=None):
        oriente = any(m in message.lower() for m in ("formation", "na9ra", "study", "licence en"))
        return UnderstandOut(intent="orientation" if oriente else "unclear", budget_dt=None, online=None,
                             normalized_message=message, language=language,
                             pipeline_version="test", model_id="fake", mock=False)

    def generate(self, question, context, language):
        return GenerateOut(status="success", response="-", mode="llm_free_generation", language=language,
                           model_id="fake", latency_seconds=0.1)

    def health(self):
        return LLMHealthOut(reachable=True)


class Conversation:
    def __init__(self, registre, langue="fr"):
        self.memoire = InMemoryConversationMemory(MemoryLimits())
        self.graphe = build_agent_graph(
            build_agent_dependencies(LLMSimule(), SimulatedRetriever(), registre, self.memoire))
        self.langue = langue

    def dire(self, message):
        return self.graphe.invoke({"session_id": "s-66", "message": message, "language": self.langue})


# ---------- Parcours complet sur 4 messages ----------
def test_parcours_complet(registre, appels):
    c = Conversation(registre)

    r = c.dire("Je cherche une formation")
    assert r["answer"] == QUESTIONS["niveau"]["fr"] and r["sources"] == [] and r["tool_calls"] == []
    assert r["needs_human_review"] is False

    r = c.dire("licence")  # le LLM répond « unclear » : le parcours continue quand même
    assert r["route"] == "read_tools" and r["answer"] == QUESTIONS["domaine"]["fr"]

    r = c.dire("informatique")
    assert r["answer"] == QUESTIONS["budget"]["fr"]

    r = c.dire("6000")  # sans le mot « budget » : accepté car c'est la réponse à la question du budget
    assert r["tool_calls"] == [{"tool": "search_tarifs",
                                "arguments": {"budget_max_dt": 6000.0, "niveau": "licence", "limit": 10}}]
    lignes = r["answer"].splitlines()
    assert lignes[0] == "Selon votre profil : licence · informatique · budget ≤ 6000 DT/an."
    # gestion retirée (domaine), classement du moins cher au plus cher
    assert lignes[2] == "• Licence data (ISB) : 5800 DT par an (2026-2027)"
    assert lignes[3] == "• Licence en informatique (IIT) : 6000 DT par an (2026-2027)"
    assert "gestion" not in r["answer"].lower()
    assert appels == [("/api/v1/tarifs", {"budget_max": "6000.0", "niveau": "licence", "limit": "10"})]


def test_peu_importe_ne_repose_pas_la_question(registre):
    c = Conversation(registre)
    c.dire("Je cherche une formation en informatique")
    c.dire("licence")  # -> question budget
    r = c.dire("peu importe")
    assert r["tool_calls"][0]["tool"] == "search_formations"
    assert r["tool_calls"][0]["arguments"] == {"niveau": "licence", "domaine": "informatique", "limit": 10}
    assert "• Licence en informatique (IIT, licence, 3 ans)" in r["answer"]
    r = c.dire("Une autre formation ?")  # toutes les questions ont déjà été posées : pas de boucle
    assert r["tool_calls"] and r["answer"] not in {q["fr"] for q in QUESTIONS.values()}


def test_profil_complet_des_le_premier_message(registre):
    r = Conversation(registre).dire("Je veux une formation : licence en informatique, budget max 6000 DT")
    assert r["tool_calls"][0]["tool"] == "search_tarifs"
    assert r["answer"].startswith("Selon votre profil : licence · informatique · budget ≤ 6000 DT/an.")


def test_questions_en_arabizi(registre):
    c = Conversation(registre, "arabizi")
    assert c.dire("Nheb na9ra")["answer"] == QUESTIONS["niveau"]["arabizi"]
    assert c.dire("master")["answer"] == QUESTIONS["domaine"]["arabizi"]


def test_aucune_formation_du_domaine():
    from app.services.agent.integration import render_tool_results
    from app.services.agent.orientation import build_orientation

    def executor(payload):  # /tarifs ne filtre pas le domaine : il ne renvoie ici que de la gestion
        data = {"total": 1, "budget_max_dt": 7000,
                "resultats": [{"formation": formation(2, ISB, "Licence en gestion", "Gestion"),
                               "tarif": {"total_annuel": 6500, "annee": "2026-2027"}}]}
        return {"call_id": payload["call_id"], "status": "OK", "data": data,
                "sources": [{"establishment_code": "ISB", "title": "Tarifs du catalogue", "source_url": None}]}

    r = build_orientation(executor, render_tool_results)(
        {"language": "fr", "history": [], "message": "licence en informatique, budget 7000"})
    assert r["status"] == "NEEDS_INFO" and r["sources"] == []
    assert r["answer"] == "Aucune formation du domaine « informatique » ne correspond dans le catalogue."


# ---------- Profil cumulé : seulement ce qui est écrit ----------
def test_profil_cumule_et_le_plus_recent_gagne():
    historique = [
        {"role": "user", "content": "Je cherche un master, budget 8000 DT"},
        {"role": "assistant", "content": QUESTIONS["domaine"]["fr"]},
        {"role": "user", "content": "informatique"},
    ]
    profil = construire_profil({"history": historique, "message": "Plutôt une licence, budget max 6000"})
    assert (profil.niveau, profil.domaine, profil.budget_dt) == ("licence", "informatique", 6000.0)


def test_un_nombre_n_est_pas_un_budget_sans_contexte():
    profil = construire_profil({"history": [], "message": "J'ai eu mon bac en 2024, je veux une licence"})
    assert profil.budget_dt is None and profil.niveau == "licence"


def test_preference_en_ligne_notee_mais_pas_filtree():
    profil = construire_profil({"history": [], "message": "licence informatique en ligne, budget 6000"})
    assert profil.online is True
    assert prochaine_question({"history": []}, profil) is None


def test_vraie_question_pendant_le_parcours_va_au_rag():
    from app.services.agent.orientation import continue_orientation

    historique = {"history": [{"role": "assistant", "content": QUESTIONS["domaine"]["fr"]}]}
    question = "Quelles sont les conditions d'admission en licence ?"
    assert continue_orientation({"intent": "information"}, historique, question)["intent"] == "information"
    assert continue_orientation({"intent": "information"}, historique, "informatique")["intent"] == "orientation"
    assert continue_orientation({"intent": "cancel"}, historique, "annuler")["intent"] == "cancel"
    assert continue_orientation({"intent": "unclear"}, {"history": []}, "licence")["intent"] == "unclear"
