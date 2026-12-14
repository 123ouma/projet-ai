"""SA-65 : exposition des outils de l'agent.

GET  /agent/tools       → descriptions des outils (pour la configuration de l'agent, SA-67)
POST /agent/tools/call  → exécute un appel au format du contrat (ToolCall → ToolResult)
Les outils sont en lecture seule (READ) sur des données publiques du catalogue.
"""
from fastapi import APIRouter, Depends

from app.services.agent.tools import ToolCall, ToolDefinition, ToolRegistry, ToolResult, get_tool_registry

router = APIRouter(prefix="/agent", tags=["Outils de l'agent (SA-65)"])


@router.get("/tools", response_model=list[ToolDefinition])
def list_tools(registry: ToolRegistry = Depends(get_tool_registry)):
    """Liste les outils disponibles avec leur schéma d'entrée (JSON Schema)."""
    return registry.definitions()


@router.post("/tools/call", response_model=ToolResult)
def call_tool(call: ToolCall, registry: ToolRegistry = Depends(get_tool_registry)):
    """Exécute un outil. Renvoie toujours 200 avec un statut du contrat dans le corps."""
    return registry.execute(call)
