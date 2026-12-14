from dataclasses import dataclass
from typing import Literal

ToolKind = Literal["READ", "ACTION"]


@dataclass(frozen=True)
class ToolConfig:
    name: str
    kind: ToolKind = "READ"
    enabled: bool = True
    requires_auth: bool = False
    requires_confirmation: bool = False


TOOL_CONFIGS = {
    name: ToolConfig(name=name)
    for name in (
        "list_etablissements",
        "search_formations",
        "get_formation",
        "get_programme",
        "get_tarifs",
        "get_conditions",
        "search_tarifs",
        "compare_formations",
    )
}

MAX_TOOL_CALLS = 5


def get_tool_config(name: str) -> ToolConfig | None:
    return TOOL_CONFIGS.get(name)


def get_enabled_tools() -> list[ToolConfig]:
    return [
        tool for tool in TOOL_CONFIGS.values()
        if tool.enabled
    ]
