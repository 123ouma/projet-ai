from .dependencies import AgentDependencies
from .state import AgentState


VALID_INTENTS = {
    "information",
    "orientation",
    "registration",
    "confirm",
    "cancel",
    "reschedule",
    "unclear",
}


def load_memory_node(
    state: AgentState,
    deps: AgentDependencies
) -> dict:

    if deps.load_history is None:
        return {"history": state.get("history", [])}

    try:
        history = deps.load_history(state["session_id"])
        return {"history": history}

    except Exception:
        return {"history": [], "error": "MEMORY_UNAVAILABLE"}


def understand_node(
    state: AgentState,
    deps: AgentDependencies
) -> dict:

    if state.get("error"):
        return {}

    try:
        result = deps.understand(
            state["message"],
            state["language"],
            state.get("history", [])
        )

        intent = result.get("intent", "unclear")

        if intent not in VALID_INTENTS:
            intent = "unclear"

        normalized = result.get("normalized_message")

        if not isinstance(normalized, str) or not normalized.strip():
            normalized = state["message"]

        return {
            "intent": intent,
            "budget_dt": result.get("budget_dt"),
            "online": result.get("online"),
            "normalized_message": normalized,
        }

    except Exception:
        return {
            "intent": "unclear",
            "normalized_message": state["message"],
            "error": "LLM_UNAVAILABLE",
        }


MESSAGES = {
    "fr": {
        "unknown": "Je ne dispose pas d'information verifiee.",
        "action": "Cette action necessite une validation avant execution.",
        "clarify": "Pouvez-vous preciser votre demande ?",
        "error": "Le service est temporairement indisponible.",
    },
    "en": {
        "unknown": "I do not have verified information.",
        "action": "This action requires validation before execution.",
        "clarify": "Could you clarify your request?",
        "error": "The service is temporarily unavailable.",
    },
    "arabizi": {
        "unknown": "Ma 3andich ma3louma mwatha9a.",
        "action": "El action hedhi test7a9 validation 9bal execution.",
        "clarify": "Tnajjem tfassarli akther chnowa t7eb?",
        "error": "El service moch disponible taw.",
    },
}


def message_for(state: AgentState, key: str) -> str:
    return MESSAGES.get(
        state.get("language", "fr"),
        MESSAGES["fr"]
    )[key]


def unknown_response(state: AgentState) -> dict:
    return {
        "answer": message_for(state, "unknown"),
        "sources": [],
        "needs_human_review": True,
    }


def rag_node(
    state: AgentState,
    deps: AgentDependencies
) -> dict:

    if deps.rag is None:
        return unknown_response(state)

    try:
        result = deps.rag(
            state["message"],
            state["language"]
        )

        sources = result.get("sources", [])
        answer = result.get("answer")

        if (
            result.get("status") != "ANSWERED"
            or not isinstance(answer, str)
            or not answer.strip()
            or not sources
            or result.get("needs_human_review", False)
        ):
            return unknown_response(state)

        return {
            "answer": answer,
            "sources": sources,
            "needs_human_review": False,
        }

    except Exception:
        return {
            **unknown_response(state),
            "error": "RAG_UNAVAILABLE",
        }


def read_tools_node(
    state: AgentState,
    deps: AgentDependencies
) -> dict:

    if deps.read_tools is None:
        return unknown_response(state)

    try:
        result = deps.read_tools(state)

        answer = result.get("answer")
        sources = result.get("sources", [])

        # SA-66 : question du parcours d'orientation (pas une information factuelle, donc sans source)
        if result.get("status") == "NEEDS_INFO" and isinstance(answer, str) and answer.strip():
            return {
                "answer": answer,
                "sources": [],
                "tool_calls": result.get("tool_calls", []),
                "tool_results": result.get("tool_results", []),
                "needs_human_review": False,
            }

        if (
            result.get("status") != "OK"
            or not isinstance(answer, str)
            or not answer.strip()
            or not sources
        ):
            return unknown_response(state)

        return {
            "answer": answer,
            "sources": sources,
            "tool_calls": result.get("tool_calls", []),
            "tool_results": result.get("tool_results", []),
            "needs_human_review": False,
        }

    except Exception:
        return {
            **unknown_response(state),
            "error": "TOOLS_UNAVAILABLE",
        }


def blocked_action(state: AgentState) -> dict:
    return {
        "answer": message_for(state, "action"),
        "needs_confirmation": True,
        "needs_human_review": True,
        "tool_calls": [],
        "tool_results": [],
    }


def action_node(
    state: AgentState,
    deps: AgentDependencies | None = None
) -> dict:

    # SA-63 : sans gestionnaire sécurisé, ou en cas d'erreur, l'action reste bloquée
    if deps is None or deps.action is None:
        return blocked_action(state)

    try:
        return deps.action(state)

    except Exception:
        return {
            **blocked_action(state),
            "error": "ACTION_UNAVAILABLE",
        }


def clarification_node(state: AgentState) -> dict:
    return {
        "answer": message_for(state, "clarify"),
        "needs_confirmation": False,
    }


def error_node(state: AgentState) -> dict:
    return {
        "answer": message_for(state, "error"),
        "sources": [],
        "needs_human_review": True,
    }


def save_memory_node(
    state: AgentState,
    deps: AgentDependencies
) -> dict:

    if deps.save_history is None:
        return {}

    try:
        session_id = state["session_id"]

        deps.save_history(
            session_id,
            "user",
            state["message"]
        )

        if state.get("answer"):
            deps.save_history(
                session_id,
                "assistant",
                state["answer"]
            )

        return {}

    except Exception:
        return {
            "error": state.get("error") or "MEMORY_WRITE_FAILED",
            "needs_human_review": True,
        }
