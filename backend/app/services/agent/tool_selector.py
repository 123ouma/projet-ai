"""SA-67 (OB) : sélection des outils · SA-62 (SD) : filtres tirés du message.

La sélection reste déterministe (pas de « function calling » par le LLM : le modèle
1,5B n'est pas fiable pour choisir des outils et des arguments). On n'utilise que ce
que le candidat a dit explicitement : établissement, niveau, domaine, budget.
Rien n'est deviné : un filtre absent du message n'est pas envoyé.
"""
import re
import unicodedata
from math import isfinite

from .state import AgentState
from .tool_policy import authorize_tool

LIMITE_RESULTATS = 10

ETABLISSEMENTS = {"iit": "IIT", "isb": "ISB", "isa": "ISA", "2i2s": "2i2s"}

# Mots du candidat (fr / en / arabizi) -> niveau du catalogue (SA-20)
NIVEAUX = {
    "licence": "licence", "license": "licence", "bachelor": "licence",
    "master": "master", "mastere": "master", "masters": "master",
    "ingenieur": "ingenieur", "ingenierie": "ingenieur", "engineer": "ingenieur", "engineering": "ingenieur",
    "prepa": "preparatoire", "preparatoire": "preparatoire",
}

# Mots du candidat -> mot cherché dans le domaine des formations (filtre « contient », SA-20)
DOMAINES = {
    "informatique": "informatique", "info": "informatique", "computer": "informatique",
    "computing": "informatique", "logiciel": "informatique", "software": "informatique",
    "programmation": "informatique", "programming": "informatique",
    "gestion": "gestion", "management": "gestion", "business": "gestion",
    "commerce": "gestion", "marketing": "gestion", "finance": "gestion", "comptabilite": "gestion",
}


def _mots(texte: str) -> list[str]:
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFKD", texte.casefold()) if not unicodedata.combining(c)
    )
    return re.findall(r"[a-z0-9]+", sans_accents)


def _premier(mots: list[str], table: dict[str, str]) -> str | None:
    """Une seule valeur explicite ; si le message en cite plusieurs différentes, on ne filtre pas."""
    trouves = {table[m] for m in mots if m in table}
    return trouves.pop() if len(trouves) == 1 else None


def extraire_filtres(state: AgentState) -> dict:
    """Filtres explicites du message (original + reformulation française du LLM)."""
    texte = " ".join(
        t for t in (state.get("message"), state.get("normalized_message")) if isinstance(t, str)
    )
    mots = _mots(texte)
    filtres = {
        "etablissement": _premier(mots, ETABLISSEMENTS),
        "niveau": _premier(mots, NIVEAUX),
        "domaine": _premier(mots, DOMAINES),
    }
    return {k: v for k, v in filtres.items() if v is not None}


def _budget_valide(budget) -> bool:
    return (
        not isinstance(budget, bool)
        and isinstance(budget, (int, float))
        and isfinite(budget)
        and budget >= 0
    )


def select_tools(state: AgentState) -> list[dict]:

    if state.get("intent") != "orientation":
        return []

    budget = state.get("budget_dt")
    filtres = extraire_filtres(state)

    if budget is not None:
        if not _budget_valide(budget):
            return []

        tool = "search_tarifs"
        # search_tarifs ne filtre pas par domaine (API /tarifs)
        arguments = {
            "budget_max_dt": budget,
            **{k: v for k, v in filtres.items() if k in ("etablissement", "niveau")},
            "limit": LIMITE_RESULTATS,
        }

    else:
        tool = "search_formations"
        arguments = {**filtres, "limit": LIMITE_RESULTATS}

    decision = authorize_tool(tool)

    if not decision.allowed:
        return []

    return [{
        "tool": tool,
        "arguments": arguments,
    }]
