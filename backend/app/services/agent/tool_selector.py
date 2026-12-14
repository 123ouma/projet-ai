from math import isfinite

from .state import AgentState
from .tool_policy import authorize_tool


def select_tools(state: AgentState) -> list[dict]:

    if state.get("intent") != "orientation":
        return []

    budget = state.get("budget_dt")

    if budget is not None:
        if (
            isinstance(budget, bool)
            or not isinstance(budget, (int, float))
            or not isfinite(budget)
            or budget < 0
        ):
            return []

        tool = "search_tarifs"
        arguments = {
            "budget_max_dt": budget,
            "limit": 10,
        }

    else:
        tool = "search_formations"
        arguments = {"limit": 10}

    decision = authorize_tool(tool)

    if not decision.allowed:
        return []

    return [{
        "tool": tool,
        "arguments": arguments,
    }]
