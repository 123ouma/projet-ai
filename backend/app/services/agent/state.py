from typing import Any, Literal, TypedDict

Language = Literal["fr", "en", "arabizi"]

Intent = Literal[
    "information",
    "orientation",
    "registration",
    "confirm",
    "cancel",
    "reschedule",
    "unclear",
]

Route = Literal[
    "rag",
    "read_tools",
    "action",
    "clarification",
    "error",
]


class AgentState(TypedDict, total=False):
    # Conversation
    session_id: str
    message: str
    normalized_message: str
    language: Language
    history: list[dict[str, str]]

    # LLM understanding
    intent: Intent
    budget_dt: float | None
    online: bool | None

    # Agent routing
    route: Route

    # Tool execution
    tool_calls: list[dict[str, Any]]
    tool_results: list[dict[str, Any]]

    # Retrieved information
    context: str
    sources: list[dict[str, Any]]

    # Security
    needs_confirmation: bool
    needs_human_review: bool

    # Final response
    answer: str
    error: str | None
