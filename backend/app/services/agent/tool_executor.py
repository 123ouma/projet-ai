from typing import Any, Callable
from uuid import uuid4

from .tool_policy import authorize_tool


def execute_tools(
    calls: list[dict[str, Any]],
    executor: Callable[[dict], dict],
    session_id: str | None = None,
) -> list[dict]:

    results = []

    for index, call in enumerate(calls):

        name = call.get("tool", "")
        arguments = call.get("arguments", {})
        call_id = str(uuid4())

        decision = authorize_tool(
            name,
            calls_count=index,
        )

        if not decision.allowed:
            results.append({
                "call_id": call_id,
                "tool": name,
                "status": "FORBIDDEN",
                "error": decision.reason,
                "data": None,
                "sources": [],
            })
            continue

        if not isinstance(arguments, dict):
            results.append({
                "call_id": call_id,
                "tool": name,
                "status": "INVALID_ARGUMENTS",
                "data": None,
                "sources": [],
            })
            continue

        payload = {
            "call_id": call_id,
            "tool": name,
            "arguments": arguments,
            "session_id": session_id,
            "user_role": "anonyme",
        }

        try:
            result = executor(payload)

            if (
                not isinstance(result, dict)
                or result.get("call_id") != call_id
                or result.get("status") not in {
                    "OK", "NOT_FOUND", "INVALID_ARGUMENTS",
                    "FORBIDDEN", "NEEDS_CONFIRMATION",
                    "UNAVAILABLE"
                }
            ):
                raise ValueError("Invalid tool response")

            results.append(result)

        except Exception:
            results.append({
                "call_id": call_id,
                "tool": name,
                "status": "UNAVAILABLE",
                "error": "TOOL_EXECUTION_FAILED",
                "data": None,
                "sources": [],
            })

    return results
