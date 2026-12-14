import pytest

from app.services.agent.tool_config import get_enabled_tools
from app.services.agent.tool_policy import authorize_tool
from app.services.agent.tool_selector import select_tools
from app.services.agent.tool_executor import execute_tools
from app.services.agent.tool_adapter import build_read_tools
from app.services.agent.dependencies import AgentDependencies
from app.services.agent.graph import build_agent_graph


def mock_executor(call):
    return {
        "call_id": call["call_id"],
        "status": "OK",
        "data": {"formation": "TEST"},
        "sources": [{"title": "Catalogue TEST"}],
    }


def test_eight_enabled_tools():
    assert len(get_enabled_tools()) == 8


@pytest.mark.parametrize("tool", [
    "list_etablissements",
    "search_formations",
    "get_formation",
    "get_programme",
    "get_tarifs",
    "get_conditions",
    "search_tarifs",
    "compare_formations",
])
def test_authorized_tools(tool):
    assert authorize_tool(tool).allowed is True


def test_unknown_tool():
    assert authorize_tool("unknown").allowed is False


def test_action_blocked():
    assert authorize_tool("create_registration").allowed is False


def test_call_limit():
    assert authorize_tool("get_tarifs", 5).allowed is False


def test_budget_selection():
    calls = select_tools({
        "intent": "orientation",
        "budget_dt": 5000,
    })

    assert calls[0]["tool"] == "search_tarifs"
    assert calls[0]["arguments"]["budget_max_dt"] == 5000


def test_orientation_without_budget():
    calls = select_tools({"intent": "orientation"})

    assert calls[0]["tool"] == "search_formations"


def test_registration_no_read_tools():
    assert select_tools({"intent": "registration"}) == []


@pytest.mark.parametrize("budget", [
    -100, True, "5000", float("inf"), float("nan")
])
def test_invalid_budget(budget):
    assert select_tools({
        "intent": "orientation",
        "budget_dt": budget,
    }) == []


def test_execution_success():
    results = execute_tools(
        [{"tool": "search_formations", "arguments": {}}],
        mock_executor,
    )

    assert results[0]["status"] == "OK"


def test_forbidden_execution():
    def must_not_execute(call):
        pytest.fail("Forbidden tool was executed")

    results = execute_tools(
        [{"tool": "delete_user", "arguments": {}}],
        must_not_execute,
    )

    assert results[0]["status"] == "FORBIDDEN"


def test_execution_limit():
    executed = []

    def executor(call):
        executed.append(call)
        return mock_executor(call)

    results = execute_tools(
        [{"tool": "get_tarifs", "arguments": {
            "formation_id": 1
        }} for _ in range(6)],
        executor,
    )

    assert len(executed) == 5
    assert results[5]["status"] == "FORBIDDEN"


def test_executor_failure():
    def failing_executor(call):
        raise RuntimeError("Service unavailable")

    results = execute_tools(
        [{"tool": "search_formations", "arguments": {}}],
        failing_executor,
    )

    assert results[0]["status"] == "UNAVAILABLE"


def test_invalid_arguments():
    results = execute_tools(
        [{"tool": "get_tarifs", "arguments": "invalid"}],
        mock_executor,
    )

    assert results[0]["status"] == "INVALID_ARGUMENTS"


def test_wrong_call_id():
    results = execute_tools(
        [{"tool": "search_formations", "arguments": {}}],
        lambda call: {
            "call_id": "wrong-id",
            "status": "OK",
        },
    )

    assert results[0]["status"] == "UNAVAILABLE"


def test_adapter_without_sources():
    def executor(call):
        return {
            "call_id": call["call_id"],
            "status": "OK",
            "data": {"formation": "TEST"},
            "sources": [],
        }

    adapter = build_read_tools(
        executor,
        lambda state, results: "Unverified answer",
    )

    result = adapter({"intent": "orientation"})

    assert result["status"] == "NOT_FOUND"
    assert result["answer"] == ""


def test_langgraph_integration():
    deps = AgentDependencies(
        understand=lambda *args: {
            "intent": "orientation",
            "budget_dt": 5000,
        },
        read_tools=build_read_tools(
            mock_executor,
            lambda state, results: "Formation TEST",
        ),
    )

    result = build_agent_graph(deps).invoke({
        "session_id": "test-sa67",
        "message": "Nheb na9ra b 5000 DT",
        "language": "arabizi",
    })

    assert result["route"] == "read_tools"
    assert result["tool_calls"][0]["tool"] == "search_tarifs"
    assert result["tool_results"][0]["status"] == "OK"
    assert result["answer"] == "Formation TEST"
    assert result["sources"]
