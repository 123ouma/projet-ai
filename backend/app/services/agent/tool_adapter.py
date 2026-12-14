from typing import Callable

from .state import AgentState
from .tool_selector import select_tools
from .tool_executor import execute_tools


def build_read_tools(
    executor: Callable[[dict], dict],
    renderer: Callable[[AgentState, list[dict]], str],
):

    def read_tools(state: AgentState) -> dict:

        calls = select_tools(state)

        results = execute_tools(
            calls,
            executor,
            session_id=state.get("session_id"),
        )

        valid_results = [
            result for result in results
            if result.get("status") == "OK"
            and result.get("data") is not None
            and result.get("sources")
        ]

        sources = [
            source
            for result in valid_results
            for source in result["sources"]
        ]

        base = {
            "tool_calls": calls,
            "tool_results": results,
            "sources": sources,
        }

        if not valid_results:
            return {
                **base,
                "status": "NOT_FOUND",
                "answer": "",
            }

        answer = renderer(state, valid_results)

        return {
            **base,
            "status": "OK",
            "answer": answer,
        }

    return read_tools
