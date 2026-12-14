from dataclasses import dataclass

from .tool_config import get_tool_config, MAX_TOOL_CALLS
from .agent_config import get_config_store


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    reason: str


def authorize_tool(
    tool_name: str,
    calls_count: int = 0,
    authenticated: bool = False,
) -> PolicyDecision:

    config = get_tool_config(tool_name)

    if config is None:
        return PolicyDecision(False, "UNKNOWN_TOOL")

    if not config.enabled:
        return PolicyDecision(False, "TOOL_DISABLED")

    if calls_count < 0:
        return PolicyDecision(False, "INVALID_CALL_COUNT")

    if calls_count >= MAX_TOOL_CALLS:
        return PolicyDecision(False, "CALL_LIMIT_REACHED")

    if config.requires_auth and not authenticated:
        return PolicyDecision(False, "AUTH_REQUIRED")

    if config.kind != "READ" or config.requires_confirmation:
        return PolicyDecision(False, "ACTION_BLOCKED")

    try:
        settings = get_config_store().load()
    except (OSError, ValueError):
        return PolicyDecision(False, "CONFIG_UNAVAILABLE")

    if tool_name not in settings.allowed_tools:
        return PolicyDecision(False, "TOOL_DISABLED_BY_ADMIN")

    return PolicyDecision(True, "AUTHORIZED")
