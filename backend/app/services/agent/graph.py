from functools import partial

from langgraph.graph import StateGraph, START, END

from .state import AgentState
from .dependencies import AgentDependencies
from .router import route_intent

from .nodes import (
    load_memory_node,
    understand_node,
    rag_node,
    read_tools_node,
    action_node,
    clarification_node,
    error_node,
    save_memory_node,
)


def routing_node(state: AgentState) -> dict:
    return {"route": route_intent(state)}


def build_agent_graph(deps: AgentDependencies):

    graph = StateGraph(AgentState)

    # Nodes
    graph.add_node(
        "load_memory",
        partial(load_memory_node, deps=deps)
    )

    graph.add_node(
        "understand",
        partial(understand_node, deps=deps)
    )

    graph.add_node("router", routing_node)

    graph.add_node(
        "rag",
        partial(rag_node, deps=deps)
    )

    graph.add_node(
        "read_tools",
        partial(read_tools_node, deps=deps)
    )

    graph.add_node(
        "action",
        partial(action_node, deps=deps)
    )

    graph.add_node("clarification", clarification_node)

    graph.add_node("error", error_node)

    graph.add_node(
        "save_memory",
        partial(save_memory_node, deps=deps)
    )

    # Main workflow
    graph.add_edge(START, "load_memory")

    graph.add_edge("load_memory", "understand")

    graph.add_edge("understand", "router")

    # Conditional routing
    graph.add_conditional_edges(
        "router",
        route_intent,
        {
            "rag": "rag",
            "read_tools": "read_tools",
            "action": "action",
            "clarification": "clarification",
            "error": "error",
        }
    )

    # All routes converge
    for node in [
        "rag",
        "read_tools",
        "action",
        "clarification",
        "error",
    ]:
        graph.add_edge(node, "save_memory")

    graph.add_edge("save_memory", END)

    return graph.compile()
