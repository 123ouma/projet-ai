from .state import AgentState, Route


ACTION_INTENTS = {
    "registration",
    "confirm",
    "cancel",
    "reschedule",
}


def route_intent(state: AgentState) -> Route:

    if state.get("error"):
        return "error"

    intent = state.get("intent", "unclear")

    if intent == "information":
        return "rag"

    if intent == "orientation":
        return "read_tools"

    if intent in ACTION_INTENTS:
        return "action"

    return "clarification"
