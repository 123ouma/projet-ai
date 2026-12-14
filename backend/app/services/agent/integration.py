"""SA-62 (SD) : appel réel des outils et branchement de l'agent sur les vrais services.

- registry_executor : l'agent (SA-61/SA-67, OB) appelle le ToolRegistry de SA-65.
- render_tool_results : réponse au candidat (fr / en / arabizi) écrite UNIQUEMENT à partir
  des données renvoyées par les outils ; une valeur absente est dite « non renseignée ».
- build_agent_dependencies : LLM (SA-36), mémoire (SA-26/SA-37), RAG (SA-54/SA-55, filtré
  par les sources autorisées de SA-67) et parcours d'orientation (SA-66) sur les outils (SA-65) et actions sécurisées (SA-63).
"""
from collections.abc import Callable

from app.services.agent.actions import ActionsEnAttente, build_action_handler, router_confirmation
from app.services.agent.dependencies import AgentDependencies
from app.services.agent.orientation import build_orientation, continue_orientation
from app.services.agent.source_policy import build_authorized_rag
from app.services.agent.state import AgentState
from app.services.agent.tools.contract import ToolCall
from app.services.agent.tools.registry import ToolRegistry
from app.services.llm.base import LLMClient
from app.services.memory.base import ConversationMemory
from app.services.rag.retriever import Retriever
from app.services.rag.service import repondre

MAX_AFFICHES = 5


def registry_executor(registry: ToolRegistry) -> Callable[[dict], dict]:
    """Payload ToolCall (dict) -> ToolResult (dict). Le registre ne lève jamais d'exception."""

    def executer(payload: dict) -> dict:
        resultat = registry.execute(ToolCall.model_validate(payload))
        return resultat.model_dump(mode="json")

    return executer


TEXTES = {
    "fr": {
        "budget": "Voici des formations dont le total annuel ne dépasse pas {budget} DT :",
        "liste": "Voici des formations qui correspondent à votre demande :",
        "ligne_tarif": "• {intitule} ({etab}) : {total} DT par an ({annee})",
        "ligne": "• {intitule} ({etab}, {niveau}{duree})",
        "duree": ", {n} ans",
        "non_renseigne": "tarif non renseigné",
        "autres": "… et {n} autre(s) formation(s).",
        "mode": "Le mode d'étude (en ligne ou présentiel) n'est pas indiqué dans le catalogue : "
        "vérifiez-le auprès de l'établissement.",
        "suite": "Voulez-vous les tarifs, le programme ou les conditions d'admission d'une de ces formations ?",
    },
    "en": {
        "budget": "Here are programs whose annual total does not exceed {budget} TND:",
        "liste": "Here are programs matching your request:",
        "ligne_tarif": "• {intitule} ({etab}): {total} TND per year ({annee})",
        "ligne": "• {intitule} ({etab}, {niveau}{duree})",
        "duree": ", {n} years",
        "non_renseigne": "fee not provided",
        "autres": "… and {n} more program(s).",
        "mode": "The study mode (online or on-site) is not listed in the catalogue: "
        "please check with the institution.",
        "suite": "Would you like the fees, curriculum or admission requirements of one of these programs?",
    },
    "arabizi": {
        "budget": "Hethom formations el total mte3hom fel 3am ma yfoutech {budget} DT :",
        "liste": "Hethom formations elli ynasbou talbek :",
        "ligne_tarif": "• {intitule} ({etab}) : {total} DT fel 3am ({annee})",
        "ligne": "• {intitule} ({etab}, {niveau}{duree})",
        "duree": ", {n} snin",
        "non_renseigne": "el tarif mech mawjoud",
        "autres": "… w {n} formation(s) okhrin.",
        "mode": "El mode (online wala présentiel) mech mektoub fel catalogue : thabet m3a l'établissement.",
        "suite": "T7eb el tarifs, el programme wala les conditions d'admission mta3 wa7da menhom ?",
    },
}


def _nombre(v) -> str:
    if v is None:
        return ""
    return f"{int(v)}" if float(v).is_integer() else f"{v:.2f}"


def _lignes_tarifs(data: dict, t: dict) -> list[str]:
    lignes = []
    for r in data.get("resultats", [])[:MAX_AFFICHES]:
        f, tarif = r["formation"], r.get("tarif") or {}
        total = tarif.get("total_annuel")
        lignes.append(
            t["ligne_tarif"].format(
                intitule=f["intitule"],
                etab=f.get("etablissement") or "?",
                total=_nombre(total) if total is not None else t["non_renseigne"],
                annee=tarif.get("annee") or "?",
            )
        )
    return lignes


def _lignes_formations(data: dict, t: dict) -> list[str]:
    return [
        t["ligne"].format(
            intitule=f["intitule"],
            etab=f.get("etablissement") or "?",
            niveau=f.get("niveau") or "?",
            duree=t["duree"].format(n=f["duree_annees"]) if f.get("duree_annees") else "",
        )
        for f in data.get("formations", [])[:MAX_AFFICHES]
    ]


def render_tool_results(state: AgentState, results: list[dict]) -> str:
    """Réponse du candidat à partir des résultats OK (déjà filtrés : données + sources)."""
    t = TEXTES.get(state.get("language", "fr"), TEXTES["fr"])
    blocs: list[str] = []
    for r in results:
        data = r.get("data") or {}
        if "resultats" in data:  # search_tarifs
            lignes, total = _lignes_tarifs(data, t), data.get("total", 0)
            entete = t["budget"].format(budget=_nombre(data.get("budget_max_dt")))
        elif "formations" in data and "total" in data:  # search_formations
            lignes, total = _lignes_formations(data, t), data.get("total", 0)
            entete = t["liste"]
        else:
            continue
        if not lignes:
            continue
        blocs.append(entete)
        blocs.extend(lignes)
        if total > len(lignes):
            blocs.append(t["autres"].format(n=total - len(lignes)))
    if not blocs:
        return ""  # le nœud read_tools renverra « pas d'information vérifiée »
    if state.get("online") is not None:
        blocs.append(t["mode"])
    blocs.append(t["suite"])
    return "\n".join(blocs)


def build_agent_dependencies(
    llm: LLMClient,
    retriever: Retriever,
    registry: ToolRegistry,
    memory: ConversationMemory,
    actions_en_attente: ActionsEnAttente | None = None,
    user_role: str = "anonyme",
) -> AgentDependencies:
    def understand(message: str, language: str, history: list[dict[str, str]]) -> dict:
        comprehension = llm.understand(message, language, history).model_dump()
        comprehension = router_confirmation(comprehension, history, message)  # SA-63
        return continue_orientation(comprehension, {"history": history}, message)  # SA-66

    return AgentDependencies(
        understand=understand,
        rag=build_authorized_rag(retriever, llm, repondre),
        read_tools=build_orientation(registry_executor(registry), render_tool_results),
        load_history=memory.context_for_llm,
        save_history=memory.add,
        action=build_action_handler(registry, actions_en_attente or ActionsEnAttente(), user_role),
    )
