"""Tests SA-63 : sécurité des actions de l'agent (confirmation explicite, connexion, expiration,
exécution unique, route publique protégée, journal d'audit).

Aucune API d'action n'existe encore : on déclare un outil ACTION simulé « cancel_appointment »
(il compte ses exécutions au lieu d'appeler une API).
    pytest tests/test_agent_sa63.py
"""
import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import Field

from app.main import app
from app.schemas.llm import GenerateOut, LLMHealthOut, UnderstandOut
from app.services.agent.actions import (
    SUFFIXE,
    ActionSpec,
    ActionsEnAttente,
    build_action_handler,
    reponse_oui_non,
    router_confirmation,
)
from app.services.agent.dependencies import AgentDependencies
from app.services.agent.graph import build_agent_graph
from app.services.agent.integration import build_agent_dependencies
from app.services.agent.tools import CatalogApi, ToolCall, ToolRegistry, get_tool_registry
from app.services.agent.tools.consultation import OUTILS_CONSULTATION, Entree, Outil
from app.services.agent.tools.contract import ToolKind
from app.services.llm.base import LLMClient
from app.services.memory.base import MemoryLimits
from app.services.memory.in_memory import InMemoryConversationMemory
from app.services.rag.retriever import SimulatedRetriever

SESSION = "s-63"


class AnnulerRdv(Entree):
    rendez_vous_id: int = Field(ge=1)


@pytest.fixture
def executions():
    return []


def outil_annulation(executions, requires_auth=False):
    def annuler(_api, a: AnnulerRdv):
        executions.append(a.rendez_vous_id)
        return {"rendez_vous_id": a.rendez_vous_id, "statut": "annulé"}, []

    return Outil(name="cancel_appointment", description="Annuler un rendez-vous", kind=ToolKind.ACTION,
                 requires_auth=requires_auth, requires_confirmation=True, entree=AnnulerRdv, fonction=annuler,
                 resume=lambda a, langue: f"Annuler le rendez-vous n° {a.rendez_vous_id}.")


def registre(executions, requires_auth=False):
    api = CatalogApi("http://catalogue/api/v1", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    return ToolRegistry(api, [*OUTILS_CONSULTATION, outil_annulation(executions, requires_auth)])


def lire_rdv(state):
    nombres = [int(m) for m in state.get("message", "").split() if m.isdigit()]
    return {"rendez_vous_id": nombres[0]} if nombres else None


SPECS = {"cancel": ActionSpec("cancel_appointment", lire_rdv)}


class Horloge:
    def __init__(self):
        self.t = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)

    def __call__(self):
        return self.t


def etat(message, intent="cancel", langue="fr"):
    return {"session_id": SESSION, "message": message, "intent": intent, "language": langue}


# ---------- Confirmation obligatoire ----------
def test_aucune_execution_sans_oui(executions):
    action = build_action_handler(registre(executions), ActionsEnAttente(), actions=SPECS)
    r = action(etat("Je veux annuler le rendez-vous 12"))
    assert r["needs_confirmation"] is True and executions == []
    assert r["answer"] == f"Annuler le rendez-vous n° 12.\n{SUFFIXE['fr']}"
    assert r["tool_calls"] == [{"tool": "cancel_appointment", "arguments": {"rendez_vous_id": 12}}]


def test_oui_execute_une_seule_fois(executions):
    attente = ActionsEnAttente()
    action = build_action_handler(registre(executions), attente, actions=SPECS)
    action(etat("annuler le rendez-vous 12"))
    r = action(etat("oui", intent="confirm"))
    assert r["answer"] == "C'est fait : l'action a été effectuée." and executions == [12]
    assert r["tool_results"][0]["status"] == "OK"
    # un deuxième « oui » n'exécute rien de plus
    r = action(etat("oui", intent="confirm"))
    assert executions == [12] and attente.lire(SESSION) is None


def test_non_annule_sans_executer(executions):
    attente = ActionsEnAttente()
    action = build_action_handler(registre(executions), attente, actions=SPECS)
    action(etat("annuler le rendez-vous 12", langue="arabizi"))
    r = action(etat("le", intent="confirm", langue="arabizi"))
    assert executions == [] and attente.lire(SESSION) is None
    assert r["answer"].startswith("Behi")


def test_autre_message_rappelle_la_question(executions):
    action = build_action_handler(registre(executions), ActionsEnAttente(), actions=SPECS)
    action(etat("annuler le rendez-vous 12"))
    r = action(etat("oui mais plutôt le 20", intent="confirm"))  # pas un oui clair
    assert executions == [] and r["needs_confirmation"] is True and "n° 12" in r["answer"]


def test_arguments_figes_au_moment_du_resume(executions):
    action = build_action_handler(registre(executions), ActionsEnAttente(), actions=SPECS)
    action(etat("annuler le rendez-vous 12"))
    action(etat("oui 99", intent="confirm"))  # « oui 99 » n'est pas un oui seul -> rien
    action(etat("oui", intent="confirm"))
    assert executions == [12]


def test_confirmation_expiree(executions):
    horloge = Horloge()
    action = build_action_handler(registre(executions), ActionsEnAttente(horloge=horloge), actions=SPECS)
    action(etat("annuler le rendez-vous 12"))
    horloge.t += timedelta(minutes=6)
    r = action(etat("oui", intent="confirm"))
    assert executions == [] and "expiré" in r["answer"]


# ---------- Refus avant toute confirmation ----------
def test_connexion_obligatoire(executions):
    action = build_action_handler(registre(executions, requires_auth=True), ActionsEnAttente(), actions=SPECS)
    r = action(etat("annuler le rendez-vous 12"))
    assert r["answer"] == "Vous devez être connecté(e) pour effectuer cette action."
    assert r["needs_confirmation"] is False and executions == []


def test_utilisateur_connecte_peut_confirmer(executions):
    action = build_action_handler(registre(executions, requires_auth=True), ActionsEnAttente(),
                                  user_role="candidat", actions=SPECS)
    action(etat("annuler le rendez-vous 12"))
    action(etat("je confirme", intent="confirm"))
    assert executions == [12]


def test_arguments_manquants_ou_invalides(executions):
    action = build_action_handler(registre(executions), ActionsEnAttente(), actions=SPECS)
    assert "préciser" in action(etat("annuler mon rendez-vous"))["answer"]
    assert "préciser" in action(etat("annuler le rendez-vous 0"))["answer"]  # id < 1 refusé avant le résumé
    assert executions == []


def test_action_non_declaree_indisponible(executions):
    action = build_action_handler(registre(executions), ActionsEnAttente())  # ACTIONS_PAR_INTENTION vide
    r = action(etat("Je veux m'inscrire", intent="registration"))
    assert "pas encore disponible" in r["answer"] and r["tool_calls"] == []


def test_un_outil_read_ne_passe_jamais_pour_une_action(executions):
    specs = {"cancel": ActionSpec("get_tarifs", lambda s: {"formation_id": 1})}
    r = build_action_handler(registre(executions), ActionsEnAttente(), actions=specs)(etat("annuler 1"))
    assert "pas encore disponible" in r["answer"]


# ---------- Le registre et la route publique n'exécutent jamais une action ----------
def test_registre_sans_confirmation(executions):
    appel = ToolCall(call_id="c-1", tool="cancel_appointment", arguments={"rendez_vous_id": 12})
    assert registre(executions).execute(appel).status == "NEEDS_CONFIRMATION" and executions == []


def test_route_publique_tools_call(executions):
    app.dependency_overrides[get_tool_registry] = lambda: registre(executions)
    try:
        r = TestClient(app).post("/api/v1/agent/tools/call", json={
            "call_id": "c-1", "tool": "cancel_appointment", "arguments": {"rendez_vous_id": 12}})
    finally:
        app.dependency_overrides.clear()
    assert r.json()["status"] == "NEEDS_CONFIRMATION" and executions == []


def test_journal_d_audit_sans_valeurs(executions, caplog):
    action = build_action_handler(registre(executions), ActionsEnAttente(), actions=SPECS)
    with caplog.at_level(logging.INFO, logger="smartcampus.agent.audit"):
        action(etat("annuler le rendez-vous 12"))
        action(etat("oui", intent="confirm"))
    texte = caplog.text
    assert "confirmation_demandee" in texte and "executee" in texte
    assert "rendez_vous_id" in texte and "12" not in texte.split("arguments")[-1].split("]")[0]


# ---------- « oui » / « non » ----------
@pytest.mark.parametrize("message,attendu", [
    ("oui", "oui"), ("Je confirme", "oui"), ("ey", "oui"), ("yes please", "oui"), ("Nconfirmi", "oui"),
    ("non", "non"), ("le", "non"), ("No", "non"),
    ("oui mais demain", None), ("annuler mon rendez-vous", None), ("", None),
])
def test_oui_non(message, attendu):
    assert reponse_oui_non(message) == attendu


def test_oui_va_au_noeud_action_apres_une_demande_de_confirmation():
    historique = [{"role": "assistant", "content": f"Annuler le rendez-vous n° 12.\n{SUFFIXE['fr']}"}]
    assert router_confirmation({"intent": "unclear"}, historique, "oui")["intent"] == "confirm"
    assert router_confirmation({"intent": "unclear"}, [], "oui")["intent"] == "unclear"


# ---------- Graphe complet : « oui » seul (LLM « unclear ») ----------
class LLMSimule(LLMClient):
    def understand(self, message, language, history=None):
        intent = "cancel" if "annuler" in message else "unclear"
        return UnderstandOut(intent=intent, budget_dt=None, online=None, normalized_message=message,
                             language=language, pipeline_version="t", model_id="fake", mock=False)

    def generate(self, question, context, language):
        return GenerateOut(status="success", response="-", mode="x", language=language, model_id="f",
                           latency_seconds=0)

    def health(self):
        return LLMHealthOut(reachable=True)


def test_graphe_confirmation_en_deux_messages(executions, monkeypatch):
    import app.services.agent.actions as actions

    monkeypatch.setattr(actions, "ACTIONS_PAR_INTENTION", SPECS)
    memoire = InMemoryConversationMemory(MemoryLimits())
    deps = build_agent_dependencies(LLMSimule(), SimulatedRetriever(), registre(executions), memoire,
                                    ActionsEnAttente())
    graphe = build_agent_graph(deps)
    r = graphe.invoke({"session_id": SESSION, "message": "annuler le rendez-vous 12", "language": "fr"})
    assert r["route"] == "action" and r["needs_confirmation"] is True and executions == []
    r = graphe.invoke({"session_id": SESSION, "message": "oui", "language": "fr"})
    assert r["route"] == "action" and executions == [12]


def test_erreur_du_gestionnaire_bloque_l_action():
    def en_panne(state):
        raise RuntimeError("panne")

    deps = AgentDependencies(understand=lambda *a: {"intent": "cancel"}, action=en_panne)
    r = build_agent_graph(deps).invoke({"session_id": SESSION, "message": "annuler", "language": "fr"})
    assert r["error"] == "ACTION_UNAVAILABLE" and r["needs_confirmation"] is True
