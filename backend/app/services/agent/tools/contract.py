"""SA-65 : contrat d'appel des outils de l'agent (proposition SD ↔ OB, section 2 des contrats SD).

Un outil = une description (nom, type, entrées) + une fonction. L'agent (LangGraph, SA-61)
envoie un ToolCall et reçoit toujours un ToolResult, jamais une exception.
"""
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ToolKind(str, Enum):
    READ = "READ"  # consultation seulement
    ACTION = "ACTION"  # modifie des données → confirmation exigée (SA-63)


class ToolStatus(str, Enum):
    OK = "OK"
    NOT_FOUND = "NOT_FOUND"
    INVALID_ARGUMENTS = "INVALID_ARGUMENTS"
    FORBIDDEN = "FORBIDDEN"
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
    UNAVAILABLE = "UNAVAILABLE"


class ToolDefinition(BaseModel):
    """Description publiée pour l'agent (2.1). input_schema est un JSON Schema."""

    name: str
    description: str
    kind: ToolKind
    requires_auth: bool = False
    requires_confirmation: bool = False
    input_schema: dict[str, Any]


class ToolCall(BaseModel):
    """Appel envoyé par l'agent (2.2)."""

    model_config = ConfigDict(extra="forbid")

    call_id: str = Field(min_length=1, max_length=100)
    tool: str = Field(min_length=1, max_length=100)
    arguments: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = None
    user_role: str = "anonyme"


class ToolSource(BaseModel):
    """Provenance d'une donnée renvoyée par un outil."""

    establishment_code: str
    title: str
    source_url: str | None = None  # null si l'URL officielle n'est pas renseignée (jamais inventée)


class ToolResult(BaseModel):
    """Réponse renvoyée à l'agent (2.3). Une donnée absente vaut null, jamais 0."""

    call_id: str
    status: ToolStatus
    data: Any = None
    sources: list[ToolSource] = Field(default_factory=list)
    error: str | None = None
