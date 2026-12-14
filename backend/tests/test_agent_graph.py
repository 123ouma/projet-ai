import pytest

from app.services.agent.dependencies import AgentDependencies
from app.services.agent.graph import build_agent_graph


def make_state(language="fr"):
    return {
        "session_id": "test-session",
        "message": "Test message",
        "language": language,
    }


def mock_understand(intent):
    return lambda message, language, history: {
        "intent": intent,
        "budget_dt": 5000,
        "online": True,
        "normalized_message": message,
    }


@pytest.mark.parametrize(
    "intent,expected_route",
    [
        ("information", "rag"),
        ("orientation", "read_tools"),
        ("registration", "action"),
        ("confirm", "action"),
        ("cancel", "action"),
        ("reschedule", "action"),
        ("unclear", "clarification"),
        ("unknown_intent", "clarification"),
    ],
)
def test_intent_routing(intent, expected_route):
    deps = AgentDependencies(
        understand=mock_understand(intent)
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["route"] == expected_route


def test_rag_success():
    deps = AgentDependencies(
        understand=mock_understand("information"),
        rag=lambda message, language: {
            "status": "ANSWERED",
            "answer": "Formation de trois ans.",
            "sources": [{"document_id": "test-doc"}],
            "needs_human_review": False,
        },
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["route"] == "rag"
    assert result["answer"] == "Formation de trois ans."
    assert result["sources"]
    assert result["needs_human_review"] is False


def test_rag_without_sources():
    deps = AgentDependencies(
        understand=mock_understand("information"),
        rag=lambda message, language: {
            "status": "ANSWERED",
            "answer": "Unverified answer",
            "sources": [],
        },
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["needs_human_review"] is True
    assert result["sources"] == []
    assert result["answer"] != "Unverified answer"


def test_read_tools_success():
    deps = AgentDependencies(
        understand=mock_understand("orientation"),
        read_tools=lambda state: {
            "status": "OK",
            "answer": "Formation disponible.",
            "sources": [{"title": "Test catalogue"}],
        },
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["route"] == "read_tools"
    assert result["answer"] == "Formation disponible."
    assert result["needs_human_review"] is False


@pytest.mark.parametrize(
    "intent",
    ["registration", "confirm", "cancel", "reschedule"],
)
def test_action_security(intent):
    deps = AgentDependencies(
        understand=mock_understand(intent)
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["needs_confirmation"] is True
    assert result["tool_calls"] == []
    assert result["tool_results"] == []


def test_llm_unavailable():
    def failing_llm(*args):
        raise RuntimeError("LLM unavailable")

    deps = AgentDependencies(understand=failing_llm)

    result = build_agent_graph(deps).invoke(make_state())

    assert result["route"] == "error"
    assert result["error"] == "LLM_UNAVAILABLE"


def test_empty_normalization():
    deps = AgentDependencies(
        understand=lambda *args: {
            "intent": "information",
            "normalized_message": "",
        }
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["normalized_message"] == "Test message"


def test_memory():
    saved = []

    deps = AgentDependencies(
        understand=mock_understand("unclear"),
        load_history=lambda session_id: [
            {"role": "user", "content": "Bonjour"}
        ],
        save_history=lambda session_id, role, content:
            saved.append((session_id, role, content)),
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert len(result["history"]) == 1
    assert len(saved) == 2
    assert saved[0][1] == "user"
    assert saved[1][1] == "assistant"


def test_original_message_preserved():
    deps = AgentDependencies(
        understand=lambda *args: {
            "intent": "information",
            "normalized_message": "Modified message",
        }
    )

    result = build_agent_graph(deps).invoke(make_state())

    assert result["message"] == "Test message"


def test_missing_read_tools():
    deps = AgentDependencies(
        understand=mock_understand("orientation")
    )

    result = build_agent_graph(deps).invoke(
        make_state("arabizi")
    )

    assert result["route"] == "read_tools"
    assert result["needs_human_review"] is True
    assert result["sources"] == []
    assert result["answer"] == "Ma 3andich ma3louma mwatha9a."
