"""SA-65 / SA-62 : outils de l'agent et conversation avec l'agent.

GET  /agent/tools              → descriptions des outils (pour la configuration de l'agent, SA-67)
POST /agent/tools/call         → exécute un appel au format du contrat (ToolCall → ToolResult)
POST /agent/chat/{session_id}  → un tour avec l'agent LangGraph (SA-61) branché sur les vrais services (SA-62)
Les outils sont en lecture seule (READ) sur des données publiques du catalogue.
"""
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.schemas.llm import UnderstandIn
from app.services.agent.actions import ActionsEnAttente, get_actions_en_attente
from app.services.agent.graph import build_agent_graph
from app.services.agent.integration import build_agent_dependencies
from app.services.agent.tools import ToolCall, ToolDefinition, ToolRegistry, ToolResult, get_tool_registry
from app.services.llm import LLMClient, get_llm_client
from app.services.memory import ConversationMemory, get_memory
from app.services.rag.retriever import Retriever, get_retriever

router = APIRouter(prefix="/agent", tags=["Outils de l'agent (SA-65)"])


@router.get("/tools", response_model=list[ToolDefinition])
def list_tools(registry: ToolRegistry = Depends(get_tool_registry)):
    """Liste les outils disponibles avec leur schéma d'entrée (JSON Schema)."""
    return registry.definitions()


@router.post("/tools/call", response_model=ToolResult)
def call_tool(call: ToolCall, registry: ToolRegistry = Depends(get_tool_registry)):
    """Exécute un outil. Renvoie toujours 200 avec un statut du contrat dans le corps."""
    return registry.execute(call)


# ---------- SA-62 : conversation avec l'agent (graphe LangGraph SA-61 + vrais services) ----------
class AgentChatOut(BaseModel):
    session_id: str
    intent: str | None = None
    route: str | None = None
    answer: str
    sources: list[dict[str, Any]] = []
    tool_calls: list[dict[str, Any]] = []
    needs_confirmation: bool = False
    needs_human_review: bool = False
    error: str | None = None


@router.post("/chat/{session_id}", response_model=AgentChatOut, tags=["Agent (SA-61 / SA-62)"])
def agent_chat(
    session_id: UUID,
    payload: UnderstandIn,
    llm: LLMClient = Depends(get_llm_client),
    retriever: Retriever = Depends(get_retriever),
    registry: ToolRegistry = Depends(get_tool_registry),
    memory: ConversationMemory = Depends(get_memory),
    en_attente: ActionsEnAttente = Depends(get_actions_en_attente),
):
    """Un tour de conversation avec l'agent : compréhension → routage → RAG ou outils → réponse.

    information → RAG avec sources (seulement les documents autorisés dans /agent/config) ;
    orientation → outils du catalogue (search_tarifs si budget, sinon search_formations) ;
    inscription / rendez-vous → SA-63 : résumé + confirmation « oui / non » avant toute exécution
    (rôle « anonyme » tant que l'authentification SA-28 n'est pas branchée) ; message ambigu → clarification.
    """
    graphe = build_agent_graph(build_agent_dependencies(llm, retriever, registry, memory, en_attente))
    etat = graphe.invoke({"session_id": str(session_id), "message": payload.message, "language": payload.language})
    return AgentChatOut(
        session_id=str(session_id),
        intent=etat.get("intent"),
        route=etat.get("route"),
        answer=etat.get("answer") or "",
        sources=etat.get("sources") or [],
        tool_calls=etat.get("tool_calls") or [],
        needs_confirmation=bool(etat.get("needs_confirmation")),
        needs_human_review=bool(etat.get("needs_human_review")),
        error=etat.get("error"),
    )
