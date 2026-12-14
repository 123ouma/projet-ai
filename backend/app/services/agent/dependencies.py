from dataclasses import dataclass
from typing import Any, Callable

from .state import AgentState


@dataclass(frozen=True)
class AgentDependencies:

    understand: Callable[
        [str, str, list[dict[str, str]]],
        dict[str, Any]
    ]

    rag: Callable[
        [str, str],
        dict[str, Any]
    ] | None = None

    read_tools: Callable[
        [AgentState],
        dict[str, Any]
    ] | None = None

    load_history: Callable[
        [str],
        list[dict[str, str]]
    ] | None = None

    save_history: Callable[
        [str, str, str],
        None
    ] | None = None

    # SA-63 (SD) : exécution sécurisée des actions (confirmation explicite) ;
    # None = comportement SA-61 : toute action est bloquée.
    action: Callable[
        [AgentState],
        dict[str, Any]
    ] | None = None
